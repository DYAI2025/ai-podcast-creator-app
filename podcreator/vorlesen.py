"""Einen eingefügten Text so vorlesen lassen, wie er ist: kein Skript, keine Umformulierung, nur Gliederung und Pausen.

Der Wortlaut bleibt unangetastet. Entfernt werden nur Satzzeichen der Formatierung, die niemand vorlesen würde
(Markdown-Rauten, Sternchen, Aufzählungsstriche, Link-Adressen). Absätze werden zu eigenen Abschnitten mit Pausen davor;
hart umbrochene Zeilen, wie sie beim Kopieren aus PDFs entstehen, werden wieder zu Sätzen zusammengefügt.
"""
from __future__ import annotations

import re

from . import regie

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
PAUSE_TRENNER = 1.4  # an einer Trennlinie (---, ***), die selbst nicht gesprochen wird

_SATZENDE = re.compile(r"[.!?…:;\"“”»«')\]]$")
_AUFZAEHLUNG = re.compile(r"^\s*(?:[-*•–]\s+|\d{1,3}[.)]\s+)")
_UEBERSCHRIFT = re.compile(r"^\s*#{1,6}\s+")
_TRENNER = re.compile(r"^\s*(?:[-*_=~—–•·]\s*){3,}$")  # Trennlinie aus Markdown oder Textverarbeitung
_ZITAT = re.compile(r"^\s*(?:>\s*)+")
_FUSSNOTE = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
_UMBRUCH = "\u2063"  # markiert einen ausdrücklichen Zeilenumbruch (<br>), damit Verszeilen nicht zusammenlaufen


def sprechbar(text: str) -> bool:
    """Enthält der Text etwas, das eine Stimme sprechen kann (mindestens einen Buchstaben oder eine Ziffer)?"""
    return bool(re.search(r"[^\W_]", text or ""))


def _saeubern(zeile: str) -> str:
    z = _ZITAT.sub("", zeile.replace(_UMBRUCH, ""))
    z = _UEBERSCHRIFT.sub("", z)
    z = _FUSSNOTE.sub("", z)
    z = re.sub(r"^\s*[-*•–]\s+", "", z)  # Aufzählungszeichen; nummerierte Punkte bleiben, die Zahl wird gesprochen
    z = re.sub(r"!?\[([^\]]+)\]\([^)]*\)", r"\1", z)  # Markdown-Link: nur der Linktext
    z = re.sub(r"(\*\*|__|`)", "", z)
    z = re.sub(r"(?<!\w)\*(\S[^*]*\S|\S)\*(?!\w)", r"\1", z)  # *kursiv*
    return re.sub(r"\s+", " ", z).strip()


def gliedern(text: str) -> list[dict]:
    """Zerlegt den Text in Abschnitte mit Pause davor: [{"text", "pause_vor", "art"}], art = absatz | ueberschrift | punkt."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    # HTML aus Webseiten oder Editoren: Zeilenumbrüche bleiben Zeilenumbrüche, übrige Tags fallen weg
    text = re.sub(r"<br\s*/?>\s*", "\n" + _UMBRUCH, text, flags=re.I)
    text = re.sub(r"</?(?:p|div|li|h[1-6])(?:\s[^>]*)?>", "\n\n", text, flags=re.I)
    text = re.sub(r"</?[A-Za-z][^<>]*>", "", text)
    teile: list[dict] = []
    trenner = False  # eine Trennlinie wartet darauf, als lange Pause vor dem nächsten Abschnitt zu wirken
    for bi, block in enumerate(re.split(r"\n\s*\n", text)):
        zeilen = [z for z in block.split("\n") if z.strip()]
        if not zeilen:
            continue
        laufend = ""
        erste_im_block = True

        def abschliessen(art: str) -> None:
            nonlocal laufend, erste_im_block, trenner
            t = laufend.strip()
            laufend = ""
            if not sprechbar(t):  # nur Satzzeichen oder Symbole: nichts zu sprechen
                return
            if trenner and teile:
                pause = PAUSE_TRENNER
            elif not teile:
                pause = PAUSE_ANFANG
            elif teile[-1]["art"] == "ueberschrift":
                pause = PAUSE_NACH_UEBERSCHRIFT
            elif erste_im_block:
                pause = PAUSE_ABSATZ
            else:
                pause = PAUSE_ZEILE
            teile.append({"text": t, "pause_vor": pause, "art": art})
            erste_im_block = False
            trenner = False

        for zi, roh in enumerate(zeilen):
            if _TRENNER.match(roh):
                abschliessen("absatz")
                trenner = True
                continue
            ist_ueberschrift = bool(_UEBERSCHRIFT.match(roh))
            ist_punkt = bool(_AUFZAEHLUNG.match(roh))
            if laufend and (roh.startswith(_UMBRUCH) or _ZITAT.match(roh)):
                abschliessen("zeile")  # ausdrücklicher Umbruch oder neue Zitatzeile: eigene Zeile mit kurzer Pause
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


REGIE_SYSTEM = (
    "Du bist Sprechregisseur für eine deutsche Sprachsynthese. Du bekommst einen Text in nummerierten Abschnitten. "
    "Für jeden Abschnitt schreibst du eine Regieanweisung, wie du sie einer Sprecherin im Studio geben würdest: auf Deutsch, "
    "in normaler Sprache, sechs bis sechzehn Wörter, höchstens 110 Zeichen. Sie sagt, wie der Abschnitt gemeint ist: "
    "die Haltung oder das Gefühl dahinter, das Tempo und, wo ein einzelnes Wort den Sinn trägt, genau dieses Wort in der Form "
    "„Betonung auf «Wort»“. Das Wort in «» steht genau so im Abschnitt; höchstens eins pro Abschnitt. "
    "Beispiele: „Ruhig, ein bisschen verschmitzt, Betonung auf «nie».“ oder „Nachdenklich, langsamer, lässt den Schluss wirken.“ "
    "Die Anweisung beschreibt nur, wie die Worte gesprochen werden, nie ein Geräusch oder eine Handlung: nicht „hörbar“, „lacht“, "
    "„seufzt“, „stutzt“, „räuspert sich“, „atmet“. Du änderst den Text nicht und gibst ihn nicht wieder. Der Grundton ist ein natürliches Vorlesen, nicht Bühne und nicht "
    "Werbung: Gefühl ja, Übertreibung nein. Mehr Nachdruck nur, wo der Text selbst zuspitzt. Keine Wörter wie begeistert, "
    "euphorisch, dramatisch, übertrieben, laut oder schreiend. "
    "Zusätzlich kannst du je Abschnitt im Feld „ton“ einen Ton-Tag der Stimme wählen, genau eins dieser Wörter: {ton}. "
    "Er steht vor dem Abschnitt und färbt ihn als Ganzes. Wähle ihn nur, wo der Abschnitt deutlich so klingt; sonst bleibt „ton“ leer."
).format(ton=", ".join(regie.TAGS_STEUERUNG))
REGIE_JE_AUFRUF = 60  # Abschnitte pro Anfrage, damit auch lange Texte in die Antwort passen


def regie_auftrag(abschnitte: list[str], stil: str) -> str:
    teile = "\n".join(f"[{i}] {t}" for i, t in enumerate(abschnitte, 1))
    grund = f"Grundhaltung für den ganzen Text, von der Hörerin vorgegeben: {stil}\n\n" if stil else ""
    return (
        f"{grund}TEXT IN ABSCHNITTEN:\n{teile}\n\n"
        'Antworte nur mit JSON: {"regie": [{"nr": 1, "anweisung": "…", "ton": "…"}, …]}, '
        f"genau ein Eintrag je Abschnitt, nr 1 bis {len(abschnitte)}."
    )


MAX_GERAEUSCHE_JE_ABSCHNITT = 3  # von Hand gesetzt; der Ausreißer-Schutz beim Vertonen gilt trotzdem


def abschnitte_uebernehmen(turns: list[dict], eingaben: list[dict]) -> dict:
    """Übernimmt Regie und Tags, die im Feinschnitt je Abschnitt gesetzt wurden. Der Text der Abschnitte bleibt unangetastet.

    Passt ein Abschnitt nicht, wird nichts übernommen und "fehler" nennt die Abschnitte. "hinweise" nennt Abschnitte,
    deren Eingabe gekürzt wurde (Tag am Ende, Tag direkt nach Tag, zu viele Geräusche, Geräusch-Wörter in der Regie)."""
    if len(eingaben) != len(turns):
        raise ValueError(f"Erwartet {len(turns)} Abschnitte, gekommen sind {len(eingaben)}.")
    fehler, hinweise, neu = [], [], []
    for i, (t, e) in enumerate(zip(turns, eingaben), 1):
        roh = re.sub(r"\s+", " ", str(e.get("stimme") or "")).strip()
        stimme = ""
        if roh:
            grund = regie.tags_fehler(roh, t["text"])
            if grund:
                fehler.append(f"Abschnitt {i}: {grund}")
                continue
            stimme = regie.tags_pruefen(roh, t["text"], max_geraeusche=MAX_GERAEUSCHE_JE_ABSCHNITT, alle=True)
            if regie.ohne_tags(roh) != roh and stimme != roh:
                hinweise.append(i)
        roh_regie = re.sub(r"\s+", " ", str(e.get("regie") or "")).strip()
        anweisung = regie.fuer_stimme(roh_regie, t["text"])
        if roh_regie and anweisung != roh_regie and i not in hinweise:
            hinweise.append(i)
        neu.append((stimme, anweisung))
    if fehler:
        return {"ok": False, "fehler": fehler, "hinweise": []}
    for t, (stimme, anweisung) in zip(turns, neu):
        t["stimme"], t["regie"] = stimme, anweisung
    return {"ok": True, "fehler": [], "hinweise": hinweise}


def plane_betonung(turns: list[dict], stil: str, settings: dict, say, fortschritt, abgebrochen) -> dict:
    """Schreibt je Abschnitt eine Sprechanweisung in turn["regie"]. Der Text der Abschnitte bleibt, wie er ist."""
    from . import llm, regie, scriptgen

    kosten = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    for start in range(0, len(turns), REGIE_JE_AUFRUF):
        if abgebrochen():
            break
        stueck = turns[start : start + REGIE_JE_AUFRUF]
        daten, nutz = scriptgen._ask_json(
            REGIE_SYSTEM, regie_auftrag([t["text"] for t in stueck], stil), 4000, settings, say, "Betonung planen"
        )
        for k in kosten:
            kosten[k] += nutz.get(k, 0) or 0
        je_nr, ton_je_nr = {}, {}
        for e in daten.get("regie") or []:
            try:
                je_nr[int(e.get("nr"))] = scriptgen._clean_line(e.get("anweisung", ""))
                ton_je_nr[int(e.get("nr"))] = str(e.get("ton") or "").strip().strip("[]").lower()
            except (TypeError, ValueError, AttributeError):
                continue
        for i, t in enumerate(stueck, 1):
            t["regie"] = regie.fuer_stimme(je_nr.get(i, ""), t["text"])
            # Ton-Tag nur vorn und nur aus der Liste; Geräusche setzt das Vorlesen nie von selbst. Der Wortlaut bleibt (tags_pruefen prüft das).
            ton = ton_je_nr.get(i, "")
            t["stimme"] = regie.tags_pruefen(f"[{ton}]{t['text']}", t["text"], geraeusche=False) if ton in regie.TAGS_STEUERUNG else ""
        fortschritt(min(1.0, (start + len(stueck)) / len(turns)))
    fehlt = sum(1 for t in turns if not t.get("regie"))
    if fehlt:
        say(f"Für {fehlt} von {len(turns)} Abschnitten kam keine Anweisung zurück; sie werden mit der Grundhaltung gelesen.")
    return {**kosten, "wer": llm.status(settings)}
