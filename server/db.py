"""SQLite storage: sessions, transcripts, memory (facts, mistakes, notes, vocab).

One file (data/partner.db). Full-text search (FTS5) always works; vector search
via sqlite-vec is used when embeddings are enabled in settings.
"""
from __future__ import annotations

import json
import re
import logging
import sqlite3
import struct
import threading
import time
import uuid
from typing import Any, Iterable

from .config import DATA_DIR

log = logging.getLogger(__name__)
DB_PATH = DATA_DIR / "partner.db"

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT,
    language TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    ended_at REAL,
    plan TEXT,
    summary TEXT,
    turn_count INTEGER DEFAULT 0,
    tokens INTEGER DEFAULT 0,
    talk_seconds REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_session ON turns(session_id, id);
CREATE TABLE IF NOT EXISTS profile_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fact TEXT NOT NULL UNIQUE,
    category TEXT,
    session_id TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original TEXT NOT NULL,
    corrected TEXT NOT NULL,
    category TEXT,
    explanation TEXT,
    count INTEGER DEFAULT 1,
    learned INTEGER DEFAULT 0,
    created_at REAL NOT NULL,
    last_seen REAL NOT NULL,
    due_at REAL,
    interval_days REAL DEFAULT 1,
    UNIQUE(original, corrected)
);
CREATE TABLE IF NOT EXISTS mistake_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mistake_id INTEGER NOT NULL REFERENCES mistakes(id) ON DELETE CASCADE,
    session_id TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS mistake_events_session ON mistake_events(session_id);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    kind TEXT,
    session_id TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS vocab (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phrase TEXT NOT NULL UNIQUE,
    meaning TEXT,
    session_id TEXT,
    created_at REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(kind, ref_id UNINDEXED, text);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _now() -> float:
    return time.time()


def _rows(cur: sqlite3.Cursor) -> list[dict]:
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _fts_query(text: str) -> str:
    words = [w for w in "".join(ch if ch.isalnum() else " " for ch in text.lower()).split() if len(w) > 2]
    return " OR ".join(f'"{w}"' for w in words[:12])


class Database:
    def __init__(self, path=DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.lock = threading.RLock()
        self.vec_available = False
        try:
            import sqlite_vec

            self.conn.enable_load_extension(True)
            sqlite_vec.load(self.conn)
            self.conn.enable_load_extension(False)
            self.vec_available = True
        except Exception as e:  # sqlite-vec is optional
            log.info("sqlite-vec not available (%s); using full-text search only", e)
        with self.lock:
            self._migrate()
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def _migrate(self) -> None:
        """Add columns introduced after v0.1 to existing databases."""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(mistakes)")}
        if cols and "due_at" not in cols:
            self.conn.execute("ALTER TABLE mistakes ADD COLUMN due_at REAL")
            self.conn.execute("ALTER TABLE mistakes ADD COLUMN interval_days REAL DEFAULT 1")
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(sessions)")}
        if cols and "tokens" not in cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN tokens INTEGER DEFAULT 0")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN talk_seconds REAL DEFAULT 0")

    # ------------------------------------------------------------ helpers
    def _exec(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, tuple(params))
            self.conn.commit()
            return cur

    def _query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self.lock:
            return _rows(self.conn.execute(sql, tuple(params)))

    def _fts_add(self, kind: str, ref_id: int, text: str) -> None:
        self._exec("INSERT INTO memory_fts(kind, ref_id, text) VALUES (?,?,?)", (kind, ref_id, text))

    def _fts_del(self, kind: str, ref_id: int | None = None) -> None:
        if ref_id is None:
            self._exec("DELETE FROM memory_fts WHERE kind=?", (kind,))
        else:
            self._exec("DELETE FROM memory_fts WHERE kind=? AND ref_id=?", (kind, ref_id))

    # ------------------------------------------------------------ sessions
    def create_session(self, language: str) -> dict:
        sid = uuid.uuid4().hex[:12]
        t = _now()
        self._exec(
            "INSERT INTO sessions(id, title, language, created_at, updated_at) VALUES (?,?,?,?,?)",
            (sid, time.strftime("%d %b %Y %H:%M", time.localtime(t)), language, t, t),
        )
        return self.get_session(sid)

    def get_session(self, sid: str) -> dict | None:
        r = self._query("SELECT * FROM sessions WHERE id=?", (sid,))
        return r[0] if r else None

    def list_sessions(self, limit: int = 100) -> list[dict]:
        return self._query(
            "SELECT id, title, language, created_at, updated_at, ended_at, turn_count, summary, tokens, talk_seconds "
            "FROM sessions ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        )

    def update_session(self, sid: str, **fields) -> None:
        if not fields:
            return
        fields["updated_at"] = _now()
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE sessions SET {cols} WHERE id=?", (*fields.values(), sid))

    def delete_session(self, sid: str) -> None:
        self._exec("DELETE FROM sessions WHERE id=?", (sid,))

    def recent_summaries(self, n: int = 3, exclude: str | None = None) -> list[dict]:
        return self._query(
            "SELECT id, title, summary, ended_at FROM sessions WHERE summary IS NOT NULL AND id != ? "
            "ORDER BY updated_at DESC LIMIT ?",
            (exclude or "", n),
        )

    # ------------------------------------------------------------ turns
    def add_turn(self, sid: str, role: str, text: str) -> int:
        cur = self._exec(
            "INSERT INTO turns(session_id, role, text, created_at) VALUES (?,?,?,?)", (sid, role, text, _now())
        )
        self._exec("UPDATE sessions SET turn_count = turn_count + 1, updated_at=? WHERE id=?", (_now(), sid))
        return cur.lastrowid

    def get_turns(self, sid: str, limit: int | None = None, after_id: int = 0) -> list[dict]:
        if limit:
            rows = self._query(
                "SELECT * FROM turns WHERE session_id=? AND id>? ORDER BY id DESC LIMIT ?", (sid, after_id, limit)
            )
            return list(reversed(rows))
        return self._query("SELECT * FROM turns WHERE session_id=? AND id>? ORDER BY id", (sid, after_id))

    def purge_old_transcripts(self, days: int) -> int:
        """Delete turns older than `days` from sessions that already have a summary."""
        if days <= 0:
            return 0
        cutoff = _now() - days * 86400
        cur = self._exec(
            "DELETE FROM turns WHERE created_at < ? AND session_id IN "
            "(SELECT id FROM sessions WHERE summary IS NOT NULL)",
            (cutoff,),
        )
        return cur.rowcount

    # ------------------------------------------------------------ memory
    def upsert_fact(self, fact: str, category: str | None, sid: str | None) -> None:
        fact = fact.strip()
        if not fact:
            return
        t = _now()
        with self.lock:
            existing = self._query("SELECT id FROM profile_facts WHERE fact=?", (fact,))
            if existing:
                self._exec("UPDATE profile_facts SET updated_at=? WHERE id=?", (t, existing[0]["id"]))
                return
            cur = self._exec(
                "INSERT INTO profile_facts(fact, category, session_id, created_at, updated_at) VALUES (?,?,?,?,?)",
                (fact, category, sid, t, t),
            )
            self._fts_add("fact", cur.lastrowid, fact)

    def replace_fact(self, old_id: int, new_fact: str) -> None:
        self._exec("UPDATE profile_facts SET fact=?, updated_at=? WHERE id=?", (new_fact, _now(), old_id))
        self._fts_del("fact", old_id)
        self._fts_add("fact", old_id, new_fact)

    def add_mistake(self, original: str, corrected: str, category: str | None, explanation: str | None,
                    sid: str | None = None, occurred: bool = True) -> None:
        """Log a mistake. occurred=False only makes sure it exists (e.g. the summary repeating
        a mistake the extractor already counted)."""
        original, corrected = (original or "").strip(), (corrected or "").strip()
        if not original or not corrected or original == corrected:
            return
        t = _now()
        with self.lock:
            ex = self._query("SELECT id FROM mistakes WHERE original=? AND corrected=?", (original, corrected))
            if ex:
                if not occurred:
                    return
                mid = ex[0]["id"]
                # Seen again: back to the start of the review schedule.
                self._exec("UPDATE mistakes SET count=count+1, last_seen=?, learned=0, interval_days=1, due_at=? "
                           "WHERE id=?", (t, t, mid))
            else:
                mid = self._exec(
                    "INSERT INTO mistakes(original, corrected, category, explanation, created_at, last_seen, due_at, "
                    "interval_days) VALUES (?,?,?,?,?,?,?,1)",
                    (original, corrected, category, explanation, t, t, t),
                ).lastrowid
            self._exec("INSERT INTO mistake_events(mistake_id, session_id, created_at) VALUES (?,?,?)", (mid, sid, t))

    def due_mistakes(self, n: int = 5) -> list[dict]:
        """Unlearned mistakes whose review is due, most frequent first."""
        return self._query(
            "SELECT id, original, corrected, category, count FROM mistakes WHERE learned=0 "
            "AND (due_at IS NULL OR due_at <= ?) ORDER BY count DESC, last_seen DESC LIMIT ?",
            (_now(), n),
        )

    def review_passed(self, ids: list[int], since: float) -> None:
        """Spaced repetition: a reviewed mistake not repeated since `since` waits twice as long next
        time (1, 2, 4, 8, 16 days); after that it counts as learned."""
        t = _now()
        for mid in ids:
            with self.lock:
                r = self._query("SELECT interval_days, last_seen FROM mistakes WHERE id=?", (mid,))
                if not r or r[0]["last_seen"] >= since:
                    continue
                iv = (r[0]["interval_days"] or 1) * 2
                self._exec("UPDATE mistakes SET interval_days=?, due_at=?, learned=? WHERE id=?",
                           (iv, t + iv * 86400, int(iv > 16), mid))

    def progress(self, n: int = 20) -> dict:
        """Mistakes per session (for the trend chart) and per category."""
        sessions = self._query(
            "SELECT s.id, s.title, s.created_at, s.turn_count, "
            "(SELECT COUNT(*) FROM mistake_events e WHERE e.session_id=s.id) AS mistakes "
            "FROM sessions s WHERE s.turn_count >= 2 ORDER BY s.created_at DESC LIMIT ?",
            (n,),
        )
        for x in sessions:
            # turn_count counts both roles and survives transcript purges.
            x["per_10_turns"] = round(10 * x["mistakes"] / max(1, x["turn_count"] // 2), 1)
        return {
            "sessions": list(reversed(sessions)),
            "categories": self._query(
                "SELECT COALESCE(m.category, 'other') AS category, COUNT(*) AS n FROM mistake_events e "
                "JOIN mistakes m ON m.id=e.mistake_id GROUP BY 1 ORDER BY n DESC"
            ),
            "due": self._query("SELECT COUNT(*) c FROM mistakes WHERE learned=0 AND (due_at IS NULL OR due_at <= ?)",
                               (_now(),))[0]["c"],
        }

    def recent_notes(self, n: int = 15) -> list[dict]:
        return self._query("SELECT id, text, kind FROM notes ORDER BY created_at DESC LIMIT ?", (n,))

    def add_note(self, text: str, kind: str | None, sid: str | None, embedding: list[float] | None = None) -> int:
        text = text.strip()
        existing = self._query("SELECT id FROM notes WHERE lower(text)=lower(?)", (text,))
        if existing:
            return existing[0]["id"]
        cur = self._exec(
            "INSERT INTO notes(text, kind, session_id, created_at) VALUES (?,?,?,?)", (text, kind, sid, _now())
        )
        nid = cur.lastrowid
        self._fts_add("note", nid, text)
        if embedding is not None:
            self._vec_put(nid, embedding)
        return nid

    def add_vocab(self, phrase: str, meaning: str | None, sid: str | None) -> None:
        if phrase:
            self._exec(
                "INSERT OR IGNORE INTO vocab(phrase, meaning, session_id, created_at) VALUES (?,?,?,?)",
                (phrase.strip(), meaning, sid, _now()),
            )

    def list_memory(self) -> dict:
        return {
            "facts": self._query("SELECT * FROM profile_facts ORDER BY updated_at DESC"),
            "mistakes": self._query("SELECT * FROM mistakes ORDER BY learned, count DESC, last_seen DESC"),
            "notes": self._query("SELECT * FROM notes ORDER BY created_at DESC"),
            "vocab": self._query("SELECT * FROM vocab ORDER BY created_at DESC"),
        }

    def facts(self, n: int = 40) -> list[dict]:
        return self._query("SELECT id, fact, category FROM profile_facts ORDER BY updated_at DESC LIMIT ?", (n,))

    def update_item(self, kind: str, item_id: int, fields: dict) -> None:
        allowed = {
            "facts": ("profile_facts", {"fact", "category"}),
            "mistakes": ("mistakes", {"original", "corrected", "category", "explanation", "learned"}),
            "notes": ("notes", {"text", "kind"}),
            "vocab": ("vocab", {"phrase", "meaning"}),
        }
        table, cols = allowed[kind]
        fields = {k: v for k, v in fields.items() if k in cols}
        if not fields:
            return
        sets = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE {table} SET {sets} WHERE id=?", (*fields.values(), item_id))
        if kind == "facts" and "fact" in fields:
            self._fts_del("fact", item_id)
            self._fts_add("fact", item_id, fields["fact"])
        if kind == "notes" and "text" in fields:
            self._fts_del("note", item_id)
            self._fts_add("note", item_id, fields["text"])

    def delete_item(self, kind: str, item_id: int) -> None:
        table = {"facts": "profile_facts", "mistakes": "mistakes", "notes": "notes", "vocab": "vocab"}[kind]
        self._exec(f"DELETE FROM {table} WHERE id=?", (item_id,))
        if kind == "facts":
            self._fts_del("fact", item_id)
        if kind == "notes":
            self._fts_del("note", item_id)
            if self._vec_ready():
                self._exec("DELETE FROM notes_vec WHERE rowid=?", (item_id,))

    def reset(self, scope: str) -> None:
        """scope: transcripts | facts | mistakes | notes | vocab | sessions | all"""
        with self.lock:
            if scope in ("transcripts", "all", "sessions"):
                self._exec("DELETE FROM turns")
            if scope in ("sessions", "all"):
                self._exec("DELETE FROM sessions")
            if scope in ("facts", "all"):
                self._exec("DELETE FROM profile_facts")
                self._fts_del("fact")
            if scope in ("mistakes", "all"):
                self._exec("DELETE FROM mistakes")
            if scope in ("vocab", "all"):
                self._exec("DELETE FROM vocab")
            if scope in ("notes", "all"):
                self._exec("DELETE FROM notes")
                self._fts_del("note")
                if self._vec_ready():
                    self._exec("DROP TABLE notes_vec")
                    self._exec("DELETE FROM meta WHERE key='vec_dim'")
            if scope == "all":
                self.conn.execute("VACUUM")

    def export(self) -> dict:
        return {
            "exported_at": _now(),
            "sessions": self._query("SELECT * FROM sessions"),
            "turns": self._query("SELECT * FROM turns"),
            "mistake_events": self._query("SELECT * FROM mistake_events"),
            **self.list_memory(),
        }

    # ------------------------------------------------------------ search
    def _vec_ready(self) -> bool:
        return bool(self._query("SELECT name FROM sqlite_master WHERE name='notes_vec'"))

    def _vec_put(self, rowid: int, emb: list[float]) -> None:
        if not self.vec_available:
            return
        dim = len(emb)
        with self.lock:
            meta = self._query("SELECT value FROM meta WHERE key='vec_dim'")
            if not meta:
                self._exec(f"CREATE VIRTUAL TABLE IF NOT EXISTS notes_vec USING vec0(embedding float[{dim}])")
                self._exec("INSERT OR REPLACE INTO meta(key, value) VALUES ('vec_dim', ?)", (str(dim),))
            elif int(meta[0]["value"]) != dim:
                log.warning("Embedding size changed (%s -> %s); skipping vector insert", meta[0]["value"], dim)
                return
            self._exec(
                "INSERT OR REPLACE INTO notes_vec(rowid, embedding) VALUES (?, ?)",
                (rowid, struct.pack(f"{dim}f", *emb)),
            )

    def search(self, text: str, k: int = 4, embedding: list[float] | None = None) -> list[dict]:
        """Return memory snippets relevant to `text` (notes + facts)."""
        results: list[dict] = []
        seen: set[tuple] = set()
        if embedding is not None and self.vec_available and self._vec_ready():
            try:
                dim = len(embedding)
                rows = self._query(
                    "SELECT n.id, n.text, n.kind, v.distance FROM notes_vec v JOIN notes n ON n.id=v.rowid "
                    "WHERE v.embedding MATCH ? AND k = ? ORDER BY v.distance",
                    (struct.pack(f"{dim}f", *embedding), k),
                )
                for r in rows:
                    seen.add(("note", r["id"]))
                    results.append({"kind": "note", "text": r["text"], "score": r["distance"]})
            except Exception:
                log.exception("vector search failed")
        q = _fts_query(text)
        if q:
            try:
                rows = self._query(
                    "SELECT kind, ref_id, text, bm25(memory_fts) AS score FROM memory_fts WHERE memory_fts MATCH ? "
                    "ORDER BY score LIMIT ?",
                    (q, k),
                )
                for r in rows:
                    key = (r["kind"], int(r["ref_id"]))
                    if key not in seen:
                        seen.add(key)
                        results.append({"kind": r["kind"], "text": r["text"], "score": r["score"]})
            except sqlite3.OperationalError:
                log.exception("fts search failed")
        return results[:k]

    def recall(self, query: str = "", days: float | None = None, limit: int = 8) -> str:
        """Past conversations as plain text for the model: matching transcript lines (newest context first) plus what is
        remembered about the learner. No query = a digest of the most recent sessions."""
        fmt = lambda ts: time.strftime("%d %b %Y", time.localtime(ts))
        since = (_now() - float(days) * 86400) if days else 0.0
        words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) >= 3][:6]
        out: list[str] = []
        if not words:
            rows = self._query("SELECT title, created_at, summary, turn_count FROM sessions WHERE created_at>=? "
                               "ORDER BY created_at DESC LIMIT ?", (since, limit))
            for r in rows:
                out.append(f"- {fmt(r['created_at'])} · {r['title']} ({r['turn_count']} turns): {(r['summary'] or 'no summary').strip()[:200]}")
            return "Recent sessions:\n" + "\n".join(out) if out else "No earlier sessions found."
        cond = " OR ".join("lower(t.text) LIKE ?" for _ in words)
        rows = self._query(
            f"SELECT t.role, t.text, t.created_at, s.title FROM turns t JOIN sessions s ON s.id=t.session_id "
            f"WHERE t.created_at>=? AND ({cond}) ORDER BY t.created_at DESC LIMIT 80", (since, *[f"%{w}%" for w in words]))
        scored = sorted(rows, key=lambda r: -sum(w in r["text"].lower() for w in words))[:limit]
        for r in sorted(scored, key=lambda r: r["created_at"]):
            who = "Learner" if r["role"] == "user" else "Partner"
            out.append(f"- {fmt(r['created_at'])} · {r['title']} · {who}: {r['text'].strip()[:220]}")
        sums = self._query(f"SELECT title, created_at, summary FROM sessions WHERE created_at>=? AND summary IS NOT NULL AND ("
                           + " OR ".join("lower(summary) LIKE ?" for _ in words) + ") ORDER BY created_at DESC LIMIT 3",
                           (since, *[f"%{w}%" for w in words]))
        for r in sums:
            out.append(f"- {fmt(r['created_at'])} · session summary \"{r['title']}\": {r['summary'].strip()[:200]}")
        mem = self.search(query, k=4)
        text = ""
        if out:
            text += "Matching moments from past conversations:\n" + "\n".join(out)
        if mem:
            text += ("\n\n" if text else "") + "What is remembered about the learner:\n" + "\n".join(f"- {m['text']}" for m in mem)
        return text or "Nothing about that in the past conversations."

    def totals(self) -> dict:
        r = self._query("SELECT COUNT(*) AS sessions, COALESCE(SUM(talk_seconds), 0) AS talk_seconds, "
                        "COALESCE(SUM(tokens), 0) AS tokens FROM sessions")[0]
        return dict(r)

    def stats(self) -> dict:
        one = lambda sql: self._query(sql)[0]["c"]  # noqa: E731
        return {
            "sessions": one("SELECT COUNT(*) c FROM sessions"),
            "turns": one("SELECT COUNT(*) c FROM turns"),
            "facts": one("SELECT COUNT(*) c FROM profile_facts"),
            "mistakes": one("SELECT COUNT(*) c FROM mistakes"),
            "notes": one("SELECT COUNT(*) c FROM notes"),
            "vocab": one("SELECT COUNT(*) c FROM vocab"),
            "vector_search": self.vec_available,
            "db_bytes": sum(p.stat().st_size for p in self.path.parent.glob(self.path.name + "*") if p.is_file()),
        }


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)
