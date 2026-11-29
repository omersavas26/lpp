"""A tiny fake OpenAI-compatible server for offline end-to-end tests.

Run:  python -m uvicorn tests.mock_openai:app --port 9999
Then point base URLs at http://127.0.0.1:9999/v1
"""
from __future__ import annotations

import asyncio
import json
import time

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse

from server.audio import float32_to_wav

app = FastAPI()


def reply_for(messages: list[dict]) -> str:
    sys = messages[0]["content"] if messages else ""
    last = messages[-1]["content"] if messages else ""
    if "Return ONLY a JSON object" in last or "Return ONLY a JSON object" in sys:
        if "prepare a short spoken" in last:
            return json.dumps({"memory_card": "Works in fintech.", "session_plan": "Chat about weekend plans."})
        if "careful note-taker" in last:
            return "```json\n" + json.dumps({
                "facts": [{"fact": "Works as a software engineer in fintech", "category": "work"}],
                "mistakes": [{"original": "I am agree", "corrected": "I agree", "category": "grammar", "explanation": "agree fiil"}],
                "notes": [{"text": "Is building an English practice app", "kind": "project"}],
                "vocab": [{"phrase": "side project", "meaning": "yan proje"}],
                "live_notes": "He said 'I am agree'; model 'I agree'.",
            }) + "\n```"
        if "Summarise" in last:
            return json.dumps({
                "title": "Weekend and work", "summary": "We talked about work and weekend plans.",
                "top_mistakes": [{"original": "I am agree", "corrected": "I agree", "tip": "agree fiildir"}],
                "new_words": [{"phrase": "side project", "meaning": "yan proje"}],
                "next_topic": "Travel plans", "encouragement": "Harika gidiyorsun!",
            })
    if "Say 'ok'" in last:
        return "ok"
    return "Oh nice, that sounds fun! Honestly, I love weekends like that. What are you planning to do on Saturday?"


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    text = reply_for(body["messages"])
    if not body.get("stream"):
        return {"id": "x", "object": "chat.completion", "created": int(time.time()), "model": body["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}

    async def gen():
        for i in range(0, len(text), 6):
            chunk = {"id": "x", "object": "chat.completion.chunk", "created": int(time.time()), "model": body["model"],
                     "choices": [{"index": 0, "delta": {"content": text[i:i + 6]}, "finish_reason": None}]}
            yield f"data: {json.dumps(chunk)}\n\n"
            await asyncio.sleep(0.01)
        if (body.get("stream_options") or {}).get("include_usage"):
            final = {"id": "x", "object": "chat.completion.chunk", "created": int(time.time()), "model": body["model"],
                     "choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}}
            yield f"data: {json.dumps(final)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/v1/audio/transcriptions")
async def transcribe(req: Request):
    body = await req.body()
    if len(body) < 30000:  # short clip (< ~0.9 s): an unfinished thought, to exercise smart turn-taking
        return {"text": "So last weekend I went hiking and"}
    return {"text": "I am agree, I work in fintech and I'm building an app."}


@app.post("/v1/audio/speech")
async def speech(req: Request):
    await req.json()
    t = np.linspace(0, 0.3, 7200)
    return Response(float32_to_wav((0.1 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), 24000), media_type="audio/mpeg")


@app.post("/v1/embeddings")
async def emb(req: Request):
    body = await req.json()
    v = np.random.default_rng(abs(hash(body["input"])) % 2**32).random(8).tolist()
    return {"object": "list", "data": [{"object": "embedding", "index": 0, "embedding": v}], "model": body["model"]}
