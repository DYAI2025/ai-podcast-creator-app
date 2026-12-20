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
