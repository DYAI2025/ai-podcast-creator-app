"""Lokale Stimmen: prüfen, ob sie da sind, und sie auf Wunsch einrichten.

Die lokalen Stimmen brauchen zwei Dinge, die nicht zur Grundausstattung gehören: die Bausteine für Apple-Chips
(mlx-audio) und das Sprachmodell Qwen3-TTS von Hugging Face. Beides wird nur geladen, wenn man es ausdrücklich anstößt.
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from . import config

MODELL_GB = 2.9  # Qwen3-TTS-12Hz-1.7B-Base-8bit, gemessen am 09.12.2026
BAUSTEINE_GB = 0.5
BAUSTEINE = "mlx-audio==0.6.9"


class LokalError(Exception):
    pass


def _hub() -> Path:
    return Path(os.environ.get("HF_HUB_CACHE") or os.path.join(os.environ.get("HF_HOME", os.path.expanduser("~/.cache/huggingface")), "hub"))


def _modell_ordner(model_id: str) -> Path:
    return _hub() / ("models--" + model_id.replace("/", "--"))


def modell_da(model_id: str) -> bool:
    snap = _modell_ordner(model_id) / "snapshots"
    return snap.exists() and any(snap.glob("*/model.safetensors"))


def bausteine_da() -> bool:
    return importlib.util.find_spec("mlx_audio") is not None


def zustand(settings: dict) -> dict:
    moeglich = sys.platform == "darwin" and platform.machine() == "arm64"
    bausteine, modell = bausteine_da(), modell_da(settings["tts_model_clone"])
    def vorlage_da(name: str) -> bool:
        if str(name).startswith("eigen:"):
            from .stimmen import lokale_vorlage

            return lokale_vorlage(name) is not None
        return (config.VOICES_DIR / f"{name}.wav").exists()

    vorlagen = all(vorlage_da(h["local_voice"]) for h in settings["hosts"].values())
    fehlt = (0 if bausteine else BAUSTEINE_GB) + (0 if modell else MODELL_GB)
    return {
        "moeglich": moeglich,  # nur Macs mit Apple-Chip
        "bausteine": bausteine,
        "modell": modell,
        "bereit": moeglich and bausteine and modell and vorlagen,
        "download_gb": round(fehlt, 1),
        # Stimmen entwerfen braucht ein eigenes Modell (VoiceDesign)
        "entwurf": moeglich and bausteine and modell_da(_design_modell()),
        "entwurf_download_gb": round((0 if bausteine else BAUSTEINE_GB) + (0 if modell_da(_design_modell()) else _design_gb()), 1),
    }


def _design_modell() -> str:
    from .stimmen import DESIGN_MODELL

    return DESIGN_MODELL


def _design_gb() -> float:
    from .stimmen import DESIGN_MODELL_GB

    return DESIGN_MODELL_GB


def _uv() -> str | None:
    kandidaten = [os.environ.get("PODCAST_TERMINAL_UV"), shutil.which("uv"), "~/.local/bin/uv", "/opt/homebrew/bin/uv", "/usr/local/bin/uv"]
    for k in kandidaten:
        if k and Path(k).expanduser().exists():
            return str(Path(k).expanduser())
    return None


def _groesse(ordner: Path) -> int:
    total = 0
    for wurzel, _, dateien in os.walk(ordner):
        for d in dateien:
            try:
                total += os.lstat(os.path.join(wurzel, d)).st_size
            except OSError:
                pass
    return total


def richte_ein(settings: dict, say: Callable[[str], None], progress: Callable[[str, float], None], cancelled: Callable[[], bool]) -> None:
    """Lädt, was für die lokalen Stimmen fehlt. Bricht sauber ab, wenn der Auftrag abgebrochen wird."""
    z = zustand(settings)
    if not z["moeglich"]:
        raise LokalError("Lokale Stimmen laufen nur auf Macs mit Apple-Chip.")
    frei = shutil.disk_usage(_hub().parent if _hub().parent.exists() else Path.home()).free / 1e9
    if frei < z["download_gb"] + 2:
        raise LokalError(f"Zu wenig Platz: Gebraucht werden rund {z['download_gb'] + 2:.0f} GB, frei sind {frei:.0f} GB.".replace(".", ","))

    if not z["bausteine"]:
        progress("bausteine", 0.05)
        lade_bausteine(say, cancelled)
    progress("bausteine", 1.0)

    lade_modell(settings["tts_model_clone"], MODELL_GB, say, lambda f: progress("modell", f), cancelled)
    progress("modell", 1.0)
    say("Lokale Stimmen sind eingerichtet.")


def lade_bausteine(say: Callable[[str], None], cancelled: Callable[[], bool]) -> None:
    """Installiert mlx-audio in die Python-Umgebung der App."""
    if bausteine_da():
        return
    uv = _uv()
    befehl = [uv, "pip", "install", "--python", sys.executable, BAUSTEINE] if uv else [sys.executable, "-m", "pip", "install", BAUSTEINE]
    say("Bausteine für die lokalen Stimmen werden geladen (rund 500 MB).")
    r = _lauf(befehl, cancelled, lambda: None)
    if r.returncode != 0:
        raise LokalError("Die Bausteine ließen sich nicht laden: " + (r.stderr or r.stdout or "").strip()[-300:])
    importlib.invalidate_caches()
    if not bausteine_da():
        raise LokalError("Die Bausteine wurden geladen, sind aber nicht auffindbar. Bitte die App neu starten.")


def lade_modell(model_id: str, gb: float, say: Callable[[str], None], progress: Callable[[float], None], cancelled: Callable[[], bool]) -> None:
    """Lädt ein Sprachmodell von Hugging Face in den gemeinsamen Cache, falls es dort noch fehlt."""
    if modell_da(model_id):
        return
    frei = shutil.disk_usage(_hub().parent if _hub().parent.exists() else Path.home()).free / 1e9
    if frei < gb + 2:
        raise LokalError(f"Zu wenig Platz: Gebraucht werden rund {gb + 2:.0f} GB, frei sind {frei:.0f} GB.".replace(".", ","))
    say(f"Sprachmodell {model_id} wird von Hugging Face geladen (rund {str(gb).replace('.', ',')} GB).")
    ordner = _modell_ordner(model_id)
    code = "import sys; from huggingface_hub import snapshot_download; snapshot_download(repo_id=sys.argv[1])"
    umgebung = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
    r = _lauf([sys.executable, "-c", code, model_id], cancelled, lambda: progress(min(0.99, _groesse(ordner) / (gb * 1e9))), umgebung)
    if r.returncode != 0 or not modell_da(model_id):
        raise LokalError("Das Sprachmodell ließ sich nicht laden: " + (r.stderr or "").strip()[-300:])


class Abgebrochen(Exception):
    pass


def _lauf(befehl: list[str], cancelled: Callable[[], bool], takt: Callable[[], None], umgebung: dict | None = None) -> subprocess.CompletedProcess:
    p = subprocess.Popen(befehl, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=umgebung)
    while p.poll() is None:
        if cancelled():
            p.terminate()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
            raise Abgebrochen()
        takt()
        time.sleep(1.0)
    out, err = p.communicate()
    return subprocess.CompletedProcess(befehl, p.returncode, out, err)
