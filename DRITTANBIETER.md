# Fremde Bestandteile und ihre Lizenzen

Der Quelltext von Podcast-Terminal steht unter der MIT-Lizenz (siehe `LICENSE`) und ist für dieses Projekt geschrieben.
Aus anderen Repositories wurde kein Code übernommen. Die Idee, aus eigenen Quellen ein Gespräch zweier Stimmen zu machen,
kennt man von NotebookLM; das offene Projekt [podcastfy](https://github.com/souzatharsis/podcastfy) (Apache-2.0) wurde
vor dem Bau als Vorlage geprüft, sein Code wird hier nicht verwendet.

## Im Repository enthalten

| Bestandteil | Wo | Lizenz | Hinweis |
|---|---|---|---|
| Schrift VT323 | `web/fonts/vt323-*.woff2` | SIL Open Font License 1.1 | Copyright 2011, The VT323 Project Authors. Lizenztext: `web/fonts/LICENSE-VT323.txt` |
| Schrift IBM Plex Mono | `web/fonts/ibm-plex-mono-*.woff2` | SIL Open Font License 1.1 | Copyright 2017 IBM Corp. Lizenztext: `web/fonts/LICENSE-IBM-Plex-Mono.txt` |
| Vorlagenstimmen | `voices/mara.wav`, `voices/jonas.wav` | wie dieses Projekt (MIT) | Mit Qwen3-TTS VoiceDesign aus einer Textbeschreibung erzeugt, keine echten Personen |

## Zusätzlich in der eigenständigen Mac-App (ZIP zum Herunterladen)

| Bestandteil | Lizenz | Hinweis |
|---|---|---|
| uv (Astral Software Inc.) | MIT oder Apache-2.0, nach Wahl | Unverändert beigelegt, richtet beim ersten Start Python und die Bausteine ein. Lizenztexte: `macos/lizenzen/`, in der App unter `Contents/Resources/lizenzen/` |

## Wird beim Einrichten auf deinen Rechner geladen (nicht Teil dieses Repositories)

Die Angaben stammen aus den Metadaten der Pakete, Stand 09.12.2026.

| Paket | Lizenz |
|---|---|
| fastapi | MIT |
| uvicorn | BSD-3-Clause |
| starlette | BSD-3-Clause |
| pydantic | MIT |
| python-multipart | Apache-2.0 |
| anthropic | Apache-2.0 |
| pypdf | BSD-3-Clause |
| youtube-transcript-api | MIT |
| numpy | BSD-3-Clause und weitere freie Lizenzen |
| certifi | MPL-2.0 |
| imageio-ffmpeg | BSD-2-Clause; bringt ein fertiges ffmpeg mit, das unter der LGPL beziehungsweise GPL steht |
| mlx, mlx-audio | MIT (nur für die lokalen Stimmen, nicht in der eigenständigen App) |
| Python 3.12 | PSF-Lizenz, geladen von uv |

## Dienste und Modelle

Podcast-Terminal ruft fremde Dienste mit deinem eigenen Zugang auf. Für sie gelten die Bedingungen des jeweiligen
Anbieters: Anthropic (Claude), OpenAI (GPT), Alibaba Cloud Model Studio (Qwen und Qwen-TTS). Die lokalen Stimmen nutzen
die offenen Qwen3-TTS-Modelle (Apache-2.0), die du selbst von Hugging Face lädst.
