"""Einen eingefügten Text so vorlesen lassen, wie er ist: kein Skript, keine Umformulierung, nur Gliederung und Pausen.

Der Wortlaut bleibt unangetastet. Entfernt werden nur Satzzeichen der Formatierung, die niemand vorlesen würde
(Markdown-Rauten, Sternchen, Aufzählungsstriche, Link-Adressen). Absätze werden zu eigenen Abschnitten mit Pausen davor;
hart umbrochene Zeilen, wie sie beim Kopieren aus PDFs entstehen, werden wieder zu Sätzen zusammengefügt.
"""
from __future__ import annotations

import re

MAX_ZEICHEN = 100_000
# Eine Sprechanweisung nimmt der Dienst mit höchstens 200 Zeichen an (siehe cloud_tts._request)
MAX_STIL = 200
STANDARD_STIL = "Liest einen Text natürlich und unaufgeregt vor, mit ruhigem Erzähltempo und klarer Betonung."

# Pausen vor einem Abschnitt in Sekunden
PAUSE_ANFANG = 0.3
PAUSE_ABSATZ = 0.8
PAUSE_NACH_UEBERSCHRIFT = 0.6
PAUSE_ZEILE = 0.4  # zwischen Aufzählungspunkten oder Zeilen eines Absatzes, die für sich stehen
PAUSE_SATZGRUPPE = 0.3  # innerhalb eines langen Absatzes, wo er für die Synthese geteilt werden muss

_SATZENDE = re.compile(r"[.!?…:;\"“”»«')\]]$")
_AUFZAEHLUNG = re.compile(r"^\s*(?:[-*•–]\s+|\d{1,3}[.)]\s+)")
_UEBERSCHRIFT = re.compile(r"^\s*#{1,6}\s+")


def _saeubern(zeile: str) -> str:
    z = _UEBERSCHRIFT.sub("", zeile)
    z = re.sub(r"^\s*[-*•–]\s+", "", z)  # Aufzählungszeichen; nummerierte Punkte bleiben, die Zahl wird gesprochen
    z = re.sub(r"!?\[([^\]]+)\]\([^)]*\)", r"\1", z)  # Markdown-Link: nur der Linktext
    z = re.sub(r"(\*\*|__|`)", "", z)
    z = re.sub(r"(?<!\w)\*(\S[^*]*\S|\S)\*(?!\w)", r"\1", z)  # *kursiv*
    return re.sub(r"\s+", " ", z).strip()


def gliedern(text: str) -> list[dict]:
    """Zerlegt den Text in Abschnitte mit Pause davor: [{"text", "pause_vor", "art"}], art = absatz | ueberschrift | punkt."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    teile: list[dict] = []
    for bi, block in enumerate(re.split(r"\n\s*\n", text)):
        zeilen = [z for z in block.split("\n") if z.strip()]
        if not zeilen:
            continue
        laufend = ""
        erste_im_block = True

        def abschliessen(art: str) -> None:
            nonlocal laufend, erste_im_block
            t = laufend.strip()
            laufend = ""
            if not t:
                return
            if not teile:
                pause = PAUSE_ANFANG
            elif teile[-1]["art"] == "ueberschrift":
                pause = PAUSE_NACH_UEBERSCHRIFT
            elif erste_im_block:
                pause = PAUSE_ABSATZ
            else:
                pause = PAUSE_ZEILE
            teile.append({"text": t, "pause_vor": pause, "art": art})
            erste_im_block = False

        for zi, roh in enumerate(zeilen):
            ist_ueberschrift = bool(_UEBERSCHRIFT.match(roh))
            ist_punkt = bool(_AUFZAEHLUNG.match(roh))
            z = _saeubern(roh)
            if not z:
                continue
            naechste = zeilen[zi + 1] if zi + 1 < len(zeilen) else None
            if ist_ueberschrift or ist_punkt:
                abschliessen("absatz")
                laufend = z
                abschliessen("ueberschrift" if ist_ueberschrift else "punkt")
                continue
            laufend = f"{laufend} {z}".strip()
            if naechste is None:
                # einzelne kurze Zeile ohne Satzzeichen, für sich als Block: eine Überschrift
                art = "ueberschrift" if len(zeilen) == 1 and len(z) <= 80 and not _SATZENDE.search(z) else "absatz"
                abschliessen(art)
            elif not _SATZENDE.search(z) and len(z) < 40 and laufend == z and naechste.strip()[:1].isupper():
                # kurze Zeile ohne Satzende vor einem neuen Satz: Überschrift ohne Leerzeile darunter
                abschliessen("ueberschrift")
            elif _AUFZAEHLUNG.match(naechste) or _UEBERSCHRIFT.match(naechste):
                abschliessen("absatz")
        abschliessen("absatz")
    return teile


def anzahl_woerter(text: str) -> int:
    return len((text or "").split())
