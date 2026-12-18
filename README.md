# manhwa-tracker

Lightweight CLI, `rofi` picker, and native GTK 3 desktop tracker for manhwa chapter updates using the public **MangaUpdates** and **MangaDex** APIs.

## Features

- **Zero external Python dependencies** for the CLI and `rofi` picker (Python 3 stdlib only).
- **Combined MangaUpdates + MangaDex tracking:** Prefers direct MangaDex chapter links when available, and automatically links MangaUpdates IDs from MangaDex metadata when a series has no hosted English chapters on MangaDex.
- **Native dark-mode GTK 3 GUI:** Card-based layout with unread highlights, `All` / `New` filters, live search, and inline `Open` / `Mark read` / `Remove` actions.
- **Zero idle RAM:** Runs on demand — no background daemon required.

## Requirements

- **Python 3.10+**
- Optional (for `manhwa pick`): `rofi` and `notify-send` (`libnotify-bin`)
- Optional (for `manhwa gui`): `python3-gi` and GTK 3 (`gir1.2-gtk-3.0`)

## Install

```bash
git clone https://github.com/omarxd1000/manhwa-tracker.git
cd manhwa-tracker
./install.sh
```

This symlinks `manhwa` and `manhwa-gui` into `~/.local/bin` and registers the desktop entry in `~/.local/share/applications`.

## Usage

```bash
manhwa add "Omniscient Reader"   # Search MU + MD and add a series
manhwa                           # Check all tracked series in parallel
manhwa check --all               # Show all series, including caught-up ones
manhwa pick                      # Open new chapters via rofi menu
manhwa gui                       # Launch the GTK 3 desktop app (or run manhwa-gui)
manhwa list                      # List tracked series and progress
manhwa read "Omniscient" 320     # Set last_read chapter manually
manhwa remove "Omniscient"       # Remove a series
manhwa --self-test               # Run built-in unit assertions
```

## Configuration

On first run, a config file is created at `~/.config/manhwa-tracker/config.json`:

| Key | Default | Description |
|---|---|---|
| `browser_cmd` | `""` | Browser binary path (empty = system default browser) |
| `rofi_cmd` | `["rofi", "-dmenu", "-i", "-p", "manhwa"]` | Command used by `manhwa pick` |
| `language` | `"en"` | MangaDex chapter translation language |
| `timeout_sec` | `10` | HTTP request timeout in seconds |
| `max_workers` | `6` | Concurrent API workers |
| `fallback_url_template` | Google search query | URL template used when opening MangaUpdates-only updates |
| `mark_read_on_open` | `true` | Automatically update `last_read` when opening a chapter |
| `gui_width` / `gui_height` | `820` / `520` | Default GTK window size |
| `gui_auto_check_on_start` | `true` | Automatically refresh on GUI startup |

`fallback_url_template` supports `{title}`, `{title_plus}`, `{title_slug}`, and `{chapter}`.

## License

MIT
