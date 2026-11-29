<div align="center">

# 🎙️ LPP — Language Practice Partner

**A voice-first conversation partner that talks like a friend, remembers you between sessions and quietly keeps track of your mistakes.**

Speak into your browser · any OpenAI-compatible LLM · local or cloud speech · long-term memory · tools & MCP · one `docker compose up`

<img src="docs/screenshots/talk.png" alt="The Talk screen: a live conversation with the partner" width="900">

</div>

---

## Why

Most language apps drill you. What actually makes you better is *talking* — a lot, without being judged, about things you care about. LPP is a practice partner you can simply talk to:

- it **replies in a natural, short, spoken style** (not a wall of text), asks one follow-up question and lets you interrupt it mid-sentence;
- it **remembers who you are** (your job, your plans, your cat's name) and brings it up next time;
- it **logs your mistakes in the background** and weaves them back into later chats on a spaced-repetition schedule, without ever stopping the conversation to lecture you;
- it can **look things up** ("let me check the news for you…") and use any tool you plug in.

> **Languages.** LPP is built to practise **any language** — the practice language drives the prompts, speech recognition and the voice, and the interface already switches between English and Turkish. The UI currently offers English, Arabic and Turkish as practice languages, but **so far only English has been tested end to end**. Other languages should work (that is the design); treat them as "needs a little polishing" and please open an issue if something is off.

## Screenshots

| | |
|---|---|
| <img src="docs/screenshots/memory.png" alt="Memory tab" width="440"><br><sub>Memory: facts, mistakes with a progress chart, notes, vocabulary — all yours to edit or delete.</sub> | <img src="docs/screenshots/sessions.png" alt="Sessions tab" width="440"><br><sub>Sessions: every conversation, with talk time and tokens; continue any of them.</sub> |
| <img src="docs/screenshots/settings-providers.png" alt="Providers" width="440"><br><sub>Providers: save any number of OpenAI-compatible endpoints, then pick one per job.</sub> | <img src="docs/screenshots/settings-tools.png" alt="Tools and MCP" width="440"><br><sub>Tools: built-in web lookup plus MCP servers over HTTP or stdio.</sub> |

<p align="center">
<img src="docs/screenshots/mobile.png" alt="Phone layout" height="420">
&nbsp;
<img src="docs/screenshots/theme-midnight.png" alt="Midnight theme" height="420">
&nbsp;
<img src="docs/screenshots/theme-sunset.png" alt="Sunset theme" height="420">
</p>

## Features

**Conversation**
- 🎧 **Fluent voice loop** — the browser detects when you speak (Silero VAD, runs locally in your tab), sends one utterance at a time over a WebSocket, and the server streams STT → LLM → TTS back sentence by sentence.
- ✋ **Barge-in** — start talking and the partner stops immediately.
- 🧠 **Smart turn-taking** — if you sound unfinished ("…and", "because", a trailing comma) it waits a little longer and merges what you say next.
- 🫧 **Paced speech** — text is cut into chunks sized so the next one is ready before the previous one has finished playing (no awkward pauses between sentences when the voice synthesises slower than real time).
- 🔇 **Background-noise filter** — RNNoise on the server CPU (a few % of one core) ignores clips that are only noise; optional denoising of the audio before recognition.
- 🌍 Practice language, CEFR level, persona, partner name, correction style (recast / end of session / immediate) are all settings.

**Bring your own models**
- 🔌 **Provider registry** — save any number of OpenAI-compatible endpoints (OpenAI, OpenRouter, Groq, Ollama, vLLM, LM Studio, DeepSeek, Qwen, your own gateway…) once, with their API keys. For each job — conversation LLM, background-agents LLM, speech-to-text, text-to-speech, embeddings — you just pick a provider and a model from a **combobox filled live from the provider's `/models`**. A provider misbehaving? Switch the job to another one in two clicks.
- 🖥️ **Local or cloud speech** — faster-whisper on the CPU or GPU, Kokoro, Piper (offline Turkish and ~40 languages), free Edge voices, or any `/audio/transcriptions` and `/audio/speech` API.
- 🪶 **Low RAM** — local models load lazily and unload when idle, the cloud-only setup needs ~100 MB.

**Memory that belongs to you**
- 🗂️ One SQLite file: facts about you, mistakes (with spaced repetition: 1, 2, 4, 8, 16 days), notes with full-text search, vocabulary, session summaries; optional semantic search with `sqlite-vec`.
- 🤖 **Background agents** — a planner picks today's topic, an extractor saves facts/mistakes/words, a summarizer writes an end-of-session card. They never block the conversation.
- 👀 Everything is viewable, editable, exportable and deletable from the Memory tab.

**Tools & MCP**
- 🛠️ A **generic tool registry**: the partner says what it is about to do in one natural sentence ("Sure, give me a second, let me check that…"), runs the tool, then answers. It works with *any* OpenAI-compatible model — no native function-calling required.
- 🌐 Built-in `web_search` (Google News headlines + Wikipedia, no API key).
- 🔗 Add **MCP servers** from Settings: remote **HTTP** servers, or **stdio** servers (`npx …`, `uvx …`, `python …`) that LPP starts *inside the container*. Their tools show up in the list with on/off switches.

**Everything else**
- 🐳 `docker compose up -d` gives you the app behind Caddy with HTTPS (needed for the microphone), persistent data volume, healthcheck.
- 📱 Responsive UI, four themes (Aurora, Midnight, Sunset, Daylight), interface in English or Turkish, live meters for session time, your words/minute, mistakes, tokens and CPU/RAM.
- 🛌 The tab stays alive while you talk (Web Lock + Screen Wake Lock), so it keeps listening when you switch windows.

## How it works

```mermaid
flowchart LR
  subgraph Browser
    M[Microphone] --> V[Silero VAD<br/>in-tab, WASM]
    V -- utterance, 16 kHz PCM --> W((WebSocket))
    W -- audio chunks --> P[Web Audio playback<br/>barge-in]
  end
  subgraph Server["LPP server (FastAPI)"]
    W <--> L[Voice loop]
    L --> N[RNNoise gate]
    N --> S[STT]
    S --> LLM[Conversation LLM<br/>streamed]
    LLM -- "[[TOOL: …]]" --> T[Tools / MCP]
    T --> LLM
    LLM --> C[Pacing] --> TTS[TTS]
    L -.-> A[Background agents<br/>planner · extractor · summarizer]
    A --> DB[(SQLite<br/>memory)]
  end
  S -. any OpenAI-compatible API or local model .-> X1[(Providers)]
  LLM -.-> X1
  TTS -.-> X1
```

The server only ever sees *utterances*, never a device, so the input source is the client's business (browser today, anything that delivers 16 kHz float32 PCM tomorrow). Design rules and the wire protocol are in [CLAUDE.md](CLAUDE.md); the history and the roadmap are in [docs/PLAN.md](docs/PLAN.md).

## Quick start

### Docker (recommended)

```bash
git clone https://github.com/omersavas26/lpp.git && cd lpp
cp .env.example .env        # set SITE_ADDRESS (the IP/hostname you open in the browser) and your provider's key
docker compose up -d --build
```

Open `https://<SITE_ADDRESS>:8444` and accept the self-signed certificate once (Caddy issues it; the browser only allows the microphone over HTTPS or on `localhost`). On the first start the container seeds one provider from `.env`; add more in **Settings → Providers** and choose per job.

| `.env` | meaning |
| --- | --- |
| `SITE_ADDRESS`, `HTTPS_PORT` | what the browser connects to |
| `PROVIDER_*`, `LLM_MODEL`, `STT_MODEL`, `TTS_MODEL`, `TTS_VOICE` | first-start provider and models (later: the Settings tab) |
| `EP_PROV_<ID>_API_KEY` | the provider's API key (keys never go into `settings.json`) |
| `WITH_LOCAL=1` | also install faster-whisper / Kokoro / Piper (bigger image, no API needed for speech) |
| `WITH_NODE=1` | Node + `npx` in the image so stdio MCP servers can run |

### Without Docker

```bash
./start.sh            # macOS / Linux   (Windows: start.bat)
# or
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m server      # open http://127.0.0.1:7860
```

Then **Settings**: add a provider, pick the models, press **Test** on each card, **Save**, go to **Talk** and press the big button.

## Choosing your setup

| Machine | STT | TTS | Notes |
| --- | --- | --- | --- |
| Low RAM / small VPS | any `/audio/transcriptions` API | any `/audio/speech` API or Edge | ~100 MB for the app |
| Normal CPU server | faster-whisper `base` (int8) | Kokoro int8 / Piper | `WITH_LOCAL=1`; Kokoro runs at ~0.6× real time on a CPU core |
| NVIDIA GPU | faster-whisper `large-v3-turbo` on CUDA | Kokoro | needs CUDA 12 + cuDNN 9 |

A fast LLM matters most for fluency (aim for < 500 ms to first token). The background agents can use a different, cheaper model.

## Privacy and security

- All memory lives in `data/` on *your* machine or server. API keys go to the OS keychain (or `secrets.json` in the data volume / env vars in Docker) — never into the settings file.
- Audio and text leave your server only for the providers you configure (and the web lookup tool if you enable it).
- ⚠️ **There is no login.** Run it on `localhost` or a private network. If you expose it, put authentication in front of it (Caddy `basic_auth`, a VPN, an SSO proxy). This matters more because **stdio MCP servers execute commands inside the container** — anyone who can open the Settings tab can add one.

## Project layout

```
server/        FastAPI app: voice loop, agents, tools/MCP, providers (llm, stt, tts, search, mcp), SQLite memory
server/prompts/ Jinja prompts (voice, planner, extractor, summarizer)
web/           Vanilla JS UI (no build step), VAD + onnxruntime-web vendored for offline use
docker/        Caddyfile, first-start seeding
tests/         unit checks, an OpenAI-compatible mock server and a websocket end-to-end test
```

## Development

```bash
pip install -r requirements-dev.txt
python tests/test_core.py                              # fast checks, no server needed
python -m uvicorn tests.mock_openai:app --port 9999    # fake OpenAI-compatible server
EP_DATA_DIR=/tmp/ep python -m server                   # point the providers at http://127.0.0.1:9999/v1
python tests/e2e_ws.py                                 # a whole session over the websocket
```

Lint: `pyflakes server tests` and `node --check web/app.js web/i18n.js`.

## Roadmap

- Test and polish more practice languages beyond English (Turkish and Arabic are wired in).
- Streaming (partial) speech recognition and a streaming TTS path to cut latency further.
- Optional login, multi-user profiles.
- Server-side microphone capture as a second input source.

## Hızlı başlangıç (Türkçe)

1. `cp .env.example .env` → `SITE_ADDRESS` (tarayıcıda açacağın IP/ad) ve sağlayıcı anahtarını yaz.
2. `docker compose up -d --build` → `https://<SITE_ADDRESS>:8444` adresini aç, sertifika uyarısını bir kez kabul et (mikrofon HTTPS ister).
3. **Settings → Providers** bölümünde istediğin kadar OpenAI uyumlu sağlayıcı kaydet; konuşma LLM'i, arka plan LLM'i, sesten yazıya, yazıdan sese için sağlayıcı ve modeli listeden seç. **Test** → **Save**.
4. **Talk** sekmesinde büyük butona bas ve konuş. Bitirince tekrar bas: oturum özeti gelir.

Her dilde pratik yapmak için tasarlandı; şu an yalnızca İngilizce uçtan uca test edildi (Türkçe ve Arapça arayüzde hazır ama denenmedi).

## License

[MIT](LICENSE)
