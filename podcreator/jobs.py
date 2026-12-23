"""Aufträge laufen nacheinander in einem Hintergrund-Thread; die Oberfläche fragt den Stand ab."""
from __future__ import annotations

import queue
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid

from . import config, ingest, library, llm, lokal, render, scriptgen, stimmen, tts, vorlesen

# Anteil jeder Stufe am Gesamtfortschritt einer Generierung
WEIGHTS = {"kontext": 0.01, "storyboard": 0.08, "pruefung": 0.01, "skript": 0.10, "stimmen": 0.78, "schnitt": 0.02}
STAGES = list(WEIGHTS)
LOKAL_WEIGHTS = {"bausteine": 0.15, "modell": 0.85}
LESEN_WEIGHTS = {"betonung": 0.15, "stimmen": 0.8, "schnitt": 0.05}
# Aufträge der Stimmen-Werkstatt haben je nur eine Stufe
WERKSTATT = {"stimme_entwerfen": "entwerfen", "stimme_cloud": "cloud", "design_modell": "modell"}
STAGE_LABEL = {
    "kontext": "Kontext lesen",
    "storyboard": "Fakten und Storyboard",
    "pruefung": "Belege prüfen",
    "skript": "Gespräch schreiben",
    "stimmen": "Stimmen sprechen",
    "schnitt": "Schneiden und kodieren",
    "bausteine": "Bausteine laden",
    "modell": "Sprachmodell laden",
    "betonung": "Betonung planen",
    "entwerfen": "Stimmen entwerfen",
    "cloud": "Stimme in der Cloud anlegen",
}


class Job:
    def __init__(self, kind: str, params: dict):
        self.id = uuid.uuid4().hex[:10]
        self.kind = kind
        self.params = params
        self.status = "wartet"  # wartet | laeuft | fertig | fehler | abgebrochen
        self.stage = ""
        self.stage_progress = 0.0
        self.eta_s: float | None = None
        self.log: list[dict] = []
        self.result: dict = {}
        self.error = ""
        self.created = time.time()
        self.started: float | None = None
        self.finished: float | None = None
        self.cancel = threading.Event()

    def say(self, msg: str) -> None:
        self.log.append({"t": time.strftime("%H:%M:%S"), "msg": msg})

    def set(self, stage: str, frac: float, eta: float | None = None) -> None:
        self.stage, self.stage_progress, self.eta_s = stage, max(0.0, min(1.0, frac)), eta

    def overall(self) -> float:
        if self.status == "fertig":
            return 1.0
        if self.kind in WERKSTATT:
            return self.stage_progress
        gewichte = LOKAL_WEIGHTS if self.kind == "lokal" else LESEN_WEIGHTS if self.kind == "vorlesen" else WEIGHTS
        stages = {"generieren": STAGES, "lokal": list(LOKAL_WEIGHTS), "vorlesen": list(LESEN_WEIGHTS)}.get(self.kind, ["stimmen", "schnitt"])
        total = sum(gewichte[s] for s in stages)
        done = 0.0
        for s in stages:
            if s == self.stage:
                done += gewichte[s] * self.stage_progress
                break
            done += gewichte[s]
        return done / total if self.stage in stages else 0.0

    def view(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "stage": self.stage,
            "stage_label": STAGE_LABEL.get(self.stage, self.stage),
            "stage_progress": round(self.stage_progress, 3),
            "progress": round(self.overall(), 3),
            "eta_s": round(self.eta_s) if self.eta_s is not None else None,
            "elapsed_s": round((self.finished or time.time()) - self.started) if self.started else 0,
            "log": self.log[-200:],
            "result": self.result,
            "error": self.error,
            "params": {k: v for k, v in self.params.items() if k in ("topic", "format", "minutes", "episode_id", "host", "betonung", "nur_planen", "kennung", "anzahl", "stimme")},
        }


_jobs: dict[str, Job] = {}
_queue: "queue.Queue[Job]" = queue.Queue()
_current: Job | None = None
_thread: threading.Thread | None = None
_lock = threading.Lock()


def submit(kind: str, params: dict) -> Job:
    global _thread
    job = Job(kind, params)
    with _lock:
        _jobs[job.id] = job
        for old in sorted(_jobs.values(), key=lambda j: j.created)[:-30]:  # nur die letzten 30 behalten
            if old.status not in ("wartet", "laeuft"):
                _jobs.pop(old.id, None)
        if not _thread or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, daemon=True)
            _thread.start()
    _queue.put(job)
    return job


def get(job_id: str) -> Job | None:
    return _jobs.get(job_id)


def active() -> Job | None:
    """Der laufende oder nächste wartende Auftrag, damit die Oberfläche nach einem Neuladen wieder andocken kann."""
    if _current and _current.status == "laeuft":
        return _current
    waiting = [j for j in _jobs.values() if j.status == "wartet"]
    return min(waiting, key=lambda j: j.created) if waiting else None


def cancel(job_id: str) -> bool:
    job = _jobs.get(job_id)
    if not job or job.status not in ("wartet", "laeuft"):
        return False
    job.cancel.set()
    if job.status == "laeuft" and job.stage in ("stimmen", "entwerfen"):
        tts.kill_worker()
    return True


def _loop() -> None:
    global _current
    while True:
        job = _queue.get()
        if job.cancel.is_set():
            job.status, job.finished = "abgebrochen", time.time()
            continue
        _current = job
        job.status, job.started = "laeuft", time.time()
        try:
            _run(job)
            job.status = "fertig"
        except render.Cancelled:
            job.status = "abgebrochen"
            job.say("Abgebrochen. Bereits gesprochene Zeilen bleiben erhalten und werden beim nächsten Vertonen übernommen.")
        except (llm.LLMError, tts.TTSError, ingest.IngestError, stimmen.StimmenError, lokal.LokalError, ValueError) as exc:
            job.status, job.error = "fehler", str(exc)
            job.say(f"Fehler: {exc}")
        except Exception as exc:  # unerwartet: Meldung zeigen, Details ins Log
            job.status, job.error = "fehler", f"{type(exc).__name__}: {exc}"
            job.say(f"Unerwarteter Fehler: {type(exc).__name__}: {exc}")
            try:
                with open(config.DATA_DIR / "fehler.log", "a", encoding="utf-8") as f:
                    f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} Auftrag {job.kind}\n{traceback.format_exc()}")
            except OSError:
                pass
        finally:
            if job.cancel.is_set() and job.status == "laeuft":
                job.status = "abgebrochen"
            job.finished = time.time()
            _current = None


def _run(job: Job) -> None:
    # Lange Aufträge sollen nicht am Leerlauf-Ruhezustand scheitern (nur macOS; ein erzwungener Ruhezustand pausiert den Auftrag nur).
    awake = None
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        # -w: endet von selbst, falls der Server mitten im Auftrag beendet wird
        awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _run_job(job)
    finally:
        if awake:
            awake.terminate()


def _run_job(job: Job) -> None:
    settings = config.load_settings()
    p = job.params
    if p.get("llm_backend") in ("api", "cli"):
        settings["llm_backend"] = p["llm_backend"]

    if job.kind == "lokal":
        try:
            lokal.richte_ein(settings, job.say, lambda s, f: job.set(s, f), job.cancel.is_set)
        except lokal.Abgebrochen:
            raise render.Cancelled() from None
        return

    if job.kind == "design_modell":
        job.set("modell", 0.0)
        try:
            lokal.lade_bausteine(job.say, job.cancel.is_set)
            lokal.lade_modell(stimmen.DESIGN_MODELL, stimmen.DESIGN_MODELL_GB, job.say, lambda f: job.set("modell", f), job.cancel.is_set)
        except lokal.Abgebrochen:
            raise render.Cancelled() from None
        job.say("Das Entwurfsmodell ist bereit.")
        return

    if job.kind == "stimme_entwerfen":
        job.set("entwerfen", 0.02)
        job.result = {"entwuerfe": []}
        namen = stimmen.entwerfen(p["beschreibung"], int(p["anzahl"]), settings, job.say, lambda f: job.set("entwerfen", f), job.cancel.is_set)
        job.result = {"entwuerfe": namen}
        if job.cancel.is_set():
            raise render.Cancelled()
        return

    if job.kind == "stimme_cloud":
        job.set("cloud", 0.1)
        stimmen.in_cloud_bringen(p["kennung"], settings, job.say, job.cancel.is_set)
        job.result = {"kennung": p["kennung"]}
        job.set("cloud", 1.0)
        return

    if job.kind == "stimmprobe":
        job.set("stimmen", 0.1)
        job.result = {"sample": render.sample(p.get("host", ""), settings, job.say, p.get("stimme"))}
        return

    if job.kind == "generieren":
        job.set("kontext", 0.0)
        contexts = []
        for cid in p.get("context_ids", []):
            ctx = ingest.get_context(cid)
            if ctx:
                contexts.append(ctx)
        job.say(f"{len(contexts)} Kontexte, zusammen {sum(c['words'] for c in contexts)} Wörter." if contexts else "Kein Kontext gewählt: Die Folge entsteht aus dem Modellwissen und wird als unbelegt markiert.")
        besetzung = None
        if p.get("charaktere"):
            from . import charaktere

            besetzung = charaktere.besetzen(p["charaktere"], settings)
            for e in besetzung.values():
                if e["stimme_fehlt"]:
                    job.say(f"Achtung: Die Stimme von {e['name']} ist gerade nicht bereit. {e['name']} spricht mit der Stimme des Platzes.")
        script = scriptgen.make_script(
            contexts, p.get("topic", ""), p["format"], int(p["minutes"]), settings, job.say, lambda s, f: job.set(s, f), besetzung=besetzung, ziel=p.get("ziel", "")
        )
        if job.cancel.is_set():
            raise render.Cancelled()
        ep = library.create(script, contexts, p.get("topic", ""), p["format"], int(p["minutes"]))
        job.result = {"episode_id": ep["id"]}
        cost = script["llm"].get("cost_usd") or 0
        job.say(f"Skript gespeichert: „{ep['titel']}“." + (f" API-Kosten rund {cost:.2f} US-Dollar.".replace(".", ",", 1) if cost else ""))
        ep_id = ep["id"]
    else:  # vertonen oder vorlesen
        ep_id = p["episode_id"]
        job.result = {"episode_id": ep_id}

    if job.kind == "vorlesen" and p.get("betonung"):
        job.set("betonung", 0.0)
        ep = library.load(ep_id)
        if settings.get("tts_engine") == "mlx_clone":
            job.say("Die lokalen Stimmen nehmen keine Sprechanweisungen an; die Betonung je Abschnitt entfällt.")
        else:
            job.say(f"Betonung wird geplant: {len(ep['turns'])} Abschnitte, der Wortlaut bleibt unverändert.")
            res = vorlesen.plane_betonung(ep["turns"], (ep.get("vorleser") or {}).get("stil", ""), settings, job.say, lambda f: job.set("betonung", f), job.cancel.is_set)
            if job.cancel.is_set():
                raise render.Cancelled()
            ep["regie_sprache"] = "de"
            ep["betonung"] = {"geplant": True, "wer": res["wer"].get("name"), "modell": res["wer"].get("model"), "cost_usd": res["cost_usd"]}
            library.store(ep)
            job.say("Betonung geplant." + (f" Kosten rund {res['cost_usd']:.2f} US-Dollar.".replace(".", ",", 1) if res["cost_usd"] else ""))
        job.set("betonung", 1.0)

    if job.kind == "vorlesen" and p.get("nur_planen"):  # Feinschnitt: erst ansehen und anpassen, vertont wird danach
        ep = library.load(ep_id)
        ep["regie_sprache"] = "de"
        library.store(ep)
        job.say("Vorschlag steht. Tags und Regie lassen sich jetzt je Abschnitt ansehen und ändern; vertont wird erst danach.")
        return

    if settings.get("tts_engine") == "mock":
        job.say("Hinweis: Die Stimmen sind SIMULIERT (Testtöne). Unter System auf Qwen3-TTS umstellen.")
    render.render(ep_id, settings, job.say, lambda s, f, eta=None: job.set(s, f, eta), job.cancel.is_set)
