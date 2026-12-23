"""Vom Kontext zum Skript: Faktenbasis und Storyboard, maschinelle Belegprüfung, dann das Gespräch."""
from __future__ import annotations

import re
from typing import Callable

from . import config, llm, prompts, regie

SPEAKERS = ("MARA", "JONAS")
Log = Callable[[str], None]


def _tokens(s: str) -> str:
    return " ".join(re.findall(r"\w+", (s or "").lower()))


def check_facts(facts: list[dict], contexts: list[dict]) -> list[dict]:
    """Prüft für jeden Fakt, ob sein Zitat wörtlich im Kontext steht.

    Verglichen werden die Wortfolgen ohne Satzzeichen und Groß-/Kleinschreibung.
    Ergebnis je Fakt im Feld "beleg": belegt | nicht_gefunden | zu_kurz | modell.
    """
    haystacks = {f"K{i}": f" {_tokens(c['text'])} " for i, c in enumerate(contexts, 1)}
    out = []
    for n, fact in enumerate(facts, 1):
        f = dict(fact)
        f["id"] = str(f.get("id") or f"F{n}")
        f["aussage"] = str(f.get("aussage") or "").strip()
        quote = _tokens(str(f.get("zitat") or ""))
        src = str(f.get("quelle") or "").upper()
        if not contexts or src == "MODELL":
            f["quelle"], f["beleg"] = "MODELL", "modell"
        elif len(quote.split()) < 5:
            f["beleg"] = "zu_kurz"
        elif src in haystacks and f" {quote} " in haystacks[src]:
            f["quelle"], f["beleg"] = src, "belegt"
        else:
            hit = next((k for k, h in haystacks.items() if f" {quote} " in h), None)
            if hit:
                f["quelle"], f["beleg"] = hit, "belegt"
            else:
                f["beleg"] = "nicht_gefunden"
        if f["aussage"]:
            out.append(f)
    return out


def _clean_line(text: str) -> str:
    t = re.sub(r"\[[^\]]*\]", " ", str(text or ""))
    t = re.sub(r"[*_#`]+", "", t)
    t = t.replace("…", "...")
    return re.sub(r"\s+", " ", t).strip()


def _clean_stimme(text: str) -> str:
    """Wie _clean_line, aber die Tags in eckigen Klammern bleiben stehen."""
    t = re.sub(r"[*_#`]+", "", str(text or "")).replace("…", "...")
    return re.sub(r"\s+", " ", t).strip()


def clean_turns(raw_turns: list, valid_fact_ids: set[str], namen: dict[str, str] | None = None) -> list[dict]:
    """Bringt die Beiträge des Modells in die feste Form. `namen` übersetzt, wie das Modell die Sprecher nennt (etwa "A", "B"
    oder die Rufnamen zweier Figuren), auf die zwei Plätze MARA und JONAS."""
    turns = []
    raw_turns = [t for t in (raw_turns or []) if isinstance(t, dict)]
    max_geraeusche = max(1, len(raw_turns) // 5)  # Geräusche höchstens in jedem fünften Beitrag
    n_geraeusche = 0
    for t in raw_turns:
        if not isinstance(t, dict):
            continue
        sp = str(t.get("sprecher") or "").strip().upper()
        sp = (namen or {}).get(sp, sp)
        if sp not in SPEAKERS:
            continue
        text = _clean_line(t.get("text"))
        if not text:
            continue
        try:
            beat = int(t.get("beat") or 0)
        except (TypeError, ValueError):
            beat = 0
        stimme = regie.tags_pruefen(_clean_stimme(t.get("stimme")), text, geraeusche=n_geraeusche < max_geraeusche)
        n_geraeusche += regie.geraeusche_in(stimme)
        turns.append(
            {
                "sprecher": sp,
                "text": text,
                "stimme": stimme,
                "regie": regie.fuer_stimme(_clean_line(t.get("regie")), text),
                "beat": beat,
                "fakten": [str(x) for x in (t.get("fakten") or []) if str(x) in valid_fact_ids],
            }
        )
    return regie.betonung_begrenzen(turns)


KURZER_SATZ = 7  # Wörter; darunter gilt ein Satz als kurz
ERKLAERT_AB = 12  # Wörter; ab hier erklärt ein Beitrag etwas, darunter ist er Einwurf oder Reaktion


def sprechfluss(turns: list[dict]) -> dict:
    """Misst, ob das Gespräch in Bögen geschrieben ist oder in Stakkato.

    Für die Stimme ist jeder Punkt ein Schlusston mit Pause. Reiht ein Beitrag viele kurze Sätze aneinander, klingt er
    abgelesen, egal wie gut die Stimme ist. Gezählt wird nur in Beiträgen, die etwas erklären; Einwürfe dürfen kurz sein."""
    laengen, kette_max = [], 0
    for t in turns:
        text = str(t.get("text") or "")
        if len(text.split()) < ERKLAERT_AB:
            continue
        kette = 0
        for satz in re.split(r"(?<=[.!?])\s+", text):
            n = len(satz.split())
            if not n:
                continue
            laengen.append(n)
            kette = kette + 1 if n < KURZER_SATZ else 0
            kette_max = max(kette_max, kette)
    if not laengen:
        return {"saetze": 0, "woerter_je_satz": 0.0, "anteil_kurz": 0.0, "laengste_kette": 0, "abgehackt": False}
    anteil = sum(1 for n in laengen if n < KURZER_SATZ) / len(laengen)
    return {
        "saetze": len(laengen),
        "woerter_je_satz": round(sum(laengen) / len(laengen), 1),
        "anteil_kurz": round(anteil, 2),
        "laengste_kette": kette_max,
        "abgehackt": anteil > 0.4 or kette_max >= 4,
    }


def _budget_contexts(contexts: list[dict], max_chars: int, log: Log) -> list[dict]:
    total = sum(len(c["text"]) for c in contexts)
    if total <= max_chars:
        return contexts
    ratio = max_chars / total
    log(f"Kontext hat {total:,} Zeichen, Grenze sind {max_chars:,}. Jeder Kontext wird auf {ratio:.0%} gekürzt.".replace(",", "."))
    return [{**c, "text": c["text"][: int(len(c["text"]) * ratio)]} for c in contexts]


def _ask_json(system: str, user: str, max_tokens: int, settings: dict, log: Log, what: str, on_chars=None) -> tuple[dict, dict]:
    usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    last_err: Exception | None = None
    for attempt in (1, 2):
        res = llm.complete(system, user, max_tokens, settings, on_chars)
        for k in usage:
            usage[k] += res.get(k, 0)
        try:
            return llm.parse_json(res["text"]), usage
        except llm.LLMError as exc:
            last_err = exc
            log(f"{what}: Antwort war kein gültiges JSON, Versuch {attempt} von 2.")
    raise llm.LLMError(f"{what}: {last_err}")


def _merken(eintrag: dict) -> dict:
    from . import charaktere

    return charaktere.merken(eintrag)


def _sprechernamen(besetzung: dict) -> dict[str, str]:
    """Wie das Modell die zwei Figuren nennen darf: A und B (so verlangt es der Auftrag), ihre Rufnamen oder die Plätze selbst."""
    namen = {str(besetzung[platz]["name"]).strip().upper(): platz for platz in SPEAKERS}
    namen.update({"A": "MARA", "B": "JONAS", "FIGUR A": "MARA", "FIGUR B": "JONAS"})  # fest: Ein Rufname wie „B“ verschiebt sie nicht
    return namen


_ZAHL = "zwei|drei|vier|fünf|sechs|sieben|acht|neun"
_ZEHNER = "zwanzig|dreißig|vierzig|fünfzig|sechzig|siebzig|achtzig|neunzig"
_ZAHLWORT = re.compile(
    rf"\b(?:(?:{_ZAHL}|zehn|elf|zwölf|{_ZEHNER}|hundert|tausend|dutzend|hälfte|drittel|viertel|doppelt)"
    rf"|(?:ein|{_ZAHL})und(?:{_ZEHNER})|(?:{_ZAHL}|drei)zehn|sechzehn|siebzehn"
    rf"|(?:ein|{_ZAHL}|zehn|elf|zwölf|{_ZEHNER})?(?:hundert|tausend)\w*|(?:{_ZAHL})(?:mal|fach|tens)"
    rf"|million(?:en)?|milliarden?|billion(?:en)?)\b"
)


def _zahlen(text: str) -> set[str]:
    """Zahlen eines Beitrags, als Ziffern und als Zahlwörter. Nur ganze Wörter: „Zweifel“ und „gemacht“ sind keine Zahl."""
    return set(re.findall(r"\d+", text)) | set(_ZAHLWORT.findall(text.lower()))


def abgeschriebenes_neu_schreiben(turns: list[dict], besetzung: dict, settings: dict, log: Log) -> tuple[list[dict], dict, dict]:
    """Findet Beiträge, die eine Tonprobe oder Beschreibung ihrer Figur fast wörtlich übernehmen, und lässt nur diese neu schreiben.

    Eine Neufassung gilt nur, wenn sie nicht wieder abschreibt, keine neue Zahl einführt und etwa so lang ist wie das Original.
    Sonst bleibt der Beitrag, wie er war, und das Protokoll sagt es. Zurück: Beiträge, Zählung, Verbrauch."""
    from . import charaktere

    usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    treffer = charaktere.abgeschrieben(turns, besetzung)
    stand = {"gefunden": len(treffer), "neu_geschrieben": 0}
    if not treffer:
        return turns, stand, usage
    art = {"tonprobe": "eine Tonprobe", "feld": "die Beschreibung"}
    log(f"Figuren: {len(treffer)} Beitrag/Beiträge übernehmen fast wörtlich {' oder '.join(sorted({art[t['art']] for t in treffer}))} ihrer Figur. Sie werden neu geschrieben.")
    try:
        antwort, usage = _ask_json(prompts.system(besetzung), prompts.umschreiben_prompt(turns, treffer, besetzung), 6000, settings, log, "Neufassung")
    except llm.LLMError as exc:
        log(f"Achtung: Die Neufassung ist ausgefallen ({exc}). Beitrag {', '.join(str(t['nr']) for t in treffer)} bleibt abgeschrieben.")
        return turns, stand, usage
    neu = {}
    for z in antwort.get("zeilen") or []:
        if isinstance(z, dict):
            try:
                neu[int(z.get("nr"))] = _clean_line(z.get("text"))
            except (TypeError, ValueError):
                continue
    turns = [dict(t) for t in turns]
    for x in treffer:
        alt = turns[x["nr"] - 1]
        text = neu.get(x["nr"], "")
        grund = ""
        if not text:
            grund = "keine Neufassung geliefert"
        elif not _zahlen(text) <= _zahlen(alt["text"]):
            grund = "die Neufassung führt eine neue Zahl ein"
        elif not 0.6 <= len(text) / max(1, len(alt["text"])) <= 1.6:
            grund = "die Neufassung ist deutlich kürzer oder länger"
        elif charaktere.abgeschrieben([{**alt, "text": text}], besetzung):
            grund = "die Neufassung schreibt wieder ab"
        if grund:
            log(f"Achtung: Beitrag {x['nr']} bleibt, wie er war ({grund}). Er übernimmt fast wörtlich: „{x['stelle']}“")
            continue
        alt.update(text=text, stimme="", regie=regie.fuer_stimme(alt.get("regie", ""), text))  # die Tags galten dem alten Wortlaut
        stand["neu_geschrieben"] += 1
    if stand["neu_geschrieben"]:
        was = "Tonprobe" if any(t["art"] == "tonprobe" for t in treffer) else "Beschreibung"
        log(f"Figuren: {stand['neu_geschrieben']} von {len(treffer)} Beiträgen neu geschrieben, damit keine {was} wörtlich im Gespräch steht.")
    return turns, stand, usage


def make_script(
    contexts: list[dict],
    topic: str,
    fmt: str,
    minutes: int,
    settings: dict,
    log: Log,
    progress: Callable[[str, float], None],
    besetzung: dict | None = None,
    ziel: str = "",
) -> dict:
    """Vom Material zum Drehbuch. Mit einer Besetzung (charaktere.besetzen) sprechen zwei Figuren aus der Bibliothek;
    ihre Haltung ersetzt den festen Host-Text, und `ziel` gibt auf Wunsch vor, worauf ihr Gespräch hinausläuft."""
    if fmt not in prompts.FORMATS:
        raise ValueError(f"Unbekanntes Format: {fmt}")
    if not contexts and not topic.strip():
        raise ValueError("Ohne Kontext braucht es mindestens ein Thema.")
    words = minutes * config.tempo(settings)
    # Cloud-Stimmen erwarten die Sprechanweisung in der Sprache des Textes. Die lokalen Vorlagenstimmen nutzen keine,
    # mit deutscher Regie lässt sich die Folge aber später ohne Verlust in der Cloud neu vertonen. Englisch braucht nur das alte lokale Modell.
    regie_de = settings.get("tts_engine") != "mlx_custom"
    contexts = _budget_contexts(contexts, int(settings.get("max_context_chars", 300000)), log)
    usage_total = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}

    # 1) Faktenbasis und Storyboard
    progress("storyboard", 0.0)
    wer = llm.status(settings)
    log(f"Storyboard: {wer['model']} ({wer['name']}).")
    board, usage = _ask_json(
        prompts.system(besetzung),
        prompts.storyboard_prompt(contexts, topic, fmt, minutes, words, figuren=bool(besetzung)),
        16000,
        settings,
        log,
        "Storyboard",
        lambda n: progress("storyboard", min(0.95, n / 9000)),
    )
    for k in usage_total:
        usage_total[k] += usage[k]
    if not isinstance(board.get("beats"), list) or not board["beats"]:
        raise llm.LLMError("Das Storyboard enthält keine Beats.")

    # 2) Belegprüfung: nur auffindbare Zitate tragen die Folge
    progress("pruefung", 0.0)
    facts = check_facts(board.get("fakten") or [], contexts)
    ok = [f for f in facts if f["beleg"] in ("belegt", "modell")]
    dropped = [f for f in facts if f["beleg"] not in ("belegt", "modell")]
    if contexts:
        log(f"Belegprüfung: {len(ok)} von {len(facts)} Fakten wörtlich im Kontext gefunden, {len(dropped)} gestrichen.")
        if facts and len(ok) < 0.5 * len(facts):
            log("Achtung: Mehr als die Hälfte der Fakten war nicht belegbar. Die Folge wird dünner als geplant.")
        if not ok:
            raise llm.LLMError("Kein einziger Fakt ließ sich im Kontext belegen. Die Folge wird nicht geschrieben.")
    else:
        log(f"Ohne Kontext: {len(ok)} Aussagen aus dem Modellwissen, nicht belegt.")
    ok_ids = {f["id"] for f in ok}
    for beat in board["beats"]:
        beat["fakten"] = [x for x in (beat.get("fakten") or []) if str(x) in ok_ids]
    progress("pruefung", 1.0)

    # 3) Gespräch
    progress("skript", 0.0)
    script, usage = _ask_json(
        prompts.system(besetzung),
        prompts.script_prompt(board, ok, fmt, minutes, words, bool(contexts), regie_de, besetzung=besetzung, ziel=ziel),
        min(64000, 10000 + words * 4),
        settings,
        log,
        "Skript",
        lambda n: progress("skript", min(0.97, n / max(1, words * 9))),
    )
    for k in usage_total:
        usage_total[k] += usage[k]
    turns = clean_turns(script.get("turns"), ok_ids, _sprechernamen(besetzung) if besetzung else None)
    if len(turns) < 6:
        raise llm.LLMError("Das Skript enthält zu wenige Redebeiträge.")
    begegnung, abschrift = None, None
    if besetzung:
        roh = script.get("begegnung") if isinstance(script.get("begegnung"), dict) else {}
        begegnung = {k: _clean_line(roh.get(k))[:400] for k in ("reibung", "einig", "wendung", "offen")}
        a, b = (besetzung[p] for p in SPEAKERS)
        log(f"Besetzung: {a['name']} („{a['titel']}“) und {b['name']} („{b['titel']}“).")
        if begegnung["reibung"]:
            log(f"Begegnung: {begegnung['reibung']}")
        turns, abschrift, usage = abgeschriebenes_neu_schreiben(turns, besetzung, settings, log)
        for k in usage_total:
            usage_total[k] += usage[k]
    n_words = sum(len(t["text"].split()) for t in turns)
    log(f"Skript: {len(turns)} Beiträge, {n_words} Wörter (Ziel {words}).")
    fluss = sprechfluss(turns)
    mittel = f"{fluss['woerter_je_satz']:.1f}".replace(".", ",")
    log(f"Sprechfluss: im Mittel {mittel} Wörter je Satz in den Erklärpassagen, {fluss['anteil_kurz']:.0%} kurze Sätze, längste Kette {fluss['laengste_kette']}.")
    if fluss["abgehackt"]:
        log("Achtung: Das Skript ist abgehackt geschrieben (viele kurze Sätze hintereinander). Vertont klingt das eher vorgelesen als gesprochen.")
    used = {x for t in turns for x in t["fakten"]}
    progress("skript", 1.0)

    return {
        "titel": str(board.get("titel") or topic or "Ohne Titel").strip()[:120],
        "kernfrage": str(board.get("kernfrage") or "").strip(),
        "beschreibung": str(board.get("beschreibung") or "").strip(),
        "positionen": board.get("positionen") if fmt == "kontrovers" and not besetzung else None,
        "besetzung": {p: _merken(besetzung[p]) for p in SPEAKERS} if besetzung else None,
        "begegnung": begegnung,
        "gespraechsziel": ziel.strip()[:600] if besetzung else "",
        "beats": board["beats"],
        "offene_punkte": [str(p) for p in (board.get("offene_punkte") or [])],
        "fakten": facts,
        "turns": turns,
        "regie_sprache": "de" if regie_de else "en",
        "pruefung": {
            "mit_kontext": bool(contexts),
            "fakten_gesamt": len(facts),
            "fakten_belegt": sum(1 for f in facts if f["beleg"] == "belegt"),
            "fakten_gestrichen": len(dropped),
            "fakten_im_skript": len(used),
            "woerter": n_words,
            "ziel_woerter": words,
            "sprechfluss": fluss,
            **({"abgeschrieben": abschrift} if abschrift is not None else {}),
        },
        "llm": {
            "backend": settings.get("llm_backend"),
            "name": wer["name"],
            "model": wer["model"],
            "effort": settings.get("llm_effort"),
            **usage_total,
            "cost_usd": round(usage_total["cost_usd"], 4),
        },
    }
