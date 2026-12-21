"""FastAPI app: REST API for settings/sessions/memory + the /ws voice socket."""
from __future__ import annotations

import asyncio
import base64
import hmac
import ipaddress
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import numpy as np
import psutil
from fastapi import Body, FastAPI, HTTPException, WebSocket
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .config import PROFILES, background_llm_config, secrets, settings
from .db import Database
from .providers import embeddings, llm, mcp, stt, tts
from . import tools as tools_mod
from .system import idle_unloader, system_info
from .voice import VoiceConnection

logging.basicConfig(level=os.environ.get("EP_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("english-partner")

db = Database()
tools_mod.DB = db
active: set = set()
WEB_DIR = config.ROOT / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    days = int(settings.get()["memory"].get("transcript_retention_days", 30))
    n = db.purge_old_transcripts(days)
    if n:
        log.info("Purged %d old transcript turns", n)
    task = asyncio.create_task(idle_unloader(settings.get, active))
    log.info("English Partner ready. Secrets backend: %s", secrets.backend)
    warm = asyncio.create_task(tools_mod.all_tools(settings.get()))  # start stdio MCP servers in the background
    yield
    task.cancel()
    warm.cancel()
    mcp.stop_all()


app = FastAPI(title="English Partner", lifespan=lifespan)


class TokenGate:
    """Pure ASGI guard for /api and /ws. Caddy adds X-LPP-Token on every proxied request, so the browser flow is
    unchanged; anything else on the compose network is refused. Fails closed: with LPP_API_TOKEN unset the
    requests are refused too, unless LPP_DEV_NO_AUTH=1 is set explicitly. The static UI stays public."""

    def __init__(self, asgi_app):
        self.app = asgi_app

    @staticmethod
    def _status(scope) -> int:
        if not (config.API_TOKEN or config.DEV_NO_AUTH):
            return 503  # fail closed: no token configured
        if config.DEV_NO_AUTH:
            return 200
        got = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"x-lpp-token"), "")
        return 200 if hmac.compare_digest(got.encode(), config.API_TOKEN.encode()) else 401

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        guarded = scope["type"] in ("http", "websocket") and (
            path == "/api" or path.startswith("/api/") or path == "/ws" or path.startswith("/ws/"))
        code = self._status(scope) if guarded else 200
        if code != 200:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})  # refused before accept
                return
            detail = "LPP_API_TOKEN is not set (or set LPP_DEV_NO_AUTH=1 for local dev)" if code == 503 else "unauthorized"
            await JSONResponse({"detail": detail}, status_code=code)(scope, receive, send)
            return
        await self.app(scope, receive, send)


app.add_middleware(TokenGate)


def _check_url(url: str) -> None:
    """Endpoints set through the API: http(s) only; never link-local (cloud metadata); loopback only with
    LPP_ALLOW_LOOPBACK_URLS=1. Raises ValueError with a short reason."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("only http:// and https:// URLs are allowed")
    host = u.hostname.lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip is not None and ip.is_link_local:
        raise ValueError("link-local addresses are not allowed")
    if not config.ALLOW_LOOPBACK_URLS and (host == "localhost" or host.endswith(".localhost") or (ip is not None and ip.is_loopback)):
        raise ValueError("loopback addresses need LPP_ALLOW_LOOPBACK_URLS=1")


def _on_disk_urls() -> set:
    """URLs written to settings.json before this check existed (or by hand): they keep working, so saving the
    settings page does not start failing. Built-in defaults do not count as stored (see _guard_put)."""
    try:
        return _walk_urls(json.loads(config.SETTINGS_PATH.read_text("utf-8")), set())
    except (OSError, ValueError):
        return set()


def _walk_urls(node, out: set) -> set:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("base_url", "url") and isinstance(v, str):
                out.add(v)
            else:
                _walk_urls(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk_urls(v, out)
    return out


# ---------------------------------------------------------------- settings
@app.get("/api/settings")
def get_settings():
    return {
        "settings": settings.get(raw=True),
        "secrets": secrets.masked(),
        "secrets_backend": secrets.backend,
        "profiles": list(PROFILES),
        "defaults": config.DEFAULTS,
    }


def _guard_put(patch: dict, new_secrets: dict) -> None:
    """Refuse API changes that would start a new local command, feed one an env, or point an endpoint at
    link-local/loopback space. Values already stored (e.g. written to settings.json by hand) pass unchanged."""
    raw = settings.get(raw=True)
    old_mcp = {m["id"]: m for m in raw["tools"]["mcp_servers"]}
    stored_urls = _on_disk_urls() - _walk_urls(config.DEFAULTS, set())  # settings.update() also writes defaults
    if not config.ALLOW_STDIO_MCP_API:
        for m in (patch.get("tools") or {}).get("mcp_servers") or []:
            old = old_mcp.get(m["id"])
            if m["type"] == "stdio" and (not old or old.get("type") != "stdio" or old.get("command") != m["command"]):
                raise HTTPException(403, "stdio MCP commands cannot be set through the API; edit data/settings.json "
                                         "on disk (or set LPP_ALLOW_STDIO_MCP_API=1)")
        stdio_ids = {m["id"] for m in old_mcp.values() if m.get("type") == "stdio"}
        stdio_ids |= {m["id"] for m in (patch.get("tools") or {}).get("mcp_servers") or [] if m["type"] == "stdio"}
        for name, value in new_secrets.items():
            # The stdio env (KEY=VALUE lines) becomes the process environment: LD_PRELOAD and friends are code exec.
            if name.startswith("mcp_") and name[4:] in stdio_ids and (value or "").strip():
                raise HTTPException(403, "stdio MCP environment cannot be set through the API")
    for u in _walk_urls(patch, set()) - stored_urls - {""}:
        try:
            _check_url(u)
        except ValueError as e:
            raise HTTPException(400, f"{u[:80]!r}: {e}")


@app.put("/api/settings")
async def put_settings(body: dict = Body(...)):
    if body.get("settings"):
        before = {p["id"] for p in settings.get(raw=True)["providers"]}
        before_mcp = {m["id"] for m in settings.get(raw=True)["tools"]["mcp_servers"]}
        for m in (body["settings"].get("tools") or {}).get("mcp_servers") or []:
            m["id"] = "".join(c for c in str(m.get("id", "")).lower() if c.isalnum())[:32]
            m["type"] = "stdio" if m.get("type") == "stdio" else "http"
            m["url"] = str(m.get("url", "")).strip()
            m["command"] = str(m.get("command", "")).strip()
        for p in body["settings"].get("providers") or []:  # keep ids safe for env/keyring names
            p["id"] = "".join(c for c in str(p.get("id", "")).lower() if c.isalnum() or c == "_")[:32]
            p["base_url"] = str(p.get("base_url", "")).strip().rstrip("/")
        _guard_put(body["settings"], body.get("secrets") or {})
        settings.update(body["settings"])
        if "tools" in body["settings"]:
            asyncio.create_task(tools_mod.all_tools(settings.get(), fresh=True))  # warm up / start MCP servers
        if "mcp_servers" in (body["settings"].get("tools") or {}):
            gone_mcp = before_mcp - {m["id"] for m in settings.get(raw=True)["tools"]["mcp_servers"]}
            for mid in gone_mcp:
                secrets.set("mcp_" + mid, "")
        if "providers" in body["settings"]:
            gone = before - {p["id"] for p in settings.get(raw=True)["providers"]}
            for pid in gone:
                secrets.set(config.PROVIDER_PREFIX + pid, "")
    for name, value in (body.get("secrets") or {}).items():
        if value is None:
            continue
        secrets.set(name, value.strip())
    return get_settings()


@app.get("/api/providers/{pid}/models")
async def provider_models(pid: str):
    """Model ids a saved provider offers (GET {base_url}/models), for the model pickers."""
    p = next((p for p in settings.get(raw=True)["providers"] if p["id"] == pid), None)
    if not p:
        raise HTTPException(404, "unknown provider")
    try:
        r = await llm.client(p["base_url"], secrets.get(config.PROVIDER_PREFIX + pid)).models.list()
        return {"ok": True, "models": sorted(m.id for m in r.data)}
    except Exception as e:
        return {"ok": False, "models": [], "detail": str(e)[:200]}


@app.get("/api/tools")
async def list_tools(refresh: bool = False):
    """All tools the partner could use (built-in + MCP servers) with their on/off state."""
    s = settings.get()
    found, errors = await tools_mod.all_tools(s, fresh=refresh)
    on = s["tools"].get("enabled", {})
    return {"tools": [{"name": t.name, "description": t.description, "args": t.args, "source": t.source,
                       "enabled": bool(on.get(t.name))} for t in found], "errors": errors}


@app.post("/api/settings/profile/{name}")
def apply_profile(name: str):
    try:
        settings.apply_profile(name)
    except KeyError:
        raise HTTPException(404, "unknown profile")
    return get_settings()


@app.post("/api/settings/reset")
def reset_settings():
    settings.reset()
    return get_settings()


# ---------------------------------------------------------------- tests
TTS_SAMPLES = {"en": "Hi! This is how I sound.", "tr": "Merhaba! Sesim böyle.", "ar": "مرحبا! هكذا يبدو صوتي."}

@app.post("/api/test/{what}")
async def test_provider(what: str):
    s = settings.get()
    t0 = time.perf_counter()
    try:
        if what == "llm_chat":
            detail = await llm.ping(s["llm"]["chat"], secrets.get("llm_chat"))
        elif what == "llm_background":
            cfg, key = background_llm_config(s)
            detail = await llm.ping(cfg, secrets.get(key))
        elif what == "stt":
            # 1 s of a quiet tone: proves the endpoint/model works end-to-end.
            tone = (0.01 * np.sin(np.linspace(0, 2 * np.pi * 220, 16000))).astype(np.float32)
            detail = "ok: " + repr(await stt.transcribe(tone, s, secrets.get("stt")))
        elif what == "tts":
            sample = TTS_SAMPLES.get(s["conversation"]["language"], TTS_SAMPLES["en"])
            audio, mime = await tts.synthesize(sample, s, secrets.get("tts"))
            return {"ok": True, "ms": int((time.perf_counter() - t0) * 1000), "mime": mime,
                    "audio_b64": base64.b64encode(audio).decode()}
        elif what == "embeddings":
            s["embeddings"]["enabled"] = True
            v = await embeddings.embed("hello world", s, secrets.get("embeddings"))
            if v is None:
                raise RuntimeError("embedding request failed (see server log)")
            detail = f"dimension {len(v)}"
        else:
            raise HTTPException(404, "unknown test")
        return {"ok": True, "ms": int((time.perf_counter() - t0) * 1000), "detail": str(detail)[:200]}
    except HTTPException:
        raise
    except Exception as e:
        log.exception("provider test %s failed", what)
        extra = getattr(e, "body", None)
        return JSONResponse({"ok": False, "detail": f"{type(e).__name__}: {e}" + (f" | {extra}" if extra else "")[:400]})


@app.post("/api/models/preload")
async def preload():
    """Warm up local models in the background so the first reply is fast."""
    s = settings.get()

    async def warm():
        try:
            if s["stt"]["provider"] == "local_whisper":
                await asyncio.to_thread(stt.local_whisper.transcribe_sync, np.zeros(16000, np.float32),
                                        s["stt"]["local_whisper"], s["conversation"]["language"])
            if s["tts"]["provider"] == "kokoro":
                await asyncio.to_thread(tts.kokoro.synth_sync, "Hi.", s["tts"]["kokoro"])
            if s["tts"]["provider"] == "piper":
                await asyncio.to_thread(tts.piper.synth_sync, "Hi.", s["tts"]["piper"])
        except Exception:
            log.exception("preload failed")

    asyncio.create_task(warm())
    return {"ok": True}


@app.get("/api/voices")
async def voices(provider: str, lang: str = "en"):
    try:
        return await _voices(provider, lang)
    except Exception as e:
        log.warning("voice list failed: %s", e)
        return {"voices": [], "error": str(e)[:200]}


async def _voices(provider: str, lang: str):
    if provider == "kokoro":
        return {"voices": await asyncio.to_thread(tts.kokoro.voices)}
    if provider == "edge":
        return {"voices": [v["name"] for v in await tts.edge_voices(lang)]}
    if provider == "piper":
        return {"voices": await tts.piper_voices(lang)}
    return {"voices": []}


@app.get("/api/lang_support")
async def lang_support(lang: str = "en"):
    """What each STT/TTS provider offers for a practice language (for the Settings card)."""
    lang = lang.split("-")[0].lower()

    async def safe(coro):
        try:
            return await coro, None
        except Exception as e:
            log.warning("voice list failed: %s", e)
            return [], str(e)[:200]

    (piper_names, piper_err), (edge_list, edge_err) = await asyncio.gather(
        safe(tts.piper_voices(lang + "_")), safe(tts.edge_voices(lang + "-")))
    return {
        "lang": lang,
        "kokoro": {"ok": lang in tts.KOKORO_PREFIXES, "prefixes": tts.KOKORO_PREFIXES.get(lang, "")},
        "piper": {"voices": [{"name": n, "downloaded": tts.piper.downloaded(n)} for n in piper_names], "error": piper_err},
        "edge": {"voices": [v["name"] for v in edge_list], "error": edge_err},
    }


@app.post("/api/models/piper/{name}")
async def download_piper(name: str):
    """Fetch a Piper voice in the background; progress shows up in /api/system downloads."""
    if name not in await tts.piper_voices(""):
        raise HTTPException(404, "unknown voice")

    async def run():
        try:
            await asyncio.to_thread(tts.piper.download, name)
        except Exception:
            log.exception("piper download failed")
            tts.download_status.setdefault(name + ".onnx", {})["state"] = "error"

    asyncio.create_task(run())
    return {"ok": True}


_proc = psutil.Process()
psutil.cpu_percent(None)  # prime the counters: later calls measure since the previous call
_proc.cpu_percent(None)


@app.get("/api/stats")
def get_stats(totals: bool = False):
    """Cheap numbers for the Talk screen meters (polled every few seconds)."""
    vm = psutil.virtual_memory()
    return {
        **({"totals": db.totals()} if totals else {}),
        "cpu": psutil.cpu_percent(None),
        "app_cpu": round(_proc.cpu_percent(None) / (psutil.cpu_count() or 1), 1),
        "app_mb": _proc.memory_info().rss // 2**20,
        "ram_used_pct": vm.percent,
        "ram_free_mb": vm.available // 2**20,
    }


@app.get("/api/progress")
def get_progress():
    return db.progress()


@app.get("/api/system")
def get_system():
    return {**system_info(), "db": db.stats(), "downloads": tts.download_status, "active_sessions": len(active)}


# ---------------------------------------------------------------- sessions
@app.get("/api/sessions")
def list_sessions():
    return {"sessions": db.list_sessions()}


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    sess = db.get_session(sid)
    if not sess:
        raise HTTPException(404)
    return {"session": sess, "turns": db.get_turns(sid)}


@app.delete("/api/sessions/{sid}")
def delete_session(sid: str):
    db.delete_session(sid)
    return {"ok": True}


# ---------------------------------------------------------------- memory
KINDS = {"facts", "mistakes", "notes", "vocab"}


@app.get("/api/memory")
def get_memory():
    return db.list_memory()


@app.post("/api/memory/{kind}")
def add_memory(kind: str, body: dict = Body(...)):
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "text required")
    if kind == "facts":
        db.upsert_fact(text, "manual", None)
    elif kind == "notes":
        db.add_note(text, "manual", None)
    else:
        raise HTTPException(404)
    return {"ok": True}


@app.patch("/api/memory/{kind}/{item_id}")
def patch_memory(kind: str, item_id: int, body: dict = Body(...)):
    if kind not in KINDS:
        raise HTTPException(404)
    db.update_item(kind, item_id, body)
    return {"ok": True}


@app.delete("/api/memory/{kind}/{item_id}")
def delete_memory(kind: str, item_id: int):
    if kind not in KINDS:
        raise HTTPException(404)
    db.delete_item(kind, item_id)
    return {"ok": True}


@app.post("/api/memory/reset")
def reset_memory(body: dict = Body(...)):
    scope = body.get("scope")
    if scope not in {"transcripts", "facts", "mistakes", "notes", "vocab", "sessions", "all"}:
        raise HTTPException(400, "bad scope")
    db.reset(scope)
    return {"ok": True, "stats": db.stats()}


@app.get("/api/memory/export")
def export_memory():
    return JSONResponse(db.export(), headers={"Content-Disposition": "attachment; filename=english-partner-export.json"})


# ---------------------------------------------------------------- voice
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    await VoiceConnection(ws, db, settings.get, active).run()


app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


def run():
    import uvicorn

    if not (config.API_TOKEN or config.DEV_NO_AUTH):
        raise SystemExit("LPP_API_TOKEN is not set. Set it (Caddy injects the same value), or LPP_DEV_NO_AUTH=1 for local dev.")
    host = os.environ.get("EP_HOST", "127.0.0.1")
    port = int(os.environ.get("EP_PORT", "7860"))
    print(f"""
  ==================================================
    English Partner is running.
    Open in your browser:  http://{host}:{port}
    Close this window (or Ctrl+C) to stop.
  ==================================================
""")
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    run()
