"""Pfade und Einstellungen. Einstellungen liegen als settings.json im Datenordner."""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = APP_DIR / "web"
DATA_DIR = Path(os.environ.get("PODCREATOR_DATA", APP_DIR / "library")).expanduser()
CONTEXT_DIR = DATA_DIR / "contexts"
PODCAST_DIR = DATA_DIR / "podcasts"
SETTINGS_FILE = DATA_DIR / "settings.json"

# Preise Claude Opus 5.5 in USD je Million Tokens (Stand 12/2026, Quelle: platform.claude.com)
PRICE_IN_PER_MTOK = 4.0
PRICE_OUT_PER_MTOK = 20.0

DEFAULTS: dict = {
    "llm_backend": "api",  # "api" = Anthropic-API mit Schlüssel aus dem Schlüsselbund, "cli" = Claude-Abo über die claude-CLI
    "llm_model": "claude-opus-5-5",
    "llm_effort": "medium",
    "keychain_service": "destill-anthropic-api-key",
    "tts_engine": "mlx_custom",  # "mlx_custom" = Qwen3-TTS lokal, "mock" = Testtöne (SIMULIERT)
    "tts_model": "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit",
    "tts_language": "German",
    "words_per_minute": 140,
    "tts_rtf": 4.7,  # Rechenzeit je Audiosekunde, gemessen auf dem M1 am 09.12.2026; wird nach jeder Folge nachgeführt
    "mp3_bitrate": "128k",
    "max_context_chars": 300000,
    "hosts": {
        "MARA": {
            "name": "Mara",
            "speaker": "serena",
            "persona": "Warm, bright, engaging female podcast host. Natural, lively conversational delivery with a smile in the voice.",
        },
        "JONAS": {
            "name": "Jonas",
            "speaker": "ryan",
            "persona": "Friendly, curious male podcast host. Relaxed, natural conversational delivery with dry humor.",
        },
    },
}

_lock = threading.Lock()


def ensure_dirs() -> None:
    for d in (DATA_DIR, CONTEXT_DIR, PODCAST_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings() -> dict:
    with _lock:
        stored = {}
        if SETTINGS_FILE.exists():
            try:
                stored = json.loads(SETTINGS_FILE.read_text("utf-8"))
            except (OSError, ValueError):
                stored = {}
        return _merge(DEFAULTS, stored)


def save_settings(changes: dict) -> dict:
    """Übernimmt nur bekannte Schlüssel und speichert das Ergebnis."""
    current = load_settings()
    allowed = {k: v for k, v in (changes or {}).items() if k in DEFAULTS}
    merged = _merge(current, allowed)
    with _lock:
        ensure_dirs()
        SETTINGS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), "utf-8")
    return merged
