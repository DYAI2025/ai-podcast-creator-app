"""Sprachsynthese als eigener Prozess: lädt das Modell einmal und spricht dann Zeile für Zeile.

Protokoll: eine JSON-Zeile pro Auftrag auf stdin, eine JSON-Zeile pro Antwort auf stdout.
Auftrag:  {"id": 7, "text": "...", "speaker": "serena", "instruct": "...", "language": "German", "out": "/pfad/x.wav"}
Antwort:  {"id": 7, "ok": true, "audio_s": 6.9, "proc_s": 31.2}  oder  {"id": 7, "ok": false, "error": "..."}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import wave

SAMPLE_RATE = 24000


def write_wav(path: str, audio, sr: int) -> float:
    import numpy as np

    a = np.clip(np.asarray(audio, dtype=np.float32).reshape(-1), -1.0, 1.0)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((a * 32767).astype(np.int16).tobytes())
    return len(a) / sr


class MlxCustomVoice:
    """Qwen3-TTS CustomVoice über mlx-audio: feste Sprecher plus Regieanweisung je Zeile."""

    name = "mlx_custom"

    def __init__(self, model_id: str):
        # Das Modell liegt im lokalen Hugging-Face-Cache; ohne diese Zeile fragt die Bibliothek bei jedem Start das Netz an.
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from mlx_audio.tts.utils import load_model

        self.model = load_model(model_id)
        self.speakers = [s.lower() for s in (self.model.get_supported_speakers() or [])]

    def synth(self, req: dict) -> float:
        import numpy as np

        speaker = str(req["speaker"]).lower()
        if self.speakers and speaker not in self.speakers:
            raise ValueError(f"Sprecher {speaker!r} gibt es in diesem Modell nicht. Vorhanden: {', '.join(self.speakers)}")
        results = list(
            self.model.generate_custom_voice(
                text=req["text"],
                speaker=speaker,
                language=req.get("language") or "German",
                instruct=req.get("instruct") or None,
            )
        )
        if not results:
            raise RuntimeError("Das Modell hat kein Audio geliefert.")
        audio = np.concatenate([np.asarray(r.audio, dtype=np.float32).reshape(-1) for r in results])
        return write_wav(req["out"], audio, getattr(results[0], "sample_rate", SAMPLE_RATE))


class MlxClone:
    """Qwen3-TTS Base über mlx-audio: spricht mit einer Vorlagenstimme aus dem Ordner voices (name.wav plus name.txt mit dem Wortlaut).

    Die Vorlagen wurden einmal mit Qwen3-TTS VoiceDesign als deutsche Stimmen entworfen. So klingt die Stimme über eine ganze Sendung gleich.
    """

    name = "mlx_clone"

    def __init__(self, model_id: str, voices_dir: str):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from mlx_audio.tts.utils import load_model

        self.model = load_model(model_id)
        self.voices_dir = voices_dir
        self.speakers = sorted(f[:-4] for f in os.listdir(voices_dir) if f.endswith(".wav") and os.path.exists(os.path.join(voices_dir, f[:-4] + ".txt")))

    def synth(self, req: dict) -> float:
        import numpy as np

        speaker = str(req["speaker"]).lower()
        if speaker.startswith("eigen:"):  # selbst entworfene oder geklonte Stimme aus der Stimmen-Werkstatt
            from podcreator import stimmen

            vorlage = stimmen.lokale_vorlage(speaker)
            if not vorlage:
                raise ValueError(f"Die eigene Stimme {speaker[6:]!r} hat keine Vorlage mit Wortlaut; lokal lässt sie sich nicht nutzen.")
            ref_audio, ref_text = vorlage
        else:
            if speaker not in self.speakers:
                raise ValueError(f"Für {speaker!r} liegt keine Vorlagenstimme in {self.voices_dir}. Vorhanden: {', '.join(self.speakers) or 'keine'}")
            with open(os.path.join(self.voices_dir, speaker + ".txt"), encoding="utf-8") as f:
                ref_text = f.read().strip()
            ref_audio = os.path.join(self.voices_dir, speaker + ".wav")
        results = list(
            self.model.generate(
                text=req["text"],
                ref_audio=ref_audio,
                ref_text=ref_text,
                lang_code=req.get("language") or "German",
            )
        )
        if not results:
            raise RuntimeError("Das Modell hat kein Audio geliefert.")
        audio = np.concatenate([np.asarray(r.audio, dtype=np.float32).reshape(-1) for r in results])
        return write_wav(req["out"], audio, getattr(results[0], "sample_rate", SAMPLE_RATE))


class MlxDesign:
    """Qwen3-TTS VoiceDesign über mlx-audio: erfindet eine Stimme aus einer Beschreibung (im Feld instruct)."""

    name = "mlx_design"
    speakers: list[str] = []

    def __init__(self, model_id: str):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from mlx_audio.tts.utils import load_model

        self.model = load_model(model_id)

    def synth(self, req: dict) -> float:
        import numpy as np

        if not (req.get("instruct") or "").strip():
            raise ValueError("Zum Entwerfen braucht es eine Beschreibung der Stimme.")
        results = list(self.model.generate_voice_design(text=req["text"], instruct=req["instruct"], language=req.get("language") or "German"))
        if not results:
            raise RuntimeError("Das Modell hat kein Audio geliefert.")
        audio = np.concatenate([np.asarray(r.audio, dtype=np.float32).reshape(-1) for r in results])
        return write_wav(req["out"], audio, getattr(results[0], "sample_rate", SAMPLE_RATE))


class Mock:
    """SIMULIERT: Töne statt Sprache, nur für Tests ohne Modell."""

    name = "mock"
    speakers: list[str] = []

    def synth(self, req: dict) -> float:
        import numpy as np

        dur = max(0.4, len(req["text"]) * 0.06)
        freq = 180.0 + (sum(map(ord, str(req["speaker"]))) % 9) * 35.0
        t = np.arange(int(dur * SAMPLE_RATE)) / SAMPLE_RATE
        tone = 0.25 * np.sin(2 * np.pi * freq * t) * np.minimum(1.0, np.minimum(t, dur - t) * 40)
        pad = np.zeros(int(0.15 * SAMPLE_RATE), dtype=np.float32)
        return write_wav(req["out"], np.concatenate([pad, tone.astype(np.float32), pad]), SAMPLE_RATE)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="mlx_custom")
    ap.add_argument("--model", default="")
    ap.add_argument("--voices", default="")
    args = ap.parse_args()

    # Bibliotheken drucken gern auf stdout. Das Protokoll bekommt deshalb den echten stdout, alles andere geht nach stderr.
    proto = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def send(obj: dict) -> None:
        proto.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proto.flush()

    t0 = time.time()
    try:
        if args.engine == "mock":
            engine = Mock()
        elif args.engine == "mlx_clone":
            engine = MlxClone(args.model, args.voices)
        elif args.engine == "mlx_design":
            engine = MlxDesign(args.model)
        else:
            engine = MlxCustomVoice(args.model)
    except Exception as exc:
        send({"ready": False, "error": f"{type(exc).__name__}: {exc}"[:500]})
        return
    send({"ready": True, "engine": engine.name, "load_s": round(time.time() - t0, 1), "speakers": engine.speakers})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if req.get("cmd") == "quit":
            break
        t = time.time()
        try:
            dur = engine.synth(req)
            send({"id": req.get("id"), "ok": True, "audio_s": round(dur, 2), "proc_s": round(time.time() - t, 2)})
        except Exception as exc:
            send({"id": req.get("id"), "ok": False, "error": f"{type(exc).__name__}: {exc}"[:500]})


if __name__ == "__main__":
    main()
