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
