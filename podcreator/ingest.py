"""Kontexte einlesen: txt, md, pdf, YouTube-Transkript, eingefügter Text."""
from __future__ import annotations

import io
import json
import re
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from . import config

TEXT_EXT = {".txt", ".md", ".markdown"}
ALLOWED_EXT = TEXT_EXT | {".pdf"}
MAX_UPLOAD_BYTES = 60 * 1024 * 1024
_ID_RE = re.compile(r"^[a-f0-9]{12}$")


class IngestError(Exception):
    """Fehler mit einer Meldung, die der Nutzer lesen kann."""


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("­", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _store(title: str, kind: str, origin: str, text: str) -> dict:
    text = _clean(text)
    if len(text) < 40:
        raise IngestError("Der Kontext enthält zu wenig Text (unter 40 Zeichen).")
    config.ensure_dirs()
    ctx = {
        "id": uuid.uuid4().hex[:12],
        "title": title.strip()[:160] or "Ohne Titel",
        "kind": kind,
        "origin": origin,
        "chars": len(text),
        "words": len(text.split()),
        "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "text": text,
    }
    (config.CONTEXT_DIR / f"{ctx['id']}.json").write_text(json.dumps(ctx, ensure_ascii=False), "utf-8")
    return _meta(ctx)


def _meta(ctx: dict) -> dict:
    return {k: v for k, v in ctx.items() if k != "text"}


def add_file(filename: str, data: bytes) -> dict:
    name = Path(filename or "datei").name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise IngestError(f"{name}: Dateityp {ext or '(ohne Endung)'} wird nicht gelesen. Erlaubt sind txt, md und pdf.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise IngestError(f"{name}: Datei ist größer als 60 MB.")
    if ext == ".pdf":
        text = _pdf_text(name, data)
        kind = "pdf"
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        kind = "md" if ext != ".txt" else "txt"
    return _store(Path(name).stem, kind, name, text)


def _pdf_text(name: str, data: bytes) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as exc:  # pypdf wirft je nach Defekt verschiedene Fehler
        raise IngestError(f"{name}: PDF lässt sich nicht lesen ({type(exc).__name__}).") from exc
    text = "\n\n".join(pages)
    if len(text.strip()) < 40:
        raise IngestError(f"{name}: Das PDF enthält keinen auslesbaren Text. Vermutlich ein Scan ohne Texterkennung.")
    # Silbentrennung am Zeilenende zusammenziehen
    return re.sub(r"(\w)-\n(\w)", r"\1\2", text)


def add_text(title: str, text: str) -> dict:
    return _store(title or "Eingefügter Text", "txt", "Eingabe", text or "")


def youtube_id(url: str) -> str | None:
    url = (url or "").strip()
    if re.fullmatch(r"[\w-]{11}", url):
        return url
    try:
        u = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    except ValueError:
        return None
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host == "youtu.be":
        vid = u.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if u.path == "/watch":
            vid = urllib.parse.parse_qs(u.query).get("v", [""])[0]
        else:
            m = re.match(r"^/(?:shorts|embed|live|v)/([\w-]{11})", u.path)
            vid = m.group(1) if m else ""
    else:
        return None
    return vid if re.fullmatch(r"[\w-]{11}", vid or "") else None


def _youtube_title(vid: str) -> str:
    try:
        q = urllib.parse.urlencode({"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"})
        with urllib.request.urlopen(f"https://www.youtube.com/oembed?{q}", timeout=10) as r:
            return json.loads(r.read().decode("utf-8")).get("title") or f"YouTube {vid}"
    except Exception:
        return f"YouTube {vid}"


def add_youtube(url: str) -> dict:
    vid = youtube_id(url)
    if not vid:
        raise IngestError("Das ist kein gültiger YouTube-Link.")
    try:
        from youtube_transcript_api import YouTubeTranscriptApi

        api = YouTubeTranscriptApi()
        listing = api.list(vid)
        try:
            tr = listing.find_manually_created_transcript(["de", "en"])
        except Exception:
            try:
                tr = listing.find_transcript(["de", "en"])
            except Exception:
                tr = next(iter(listing))
        fetched = tr.fetch()
        text = " ".join(s.text.replace("\n", " ") for s in fetched)
        lang = getattr(tr, "language_code", "?")
    except StopIteration as exc:
        raise IngestError("Für dieses Video gibt es kein Transkript.") from exc
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError(f"Transkript nicht abrufbar ({type(exc).__name__}). Hat das Video Untertitel?") from exc
    text = re.sub(r"\[(?:Musik|Music|Applaus|Applause)\]", " ", text, flags=re.I)
    return _store(_youtube_title(vid), "youtube", f"https://www.youtube.com/watch?v={vid} (Transkript {lang})", text)


def list_contexts() -> list[dict]:
    config.ensure_dirs()
    out = []
    for f in config.CONTEXT_DIR.glob("*.json"):
        try:
            out.append(_meta(json.loads(f.read_text("utf-8"))))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda c: c.get("added_at", ""), reverse=True)


def get_context(ctx_id: str) -> dict | None:
    if not _ID_RE.match(ctx_id or ""):
        return None
    f = config.CONTEXT_DIR / f"{ctx_id}.json"
    if not f.exists():
        return None
    return json.loads(f.read_text("utf-8"))


def delete_context(ctx_id: str) -> bool:
    if not _ID_RE.match(ctx_id or ""):
        return False
    f = config.CONTEXT_DIR / f"{ctx_id}.json"
    if f.exists():
        f.unlink()
        return True
    return False
