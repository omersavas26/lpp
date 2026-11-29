"""Background agents. They never block the voice loop.

- planner:    at session start -> memory_card + session_plan
- retriever:  every user turn  -> related memory into live_notes (FTS inline, vectors async)
- extractor:  every N turns    -> facts, mistakes, notes, vocab, live_notes
- summarizer: at session end   -> summary card, stored on the session

Coordination is one-way: agents write into SessionState; the voice loop reads
it when it builds the next system prompt.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from .config import background_llm_config, secrets
from .db import Database
from .providers import embeddings, llm

log = logging.getLogger(__name__)
PROMPTS = Environment(loader=FileSystemLoader(str(Path(__file__).parent / "prompts")), autoescape=False)

LANG_NAMES = {
    "en": "English", "tr": "Turkish", "de": "German", "es": "Spanish", "fr": "French", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "ru": "Russian", "ar": "Arabic", "ja": "Japanese", "zh": "Chinese",
    "ko": "Korean", "hi": "Hindi", "pl": "Polish", "sv": "Swedish",
}


def lang_name(code: str) -> str:
    return LANG_NAMES.get((code or "en").split("-")[0].lower(), code)


@dataclass
class SessionState:
    session_id: str
    history: list[dict] = field(default_factory=list)  # {"role","text"}
    memory_card: str = ""
    session_plan: str = ""
    live_notes: str = ""
    related: str = ""  # retrieved memory for the next reply
    user_turns_since_extract: int = 0
    extract_from_index: int = 0  # index into history not yet extracted
    resumed: bool = False
    started_at: float = field(default_factory=time.time)
    user_turns: int = 0  # spoken/typed by the learner in this run of the session
    review_ids: list[int] = field(default_factory=list)  # due mistakes the planner worked into today's topic
    # LLM tokens used in this run of the session: {"in", "out", "estimated"} for the voice reply and the agents.
    usage: dict = field(default_factory=lambda: {"chat": {}, "agents": {}})

    def tokens(self) -> int:
        return sum(u.get("in", 0) + u.get("out", 0) for u in self.usage.values())


class Agents:
    def __init__(self, db: Database, settings_getter):
        self.db = db
        self.settings = settings_getter
        self._tasks: set[asyncio.Task] = set()
        self.status_cb = None  # async fn(dict) set by the voice connection

    # ------------------------------------------------------------ infra
    def spawn(self, coro, name: str) -> asyncio.Task:
        t = asyncio.create_task(self._guard(coro, name), name=name)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    async def _guard(self, coro, name):
        await self._emit({"type": "agent", "name": name, "state": "running"})
        try:
            r = await coro
            await self._emit({"type": "agent", "name": name, "state": "done"})
            return r
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("agent %s failed", name)
            await self._emit({"type": "agent", "name": name, "state": "error", "error": str(e)[:300]})

    async def _emit(self, msg: dict):
        if self.status_cb:
            try:
                await self.status_cb(msg)
            except Exception:
                pass

    def _llm(self):
        s = self.settings()
        cfg, secret = background_llm_config(s)
        return s, cfg, secrets.get(secret)

    def _ctx(self, s: dict) -> dict:
        c = s["conversation"]
        ln = lang_name(c["language"])
        return {"language_name": ln, "native_language": c["native_language"], "explain_in": c["native_language"] or f"simple {ln}"}

    # ------------------------------------------------------------ planner
    async def plan(self, st: SessionState, resumed_summary: str | None = None) -> None:
        s, cfg, key = self._llm()
        if not s["memory"].get("enabled", True):
            return
        due = self.db.due_mistakes(3)
        st.review_ids = [m["id"] for m in due]
        prompt = PROMPTS.get_template("planner.j2").render(
            **self._ctx(s),
            facts=self.db.facts(30),
            summaries=self.db.recent_summaries(3, exclude=st.session_id),
            mistakes=due,
            resumed_summary=resumed_summary,
        )
        data = await llm.complete_json(cfg, key, [{"role": "user", "content": prompt}], max_tokens=600,
                                       usage=st.usage["agents"])
        st.memory_card = str(data.get("memory_card") or "").strip()
        st.session_plan = str(data.get("session_plan") or "").strip()
        self.db.update_session(st.session_id, plan=st.session_plan)

    # ------------------------------------------------------------ retrieval
    def retrieve_inline(self, st: SessionState, user_text: str) -> None:
        """Fast full-text lookup (milliseconds) used for the reply being generated now."""
        s = self.settings()
        if not s["memory"].get("enabled", True):
            st.related = ""
            return
        hits = self.db.search(user_text, k=3)
        st.related = " | ".join(h["text"] for h in hits)

    async def retrieve_vectors(self, st: SessionState, user_text: str) -> None:
        """Semantic lookup; result lands in live_notes for the NEXT reply."""
        s = self.settings()
        emb = await embeddings.embed(user_text, s, secrets.get("embeddings"))
        if emb is None:
            return
        hits = self.db.search(user_text, k=3, embedding=emb)
        extra = " | ".join(h["text"] for h in hits if h["text"] not in st.related)
        if extra:
            st.related = (st.related + " | " + extra).strip(" |")

    # ------------------------------------------------------------ extractor
    def maybe_extract(self, st: SessionState) -> None:
        s = self.settings()
        if not s["memory"].get("enabled", True):
            return
        st.user_turns_since_extract += 1
        if st.user_turns_since_extract >= int(s["memory"].get("extract_every_turns", 8)):
            st.user_turns_since_extract = 0
            self.spawn(self.extract(st), "extractor")

    async def extract(self, st: SessionState, final: bool = False) -> None:
        start = st.extract_from_index
        turns = st.history[start:]
        if not any(t["role"] == "user" for t in turns):
            return
        st.extract_from_index = len(st.history)
        context = st.history[max(0, start - 2) : start]
        s, cfg, key = self._llm()
        prompt = PROMPTS.get_template("extractor.j2").render(
            **self._ctx(s), facts=self.db.facts(40), notes=self.db.recent_notes(15), context=context, turns=turns
        )
        data = await llm.complete_json(cfg, key, [{"role": "user", "content": prompt}], max_tokens=900,
                                       usage=st.usage["agents"])
        sid = st.session_id
        new_facts = []
        for f in data.get("facts") or []:
            if isinstance(f, dict) and f.get("fact"):
                self.db.upsert_fact(f["fact"], f.get("category"), sid)
                new_facts.append(f["fact"])
        for m in data.get("mistakes") or []:
            if isinstance(m, dict):
                self.db.add_mistake(m.get("original", ""), m.get("corrected", ""), m.get("category"), m.get("explanation"),
                                    sid)
        emb_key = secrets.get("embeddings")
        for n in data.get("notes") or []:
            if isinstance(n, dict) and n.get("text"):
                emb = await embeddings.embed(n["text"], s, emb_key)
                self.db.add_note(n["text"], n.get("kind"), sid, emb)
        for v in data.get("vocab") or []:
            if isinstance(v, dict) and v.get("phrase"):
                self.db.add_vocab(v["phrase"], v.get("meaning"), sid)
        if not final:
            st.live_notes = str(data.get("live_notes") or "").strip()
            if new_facts:
                st.memory_card = (st.memory_card + "\n" + "\n".join(new_facts)).strip()
        await self._emit({"type": "memory_updated", "facts": len(new_facts), "mistakes": len(data.get("mistakes") or [])})

    # ------------------------------------------------------------ summarizer
    async def summarize(self, st: SessionState) -> dict | None:
        turns = self.db.get_turns(st.session_id)
        if sum(1 for t in turns if t["role"] == "user") < 1:
            return None
        s, cfg, key = self._llm()
        if s["memory"].get("enabled", True):
            try:
                await self.extract(st, final=True)
            except Exception:
                log.exception("final extraction failed")
        prompt = PROMPTS.get_template("summarizer.j2").render(**self._ctx(s), turns=turns[-80:])
        data = await llm.complete_json(cfg, key, [{"role": "user", "content": prompt}], max_tokens=1200,
                                       usage=st.usage["agents"])
        for m in data.get("top_mistakes") or []:
            if isinstance(m, dict):
                self.db.add_mistake(m.get("original", ""), m.get("corrected", ""), None, m.get("tip"),
                                    st.session_id, occurred=False)
        for w in data.get("new_words") or []:
            if isinstance(w, dict):
                self.db.add_vocab(w.get("phrase", ""), w.get("meaning"), st.session_id)
        # A real conversation without repeating a reviewed mistake pushes its next review further out.
        if st.user_turns >= 4:
            self.db.review_passed(st.review_ids, since=st.started_at)
        fields = {"summary": data.get("summary"), "ended_at": time.time()}
        if data.get("title"):
            fields["title"] = data["title"]
        self.db.update_session(st.session_id, **fields)
        return data

    async def drain(self, timeout: float = 30) -> None:
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=timeout)
