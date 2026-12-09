# Podcast-Terminal

Eine Mac-App, die aus deinen eigenen Quellen einen Podcast macht: Texte, PDFs oder YouTube-Links laden, ein Sprachmodell
schreibt daraus ein belegtes Gespräch für zwei Hosts, Qwen-TTS spricht es ein. Am Ende steht eine MP3, abspielbar in der
App und als Datei auf deinem Rechner.

## Installieren (ohne Entwicklerwerkzeuge)

Voraussetzung: ein Mac mit Apple-Chip (M1 oder neuer) und macOS 13 oder neuer.

1. Unter „Releases" die Datei `Podcast-Terminal-<Version>-mac-arm64.zip` laden, entpacken und die App in „Programme" ziehen.
2. Beim ersten Öffnen meldet macOS, dass es die App nicht prüfen konnte, weil sie nicht über ein Apple-Entwicklerkonto
   signiert ist. Freigeben unter Systemeinstellungen → Datenschutz & Sicherheit → „Dennoch öffnen".
3. Die App richtet sich beim ersten Start selbst ein: Sie lädt Python und die nötigen Bausteine (rund 150 MB, ein bis
   drei Minuten, dafür braucht es Internet).
4. Danach öffnet sich „Einstellungen → Zugänge". Dort wählst du, wer das Skript schreibt, und hinterlegst deine Schlüssel.

### Zugänge

| Wofür | Möglichkeiten |
|---|---|
| Skript | Claude über dein Abo (Claude Code muss auf dem Mac angemeldet sein), Claude mit Anthropic-Schlüssel, GPT mit OpenAI-Schlüssel oder Qwen mit Alibaba-Schlüssel |
| Stimmen | Qwen-TTS in der Cloud mit einem Alibaba-Schlüssel (Model Studio, Region Singapur) |

Die Schlüssel legt die App im macOS-Schlüsselbund ab, nie in einer Datei. „Zugang prüfen" macht einen kleinen echten
Aufruf und zeigt, ob Schlüssel und Modellname stimmen. Ein ChatGPT-Abo lässt sich nicht anschließen, für GPT braucht es
einen API-Schlüssel. Der Text des Skripts geht an den gewählten Anbieter, der Text jeder Zeile für die Stimmen an
Alibaba Cloud in Singapur.

Lokale Stimmen ohne Schlüssel gibt es auf Wunsch: Unter Einstellungen lädt „Lokale Stimmen laden" das Sprachmodell
Qwen3-TTS und seine Bausteine nach (zusammen rund 3,4 GB). Das Vertonen dauert lokal etwa vier- bis sechsmal so lange
wie die Sendung.

Sendungen, Kontexte und Einstellungen liegen unter `~/Library/Application Support/Podcast-Terminal/library`.
Gespeicherte Sendungen spielen ohne Internet.

## Für Entwickler

Aus dem Quelltext starten: Doppelklick auf `Podcast-Terminal starten.command` (braucht `uv`; legt die Python-Umgebung an
und öffnet die App im Browser unter `http://127.0.0.1:8791/`). Die volle Bausteinliste `requirements.txt` enthält auch
die lokalen Stimmen:

- **Lokale Stimmen**: Qwen3-TTS Base (`mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit` im Hugging-Face-Cache) spricht mit
  zwei Vorlagenstimmen aus `voices/`. Für die Stimmen verlässt dann nichts den Rechner; die Rechenzeit liegt auf einem
  M1 bei etwa dem Vier- bis Sechsfachen der Audiodauer. Die eigenständige App lässt diese Bausteine weg.
- Namen der Schlüsselbund-Einträge und die Modellnamen stehen in `podcreator/config.py` und lassen sich in den
  Einstellungen ändern.

## Als Mac-App

`macos/app_bauen.sh` baut die Entwicklerfassung der App und legt sie nach `/Applications`; `macos/app_bauen.sh --verteilbar <Ordner>` baut die eigenständige Fassung samt ZIP zum Weitergeben. Sie hat ein eigenes Fenster,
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

## Lizenz

MIT, siehe `LICENSE`. Fremde Bestandteile und ihre Lizenzen stehen in `DRITTANBIETER.md`.
