"""End-to-end check of the voice socket against a running server (use tests/mock_openai.py as provider).

Usage: python tests/e2e_ws.py [http://127.0.0.1:7860]
greeting -> unfinished utterance (held) -> rest of it (merged) -> barge-in -> reply -> end + summary.
Exits non-zero if an expectation fails.
"""
import asyncio
import json
import struct
import sys
import urllib.request

import numpy as np
import websockets

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:7860"


def noise(seconds: float) -> bytes:
    return (np.random.default_rng(0).standard_normal(int(16000 * seconds)) * 0.05).astype("<f4").tobytes()


async def main(resume: str | None = None):
    uri = BASE.replace("http", "ws", 1) + "/ws"
    audio_frames, user_texts, seen, usage = 0, [], set(), {}
    summary = None
    async with websockets.connect(uri, max_size=2**24) as ws:
        await ws.send(json.dumps({"type": "start", "session_id": resume}))
        sid = None
        stage = "greeting"
        while True:
            msg = await asyncio.wait_for(ws.recv(), timeout=120)
            if isinstance(msg, bytes):
                hl = struct.unpack(">I", msg[:4])[0]
                hdr = json.loads(msg[4 : 4 + hl])
                audio_frames += 1
                print(f"  audio rid={hdr['rid']} seq={hdr['seq']} {hdr['mime']} {len(msg) - 4 - hl} bytes: {hdr['text']!r}")
                continue
            ev = json.loads(msg)
            seen.add(ev["type"])
            if ev["type"] != "assistant_delta":
                print("EVENT", json.dumps(ev, ensure_ascii=False)[:300])
            if ev["type"] == "session":
                sid = ev["session"]["id"]
            if ev["type"] == "user_text":
                user_texts.append(ev["text"])
            if ev["type"] == "usage":
                usage = ev
            if ev["type"] == "status" and ev.get("hold") and stage == "utterance":
                # Server is waiting for the rest of the sentence: keep talking.
                stage = "rest"
                await ws.send(json.dumps({"type": "speech_start"}))
                await ws.send(noise(1.5))
            if ev["type"] == "assistant_done":
                if stage == "greeting":
                    stage = "utterance"
                    await ws.send(noise(0.6))  # mock STT: "So last weekend I went hiking and"
                elif stage == "rest":
                    stage = "barge"
                    await ws.send(json.dumps({"type": "text", "text": "Let me tell you more about my weekend."}))
                    await asyncio.sleep(0.05)
                    await ws.send(json.dumps({"type": "interrupt"}))
                    await asyncio.sleep(0.2)
                    await ws.send(json.dumps({"type": "text", "text": "Sorry, go on."}))
                    stage = "final"
                elif stage == "final":
                    await ws.send(json.dumps({"type": "end"}))
            if ev["type"] == "summary":
                summary = ev["data"]
                break

    progress = json.load(urllib.request.urlopen(BASE + "/api/progress"))
    this = [s for s in progress["sessions"] if s["id"] == sid]
    row = json.load(urllib.request.urlopen(f"{BASE}/api/sessions/{sid}"))["session"]
    stats = json.load(urllib.request.urlopen(BASE + "/api/stats?totals=1"))
    checks = {
        "unfinished utterance merged with the rest": bool(user_texts) and user_texts[0].startswith(
            "So last weekend I went hiking and I am agree"),
        "audio frames received": audio_frames > 0,
        "barge-in interrupted a reply": "assistant_interrupted" in seen,
        "summary written": bool(summary and summary.get("title")),
        "mistakes logged for the progress chart": bool(this) and this[0]["mistakes"] >= 1,
        # 3 finished replies report real usage (mock: 120 in / 30 out each); the interrupted one is estimated.
        "token usage reported (chat)": usage.get("usage", {}).get("chat", {}).get("in", 0) >= 360
        and usage["usage"]["chat"]["out"] >= 90,
        "agent tokens counted": usage.get("usage", {}).get("agents", {}).get("out", 0) > 0,
        "tokens + talk time saved on the session": row["tokens"] == usage.get("total") and row["talk_seconds"] > 0,
        "resource stats endpoint": 0 <= stats["cpu"] <= 100 and stats["app_mb"] > 0 and stats["totals"]["sessions"] >= 1,
    }
    for name, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + name)
    if not all(checks.values()):
        sys.exit(1)
    print(f"OK session={sid} audio_frames={audio_frames}")
    return sid


if __name__ == "__main__":
    asyncio.run(main(sys.argv[2] if len(sys.argv) > 2 else None))
