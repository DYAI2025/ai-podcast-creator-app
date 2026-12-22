"""Sprachsynthese über Alibaba Cloud Model Studio (Qwen-TTS). Der Skripttext jeder Zeile geht dafür an den Dienst in Singapur.

Getestet am 09.12.2026 mit dem Endpunkt dashscope-intl.aliyuncs.com; in der Region Frankfurt gibt es die Sprachmodelle nicht.
"""
from __future__ import annotations

import io
import json
import ssl
import time
import urllib.error
import urllib.request
import wave

from . import keychain


def _ssl_context() -> ssl.SSLContext:
    try:  # certifi kommt mit dem anthropic-Paket; damit hängt die Prüfung nicht an den Zertifikaten der Python-Installation
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _post_json(url: str, body: dict, key: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120, context=_ssl_context()) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def _write_clean_wav(raw: bytes, out_path: str) -> float:
    """Alibaba liefert die WAV-Datei mit einer Platzhalter-Länge im Kopf (rund 2 GB). Hier wird sie mit der echten Länge neu geschrieben."""
    with wave.open(io.BytesIO(raw), "rb") as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    frames = frames[: len(frames) - len(frames) % (ch * width)]
    with wave.open(out_path, "wb") as o:
        o.setnchannels(ch)
        o.setsampwidth(width)
        o.setframerate(sr)
        o.writeframes(frames)
    return len(frames) / (ch * width) / sr


def _get_bytes(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=120, context=_ssl_context()) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""

# Stimmen mit Deutsch. "regie": die Stimme nimmt eine Sprechanweisung an (in der Sprache des Textes).
VOICES: dict[str, dict] = {
    "lerche": {"label": "Lerche, deutsche Stimme", "sex": "f", "model": "qwen-audio-3.1-tts-flash", "voice": "qwen-audio-3.1-tts-flash-lerche_de", "regie": True},
    "longanhuan": {"label": "Long An Huan, mehrsprachig", "sex": "f", "model": "qwen-audio-3.1-tts-flash", "voice": "longanhuan_v3.1", "regie": True},
    "longanlingxin": {"label": "Long An Lingxin, mehrsprachig", "sex": "f", "model": "qwen-audio-3.1-tts-flash", "voice": "longanlingxin_v3.1", "regie": True},
    "longanfengyue": {"label": "Long An Fengyue, mehrsprachig", "sex": "f", "model": "qwen-audio-3.1-tts-flash", "voice": "longanfengyue_v3.1", "regie": True},
    "lenn": {"label": "Lenn, deutsche Stimme", "sex": "m", "model": "qwen3-tts-flash", "voice": "Lenn", "regie": False},
    "xunanchuan": {"label": "Xu Nanchuan, mehrsprachig", "sex": "m", "model": "qwen-audio-3.1-tts-flash", "voice": "xunanchuan_v3.1", "regie": True},
}


def nimmt_tags(schluessel: str) -> bool:
    """Emotions- und Geräusch-Tags im Text kennen laut Alibaba nur die Qwen-Audio-Modelle 3.0 und 3.1."""
    v = stimme(schluessel) if schluessel else None
    return bool(v) and str(v.get("model", "")).startswith(("qwen-audio-3.0-", "qwen-audio-3.1-"))


class CloudError(Exception):
    pass


def stimme(schluessel: str) -> dict | None:
    """Mitgelieferte Stimme oder eigene aus der Stimmen-Werkstatt ("eigen:<kennung>")."""
    if schluessel in VOICES:
        return VOICES[schluessel]
    if str(schluessel).startswith("eigen:"):
        from . import stimmen

        return stimmen.cloud_stimme(schluessel)
    return None


def tempo_wert(wert) -> float:
    """Sprechtempo auf den Bereich begrenzen, in dem es noch natürlich klingt."""
    try:
        return round(min(1.2, max(0.75, float(wert))), 2)
    except (TypeError, ValueError):
        return 1.0


class CloudWorker:
    """Gleiche Schnittstelle wie der lokale Synthese-Prozess, nur ohne Modell im Speicher."""

    parallel = 4  # gleichzeitige Anfragen; das Limit des Dienstes liegt bei 180 pro Minute
    load_s = 0.0
    busy = False

    def __init__(self, settings: dict):
        self.engine, self.model = "dashscope", "qwen-cloud"
        self.host = str(settings.get("dashscope_host", "https://dashscope-intl.aliyuncs.com")).rstrip("/")
        service = settings.get("dashscope_keychain_service", "")
        self._key = keychain.read(service)
        if not self._key:
            raise CloudError(f"Kein Alibaba-Schlüssel im Schlüsselbund-Eintrag „{service}“ gefunden.")
        # Sprechtempo je Stimme, wie es bei den Hosts eingestellt ist
        self._rates = {h.get("cloud_voice"): tempo_wert(h.get("cloud_rate")) for h in (settings.get("hosts") or {}).values()}

    def alive(self) -> bool:
        return True

    def kill(self) -> None:
        pass

    def close(self) -> None:
        pass

    def _request(self, voice: dict, text: str, instruct: str, rate: float = 1.0) -> tuple[str, dict]:
        if voice["model"] == "qwen3-tts-flash":
            path = "/api/v1/services/aigc/multimodal-generation/generation"
            body = {"model": voice["model"], "input": {"text": text, "voice": voice["voice"], "language_type": "German"}}
        else:
            path = "/api/v1/services/audio/tts/SpeechSynthesizer"
            inp = {"text": text, "voice": voice["voice"], "format": "wav", "sample_rate": 24000, "language_hints": ["de"]}
            if instruct and voice.get("regie"):
                inp["instruction"] = instruct[:200]
            if rate != 1.0:
                inp["rate"] = rate
            body = {"model": voice["model"], "input": inp}
        return self.host + path, body

    def synth(self, text: str, speaker: str, instruct: str, language: str, out_path: str) -> dict:
        voice = stimme(speaker)
        if not voice:
            raise CloudError(f"Die Cloud-Stimme {speaker!r} gibt es nicht oder sie ist in der Cloud noch nicht bereit.")
        url, body = self._request(voice, text, instruct, self._rates.get(speaker, 1.0))
        t0 = time.time()
        last = ""
        for attempt in range(4):
            try:
                status, data = _post_json(url, body, self._key)
            except (urllib.error.URLError, OSError, ValueError) as exc:  # Netzfehler: noch einmal versuchen
                last = type(exc).__name__
                time.sleep(1.5 * (attempt + 1))
                continue
            if status in (429, 500, 502, 503, 504):
                last = f"HTTP {status}"
                time.sleep(2.0 * (attempt + 1))
                continue
            if status == 401:
                raise CloudError("Alibaba lehnt den Schlüssel ab (401). Für die Sprachmodelle braucht es den Schlüssel der Region Singapur.")
            audio_url = ((data.get("output") or {}).get("audio") or {}).get("url")
            if status != 200 or not audio_url:
                raise CloudError(f"Alibaba-Sprachsynthese meldet HTTP {status}: {str(data.get('message') or data.get('code') or '')[:200]}")
            try:
                wav_status, wav = _get_bytes(audio_url)
            except (urllib.error.URLError, OSError) as exc:
                wav_status, wav, last = 0, b"", type(exc).__name__
            if wav_status != 200 or len(wav) < 1000:
                last = last or f"Audio-Abruf HTTP {wav_status}"
                time.sleep(1.5)
                continue
            try:
                dur = _write_clean_wav(wav, out_path)
            except (wave.Error, EOFError) as exc:
                last = f"Audio unlesbar ({type(exc).__name__})"
                time.sleep(1.5)
                continue
            return {"ok": True, "audio_s": round(dur, 2), "proc_s": round(time.time() - t0, 2)}
        raise CloudError(f"Alibaba-Sprachsynthese nicht erreichbar ({last}).")
