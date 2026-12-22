"""Regieanweisungen für die Sprachsynthese: kurze Sätze in normaler Sprache, die ins Anweisungsfeld der Qwen-Cloud gehen.

Eine Anweisung beschreibt Haltung, Tempo und, wo ein Wort den Sinn trägt, die Betonung in der Form „Betonung auf «Wort»“.
Der Text selbst bekommt keine Markierungen. Hier wird nur geprüft, dass ein betontes Wort auch in dem Stück steht,
das gerade gesprochen wird; sonst fällt dieser Teil der Anweisung weg und der Rest bleibt.
"""
from __future__ import annotations

import re

MAX_ZEICHEN = 120  # Platz für die Regie der Zeile; zusammen mit der Grundhaltung bleibt die Anweisung unter 200 Zeichen

# „Betonung auf «nie»“, auch mit deutschen oder geraden Anführungszeichen, samt dem Satzzeichen davor oder danach
_BETONUNG = re.compile(r"[,;]?\s*Betonung\s+auf\s+[«„\"‚']([^»“\"‘']{1,40})[»“\"‘']\s*[,;.]?", re.I)


def _im_text(wort: str, text: str) -> bool:
    wort = wort.strip()
    return bool(wort) and re.search(r"(?<!\w)" + re.escape(wort) + r"(?!\w)", text, re.I) is not None


def betonung_pruefen(regie: str, text: str) -> str:
    """Behält „Betonung auf «Wort»“ nur, wenn das Wort im Text steht; vereinheitlicht die Anführungszeichen zu «»."""
    regie = (regie or "").strip()
    if not regie:
        return ""

    def ersetze(m: re.Match) -> str:
        wort = m.group(1).strip()
        if not _im_text(wort, text):
            return ", "
        vorn = ", " if m.group(0).lstrip()[:1] in ",;" else (" " if m.start() else "")
        hinten = m.group(0).rstrip()[-1:]
        return f"{vorn}Betonung auf «{wort}»{hinten if hinten in ',;.' else ''} "

    r = _BETONUNG.sub(ersetze, regie)
    r = re.sub(r"\s+([,;.])", r"\1", re.sub(r"\s+", " ", r))
    r = re.sub(r"[,;](\s*[,;.])", r"\1", r).strip(" ,;")
    if not r:
        return ""
    if r[-1] not in ".!?":
        r += "."
    return r[0].upper() + r[1:]


def betonung_begrenzen(turns: list[dict], je_beat: int = 1) -> list[dict]:
    """Lässt „Betonung auf «Wort»“ höchstens je_beat-mal pro Beat stehen, und zwar die letzte: dort läuft ein Beat auf sein Ziel zu.

    Gemessen am 22.12.2026 an einer gehörten Folge: 30 von 61 Beiträgen hatten ein betontes Wort. Ist jedes zweite
    Stück betont, trägt keine Betonung mehr Bedeutung, und sie wirkt zufällig."""
    behalten: dict = {}
    for i, t in enumerate(turns):
        if _BETONUNG.search(t.get("regie") or ""):
            behalten.setdefault(t.get("beat"), []).append(i)
    bleibt = {i for stellen in behalten.values() for i in stellen[-je_beat:]}
    aus = []
    for i, t in enumerate(turns):
        if i not in bleibt and _BETONUNG.search(t.get("regie") or ""):
            t = {**t, "regie": betonung_pruefen(t["regie"], "")}
        aus.append(t)
    return aus


# Anweisungen, die ein Geräusch oder eine Handlung verlangen („stutzt hörbar“, „lacht“), bringen die Cloud-Stimme dazu,
# minutenlang weiterzulauten (gemessen am 20.12.2026: 118 s statt 3 s). Solche Teile fallen weg.
_GERAEUSCH = re.compile(r"\b(?:hörbar\w*|seufz\w*|lach\w*|gelächter|räusper\w*|stutz\w*|atm\w*|atem\w*|kicher\w*|hust\w*|schnaub\w*|gähn\w*|schluchz\w*|stöhn\w*|summ\w*)", re.I)


def ohne_geraeusche(regie: str) -> str:
    """Entfernt die Teile der Anweisung (zwischen Kommas), die ein Geräusch oder eine Handlung beschreiben."""
    teile = [t.strip() for t in re.split(r"[,;]", (regie or "").strip().rstrip("."))]
    behalten = [t for t in teile if t and not _GERAEUSCH.search(t)]
    return ", ".join(behalten) + "." if behalten else ""


def fuer_stimme(regie: str, text: str) -> str:
    """Die Anweisung so, wie sie an die Stimme geht: ohne Geräusche, Betonung nur auf Wörter im Text, gekürzt."""
    return kuerzen(betonung_pruefen(ohne_geraeusche(regie), text))


def kuerzen(regie: str, max_zeichen: int = MAX_ZEICHEN) -> str:
    """Kürzt an einer Komma- oder Wortgrenze statt mitten im Wort."""
    regie = (regie or "").strip()
    if len(regie) <= max_zeichen:
        return regie
    schnitt = regie[:max_zeichen]
    for zeichen in (". ", "; ", ", ", " "):
        pos = schnitt.rfind(zeichen)
        if pos > max_zeichen // 2:
            return schnitt[:pos].rstrip(" ,;") + "."
    return schnitt.rstrip(" ,;") + "."


# Tags im Text nach dem Schema von Alibaba (Model Studio, „Non-real-time speech synthesis“, Abschnitt „Emotion and
# nonverbal tags“, Stand der Seite 09.12.2026, nachgezählt am 23.12.2026: 23 Steuer-Tags, 7 Geräusch-Tags), gültig für
# qwen-audio-3.1-tts-flash und -plus sowie 3.0. Ein Steuer-Tag gilt bis zum nächsten Steuer-Tag, ein Geräusch-Tag setzt
# an seiner Stelle ein Geräusch.
# Zwei Listen: Was die App von selbst setzt (Drehbuch, Vorschlag beim Vorlesen), bleibt bei einer Auswahl, die zu einem
# ruhigen Gespräch passt. Von Hand, im Feinschnitt, geht die ganze Liste, auch Schreien, Weinen, Panik, ASMR und „Dracula“.
TAGS_STEUERUNG = (
    "curious", "amazed", "excited", "serious", "empathetic", "sarcastic", "mischievously",
    "reluctantly", "sad", "tired", "bored", "whispers", "very slowly", "very fast",
)
TAGS_GERAEUSCH = ("laughing", "giggles", "sighing", "gasp", "clears throat")
TAGS_STEUERUNG_ALLE = TAGS_STEUERUNG + (
    "angry", "scornful", "trembling", "panicked", "crying", "shouting", "deep and loud shouting", "asmr", "like dracula",
)
TAGS_GERAEUSCH_ALLE = TAGS_GERAEUSCH + ("cough", "snorts")
# Deutsche Bezeichnungen für die Oberfläche. In den Text und an die Stimme geht immer der Tag selbst.
TAG_NAMEN = {
    "curious": "neugierig", "amazed": "erstaunt", "excited": "begeistert", "serious": "ernst", "empathetic": "einfühlsam",
    "sarcastic": "sarkastisch", "mischievously": "schelmisch", "reluctantly": "widerwillig", "sad": "traurig", "tired": "müde",
    "bored": "gelangweilt", "whispers": "flüstert", "very slowly": "sehr langsam", "very fast": "sehr schnell",
    "angry": "wütend", "scornful": "verächtlich", "trembling": "zitternd", "panicked": "panisch", "crying": "weinend",
    "shouting": "schreit", "deep and loud shouting": "brüllt tief und laut", "asmr": "ganz nah und leise (ASMR)",
    "like dracula": "wie Dracula",
    "laughing": "lacht", "giggles": "kichert", "sighing": "seufzt", "gasp": "schnappt nach Luft",
    "clears throat": "räuspert sich", "cough": "hustet", "snorts": "schnaubt",
}
_TAG = re.compile(r"\[([a-z][a-z ]*[a-z])\]")


def ohne_tags(text: str) -> str:
    """Der gesprochene Wortlaut ohne Tags, Leerraum vereinheitlicht."""
    return re.sub(r"\s+", " ", _TAG.sub(" ", text or "")).strip()


def _gleich(a: str, b: str) -> bool:
    # Tags stehen manchmal mit, manchmal ohne Leerzeichen am Wort: verglichen wird der Wortlaut ohne Leerraum vor Satzzeichen
    norm = lambda s: re.sub(r"\s+([,.;:!?…])", r"\1", re.sub(r"\s+", " ", s)).strip()
    return norm(a) == norm(b)


def tags_pruefen(getaggt: str, text: str, geraeusche: bool = True, max_geraeusche: int = 1, alle: bool = False) -> str:
    """Prüft die Fassung mit Tags gegen den Text. Zurück kommt die bereinigte Fassung oder "" (dann gilt der Text ohne Tags).

    Erlaubt sind nur Tags aus den Listen oben: die ruhige Auswahl, mit alle=True (von Hand gesetzt) die ganze Liste.
    Ein Geräusch-Tag am Ende fällt weg (dort lief die Stimme in Versuchen weiter), ebenso Tags direkt hintereinander
    bis auf den ersten. Ohne Tags muss der Wortlaut Zeichen für Zeichen gleich sein."""
    getaggt = (getaggt or "").strip()
    if not getaggt or not _TAG.search(getaggt) or not _gleich(ohne_tags(getaggt), text):
        return ""
    steuerung, geraeusch = (TAGS_STEUERUNG_ALLE, TAGS_GERAEUSCH_ALLE) if alle else (TAGS_STEUERUNG, TAGS_GERAEUSCH)
    erlaubt = set(steuerung) | (set(geraeusch) if geraeusche else set())
    teile = re.split(r"(\[[a-z][a-z ]*[a-z]\])", getaggt)
    aus, n_geraeusch, letzter_war_tag = [], 0, False
    for t in teile:
        m = _TAG.fullmatch(t)
        if not m:
            if t.strip():
                letzter_war_tag = False
            aus.append(t)
            continue
        name = m.group(1)
        if name not in erlaubt or letzter_war_tag:
            continue
        if name in TAGS_GERAEUSCH_ALLE:
            if n_geraeusch >= max_geraeusche:
                continue
            n_geraeusch += 1
        aus.append(t)
        letzter_war_tag = True
    r = "".join(aus).strip()
    while (m := re.search(r"\s*\[([a-z][a-z ]*[a-z])\]\s*$", r)):  # nichts mehr nach dem letzten Tag
        r = r[: m.start()].rstrip()
    if not _TAG.search(r) or not _gleich(ohne_tags(r), text):
        return ""
    return r


def tags_fehler(getaggt: str, text: str) -> str:
    """Erklärt, warum eine von Hand getaggte Fassung nicht passt; leer, wenn sie passt. Von Hand gilt die ganze Liste."""
    fremd = [m.group(0) for m in re.finditer(r"\[([^\[\]]*)\]", getaggt or "") if m.group(1) not in TAGS_STEUERUNG_ALLE + TAGS_GERAEUSCH_ALLE]
    if fremd:
        return "Diese Tags kennt die Stimme nicht: " + ", ".join(dict.fromkeys(fremd)) + "."
    if not _gleich(ohne_tags(getaggt), text):
        return "Der Wortlaut weicht vom Text ab. Es dürfen nur Tags dazukommen."
    return ""


def geraeusche_in(text: str) -> int:
    return sum(1 for m in _TAG.finditer(text or "") if m.group(1) in TAGS_GERAEUSCH_ALLE)


def tags_fortfuehren(stuecke: list[str]) -> list[str]:
    """Ein langer Beitrag wird geteilt; der Steuer-Tag, der am Ende eines Stücks gilt, steht im nächsten vorn."""
    aus, aktiv = [], None
    for s in stuecke:
        if aktiv and not re.match(r"\s*\[", s):
            s = f"[{aktiv}]{s}"
        for m in _TAG.finditer(s):
            if m.group(1) in TAGS_STEUERUNG_ALLE:
                aktiv = m.group(1)
        aus.append(s)
    return aus
