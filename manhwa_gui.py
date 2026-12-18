#!/usr/bin/env python3
"""Modern dark-mode GTK 3 GUI for manhwa-tracker."""

from concurrent.futures import ThreadPoolExecutor
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import manhwa  # noqa: E402

APP_CSS = b"""
window, dialog, messagedialog {
    background-color: #0b0f19;
    color: #e5e7eb;
}
headerbar {
    background-color: #111827;
    background-image: none;
    border-bottom: 1px solid #273244;
    padding: 6px 10px;
}
headerbar .title {
    color: #f8fafc;
    font-weight: 700;
    font-size: 14px;
}
headerbar .subtitle {
    color: #94a3b8;
    font-size: 11.5px;
}
list, listbox {
    background-color: transparent;
}
row {
    background-color: transparent;
    padding: 0;
}
row:selected {
    background-color: transparent;
}
.card {
    background-color: #111827;
    border: 1px solid #273244;
    border-radius: 10px;
    padding: 12px 16px;
    margin: 4px 0;
}
.card:hover {
    background-color: #1a2234;
    border-color: #334155;
}
.card-new {
    background-color: #111d2b;
    border: 1px solid #1e3a5f;
    border-left: 3px solid #22c55e;
}
.card-new:hover {
    background-color: #152538;
    border-color: #2563eb;
    border-left: 3px solid #4ade80;
}
.pick-row {
    background-color: #111827;
    border: 1px solid #273244;
    border-radius: 8px;
    padding: 9px 12px;
    margin: 3px 0;
}
row:selected .pick-row {
    background-color: #0f2942;
    border-color: #38bdf8;
}
.series-title {
    font-size: 14px;
    font-weight: 700;
    color: #f8fafc;
}
.meta-new {
    font-size: 12.5px;
    font-weight: 600;
    color: #4ade80;
}
.meta-muted {
    font-size: 12.5px;
    color: #94a3b8;
}
.pill {
    font-size: 11px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    background-color: #1e293b;
    color: #94a3b8;
}
.pill-new {
    background-color: #052e16;
    color: #4ade80;
    border: 1px solid #166534;
}
.pill-mu {
    background-color: #1e293b;
    color: #38bdf8;
}
.pill-md {
    background-color: #2e1065;
    color: #c084fc;
}
button.btn-ghost {
    background-color: #1e293b;
    background-image: none;
    border: 1px solid #334155;
    color: #e5e7eb;
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 600;
    font-size: 12.5px;
    box-shadow: none;
}
button.btn-ghost:hover {
    background-color: #273449;
    border-color: #475569;
}
button.btn-primary {
    background-color: #0284c7;
    background-image: none;
    border: 1px solid #38bdf8;
    color: #ffffff;
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 700;
    font-size: 12.5px;
    box-shadow: none;
}
button.btn-primary:hover {
    background-color: #0369a1;
}
button.btn-danger {
    background-color: transparent;
    background-image: none;
    border: 1px solid transparent;
    color: #94a3b8;
    border-radius: 8px;
    padding: 6px 10px;
    font-weight: 700;
    box-shadow: none;
}
button.btn-danger:hover {
    background-color: #450a0a;
    border-color: #ef4444;
    color: #f87171;
}
button.seg-btn {
    background-color: #1e293b;
    background-image: none;
    border: 1px solid #334155;
    color: #94a3b8;
    border-radius: 8px;
    padding: 5px 11px;
    font-weight: 600;
    font-size: 12.5px;
    box-shadow: none;
}
button.seg-active {
    background-color: #0f172a;
    border-color: #38bdf8;
    color: #38bdf8;
}
entry {
    background-color: #111827;
    background-image: none;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 7px 10px;
    color: #f8fafc;
    caret-color: #38bdf8;
}
entry:focus {
    border-color: #38bdf8;
}
.empty-title {
    font-size: 16px;
    font-weight: 700;
    color: #f8fafc;
}
.empty-sub {
    font-size: 13px;
    color: #94a3b8;
}
.status-bar {
    font-size: 12px;
    color: #94a3b8;
}
"""


def _install_css() -> None:
    """Install application CSS on the default screen."""
    screen = Gdk.Screen.get_default()
    if screen is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(APP_CSS)
    Gtk.StyleContext.add_provider_for_screen(
        screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def _add_cls(widget: Gtk.Widget, *names: str) -> None:
    ctx = widget.get_style_context()
    for name in names:
        ctx.add_class(name)


class AddDialog(Gtk.Dialog):
    """Modal dialog to search MangaUpdates/MangaDex and add a series."""

    def __init__(self, parent: Gtk.Window, cfg: dict, on_added) -> None:
        super().__init__(title="Add Manhwa", transient_for=parent, flags=0)
        self.cfg = cfg
        self.on_added = on_added
        self._hits: list[dict] = []
        self._busy = False
        self.set_default_size(640, 460)
        self.set_border_width(12)

        box = self.get_content_area()
        box.set_spacing(10)

        search_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.search_entry = Gtk.Entry()
        self.search_entry.set_placeholder_text("Search title (e.g. Omniscient Reader)...")
        self.search_entry.connect("activate", self._on_search)
        self.search_btn = Gtk.Button(label="Search")
        _add_cls(self.search_btn, "btn-primary")
        self.search_btn.connect("clicked", self._on_search)
        self.spinner = Gtk.Spinner()
        search_row.pack_start(self.search_entry, True, True, 0)
        search_row.pack_start(self.search_btn, False, False, 0)
        search_row.pack_start(self.spinner, False, False, 0)
        box.pack_start(search_row, False, False, 0)

        hint = Gtk.Label(
            label="Select 1 result, or Ctrl+click 1 [MU] + 1 [MD] to link both."
        )
        hint.set_xalign(0.0)
        _add_cls(hint, "meta-muted")
        box.pack_start(hint, False, False, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.listbox)
        box.pack_start(scroll, True, True, 0)

        opts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.last_read_entry = Gtk.Entry()
        self.last_read_entry.set_placeholder_text("Last read ch (optional)")
        self.last_read_entry.set_width_chars(18)
        self.tpl_entry = Gtk.Entry()
        self.tpl_entry.set_placeholder_text("Custom URL template (optional)")
        opts.pack_start(self.last_read_entry, False, False, 0)
        opts.pack_start(self.tpl_entry, True, True, 0)
        box.pack_start(opts, False, False, 0)

        self.status_lbl = Gtk.Label(label="")
        self.status_lbl.set_xalign(0.0)
        _add_cls(self.status_lbl, "status-bar")
        box.pack_start(self.status_lbl, False, False, 0)

        cancel_btn = self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        _add_cls(cancel_btn, "btn-ghost")
        self.add_btn = self.add_button("Add Selected", Gtk.ResponseType.OK)
        _add_cls(self.add_btn, "btn-primary")
        self.connect("response", self._on_response)
        self.show_all()

    def _set_busy(self, busy: bool, msg: str = "") -> None:
        self._busy = busy
        self.search_btn.set_sensitive(not busy)
        self.add_btn.set_sensitive(not busy)
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.status_lbl.set_text(msg)

    def _on_search(self, *_args) -> None:
        query = self.search_entry.get_text().strip()
        if not query or self._busy:
            return
        self._set_busy(True, f"Searching '{query}'...")

        def worker() -> None:
            mu_hits, md_hits, errs = [], [], []
            with ThreadPoolExecutor(max_workers=2) as pool:
                f_mu = pool.submit(manhwa.mu_search, query, self.cfg)
                f_md = pool.submit(manhwa.md_search, query, self.cfg)
                try:
                    mu_hits = f_mu.result()
                except Exception as exc:
                    errs.append(f"MU: {exc}")
                try:
                    md_hits = f_md.result()
                except Exception as exc:
                    errs.append(f"MD: {exc}")
            GLib.idle_add(self._finish_search, mu_hits + md_hits, errs)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_search(self, hits: list[dict], errs: list[str]) -> bool:
        self._hits = hits
        for child in self.listbox.get_children():
            self.listbox.remove(child)

        for idx, h in enumerate(hits):
            row = Gtk.ListBoxRow()
            row.hit_index = idx
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            _add_cls(inner, "pick-row")

            tag = f"MU {h['type']}" if h["source"] == "mu" else "MD"
            pill = Gtk.Label(label=tag)
            _add_cls(pill, "pill", "pill-mu" if h["source"] == "mu" else "pill-md")

            title = Gtk.Label(label=h["title"])
            title.set_xalign(0.0)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            _add_cls(title, "series-title")

            inner.pack_start(pill, False, False, 0)
            inner.pack_start(title, True, True, 0)
            row.add(inner)
            self.listbox.add(row)

        self.listbox.show_all()
        msg = f"Found {len(hits)} results."
        if errs:
            msg += " (" + "; ".join(errs) + ")"
        self._set_busy(False, msg)
        return False

    def _on_response(self, _dlg, response_id: int) -> None:
        if response_id != Gtk.ResponseType.OK:
            self.destroy()
            return
        if self._busy:
            return

        rows = self.listbox.get_selected_rows()
        if not rows or len(rows) > 2:
            self.status_lbl.set_text("Select 1 result, or 1 [MU] + 1 [MD].")
            return

        picked = [self._hits[r.hit_index] for r in rows]
        mu_pick = next((p for p in picked if p["source"] == "mu"), None)
        md_pick = next((p for p in picked if p["source"] == "md"), None)
        if len(picked) == 2 and not (mu_pick and md_pick):
            self.status_lbl.set_text("When selecting 2 rows, pick 1 [MU] and 1 [MD].")
            return

        last_read = self.last_read_entry.get_text().strip() or None
        tpl = self.tpl_entry.get_text().strip() or None
        title = (md_pick or mu_pick)["title"]
        entry = {
            "title": title,
            "mu_id": mu_pick["mu_id"] if mu_pick else (md_pick.get("mu_id") if md_pick else None),
            "md_id": md_pick["md_id"] if md_pick else None,
            "last_read": last_read,
            "latest_seen": None,
            "latest_source": None,
            "latest_url": None,
        }
        if tpl:
            entry["url_template"] = tpl

        self._set_busy(True, f"Fetching latest chapter for {title}...")

        def worker() -> None:
            res = manhwa.fetch_entry_latest(entry, self.cfg)
            entry["latest_seen"] = res["latest"]
            entry["latest_source"] = res["source"]
            entry["latest_url"] = res["url"]
            if entry["last_read"] is None:
                entry["last_read"] = res["latest"] or "0"
            lib = manhwa.load_library()
            lib.append(entry)
            manhwa.save_library(lib)
            GLib.idle_add(self._finish_add, entry)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_add(self, entry: dict) -> bool:
        self._set_busy(False, "")
        self.on_added(entry)
        self.destroy()
        return False


class ManhwaWindow(Gtk.Window):
    """Main modern dark-mode GTK 3 window for Manhwa Tracker."""

    def __init__(self) -> None:
        super().__init__(title="Manhwa Tracker")
        _install_css()
        self.cfg = manhwa.load_config()
        self.library = manhwa.load_library()
        self._checking = False
        self._only_new = False

        self.set_default_size(
            int(self.cfg.get("gui_width", 820)),
            int(self.cfg.get("gui_height", 520)),
        )

        self.header = Gtk.HeaderBar()
        self.header.set_show_close_button(True)
        self.header.set_title("Manhwa Tracker")
        self.set_titlebar(self.header)

        seg_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.all_btn = Gtk.Button(label="All")
        self.new_btn = Gtk.Button(label="New")
        _add_cls(self.all_btn, "seg-btn", "seg-active")
        _add_cls(self.new_btn, "seg-btn")
        self.all_btn.connect("clicked", lambda *_: self._set_filter(False))
        self.new_btn.connect("clicked", lambda *_: self._set_filter(True))
        seg_box.pack_start(self.all_btn, False, False, 0)
        seg_box.pack_start(self.new_btn, False, False, 0)
        self.header.pack_start(seg_box)

        self.add_btn = Gtk.Button(label="+ Add")
        _add_cls(self.add_btn, "btn-primary")
        self.add_btn.connect("clicked", self._on_add)
        self.header.pack_end(self.add_btn)

        self.check_btn = Gtk.Button(label="Refresh")
        _add_cls(self.check_btn, "btn-ghost")
        self.check_btn.connect("clicked", lambda *_: self.start_check())
        self.header.pack_end(self.check_btn)

        self.spinner = Gtk.Spinner()
        self.header.pack_end(self.spinner)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(12)
        root.set_margin_bottom(10)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.add(root)

        self.filter_entry = Gtk.Entry()
        self.filter_entry.set_placeholder_text("Filter library...")
        self.filter_entry.connect("changed", lambda *_: self._populate_cards())
        root.pack_start(self.filter_entry, False, False, 0)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(120)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.listbox)
        self.stack.add_named(scroll, "list")

        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_halign(Gtk.Align.CENTER)
        self.empty_title = Gtk.Label(label="No manhwa tracked yet")
        _add_cls(self.empty_title, "empty-title")
        self.empty_sub = Gtk.Label(label="Click + Add to track series from MangaUpdates or MangaDex.")
        _add_cls(self.empty_sub, "empty-sub")
        empty_add_btn = Gtk.Button(label="+ Add Manhwa")
        _add_cls(empty_add_btn, "btn-primary")
        empty_add_btn.set_halign(Gtk.Align.CENTER)
        empty_add_btn.connect("clicked", self._on_add)
        empty_box.pack_start(self.empty_title, False, False, 0)
        empty_box.pack_start(self.empty_sub, False, False, 0)
        empty_box.pack_start(empty_add_btn, False, False, 0)
        self.stack.add_named(empty_box, "empty")

        root.pack_start(self.stack, True, True, 0)

        self.status_lbl = Gtk.Label(label="")
        self.status_lbl.set_xalign(0.0)
        self.status_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        _add_cls(self.status_lbl, "status-bar")
        root.pack_start(self.status_lbl, False, False, 0)

        self.connect("key-press-event", self._on_key)
        self.connect("destroy", Gtk.main_quit)

        self._populate_cards()
        self._update_header_counts()

        if self.cfg.get("gui_auto_check_on_start", True) and self.library:
            GLib.idle_add(self.start_check)

    def _set_filter(self, only_new: bool) -> None:
        self._only_new = only_new
        self.all_btn.get_style_context().remove_class("seg-active")
        self.new_btn.get_style_context().remove_class("seg-active")
        _add_cls(self.new_btn if only_new else self.all_btn, "seg-active")
        self._populate_cards()

    def _is_entry_new(self, e: dict) -> bool:
        latest = e.get("latest_seen")
        if latest is None:
            return False
        return manhwa.parse_chapter(latest) > manhwa.parse_chapter(e.get("last_read"))

    def _build_card(self, idx: int, e: dict) -> Gtk.ListBoxRow:
        is_new = self._is_entry_new(e)
        last_read = str(e.get("last_read") or "?")
        latest = str(e.get("latest_seen") or "?")
        src_raw = e.get("latest_source") or (
            "MU+MD" if (e.get("mu_id") and e.get("md_id")) else ("MD" if e.get("md_id") else "MU")
        )
        src_label = (
            "MangaDex"
            if src_raw == "mangadex"
            else ("MangaUpdates" if src_raw == "mangaupdates" else src_raw)
        )

        row = Gtk.ListBoxRow()
        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        _add_cls(card, "card", "card-new" if is_new else "card-read")

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title_lbl = Gtk.Label(label=e["title"])
        title_lbl.set_xalign(0.0)
        title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        _add_cls(title_lbl, "series-title")

        meta_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ch_text = f"Ch. {last_read} -> {latest}" if is_new else f"Ch. {last_read}"
        ch_lbl = Gtk.Label(label=ch_text)
        _add_cls(ch_lbl, "meta-new" if is_new else "meta-muted")
        meta_row.pack_start(ch_lbl, False, False, 0)

        if is_new:
            new_pill = Gtk.Label(label="NEW")
            _add_cls(new_pill, "pill", "pill-new")
            meta_row.pack_start(new_pill, False, False, 0)

        src_pill = Gtk.Label(label=src_label)
        _add_cls(src_pill, "pill")
        meta_row.pack_start(src_pill, False, False, 0)

        left.pack_start(title_lbl, False, False, 0)
        left.pack_start(meta_row, False, False, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions.set_valign(Gtk.Align.CENTER)

        open_lbl = f"Open Ch. {latest}" if is_new else "Open"
        open_btn = Gtk.Button(label=open_lbl)
        _add_cls(open_btn, "btn-primary" if is_new else "btn-ghost")
        open_btn.connect("clicked", lambda *_, i=idx: self._open_index(i))
        actions.pack_start(open_btn, False, False, 0)

        if is_new:
            read_btn = Gtk.Button(label="Mark read")
            _add_cls(read_btn, "btn-ghost")
            read_btn.connect("clicked", lambda *_, i=idx: self._mark_index_read(i))
            actions.pack_start(read_btn, False, False, 0)

        rm_btn = Gtk.Button(label="×")
        rm_btn.set_tooltip_text("Remove from tracker")
        _add_cls(rm_btn, "btn-danger")
        rm_btn.connect("clicked", lambda *_, i=idx: self._remove_index(i))
        actions.pack_start(rm_btn, False, False, 0)

        card.pack_start(left, True, True, 0)
        card.pack_end(actions, False, False, 0)
        row.add(card)
        return row

    def _populate_cards(self) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)

        query = self.filter_entry.get_text().strip().lower()
        indexed = list(enumerate(self.library))
        indexed.sort(key=lambda pair: (not self._is_entry_new(pair[1]), pair[1]["title"].lower()))

        shown = 0
        for idx, e in indexed:
            if self._only_new and not self._is_entry_new(e):
                continue
            if query and query not in e["title"].lower():
                continue
            self.listbox.add(self._build_card(idx, e))
            shown += 1

        self.listbox.show_all()
        self.filter_entry.set_visible(bool(self.library))

        if shown == 0:
            if not self.library:
                self.empty_title.set_text("No manhwa tracked yet")
                self.empty_sub.set_text("Click + Add to track series from MangaUpdates or MangaDex.")
            elif self._only_new:
                self.empty_title.set_text("All caught up")
                self.empty_sub.set_text("No unread chapters right now.")
            else:
                self.empty_title.set_text("No matches")
                self.empty_sub.set_text("Try a different filter.")
            self.stack.set_visible_child_name("empty")
        else:
            self.stack.set_visible_child_name("list")

        self._update_header_counts()

    def _update_header_counts(self, note: str = "") -> None:
        total = len(self.library)
        new_cnt = sum(1 for e in self.library if self._is_entry_new(e))
        self.header.set_subtitle(f"{total} tracked, {new_cnt} new")
        if note:
            self.status_lbl.set_text(note)

    def start_check(self) -> bool:
        if self._checking:
            return False
        if not self.library:
            self._update_header_counts("Library empty — click + Add")
            return False
        self._checking = True
        self.check_btn.set_sensitive(False)
        self.spinner.start()
        self.status_lbl.set_text("Checking MangaUpdates & MangaDex...")

        def worker() -> None:
            lib = manhwa.load_library()
            results = manhwa.check_all(lib, self.cfg)
            GLib.idle_add(self._finish_check, lib, results)

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _finish_check(self, lib: list[dict], results: list[dict]) -> bool:
        self.library = lib
        self._checking = False
        self.check_btn.set_sensitive(True)
        self.spinner.stop()
        self._populate_cards()
        errs = [f"{r['entry']['title']}: {'; '.join(r['errors'])}" for r in results if r["errors"]]
        self._update_header_counts("Errors: " + " | ".join(errs) if errs else "Check complete")
        return False

    def _on_add(self, *_args) -> None:
        AddDialog(self, self.cfg, self._on_entry_added)

    def _on_entry_added(self, entry: dict) -> None:
        self.library = manhwa.load_library()
        self._populate_cards()
        self._update_header_counts(f"Added {entry['title']}")

    def _open_index(self, idx: int) -> None:
        e = self.library[idx]
        url = e.get("latest_url")
        if not url and e.get("latest_seen"):
            url = manhwa.build_fallback_url(
                e.get("url_template") or self.cfg["fallback_url_template"],
                e["title"],
                str(e["latest_seen"]),
            )
        if not url:
            self._update_header_counts("No URL available yet — click Refresh")
            return
        manhwa.open_in_browser(url, self.cfg)
        if self.cfg.get("mark_read_on_open", True) and e.get("latest_seen") is not None:
            e["last_read"] = e["latest_seen"]
            manhwa.save_library(self.library)
            self._populate_cards()
        self._update_header_counts(f"Opened {e['title']}")

    def _mark_index_read(self, idx: int) -> None:
        e = self.library[idx]
        if e.get("latest_seen") is None:
            return
        e["last_read"] = e["latest_seen"]
        manhwa.save_library(self.library)
        self._populate_cards()
        self._update_header_counts(f"Marked {e['title']} read at Ch. {e['last_read']}")

    def _remove_index(self, idx: int) -> None:
        title = self.library[idx]["title"]
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"Remove '{title}' from tracker?",
        )
        resp = dlg.run()
        dlg.destroy()
        if resp == Gtk.ResponseType.YES:
            self.library.pop(idx)
            manhwa.save_library(self.library)
            self._populate_cards()
            self._update_header_counts(f"Removed {title}")

    def _on_key(self, _widget, event) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if event.keyval == Gdk.KEY_F5 or (ctrl and event.keyval == Gdk.KEY_r):
            self.start_check()
            return True
        if ctrl and event.keyval == Gdk.KEY_n:
            self._on_add()
            return True
        return False


def main() -> int:
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
    win = ManhwaWindow()
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
