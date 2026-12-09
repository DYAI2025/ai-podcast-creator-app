#!/bin/zsh
# Doppelklick startet die App und öffnet sie im Browser. Dieses Fenster offen lassen, solange du sie nutzt.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Erste Einrichtung: Python-Umgebung wird angelegt (einmalig, rund 500 MB) ..."
  command -v uv >/dev/null || { echo "uv fehlt. Installieren mit: brew install uv"; read -k 1; exit 1; }
  uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt || { echo "Einrichtung fehlgeschlagen."; read -k 1; exit 1; }
fi
exec .venv/bin/python -m podcreator "$@"
