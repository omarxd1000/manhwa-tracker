#!/usr/bin/env python3
"""Lightweight CLI + rofi manhwa chapter tracker using MangaUpdates & MangaDex APIs."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

DEFAULT_CONFIG = {
    "browser_cmd": "",
    "rofi_cmd": ["rofi", "-dmenu", "-i", "-p", "manhwa"],
    "language": "en",
    "timeout_sec": 10,
    "max_workers": 6,
    "user_agent": "manhwa-tracker/1.0",
    "fallback_url_template": "https://www.google.com/search?q={title_plus}+chapter+{chapter}",
    "mark_read_on_open": True,
    "gui_width": 820,
    "gui_height": 520,
    "gui_auto_check_on_start": True,
}

_CH_RE = re.compile(r"(\d+)(?:\.(\d+))?")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def config_dir() -> Path:
    """Return config directory, respecting MANHWA_CONFIG_DIR override."""
    override = os.environ.get("MANHWA_CONFIG_DIR")
    if override:
        return Path(override)
    return Path.home() / ".config" / "manhwa-tracker"


def write_json_atomic(path: Path, data: object) -> None:
    """Atomically write JSON to path via a sibling .tmp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_config() -> dict:
    """Load config.json, creating it with DEFAULT_CONFIG if missing."""
    path = config_dir() / "config.json"
    cfg = dict(DEFAULT_CONFIG)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    else:
        write_json_atomic(path, cfg)
    return cfg


def load_library() -> list[dict]:
    """Load library.json, returning [] if missing."""
    path = config_dir() / "library.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def save_library(library: list[dict]) -> None:
    """Persist library.json atomically."""
    write_json_atomic(config_dir() / "library.json", library)


def parse_chapter(val: object) -> tuple[int, float]:
    """Parse chapter string/number into sortable (major, fractional) tuple."""
    if val is None:
        return (-1, 0.0)
    m = _CH_RE.search(str(val))
    if not m:
        return (-1, 0.0)
    major = int(m.group(1))
    minor = float(f"0.{m.group(2)}") if m.group(2) else 0.0
    return (major, minor)


def build_fallback_url(template: str, title: str, chapter: str) -> str:
    """Render a fallback reader/search URL from a template."""
    slug = _SLUG_RE.sub("-", title.lower()).strip("-")
    return template.format(
        title=urllib.parse.quote(title),
        title_plus=urllib.parse.quote_plus(title),
        title_slug=slug,
        chapter=urllib.parse.quote(str(chapter)),
    )


def _http_json(
    url: str,
    cfg: dict,
    method: str = "GET",
    payload: dict | None = None,
) -> dict:
    """Perform an HTTP JSON request with configured timeout and User-Agent."""
    headers = {"User-Agent": cfg["user_agent"], "Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=cfg["timeout_sec"]) as resp:
        return json.loads(resp.read().decode("utf-8"))


def mu_search(query: str, cfg: dict) -> list[dict]:
    """Search MangaUpdates series API."""
    res = _http_json(
        "https://api.mangaupdates.com/v1/series/search",
        cfg,
        method="POST",
        payload={"search": query, "perpage": 10},
    )
    out = []
    for item in res.get("results", [])[:8]:
        rec = item.get("record") or {}
        if rec.get("series_id"):
            out.append(
                {
                    "source": "mu",
                    "mu_id": int(rec["series_id"]),
                    "title": rec.get("title") or query,
                    "type": rec.get("type") or "Unknown",
                    "url": rec.get("url") or "",
                }
            )
    return out


def mu_latest(mu_id: int, cfg: dict) -> tuple[str | None, str]:
    """Fetch latest chapter number and series URL from MangaUpdates."""
    rec = _http_json(f"https://api.mangaupdates.com/v1/series/{mu_id}", cfg)
    latest = rec.get("latest_chapter")
    ch = str(latest) if latest is not None else None
    return ch, rec.get("url") or f"https://www.mangaupdates.com/series.html?id={mu_id}"


def _pick_md_title(attrs: dict) -> str:
    """Extract best English title from MangaDex manga attributes."""
    titles = attrs.get("title") or {}
    if titles.get("en"):
        return titles["en"]
    for alt in attrs.get("altTitles") or []:
        if isinstance(alt, dict) and alt.get("en"):
            return alt["en"]
    if titles:
        return next(iter(titles.values()))
    return "Unknown"


def parse_mu_link(val: object) -> int | None:
    """Convert MangaDex links.mu (numeric string or base36 slug) to MangaUpdates ID."""
    if val is None:
        return None
    s = str(val).strip()
    if not s or not re.fullmatch(r"[0-9a-zA-Z]+", s):
        return None
    return int(s) if s.isdigit() else int(s, 36)


def md_get_mu_id(md_id: str, cfg: dict) -> int | None:
    """Look up linked MangaUpdates series ID from a MangaDex manga record."""
    res = _http_json(f"https://api.mangadex.org/manga/{md_id}", cfg)
    attrs = (res.get("data") or {}).get("attributes") or {}
    links = attrs.get("links") or {}
    return parse_mu_link(links.get("mu"))


def md_search(query: str, cfg: dict) -> list[dict]:
    """Search MangaDex manga API."""
    qs = urllib.parse.urlencode({"title": query, "limit": 8, "order[relevance]": "desc"})
    res = _http_json(f"https://api.mangadex.org/manga?{qs}", cfg)
    out = []
    for item in res.get("data", []):
        attrs = item.get("attributes") or {}
        links = attrs.get("links") or {}
        out.append(
            {
                "source": "md",
                "md_id": item["id"],
                "mu_id": parse_mu_link(links.get("mu")),
                "title": _pick_md_title(attrs),
                "type": "MangaDex",
            }
        )
    return out


def md_latest(md_id: str, cfg: dict) -> tuple[str | None, str | None]:
    """Fetch latest chapter and direct reading URL from MangaDex feed."""
    lang = cfg.get("language", "en")
    params: list[tuple[str, str]] = [("translatedLanguage[]", lang)]
    for rating in ("safe", "suggestive", "erotica", "pornographic"):
        params.append(("contentRating[]", rating))
    params.extend([("order[chapter]", "desc"), ("limit", "5")])
    qs = urllib.parse.urlencode(params)
    res = _http_json(f"https://api.mangadex.org/manga/{md_id}/feed?{qs}", cfg)
    best_item = None
    best_num = (-1, 0.0)
    for item in res.get("data", []):
        ch_str = (item.get("attributes") or {}).get("chapter")
        parsed = parse_chapter(ch_str)
        if parsed > best_num:
            best_num = parsed
            best_item = item
    if not best_item or best_num[0] < 0:
        return None, None
    attrs = best_item.get("attributes") or {}
    ext_url = attrs.get("externalUrl")
    url = ext_url if ext_url else f"https://mangadex.org/chapter/{best_item['id']}"
    return str(attrs.get("chapter")), url


def resolve_latest(
    entry: dict,
    mu_res: tuple[str | None, str] | None,
    md_res: tuple[str | None, str | None] | None,
    cfg: dict,
) -> tuple[str | None, str | None, str | None]:
    """Pick the highest chapter across sources, preferring MangaDex URL on ties."""
    mu_ch, mu_url = mu_res if mu_res else (None, None)
    md_ch, md_url = md_res if md_res else (None, None)
    mu_num = parse_chapter(mu_ch)
    md_num = parse_chapter(md_ch)

    if md_num[0] >= 0 and md_num >= mu_num and md_url:
        return md_ch, md_url, "mangadex"
    if mu_num[0] >= 0 and mu_ch is not None:
        tpl = entry.get("url_template")
        if tpl is None:
            tpl = cfg.get("fallback_url_template", "")
        if tpl:
            url = build_fallback_url(tpl, entry["title"], mu_ch)
        else:
            url = mu_url or ""
        return mu_ch, url, "mangaupdates"
    return None, None, None


def fetch_entry_latest(entry: dict, cfg: dict) -> dict:
    """Query configured sources for a single library entry safely."""
    mu_res = None
    md_res = None
    errors: list[str] = []
    auto_linked_mu = False

    if entry.get("md_id") and not entry.get("mu_id"):
        try:
            auto_mu = md_get_mu_id(entry["md_id"], cfg)
            if auto_mu:
                entry["mu_id"] = auto_mu
                auto_linked_mu = True
        except Exception as exc:
            errors.append(f"MD-link: {exc}")

    if entry.get("mu_id"):
        try:
            mu_res = mu_latest(int(entry["mu_id"]), cfg)
        except Exception as exc:
            errors.append(f"MU: {exc}")
    if entry.get("md_id"):
        try:
            md_res = md_latest(entry["md_id"], cfg)
        except Exception as exc:
            errors.append(f"MD: {exc}")

    ch, url, src = resolve_latest(entry, mu_res, md_res, cfg)
    is_new = False
    if ch is not None and parse_chapter(ch) > parse_chapter(entry.get("last_read")):
        is_new = True
    return {
        "entry": entry,
        "latest": ch,
        "url": url,
        "source": src,
        "is_new": is_new,
        "auto_linked_mu": auto_linked_mu,
        "errors": errors,
    }


def open_in_browser(url: str, cfg: dict) -> None:
    """Launch URL in configured browser detached, or system default browser."""
    browser = str(cfg.get("browser_cmd") or "").strip()
    if browser:
        subprocess.Popen(
            [browser, url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    else:
        webbrowser.open(url)


def notify(title: str, body: str) -> None:
    """Send desktop notification if notify-send is available."""
    try:
        subprocess.run(
            ["notify-send", "-t", "3000", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except FileNotFoundError:
        pass


def check_all(library: list[dict], cfg: dict) -> list[dict]:
    """Check all tracked entries concurrently and update cached metadata."""
    if not library:
        return []
    workers = min(max(1, int(cfg.get("max_workers", 6))), len(library))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda e: fetch_entry_latest(e, cfg), library))
    changed = False
    for r in results:
        e = r["entry"]
        if r.get("auto_linked_mu"):
            changed = True
        if r["latest"] is not None:
            if (
                e.get("latest_seen") != r["latest"]
                or e.get("latest_source") != r["source"]
                or e.get("latest_url") != r["url"]
            ):
                e["latest_seen"] = r["latest"]
                e["latest_source"] = r["source"]
                e["latest_url"] = r["url"]
                changed = True
    if changed:
        save_library(library)
    return results


def _mark_opened(item: dict, library: list[dict], cfg: dict) -> None:
    if cfg.get("mark_read_on_open", True) and item["latest"] is not None:
        item["entry"]["last_read"] = item["latest"]
        save_library(library)


def cmd_add(args: argparse.Namespace, cfg: dict) -> int:
    query = " ".join(args.query).strip()
    if not query:
        print("Usage: manhwa add <title>", file=sys.stderr)
        return 1

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_mu = pool.submit(mu_search, query, cfg)
        f_md = pool.submit(md_search, query, cfg)
        try:
            mu_hits = f_mu.result()
        except Exception as exc:
            print(f"MangaUpdates search error: {exc}", file=sys.stderr)
            mu_hits = []
        try:
            md_hits = f_md.result()
        except Exception as exc:
            print(f"MangaDex search error: {exc}", file=sys.stderr)
            md_hits = []

    choices = mu_hits + md_hits
    if not choices:
        print(f"No matches found for '{query}'.")
        return 1

    for idx, c in enumerate(choices, 1):
        tag = f"[MU {c['type']}]" if c["source"] == "mu" else "[MD]"
        print(f"{idx:>2}. {tag:<15} {c['title']}")

    raw = input("\nPick 1 number (or 'mu md' like '1 6' to link both, Enter to cancel): ").strip()
    if not raw:
        return 0
    tokens = [t for t in re.split(r"[\s,]+", raw) if t]
    if len(tokens) > 2 or not all(t.isdigit() for t in tokens):
        print("Invalid selection.", file=sys.stderr)
        return 1

    picked = []
    for t in tokens:
        i = int(t)
        if i < 1 or i > len(choices):
            print(f"Index out of range: {i}", file=sys.stderr)
            return 1
        picked.append(choices[i - 1])

    mu_pick = next((p for p in picked if p["source"] == "mu"), None)
    md_pick = next((p for p in picked if p["source"] == "md"), None)
    title = (md_pick or mu_pick)["title"]

    entry: dict = {
        "title": title,
        "mu_id": mu_pick["mu_id"] if mu_pick else (md_pick.get("mu_id") if md_pick else None),
        "md_id": md_pick["md_id"] if md_pick else None,
        "last_read": args.last_read,
        "latest_seen": None,
        "latest_source": None,
        "latest_url": None,
    }
    if args.url_template:
        entry["url_template"] = args.url_template

    res = fetch_entry_latest(entry, cfg)
    entry["latest_seen"] = res["latest"]
    entry["latest_source"] = res["source"]
    entry["latest_url"] = res["url"]
    if entry["last_read"] is None:
        entry["last_read"] = res["latest"] or "0"

    library = load_library()
    library.append(entry)
    save_library(library)
    print(f"Added: {entry['title']} (last_read: {entry['last_read']}, latest: {entry['latest_seen']})")
    return 0


def cmd_check(args: argparse.Namespace, cfg: dict) -> int:
    library = load_library()
    if not library:
        print("Library is empty. Add one with: manhwa add \"<title>\"")
        return 0

    results = check_all(library, cfg)
    for r in results:
        if r["errors"]:
            print(f"[warn] {r['entry']['title']}: {'; '.join(r['errors'])}", file=sys.stderr)

    items = results if args.all else [r for r in results if r["is_new"]]
    if not items:
        print("No new chapters.")
        return 0

    for idx, r in enumerate(items, 1):
        e = r["entry"]
        prefix = "[NEW]" if r["is_new"] else "[OK] "
        src = r["source"] or "-"
        ch_info = f"Ch. {e.get('last_read') or '?'} -> {r['latest'] or '?'}"
        print(f"{idx:>2}. {prefix} {e['title']}  {ch_info}  ({src})")

    if sys.stdin.isatty():
        ans = input("\nOpen # (or 'a' for all, Enter to skip): ").strip().lower()
        if not ans:
            return 0
        to_open: list[dict] = []
        if ans == "a":
            to_open = items
        else:
            for tok in re.split(r"[\s,]+", ans):
                if tok.isdigit() and 1 <= int(tok) <= len(items):
                    to_open.append(items[int(tok) - 1])
        for r in to_open:
            if r["url"]:
                open_in_browser(r["url"], cfg)
                _mark_opened(r, library, cfg)
                print(f"Opened: {r['entry']['title']} ({r['url']})")
    return 0


def cmd_pick(args: argparse.Namespace, cfg: dict) -> int:
    library = load_library()
    if not library:
        notify("manhwa", "Library is empty")
        return 0

    results = check_all(library, cfg)
    items = results if args.all else [r for r in results if r["is_new"]]
    if not items:
        notify("manhwa", "No new chapters")
        return 0

    lines = []
    for r in items:
        e = r["entry"]
        tag = "[NEW]" if r["is_new"] else "[OK]"
        src = "MangaDex" if r["source"] == "mangadex" else "MangaUpdates"
        lines.append(f"{tag} {e['title']}  Ch. {e.get('last_read') or '?'} -> {r['latest'] or '?'}  ({src})")

    proc = subprocess.run(
        cfg["rofi_cmd"],
        input="\n".join(lines) + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    chosen = proc.stdout.strip()
    if proc.returncode != 0 or not chosen:
        return 0

    try:
        idx = lines.index(chosen)
    except ValueError:
        return 1

    r = items[idx]
    if r["url"]:
        open_in_browser(r["url"], cfg)
        _mark_opened(r, library, cfg)
    return 0


def cmd_list(_args: argparse.Namespace, _cfg: dict) -> int:
    library = load_library()
    if not library:
        print("Library is empty.")
        return 0
    for idx, e in enumerate(library, 1):
        srcs = "+".join(s for s in ("MU" if e.get("mu_id") else "", "MD" if e.get("md_id") else "") if s)
        print(
            f"{idx:>2}. {e['title']} | read: {e.get('last_read') or '?'} | "
            f"latest: {e.get('latest_seen') or '?'} | [{srcs}]"
        )
    return 0


def _find_entry_index(library: list[dict], query: str) -> int | None:
    if query.isdigit():
        idx = int(query) - 1
        if 0 <= idx < len(library):
            return idx
    q = query.lower()
    for i, e in enumerate(library):
        if q in e["title"].lower():
            return i
    return None


def cmd_remove(args: argparse.Namespace, _cfg: dict) -> int:
    library = load_library()
    idx = _find_entry_index(library, " ".join(args.query).strip())
    if idx is None:
        print("Series not found.", file=sys.stderr)
        return 1
    removed = library.pop(idx)
    save_library(library)
    print(f"Removed: {removed['title']}")
    return 0


def cmd_read(args: argparse.Namespace, _cfg: dict) -> int:
    library = load_library()
    idx = _find_entry_index(library, args.query.strip())
    if idx is None:
        print("Series not found.", file=sys.stderr)
        return 1
    library[idx]["last_read"] = str(args.chapter)
    save_library(library)
    print(f"Updated {library[idx]['title']} last_read -> {args.chapter}")
    return 0


def run_self_test() -> int:
    """Run built-in unit assertions."""
    assert parse_chapter("120") < parse_chapter("120.1") < parse_chapter("120.5") < parse_chapter("121")
    assert parse_chapter("262") < parse_chapter("320")
    assert parse_chapter(None) == (-1, 0.0)
    assert parse_mu_link("ly5au35") == 47777182673
    assert parse_mu_link("12345") == 12345
    assert parse_mu_link(None) is None

    url = build_fallback_url(
        "https://www.google.com/search?q={title_plus}+chapter+{chapter}",
        "Omniscient Reader",
        "320",
    )
    assert url == "https://www.google.com/search?q=Omniscient+Reader+chapter+320"
    slug_url = build_fallback_url(
        "https://example.com/{title_slug}/ch-{chapter}",
        "Pick Me Up!",
        "132",
    )
    assert slug_url == "https://example.com/pick-me-up/ch-132"

    cfg = dict(DEFAULT_CONFIG)
    entry = {"title": "Omniscient Reader", "last_read": "319"}
    # MD wins on tie
    ch, u, s = resolve_latest(
        entry,
        ("262", "https://mu.example/1"),
        ("262", "https://mangadex.org/chapter/abc"),
        cfg,
    )
    assert (ch, u, s) == ("262", "https://mangadex.org/chapter/abc", "mangadex")
    # MU wins when ahead
    ch, u, s = resolve_latest(
        entry,
        ("320", "https://mu.example/1"),
        ("262", "https://mangadex.org/chapter/abc"),
        cfg,
    )
    assert ch == "320" and s == "mangaupdates" and "Omniscient+Reader+chapter+320" in u

    # Atomic config & library round-trip in isolated temp dir
    old_env = os.environ.get("MANHWA_CONFIG_DIR")
    with tempfile.TemporaryDirectory() as td:
        os.environ["MANHWA_CONFIG_DIR"] = td
        loaded_cfg = load_config()
        assert loaded_cfg["language"] == "en"
        save_library([entry])
        assert load_library() == [entry]
    if old_env is None:
        os.environ.pop("MANHWA_CONFIG_DIR", None)
    else:
        os.environ["MANHWA_CONFIG_DIR"] = old_env

    print("self-test passed")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="manhwa", description="Track manhwa chapter updates")
    p.add_argument("--self-test", action="store_true", help="Run built-in assertions")
    sub = p.add_subparsers(dest="cmd")

    p_chk = sub.add_parser("check", help="Check for new chapters (default)")
    p_chk.add_argument("--all", action="store_true", help="Show all series, not just new")

    p_pick = sub.add_parser("pick", help="Pick new chapters with rofi")
    p_pick.add_argument("--all", action="store_true", help="Show all series in rofi")

    p_add = sub.add_parser("add", help="Search and add a manhwa")
    p_add.add_argument("query", nargs="+", help="Title to search")
    p_add.add_argument("--url-template", default=None, help="Custom fallback URL template")
    p_add.add_argument("--last-read", default=None, help="Initial last read chapter")

    sub.add_parser("list", help="List tracked manhwa")

    p_rem = sub.add_parser("remove", help="Remove a tracked manhwa")
    p_rem.add_argument("query", nargs="+", help="Title substring or index")

    p_read = sub.add_parser("read", help="Set last_read chapter")
    p_read.add_argument("query", help="Title substring or index")
    p_read.add_argument("chapter", help="Chapter number")

    sub.add_parser("gui", help="Launch the GTK desktop GUI")
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.self_test:
        return run_self_test()

    cfg = load_config()
    cmd = args.cmd or "check"
    if cmd == "check":
        if not hasattr(args, "all"):
            args.all = False
        return cmd_check(args, cfg)
    if cmd == "pick":
        return cmd_pick(args, cfg)
    if cmd == "add":
        return cmd_add(args, cfg)
    if cmd == "list":
        return cmd_list(args, cfg)
    if cmd == "remove":
        return cmd_remove(args, cfg)
    if cmd == "read":
        return cmd_read(args, cfg)
    if cmd == "gui":
        import manhwa_gui
        return manhwa_gui.main()
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
