"""Pfade und Einstellungen. Einstellungen liegen als settings.json im Datenordner."""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = APP_DIR / "web"
VOICES_DIR = APP_DIR / "voices"
DATA_DIR = Path(os.environ.get("PODCREATOR_DATA", APP_DIR / "library")).expanduser()
CONTEXT_DIR = DATA_DIR / "contexts"
PODCAST_DIR = DATA_DIR / "podcasts"
SETTINGS_FILE = DATA_DIR / "settings.json"

# Preise Claude Opus 5.5 in USD je Million Tokens (Stand 12/2026, Quelle: platform.claude.com)
PRICE_IN_PER_MTOK = 4.0
PRICE_OUT_PER_MTOK = 20.0

DEFAULTS: dict = {
    # Wer das Skript schreibt: "cli" = Claude-Abo über Claude Code, "api" = Claude mit Anthropic-Schlüssel,
    # "openai" = GPT mit OpenAI-Schlüssel, "qwen" = Qwen mit dem Alibaba-Schlüssel der Stimmen
    "llm_backend": "api",
    "llm_model": "claude-opus-5-5",
    "llm_effort": "medium",
    # Namen der Einträge im macOS-Schlüsselbund. Die Schlüssel selbst stehen nie in einer Datei.
    "keychain_service": "podcast-terminal-anthropic",
    "openai_keychain_service": "podcast-terminal-openai",
    "openai_base_url": "https://api.openai.com/v1",
    "openai_model": "gpt-6.2-sol",
    "qwen_model": "qwen-max",
    # "dashscope" = Qwen-TTS über Alibaba Cloud (in Sekunden fertig)
    # "mlx_clone" = Qwen3-TTS lokal mit den entworfenen deutschen Stimmen aus voices/ (nichts verlässt den Rechner, langsam)
    # "mlx_custom" = Qwen3-TTS lokal mit den mitgelieferten Stimmen (auf Deutsch mit starkem Akzent), "mock" = Testtöne (SIMULIERT)
    "tts_engine": "dashscope",
    "tts_model": "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit",
    "tts_model_clone": "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
    "tts_language": "German",
    "dashscope_keychain_service": "podcast-terminal-qwen",
    "dashscope_host": "https://dashscope-intl.aliyuncs.com",
    # Sprechtempo und Rechenzeit je Audiosekunde, getrennt nach lokal und Cloud; die App führt beides nach jeder Sendung nach
    "words_per_minute": 140,
    "words_per_minute_cloud": 150,
    "tts_rtf": 6.0,
    "tts_rtf_cloud": 0.4,
    "mp3_bitrate": "128k",
    "max_context_chars": 300000,
    "charaktere_zuletzt": [],  # die zwei Figuren, die zuletzt ein Gespräch geführt haben (Kennungen aus der Charakter-Bibliothek)
    # Zuletzt gewählte Stimme, Tempo und Vortragsart fürs Vorlesen eines eigenen Textes
    "vorlesen": {"cloud_voice": "xunanchuan", "local_voice": "jonas", "cloud_rate": 1.0, "stil": ""},
    "hosts": {
        "MARA": {
            "name": "Mara",
            "speaker": "serena",
            "cloud_voice": "longanlingxin",
            "cloud_rate": 1.0,  # Sprechtempo in der Cloud, 1.0 ist das Tempo der Stimme selbst
            "local_voice": "mara",
            "persona": "Warm, bright, engaging female podcast host. Natural, lively conversational delivery with a smile in the voice.",
            "persona_de": "Podcast-Moderatorin im Gespräch unter Freunden: frei gesprochen, nicht vorgelesen, warm und wach, denkt beim Reden mit.",
        },
        "JONAS": {
            "name": "Jonas",
            "speaker": "ryan",
            "cloud_voice": "xunanchuan",
            "cloud_rate": 1.0,
            "local_voice": "jonas",
            "persona": "Friendly, curious male podcast host. Relaxed, natural conversational delivery with dry humor.",
            "persona_de": "Podcast-Moderator im Gespräch unter Freunden: frei gesprochen, nicht vorgelesen, neugierig, trockener Humor, hört zu und hakt ein.",
        },
    },
}


# Die Grundhaltung bis 22.12.2026. Sie ging mit jeder Zeile an die Stimme und bremste sie („ruhig … unaufgeregt“).
# Wer sie nie geändert hat, bekommt beim Laden die neue; eine selbst gesetzte Haltung bleibt.
PERSONA_DE_ALT = {
    "MARA": "Podcast-Moderatorin im ruhigen, natürlichen Gespräch unter Freunden, warm und unaufgeregt.",
    "JONAS": "Podcast-Moderator im ruhigen, natürlichen Gespräch unter Freunden, neugierig, trockener Humor, entspanntes Gesprächstempo.",
}


def is_cloud(settings: dict) -> bool:
    return settings.get("tts_engine") == "dashscope"


def tempo(settings: dict) -> int:
    """Wörter pro Minute der gerade gewählten Sprachausgabe."""
    return int(settings.get("words_per_minute_cloud" if is_cloud(settings) else "words_per_minute", 140))


def rtf(settings: dict) -> float:
    """Rechenzeit je Audiosekunde der gerade gewählten Sprachausgabe."""
    return float(settings.get("tts_rtf_cloud" if is_cloud(settings) else "tts_rtf", 6.0))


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
        merged = _merge(DEFAULTS, stored)
        for name, alt in PERSONA_DE_ALT.items():
            if merged["hosts"].get(name, {}).get("persona_de") == alt:
                merged["hosts"][name]["persona_de"] = DEFAULTS["hosts"][name]["persona_de"]
        return merged


def save_settings(changes: dict) -> dict:
    """Übernimmt nur bekannte Schlüssel und speichert das Ergebnis."""
    current = load_settings()
    allowed = {k: v for k, v in (changes or {}).items() if k in DEFAULTS}
    merged = _merge(current, allowed)
    with _lock:
        ensure_dirs()
        SETTINGS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), "utf-8")
    return merged
