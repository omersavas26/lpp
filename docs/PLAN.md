# Plan and status

Original plan: "İngilizce Konuşma Partneri — Proje Planı" (Claude doc, 2026-11-20).

## Done

v0.1 (first demo)
- Phase 0–1: voice loop with streaming LLM, sentence-level TTS, barge-in, latency metrics; web UI with
  Talk / Sessions / Memory / Settings; provider + API key selection; CPU/GPU/cloud profiles.
- Phase 2: planner, extractor, summarizer agents; memory card injection; resume an old session.
- Phase 3: notes with full-text search, optional sqlite-vec semantic search, memory editing, reset scopes,
  JSON export, transcript retention purge at startup.

v0.2 (Phase 4)
- Smarter turn-taking: an utterance that sounds unfinished (trailing "and/because/um", comma, "...") is held
  for `turn_wait_ms` and merged with what comes next (`voice.sounds_unfinished`).
- Spaced repetition of mistakes (1, 2, 4, 8, 16 days → learned); the planner works due mistakes into the
  topic; a clean session pushes them out, repeating one resets it. `mistake_events` log per session.
- Mistake-trend chart (mistakes per 10 turns per session) and per-category counts on the Memory tab.
- Piper TTS (offline Turkish and ~40 languages), voices downloaded on first use.
- Low free RAM → the session runs with the Light profile (if a cloud STT key exists), otherwise a warning.
- Microphone picker on the Talk tab.

v0.4 (feedback round 2)
- Project renamed/moved: LPP (Language Practice Partner) on the Desktop; Windows venv moved to
  %LOCALAPPDATA%\LPP\venv (espeak breaks on non-ASCII paths, and OneDrive should not sync it).
- Interface in English or Turkish (top bar switch, live).
- Practice language: English, Arabic, Turkish (RTL text, Arabic/Turkish punctuation and turn-taking words).
- Settings → Language support: per engine, whether it speaks the practice language; Piper voices can be
  downloaded and any voice picked with one click.

v0.3 (feedback round 1)
- New UI: four themes, glass cards, gradient orb that breathes with your voice, responsive (bottom tab bar on
  phones). Talk screen meters: session time, words + wpm, mistakes, tokens, total practice, CPU/RAM.
- One speaking-speed setting for every TTS provider (slider on the Talk screen, default 0.9×).
- Token usage (API-reported or estimated) and talk time saved per session.
- No more app window: the server prints the URL and the user opens it in their own browser.

## Deviations from the plan (and why)

- **No Pipecat.** The voice loop is ~400 lines of our own code (`server/voice.py`). Since every provider is
  OpenAI-compatible and VAD runs in the browser, Pipecat added weight and API churn without adding much.
  Revisit if we need telephony/WebRTC transports or smart-turn.
- **Browser VAD** (Silero via vad-web) instead of server VAD: zero server RAM, instant barge-in.
- **Vanilla JS UI** instead of Vite + React: no build step, simpler on Windows.
- **Browser UI, no desktop wrapper.** Same UI works as a website later, no extra dependency.
- **No partial (streaming) STT.** OpenAI-compatible `/audio/transcriptions` takes a finished file; with
  VAD-sized utterances the gain is small. Revisit with a realtime STT provider.

## Next ideas

- Server-side microphone capture as a second input source (needs server VAD); the wire protocol already
  only deals in utterances.
- A small end-of-turn model instead of the word heuristic, if it misfires in practice.
- Single-file Windows build / tray icon if double-clicking start.bat is not enough.
