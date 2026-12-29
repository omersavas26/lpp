# CLAUDE.md — LPP (Language Practice Partner)

Voice conversation-practice app for any language (started as "English Partner"; internal names such as the
keyring service `english-partner` and `EP_*` env vars keep the old name on purpose: renaming them would lose
saved API keys). A browser UI talks to a local Python server that runs STT → LLM → TTS in a streaming loop,
while background agents build long-term memory.

## Run

- `python -m server` → prints http://127.0.0.1:7860 (FastAPI + static UI); the user opens it in their own
  browser (no window is opened for them). Windows: `start.bat`.
- **Windows venv lives outside the project**: `%LOCALAPPDATA%\LPP\venv` (start.bat creates it). The project sits in
  `OneDrive\Masaüstü\LPP`; espeak (used by Piper and Kokoro) cannot load from a non-ASCII path, so a venv inside
  the project breaks both voices. Run Python as `"$LOCALAPPDATA/LPP/venv/Scripts/python.exe"`. Model files in
  `data/models` are fine under the non-ASCII path (tested).
- Unit checks (no server needed): `python tests/test_core.py`.
- Offline test rig: `python -m uvicorn tests.mock_openai:app --port 9999` (fake OpenAI-compatible API),
  then `EP_DATA_DIR=/tmp/ep python -m server` with settings pointed at `http://127.0.0.1:9999/v1`,
  then `python tests/e2e_ws.py` (greeting → unfinished utterance held + merged → barge-in → summary → progress);
  it exits non-zero on failure.
- Lint: `pyflakes server tests` and `node --check web/app.js web/i18n.js`.

## Layout

```
server/
  main.py        FastAPI app: REST (/api/settings, /api/test/*, /api/sessions, /api/memory, /api/system,
                 /api/stats = cheap CPU/RAM numbers polled by the Talk screen, /api/progress) + /ws
  voice.py       VoiceConnection: one websocket = one live session; reply task, sentence splitter, barge-in
  agents.py      planner / retriever / extractor / summarizer + SessionState (shared, in-memory)
  db.py          SQLite (sessions, turns, profile_facts, mistakes (+spaced repetition), mistake_events, notes,
                 vocab, memory_fts, notes_vec); small in-place migrations in Database._migrate
  config.py      settings.json store, profiles, provider registry (settings.providers; jobs pick provider_id), Secrets (env > OS keyring > data/secrets.json)
  providers/     llm.py (OpenAI-compatible chat), stt.py, tts.py (kokoro, piper, edge, API), embeddings.py
  prompts/*.j2   Jinja prompts (voice, planner, extractor, summarizer)
  system.py      hardware info, idle unloader for local models
  tools.py       generic tool registry (built-in web_search + MCP tools); the model calls a tool with [[TOOL: name {json}]]
  providers/mcp.py  minimal MCP client: Streamable HTTP and stdio (stdio servers run inside the container)
  providers/search.py  Google News RSS + Wikipedia lookup
  denoise.py     RNNoise noise gate / cleaner on the server CPU (settings.audio.noise_filter)
  pacing.py      TTS chunk sizing so the next audio chunk is ready before the previous one ends
web/             index.html, app.js, style.css (no build step; themes = CSS variables on <html data-theme>),
                 i18n.js (interface language), vendor/ (VAD + onnxruntime-web)
data/            runtime only (db, settings, models) — gitignored
```

## Key design rules

1. **The voice loop never waits for an agent.** Agents run as asyncio tasks and write into `SessionState`;
   `VoiceConnection.build_messages()` reads it on the next reply. Only exception: the planner gets ≤ 6 s
   head start before the greeting.
2. **Everything is OpenAI-compatible.** LLM, cloud STT (`/audio/transcriptions`), cloud TTS (`/audio/speech`)
   and embeddings all use `providers/llm.client()`. Don't add vendor SDKs; add a base URL preset instead.
3. **Low RAM.** Heavy libs (faster_whisper, kokoro_onnx) are imported lazily inside providers and unloaded by
   `system.idle_unloader`. No PyTorch. Agents use APIs only.
4. **Memory is user-owned.** Only facts the learner stated are stored (see extractor prompt). Every table must
   stay viewable/editable/deletable from the Memory tab and included in `/api/memory/export`.
5. **Settings shape** lives in `config.DEFAULTS`; the UI binds inputs with `data-path="a.b.c"` and secrets
   with `data-secret="name"` (names in `config.SECRET_NAMES`). Adding a setting = add default + an input.

## Wire protocol (/ws)

Client → server: `{"type":"start","session_id":null|id}`, binary float32 PCM @16 kHz (one utterance from the
browser VAD), `{"type":"speech_start"}`, `{"type":"text","text":…}`, `{"type":"interrupt"}`, `{"type":"end"}`.
Server → client JSON: `session{totals}, plan, status{state,hold?}, user_text, assistant_delta{rid},
assistant_done{metrics}, assistant_interrupted, agent{name,state}, usage{usage:{chat,agents},total}, memory_updated,
notice{text}, error{where}, summary`. Token usage comes from the API (`stream_options.include_usage`) and is
estimated (~4 chars/token) when the server doesn't report it; it is saved per session with the talk time.
`status{state:"listening",hold:true}` = the utterance sounded unfinished; the server waits `turn_wait_ms`
(longer after `speech_start`) and merges it with the next one.

The server only sees utterances, never a device: the input source (which mic, browser or future server-side
capture) is the client's business, as long as it delivers 16 kHz float32 PCM per utterance.
Server → client binary: `[u32 BE header length][JSON {rid,seq,mime,text}][audio bytes]` per sentence.
The client drops audio whose `rid` it has interrupted.

## Languages

- **Practice language** (`conversation.language`: en, ar, tr in the UI) drives the prompts (`lang_name`), STT
  language and the TTS sample. Adding one: an `<option>` in index.html + `LANG_NAMES` (agents.py) + optionally a
  `TTS_SAMPLES` line (main.py) and words in `DANGLING` (voice.py). Arabic: `؟`/`،` are handled; the UI shows
  transcript/memory text with `dir="auto"` (RTL).
- **Interface language** (EN/TR, top bar, saved in localStorage `ep.ui_lang`): `web/i18n.js`. English text is the
  key; `applyI18n()` walks static text nodes + placeholder/title/aria-label, dynamic strings use `t("English", {vars})`.
  New UI text in English must get a TR entry in `I18N.tr`. Adding a UI language = a new table + an `<option>`.
- **Language support card** (Settings): `/api/lang_support?lang=` says what each engine offers (Kokoro by voice
  prefix, Piper catalogue + downloaded flag, Edge voice list); `POST /api/models/piper/{name}` downloads a Piper
  voice in the background (progress in `/api/system` downloads). "Use" only fills the form; Save persists.

## Status (memory for the next session)

- Done: phases 0–4, feedback round 1 (v0.3: themes, stats strip, speed slider, tokens, URL-only launch),
  v0.4: moved to Desktop as LPP, TR/EN interface, en/ar/tr practice languages, language support card.
- User (Turkish speaker) tests manually with a real mic and gives feedback rounds; real mic + real LLM were not
  tested by Claude (browser pane has no mic). User's LLM is a custom OpenAI-compatible endpoint (model `auto`).
- Ideas the user mentioned for later: web version with mic streamed from the browser (input source is already
  pluggable), more practice languages.

## Conventions

- Python 3.11–3.14 (kokoro-onnx has no 3.15 yet), type hints, `from __future__ import annotations`, logging via `logging.getLogger(__name__)`.
- Keep the UI dependency-free (vanilla JS); keep prompts in `server/prompts/`.
- The app must run on Windows (paths via pathlib, no shell-specific code).
- Stay light: UI meters reuse data we already have (VAD frame scores, usage events) and poll at most every 3 s,
  only while the Talk tab is visible. Animations use transform/opacity and stop when idle.
