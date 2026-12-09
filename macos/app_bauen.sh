#!/bin/zsh
# Baut die Mac-App "Podcast-Terminal".
#
#   macos/app_bauen.sh                          Entwicklerfassung nach /Applications
#   macos/app_bauen.sh <Ordner>                 Entwicklerfassung in einen anderen Ordner
#   macos/app_bauen.sh --verteilbar <Ordner>    eigenständige Fassung zum Weitergeben, als App und als ZIP
#
# Entwicklerfassung: schlanke Hülle, Programm und Sendungen bleiben in diesem Projektordner.
# Eigenständige Fassung: Das Programm steckt in der App, dazu das Werkzeug uv. Beim ersten Start lädt die App
# Python und die Bausteine aus requirements-app.txt; die Sendungen liegen unter ~/Library/Application Support/Podcast-Terminal.
set -euo pipefail

ROOT="${0:A:h:h}"
VERTEILBAR=0
if [ "${1:-}" = "--verteilbar" ]; then
  VERTEILBAR=1
  ZIELORDNER="${2:?Bitte einen Zielordner angeben: macos/app_bauen.sh --verteilbar <Ordner>}"
else
  ZIELORDNER="${1:-/Applications}"
fi
ZIEL="$ZIELORDNER/Podcast-Terminal.app"

command -v swiftc >/dev/null || { echo "swiftc fehlt. Installieren mit: xcode-select --install"; exit 1; }
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/podcreator/__init__.py")
BAU=$(mktemp -d)
trap 'rm -rf "$BAU"' EXIT
APP="$BAU/Podcast-Terminal.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O -swift-version 5 -o "$APP/Contents/MacOS/Podcast-Terminal" "$ROOT/macos/PodcastTerminal.swift" -framework Cocoa -framework WebKit

PROJEKT="$ROOT"
PFAD=""
if [ $VERTEILBAR = 1 ]; then
  PROJEKT=""
  UV=$(command -v uv || true)
  [ -n "$UV" ] || { echo "uv fehlt. Es wird in die App gepackt. Installieren mit: brew install uv"; exit 1; }
  mkdir -p "$APP/Contents/Resources/app" "$APP/Contents/Resources/lizenzen"
  for teil in podcreator web voices requirements-app.txt; do cp -R "$ROOT/$teil" "$APP/Contents/Resources/app/"; done
  find "$APP/Contents/Resources/app" \( -name "__pycache__" -o -name ".DS_Store" \) -prune -exec rm -rf {} +
  cp "$UV" "$APP/Contents/Resources/uv"
  cp "$ROOT/LICENSE" "$ROOT/DRITTANBIETER.md" "$ROOT"/macos/lizenzen/* "$APP/Contents/Resources/lizenzen/"
else
  [ -x "$ROOT/.venv/bin/python" ] || { echo "Die Python-Umgebung fehlt. Einmal \"Podcast-Terminal starten.command\" ausführen."; exit 1; }
  if pgrep -xq "Podcast-Terminal"; then echo "Die App läuft gerade. Bitte erst beenden."; exit 1; fi
  # Ordner der Werkzeuge, die der Server aufruft
  for werkzeug in ffmpeg claude; do
    gefunden=$(command -v "$werkzeug" 2>/dev/null || true)
    [ -n "$gefunden" ] && PFAD="${PFAD:+$PFAD:}${gefunden:h}"
  done
fi
sed -e "s|__VERSION__|$VERSION|g" -e "s|__PROJEKT__|$PROJEKT|g" -e "s|__PFAD__|$PFAD|g" "$ROOT/macos/Info.plist" > "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist" >/dev/null

# Symbol in allen Größen
SATZ="$BAU/AppIcon.iconset"
mkdir "$SATZ"
for g in 16 32 128 256 512; do
  sips -z $g $g "$ROOT/macos/symbol.png" --out "$SATZ/icon_${g}x${g}.png" >/dev/null
  sips -z $((g * 2)) $((g * 2)) "$ROOT/macos/symbol.png" --out "$SATZ/icon_${g}x${g}@2x.png" >/dev/null
done
iconutil -c icns "$SATZ" -o "$APP/Contents/Resources/AppIcon.icns"

# Ohne Apple-Entwicklerkonto nur eine lokale Signatur. Auf fremden Macs meldet sich deshalb beim ersten Öffnen der Gatekeeper.
codesign --force --deep --sign - "$APP" 2>/dev/null

mkdir -p "$ZIELORDNER"
rm -rf "$ZIEL"
ditto "$APP" "$ZIEL"
touch "$ZIEL"
if [ $VERTEILBAR = 1 ]; then
  ZIP="$ZIELORDNER/Podcast-Terminal-$VERSION-mac-arm64.zip"
  rm -f "$ZIP"
  # Ohne Zusatzattribute packen: Sonst legt ditto zu jeder Datei eine "._"-Begleitdatei ins Archiv,
  # die beim Entpacken mit unzip in der App landet und deren Signatur ungültig macht.
  ditto -c -k --norsrc --noextattr --noqtn --keepParent "$ZIEL" "$ZIP"
  echo "Eigenständige Fassung: $ZIEL"
  echo "Zum Weitergeben:       $ZIP ($(du -h "$ZIP" | cut -f1 | tr -d ' '))"
else
  echo "Installiert: $ZIEL (Version $VERSION, Projekt $ROOT)"
fi
