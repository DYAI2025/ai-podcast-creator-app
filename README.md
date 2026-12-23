# Podcast Terminal

Podcast Terminal is a macOS app that turns text, PDFs with selectable text, or YouTube transcripts into a two-host podcast. Choose a script provider, generate voices with Qwen-TTS, and play or export the finished MP3. This README describes the published **v0.3.0** build plus two features that are newer than it: **Read your own text aloud** and the **Voice workshop** are on the `master` branch only and are not in the v0.3.0 ZIP. To use them, run the app from source or build it yourself (see [Run from source](#run-from-source)). The app's interface is in German; the English documentation does not change the app.

## Install the Mac app

1. Download [Podcast-Terminal-0.3.0-mac-arm64.zip](https://github.com/DYAI2025/ai-podcast-creator-app/releases/download/v0.3.0/Podcast-Terminal-0.3.0-mac-arm64.zip) from [Release v0.3.0](https://github.com/DYAI2025/ai-podcast-creator-app/releases/tag/v0.3.0), extract it, and move the app to Applications.
2. The ZIP is for Apple Silicon. Intel Macs and Windows are not supported by this build. The app declares macOS 13 as its minimum; installation on a second Mac and compatibility across macOS versions have not been verified.
3. The build uses an ad-hoc signature, not an Apple Developer ID signature. If macOS blocks it, first verify you downloaded the intended release. Then use System Settings → Privacy & Security → Open Anyway if that option is available. Do not turn off Gatekeeper.
4. First launch needs internet access to download Python and dependencies. Then open **Einstellungen → Zugänge** (Settings → Credentials) to configure a script provider and a voice engine.

## Providers and privacy

| Step | Options |
| --- | --- |
| Write the script | Claude via signed-in Claude Code, Claude with an Anthropic API key, GPT with an OpenAI API key, or Qwen with an Alibaba API key. GPT's API path was not validated with a live key for v0.3.0. A ChatGPT subscription does not replace an API key. |
| Generate voices | Qwen-TTS via Alibaba Cloud Model Studio (Singapore in the published setup), or install the optional local Qwen3-TTS voices using **Lokale Stimmen laden** (Download local voices). Local voice setup requires an initial model download and is substantially slower than cloud TTS on the tested M1. |

Credentials entered in the app are stored in the macOS Keychain. Source excerpts used for script generation, prompts and episode text may be sent to the selected script provider. With cloud voices enabled, text to be spoken is sent to Alibaba Cloud. Local voices keep synthesis on the Mac; they do not make the script-generation step local. Avoid sending confidential material to a provider unless you are authorized to do so.

The packaged app keeps its library in `~/Library/Application Support/Podcast-Terminal/library`. You can play saved episodes offline. Cloud generation, fetching YouTube transcripts and first-time downloads require internet access.

## Read your own text aloud

*Not in the v0.3.0 ZIP; available when running from source or in a self-built app.*

In **Generator**, choose **Eigenen Text vorlesen** (Read your own text). Paste a text, pick a voice and speaking rate, and optionally describe the delivery in one line (tone, attitude, what to stress). The wording is spoken as is. Only formatting characters (Markdown hashes, asterisks, link targets) are dropped. Paragraphs, headings and list items get their own pauses. An optional switch lets the script model write a short speaking instruction for each section; it costs one model call and can sound more staged than the default. The reading is saved like an episode, with the original text as `text.txt` next to the MP3.

## Voice workshop

*Not in the v0.3.0 ZIP; available when running from source or in a self-built app.*

**Stimmen-Werkstatt** (key 6) creates your own voices. They then appear in the voice lists for reading aloud and for both hosts.

- **Clone** from one or more recordings: drop them in (WAV, MP3, M4A, AAC, FLAC, AIFF, CAF, OGG, Opus; up to 12 files, up to 10 minutes each), and the app builds the cloning sample itself: it cuts silence, evens out loudness, and picks the passages that differ most in pitch, pitch range, dynamics, timbre and tempo, starting with a clean stretch of at least 5 s, up to 29 s in total. Alibaba clones from exactly one file per voice and evaluates at most 30 s of it (`max_prompt_audio_length`; without it only 10 s count), so more material would not be used. The sample can be played back before cloning. A single recording of up to 29 s is kept whole; only then can its transcript be entered, which the local voice needs. Cloning requires confirming that it is your own voice or that the speaker consented. Only the finished sample is sent to Alibaba Cloud (Singapore), which creates the voice for `qwen-audio-3.1-tts-flash`; tested on 2026-12-19, the voice was ready in about 15 s.
- **Design** from a description: runs locally with Qwen3-TTS VoiceDesign (`mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit`, about 2.9 GB, downloaded on request). On the tested M1, two drafts took 75 s. A chosen draft becomes the voice's reference recording and is then cloned to the cloud. Designing voices from a description through Alibaba's API was rejected for the Singapore key in our test, so the app does not use it.
- **Variant**: a new voice from the same reference, shifted up to 3 semitones or with a darker or brighter sound; the tempo stays the same.

Deleting a voice removes it locally and at Alibaba (an account holds up to 1,000 custom voices).

## Characters

*Not in the v0.3.0 ZIP; available when running from source or in a self-built app.*

**Charaktere** (key 7) is a library of single characters. Each one describes only itself: attitude, what drives it, how it handles facts, how it reacts when contradicted, how it talks. Seven sliders from 1 to 5 (rigor, directness, combativeness, conciliation, curiosity, humor, share of speech) are turned into fixed sentences, shown under each slider. Six starter characters are included; you can edit them, reset them, copy them or write your own.

In **Generator**, choose **Zwei Charaktere aus der Bibliothek** and pick any two. What happens between them is planned while writing: where they clash, where they agree, what turns, what stays open. An optional one-line goal steers the conversation. The classic hosts Mara and Jonas remain available and behave as before.

- A character can carry its own voice and speaking rate. Without one it speaks with the voice of its seat from the settings.
- A character has no gender. Whether it refers to itself as female or male follows from the voice that speaks it.
- A character decides which facts it picks up and how it weighs them, never what is true. The evidence check below applies unchanged.
- Sample lines only show the tone. After writing, the app checks whether one of them ended up in the script almost word for word and has that turn rewritten.

## What the evidence check does

The pipeline imports sources, builds a storyboard, looks for quoted passages in those sources, generates dialogue for two hosts, synthesizes the audio, and mixes it to MP3 with ffmpeg. It handles one generation job at a time. Scanned PDFs without a text layer are not supported.

**This is quote matching, not fact-checking.** The checker compares sequences of words without case or punctuation. It does not tell you whether a quote supports the interpretation, whether the source is reliable, or whether the final dialogue adds unsupported claims. In v0.3.0, entries marked as model knowledge can also pass through when sources are provided. Review the generated script before relying on or publishing it. A topic-only episode uses model knowledge rather than source evidence.

## Run from source

- With [uv](https://docs.astral.sh/uv/) installed, open `Podcast-Terminal starten.command` to set up the Python environment and launch the local interface at `http://127.0.0.1:8791/`. The full `requirements.txt` includes local voice dependencies.
- On macOS, `macos/app_bauen.sh` builds the developer wrapper for the project checkout. Use `macos/app_bauen.sh --verteilbar <output-folder>` to package the standalone app and ZIP. The developer wrapper depends on its checkout path; rebuild it if the checkout moves.
- Packaged app logs: `~/Library/Application Support/Podcast-Terminal/logs/server.log`. Developer wrapper logs: `~/Library/Logs/Podcast-Terminal/server.log`.
- The packaged app has a player self-test: `/Applications/Podcast-Terminal.app/Contents/MacOS/Podcast-Terminal --selbsttest <output-folder> --folge <episode-id>`.

Run the Python tests from an initialized development environment:

```sh
.venv/bin/python -m pip install pytest httpx
.venv/bin/python -m pytest tests -q
```

## License

MIT. See [LICENSE](LICENSE) and [third-party notices](DRITTANBIETER.md).
