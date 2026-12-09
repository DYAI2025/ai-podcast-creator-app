"""Verwaltet den Synthese-Prozess: starten, Zeilen sprechen lassen, nach Leerlauf wieder beenden (gibt rund 6 GB RAM frei)."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time

from . import config

IDLE_SECONDS = 300


class TTSError(Exception):
    pass


class Worker:
    def __init__(self, engine: str, model: str):
        self.engine, self.model = engine, model
        self.proc: subprocess.Popen | None = None
        self.load_s = 0.0
        self.speakers: list[str] = []
        self.last_used = time.time()
        self.busy = False
        self._n = 0

    def start(self) -> None:
        config.ensure_dirs()
        self._errlog = open(config.DATA_DIR / "tts_worker.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "podcreator.tts_worker", "--engine", self.engine, "--model", self.model, "--voices", str(config.VOICES_DIR)],
            cwd=str(config.APP_DIR),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._errlog,
            text=True,
            encoding="utf-8",
        )
        msg = self._read()
        if not msg.get("ready"):
            self.close()
            raise TTSError(f"Sprachmodell lässt sich nicht laden: {msg.get('error', 'unbekannter Fehler')}")
        self.load_s = msg.get("load_s", 0.0)
        self.speakers = msg.get("speakers") or []

    def _read(self) -> dict:
        assert self.proc and self.proc.stdout
        while True:
            line = self.proc.stdout.readline()
            if line == "":
                raise TTSError("Der Synthese-Prozess wurde beendet. Details in library/tts_worker.log.")
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except ValueError:
                    continue

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def synth(self, text: str, speaker: str, instruct: str, language: str, out_path: str) -> dict:
        if not self.alive():
            raise TTSError("Der Synthese-Prozess läuft nicht.")
        self._n += 1
        req = {"id": self._n, "text": text, "speaker": speaker, "instruct": instruct, "language": language, "out": out_path}
        self.busy = True
        try:
            assert self.proc and self.proc.stdin
            try:
                self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise TTSError("Der Synthese-Prozess nimmt keine Aufträge mehr an.") from exc
            msg = self._read()
        finally:
            self.busy = False
            self.last_used = time.time()
        if not msg.get("ok"):
            raise TTSError(msg.get("error", "Synthese fehlgeschlagen"))
        return msg

    def close(self) -> None:
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.stdin.write('{"cmd": "quit"}\n')
                p.stdin.flush()
                p.wait(timeout=5)
            except Exception:
                p.kill()
        try:
            self._errlog.close()
        except Exception:
            pass

    def kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()


_lock = threading.Lock()
_worker: Worker | None = None
_reaper_started = False


def _reaper() -> None:
    global _worker
    while True:
        time.sleep(30)
        with _lock:
            w = _worker
            if w and not w.busy and time.time() - w.last_used > IDLE_SECONDS:
                w.close()
                _worker = None


def get_worker(settings: dict) -> Worker:
    """Gibt den laufenden Prozess zurück oder startet einen neuen (Modell laden dauert auf dem M1 rund 1 bis 2 Minuten)."""
    global _worker, _reaper_started
    engine = settings.get("tts_engine", "mlx_clone")
    model = settings.get("tts_model_clone" if engine == "mlx_clone" else "tts_model", "")
    if engine == "dashscope":
        from . import cloud_tts

        try:
            return cloud_tts.CloudWorker(settings)
        except cloud_tts.CloudError as exc:
            raise TTSError(str(exc)) from exc
    with _lock:
        if _worker and _worker.alive() and (_worker.engine, _worker.model) == (engine, model):
            _worker.last_used = time.time()
            return _worker
        if _worker:
            _worker.close()
        w = Worker(engine, model)
        _worker = w  # schon vor dem Laden eintragen, damit ein Abbruch den Prozess erreicht
        try:
            w.start()
        except Exception:
            _worker = None
            raise
        if not _reaper_started:
            threading.Thread(target=_reaper, daemon=True).start()
            _reaper_started = True
        return w


def kill_worker() -> None:
    global _worker
    w = _worker
    if w:
        w.kill()
        _worker = None


def worker_state() -> dict:
    w = _worker
    return {"loaded": bool(w and w.alive()), "busy": bool(w and w.busy), "load_s": w.load_s if w else 0}
