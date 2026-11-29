"""Fast offline checks of the core logic. Run: python tests/test_core.py"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

os.environ["EP_DATA_DIR"] = tempfile.mkdtemp(prefix="ep-test-")
os.environ["EP_NO_KEYRING"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.config import DEFAULTS, deep_merge  # noqa: E402
from server.db import Database  # noqa: E402
from server.providers.llm import _strip_think, add_usage  # noqa: E402
from server.voice import light_decision, sounds_unfinished, split_sentences  # noqa: E402


def test_turn_taking():
    for t in ["So I went to the park and", "I was thinking about, um", "because", "My plan is...", "Well,",
              "I wanted to talk about the"]:
        assert sounds_unfinished(t), t
    for t in ["I went to the park.", "I like it", "What about you?", "That's all.", ""]:
        assert not sounds_unfinished(t), t


def test_sentences():
    out, rest = split_sentences("Hi there! How are you? I'm")
    assert out == ["Hi there!", "How are you?"] and rest == "I'm"
    out, rest = split_sentences("ok then", final=True)
    assert out == ["ok then"] and rest == ""


def test_turkish_and_arabic():
    for t in ("Dün markete gittim ve", "Gelemedim çünkü", "ذهبت إلى السوق و", "كنت متعبا لأن", "أمس،"):
        assert sounds_unfinished(t), t
    for t in ("Dün markete gittim.", "ذهبت إلى السوق."):
        assert not sounds_unfinished(t), t
    out, rest = split_sentences("كيف حالك؟ أنا بخير")
    assert out == ["كيف حالك؟"] and rest == "أنا بخير", (out, rest)


def test_usage_and_think_blocks():
    u = {}
    add_usage(u, 10, 5, False)
    add_usage(u, 3, 2, True)
    assert u == {"in": 13, "out": 7, "estimated": True}
    assert _strip_think("Hi <think>hmm", False) == ("Hi ", True)
    assert _strip_think("still thinking", True) == ("", True)
    assert _strip_think("done</think> Hello", True) == (" Hello", False)


def test_light_decision():
    s = deep_merge(DEFAULTS, {})  # defaults use local whisper + kokoro
    assert light_decision(s, 8000, True) is None  # plenty of RAM
    assert light_decision(s, 500, True) == "switch"
    assert light_decision(s, 500, False) == "warn"
    cloud = deep_merge(s, {"stt": {"provider": "openai_compatible"}, "tts": {"provider": "edge"}})
    assert light_decision(cloud, 500, True) is None  # already light
    off = deep_merge(s, {"resources": {"auto_light_on_low_ram": False}})
    assert light_decision(off, 500, True) is None


def test_spaced_repetition_and_progress():
    db = Database(Path(os.environ["EP_DATA_DIR"]) / "srs.db")
    sess = db.create_session("en")
    for _ in range(4):
        db.add_turn(sess["id"], "user", "hi")
        db.add_turn(sess["id"], "assistant", "hello")
    db.add_mistake("I am agree", "I agree", "grammar", "x", sess["id"])
    db.add_mistake("I am agree", "I agree", None, "tip", sess["id"], occurred=False)  # summary repeat: not counted
    m = db.list_memory()["mistakes"][0]
    assert m["count"] == 1 and m["interval_days"] == 1
    due = db.due_mistakes()
    assert [d["id"] for d in due] == [m["id"]]

    # Reviewed in a later session without repeating it -> interval doubles, not due anymore.
    db.review_passed([m["id"]], since=time.time() + 1)
    m = db.list_memory()["mistakes"][0]
    assert m["interval_days"] == 2 and m["due_at"] > time.time() + 86400
    assert db.due_mistakes() == []

    # Repeated mistake -> back to the start of the schedule.
    db.add_mistake("I am agree", "I agree", "grammar", "x", sess["id"])
    m = db.list_memory()["mistakes"][0]
    assert m["count"] == 2 and m["interval_days"] == 1 and m["learned"] == 0

    # Enough clean reviews -> learned.
    for _ in range(5):
        db.review_passed([m["id"]], since=time.time() + 1)
    assert db.list_memory()["mistakes"][0]["learned"] == 1

    p = db.progress()
    assert p["sessions"][0]["mistakes"] == 2 and p["sessions"][0]["per_10_turns"] == 5.0
    assert p["categories"] == [{"category": "grammar", "n": 2}]
    assert len(db.export()["mistake_events"]) == 2
    db.reset("mistakes")
    assert db.export()["mistake_events"] == []  # cascades


def test_migrates_v01_database():
    path = Path(os.environ["EP_DATA_DIR"]) / "old.db"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE mistakes (id INTEGER PRIMARY KEY AUTOINCREMENT, original TEXT NOT NULL, corrected TEXT "
              "NOT NULL, category TEXT, explanation TEXT, count INTEGER DEFAULT 1, learned INTEGER DEFAULT 0, "
              "created_at REAL NOT NULL, last_seen REAL NOT NULL, UNIQUE(original, corrected))")
    c.execute("INSERT INTO mistakes(original, corrected, created_at, last_seen) VALUES ('a b', 'b a', 1, 1)")
    c.commit()
    c.close()
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, language TEXT, created_at REAL NOT NULL, "
              "updated_at REAL NOT NULL, ended_at REAL, plan TEXT, summary TEXT, turn_count INTEGER DEFAULT 0)")
    c.commit()
    c.close()
    db = Database(path)
    assert [d["original"] for d in db.due_mistakes()] == ["a b"]  # old rows (due_at NULL) are due
    assert db.totals() == {"sessions": 0, "talk_seconds": 0, "tokens": 0}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all core tests passed")
