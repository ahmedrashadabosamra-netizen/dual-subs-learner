#!/usr/bin/env bash
# Adds "Dual Subs Learner" to the Ubuntu / Linux app menu (and the desktop, if there is one).
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"
cat > "$APPS/dual-subs-learner.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Dual Subs Learner
Comment=Learn English from videos with dual subtitles
Exec=bash -c 'cd "$DIR" && ./run.sh'
Icon=$DIR/app/static/icon.svg
Terminal=true
Categories=Education;
DESKTOP
chmod +x "$APPS/dual-subs-learner.desktop"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$DESKTOP_DIR" ]; then
  cp "$APPS/dual-subs-learner.desktop" "$DESKTOP_DIR/"
  chmod +x "$DESKTOP_DIR/dual-subs-learner.desktop"
  gio set "$DESKTOP_DIR/dual-subs-learner.desktop" metadata::trusted true 2>/dev/null || true
fi
echo "Done. Look for 'Dual Subs Learner' in your apps menu."
