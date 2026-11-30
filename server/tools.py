"""Generic tools the voice partner can use mid-conversation.

A tool = name + description + argument hints + an async function. Built-in tools live here; more come from MCP servers
(Settings -> Tools). The model asks for a tool by ending a reply with `[[TOOL: name {"arg": "value"}]]` (works with any
OpenAI-compatible model, no native function-calling needed); voice.py speaks what came before the marker, runs the
tool, hands the result back and lets the model answer."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shlex
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from .config import PROVIDER_PREFIX, secrets  # noqa: F401  (PROVIDER_PREFIX re-exported for symmetry)
from .providers import mcp, search

log = logging.getLogger(__name__)
MAX_RESULT = 1500
CALL = re.compile(r"\[\[\s*TOOL\s*:\s*([\w.\-]+)\s*(.*?)\s*(?:\]\]|$)", re.S | re.I)


@dataclass
class Tool:
    name: str
    description: str
    args: dict[str, str]  # argument name -> short hint
    run: Callable[[dict, dict], Awaitable[str]]  # (args, settings) -> text for the model
    source: str = "builtin"


async def _web_search(args: dict, s: dict) -> str:
    hits = await search.web_search(str(args.get("query", "")).strip(), s["conversation"]["language"])
    return "\n".join(f"- {h['title']}: {h['content']}" for h in hits)


DB = None  # set by main.py: the app's Database, for the history tool


async def _recall_history(args: dict, s: dict) -> str:
    if DB is None:
        return "ERROR: history is not available"
    try:
        days = float(args["days"]) if args.get("days") not in (None, "") else None
    except (TypeError, ValueError):
        days = None
    return await asyncio.to_thread(DB.recall, str(args.get("query", "")).strip(), days)


BUILTIN = [
    Tool("recall_history", "Look through our PAST conversations and what you remember about the learner: what we talked about, "
         "what they said on a given day, what they told you before. Leave query empty for a digest of the latest sessions.",
         {"query": "keywords to look for (optional)", "days": "only the last N days (optional)"}, _recall_history),
    Tool("web_search", "Look up current information on the web: news headlines, recent events, scores, weather, facts.",
         {"query": "concise search query"}, _web_search),
]

_mcp_cache: dict[str, tuple[float, list[Tool]]] = {}
_mcp_failed: dict[str, float] = {}  # server key -> when it last failed (skip it for a minute in the voice loop)


def server_key(server: dict) -> str:
    return server.get("command") if server.get("type") == "stdio" else server.get("url", "")


def mcp_target(server: dict) -> dict:
    """How to reach a configured MCP server. The secret "mcp_<id>" is the bearer token (http) or KEY=VALUE lines (stdio env)."""
    secret = secrets.get("mcp_" + server["id"])
    if server.get("type") == "stdio":
        parts = shlex.split(server.get("command", ""))
        env = dict(ln.split("=", 1) for ln in secret.splitlines() if "=" in ln)
        return {"type": "stdio", "command": parts[0] if parts else "", "args": parts[1:], "env": {k.strip(): v.strip() for k, v in env.items()}}
    return {"type": "http", "url": server["url"], "headers": {"Authorization": f"Bearer {secret}"} if secret else {}}


async def _mcp_tools(server: dict) -> list[Tool]:
    key = server_key(server)
    hit = _mcp_cache.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    target = mcp_target(server)
    out = []
    for t in await mcp.list_tools(target):
        props = (t.get("inputSchema") or {}).get("properties") or {}
        out.append(Tool(
            name=f"{server['id']}.{t['name']}", description=(t.get("description") or t["name"]).strip()[:300],
            args={k: str(v.get("description") or v.get("type") or "")[:80] for k, v in props.items()},
            run=(lambda a, s, _n=t["name"], _t=target: mcp.call_tool(_t, _n, a)),
            source=f"mcp:{server['name']}"))
    _mcp_cache[key] = (time.time(), out)
    return out


async def all_tools(s: dict, fresh: bool = False, fast: bool = False) -> tuple[list[Tool], dict[str, str]]:
    """Every known tool (built-in + MCP) and {server name: error} for servers that did not answer.
    fast=True (the voice loop): a server that failed in the last minute is skipped and a slow one gets 4 s."""
    if fresh:
        _mcp_cache.clear()
        _mcp_failed.clear()
    tools, errors = list(BUILTIN), {}
    servers = [x for x in s["tools"].get("mcp_servers", []) if server_key(x)]
    if fast:
        servers = [x for x in servers if time.time() - _mcp_failed.get(server_key(x), 0) > 60]

    async def one(x):
        return await (asyncio.wait_for(_mcp_tools(x), 4) if fast else _mcp_tools(x))

    res = await asyncio.gather(*[one(x) for x in servers], return_exceptions=True)
    for srv, r in zip(servers, res):
        if isinstance(r, BaseException):
            _mcp_failed[server_key(srv)] = time.time()
            errors[srv["name"]] = (f"{type(r).__name__}: {r}" if str(r) else type(r).__name__)[:200]
            log.warning("MCP server %s failed: %s", srv["name"], r)
        else:
            tools += r
    return tools, errors


async def enabled_tools(s: dict) -> list[Tool]:
    on = s["tools"].get("enabled", {})
    return [t for t in (await all_tools(s, fast=True))[0] if on.get(t.name)]


def parse_call(marker: str) -> tuple[str, dict] | None:
    m = CALL.search(marker or "")
    if not m:
        return None
    name, raw = m.group(1), m.group(2).strip()
    args: dict = {}
    if raw:
        try:
            args = json.loads(raw)
        except ValueError:
            args = {"_raw": raw}  # model wrote plain text instead of JSON
    return name, args if isinstance(args, dict) else {"_raw": str(args)}


async def run(tools: dict[str, Tool], name: str, args: dict, s: dict) -> str:
    tool = tools.get(name)
    if not tool:
        return f"ERROR: unknown tool {name}"
    if "_raw" in args and tool.args:
        args = {next(iter(tool.args)): args["_raw"]}
    try:
        out = await asyncio.wait_for(tool.run(args, s), timeout=20)
    except Exception as e:
        log.exception("tool %s failed", name)
        return f"ERROR: {type(e).__name__}: {e}"[:300]
    return (out or "").strip()[:MAX_RESULT]
