"""Lokaler Webserver: liefert die Oberfläche und die API. Lauscht nur auf 127.0.0.1."""
from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, audio, charaktere, cloud_tts, config, ingest, jobs, keychain, library, llm, lokal, prompts, regie, stimmen, tts, vorlesen

app = FastAPI(title="AI Podcast Creator", docs_url=None, redoc_url=None)
_LOCAL = re.compile(r"^(127\.0\.0\.1|localhost)(:\d+)?$")


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Nur Aufrufe von der eigenen Oberfläche: schützt vor fremden Webseiten, die den lokalen Port ansprechen."""
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if not _LOCAL.match(host) or (origin and not _LOCAL.match(origin.split("://", 1)[-1])):
        return JSONResponse({"detail": "Nur lokale Aufrufe erlaubt."}, status_code=403)
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _tts_model_cached(model_id: str) -> bool:
    return lokal.modell_da(model_id)


@app.get("/api/status")
def status():
    s = config.load_settings()
    config.ensure_dirs()
    return {
        "version": __version__,
        "data_dir": str(config.DATA_DIR),
        "disk_free_gb": round(shutil.disk_usage(config.DATA_DIR).free / 1e9, 1),
        "ffmpeg": bool(audio.ffmpeg_path()),
        "llm": (wer := llm.status(s)),
        # lokale Stimmen brauchen Bausteine und ein Sprachmodell, die erst auf Wunsch geladen werden
        "lokal": lokal.zustand(s),
        "einrichtung_noetig": not (wer["ready"] and _tts_ready(s)),
        "tts": {
            "engine": s["tts_engine"],
            # bereit heißt: Cloud-Schlüssel vorhanden, lokales Modell im Cache oder Testtöne gewählt
            "ready": _tts_ready(s),
            **tts.worker_state(),
        },
        "words_per_minute": config.tempo(s),
        "tts_rtf": config.rtf(s),
        "rtf": {"cloud": s["tts_rtf_cloud"], "lokal": s["tts_rtf"]},
    }


def _tts_ready(s: dict) -> bool:
    if s["tts_engine"] == "dashscope":
        return keychain.exists(s.get("dashscope_keychain_service", ""))
    if s["tts_engine"] == "mlx_clone":
        return lokal.zustand(s)["bereit"]
    return s["tts_engine"] == "mock" or _tts_model_cached(s["tts_model"])


@app.get("/api/formats")
def formats():
    return [{"id": k, "label": v["label"], "kurz": v["kurz"]} for k, v in prompts.FORMATS.items()]


@app.get("/api/voices")
def voices():
    out = {sex: [(k, v["label"]) for k, v in cloud_tts.VOICES.items() if v["sex"] == sex] for sex in ("f", "m")}
    out["ohne_regie"] = [k for k, v in cloud_tts.VOICES.items() if not v.get("regie")]  # nehmen keine Sprechanweisung an
    out["tags"] = {  # Alibaba-Schema: die ganze Liste zum Setzen von Hand; "automatik" ist die ruhige Auswahl, die die App selbst setzt
        "steuerung": list(regie.TAGS_STEUERUNG_ALLE), "geraeusch": list(regie.TAGS_GERAEUSCH_ALLE),
        "automatik": list(regie.TAGS_STEUERUNG + regie.TAGS_GERAEUSCH), "namen": regie.TAG_NAMEN,
    }
    out["eigene"] = [{"key": e["schluessel"], "label": e["name"], "cloud": e["cloud"], "lokal": e["lokal"], "geschlecht": e["geschlecht"]} for e in stimmen.alle()]
    return out


def _cloud_stimme_ok(key: str) -> bool:
    return cloud_tts.stimme(key) is not None


def _lokale_stimme_ok(key: str) -> bool:
    return key in ("mara", "jonas") or (str(key).startswith("eigen:") and stimmen.lokale_vorlage(key) is not None)


# ---------- Kontexte ----------

@app.get("/api/contexts")
def contexts():
    return ingest.list_contexts()


@app.post("/api/contexts/files")
async def upload(files: list[UploadFile] = File(...)):
    added, errors = [], []
    for f in files:
        try:
            added.append(ingest.add_file(f.filename or "datei", await f.read()))
        except ingest.IngestError as exc:
            errors.append(str(exc))
    return {"added": added, "errors": errors}


class YoutubeIn(BaseModel):
    url: str


@app.post("/api/contexts/youtube")
def add_youtube(body: YoutubeIn):
    try:
        return ingest.add_youtube(body.url)
    except ingest.IngestError as exc:
        raise HTTPException(422, str(exc)) from exc


class TextIn(BaseModel):
    title: str = ""
    text: str


@app.post("/api/contexts/text")
def add_text(body: TextIn):
    try:
        return ingest.add_text(body.title, body.text)
    except ingest.IngestError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/contexts/{ctx_id}")
def context(ctx_id: str):
    ctx = ingest.get_context(ctx_id)
    if not ctx:
        raise HTTPException(404, "Kontext nicht gefunden.")
    return {**{k: v for k, v in ctx.items() if k != "text"}, "preview": ctx["text"][:2500]}


@app.delete("/api/contexts/{ctx_id}")
def delete_context(ctx_id: str):
    if not ingest.delete_context(ctx_id):
        raise HTTPException(404, "Kontext nicht gefunden.")
    return {"ok": True}


# ---------- Aufträge ----------

class GenerateIn(BaseModel):
    context_ids: list[str] = []
    topic: str = ""
    format: str
    minutes: int = 5
    llm_backend: str | None = None
    charaktere: list[str] = []  # leer: Mara und Jonas wie bisher; sonst genau zwei Kennungen aus der Charakter-Bibliothek
    ziel: str = ""  # nur mit Charakteren: worauf ihr Gespräch hinauslaufen soll


def _busy_check():
    a = jobs.active()
    if a:
        raise HTTPException(409, "Es läuft schon ein Auftrag. Bitte warten oder ihn abbrechen.")


@app.post("/api/generate")
def generate(body: GenerateIn):
    if body.format not in prompts.FORMATS:
        raise HTTPException(422, "Unbekanntes Format.")
    if not 1 <= body.minutes <= 30:
        raise HTTPException(422, "Die Zieldauer muss zwischen 1 und 30 Minuten liegen.")
    if not body.context_ids and not body.topic.strip():
        raise HTTPException(422, "Wähle mindestens einen Kontext oder gib ein Thema ein.")
    if len(body.ziel) > 600:
        raise HTTPException(422, "Das Gesprächsziel ist zu lang: höchstens 600 Zeichen.")
    if body.charaktere:
        try:
            charaktere.besetzen(body.charaktere, config.load_settings())
        except charaktere.CharakterError as exc:
            raise HTTPException(422, str(exc)) from None
    _busy_check()
    if body.charaktere:
        config.save_settings({"charaktere_zuletzt": list(body.charaktere)})
    return jobs.submit("generieren", body.model_dump()).view()


# ---------- Charaktere ----------

@app.get("/api/charaktere")
def charaktere_liste():
    return {"charaktere": [charaktere.sicht(f) for f in charaktere.alle()], **charaktere.tabellen()}


@app.get("/api/charaktere/besetzung")
def charaktere_besetzung(a: str = "", b: str = ""):
    try:
        return {"plaetze": charaktere.vorschau([a, b], config.load_settings())}
    except charaktere.CharakterError as exc:
        raise HTTPException(422, str(exc)) from None


def _charakter_speichern(body: dict, kennung: str | None = None) -> dict:
    try:
        return charaktere.sicht(charaktere.speichern(body, kennung))
    except charaktere.CharakterError as exc:
        raise HTTPException(422, str(exc)) from None
    except KeyError:
        raise HTTPException(404, "Diese Figur gibt es nicht.") from None


@app.post("/api/charaktere")
def charakter_neu(body: dict):
    return _charakter_speichern(body)


@app.put("/api/charaktere/{kennung}")
def charakter_aendern(kennung: str, body: dict):
    return _charakter_speichern(body, kennung)


@app.post("/api/charaktere/{kennung}/kopie")
def charakter_kopie(kennung: str):
    try:
        return charaktere.sicht(charaktere.kopie(kennung))
    except KeyError:
        raise HTTPException(404, "Diese Figur gibt es nicht.") from None


@app.delete("/api/charaktere/{kennung}")
def charakter_loeschen(kennung: str):
    try:
        return {"ok": True, "was": charaktere.loeschen(kennung)}
    except charaktere.CharakterError as exc:
        raise HTTPException(422, str(exc)) from None
    except KeyError:
        raise HTTPException(404, "Diese Figur gibt es nicht.") from None


class VorlesenIn(BaseModel):
    titel: str = ""
    text: str
    cloud_voice: str | None = None
    local_voice: str | None = None
    cloud_rate: float | None = None
    stil: str | None = None
    betonung: bool = False  # je Abschnitt eine Sprechanweisung vom Sprachmodell; kostet einen Aufruf
    feinschnitt: bool = False  # erst Vorschlag für Tags und Regie je Abschnitt, vertont wird nach dem Anpassen


@app.post("/api/vorlesen")
def vorlesen_starten(body: VorlesenIn):
    """Legt aus einem eingefügten Text eine Vorlese-Folge an und vertont sie gleich."""
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Füge zuerst den Text ein, der vorgelesen werden soll.")
    if len(text) > vorlesen.MAX_ZEICHEN:
        raise HTTPException(422, f"Der Text ist zu lang: höchstens {vorlesen.MAX_ZEICHEN:,} Zeichen auf einmal.".replace(",", "."))
    s = config.load_settings()
    wahl = dict(s["vorlesen"])
    if body.cloud_voice is not None:
        if not _cloud_stimme_ok(body.cloud_voice):
            raise HTTPException(422, "Unbekannte oder noch nicht bereite Cloud-Stimme.")
        wahl["cloud_voice"] = body.cloud_voice
    if body.local_voice is not None:
        if not _lokale_stimme_ok(body.local_voice):
            raise HTTPException(422, "Diese Stimme lässt sich lokal nicht nutzen.")
        wahl["local_voice"] = body.local_voice
    if body.cloud_rate is not None:
        wahl["cloud_rate"] = cloud_tts.tempo_wert(body.cloud_rate)
    if body.stil is not None:
        wahl["stil"] = body.stil.strip()[: vorlesen.MAX_STIL]
    _busy_check()
    if body.feinschnitt and s.get("tts_engine") == "mlx_clone":
        raise HTTPException(422, "Tags und Regie je Abschnitt nehmen nur die Cloud-Stimmen an.")
    if body.feinschnitt and not cloud_tts.nimmt_tags(wahl["cloud_voice"]) and s.get("tts_engine") == "dashscope":
        raise HTTPException(422, "Diese Stimme nimmt keine Tags an. Für den Feinschnitt eine andere Cloud-Stimme wählen.")
    if body.betonung and not body.feinschnitt and not llm.status(s)["ready"]:
        raise HTTPException(422, "Für die Betonung je Abschnitt fehlt der Zugang zum Sprachmodell (Einstellungen, Zugänge).")
    config.save_settings({"vorlesen": wahl})  # die nächste Lesung startet mit derselben Wahl
    weiblich = (cloud_tts.stimme(wahl["cloud_voice"]) or {}).get("sex") == "f"
    vorleser = {
        "name": "Vorleser",
        "cloud_voice": wahl["cloud_voice"],
        "local_voice": wahl["local_voice"],
        "speaker": "serena" if weiblich else "ryan",
        "cloud_rate": wahl["cloud_rate"],
        "persona_de": wahl["stil"] or vorlesen.STANDARD_STIL,
        "persona": "",
        "stil": wahl["stil"],
    }
    try:
        ep = library.create_lesung(body.titel, text, vorleser)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if body.feinschnitt:  # ohne Sprachmodell gibt es keinen Vorschlag, die Felder bleiben zum Selbersetzen leer
        job = jobs.submit("vorlesen", {"episode_id": ep["id"], "betonung": bool(llm.status(s)["ready"]), "nur_planen": True})
    else:
        job = jobs.submit("vorlesen", {"episode_id": ep["id"], "betonung": body.betonung})
    job.result = {"episode_id": ep["id"]}
    return job.view()


@app.get("/api/jobs/active")
def job_active():
    a = jobs.active()
    return a.view() if a else None


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "Auftrag nicht gefunden.")
    return j.view()


@app.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: str):
    return {"ok": jobs.cancel(job_id)}


# ---------- Podcasts ----------

def _episode(ep_id: str) -> dict:
    try:
        return library.load(ep_id)
    except KeyError:
        raise HTTPException(404, "Podcast nicht gefunden.") from None


@app.get("/api/podcasts")
def podcasts():
    return library.list_all()


@app.get("/api/podcasts/{ep_id}")
def podcast(ep_id: str):
    ep = _episode(ep_id)
    return {**ep, "summary": library.summary(ep), "ordner": str(library.ep_dir(ep_id))}


class SaveIn(BaseModel):
    title: str | None = None


@app.post("/api/podcasts/{ep_id}/save")
def podcast_save(ep_id: str, body: SaveIn):
    _episode(ep_id)
    return library.summary(library.save(ep_id, body.title))


@app.post("/api/podcasts/{ep_id}/render")
def podcast_render(ep_id: str):
    _episode(ep_id)
    _busy_check()
    return jobs.submit("vertonen", {"episode_id": ep_id}).view()


class AbschnittIn(BaseModel):
    regie: str = ""
    stimme: str = ""  # der Wortlaut des Abschnitts mit Tags; leer heißt ohne Tags


class AbschnitteIn(BaseModel):
    abschnitte: list[AbschnittIn]


@app.put("/api/podcasts/{ep_id}/abschnitte")
def podcast_abschnitte(ep_id: str, body: AbschnitteIn):
    """Feinschnitt einer Lesung: Tags und Regie je Abschnitt. Der Text selbst lässt sich hier nicht ändern."""
    ep = _episode(ep_id)
    if ep.get("art") != "vorlesen":
        raise HTTPException(422, "Tags und Regie von Hand gibt es nur für Lesungen.")
    a = jobs.active()
    if a and a.result.get("episode_id") == ep_id:
        raise HTTPException(409, "Diese Lesung wird gerade bearbeitet.")
    try:
        res = vorlesen.abschnitte_uebernehmen(ep["turns"], [x.model_dump() for x in body.abschnitte])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not res["ok"]:
        raise HTTPException(422, " ".join(res["fehler"]))
    ep["regie_sprache"] = "de"
    library.store(ep)
    return {"hinweise": res["hinweise"], "abschnitte": [{"regie": t.get("regie", ""), "stimme": t.get("stimme", "")} for t in ep["turns"]]}


@app.delete("/api/podcasts/{ep_id}")
def podcast_delete(ep_id: str):
    _episode(ep_id)
    a = jobs.active()
    if a and a.result.get("episode_id") == ep_id:
        raise HTTPException(409, "Dieser Podcast wird gerade bearbeitet.")
    library.delete(ep_id)
    return {"ok": True}


@app.get("/api/podcasts/{ep_id}/audio")
def podcast_audio(ep_id: str):
    path = library.audio_path(_episode(ep_id))
    if not path:
        raise HTTPException(404, "Zu diesem Podcast gibt es noch keine Audiodatei.")
    return FileResponse(path, media_type="audio/mpeg", filename=path.name, content_disposition_type="inline")


@app.post("/api/podcasts/{ep_id}/reveal")
def podcast_reveal(ep_id: str):
    ep = _episode(ep_id)
    target = library.audio_path(ep) or library.ep_dir(ep_id)
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(target)], check=False)
    return {"path": str(target)}


# ---------- Einstellungen und Stimmen ----------

@app.get("/api/settings")
def settings_get():
    return config.load_settings()


@app.post("/api/settings")
def settings_post(body: dict):
    for key in ("MARA", "JONAS"):
        host = (body.get("hosts") or {}).get(key) or {}
        sp, cv = host.get("speaker"), host.get("cloud_voice")
        if sp is not None and not re.fullmatch(r"[a-z_]{2,20}", str(sp)):
            raise HTTPException(422, "Ungültiger Sprechername.")
        if cv is not None and not _cloud_stimme_ok(cv):
            raise HTTPException(422, "Unbekannte oder noch nicht bereite Cloud-Stimme.")
        if host.get("local_voice") is not None and not _lokale_stimme_ok(host["local_voice"]):
            raise HTTPException(422, "Diese Stimme lässt sich lokal nicht nutzen.")
        if host.get("cloud_rate") is not None:
            try:
                host["cloud_rate"] = cloud_tts.tempo_wert(float(host["cloud_rate"]))
            except (TypeError, ValueError):
                raise HTTPException(422, "Ungültiges Sprechtempo.") from None
    if body.get("llm_backend") not in (None, "api", "cli", "openai", "qwen"):
        raise HTTPException(422, "Unbekannter KI-Zugang.")
    if body.get("tts_engine") not in (None, "dashscope", "mlx_clone", "mlx_custom", "mock"):
        raise HTTPException(422, "Unbekannte Sprachausgabe.")
    return config.save_settings(body)


# ---------- Zugänge: Schlüssel hinterlegen und prüfen ----------

DIENSTE = {"anthropic": "keychain_service", "openai": "openai_keychain_service", "qwen": "dashscope_keychain_service"}


class KeyIn(BaseModel):
    dienst: str
    schluessel: str


class CheckIn(BaseModel):
    was: str


@app.post("/api/zugang/schluessel")
def zugang_schluessel(body: KeyIn):
    """Legt den Schlüssel im macOS-Schlüsselbund ab. Er wird nie in eine Datei geschrieben und nie zurückgegeben."""
    feld = DIENSTE.get(body.dienst)
    if not feld:
        raise HTTPException(422, "Unbekannter Dienst.")
    try:
        ok = keychain.write(config.load_settings()[feld], body.schluessel.strip())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not ok:
        raise HTTPException(500, "Der Schlüsselbund hat den Eintrag nicht angenommen.")
    return {"ok": True}


@app.delete("/api/zugang/schluessel/{dienst}")
def zugang_schluessel_entfernen(dienst: str):
    feld = DIENSTE.get(dienst)
    if not feld:
        raise HTTPException(422, "Unbekannter Dienst.")
    return {"ok": keychain.delete(config.load_settings()[feld])}


@app.post("/api/zugang/pruefen")
def zugang_pruefen(body: CheckIn):
    """Ein kleiner echter Aufruf: zeigt, ob Schlüssel, Modellname und Netz zusammenpassen."""
    s = config.load_settings()
    try:
        if body.was == "skript":
            llm.check(s)
            return {"ok": True, "text": f"Zugang funktioniert: {llm.status(s)['name']}, Modell {llm.status(s)['model']}."}
        if body.was == "stimmen":
            with tempfile.TemporaryDirectory(prefix="podcreator-probe-") as tmp:
                cloud_tts.CloudWorker(s).synth("Das ist ein Test.", s["hosts"]["MARA"]["cloud_voice"], "", "German", str(Path(tmp) / "probe.wav"))
            return {"ok": True, "text": "Zugang funktioniert: Die Cloud-Stimmen antworten."}
    except (llm.LLMError, cloud_tts.CloudError) as exc:
        return {"ok": False, "text": str(exc)}
    raise HTTPException(422, "Unbekannte Prüfung.")


@app.post("/api/lokal/einrichten")
def lokal_einrichten():
    """Lädt auf ausdrücklichen Wunsch Bausteine und Sprachmodell für die lokalen Stimmen (mehrere Gigabyte)."""
    z = lokal.zustand(config.load_settings())
    if not z["moeglich"]:
        raise HTTPException(422, "Lokale Stimmen laufen nur auf Macs mit Apple-Chip.")
    if z["bereit"]:
        raise HTTPException(409, "Die lokalen Stimmen sind schon eingerichtet.")
    _busy_check()
    return jobs.submit("lokal", {}).view()


class SampleIn(BaseModel):
    host: str


@app.post("/api/voices/sample")
def voice_sample(body: SampleIn):
    if body.host not in ("MARA", "JONAS"):
        raise HTTPException(422, "Unbekannter Host.")
    _busy_check()
    return jobs.submit("stimmprobe", {"host": body.host}).view()


@app.get("/api/voices/sample/{name}")
def voice_sample_file(name: str):
    if not re.fullmatch(r"[a-z0-9_]+\.wav", name):
        raise HTTPException(404, "Nicht gefunden.")
    path = config.DATA_DIR / "stimmproben" / name
    if not path.exists():
        raise HTTPException(404, "Nicht gefunden.")
    return FileResponse(path, media_type="audio/wav")


# ---------- Oberfläche ----------

# ---------- Stimmen-Werkstatt ----------

def _stimme(kennung: str) -> dict:
    try:
        return stimmen.laden(kennung)
    except KeyError:
        raise HTTPException(404, "Stimme nicht gefunden.") from None


@app.get("/api/stimmen")
def stimmen_liste():
    s = config.load_settings()
    return {
        "eigene": [stimmen.oeffentlich(stimmen.nachsehen(e["kennung"], s)) if not e["cloud"] and not e["cloud_fehler"] else e for e in stimmen.alle()],
        "lesetext": stimmen.LESETEXT,
        "cloud_moeglich": keychain.exists(s.get("dashscope_keychain_service", "")),
        "lokal": lokal.zustand(s),
    }


@app.post("/api/stimmen/pruefen")
async def stimme_pruefen(dateien: list[UploadFile] = File(...)):
    """Eine oder mehrere Aufnahmen; die App stellt daraus selbst die Klonprobe zusammen."""
    try:
        gelesen = [(await d.read(), d.filename or "") for d in dateien]
        return await asyncio.to_thread(stimmen.pruefe_aufnahmen, gelesen)
    except stimmen.StimmenError as exc:
        raise HTTPException(422, str(exc)) from None


@app.get("/api/stimmen/eingang/{marke}")
def stimme_eingang(marke: str):
    """Die zusammengestellte Klonprobe zum Anhören, bevor sie geklont wird."""
    try:
        return FileResponse(stimmen.eingang_wav(marke), media_type="audio/wav")
    except KeyError:
        raise HTTPException(404, "Die Probe ist nicht mehr da. Bitte die Aufnahmen noch einmal auswählen.") from None


class KlonIn(BaseModel):
    marke: str
    name: str
    einwilligung: bool = False
    wortlaut: str = ""
    geschlecht: str = ""


def _cloud_auftrag(kennung: str) -> dict | None:
    s = config.load_settings()
    if not keychain.exists(s.get("dashscope_keychain_service", "")):
        return None
    _busy_check()
    return jobs.submit("stimme_cloud", {"kennung": kennung}).view()


@app.post("/api/stimmen/klonen")
def stimme_klonen(body: KlonIn):
    if not body.einwilligung:
        raise HTTPException(422, "Klonen geht nur mit deiner eigenen Stimme oder mit der Einwilligung der Person, die spricht.")
    try:
        wav = stimmen.eingang_wav(body.marke)
    except KeyError:
        raise HTTPException(404, "Die Aufnahme ist nicht mehr da. Bitte noch einmal auswählen.") from None
    _busy_check()
    info = stimmen.eingang_info(body.marke)
    # Zusammengestellte Proben haben keinen Wortlaut; die lokale Stimme braucht einen, der genau passt
    wortlaut = body.wortlaut if info.get("wortlaut_passt", True) else ""
    herkunft = f"Aus {info['dateien']} Aufnahmen zusammengestellt" if info.get("dateien", 1) > 1 else "Aufnahme"
    try:
        s = stimmen.anlegen(body.name, "klon", wav, wortlaut, herkunft=herkunft, geschlecht=body.geschlecht if body.geschlecht in ("f", "m") else "",
                            einwilligung={"bestaetigt": True, "zeit": time.strftime("%Y-%m-%dT%H:%M:%S")})
    except stimmen.StimmenError as exc:
        raise HTTPException(422, str(exc)) from None
    wav.unlink(missing_ok=True)
    wav.with_suffix(".json").unlink(missing_ok=True)
    return {"stimme": stimmen.oeffentlich(s), "auftrag": _cloud_auftrag(s["kennung"])}


class EntwurfIn(BaseModel):
    beschreibung: str
    anzahl: int = 2


@app.post("/api/stimmen/entwerfen")
def stimme_entwerfen(body: EntwurfIn):
    b = body.beschreibung.strip()
    if len(b) < 10:
        raise HTTPException(422, "Beschreibe die Stimme in ein, zwei Sätzen: wer spricht, wie tief, wie schnell, in welcher Haltung.")
    if not lokal.zustand(config.load_settings())["entwurf"]:
        raise HTTPException(422, "Zum Entwerfen fehlt das Entwurfsmodell. Es lässt sich hier in der Werkstatt laden.")
    _busy_check()
    return jobs.submit("stimme_entwerfen", {"beschreibung": b[:1000], "anzahl": max(1, min(3, body.anzahl))}).view()


@app.post("/api/stimmen/entwurfsmodell")
def stimme_entwurfsmodell():
    z = lokal.zustand(config.load_settings())
    if not z["moeglich"]:
        raise HTTPException(422, "Entwerfen läuft nur auf Macs mit Apple-Chip.")
    if z["entwurf"]:
        raise HTTPException(409, "Das Entwurfsmodell ist schon da.")
    _busy_check()
    return jobs.submit("design_modell", {}).view()


@app.get("/api/stimmen/entwurf/{name}")
def stimme_entwurf_datei(name: str):
    try:
        return FileResponse(stimmen.entwurf_wav(name), media_type="audio/wav")
    except KeyError:
        raise HTTPException(404, "Nicht gefunden.") from None


class UebernehmenIn(BaseModel):
    entwurf: str
    name: str
    beschreibung: str = ""
    geschlecht: str = ""


@app.post("/api/stimmen/uebernehmen")
def stimme_uebernehmen(body: UebernehmenIn):
    try:
        quelle = stimmen.entwurf_wav(body.entwurf)
    except KeyError:
        raise HTTPException(404, "Der Entwurf ist nicht mehr da.") from None
    _busy_check()
    vorlage = stimmen.als_vorlage_24k(quelle)
    try:
        s = stimmen.anlegen(body.name, "entwurf", vorlage, stimmen.ENTWURF_TEXT, herkunft="Entwurf aus einer Beschreibung",
                            beschreibung=body.beschreibung.strip()[:1000], geschlecht=body.geschlecht if body.geschlecht in ("f", "m") else "")
    except stimmen.StimmenError as exc:
        raise HTTPException(422, str(exc)) from None
    finally:
        vorlage.unlink(missing_ok=True)
    return {"stimme": stimmen.oeffentlich(s), "auftrag": _cloud_auftrag(s["kennung"])}


class VarianteIn(BaseModel):
    halbtoene: float = 0
    klang: str = ""
    name: str = ""


@app.post("/api/stimmen/{kennung}/variante")
def stimme_variante(kennung: str, body: VarianteIn):
    _stimme(kennung)
    _busy_check()
    try:
        s = stimmen.variante(kennung, body.halbtoene, body.klang, body.name)
    except stimmen.StimmenError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"stimme": stimmen.oeffentlich(s), "auftrag": _cloud_auftrag(s["kennung"])}


@app.post("/api/stimmen/{kennung}/cloud")
def stimme_cloud(kennung: str):
    _stimme(kennung)
    a = _cloud_auftrag(kennung)
    if not a:
        raise HTTPException(422, "Für Cloud-Stimmen fehlt der Alibaba-Schlüssel (Einstellungen, Zugänge).")
    return a


@app.post("/api/stimmen/{kennung}/hoerprobe")
def stimme_hoerprobe(kennung: str):
    e = stimmen.oeffentlich(_stimme(kennung))
    s = config.load_settings()
    if config.is_cloud(s) and not e["cloud"]:
        raise HTTPException(422, "Die Stimme ist in der Cloud noch nicht bereit.")
    if s.get("tts_engine") == "mlx_clone" and not e["lokal"]:
        raise HTTPException(422, "Für die lokale Nutzung fehlt der Wortlaut der Aufnahme.")
    _busy_check()
    return jobs.submit("stimmprobe", {"stimme": e["schluessel"], "host": ""}).view()


@app.get("/api/stimmen/{kennung}/vorlage")
def stimme_vorlage(kennung: str):
    _stimme(kennung)
    return FileResponse(stimmen.pfad(kennung) / "probe.wav", media_type="audio/wav")


@app.delete("/api/stimmen/{kennung}")
def stimme_loeschen(kennung: str):
    _stimme(kennung)
    _busy_check()
    s = config.load_settings()
    key = "eigen:" + kennung
    hinweise = stimmen.loeschen(kennung, s)
    # Wo die Stimme eingestellt war, gilt wieder die Voreinstellung
    aenderung: dict = {}
    for h, werte in s["hosts"].items():
        neu = {f: config.DEFAULTS["hosts"][h][f] for f in ("cloud_voice", "local_voice") if werte.get(f) == key}
        if neu:
            aenderung.setdefault("hosts", {})[h] = neu
    v = {f: config.DEFAULTS["vorlesen"][f] for f in ("cloud_voice", "local_voice") if s["vorlesen"].get(f) == key}
    if v:
        aenderung["vorlesen"] = v
    if aenderung:
        config.save_settings(aenderung)
    return {"ok": True, "hinweise": hinweise}


@app.get("/")
def index():
    return FileResponse(config.WEB_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(config.WEB_DIR)), name="static")
