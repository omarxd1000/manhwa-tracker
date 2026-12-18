#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"

mkdir -p "$BIN_DIR" "$APP_DIR"
chmod +x "$SCRIPT_DIR/manhwa.py" "$SCRIPT_DIR/manhwa_gui.py"

ln -sf "$SCRIPT_DIR/manhwa.py" "$BIN_DIR/manhwa"
ln -sf "$SCRIPT_DIR/manhwa_gui.py" "$BIN_DIR/manhwa-gui"

cat > "$APP_DIR/manhwa-tracker.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Manhwa Tracker
Comment=Track manhwa chapter updates from MangaUpdates and MangaDex
Exec=$BIN_DIR/manhwa-gui
Icon=$SCRIPT_DIR/manhwa-tracker.svg
Terminal=false
Categories=Utility;Network;
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_DIR" || true
fi

echo "Installed manhwa and manhwa-gui to $BIN_DIR"
