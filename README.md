# Podcast Terminal

Podcast Terminal is a macOS app that turns text, PDFs with selectable text, or YouTube transcripts into a two-host podcast. Choose a script provider, generate voices with Qwen-TTS, and play or export the finished MP3. This README describes the published **v0.3.0** build. The app's interface is in German; the English documentation does not change the app.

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
