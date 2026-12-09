# AI Podcast Creator

Lokale App für den Mac: Kontexte laden, Claude schreibt daraus ein Gespräch für zwei Hosts,
Qwen3-TTS spricht es auf dem Rechner ein. Am Ende steht eine MP3, abspielbar in der App und als Datei im Ordner.

## Starten

Doppelklick auf `Podcast-Terminal starten.command`. Die App öffnet sich im Browser unter `http://127.0.0.1:8791/`
(ist der Port belegt, nimmt sie den nächsten freien). Das Terminal-Fenster offen lassen; `Ctrl+C` beendet die App.

## Was sie braucht

- macOS auf Apple Silicon, Python 3.12, `uv`, `ffmpeg`
- Für das Skript einen der beiden Zugänge:
  - Anthropic-API: Schlüssel im macOS-Schlüsselbund (Standard-Eintrag `destill-anthropic-api-key`)
  - Claude-Abo: installierte `claude`-CLI
- Für die Stimmen eine der beiden Sprachausgaben (wählbar im Generator und unter Einstellungen):
  - **Cloud** (Standard): Qwen-TTS über Alibaba Cloud, Schlüssel der Region Singapur im Schlüsselbund (Standard-Eintrag
    `destill-dashscope-sg-api-key`). Standardstimmen: Long An Lingxin (Mara) und Xu Nanchuan (Jonas), beide mit Regie je Zeile.
    Eine Zeile ist in rund 4 Sekunden fertig. Der Text jeder Zeile geht dafür an `dashscope-intl.aliyuncs.com`;
    in der Region Frankfurt gibt es die Sprachmodelle nicht.
  - **Lokal**: Qwen3-TTS Base (`mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit` im Hugging-Face-Cache) spricht mit zwei
    Vorlagenstimmen aus `voices/`. Die Vorlagen wurden einmal mit Qwen3-TTS VoiceDesign als deutsche Stimmen entworfen.
    Für die Stimmen verlässt dann nichts den Rechner (das Skript schreibt weiterhin Claude); die Rechenzeit liegt auf dem M1 bei etwa dem 6-Fachen der Audiodauer (zwei Stimmproben, 09.12.2026).

## Als Mac-App

`macos/app_bauen.sh` baut die App „Podcast-Terminal" und legt sie nach `/Applications`. Sie hat ein eigenes Fenster,
ein Menü und ein Dock-Symbol; Terminal und Browser braucht es dann nicht mehr.

- Die App ist eine schlanke Hülle (Swift, rund 200 KB). Programm, Python-Umgebung und Sendungen bleiben in diesem
  Projektordner. Wird der Ordner verschoben, das Skript noch einmal ausführen.
- Beim Start fährt sie den Server hoch, beim Beenden wieder herunter. Stürzt die App ab, beendet sich der Server selbst.
  Läuft schon ein Server (etwa über `Podcast-Terminal starten.command`), nutzt sie diesen und lässt ihn beim Beenden laufen.
- Wird gerade eine Sendung gerechnet, fragt die App vor dem Beenden nach.
- Gespeicherte Sendungen spielen ohne Netz: Audiodateien, Oberfläche und Schriften liegen lokal. Netz braucht nur das
  Erstellen (Claude, Cloud-Stimmen, YouTube-Transkripte).
- Selbsttest in der fertigen App, lädt die Oberfläche und bedient den Player stumm:
  `/Applications/Podcast-Terminal.app/Contents/MacOS/Podcast-Terminal --selbsttest <Ordner> --folge <ID>`
- Server-Protokoll: `~/Library/Logs/Podcast-Terminal/server.log`

## Ablauf einer Sendung

1. **Kontext**: txt, md, pdf oder YouTube-Link (Transkript). Liegt danach als JSON in `library/contexts/`.
2. **Faktenbasis und Storyboard** (Claude Opus 5.5, Effort medium): Jede Aussage bekommt ein wörtliches Zitat aus dem Kontext.
3. **Belegprüfung** (ohne KI): Die App sucht jedes Zitat Wort für Wort im Kontext. Was nicht auffindbar ist, wird gestrichen
   und steht dem Skript nicht zur Verfügung.
4. **Gespräch**: Claude schreibt den Dialog für Mara und Jonas nur aus den geprüften Fakten, mit Regieanweisung je Zeile.
5. **Stimmen**: Qwen-TTS spricht Zeile für Zeile, in der Cloud vier Zeilen gleichzeitig. Fertige Zeilen bleiben bei Abbruch erhalten.
6. **Schnitt**: Stille kappen, Pegel angleichen, Pausen setzen, mit ffmpeg auf -16 LUFS normalisieren, MP3 schreiben.

Ohne Kontext (nur Thema) entsteht die Sendung aus dem Modellwissen. Sie wird dann überall als unbelegt markiert.

## Wo was liegt

```
podcreator/        Python-Paket (Server, Pipeline)
  prompts.py       alle Prompts und die drei Formate
  scriptgen.py     Storyboard, Belegprüfung, Skript
  cloud_tts.py     Stimmen über Alibaba Cloud (Qwen-TTS)
  tts_worker.py    lokale Sprachsynthese als eigener Prozess
  render.py        Vertonen und Schneiden
voices/            Vorlagenstimmen für die lokale Sprachausgabe (wav plus Wortlaut als txt)
web/               Oberfläche (HTML, CSS, JS ohne Build-Schritt)
macos/             Mac-App: Swift-Quelltext, Symbol, Bauskript
library/           Daten, nicht im Git
  contexts/        geladene Kontexte
  podcasts/<id>/   episode.json, skript.md, <titel>.mp3
  settings.json    Einstellungen
tests/             Tests ohne Netz und ohne Sprachmodell
```

## Gemessen auf dem MacBook Air M1 (16 GB), 09.12.2026

- Modell laden: 13 bis 87 Sekunden, je nach Auslastung
- Stimmen lokal: Vorlagenstimmen etwa 6-fache Audiodauer (5,9 s in 35 s, 7,2 s in 42 s), mitgelieferte Stimmen 3- bis 5-fach; Speicher in der Spitze 6,5 GB
- Stimmen Cloud: etwa 0,3-fache Audiodauer (2:15 Minuten Sendung in 31 s)
- Skript für eine Zwei-Minuten-Sendung: rund zwei Minuten, 0,28 US-Dollar über die API

Die App führt Rechenzeit und Sprechtempo nach jeder Sendung nach und schätzt damit die nächste.

## Grenzen

- Die mitgelieferten lokalen Qwen-Stimmen (Serena, Ryan) klingen auf Deutsch fremd und sind deshalb aus der Oberfläche entfernt.
- Die lokalen Vorlagenstimmen nehmen keine Regieanweisung an; Betonung kommt dort nur aus dem Text.
- Die Belegprüfung stellt sicher, dass Zitate im Kontext stehen. Ob eine Aussage ihr Zitat richtig wiedergibt
  und ob der Dialog nichts hinzufügt, prüft sie nicht.
- Ein Auftrag zur Zeit. PDFs ohne Textebene (Scans) werden abgelehnt.

## Tests

```
.venv/bin/python -m pip install pytest httpx   # einmalig
.venv/bin/python -m pytest tests -q
```

Schriften: VT323 und IBM Plex Mono, beide SIL Open Font License (Lizenztexte in `web/fonts/`).
