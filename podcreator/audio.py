"""Audio-Werkzeuge: WAV lesen und schreiben, Stille kappen, Pegel angleichen, MP3 über ffmpeg."""
from __future__ import annotations

import re
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np


class AudioError(Exception):
    pass


def ffmpeg_path() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if Path(p).exists():
            return p
    try:  # die Mac-App bringt ffmpeg über dieses Paket mit, damit niemand es von Hand installieren muss
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def read_wav(path: str | Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        sr, n, ch, width = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        n = min(n, Path(path).stat().st_size // max(1, ch * width))  # manche Dateien nennen im Kopf eine Platzhalter-Länge
        raw = w.readframes(n)
    if width != 2:
        raise AudioError(f"{path}: nur 16-Bit-WAV wird gelesen.")
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, sr


def write_wav(path: str | Path, a: np.ndarray, sr: int) -> None:
    a = np.clip(a, -1.0, 1.0)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((a * 32767).astype(np.int16).tobytes())


def trim(a: np.ndarray, sr: int, rel_db: float = -38.0, pad_s: float = 0.03) -> np.ndarray:
    """Kappt Stille am Anfang und Ende, gemessen relativ zur lautesten Stelle."""
    if a.size == 0:
        return a
    frame = max(1, int(sr * 0.02))
    n = a.size // frame
    if n < 3:
        return a
    rms = np.sqrt(np.mean(a[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    thresh = rms.max() * (10 ** (rel_db / 20))
    loud = np.where(rms > thresh)[0]
    if loud.size == 0:
        return a
    start = max(0, loud[0] * frame - int(pad_s * sr))
    end = min(a.size, (loud[-1] + 1) * frame + int(pad_s * sr))
    return a[start:end]


def level(a: np.ndarray, target_db: float = -21.0, peak_db: float = -1.5) -> np.ndarray:
    """Bringt eine Zeile auf einheitliche Lautheit, damit beide Stimmen gleich laut sind."""
    if a.size == 0:
        return a
    rms = float(np.sqrt(np.mean(a**2) + 1e-12))
    gain = (10 ** (target_db / 20)) / max(rms, 1e-6)
    peak = float(np.max(np.abs(a))) * gain
    limit = 10 ** (peak_db / 20)
    if peak > limit:
        gain *= limit / peak
    return a * gain


def rms_db(a: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(a**2) + 1e-12) + 1e-12)) if a.size else -120.0


def level_relativ(a: np.ndarray, bezug_db: float, anteil: float = 0.5, grenze_db: float = 3.0, target_db: float = -21.0, peak_db: float = -1.5) -> np.ndarray:
    """Bringt einen Beitrag auf die Lautheit seiner Stimme, lässt ihm aber einen Teil seines Abstands dazu.

    bezug_db ist die Lautheit aller Beiträge dieser Stimme zusammen. Ein leiser gesprochener Beitrag bleibt leiser,
    ein nachdrücklicher lauter: vom Abstand bleibt der Anteil, höchstens grenze_db nach oben und unten.
    Mit level() landete jeder Beitrag auf demselben Pegel, und die Dynamik des Gesprächs war weg."""
    if a.size == 0:
        return a
    eigen = rms_db(a)
    abstand = max(-grenze_db, min(grenze_db, anteil * (eigen - bezug_db)))
    gain = 10 ** ((target_db + abstand - eigen) / 20)
    peak = float(np.max(np.abs(a))) * gain
    limit = 10 ** (peak_db / 20)
    if peak > limit:
        gain *= limit / peak
    return a * gain


def fade(a: np.ndarray, sr: int, ms: float = 8.0) -> np.ndarray:
    n = min(int(sr * ms / 1000), a.size // 2)
    if n > 0:
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
        a = a.copy()
        a[:n] *= ramp
        a[-n:] *= ramp[::-1]
    return a


_KEIN_SATZENDE = re.compile(
    r"(?:^|[\s(])(?:\w|bzw|usw|etc|ca|vgl|Nr|Dr|Prof|ggf|evtl|inkl|zzgl|bspw|sog|Str|Abs|Abb|Kap|Mio|Mrd|Jh|Jhd|St|Hr|Fr|\d{1,2})\.$"
)


def split_text(text: str, max_chars: int = 300) -> list[str]:
    """Teilt lange Beiträge an Satzgrenzen; kurze Stücke bleiben für die Synthese stabiler."""
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []
    sentences = []
    for s in re.split(r"(?<=[.!?…:])\s+", text):
        # nach Abkürzungen ("z. B.", "Dr.", "S. 12") und Ordnungszahlen ("3. Oktober") endet kein Satz
        if sentences and _KEIN_SATZENDE.search(sentences[-1]):
            sentences[-1] = f"{sentences[-1]} {s}"
        else:
            sentences.append(s)
    chunks, cur = [], ""
    for s in sentences:
        while len(s) > max_chars:  # ein einzelner Riesensatz: am Komma oder hart teilen
            cut = s.rfind(", ", 0, max_chars)
            cut = cut + 1 if cut > max_chars // 3 else max_chars
            head, s = s[:cut].strip(), s[cut:].strip()
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if not cur:
            cur = s
        elif len(cur) + 1 + len(s) <= max_chars:
            cur = f"{cur} {s}"
        else:
            chunks.append(cur)
            cur = s
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c]


def gap_before(prev_text: str | None, text: str, new_beat: bool) -> float:
    """Pause vor einem Beitrag in Sekunden: kurze Einwürfe kommen schnell, neue Abschnitte atmen."""
    if prev_text is None:
        return 0.25
    words = len(text.split())
    if words <= 5:
        return 0.05  # Einwürfe sitzen fast auf dem Vorredner
    if new_beat:
        return 0.5
    if prev_text.rstrip().endswith("?"):
        return 0.14
    return 0.22


def to_mp3(
    wav: str | Path, mp3: str | Path, title: str, bitrate: str = "128k",
    artist: str = "Mara & Jonas (KI-Stimmen)", comment: str = "KI-generiert: Skript Claude, Stimmen Qwen3-TTS",
) -> None:
    ff = ffmpeg_path()
    if not ff:
        raise AudioError("ffmpeg wurde nicht gefunden. Installieren mit: brew install ffmpeg")
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav),
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-ar", "44100", "-ac", "1", "-codec:a", "libmp3lame", "-b:a", bitrate,
        "-id3v2_version", "3",
        "-metadata", f"title={title}",
        "-metadata", f"artist={artist}",
        "-metadata", "album=AI Podcast Creator",
        "-metadata", f"comment={comment}",
        str(mp3),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not Path(mp3).exists():
        raise AudioError(f"ffmpeg-Fehler: {r.stderr.strip()[:300]}")


def mp3_duration(mp3: str | Path) -> float | None:
    ff = ffmpeg_path()
    probe = shutil.which("ffprobe") or (str(Path(ff).with_name("ffprobe")) if ff else None)
    if not probe or not Path(probe).exists():
        return None
    r = subprocess.run(
        [probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp3)],
        capture_output=True, text=True,
    )
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None
