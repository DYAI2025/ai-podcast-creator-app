"""Start: python -m podcreator [--port 8791] [--no-browser] [--mit-app]

Ist der Port belegt, nimmt die App den nächsten freien. Läuft sie schon, öffnet ein zweiter Start nur das Fenster.
Mit --mit-app gehört der Server zum Fenster der Mac-App und endet, sobald sie nicht mehr läuft.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from . import __version__, config

DEFAULT_PORT = 8791


def _running_instance() -> str | None:
    f = config.DATA_DIR / ".server.json"
    try:
        port = json.loads(f.read_text("utf-8"))["port"]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as r:
            if json.loads(r.read()).get("version"):
                return f"http://127.0.0.1:{port}/"
    except Exception:
        return None
    return None


def _free_port(start: int) -> int:
    for port in range(start, start + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"Zwischen {start} und {start + 39} ist kein Port frei.")


def _ende_mit_elternprozess() -> None:
    """Die Mac-App startet den Server als Kindprozess. Endet sie, auch durch Absturz, soll kein Server übrig bleiben."""
    eltern = os.getppid()

    def wache() -> None:
        while True:
            time.sleep(2)
            if os.getppid() != eltern:
                os.kill(os.getpid(), signal.SIGTERM)
                return

    threading.Thread(target=wache, daemon=True).start()


def main() -> None:
    ap = argparse.ArgumentParser(description="AI Podcast Creator")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--mit-app", action="store_true", help="Server gehört zum Fenster der Mac-App und endet mit ihr")
    args = ap.parse_args()
    config.ensure_dirs()

    url = _running_instance()
    if url:
        print(f"AI Podcast Creator läuft bereits unter {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return

    port = _free_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    (config.DATA_DIR / ".server.json").write_text(json.dumps({"port": port, "pid": os.getpid(), "version": __version__}), "utf-8")
    print(f"AI Podcast Creator {__version__} läuft unter {url}\nDaten: {config.DATA_DIR}\nBeenden mit Ctrl+C.")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    if args.mit_app:
        _ende_mit_elternprozess()
    uvicorn.run("podcreator.server:app", host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
