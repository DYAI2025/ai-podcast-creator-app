#!/bin/zsh
# Baut die Mac-App "Podcast-Terminal" und legt sie nach /Applications (anderes Ziel: Ordner als erstes Argument).
#
# Die App ist eine schlanke Hülle mit eigenem Fenster, Menü und Dock-Symbol. Programm, Python-Umgebung und
# Sendungen bleiben in diesem Projektordner. Wird der Ordner verschoben, die App einfach noch einmal bauen.
set -euo pipefail

ROOT="${0:A:h:h}"
ZIEL="${1:-/Applications}/Podcast-Terminal.app"

command -v swiftc >/dev/null || { echo "swiftc fehlt. Installieren mit: xcode-select --install"; exit 1; }
[ -x "$ROOT/.venv/bin/python" ] || { echo "Die Python-Umgebung fehlt. Einmal \"Podcast-Terminal starten.command\" ausführen."; exit 1; }
if pgrep -xq "Podcast-Terminal"; then echo "Die App läuft gerade. Bitte erst beenden."; exit 1; fi

VERSION=$(cd "$ROOT" && .venv/bin/python -c "import podcreator; print(podcreator.__version__)")
BAU=$(mktemp -d)
trap 'rm -rf "$BAU"' EXIT
APP="$BAU/Podcast-Terminal.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O -swift-version 5 -o "$APP/Contents/MacOS/Podcast-Terminal" "$ROOT/macos/PodcastTerminal.swift" -framework Cocoa -framework WebKit

# Ordner der Werkzeuge, die der Server aufruft
PFAD=""
for werkzeug in ffmpeg claude; do
  gefunden=$(command -v "$werkzeug" 2>/dev/null || true)
  [ -n "$gefunden" ] && PFAD="${PFAD:+$PFAD:}${gefunden:h}"
done
sed -e "s|__VERSION__|$VERSION|g" -e "s|__PROJEKT__|$ROOT|g" -e "s|__PFAD__|$PFAD|g" "$ROOT/macos/Info.plist" > "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist" >/dev/null

# Symbol in allen Größen
SATZ="$BAU/AppIcon.iconset"
mkdir "$SATZ"
for g in 16 32 128 256 512; do
  sips -z $g $g "$ROOT/macos/symbol.png" --out "$SATZ/icon_${g}x${g}.png" >/dev/null
  sips -z $((g * 2)) $((g * 2)) "$ROOT/macos/symbol.png" --out "$SATZ/icon_${g}x${g}@2x.png" >/dev/null
done
iconutil -c icns "$SATZ" -o "$APP/Contents/Resources/AppIcon.icns"

codesign --force --sign - "$APP" 2>/dev/null

rm -rf "$ZIEL"
ditto "$APP" "$ZIEL"
touch "$ZIEL"
echo "Installiert: $ZIEL (Version $VERSION, Projekt $ROOT)"
