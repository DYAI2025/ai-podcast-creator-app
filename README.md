# AI Podcast Creator

Lokale App für den Mac: Kontexte laden, Claude schreibt daraus ein Gespräch für zwei Hosts,
Qwen3-TTS spricht es auf dem Rechner ein. Am Ende steht eine MP3, abspielbar in der App und als Datei im Ordner.

## Starten

Doppelklick auf `Podcast-Terminal starten.command`. Die App öffnet sich im Browser unter `http://127.0.0.1:8791/`
(ist der Port belegt, nimmt sie den nächsten freien). Das Terminal-Fenster offen lassen; `Ctrl+C` beendet die App.

## Was sie braucht

- macOS auf Apple Silicon, Python 3.12, `uv`, `ffmpeg`
- Qwen3-TTS im lokalen Hugging-Face-Cache: `mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit`
- Für das Skript einen der beiden Zugänge:
  - Anthropic-API: Schlüssel im macOS-Schlüsselbund (Eintrag einstellbar unter System, Standard `destill-anthropic-api-key`)
  - Claude-Abo: installierte `claude`-CLI

## Ablauf einer Sendung

1. **Kontext**: txt, md, pdf oder YouTube-Link (Transkript). Liegt danach als JSON in `library/contexts/`.
2. **Faktenbasis und Storyboard** (Claude Opus 5.5, Effort medium): Jede Aussage bekommt ein wörtliches Zitat aus dem Kontext.
3. **Belegprüfung** (ohne KI): Die App sucht jedes Zitat Wort für Wort im Kontext. Was nicht auffindbar ist, wird gestrichen
   und steht dem Skript nicht zur Verfügung.
4. **Gespräch**: Claude schreibt den Dialog für Mara und Jonas nur aus den geprüften Fakten, mit Regieanweisung je Zeile.
5. **Stimmen**: Qwen3-TTS spricht Zeile für Zeile. Fertige Zeilen bleiben bei Abbruch erhalten.
6. **Schnitt**: Stille kappen, Pegel angleichen, Pausen setzen, mit ffmpeg auf -16 LUFS normalisieren, MP3 schreiben.

Ohne Kontext (nur Thema) entsteht die Sendung aus dem Modellwissen. Sie wird dann überall als unbelegt markiert.

## Wo was liegt

```
podcreator/        Python-Paket (Server, Pipeline)
  prompts.py       alle Prompts und die drei Formate
  scriptgen.py     Storyboard, Belegprüfung, Skript
  tts_worker.py    Sprachsynthese als eigener Prozess
  render.py        Vertonen und Schneiden
web/               Oberfläche (HTML, CSS, JS ohne Build-Schritt)
library/           Daten, nicht im Git
  contexts/        geladene Kontexte
  podcasts/<id>/   episode.json, skript.md, <titel>.mp3
  settings.json    Einstellungen
tests/             Tests ohne Netz und ohne Sprachmodell
```

## Gemessen auf dem MacBook Air M1 (16 GB), 09.12.2026

- Modell laden: 13 bis 87 Sekunden, je nach Auslastung
- Stimmen: Rechenzeit rund das 3- bis 5-Fache der Audiodauer, Speicher in der Spitze 6,5 GB
- Skript für eine Zwei-Minuten-Sendung: rund zwei Minuten, 0,28 US-Dollar über die API

Die App führt Rechenzeit und Sprechtempo nach jeder Sendung nach und schätzt damit die nächste.

## Grenzen

- Die mitgelieferten Qwen-Stimmen stammen nicht aus dem Deutschen. Ob sie gut klingen, entscheidet das Ohr (Stimmprobe unter System).
- Die Belegprüfung stellt sicher, dass Zitate im Kontext stehen. Ob eine Aussage ihr Zitat richtig wiedergibt
  und ob der Dialog nichts hinzufügt, prüft sie nicht.
- Ein Auftrag zur Zeit. PDFs ohne Textebene (Scans) werden abgelehnt.

## Tests

```
.venv/bin/python -m pip install pytest httpx   # einmalig
.venv/bin/python -m pytest tests -q
```

Schriften: VT323 und IBM Plex Mono, beide SIL Open Font License (Lizenztexte in `web/fonts/`).
