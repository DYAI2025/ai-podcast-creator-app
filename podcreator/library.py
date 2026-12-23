"""Die Podcast-Bibliothek auf der Platte: ein Ordner je Folge mit episode.json, skript.md und der MP3."""
from __future__ import annotations

import json
import re
import shutil
import time
import unicodedata
import uuid
from pathlib import Path

from . import config, prompts

ID_RE = re.compile(r"^\d{8}-\d{6}-[a-f0-9]{4}$")
_UML = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def slugify(title: str) -> str:
    s = unicodedata.normalize("NFKD", (title or "").translate(_UML)).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")
    if len(s) > 60:  # am Wortende kürzen statt mitten im Wort
        s = s[:60].rsplit("-", 1)[0] if "-" in s[:60] else s[:60]
    return s.rstrip("-") or "podcast"


def ep_dir(ep_id: str) -> Path:
    if not ID_RE.match(ep_id or ""):
        raise KeyError(ep_id)
    return config.PODCAST_DIR / ep_id


def load(ep_id: str) -> dict:
    f = ep_dir(ep_id) / "episode.json"
    if not f.exists():
        raise KeyError(ep_id)
    return json.loads(f.read_text("utf-8"))


def store(ep: dict) -> None:
    d = ep_dir(ep["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "episode.json.tmp"
    tmp.write_text(json.dumps(ep, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(d / "episode.json")


def create(script: dict, contexts: list[dict], topic: str, fmt: str, minutes: int) -> dict:
    config.ensure_dirs()
    ep = {
        "id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4],
        "titel": script["titel"],
        "thema": topic.strip(),
        "format": fmt,
        "format_label": prompts.FORMATS[fmt]["label"],
        "minuten_ziel": minutes,
        "status": "entwurf",
        "erstellt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "kontext": [{"id": c["id"], "title": c["title"], "kind": c["kind"], "origin": c.get("origin", "")} for c in contexts],
        "audio": None,
        "regie_sprache": script.get("regie_sprache", "en"),
        **{k: script[k] for k in ("kernfrage", "beschreibung", "positionen", "beats", "offene_punkte", "fakten", "turns", "pruefung", "llm")},
        **{k: script[k] for k in ("besetzung", "begegnung", "gespraechsziel") if script.get(k)},  # nur bei Folgen mit Figuren aus der Charakter-Bibliothek
    }
    store(ep)
    write_script_md(ep)
    return ep


def create_lesung(titel: str, text: str, vorleser: dict) -> dict:
    """Eine Vorlese-Folge: der eingefügte Text in Abschnitten, gesprochen von einer Stimme. Den Wortlaut legt text.txt ab."""
    from . import vorlesen

    config.ensure_dirs()
    teile = vorlesen.gliedern(text)
    if not teile:
        raise ValueError("Der Text ist leer.")
    titel = (titel or "").strip()[:120] or teile[0]["text"][:60].rstrip(" ,.;:") or "Vorgelesen"
    ep = {
        "id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4],
        "art": "vorlesen",
        "titel": titel,
        "thema": "",
        "format": "vorlesen",
        "format_label": "Vorlesen",
        "status": "entwurf",
        "erstellt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "beschreibung": f"Vorgelesener Text, {vorlesen.anzahl_woerter(text)} Wörter.",
        "kontext": [],
        "audio": None,
        "vorleser": vorleser,
        "turns": [{"sprecher": "LESER", "text": t["text"], "pause_vor": t["pause_vor"], "abschnitt": t["art"]} for t in teile],
    }
    store(ep)
    (ep_dir(ep["id"]) / "text.txt").write_text(text, "utf-8")
    write_script_md(ep)
    return ep


def summary(ep: dict) -> dict:
    audio = ep.get("audio") or {}
    p = ep.get("pruefung") or {}
    return {
        "id": ep["id"],
        "art": ep.get("art", "gespraech"),
        "titel": ep["titel"],
        "thema": ep.get("thema", ""),
        "beschreibung": ep.get("beschreibung", ""),
        "format": ep["format"],
        "format_label": ep.get("format_label", ""),
        "status": ep["status"],
        "erstellt": ep["erstellt"],
        "dauer_s": audio.get("dauer_s"),
        "hat_audio": bool(audio.get("datei")),
        "simuliert": bool(audio.get("simuliert")),
        "mit_kontext": p.get("mit_kontext", True),
        "besetzung": [e.get("name", "") for e in (ep.get("besetzung") or {}).values()],  # leer: Mara und Jonas
        "fakten_belegt": p.get("fakten_belegt", 0),
        "fakten_gesamt": p.get("fakten_gesamt", 0),
    }


def list_all() -> list[dict]:
    config.ensure_dirs()
    out = []
    for d in config.PODCAST_DIR.iterdir():
        if d.is_dir() and ID_RE.match(d.name) and (d / "episode.json").exists():
            try:
                out.append(summary(json.loads((d / "episode.json").read_text("utf-8"))))
            except (OSError, ValueError, KeyError):
                continue
    return sorted(out, key=lambda e: e["erstellt"], reverse=True)


def audio_path(ep: dict) -> Path | None:
    name = (ep.get("audio") or {}).get("datei")
    if not name:
        return None
    p = ep_dir(ep["id"]) / Path(name).name
    return p if p.exists() else None


def save(ep_id: str, title: str | None = None) -> dict:
    """Übernimmt einen Entwurf ins Archiv. Ein neuer Titel benennt auch die MP3 um."""
    ep = load(ep_id)
    if title and title.strip():
        ep["titel"] = title.strip()[:120]
    old = audio_path(ep)
    if old:  # Dateiname folgt dem Titel
        new = old.with_name(slugify(ep["titel"]) + old.suffix)
        if new != old and not new.exists():
            old.rename(new)
            ep["audio"]["datei"] = new.name
    ep["status"] = "gespeichert"
    store(ep)
    write_script_md(ep)
    return ep


def delete(ep_id: str) -> None:
    d = ep_dir(ep_id)
    if d.exists():
        shutil.rmtree(d)


def write_script_md(ep: dict) -> None:
    """Lesbare Fassung von Storyboard, Skript und Belegen neben der MP3."""
    if ep.get("art") == "vorlesen":
        absaetze = [("## " if t.get("abschnitt") == "ueberschrift" else "- " if t.get("abschnitt") == "punkt" else "") + t["text"] for t in ep.get("turns", [])]
        (ep_dir(ep["id"]) / "skript.md").write_text(f"# {ep['titel']}\n\n" + "\n\n".join(absaetze) + "\n", "utf-8")
        return
    hosts = {"MARA": "Mara", "JONAS": "Jonas"}
    besetzung = ep.get("besetzung") or {}
    for platz, e in besetzung.items():
        hosts[platz] = e.get("name") or hosts.get(platz, platz)
    p = ep.get("pruefung") or {}
    lines = [f"# {ep['titel']}", "", f"Format: {ep.get('format_label', ep['format'])}  ", f"Erstellt: {ep['erstellt']}  "]
    if ep.get("kernfrage"):
        lines.append(f"Kernfrage: {ep['kernfrage']}  ")
    if p.get("mit_kontext"):
        lines.append(f"Belegprüfung: {p.get('fakten_belegt', 0)} von {p.get('fakten_gesamt', 0)} Fakten wörtlich im Kontext gefunden, {p.get('fakten_gestrichen', 0)} gestrichen  ")
    else:
        lines.append("Ohne Quellenmaterial entstanden: Aussagen stammen aus dem Modellwissen und sind nicht belegt  ")
    if besetzung:
        lines.append("Besetzung: " + " und ".join(f"{e.get('name', '')} („{e.get('titel', '')}“)" for e in besetzung.values()) + "  ")
    if ep.get("gespraechsziel"):
        lines.append(f"Gesprächsziel: {ep['gespraechsziel']}  ")
    b = ep.get("begegnung") or {}
    if any(b.values()):
        namen = {"reibung": "Reibung", "einig": "Einig", "wendung": "Wendung", "offen": "Bleibt offen"}
        lines += ["", "## Begegnung", ""] + [f"- **{namen[k]}:** {b[k]}" for k in namen if b.get(k)]
    lines += ["", "## Storyboard", ""]
    for b in ep.get("beats", []):
        lines.append(f"{b.get('nr', '?')}. **{b.get('titel', '')}** (Spannung {b.get('spannung', '?')}/5, {b.get('funktion', '')}): {b.get('ziel', '')}")
    lines += ["", "## Gespräch", ""]
    for t in ep.get("turns", []):
        refs = f" [{', '.join(t['fakten'])}]" if t.get("fakten") else ""
        lines.append(f"**{hosts.get(t['sprecher'], t['sprecher'])}:** {t['text']}{refs}")
        lines.append("")
    lines += ["## Faktenbasis", ""]
    marks = {"belegt": "belegt", "modell": "Modellwissen, unbelegt", "nicht_gefunden": "GESTRICHEN, Zitat nicht im Kontext", "zu_kurz": "GESTRICHEN, Zitat zu kurz"}
    for f in ep.get("fakten", []):
        lines.append(f"- **{f['id']}** ({marks.get(f.get('beleg'), f.get('beleg'))}, {f.get('quelle', '')}): {f['aussage']}")
        if f.get("zitat"):
            lines.append(f"  - Zitat: „{f['zitat']}“")
    if ep.get("offene_punkte"):
        lines += ["", "## Offene Punkte", ""] + [f"- {x}" for x in ep["offene_punkte"]]
    lines += ["", "## Quellen", ""] + ([f"- K{i}: {c['title']} ({c['kind']}, {c.get('origin', '')})" for i, c in enumerate(ep.get("kontext", []), 1)] or ["- keine"])
    (ep_dir(ep["id"]) / "skript.md").write_text("\n".join(lines) + "\n", "utf-8")
