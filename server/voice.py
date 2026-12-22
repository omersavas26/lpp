"""The real-time voice loop for one browser connection.

Browser (VAD) --float32 PCM utterance--> STT --> LLM (streamed) --> sentence
splitter --> TTS --> audio frames back to the browser. Barge-in: the browser
sends {"type":"interrupt"} as soon as the user starts speaking; the current
reply task is cancelled and any audio of that reply id is dropped client-side.

Wire format server->client:
  text frames  : JSON events
  binary frames: [4-byte big-endian header length][JSON header][audio bytes]
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import struct
import time

import psutil
from fastapi import WebSocket, WebSocketDisconnect

from .agents import Agents, PROMPTS, SessionState, lang_name
from .audio import bytes_to_float32
from .config import PROFILES, deep_merge, secrets
from .db import Database
from .pacing import TtsPacer, split_chunk, wav_seconds
from . import denoise, tools as tools_mod
from .providers import llm, stt, tts

log = logging.getLogger(__name__)

# Whisper is known to "hear" these on silence / noise.
HALLUCINATIONS = {
    "thank you.", "thank you", "thanks for watching!", "thanks for watching.", "you", "bye.", ".", "okay.",
    "thank you very much.", "subtitles by the amara.org community",
    "altyazı m.k.", "abone olmayı unutmayın.", "اشتركوا في القناة", "شكرا للمشاهدة",
}
SENTENCE_END = re.compile(r"([.!?…؟]+[\"')\]]?)(\s+|$)")
# Words a finished sentence rarely ends with (English, Turkish, Arabic).
DANGLING = {
    "and", "but", "or", "so", "because", "cause", "if", "when", "while", "then", "that", "which", "who", "where",
    "the", "a", "an", "to", "of", "in", "on", "at", "for", "with", "about", "from", "my", "your", "our", "their",
    "his", "her", "um", "umm", "uh", "uhh", "er", "erm", "like", "i", "i'm", "is", "are", "was", "were", "also",
    "ve", "ama", "fakat", "çünkü", "yani", "ile", "için", "ki", "eğer", "veya", "ya", "hani", "şey", "ee", "ıı",
    "و", "لكن", "لأن", "أو", "ثم", "إذا", "في", "من", "على", "إلى", "يعني",
}


def sounds_unfinished(text: str) -> bool:
    """Heuristic end-of-turn check on the transcript: trailing ellipsis/comma/dash or a dangling word.
    ponytail: word list covers en/tr/ar only; other languages rely on punctuation. A small
    end-of-turn model (e.g. smart-turn) is the upgrade if this misfires."""
    t = text.strip()
    if not t:
        return False
    if t.endswith(("...", "…", ",", "،", "-", "—")):
        return True
    words = re.findall(r"[\w']+", t.lower())
    return bool(words) and words[-1] in DANGLING


def light_decision(s: dict, free_mb: int, has_stt_key: bool) -> str | None:
    """'switch' to the Light profile for this session, 'warn' only, or None."""
    r = s["resources"]
    uses_local = s["stt"]["provider"] == "local_whisper" or s["tts"]["provider"] in ("kokoro", "piper")
    if not r.get("auto_light_on_low_ram", True) or not uses_local or free_mb >= int(r.get("low_ram_warning_mb", 1500)):
        return None
    return "switch" if has_stt_key else "warn"


FIRST_CLAUSE = re.compile(r"[,;:،؛]\s|\s?[—–]\s?")
FIRST_MIN_CHARS = 12


def split_sentences(buf: str, final: bool = False, first: bool = False) -> tuple[list[str], str]:
    """Pull complete sentences out of `buf`; long clauses are cut at commas.
    first=True (nothing spoken yet in this reply): if no sentence has ended, hand over the first clause
    ("Yeah, I can hear you—") as soon as it is FIRST_MIN_CHARS long, so speech starts without waiting for the
    full stop. Local TTS time grows with length (Kokoro: 27 chars ~0.9 s, 64 chars ~2 s)."""
    if first and not final and not SENTENCE_END.search(buf):
        m = next((m for m in FIRST_CLAUSE.finditer(buf) if m.start() >= FIRST_MIN_CHARS), None)
        if m and re.search(r"\w", buf[: m.start()]):
            return [buf[: m.end()].strip()], buf[m.end():]
    out: list[str] = []
    while True:
        m = SENTENCE_END.search(buf)
        if m and m.end(1) >= 2:
            out.append(buf[: m.end(1)].strip())
            buf = buf[m.end() :]
            continue
        if len(buf) > 140:
            cut = max(buf.rfind(", ", 0, 140), buf.rfind("; ", 0, 140), buf.rfind("، ", 0, 140))
            if cut > 40:
                out.append(buf[: cut + 1].strip())
                buf = buf[cut + 2 :]
                continue
        break
    if final and buf.strip():
        out.append(buf.strip())
        buf = ""
    return [s for s in out if re.search(r"\w", s)], buf


class VoiceConnection:
    def __init__(self, ws: WebSocket, db: Database, settings_getter, registry: set):
        self.ws = ws
        self.db = db
        self.settings = settings_getter
        self.agents = Agents(db, settings_getter)
        self.agents.status_cb = self._agent_event
        self.state: SessionState | None = None
        self.reply_task: asyncio.Task | None = None
        self.rid = 0
        self.registry = registry
        self._send_lock = asyncio.Lock()
        self._ended = False
        self._saved_tokens, self._saved_at = 0, time.time()
        self.dropped_reply = False   # a reply was cancelled before it said a word (barge-in on noise): answer again
        self._reply_output = False
        self.pacer = TtsPacer()  # learns how fast the current voice synthesises
        self.pending_text = ""  # an utterance that sounded unfinished, waiting for more speech
        self.pending_task: asyncio.Task | None = None

    # ------------------------------------------------------------ transport
    async def send_json(self, msg: dict):
        async with self._send_lock:
            await self.ws.send_text(json.dumps(msg, ensure_ascii=False))

    async def stage(self, name: str, **kw):
        """Tell the browser what we are waiting for right now (stt / hold / llm / tool / voice / idle)."""
        await self.send_json({"type": "stage", "name": name, **kw})

    def _busy(self) -> bool:
        return bool((self.reply_task and not self.reply_task.done()) or self.pending_task)

    async def send_audio(self, header: dict, audio: bytes):
        h = json.dumps(header).encode()
        async with self._send_lock:
            await self.ws.send_bytes(struct.pack(">I", len(h)) + h + audio)

    async def _agent_event(self, msg: dict):
        await self.send_json(msg)
        if msg.get("type") == "agent" and msg.get("state") == "done":
            await self.send_usage()

    async def send_usage(self):
        if self.state:
            await self.send_json({"type": "usage", "usage": self.state.usage, "total": self.state.tokens()})

    def _save_stats(self):
        """Add this run's tokens and talk time to the session row."""
        st = self.state
        sess = self.db.get_session(st.session_id) if st else None
        if not sess:
            return
        self.db.update_session(st.session_id, tokens=(sess.get("tokens") or 0) + st.tokens() - self._saved_tokens,
                               talk_seconds=(sess.get("talk_seconds") or 0) + time.time() - self._saved_at)
        self._saved_tokens, self._saved_at = st.tokens(), time.time()

    # ------------------------------------------------------------ main loop
    async def run(self):
        self.registry.add(self)
        try:
            while True:
                msg = await self.ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    if self.state:
                        await self.on_audio(msg["bytes"])
                    continue
                data = json.loads(msg.get("text") or "{}")
                t = data.get("type")
                if t == "start":
                    await self.on_start(data.get("session_id"), bool(data.get("reconnect")))
                elif t == "text" and self.state:
                    await self.on_user_text(self._take_pending(str(data.get("text", "")).strip()), stt_ms=None)
                elif t == "speech_start":
                    # The learner kept talking: give the held utterance time to be completed.
                    if self.pending_task:
                        self._hold(5000)
                elif t == "ping":
                    await self.send_json({"type": "pong"})
                elif t == "interrupt":
                    await self.interrupt()
                elif t == "end":
                    await self.on_end()
                    break
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("voice connection crashed")
        finally:
            self.registry.discard(self)
            if self.pending_task:
                self.pending_task.cancel()
            await self.interrupt()
            if self.state:
                self._save_stats()
            if self.state and not self._ended:
                # The tab was closed without "end": summarise in the background.
                asyncio.create_task(self._summarize_quietly())

    async def _summarize_quietly(self):
        self.agents.status_cb = None
        try:
            if self.state and not (self.db.get_session(self.state.session_id) or {}).get("summary"):
                await self.agents.summarize(self.state)
        except Exception:
            log.exception("background summary failed")

    # ------------------------------------------------------------ events
    async def _maybe_go_light(self):
        s = self.settings()
        free = psutil.virtual_memory().available // 2**20
        decision = light_decision(s, free, bool(secrets.get("stt")))
        if decision == "warn":
            await self.send_json({"type": "notice", "text": f"Low free RAM ({free} MB). Add a cloud speech-to-text "
                                  "API key in Settings and I'll switch to the Light profile automatically."})
        elif decision == "switch":
            base = self.settings
            self.settings = lambda: deep_merge(base(), PROFILES["light"])
            self.agents.settings = self.settings
            await self.send_json({"type": "notice", "text": f"Low free RAM ({free} MB): using the Light profile "
                                  "(cloud speech-to-text + Edge voice) for this session."})

    async def on_start(self, session_id: str | None, reconnect: bool = False):
        await self._maybe_go_light()
        s = self.settings()
        resumed_summary = None
        sess = self.db.get_session(session_id) if session_id else None
        if sess:
            st = SessionState(session_id=sess["id"], resumed=True)
            n = int(s["conversation"].get("history_turns", 20))
            st.history = [{"role": t["role"], "text": t["text"]} for t in self.db.get_turns(sess["id"], limit=n)]
            st.extract_from_index = len(st.history)
            resumed_summary = sess.get("summary")
            self.db.update_session(sess["id"], ended_at=None)
        else:
            sess = self.db.create_session(s["conversation"]["language"])
            st = SessionState(session_id=sess["id"])
        self.state = st
        self._saved_tokens, self._saved_at = 0, time.time()
        await self.send_json({"type": "session", "session": self.db.get_session(st.session_id), "resumed": st.resumed,
                              "history": st.history, "totals": self.db.totals(), "reconnected": reconnect and st.resumed})
        if reconnect and st.resumed:
            # The browser lost the socket and came back: no greeting, no re-planning, just carry on listening.
            self.agents.spawn(self.agents.plan(st, resumed_summary), "planner")
            await self.send_json({"type": "status", "state": "listening"})
            return
        # Planner gets a short head start so the greeting can use the plan.
        plan = self.agents.spawn(self.agents.plan(st, resumed_summary), "planner")
        try:
            await asyncio.wait_for(asyncio.shield(plan), timeout=6)
        except asyncio.TimeoutError:
            log.info("planner slow; greeting without plan")
        await self.send_json({"type": "plan", "memory_card": st.memory_card, "session_plan": st.session_plan})
        await self.start_reply(greeting=True)

    async def on_audio(self, data: bytes):
        if self.pending_task:
            self.pending_task.cancel()  # more speech is coming in; merge instead of replying
        audio = bytes_to_float32(data)
        s = self.settings()
        t0 = time.perf_counter()
        await self.send_json({"type": "status", "state": "transcribing"})
        await self.stage("stt")
        a = s.get("audio", {})
        mode = a.get("noise_filter", "off")
        noise_only = False
        try:
            if mode == "off":
                text = await stt.transcribe(audio, s, secrets.get("stt"))
            else:
                # RNNoise (server CPU) scores the clip for speech. "gate": STT runs in parallel on the original audio
                # and its text is dropped if the clip is noise only; "clean": STT gets the denoised audio.
                den = asyncio.create_task(asyncio.to_thread(denoise.clean, audio))
                if mode == "clean":
                    audio, _, voiced = await den
                    noise_only = voiced < int(a.get("min_voiced_ms", 150)) // 10
                    text = "" if noise_only else await stt.transcribe(audio, s, secrets.get("stt"))
                else:
                    text = await stt.transcribe(audio, s, secrets.get("stt"))
                    _, _, voiced = await den
                    noise_only = voiced < int(a.get("min_voiced_ms", 150)) // 10
                if noise_only:
                    log.info("dropped a noise-only clip (%d speech frames)", voiced)
                    text = ""
        except Exception as e:
            log.exception("STT failed")
            await self.send_json({"type": "error", "where": "stt", "message": str(e)[:300]})
            if not self._busy():
                await self.send_json({"type": "status", "state": "listening"})
                await self.stage("idle")
            if self.pending_text:
                self._hold(int(s["conversation"].get("turn_wait_ms", 1500)))
            return
        stt_ms = int((time.perf_counter() - t0) * 1000)
        dur = len(audio) / 16000
        if not text or (text.lower().strip() in HALLUCINATIONS and dur < 2.0):
            text = ""
        text = self._take_pending(text)
        if not text:
            if self.dropped_reply:
                # Barge-in fired on noise while the model was still thinking, and this clip held no words:
                # the learner's last turn is still unanswered, so answer it now instead of going silent.
                log.info("re-running the reply that was cancelled by a noise barge-in")
                await self.start_reply(greeting=False)
                return
            if not self._busy():  # never clobber the "thinking" display of a reply that is still on its way
                await self.send_json({"type": "status", "state": "listening"})
                await self.stage("idle")
            return
        c = s["conversation"]
        if c.get("smart_turn", True) and sounds_unfinished(text):
            self.pending_text = text
            self._hold(int(c.get("turn_wait_ms", 1500)), stt_ms)
            await self.send_json({"type": "status", "state": "listening", "hold": True})
            await self.stage("hold", wait_ms=int(c.get("turn_wait_ms", 1500)), text=text[-60:])
            return
        await self.on_user_text(text, stt_ms=stt_ms)

    def _take_pending(self, text: str) -> str:
        """Prepend a held, unfinished utterance to `text` and clear it."""
        if self.pending_task:
            self.pending_task.cancel()
            self.pending_task = None
        merged = f"{self.pending_text} {text}".strip()
        self.pending_text = ""
        return merged

    def _hold(self, wait_ms: int, stt_ms: int | None = None):
        if self.pending_task:
            self.pending_task.cancel()

        async def flush():
            await asyncio.sleep(wait_ms / 1000)
            self.pending_task = None
            await self.on_user_text(self._take_pending(""), stt_ms=stt_ms)

        self.pending_task = asyncio.create_task(flush())

    async def on_user_text(self, text: str, stt_ms: int | None):
        if not text or not self.state:
            return
        await self.interrupt()
        st = self.state
        st.user_turns += 1
        st.history.append({"role": "user", "text": text})
        self.db.add_turn(st.session_id, "user", text)
        await self.send_json({"type": "user_text", "text": text, "stt_ms": stt_ms})
        self.agents.retrieve_inline(st, text)
        self.agents.spawn(self.agents.retrieve_vectors(st, text), "retriever")
        self.agents.maybe_extract(st)
        await self.start_reply(greeting=False, stt_ms=stt_ms)

    async def interrupt(self):
        task = self.reply_task
        if task and not task.done():
            if not self._reply_output:
                self.dropped_reply = True
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self.reply_task = None

    async def on_end(self):
        await self.interrupt()
        self._ended = True
        if not self.state:
            return
        held = self._take_pending("")
        if held:  # said right before ending: keep it in the transcript, no reply
            self.state.history.append({"role": "user", "text": held})
            self.db.add_turn(self.state.session_id, "user", held)
        await self.send_json({"type": "status", "state": "summarizing"})
        await self.agents.drain(timeout=20)
        try:
            data = await self.agents.summarize(self.state)
        except Exception as e:
            log.exception("summary failed")
            await self.send_json({"type": "error", "where": "summary", "message": str(e)[:300]})
            data = None
        self._save_stats()
        await self.send_usage()
        await self.send_json({"type": "summary", "data": data, "session_id": self.state.session_id})

    # ------------------------------------------------------------ replies
    def build_messages(self, greeting: bool, tools: list | None = None) -> list[dict]:
        s = self.settings()
        c = s["conversation"]
        st = self.state
        live = " ".join(x for x in (st.live_notes, f"Related memory: {st.related}" if st.related else "") if x)
        system = PROMPTS.get_template("voice.j2").render(
            partner_name=c["partner_name"], persona=c["persona"], language_name=lang_name(c["language"]),
            native_language=c["native_language"], level=c["level"], correction_mode=c["correction_mode"],
            memory_card=st.memory_card, session_plan=st.session_plan, live_notes=live,
            is_first_turn=greeting,
            tools=[{"name": t.name, "description": t.description, "args": json.dumps(t.args)} for t in (tools or [])],
        )
        n = int(c.get("history_turns", 20))
        msgs = [{"role": "system", "content": system}]
        for t in st.history[-n:]:
            msgs.append({"role": "assistant" if t["role"] == "assistant" else "user", "content": t["text"]})
        if greeting:
            note = "(We are continuing our earlier chat. Welcome me back.)" if st.resumed else "(I just joined.)"
            msgs.append({"role": "user", "content": note})
        return msgs

    async def start_reply(self, greeting: bool, stt_ms: int | None = None):
        await self.interrupt()
        self.dropped_reply = False
        self._reply_output = False
        self.rid += 1
        self.reply_task = asyncio.create_task(self._reply(self.rid, greeting, stt_ms))

    async def _reply(self, rid: int, greeting: bool, stt_ms: int | None):
        s = self.settings()
        st = self.state
        chat_cfg = s["llm"]["chat"]
        t0 = time.perf_counter()
        metrics = {"stt_ms": stt_ms}
        spoken: list[str] = []
        full = ""
        q: asyncio.Queue[str | None] = asyncio.Queue()
        queued: list[str] = []  # streamed pieces handed to the speaker (the first one is cut early, see split_sentences)

        async def speaker():
            """Turn queued sentences into audio chunks. Chunk size follows pacing.TtsPacer: long sentences are cut at a
            clause and short neighbours merged so each chunk is ready before the previous one has finished playing."""
            seq = 0
            tts_key = secrets.get("tts")
            pacer = self.pacer
            pacer.reset()
            carry, finished = "", False
            while True:
                if not carry:
                    item = await q.get()
                    if item is None:
                        return
                    carry = item
                while not finished:  # take whatever else is already waiting
                    try:
                        item = q.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    if item is None:
                        finished = True
                    else:
                        carry = f"{carry} {item}"
                sentence, carry = split_chunk(carry, pacer.max_chars())
                try:
                    ts = time.perf_counter()
                    audio, mime = await tts.synthesize(sentence, s, tts_key)
                    pacer.done(sentence, time.perf_counter() - ts, wav_seconds(audio) if mime == "audio/wav" else None)
                except Exception as e:
                    log.exception("TTS failed")
                    await self.send_json({"type": "error", "where": "tts", "message": str(e)[:300]})
                    if finished and not carry:
                        return
                    continue
                if "tts_first_ms" not in metrics:
                    metrics["tts_first_ms"] = int((time.perf_counter() - t0) * 1000)
                await self.send_audio({"rid": rid, "seq": seq, "mime": mime, "text": sentence}, audio)
                spoken.append(sentence)
                seq += 1
                if finished and not carry:
                    return

        cur_cfg = chat_cfg
        spk = asyncio.create_task(speaker())
        await self.send_json({"type": "status", "state": "thinking", "rid": rid})
        await self.stage("llm", rid=rid)
        try:
            async def pump(messages: list[dict], allow_marker: bool) -> tuple[str | None, str]:
                """Stream one LLM call and speak sentences as they complete. If the model ends with a
                [[TOOL: ...]] marker (never shown or spoken) the marker text is returned with what was said."""
                nonlocal full
                tail, held, marker, said = "", "", None, ""
                async for delta in llm.stream_chat(cur_cfg, secrets.get("llm_chat"), messages, usage=st.usage["chat"]):
                    if "llm_first_ms" not in metrics:
                        metrics["llm_first_ms"] = int((time.perf_counter() - t0) * 1000)
                        await self.stage("voice", rid=rid)
                    if marker is not None:
                        marker += delta
                        continue
                    text, held = held + delta, ""
                    if allow_marker:
                        cut = text.find("[[")
                        if cut != -1:
                            marker, text = text[cut:], text[:cut]
                        elif text.endswith("["):
                            text, held = text[:-1], "["
                    if text:
                        self._reply_output = True
                        full += text
                        said += text
                        tail += text
                        await self.send_json({"type": "assistant_delta", "rid": rid, "text": text})
                        sentences, tail = split_sentences(tail, first=not queued)
                        for sent in sentences:
                            await q.put(sent)
                            queued.append(sent)
                if held:
                    full += held
                    said += held
                    tail += held
                sentences, _ = split_sentences(tail, final=True)
                for sent in sentences:
                    await q.put(sent)
                return marker, said

            tool_list = [] if greeting else await tools_mod.enabled_tools(s)
            by_name = {t.name: t for t in tool_list}
            extra: list[dict] = []
            rounds = 0
            marker, said = await pump(self.build_messages(greeting, tool_list), bool(tool_list))
            while marker and rounds < 3 and (call := tools_mod.parse_call(marker)):
                rounds += 1
                name, args = call
                await self.send_json({"type": "agent", "name": name, "state": "running"})
                await self.stage("tool", name=name)
                result = await tools_mod.run(by_name, name, args, s)
                await self.stage("llm", rid=rid)
                await self.send_json({"type": "agent", "name": name, "state": "done"})
                more = rounds < 3
                follow = (f'(Result of tool "{name}":\n{result or "no result"}\n\nNow tell me what you found in 1 to 3 short '
                          "spoken sentences, continuing naturally from what you just said. No URLs, no lists. If the result "
                          "does not really answer it, or it is an ERROR, say so briefly and do not make things up."
                          + (" If you still need another tool, you may use it the same way.)" if more else ")"))
                extra += [{"role": "assistant", "content": said.strip() or "One moment."}, {"role": "user", "content": follow}]
                full = full.rstrip() + " "
                marker, said = await pump(self.build_messages(False, tool_list if more else None) + extra, more)
            if not full.strip() and not marker:
                # The model answered 200 but said nothing (reasoning-only / empty content). Ask once more, then say so.
                log.warning("LLM returned an empty reply; retrying once")
                await self.stage("llm", rid=rid)
                # a reasoning model may have used up max_tokens on thinking: allow far more this time
                cur_cfg = {**chat_cfg, "max_tokens": max(int(chat_cfg.get("max_tokens", 220)) * 5, 1200)}
                marker, said = await pump(self.build_messages(greeting, []) + extra, False)
                if not full.strip():
                    await self.send_json({"type": "error", "where": "llm", "message": "The model returned an empty reply twice. Say it again, or check the model in Settings."})
            await q.put(None)
            await spk
            metrics["total_ms"] = int((time.perf_counter() - t0) * 1000)
            text = full.strip()
            if text:
                st.history.append({"role": "assistant", "text": text})
                self.db.add_turn(st.session_id, "assistant", text)
            await self.send_json({"type": "assistant_done", "rid": rid, "text": text, "metrics": metrics})
            await self.stage("idle")
            await self.send_usage()
        except asyncio.CancelledError:
            spk.cancel()
            # Keep only what the user actually heard (approximately) in history.
            heard = " ".join(spoken).strip()
            if heard:
                heard += " …"
                st.history.append({"role": "assistant", "text": heard})
                self.db.add_turn(st.session_id, "assistant", heard)
            try:
                await self.send_json({"type": "assistant_interrupted", "rid": rid, "text": heard})
            except Exception:
                pass
            raise
        except Exception as e:
            spk.cancel()
            log.exception("reply failed")
            await self.send_json({"type": "error", "where": "llm", "message": str(e)[:300]})
            await self.send_json({"type": "status", "state": "listening"})
