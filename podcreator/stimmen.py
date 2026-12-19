"""Stimmen-Werkstatt: eigene Stimmen entwerfen (aus einer Beschreibung), klonen (aus einer Aufnahme) und abwandeln.

Jede eigene Stimme ist ein Ordner unter <Datenordner>/stimmen/<kennung>/ mit
  probe.wav    die Vorlage: 24 kHz, mono, 16 Bit
  probe.txt    der Wortlaut der Vorlage (nur nötig, damit die lokale Sprachausgabe die Stimme nutzen kann)
  stimme.json  Name, Herkunft, Einwilligung, Cloud-Kennung

In der App heißt eine eigene Stimme "eigen:<kennung>". Die Cloud spricht sie über eine bei Alibaba geklonte Stimme
(voice-enrollment, Ziel qwen-audio-3.1-tts-flash), die lokale Sprachausgabe direkt aus probe.wav und probe.txt.

Geprüft am 19.12.2026 mit dem Schlüssel der Region Singapur: Klonen geht (Stimme nach rund 15 s bereit, spricht Deutsch,
eine Anweisung wie "schnell und energisch" verkürzte den Satz um rund 18 %). Entwerfen aus einer Beschreibung lehnt der
Dienst in Singapur ab ("design tts error" bzw. "Model not exist"); entworfen wird deshalb lokal mit Qwen3-TTS VoiceDesign.
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import time
import unicodedata
import uuid
import wave
from pathlib import Path

import numpy as np

from . import audio, config, keychain

CLOUD_MODELL = "qwen-audio-3.1-tts-flash"
DESIGN_MODELL = "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit"
DESIGN_MODELL_GB = 2.9  # gleiche Größe wie das Base-Modell (beide 1,7B, 8 Bit)
FORMATE = (".wav", ".mp3", ".m4a")
MAX_BYTES = 10 * 1024 * 1024
MAX_SEKUNDEN_DATEI = 60.0  # mehr nimmt der Dienst nicht an
VORLAGE_SEKUNDEN = 20.0  # empfohlen sind 10 bis 20 s; längere Aufnahmen werden auf die ersten 20 s gekürzt
SR = 24000

# Zum Vorlesen beim Aufnehmen: rund 20 Sekunden, ganze Sätze, verschiedene Laute, eine Frage
LESETEXT = (
    "Ich lese diesen kurzen Text in Ruhe vor, damit die App meine Stimme kennenlernt. "
    "Manchmal spreche ich schneller, manchmal mache ich eine kleine Pause. "
    "Ist das schon genug? Fast: Ein ganzer Satz mit Komma, Fragezeichen und einem klaren Schluss hilft am meisten."
)
# Text für Entwürfe: wird zugleich der Wortlaut der Vorlage
ENTWURF_TEXT = (
    "Schön, dass du da bist. Ich lese dir heute etwas vor, ganz in Ruhe und ohne Eile. "
    "Manche Sätze sind kurz. Andere tragen einen Gedanken weiter, bis er sich von selbst erklärt. "
    "Bereit? Dann fangen wir an."
)


class StimmenError(Exception):
    pass


def ordner() -> Path:
    d = config.DATA_DIR / "stimmen"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _kennung(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "ae", "Ö": "oe", "Ü": "ue"})))
    s = re.sub(r"[^a-z0-9]+", "-", s.encode("ascii", "ignore").decode().lower()).strip("-")[:30] or "stimme"
    k, n = s, 2
    while (ordner() / k).exists():
        k, n = f"{s}-{n}", n + 1
    return k


def _gueltig(kennung: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9-]{1,40}", kennung or ""))


def pfad(kennung: str) -> Path:
    if not _gueltig(kennung):
        raise KeyError(kennung)
    return ordner() / kennung


def laden(kennung: str) -> dict:
    f = pfad(kennung) / "stimme.json"
    if not f.exists():
        raise KeyError(kennung)
    return json.loads(f.read_text("utf-8"))


def speichern(s: dict) -> None:
    d = pfad(s["kennung"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "stimme.json.tmp"
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(d / "stimme.json")


def alle() -> list[dict]:
    out = []
    for d in sorted(ordner().iterdir()):
        if d.is_dir() and _gueltig(d.name) and (d / "stimme.json").exists():
            try:
                out.append(oeffentlich(json.loads((d / "stimme.json").read_text("utf-8"))))
            except (OSError, ValueError):
                continue
    return sorted(out, key=lambda s: s["erstellt"], reverse=True)


def oeffentlich(s: dict) -> dict:
    """Was die Oberfläche sehen darf."""
    d = pfad(s["kennung"])
    return {
        "schluessel": "eigen:" + s["kennung"],
        "kennung": s["kennung"],
        "name": s["name"],
        "art": s["art"],
        "beschreibung": s.get("beschreibung", ""),
        "herkunft": s.get("herkunft", ""),
        "erstellt": s["erstellt"],
        "cloud": (s.get("cloud") or {}).get("status") == "OK",
        "cloud_fehler": (s.get("cloud") or {}).get("fehler", ""),
        "lokal": (d / "probe.wav").exists() and bool((d / "probe.txt").exists() and (d / "probe.txt").read_text("utf-8").strip()),
        "dauer_s": s.get("dauer_s"),
    }


def cloud_stimme(schluessel: str) -> dict | None:
    """Für cloud_tts: {"model", "voice", "regie"} einer eigenen Stimme, sonst None."""
    try:
        s = laden(schluessel.split(":", 1)[1])
    except (KeyError, IndexError, ValueError):
        return None
    c = s.get("cloud") or {}
    if c.get("status") != "OK" or not c.get("voice_id"):
        return None
    return {"label": s["name"], "sex": s.get("geschlecht", ""), "model": c.get("model", CLOUD_MODELL), "voice": c["voice_id"], "regie": True}


def lokale_vorlage(schluessel: str) -> tuple[str, str] | None:
    """Für die lokale Sprachausgabe: (Pfad zur WAV, Wortlaut) einer eigenen Stimme."""
    try:
        d = pfad(schluessel.split(":", 1)[1])
    except (KeyError, IndexError):
        return None
    wav, txt = d / "probe.wav", d / "probe.txt"
    if wav.exists() and txt.exists() and txt.read_text("utf-8").strip():
        return str(wav), txt.read_text("utf-8").strip()
    return None


# ---------- Aufnahmen prüfen ----------

def _ffmpeg() -> str:
    ff = audio.ffmpeg_path()
    if not ff:
        raise StimmenError("ffmpeg fehlt; ohne ffmpeg kann die App keine Aufnahmen lesen.")
    return ff


def pruefe_aufnahme(daten: bytes, dateiname: str) -> dict:
    """Misst eine hochgeladene Aufnahme und legt sie als 24-kHz-Mono-WAV im Eingang ab.

    Gibt {"marke", "dauer_s", "abtastrate", "kanaele", "groesse_mb", "probleme", "hinweise", "gekuerzt"} zurück.
    Probleme verhindern das Klonen, Hinweise nicht.
    """
    endung = Path(dateiname or "").suffix.lower()
    if endung not in FORMATE:
        raise StimmenError(f"Format {endung or 'unbekannt'} geht nicht. Möglich sind WAV, MP3 und M4A.")
    if len(daten) > MAX_BYTES:
        raise StimmenError(f"Die Datei ist {len(daten) / 1e6:.1f} MB groß; erlaubt sind höchstens 10 MB.".replace(".", ","))
    eingang = ordner() / "_eingang"
    eingang.mkdir(exist_ok=True)
    for alt in eingang.iterdir():  # Reste älter als ein Tag entfernen
        if time.time() - alt.stat().st_mtime > 86400:
            alt.unlink(missing_ok=True)
    marke = uuid.uuid4().hex[:12]
    roh = eingang / f"{marke}_roh{endung}"
    roh.write_bytes(daten)
    ff = _ffmpeg()
    info = subprocess.run([ff, "-hide_banner", "-i", str(roh)], capture_output=True, text=True).stderr
    m = re.search(r"Audio: [^,]+, (\d+) Hz, (mono|stereo|[0-9.]+ channels|\d+ channels)", info)
    abtastrate = int(m.group(1)) if m else 0
    kanaele = 1 if m and m.group(2) == "mono" else 2 if m else 0
    wav = eingang / f"{marke}.wav"
    # nur der erste Kanal zählt (so verarbeitet es auch der Dienst)
    r = subprocess.run([ff, "-v", "error", "-y", "-i", str(roh), "-af", "pan=mono|c0=c0", "-ar", str(SR), "-sample_fmt", "s16", str(wav)], capture_output=True, text=True)
    roh.unlink(missing_ok=True)
    if r.returncode != 0 or not wav.exists():
        raise StimmenError("Die Aufnahme ließ sich nicht lesen: " + (r.stderr or "").strip()[-200:])
    a, sr = audio.read_wav(wav)
    dauer = a.size / sr
    probleme, hinweise = [], []
    if dauer > MAX_SEKUNDEN_DATEI:
        probleme.append(f"Die Aufnahme ist {dauer:.0f} Sekunden lang; mehr als 60 Sekunden nimmt der Dienst nicht an.")
    if dauer < 5:
        probleme.append(f"Die Aufnahme ist nur {dauer:.1f} Sekunden lang; gebraucht werden mindestens 5, besser 10 bis 20 Sekunden.".replace(".", ","))
    elif dauer < 10:
        hinweise.append("Unter 10 Sekunden wird die Stimme oft ungenauer. 10 bis 20 Sekunden sind ideal.")
    if abtastrate and abtastrate < 16000:
        probleme.append(f"Die Abtastrate ist {abtastrate} Hz; nötig sind mindestens 16.000 Hz.")
    elif abtastrate and abtastrate < 24000:
        hinweise.append(f"Die Abtastrate ist {abtastrate} Hz. Empfohlen sind 24.000 Hz oder mehr.")
    if a.size:
        spitze = float(np.max(np.abs(a)))
        rms = float(np.sqrt(np.mean(a ** 2)))
        if spitze >= 0.999:
            hinweise.append("Die Aufnahme übersteuert an manchen Stellen. Etwas leiser aufnehmen oder weiter weg vom Mikrofon.")
        if rms < 0.01:
            hinweise.append("Die Aufnahme ist sehr leise. Näher ans Mikrofon, etwa 10 Zentimeter.")
        rahmen = int(0.05 * sr)
        n = a.size // rahmen
        if n > 4:
            pegel = np.sqrt(np.mean(a[: n * rahmen].reshape(n, rahmen) ** 2, axis=1))
            still = pegel < max(1e-4, pegel.max() * 10 ** (-40 / 20))
            laengste, lauf = 0, 0
            for s in still:
                lauf = lauf + 1 if s else 0
                laengste = max(laengste, lauf)
            if laengste * 0.05 > 2.0:
                hinweise.append(f"Eine Pause ist {laengste * 0.05:.1f} Sekunden lang. Pausen über 2 Sekunden machen das Klonen ungenauer.".replace(".", ","))
            leise = pegel[~still]
            if leise.size and still.mean() < 0.02 and np.percentile(pegel, 10) > pegel.max() * 0.1:
                hinweise.append("Zwischen den Sätzen ist es nie ganz still; das klingt nach Hintergrundgeräusch oder Musik.")
    gekuerzt = False
    if not probleme and dauer > VORLAGE_SEKUNDEN + 0.5:
        a = a[: int(VORLAGE_SEKUNDEN * sr)]
        audio.write_wav(wav, a, sr)
        gekuerzt = True
        hinweise.append(f"Für die Stimme werden die ersten {VORLAGE_SEKUNDEN:.0f} Sekunden genutzt.")
    return {
        "marke": marke,
        "dauer_s": round(dauer, 1),
        "abtastrate": abtastrate,
        "kanaele": kanaele,
        "groesse_mb": round(len(daten) / 1e6, 2),
        "probleme": probleme,
        "hinweise": hinweise,
        "gekuerzt": gekuerzt,
    }


def eingang_wav(marke: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", marke or ""):
        raise KeyError(marke)
    p = ordner() / "_eingang" / f"{marke}.wav"
    if not p.exists():
        raise KeyError(marke)
    return p


def anlegen(name: str, art: str, wav: Path, wortlaut: str, **mehr) -> dict:
    """Legt eine eigene Stimme aus einer fertigen 24-kHz-Vorlage an (noch ohne Cloud-Stimme)."""
    name = (name or "").strip()[:40]
    if not name:
        raise StimmenError("Die Stimme braucht einen Namen.")
    if any(s["name"].lower() == name.lower() for s in alle()):
        raise StimmenError(f"Eine Stimme namens „{name}“ gibt es schon.")
    k = _kennung(name)
    d = pfad(k)
    d.mkdir(parents=True)
    shutil.copyfile(wav, d / "probe.wav")
    (d / "probe.txt").write_text((wortlaut or "").strip(), "utf-8")
    a, sr = audio.read_wav(d / "probe.wav")
    s = {"kennung": k, "name": name, "art": art, "erstellt": time.strftime("%Y-%m-%dT%H:%M:%S"), "dauer_s": round(a.size / sr, 1), "cloud": None, **mehr}
    speichern(s)
    return s


def variante(kennung: str, halbtoene: float, klang: str, name: str = "") -> dict:
    """Neue Stimme aus einer bestehenden: Tonhöhe verschoben (ohne das Tempo zu ändern) und Klang dunkler oder heller."""
    s = laden(kennung)
    halbtoene = max(-4.0, min(4.0, float(halbtoene)))
    if klang not in ("", "dunkler", "heller"):
        raise StimmenError("Unbekannte Klangänderung.")
    if not halbtoene and not klang:
        raise StimmenError("Wähle eine andere Tonhöhe oder einen anderen Klang.")
    filter_ = []
    if halbtoene:
        f = 2 ** (halbtoene / 12)
        filter_ += [f"asetrate={SR * f:.0f}", f"aresample={SR}", f"atempo={1 / f:.5f}"]
    if klang == "dunkler":
        filter_ += ["bass=g=3", "treble=g=-4"]
    elif klang == "heller":
        filter_ += ["bass=g=-2", "treble=g=4"]
    stufe = f"{abs(halbtoene):g} {'Halbton' if abs(halbtoene) == 1 else 'Halbtöne'} {'tiefer' if halbtoene < 0 else 'höher'}" if halbtoene else ""
    beschr = ", ".join(x for x in (stufe, klang) if x)
    ziel = ordner() / "_eingang" / f"{uuid.uuid4().hex[:12]}.wav"
    ziel.parent.mkdir(exist_ok=True)
    r = subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i", str(pfad(kennung) / "probe.wav"), "-af", ",".join(filter_), "-ar", str(SR), "-ac", "1", "-sample_fmt", "s16", str(ziel)], capture_output=True, text=True)
    if r.returncode != 0:
        raise StimmenError("Die Variante ließ sich nicht erzeugen: " + r.stderr.strip()[-200:])
    neu = anlegen(name or f"{s['name']}, {beschr}", s["art"], ziel, (pfad(kennung) / "probe.txt").read_text("utf-8"),
                  herkunft=f"Variante von „{s['name']}“: {beschr}", beschreibung=s.get("beschreibung", ""), einwilligung=s.get("einwilligung"), geschlecht=s.get("geschlecht", ""))
    ziel.unlink(missing_ok=True)
    return neu


# ---------- Cloud ----------

def _cloud(settings: dict, eingabe: dict) -> dict:
    from . import cloud_tts

    key = keychain.read(settings.get("dashscope_keychain_service", ""))
    if not key:
        raise StimmenError("Für Cloud-Stimmen fehlt der Alibaba-Schlüssel (Einstellungen, Zugänge).")
    url = str(settings.get("dashscope_host", "https://dashscope-intl.aliyuncs.com")).rstrip("/") + "/api/v1/services/audio/tts/customization"
    status, daten = cloud_tts._post_json(url, {"model": "voice-enrollment", "input": eingabe}, key)
    if status != 200:
        raise StimmenError(f"Alibaba meldet HTTP {status}: {str(daten.get('message') or daten.get('code') or '')[:200]}")
    return daten.get("output") or {}


def in_cloud_bringen(kennung: str, settings: dict, say, abgebrochen) -> dict:
    """Klont die Vorlage bei Alibaba und wartet, bis die Stimme bereit ist (meist 10 bis 30 Sekunden)."""
    s = laden(kennung)
    alt = (s.get("cloud") or {}).get("voice_id")
    roh = (pfad(kennung) / "probe.wav").read_bytes()
    prefix = re.sub(r"[^a-z0-9]", "", kennung)[:10] or "stimme"
    say("Die Vorlage geht an Alibaba Cloud in Singapur und wird dort als Stimme angelegt.")
    out = _cloud(settings, {"action": "create_voice", "target_model": CLOUD_MODELL, "prefix": prefix, "audio": "data:audio/wav;base64," + base64.b64encode(roh).decode()})
    vid = out.get("voice_id")
    if not vid:
        raise StimmenError("Alibaba hat keine Stimmen-Kennung zurückgegeben.")
    s["cloud"] = {"voice_id": vid, "model": CLOUD_MODELL, "status": "DEPLOYING"}
    speichern(s)
    t0 = time.time()
    while time.time() - t0 < 180:
        if abgebrochen():
            break
        status = _cloud(settings, {"action": "query_voice", "voice_id": vid}).get("status")
        if status == "OK":
            s["cloud"]["status"] = "OK"
            speichern(s)
            say(f"Die Stimme ist in der Cloud bereit ({time.time() - t0:.0f} s).")
            break
        if status == "UNDEPLOYED":
            s["cloud"] = {"status": "FEHLER", "fehler": "Alibaba hat die Stimme nicht angenommen."}
            speichern(s)
            raise StimmenError("Alibaba hat die Stimme nicht angenommen. Häufige Gründe: Rauschen, Musik, mehrere Sprecher oder zu kurze Sätze.")
        time.sleep(3)
    else:
        say("Die Stimme ist nach drei Minuten noch nicht bereit; die App prüft beim nächsten Öffnen erneut.")
    if alt and alt != vid:
        try:
            _cloud(settings, {"action": "delete_voice", "voice_id": alt})
        except StimmenError:
            pass
    return s


def nachsehen(kennung: str, settings: dict) -> dict:
    """Fragt bei einer Stimme, die noch angelegt wird, den Stand nach."""
    s = laden(kennung)
    c = s.get("cloud") or {}
    if c.get("voice_id") and c.get("status") == "DEPLOYING":
        try:
            st = _cloud(settings, {"action": "query_voice", "voice_id": c["voice_id"]}).get("status")
        except StimmenError:
            return s
        if st in ("OK", "UNDEPLOYED"):
            c["status"] = "OK" if st == "OK" else "FEHLER"
            speichern(s)
    return s


def loeschen(kennung: str, settings: dict) -> list[str]:
    """Löscht die Stimme hier und bei Alibaba. Gibt Hinweise zurück, falls die Cloud-Stimme bleiben musste."""
    s = laden(kennung)
    hinweise = []
    vid = (s.get("cloud") or {}).get("voice_id")
    if vid:
        try:
            _cloud(settings, {"action": "delete_voice", "voice_id": vid})
        except StimmenError as exc:
            hinweise.append(f"Die Cloud-Stimme ließ sich nicht löschen ({exc}). Sie belegt dort einen von 1.000 Plätzen.")
    shutil.rmtree(pfad(kennung), ignore_errors=True)
    return hinweise


# ---------- Entwürfe (lokal) ----------

def entwurf_ordner() -> Path:
    d = ordner() / "_entwuerfe"
    d.mkdir(exist_ok=True)
    return d


def entwerfen(beschreibung: str, anzahl: int, settings: dict, say, fortschritt, abgebrochen) -> list[str]:
    """Erzeugt lokal Hörproben einer neuen Stimme aus einer Beschreibung; gibt Dateinamen im Entwurfsordner zurück."""
    from . import lokal, tts

    if not lokal.bausteine_da() or not lokal.modell_da(DESIGN_MODELL):
        raise StimmenError("Zum Entwerfen fehlt das Entwurfsmodell. Es lässt sich in der Stimmen-Werkstatt laden.")
    for alt in entwurf_ordner().iterdir():
        if time.time() - alt.stat().st_mtime > 86400:
            alt.unlink(missing_ok=True)
    say("Das Entwurfsmodell wird geladen. Auf dem M1 dauert das ein bis zwei Minuten.")
    worker = tts.get_worker({**settings, "tts_engine": "mlx_design", "tts_model": DESIGN_MODELL})
    marke = uuid.uuid4().hex[:8]
    namen = []
    for i in range(anzahl):
        if abgebrochen():
            break
        name = f"{marke}_{i + 1}.wav"
        res = worker.synth(ENTWURF_TEXT, "", beschreibung, "German", str(entwurf_ordner() / name))
        a, sr = audio.read_wav(entwurf_ordner() / name)
        audio.write_wav(entwurf_ordner() / name, audio.level(audio.trim(a, sr)), sr)
        namen.append(name)
        say(f"Entwurf {i + 1} von {anzahl} fertig ({res['audio_s']:.1f} s Audio in {res['proc_s']:.0f} s).")
        fortschritt((i + 1) / anzahl)
    return namen


def entwurf_wav(name: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{8}_\d\.wav", name or ""):
        raise KeyError(name)
    p = entwurf_ordner() / name
    if not p.exists():
        raise KeyError(name)
    return p


def als_vorlage_24k(quelle: Path) -> Path:
    """Bringt eine WAV auf 24 kHz mono (Entwürfe kommen schon so; zur Sicherheit)."""
    ziel = ordner() / "_eingang" / f"{uuid.uuid4().hex[:12]}.wav"
    ziel.parent.mkdir(exist_ok=True)
    with wave.open(str(quelle), "rb") as w:
        if w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2:
            shutil.copyfile(quelle, ziel)
            return ziel
    r = subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i", str(quelle), "-ar", str(SR), "-ac", "1", "-sample_fmt", "s16", str(ziel)], capture_output=True, text=True)
    if r.returncode != 0:
        raise StimmenError("Die Vorlage ließ sich nicht umwandeln.")
    return ziel
