"""Vom Skript zur MP3: jede Zeile sprechen lassen, mit Pausen zusammensetzen, Lautheit angleichen, kodieren."""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from typing import Callable

import numpy as np

from . import audio, config, library, tts

SAMPLE_TEXT = {
    "MARA": "Hallo, ich bin Mara. Schön, dass du da bist! Heute nehmen wir uns ein Thema vor, das mich wirklich überrascht hat.",
    "JONAS": "Und ich bin Jonas. Moment, bevor wir loslegen: Ich habe da eine Frage, die mich seit gestern nicht loslässt.",
}


class Cancelled(Exception):
    pass


def instruct_for(host: dict, regie: str) -> str:
    return " ".join(x for x in (host.get("persona", "").strip(), regie.strip()) if x)


def _plausible(text: str, dur: float) -> bool:
    """Fängt Ausreißer der Synthese ab: viel zu kurzes oder endlos laufendes Audio."""
    expected = max(0.6, len(text) * 0.068)
    return 0.3 * expected <= dur <= 3.0 * expected + 4.0


def synth_line(worker: tts.Worker, text: str, speaker: str, instruct: str, language: str, out: str) -> dict:
    last = None
    for _ in range(2):
        last = worker.synth(text, speaker, instruct, language, out)
        if _plausible(text, last["audio_s"]):
            return last
    return last  # zweimal unplausibel: nehmen, was da ist, statt die Folge zu verlieren


def render(
    ep_id: str,
    settings: dict,
    log: Callable[[str], None],
    progress: Callable[[str, float, float | None], None],
    cancelled: Callable[[], bool],
) -> dict:
    ep = library.load(ep_id)
    hosts = settings["hosts"]
    language = settings.get("tts_language", "German")
    engine = settings.get("tts_engine", "mlx_custom")
    seg_dir = library.ep_dir(ep_id) / "_segments"
    seg_dir.mkdir(exist_ok=True)
    index_file = seg_dir / "index.json"
    index = json.loads(index_file.read_text("utf-8")) if index_file.exists() else {}

    plan = []  # (turn_idx, datei, text, sprecher, instruct, hash)
    for i, turn in enumerate(ep["turns"]):
        host = hosts[turn["sprecher"]]
        ins = instruct_for(host, turn.get("regie", ""))
        for j, chunk in enumerate(audio.split_text(turn["text"])):
            h = hashlib.sha1("|".join((engine, settings.get("tts_model", ""), host["speaker"], ins, language, chunk)).encode()).hexdigest()
            plan.append((i, f"{i:04d}_{j}.wav", chunk, host["speaker"], ins, h))

    todo = [p for p in plan if not (index.get(p[1]) == p[5] and (seg_dir / p[1]).exists())]
    total_chars = sum(len(p[2]) for p in plan) or 1
    done_chars = total_chars - sum(len(p[2]) for p in todo)
    if len(todo) < len(plan):
        log(f"{len(plan) - len(todo)} von {len(plan)} Zeilen liegen schon vor und werden übernommen.")

    t_start = time.time()
    if todo:
        progress("stimmen", done_chars / total_chars, None)
        log("Sprachmodell wird geladen. Auf dem M1 dauert das ein bis zwei Minuten.")
        worker = tts.get_worker(settings)
        if cancelled():
            raise Cancelled()
        log(f"Sprachmodell bereit ({worker.load_s:.0f} s). {len(todo)} Zeilen werden gesprochen.")
        spent_proc = spent_chars = 0.0
        for n, (_i, name, chunk, speaker, ins, h) in enumerate(todo, 1):
            if cancelled():
                raise Cancelled()
            try:
                res = synth_line(worker, chunk, speaker, ins, language, str(seg_dir / name))
            except tts.TTSError:
                if cancelled():
                    raise Cancelled() from None
                raise
            index[name] = h
            index_file.write_text(json.dumps(index), "utf-8")
            done_chars += len(chunk)
            spent_proc += res["proc_s"]
            spent_chars += len(chunk)
            eta = (total_chars - done_chars) * (spent_proc / max(1.0, spent_chars))
            progress("stimmen", done_chars / total_chars, eta)
            if n == 1 or n % 5 == 0 or n == len(todo):
                log(f"Zeile {n} von {len(todo)} gesprochen ({res['audio_s']:.1f} s Audio in {res['proc_s']:.0f} s).")

    # Zusammensetzen
    progress("schnitt", 0.0, None)
    sr = 24000
    pieces: list[np.ndarray] = []
    pos = 0
    prev_text, prev_beat = None, None
    for i, turn in enumerate(ep["turns"]):
        chunks = []
        for p in (p for p in plan if p[0] == i):
            a, sr = audio.read_wav(seg_dir / p[1])
            chunks.append(audio.fade(audio.trim(a, sr), sr))
        if not chunks:
            continue
        joined = chunks[0]
        for c in chunks[1:]:
            joined = np.concatenate([joined, np.zeros(int(0.14 * sr), dtype=np.float32), c])
        joined = audio.level(joined)
        gap = audio.gap_before(prev_text, turn["text"], prev_beat is not None and turn.get("beat") != prev_beat)
        pieces.append(np.zeros(int(gap * sr), dtype=np.float32))
        pos += pieces[-1].size
        turn["start_s"] = round(pos / sr, 2)
        pieces.append(joined)
        pos += joined.size
        turn["ende_s"] = round(pos / sr, 2)
        prev_text, prev_beat = turn["text"], turn.get("beat")
    pieces.append(np.zeros(int(0.5 * sr), dtype=np.float32))
    full = np.concatenate(pieces)
    duration = full.size / sr
    full_wav = seg_dir / "full.wav"
    audio.write_wav(full_wav, full, sr)
    progress("schnitt", 0.4, None)

    old = library.audio_path(ep)
    mp3 = library.ep_dir(ep_id) / (library.slugify(ep["titel"]) + ".mp3")
    audio.to_mp3(full_wav, mp3, ep["titel"], settings.get("mp3_bitrate", "128k"))
    if old and old != mp3:
        old.unlink(missing_ok=True)
    duration = audio.mp3_duration(mp3) or duration

    words = sum(len(t["text"].split()) for t in ep["turns"])
    ep["audio"] = {
        "datei": mp3.name,
        "dauer_s": round(duration, 1),
        "engine": engine,
        "modell": settings.get("tts_model") if engine != "mock" else None,
        "simuliert": engine == "mock",
        "sprecher": {k: v["speaker"] for k, v in hosts.items()},
        "rechenzeit_s": round(time.time() - t_start),
        "woerter_pro_minute": round(words / (duration / 60)) if duration else None,
    }
    library.store(ep)
    library.write_script_md(ep)
    shutil.rmtree(seg_dir, ignore_errors=True)

    # Sprechtempo für künftige Längenplanung nachführen
    if engine != "mock" and ep["audio"]["woerter_pro_minute"]:
        old_wpm = int(settings.get("words_per_minute", 150))
        new_wpm = int(max(110, min(185, round(0.5 * old_wpm + 0.5 * ep["audio"]["woerter_pro_minute"]))))
        changes = {"words_per_minute": new_wpm} if new_wpm != old_wpm else {}
        if len(todo) == len(plan) and duration > 20:  # nur vollständige Läufe sagen etwas über die Rechenzeit
            changes["tts_rtf"] = round(0.5 * float(settings.get("tts_rtf", 4.7)) + 0.5 * (time.time() - t_start) / duration, 2)
        if changes:
            config.save_settings(changes)
    progress("schnitt", 1.0, None)
    m, s = divmod(int(round(duration)), 60)
    log(f"Fertig: {mp3.name}, {m}:{s:02d} Minuten.")
    return ep


def sample(host_key: str, settings: dict, log: Callable[[str], None]) -> str:
    """Kurze Stimmprobe für einen Host; gibt den Dateinamen im Ordner stimmproben zurück."""
    host = settings["hosts"][host_key]
    out_dir = config.DATA_DIR / "stimmproben"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{host_key.lower()}_{host['speaker']}_{int(time.time())}.wav"
    for old in out_dir.glob(f"{host_key.lower()}_*.wav"):
        old.unlink(missing_ok=True)
    log("Sprachmodell wird geladen, falls es noch nicht läuft.")
    worker = tts.get_worker(settings)
    res = synth_line(worker, SAMPLE_TEXT[host_key], host["speaker"], instruct_for(host, "Warm, welcoming, lively."), settings.get("tts_language", "German"), str(out_dir / name))
    a, sr = audio.read_wav(out_dir / name)
    audio.write_wav(out_dir / name, audio.level(audio.trim(a, sr)), sr)
    log(f"Stimmprobe {host['name']} ({host['speaker']}): {res['audio_s']:.1f} s Audio in {res['proc_s']:.0f} s.")
    return name
