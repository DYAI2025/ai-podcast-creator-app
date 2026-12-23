"""Vom Skript zur MP3: jede Zeile sprechen lassen, mit Pausen zusammensetzen, Lautheit angleichen, kodieren."""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable

import numpy as np

from . import audio, cloud_tts, config, library, regie, tts

SAMPLE_TEXT = {
    "MARA": "Hallo, ich bin Mara. Schön, dass du da bist! Heute nehmen wir uns ein Thema vor, das mich wirklich überrascht hat.",
    "JONAS": "Und ich bin Jonas. Moment, bevor wir loslegen: Ich habe da eine Frage, die mich seit gestern nicht loslässt.",
}


class Cancelled(Exception):
    pass


def voice_for(host: dict, settings: dict) -> str:
    engine = settings.get("tts_engine")
    return host.get({"dashscope": "cloud_voice", "mlx_clone": "local_voice"}.get(engine, "speaker"), "")


def instruct_for(host: dict, regie: str, settings: dict, regie_lang: str) -> str:
    """Sprechanweisung aus Grundhaltung des Hosts plus Regie der Zeile.

    Die Cloud-Stimmen erwarten die Anweisung in der Sprache des Textes (Deutsch), das lokale Modell auf Englisch.
    Passt die Sprache der Regie nicht zur Sprachausgabe, bleibt nur die Grundhaltung.
    """
    if settings.get("tts_engine") == "mlx_clone":
        return ""  # die Vorlagenstimmen nehmen keine Anweisung an
    want = "de" if config.is_cloud(settings) else "en"
    persona = host.get("persona_de" if want == "de" else "persona", "").strip()
    regie = regie.strip() if regie_lang == want else ""
    if persona and regie and len(persona) + len(regie) + 1 > 200:  # der Dienst nimmt 200 Zeichen; die Regie der Zeile soll nicht abgeschnitten werden
        persona = persona[: max(0, 200 - len(regie) - 2)].rstrip(" ,;") + "."
    return " ".join(x for x in (persona, regie) if x)


def _erwartet(text: str) -> float:
    """Erwartete Länge in Sekunden: Wortlaut ohne Tags, dazu gut eine Sekunde je Geräusch-Tag."""
    return max(0.6, len(regie.ohne_tags(text)) * 0.068) + 1.2 * regie.geraeusche_in(text)


def _plausible(text: str, dur: float) -> bool:
    """Fängt Ausreißer der Synthese ab: viel zu kurzes oder endlos laufendes Audio."""
    expected = _erwartet(text)
    return 0.3 * expected <= dur <= 3.0 * expected + 4.0


def _abweichung(text: str, dur: float) -> float:
    return abs(math.log(max(dur, 0.01) / _erwartet(text)))


def synth_line(worker, text: str, speaker: str, instruct: str, language: str, out: str, ersatz: tuple = ()) -> dict:
    """Spricht eine Zeile. Ist das Ergebnis unplausibel (etwa zwei Minuten Lautieren statt drei Sekunden Sprache),
    wird neu gesprochen: zuerst genauso, dann mit den Ersatz-Fassungen (Text ohne Tags, nur Grundhaltung, ohne Anweisung).
    Ein Ersatz ist eine Anweisung oder ein Paar (Text, Anweisung). Klappt keiner, bleibt der Versuch,
    dessen Länge am besten zum Text passt."""
    fassungen = [(text, instruct), (text, instruct)]
    for e in ersatz:
        f = tuple(e) if isinstance(e, (tuple, list)) else (text, e)
        if f not in fassungen:
            fassungen.append(f)
    versuche = []
    for k, (txt, ins) in enumerate(fassungen):
        ziel = out if k == 0 else f"{out}.v{k}.wav"
        try:
            res = worker.synth(txt, speaker, ins, language, ziel)
        except cloud_tts.CloudError as exc:
            raise tts.TTSError(str(exc)) from exc
        versuche.append((ziel, res, txt))
        if _plausible(txt, res["audio_s"]):
            break
    ziel, res, _ = min(versuche, key=lambda v: _abweichung(v[2], v[1]["audio_s"]))
    if ziel != out:
        shutil.move(ziel, out)
    for z, _, _ in versuche:
        if z != out:
            Path(z).unlink(missing_ok=True)
    return res


def render(
    ep_id: str,
    settings: dict,
    log: Callable[[str], None],
    progress: Callable[[str, float, float | None], None],
    cancelled: Callable[[], bool],
) -> dict:
    ep = library.load(ep_id)
    lesung = ep.get("art") == "vorlesen"
    hosts = dict(settings["hosts"])
    if lesung:
        hosts["LESER"] = ep["vorleser"]
        # Sprechtempo der gewählten Vorlesestimme gilt, auch wenn ein Host dieselbe Stimme nutzt
        settings = {**settings, "hosts": hosts}
    if not lesung and ep.get("besetzung"):
        # Zwei Figuren aus der Charakter-Bibliothek: Jede bringt Namen, Klang und, wenn zugewiesen, ihre Stimme mit Tempo mit.
        from . import charaktere

        for platz, eintrag in ep["besetzung"].items():
            if platz in hosts:
                hosts[platz] = charaktere.host(eintrag, hosts[platz])
        settings = {**settings, "hosts": hosts}
    language = settings.get("tts_language", "German")
    engine = settings.get("tts_engine", "mlx_custom")
    cloud = config.is_cloud(settings)
    regie_lang = ep.get("regie_sprache", "en")
    seg_dir = library.ep_dir(ep_id) / "_segments"
    seg_dir.mkdir(exist_ok=True)
    index_file = seg_dir / "index.json"
    index = json.loads(index_file.read_text("utf-8")) if index_file.exists() else {}

    plan = []  # (turn_idx, datei, text, stimme, instruct, hash, ersatz)
    for i, turn in enumerate(ep["turns"]):
        host = hosts[turn["sprecher"]]
        voice = voice_for(host, settings)
        # Tags im Text nur, wo die Stimme sie kennt (Qwen-Audio-Modelle in der Cloud) und sie zum Wortlaut passen
        # (welche Tags hineindürfen, entscheidet sich vorher: ruhige Auswahl beim Erzeugen, ganze Liste im Feinschnitt von Hand)
        getaggt = regie.tags_pruefen(turn.get("stimme", ""), turn["text"], max_geraeusche=99, alle=True) if cloud and cloud_tts.nimmt_tags(voice) else ""
        stuecke = regie.tags_fortfuehren(audio.split_text(getaggt)) if getaggt else audio.split_text(turn["text"])
        for j, chunk in enumerate(stuecke):
            if not re.search(r"[^\W_]", regie.ohne_tags(chunk)):  # nur Zeichen ohne Laut (etwa "---"): die Stimme lehnt so etwas ab
                continue
            sauber = regie.ohne_tags(chunk)
            # lange Beiträge werden geteilt; die Betonung eines Wortes gilt nur für das Stück, in dem es steht
            ins = instruct_for(host, regie.fuer_stimme(turn.get("regie", ""), sauber), settings, regie_lang)
            grund = instruct_for(host, "", settings, regie_lang)
            ersatz = ((sauber, ins), (sauber, grund), (sauber, "")) if sauber != chunk else (grund, "")
            tempo = str(cloud_tts.tempo_wert(host.get("cloud_rate"))) if cloud else ""
            h = hashlib.sha1("|".join((engine, voice, ins, tempo, language, chunk)).encode()).hexdigest()
            plan.append((i, f"{i:04d}_{j}.wav", chunk, voice, ins, h, ersatz))

    todo = [p for p in plan if not (index.get(p[1]) == p[5] and (seg_dir / p[1]).exists())]
    total_chars = sum(len(p[2]) for p in plan) or 1
    done_chars = total_chars - sum(len(p[2]) for p in todo)
    if 0 < len(todo) < len(plan):
        log(f"{len(plan) - len(todo)} von {len(plan)} Zeilen liegen schon vor und werden übernommen.")

    t_start = time.time()
    if todo:
        progress("stimmen", done_chars / total_chars, None)
        log("Verbindung zur Qwen-Cloud wird aufgebaut." if cloud else "Sprachmodell wird geladen. Auf dem M1 dauert das ein bis zwei Minuten.")
        worker = tts.get_worker(settings)
        if cancelled():
            raise Cancelled()
        log(f"{len(todo)} Zeilen werden in der Cloud gesprochen." if cloud else f"Sprachmodell bereit ({worker.load_s:.0f} s). {len(todo)} Zeilen werden gesprochen.")
        parallel = max(1, int(getattr(worker, "parallel", 1)))
        finished = 0

        def one(item):
            i, name, chunk, speaker, ins, _h, ersatz = item
            try:
                return item, synth_line(worker, chunk, speaker, ins, language, str(seg_dir / name), ersatz)
            except tts.TTSError as exc:  # sagen, an welcher Stelle es hakt
                stelle = chunk[:60] + ("…" if len(chunk) > 60 else "")
                raise tts.TTSError(f"{exc} Betroffen: {'Abschnitt' if lesung else 'Zeile'} {i + 1}, „{stelle}“.") from exc

        pool = ThreadPoolExecutor(max_workers=parallel)
        try:
            queue = list(todo)
            running = set()
            while queue or running:
                if cancelled():
                    raise Cancelled()
                while queue and len(running) < parallel:
                    running.add(pool.submit(one, queue.pop(0)))
                done, running = wait(running, timeout=1.0, return_when=FIRST_COMPLETED)
                for fut in done:
                    try:
                        (_i, name, chunk, _sp, _ins, h, _ersatz), res = fut.result()
                    except tts.TTSError:
                        if cancelled():
                            raise Cancelled() from None
                        raise
                    index[name] = h
                    index_file.write_text(json.dumps(index), "utf-8")
                    done_chars += len(chunk)
                    finished += 1
                    elapsed = time.time() - t_start
                    spoken = done_chars - (total_chars - sum(len(p[2]) for p in todo))
                    eta = (total_chars - done_chars) * elapsed / max(1, spoken)
                    progress("stimmen", done_chars / total_chars, eta)
                    if finished == 1 or finished % 5 == 0 or finished == len(todo):
                        log(f"Zeile {finished} von {len(todo)} gesprochen ({res['audio_s']:.1f} s Audio in {res['proc_s']:.0f} s).")
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            if cloud:
                worker.close()

    # Zusammensetzen
    progress("schnitt", 0.0, None)
    sr = 24000
    pieces: list[np.ndarray] = []
    pos = 0
    prev_text, prev_beat = None, None
    roh: dict[int, np.ndarray] = {}
    for i, turn in enumerate(ep["turns"]):
        chunks = []
        for p in (p for p in plan if p[0] == i):
            a, sr = audio.read_wav(seg_dir / p[1])
            chunks.append(audio.fade(audio.trim(a, sr), sr))
        if not chunks:
            continue
        joined = chunks[0]
        innen = 0.3 if lesung else 0.14  # Pause, wo ein langer Abschnitt für die Synthese geteilt wurde
        for c in chunks[1:]:
            joined = np.concatenate([joined, np.zeros(int(innen * sr), dtype=np.float32), c])
        roh[i] = joined
    # Lautheit je Stimme über die ganze Folge: beide Stimmen gleich laut, aber leise und nachdrückliche Beiträge bleiben unterscheidbar
    bezug = {}
    for sprecher in {t["sprecher"] for t in ep["turns"]}:
        alle = [a for i, a in roh.items() if ep["turns"][i]["sprecher"] == sprecher]
        if alle:
            bezug[sprecher] = audio.rms_db(np.concatenate(alle))
    for i, turn in enumerate(ep["turns"]):
        if i not in roh:
            continue
        joined = audio.level_relativ(roh[i], bezug[turn["sprecher"]])
        if turn.get("pause_vor") is not None:
            gap = float(turn["pause_vor"])
        else:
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
    if lesung:
        audio.to_mp3(full_wav, mp3, ep["titel"], settings.get("mp3_bitrate", "128k"), "Vorgelesen (KI-Stimme)", "KI-Stimme: Qwen-TTS, Text unverändert")
    else:
        audio.to_mp3(full_wav, mp3, ep["titel"], settings.get("mp3_bitrate", "128k"))
    if old and old != mp3:
        old.unlink(missing_ok=True)
    duration = audio.mp3_duration(mp3) or duration

    words = sum(len(t["text"].split()) for t in ep["turns"])
    elapsed = time.time() - t_start
    ep["audio"] = {
        "datei": mp3.name,
        "dauer_s": round(duration, 1),
        "engine": engine,
        "ort": "cloud" if cloud else "simuliert" if engine == "mock" else "lokal",
        "simuliert": engine == "mock",
        "sprecher": {k: voice_for(v, settings) for k, v in hosts.items()},
        "rechenzeit_s": round(elapsed),
        "woerter_pro_minute": round(words / (duration / 60)) if duration else None,
    }
    library.store(ep)
    library.write_script_md(ep)
    shutil.rmtree(seg_dir, ignore_errors=True)

    # Sprechtempo und Rechenzeit für künftige Schätzungen nachführen, getrennt nach lokal und Cloud
    # Vorlesen hat ein anderes Tempo als ein Gespräch und bleibt aus der Schätzung für Sendungen heraus
    if engine != "mock" and not lesung and ep["audio"]["woerter_pro_minute"]:
        wkey = "words_per_minute_cloud" if cloud else "words_per_minute"
        rkey = "tts_rtf_cloud" if cloud else "tts_rtf"
        old_wpm = int(settings.get(wkey, 140))
        new_wpm = int(max(110, min(185, round(0.5 * old_wpm + 0.5 * ep["audio"]["woerter_pro_minute"]))))
        changes = {wkey: new_wpm} if new_wpm != old_wpm else {}
        if len(todo) == len(plan) and duration > 20:  # nur vollständige Läufe sagen etwas über die Rechenzeit
            changes[rkey] = round(0.5 * float(settings.get(rkey, 1.0)) + 0.5 * elapsed / duration, 2)
        if changes:
            config.save_settings(changes)
    progress("schnitt", 1.0, None)
    m, s = divmod(int(round(duration)), 60)
    log(f"Fertig: {mp3.name}, {m}:{s:02d} Minuten.")
    return ep


def sample(host_key: str, settings: dict, log: Callable[[str], None], stimme: str | None = None) -> str:
    """Kurze Stimmprobe für einen Host oder eine eigene Stimme; gibt den Dateinamen im Ordner stimmproben zurück."""
    if stimme:  # eigene Stimme aus der Stimmen-Werkstatt, mit der Sprachausgabe, die gerade gewählt ist
        host_key = "eigen"
        host = {"name": stimme.split(":", 1)[-1], "cloud_voice": stimme, "local_voice": stimme, "speaker": "ryan", "cloud_rate": 1.0, "persona_de": "", "persona": ""}
    else:
        host = settings["hosts"][host_key]
    voice = voice_for(host, settings)
    out_dir = config.DATA_DIR / "stimmproben"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^a-z0-9_]", "_", f"{host_key.lower()}_{voice}_{int(time.time())}".lower()) + ".wav"
    for old in out_dir.glob(f"{host_key.lower()}_*.wav"):
        old.unlink(missing_ok=True)
    if not config.is_cloud(settings):
        log("Sprachmodell wird geladen, falls es noch nicht läuft.")
    worker = tts.get_worker(settings)
    regie = "Warm, einladend, lebendig." if config.is_cloud(settings) else "Warm, welcoming, lively."
    lang = "de" if config.is_cloud(settings) else "en"
    text = SAMPLE_TEXT.get(host_key, "Hallo, das ist meine neue Stimme. Ich lese dir gern etwas vor, ruhig und deutlich. Klingt das so, wie du es dir vorgestellt hast?")
    res = synth_line(worker, text, voice, instruct_for(host, regie, settings, lang), settings.get("tts_language", "German"), str(out_dir / name))
    a, sr = audio.read_wav(out_dir / name)
    audio.write_wav(out_dir / name, audio.level(audio.trim(a, sr)), sr)
    log(f"Stimmprobe {host['name']} ({voice}): {res['audio_s']:.1f} s Audio in {res['proc_s']:.0f} s.")
    return name
