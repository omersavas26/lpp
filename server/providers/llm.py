"""OpenAI-compatible chat LLM (Groq, Ollama, OpenRouter, DashScope/Qwen, vLLM...)."""
from __future__ import annotations

import json
import logging
import re
from typing import AsyncIterator

from openai import AsyncOpenAI, BadRequestError

log = logging.getLogger(__name__)
_clients: dict[tuple[str, str], AsyncOpenAI] = {}
_no_stream_usage: set[str] = set()  # servers that reject stream_options


def _estimate(text: str) -> int:
    return max(1, len(text) // 4)  # ~4 characters per token


def add_usage(usage: dict | None, prompt: int, completion: int, estimated: bool) -> None:
    """Accumulate token counts into `usage` ({"in", "out", "estimated"})."""
    if usage is None:
        return
    usage["in"] = usage.get("in", 0) + int(prompt)
    usage["out"] = usage.get("out", 0) + int(completion)
    usage["estimated"] = usage.get("estimated", False) or estimated


def client(base_url: str, api_key: str) -> AsyncOpenAI:
    key = (base_url.rstrip("/"), api_key or "")
    if key not in _clients:
        # Local servers such as Ollama ignore the key but the SDK requires one.
        _clients[key] = AsyncOpenAI(base_url=key[0], api_key=api_key or "not-needed", timeout=60, max_retries=3)  # a fresh TCP connect to the LLM API fails now and then (anyio getpeername None); one retry was not enough
    return _clients[key]


async def stream_chat(cfg: dict, api_key: str, messages: list[dict], usage: dict | None = None) -> AsyncIterator[str]:
    c = client(cfg["base_url"], api_key)
    kwargs = dict(model=cfg["model"], messages=messages, temperature=cfg.get("temperature", 0.8),
                  max_tokens=cfg.get("max_tokens", 220), stream=True)
    want_usage = cfg["base_url"] not in _no_stream_usage
    try:
        stream = await c.chat.completions.create(**kwargs, **({"stream_options": {"include_usage": True}} if want_usage else {}))
    except BadRequestError:
        if not want_usage:
            raise
        _no_stream_usage.add(cfg["base_url"])
        want_usage = False
        stream = await c.chat.completions.create(**kwargs)
    in_think = False
    got_usage = False
    produced = 0
    try:
        async for chunk in stream:
            if getattr(chunk, "usage", None):
                add_usage(usage, chunk.usage.prompt_tokens or 0, chunk.usage.completion_tokens or 0, False)
                got_usage = True
            if not chunk.choices:
                continue
            raw = chunk.choices[0].delta.content or ""
            produced += len(raw)
            text, in_think = _strip_think(raw, in_think)
            if text:
                yield text
    finally:
        if not got_usage:  # server sent no usage (or the reply was cut off): estimate
            add_usage(usage, _estimate(" ".join(str(m.get("content", "")) for m in messages)),
                      max(1, produced // 4) if produced else 0, True)


def _strip_think(delta: str, in_think: bool) -> tuple[str, bool]:
    """Hide <think>...</think> blocks from reasoning models (Qwen3, DeepSeek-R1...).
    Returns the visible text and whether we are still inside a think block."""
    out = []
    i = 0
    while i < len(delta):
        if not in_think:
            j = delta.find("<think>", i)
            if j == -1:
                out.append(delta[i:])
                break
            out.append(delta[i:j])
            in_think, i = True, j + len("<think>")
        else:
            j = delta.find("</think>", i)
            if j == -1:
                break
            in_think, i = False, j + len("</think>")
    return "".join(out), in_think


async def complete(cfg: dict, api_key: str, messages: list[dict], max_tokens: int = 900,
                   usage: dict | None = None) -> str:
    c = client(cfg["base_url"], api_key)
    resp = await c.chat.completions.create(
        model=cfg["model"],
        messages=messages,
        temperature=cfg.get("temperature", 0.2),
        max_tokens=max_tokens,
    )
    text = resp.choices[0].message.content or ""
    if not text.strip() and max_tokens < 4000:
        # Reasoning models can spend the whole token budget on thinking and return empty content: give them more room.
        log.warning("empty reply (finish_reason=%s); retrying with a bigger token budget", resp.choices[0].finish_reason)
        return await complete(cfg, api_key, messages, min(max_tokens * 4, 4000), usage)
    if resp.usage:
        add_usage(usage, resp.usage.prompt_tokens or 0, resp.usage.completion_tokens or 0, False)
    else:
        add_usage(usage, _estimate(" ".join(str(m.get("content", "")) for m in messages)), _estimate(text), True)
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def parse_json(text: str) -> dict:
    """Tolerant JSON extraction: handles ```json fences and chatter around the object."""
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


async def complete_json(cfg: dict, api_key: str, messages: list[dict], max_tokens: int = 900,
                        usage: dict | None = None) -> dict:
    raw = await complete(cfg, api_key, messages, max_tokens, usage)
    try:
        return parse_json(raw)
    except Exception:
        log.warning("Model did not return valid JSON, retrying once")
        raw = await complete(
            cfg,
            api_key,
            messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": "Return ONLY valid JSON."}],
            max_tokens,
            usage,
        )
        return parse_json(raw)


async def ping(cfg: dict, api_key: str) -> str:
    return await complete(cfg, api_key, [{"role": "user", "content": "Say 'ok'."}], max_tokens=10)
