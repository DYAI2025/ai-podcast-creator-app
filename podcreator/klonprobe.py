"""Klonprobe aus einer oder mehreren Aufnahmen zusammenstellen, ohne Handarbeit.

Alibaba klont aus genau einer Datei je Stimme. Wie viel davon zählt, legt max_prompt_audio_length fest
(3 bis 30 s, ohne Angabe 10 s). Geprüft am 20.12.2026 in Singapur: 30 s und language_hints ["de"] nimmt der Dienst an,
45 s lehnt er ab ("max_prompt_audio_length should be less than 30.0").

Deshalb baut die App aus allen Aufnahmen eine Probe von höchstens ZIEL_S Sekunden:
  1. jede Aufnahme auf gleiche Sprechlautstärke bringen,
  2. Sprechstellen finden (Stille und lange Pausen fallen weg) und in Abschnitte von 1,2 bis 6 s teilen,
  3. jeden Abschnitt vermessen: Tonhöhe, Tonhöhenumfang, Dynamik, Klangfarbe, Sprechtempo, dazu wie sauber er ist,
  4. mit einem sauberen Abschnitt von mindestens 5 s beginnen (der Dienst verlangt 5 s zusammenhängendes Sprechen)
     und dann jeweils den Abschnitt nehmen, der sich von den schon gewählten am stärksten unterscheidet,
     bevorzugt aus Aufnahmen, die noch nicht vertreten sind,
  5. die Abschnitte mit kurzen Pausen aneinandersetzen.
"""
from __future__ import annotations

import warnings

import numpy as np

ZIEL_S = 29.0  # Länge der fertigen Probe; der Dienst wertet bis zu PROMPT_S aus
PROMPT_S = 30.0  # max_prompt_audio_length beim Klonen
SAAT_S = 5.0
MIN_ABSCHNITT_S = 1.2
MAX_ABSCHNITT_S = 6.0
PAUSE_S = 0.3
RAHMEN_S = 0.02
SPRECHPEGEL_DB = -20.0


def _pegel(a: np.ndarray, sr: int) -> np.ndarray:
    r = max(1, int(sr * RAHMEN_S))
    n = a.size // r
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    return np.sqrt(np.mean(a[: n * r].reshape(n, r) ** 2, axis=1) + 1e-12)


def _rauschboden(pegel: np.ndarray) -> float:
    return max(float(np.percentile(pegel, 10)) if pegel.size else 0.0, 1e-5)


def sprechstellen(a: np.ndarray, sr: int) -> list[tuple[int, int]]:
    """Abschnitte mit Sprache als (Start, Ende) in Abtastwerten, je 1,2 bis 6 s lang."""
    p = _pegel(a, sr)
    if p.size == 0 or p.max() < 1e-4:
        return []
    schwelle = max(_rauschboden(p) * 10 ** (10 / 20), float(p.max()) * 10 ** (-35 / 20), 1e-4)
    an = p > schwelle
    # zusammenhängende Läufe; Lücken unter 0,25 s gehören zum Sprechen
    laeufe, start, luecke = [], None, 0
    max_luecke = int(0.25 / RAHMEN_S)
    for i, s in enumerate(an):
        if s:
            if start is None:
                start = i
            luecke = 0
        elif start is not None:
            luecke += 1
            if luecke > max_luecke:
                laeufe.append((start, i - luecke + 1))
                start, luecke = None, 0
    if start is not None:
        laeufe.append((start, len(an) - luecke))
    r = int(sr * RAHMEN_S)
    rand = int(0.05 / RAHMEN_S)
    min_r, max_r = int(MIN_ABSCHNITT_S / RAHMEN_S), int(MAX_ABSCHNITT_S / RAHMEN_S)
    out = []
    for s, e in laeufe:
        s, e = max(0, s - rand), min(len(p), e + rand)
        while e - s > max_r:  # zu lange Läufe an der leisesten Stelle in der zweiten Hälfte teilen
            fenster = p[s + max_r // 2: s + max_r]
            schnitt = s + max_r // 2 + int(np.argmin(fenster))
            out.append((s, schnitt))
            s = schnitt
        if e - s >= min_r:
            out.append((s, e))
    return [(s * r, e * r) for s, e in out if e - s >= min_r]


def _grundton(x: np.ndarray, sr: int) -> np.ndarray:
    """Grundfrequenz in Halbtönen (relativ zu 100 Hz) je stimmhaftem 40-ms-Fenster."""
    lang, schritt = int(0.04 * sr), int(0.02 * sr)
    if x.size < lang:
        return np.zeros(0)
    n = 1 + (x.size - lang) // schritt
    idx = np.arange(lang)[None, :] + schritt * np.arange(n)[:, None]
    f = x[idx] * np.hanning(lang)[None, :]
    energie = np.sqrt(np.mean(f ** 2, axis=1))
    stimmhaft = energie > np.median(energie) * 0.5
    f = f[stimmhaft]
    if f.size == 0:
        return np.zeros(0)
    spek = np.fft.rfft(f, n=2 * lang, axis=1)
    ak = np.fft.irfft(np.abs(spek) ** 2, axis=1)[:, :lang]
    lo, hi = int(sr / 400), min(int(sr / 70), lang - 1)
    bereich = ak[:, lo:hi]
    lag = lo + np.argmax(bereich, axis=1)
    staerke = bereich[np.arange(bereich.shape[0]), lag - lo] / np.maximum(ak[:, 0], 1e-12)
    lag = lag[staerke > 0.3]
    return 12 * np.log2(sr / lag / 100.0) if lag.size else np.zeros(0)


def merkmale(x: np.ndarray, sr: int) -> np.ndarray:
    """[Tonhöhe, Tonhöhenumfang, Dynamik, Klangfarbe, Sprechtempo] eines Abschnitts."""
    f0 = _grundton(x, sr)
    p = _pegel(x, sr)
    db = 20 * np.log10(p[p > p.max() * 0.05]) if p.size else np.zeros(0)
    spek = np.abs(np.fft.rfft(x[: sr * 8]))
    freq = np.fft.rfftfreq(min(x.size, sr * 8), 1 / sr)
    schwerpunkt = float(np.sum(freq * spek) / max(float(np.sum(spek)), 1e-12))
    # Silbenrate: Spitzen der geglätteten Hüllkurve je Sekunde
    huelle = np.convolve(p, np.ones(5) / 5, mode="same") if p.size >= 5 else p
    spitzen = 0
    if huelle.size >= 3:
        mitte = huelle[1:-1]
        spitzen = int(np.sum((mitte > huelle[:-2]) & (mitte >= huelle[2:]) & (mitte > huelle.max() * 0.2)))
    return np.array([
        float(np.median(f0)) if f0.size else np.nan,
        float(np.std(f0)) if f0.size > 2 else np.nan,
        float(np.std(db)) if db.size > 2 else np.nan,
        float(np.log(max(schwerpunkt, 1.0))),
        spitzen / max(x.size / sr, 1e-6),
    ])


def angleichen(a: np.ndarray, sr: int, ziel_db: float = SPRECHPEGEL_DB) -> np.ndarray:
    """Bringt die Sprechstellen einer Aufnahme auf ziel_db (Effektivwert), ohne zu übersteuern."""
    p = _pegel(a, sr)
    if p.size == 0 or p.max() < 1e-5:
        return a
    sprech = p[p > max(_rauschboden(p) * 3, p.max() * 0.05)]
    rms = float(np.sqrt(np.mean(sprech ** 2))) if sprech.size else float(np.sqrt(np.mean(a ** 2)))
    gain = 10 ** (ziel_db / 20) / max(rms, 1e-6)
    spitze = float(np.max(np.abs(a))) * gain
    if spitze > 0.95:
        gain *= 0.95 / spitze
    return (a * gain).astype(np.float32)


def auswaehlen(abschnitte: list[dict], ziel_s: float = ZIEL_S) -> list[tuple[int, float]]:
    """Wählt Abschnitte bis ziel_s: zuerst einen sauberen von mindestens SAAT_S, dann die vielfältigsten.

    Gibt [(Index, genutzte Sekunden)] zurück; der letzte Abschnitt wird gekürzt, wenn nur er die Lücke noch füllt.
    """
    if not abschnitte:
        return []
    q = np.array([x["qualitaet"] for x in abschnitte])
    nutzbar = [i for i in range(len(abschnitte)) if q[i] >= 0.3] or list(range(len(abschnitte)))
    m = np.array([abschnitte[i]["merkmale"] for i in range(len(abschnitte))], dtype=float)
    with warnings.catch_warnings():  # Spalten ganz ohne Wert (etwa keine stimmhaften Stellen) ergeben 0
        warnings.simplefilter("ignore", RuntimeWarning)
        spalten_mittel = np.nan_to_num(np.nanmean(m, axis=0))
    m = np.where(np.isnan(m), spalten_mittel, m)
    sd = m.std(axis=0)
    z = (m - m.mean(axis=0)) / np.where(sd > 1e-9, sd, 1.0)
    dauer = np.array([x["dauer_s"] for x in abschnitte])
    lang = [i for i in nutzbar if dauer[i] >= SAAT_S]
    saat = max(lang or nutzbar, key=lambda i: (q[i] + 0.05 * dauer[i]) if lang else dauer[i])
    saat_s = min(float(dauer[saat]), ziel_s)
    gewaehlt, summe = [(saat, saat_s)], saat_s
    dateien = {abschnitte[saat]["datei"]}

    def wert(i: int) -> float:
        abstand = min(float(np.linalg.norm(z[i] - z[k])) for k, _ in gewaehlt)
        return abstand + (0.8 if abschnitte[i]["datei"] not in dateien else 0.0) + 0.5 * q[i] + 0.05 * dauer[i]

    while True:
        rest = ziel_s - summe - PAUSE_S
        frei = [i for i in nutzbar if all(i != k for k, _ in gewaehlt)]
        passend = [i for i in frei if dauer[i] <= rest]
        if passend:
            best = max(passend, key=wert)
            laenge = float(dauer[best])
        elif frei and rest >= 2.0:  # Lücke am Schluss mit dem Anfang des besten verbliebenen Abschnitts füllen
            best, laenge = max(frei, key=wert), rest
        else:
            break
        gewaehlt.append((best, laenge))
        dateien.add(abschnitte[best]["datei"])
        summe += laenge + PAUSE_S
    return gewaehlt


def zusammenstellen(aufnahmen: list[tuple[str, np.ndarray]], sr: int, ziel_s: float = ZIEL_S) -> tuple[np.ndarray, dict]:
    """aufnahmen: [(Name, Mono-Audio mit sr)]. Gibt (Probe, Bericht) zurück.

    Bericht: {"abschnitte", "genutzt" {Name: Sekunden}, "sprechzeit_s" {Name: Sekunden}, "rauschabstand_db" {Name: dB},
              "unveraendert": True, wenn eine einzelne kurze Aufnahme nur angeglichen wurde}.
    """
    bericht = {"abschnitte": 0, "genutzt": {}, "sprechzeit_s": {}, "rauschabstand_db": {}, "unveraendert": False}
    abschnitte, geglichen = [], []
    for n, (name, roh) in enumerate(aufnahmen):
        a = angleichen(roh, sr)
        geglichen.append(a)
        p = _pegel(roh, sr)
        boden = _rauschboden(p) if p.size else 1e-5
        stellen = sprechstellen(a, sr)
        bericht["sprechzeit_s"][name] = round(sum(e - s for s, e in stellen) / sr, 1)
        bericht["genutzt"][name] = 0.0
        snrs = []
        for s, e in stellen:
            stueck_roh = roh[s:e]
            snr = 20 * np.log10(max(float(np.sqrt(np.mean(stueck_roh ** 2))), 1e-9) / boden)
            snrs.append(snr)
            uebersteuert = float(np.mean(np.abs(stueck_roh) >= 0.99))
            abschnitte.append({
                "datei": n, "name": name, "start": s, "ende": e, "dauer_s": (e - s) / sr,
                "qualitaet": float(np.clip(snr / 40.0, 0, 1) - 5 * uebersteuert),
                "merkmale": merkmale(a[s:e], sr),
            })
        bericht["rauschabstand_db"][name] = round(float(np.median(snrs)), 1) if snrs else 0.0

    # Eine einzelne Aufnahme, die schon passt, bleibt ganz (dann stimmt auch ihr Wortlaut für die lokale Stimme)
    if len(aufnahmen) == 1 and abschnitte:
        a = geglichen[0]
        s0, e1 = abschnitte[0]["start"], abschnitte[-1]["ende"]
        if (e1 - s0) / sr <= ziel_s:
            probe = a[s0:e1]
            bericht.update(abschnitte=len(abschnitte), unveraendert=True)
            bericht["genutzt"][aufnahmen[0][0]] = round(probe.size / sr, 1)
            return _fertig(probe, sr), bericht

    wahl = auswaehlen(abschnitte, ziel_s)
    if not wahl:
        return np.zeros(0, dtype=np.float32), bericht
    reihenfolge = [wahl[0]] + sorted(wahl[1:], key=lambda w: (abschnitte[w[0]]["datei"], abschnitte[w[0]]["start"]))
    stille = np.zeros(int(PAUSE_S * sr), dtype=np.float32)
    teile = []
    for i, laenge in reihenfolge:
        x = abschnitte[i]
        stueck = geglichen[x["datei"]][x["start"]: min(x["ende"], x["start"] + int(laenge * sr))]
        n = min(int(0.01 * sr), stueck.size // 2)
        if n:
            stueck = stueck.copy()
            rampe = np.linspace(0, 1, n, dtype=np.float32)
            stueck[:n] *= rampe
            stueck[-n:] *= rampe[::-1]
        if teile:
            teile.append(stille)
        teile.append(stueck)
        bericht["genutzt"][x["name"]] = round(bericht["genutzt"][x["name"]] + stueck.size / sr, 1)
    bericht["abschnitte"] = len(reihenfolge)
    return _fertig(np.concatenate(teile), sr), bericht


def _fertig(a: np.ndarray, sr: int) -> np.ndarray:
    spitze = float(np.max(np.abs(a))) if a.size else 0.0
    if spitze > 0.89:  # Spitzen höchstens -1 dBFS
        a = a * (0.89 / spitze)
    return a.astype(np.float32)
