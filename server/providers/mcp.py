"""Minimal MCP client: list a server's tools and call them.

Two transports, picked by target["type"]:
  http  - Streamable HTTP (remote servers): POST JSON-RPC, reply is JSON or an SSE stream.
  stdio - a local command (npx / uvx / python ...) started INSIDE this container; newline-delimited JSON-RPC on its
          stdin/stdout. The process is started on first use and kept running.
target = {"type", "url", "headers"} or {"type": "stdio", "command", "args": [...], "env": {...}}"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import os

import httpx

log = logging.getLogger(__name__)
PROTOCOL = "2025-03-26"
INIT_PARAMS = {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "lpp", "version": "1"}}


# ------------------------------------------------------------------ HTTP
_sessions: dict[str, str] = {}  # url -> Mcp-Session-Id ("" when the server is stateless)


async def _post(c: httpx.AsyncClient, url: str, headers: dict, payload: dict, sid: str | None) -> httpx.Response:
    h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", **headers}
    if sid:
        h["Mcp-Session-Id"] = sid
    r = await c.post(url, json=payload, headers=h)
    r.raise_for_status()
    return r


def _result(r: httpx.Response, rid: int) -> dict | None:
    if "text/event-stream" in r.headers.get("content-type", ""):
        for line in r.text.splitlines():
            if line.startswith("data:"):
                try:
                    d = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if d.get("id") == rid:
                    return d
        return None
    return r.json() if r.content else None


async def _http_session(c: httpx.AsyncClient, url: str, headers: dict) -> str:
    if url not in _sessions:
        r = await _post(c, url, headers, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INIT_PARAMS}, None)
        sid = r.headers.get("mcp-session-id", "")
        await _post(c, url, headers, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
        _sessions[url] = sid
    return _sessions[url]


async def _http_rpc(t: dict, method: str, params: dict) -> dict:
    url, headers = t["url"], t.get("headers") or {}
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as c:
        for attempt in (0, 1):
            try:
                sid = await _http_session(c, url, headers)
                d = _result(await _post(c, url, headers, {"jsonrpc": "2.0", "id": 2, "method": method, "params": params}, sid), 2)
            except httpx.HTTPStatusError:
                _sessions.pop(url, None)  # session expired: start a new one once
                if attempt:
                    raise
                continue
            if d and "error" in d:
                raise RuntimeError(str(d["error"].get("message", "MCP error")))
            return (d or {}).get("result", {})
    return {}


# ------------------------------------------------------------------ stdio
class StdioServer:
    def __init__(self, command: str, args: list[str], env: dict[str, str]):
        self.command, self.args, self.env = command, args, env
        self.proc: asyncio.subprocess.Process | None = None
        self.lock = asyncio.Lock()
        self.next_id = 10
        self.stderr: collections.deque[str] = collections.deque(maxlen=8)

    async def _drain_stderr(self, proc):
        async for line in proc.stderr:
            self.stderr.append(line.decode(errors="replace").rstrip())

    async def _send(self, msg: dict):
        self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        await self.proc.stdin.drain()

    async def _read(self, rid: int) -> dict:
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                raise RuntimeError("MCP process exited. " + " | ".join(self.stderr)[-300:])
            try:
                d = json.loads(line)
            except ValueError:
                continue  # stray log line on stdout
            if d.get("id") == rid:
                return d

    async def _start(self):
        try:
            self.proc = await asyncio.create_subprocess_exec(
                self.command, *self.args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env={**os.environ, **self.env}, limit=4 * 1024 * 1024)
        except FileNotFoundError:
            raise RuntimeError(f"command not found: {self.command} (not installed in this container)") from None
        asyncio.create_task(self._drain_stderr(self.proc))
        await self._send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INIT_PARAMS})
        await asyncio.wait_for(self._read(1), timeout=90)  # npx may download the package first
        await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    async def request(self, method: str, params: dict, timeout: float = 30) -> dict:
        async with self.lock:
            if self.proc is None or self.proc.returncode is not None:
                await self._start()
            self.next_id += 1
            rid = self.next_id
            try:
                await self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
                d = await asyncio.wait_for(self._read(rid), timeout=timeout)
            except Exception:
                if self.proc and self.proc.returncode is None:
                    self.proc.kill()  # unknown state: next call starts a fresh process
                self.proc = None
                raise
        if "error" in d:
            raise RuntimeError(str(d["error"].get("message", "MCP error")))
        return d.get("result", {})


_stdio: dict[tuple, StdioServer] = {}


async def _stdio_rpc(t: dict, method: str, params: dict) -> dict:
    key = (t["command"], tuple(t.get("args") or []), tuple(sorted((t.get("env") or {}).items())))
    srv = _stdio.get(key) or _stdio.setdefault(key, StdioServer(t["command"], list(t.get("args") or []), dict(t.get("env") or {})))
    return await srv.request(method, params)


def stop_all() -> None:
    for srv in _stdio.values():
        if srv.proc and srv.proc.returncode is None:
            srv.proc.kill()


# ------------------------------------------------------------------ public API
async def rpc(target: dict, method: str, params: dict) -> dict:
    return await (_stdio_rpc if target.get("type") == "stdio" else _http_rpc)(target, method, params)


async def list_tools(target: dict) -> list[dict]:
    return (await rpc(target, "tools/list", {})).get("tools", [])


async def call_tool(target: dict, name: str, args: dict) -> str:
    res = await rpc(target, "tools/call", {"name": name, "arguments": args})
    text = "\n".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
    return ("ERROR: " + text) if res.get("isError") else text
