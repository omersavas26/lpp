"""Settings and secrets.

Settings live in data/settings.json (plain JSON, safe to inspect/edit).
API keys never go into settings.json: they are stored in the OS keyring
(Windows Credential Manager, macOS Keychain, Secret Service on Linux) and fall
back to data/secrets.json only when no keyring backend is available.
Environment variables (EP_<NAME>_API_KEY) override both.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("EP_DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR = DATA_DIR / "models"
SETTINGS_PATH = DATA_DIR / "settings.json"
SECRETS_FALLBACK = DATA_DIR / "secrets.json"
KEYRING_SERVICE = "english-partner"

# Access control (see server/main.py TokenGate). LPP_API_TOKEN is required; LPP_DEV_NO_AUTH=1 is the explicit
# local-development escape hatch (no token needed). Caddy injects the token; the browser never sees it.
API_TOKEN = os.environ.get("LPP_API_TOKEN", "")
DEV_NO_AUTH = os.environ.get("LPP_DEV_NO_AUTH") == "1"
# Stdio MCP servers run local commands: creating/changing them through the API is off unless this is set.
# Edit data/settings.json on disk instead (that is the intended way to add one).
ALLOW_STDIO_MCP_API = os.environ.get("LPP_ALLOW_STDIO_MCP_API") == "1"
# Loopback URLs (localhost, 127.x, ::1) are refused for API-set endpoints unless this is set.
ALLOW_LOOPBACK_URLS = os.environ.get("LPP_ALLOW_LOOPBACK_URLS") == "1"

# Names of the secrets the app knows about (one API key per provider slot).
SECRET_NAMES = ("llm_chat", "llm_background", "stt", "tts", "embeddings")

# Where each key slot keeps its connection settings. A slot with "provider_id" set takes its base URL and
# API key from the provider registry (settings["providers"]) instead of its own fields.
SLOT_PATHS = {
    "llm_chat": ("llm", "chat"),
    "llm_background": ("llm", "background"),
    "stt": ("stt", "openai_compatible"),
    "tts": ("tts", "openai_compatible"),
    "embeddings": ("embeddings",),
}
PROVIDER_PREFIX = "prov_"
DYNAMIC_PREFIXES = (PROVIDER_PREFIX, "mcp_")

DEFAULTS: dict[str, Any] = {
    # Saved OpenAI-compatible endpoints: [{"id": "openai", "name": "OpenAI", "base_url": "https://api.openai.com/v1"}].
    # Their API keys live in Secrets under "prov_<id>".
    "providers": [],
    "llm": {
        # Any OpenAI-compatible /chat/completions endpoint: Groq, Ollama,
        # OpenRouter, DashScope (Qwen), DeepSeek, vLLM, LM Studio...
        "chat": {
            "provider_id": "",
            "base_url": "http://localhost:11434/v1",
            "model": "qwen2.5:7b",
            "temperature": 0.8,
            "max_tokens": 220,
        },
        # Background agents (planner / extractor / summarizer).
        "background": {
            "same_as_chat": True,
            "provider_id": "",
            "base_url": "",
            "model": "",
            "temperature": 0.2,
        },
    },
    "stt": {
        "provider": "local_whisper",  # local_whisper | openai_compatible
        "local_whisper": {
            "model": "base.en",  # tiny.en, base.en, small.en, base, small, large-v3-turbo ...
            "device": "auto",  # auto | cpu | cuda
            "compute_type": "auto",  # auto | int8 | float16 | int8_float16
        },
        "openai_compatible": {
            "provider_id": "",
            "base_url": "https://api.groq.com/openai/v1",
            "model": "whisper-large-v3-turbo",
        },
    },
    "tts": {
        "provider": "kokoro",  # kokoro | piper | edge | openai_compatible
        "speed": 0.9,  # speaking speed for every provider: 0.6 (slow) .. 1.3 (fast)
        "kokoro": {
            "voice": "af_heart",
            "variant": "int8",  # int8 (~90 MB, CPU friendly) | fp32 (~310 MB)
        },
        # Offline voices for languages Kokoro lacks (e.g. Turkish). Names from the Piper catalogue.
        "piper": {"voice": "tr_TR-dfki-medium"},
        "edge": {"voice": "en-US-AvaMultilingualNeural"},
        "openai_compatible": {
            "provider_id": "",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini-tts",
            "voice": "alloy",
        },
    },
    "embeddings": {
        # Optional. When disabled, memory search uses SQLite full-text search.
        "enabled": False,
        "provider_id": "",
        "base_url": "https://api.openai.com/v1",
        "model": "text-embedding-3-small",
    },
    "conversation": {
        "language": "en",  # language you practise; drives prompt + STT language
        "native_language": "Turkish",  # optional: empty = explanations in simple practice language
        "level": "B1",
        "partner_name": "Alex",
        "persona": "a friendly, curious software engineer who loves travel, physics and good coffee",
        "correction_mode": "recast",  # recast | end_of_session | immediate
        "history_turns": 20,
        # Wait a little longer when what you said sounds unfinished ("...and", "because", trailing comma).
        "smart_turn": True,
        "turn_wait_ms": 1500,
    },
    # Tools the partner may call mid-conversation (see server/tools.py). "enabled" maps tool name -> on/off;
    # MCP servers: [{"id", "name", "url"}] (bearer token, if any, is the secret "mcp_<id>").
    "tools": {"enabled": {"web_search": False, "recall_history": True}, "mcp_servers": []},
    "audio": {
        # Background-noise filter (RNNoise on the server CPU): off | gate (drop clips that are only noise) |
        # clean (gate + send denoised audio to STT). min_voiced_ms = least speech a clip needs to count.
        "noise_filter": "gate",
        "min_voiced_ms": 150,
    },
    "memory": {
        "transcript_retention_days": 30,
        "extract_every_turns": 8,
        "enabled": True,
    },
    "resources": {
        "unload_after_minutes": 10,
        "low_ram_warning_mb": 1500,
        # Below the warning level, run the session with the Light profile (cloud STT + Edge TTS)
        # if a cloud STT key is set. Settings on disk are not changed.
        "auto_light_on_low_ram": True,
    },
}

PROFILES: dict[str, dict[str, Any]] = {
    # One click presets in the UI. They only touch STT/TTS, never the LLM.
    "light": {
        "stt": {"provider": "openai_compatible"},
        "tts": {"provider": "edge"},
    },
    "balanced": {
        "stt": {"provider": "local_whisper", "local_whisper": {"model": "base.en", "device": "cpu"}},
        "tts": {"provider": "kokoro", "kokoro": {"variant": "int8"}},
    },
    "full_local_gpu": {
        "stt": {"provider": "local_whisper", "local_whisper": {"model": "large-v3-turbo", "device": "cuda"}},
        "tts": {"provider": "kokoro", "kokoro": {"variant": "fp32"}},
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def slot_cfg(data: dict, slot: str) -> dict:
    c = data
    for k in SLOT_PATHS[slot]:
        c = c[k]
    return c


def provider_for(data: dict, slot: str) -> dict | None:
    pid = slot_cfg(data, slot).get("provider_id")
    return next((p for p in data.get("providers", []) if pid and p.get("id") == pid), None)


def resolve_providers(data: dict) -> dict:
    for slot in SLOT_PATHS:
        p = provider_for(data, slot)
        if p:
            slot_cfg(data, slot)["base_url"] = p.get("base_url", "")
    return data


class SettingsStore:
    """Thread-safe JSON settings with change listeners."""

    def __init__(self, path: Path = SETTINGS_PATH):
        self.path = path
        self._lock = threading.Lock()
        self._listeners: list = []
        self._data = self._load()

    def _load(self) -> dict:
        if self.path.exists():
            try:
                return deep_merge(DEFAULTS, json.loads(self.path.read_text("utf-8")))
            except Exception:  # corrupt file: keep a backup and start fresh
                log.exception("settings.json unreadable, using defaults")
                self.path.rename(self.path.with_suffix(".broken.json"))
        return copy.deepcopy(DEFAULTS)

    def get(self, raw: bool = False) -> dict:
        """Settings with provider-linked slots resolved (base_url filled in); raw=True is what is on disk."""
        with self._lock:
            data = copy.deepcopy(self._data)
        return data if raw else resolve_providers(data)

    def update(self, patch: dict) -> dict:
        with self._lock:
            self._data = deep_merge(self._data, patch)
            self.path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), "utf-8")
            data = resolve_providers(copy.deepcopy(self._data))
        for fn in self._listeners:
            try:
                fn(data)
            except Exception:
                log.exception("settings listener failed")
        return data

    def reset(self) -> dict:
        with self._lock:
            self._data = copy.deepcopy(DEFAULTS)
        return self.update({})

    def apply_profile(self, name: str) -> dict:
        if name not in PROFILES:
            raise KeyError(name)
        return self.update(PROFILES[name])

    def on_change(self, fn) -> None:
        self._listeners.append(fn)


def _write_fallback(data: dict) -> None:
    """Write data/secrets.json readable by the owner only (0600), also when the file already existed."""
    SECRETS_FALLBACK.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(SECRETS_FALLBACK, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    try:
        os.chmod(SECRETS_FALLBACK, 0o600)
    except OSError:
        pass  # e.g. Windows: POSIX modes do not apply


class Secrets:
    """API keys: env var > OS keyring > data/secrets.json fallback."""

    def __init__(self):
        self._keyring = None
        try:
            import keyring
            from keyring.backends import fail

            if os.environ.get("EP_NO_KEYRING") != "1":
                kr = keyring.get_keyring()
                if not isinstance(kr, fail.Keyring) and self._probe(keyring):
                    self._keyring = keyring
        except Exception:
            self._keyring = None
        if self._keyring is None:
            log.warning("No OS keyring available; API keys go to %s", SECRETS_FALLBACK)

    @staticmethod
    def _probe(keyring) -> bool:
        try:
            keyring.get_password(KEYRING_SERVICE, "__probe__")
            return True
        except Exception:
            return False

    def _file(self) -> dict:
        if SECRETS_FALLBACK.exists():
            return json.loads(SECRETS_FALLBACK.read_text("utf-8"))
        return {}

    def get(self, name: str) -> str:
        if name in SLOT_PATHS:  # slot linked to a saved provider: that provider's key, nothing else
            p = provider_for(settings.get(raw=True), name)
            if p:
                name = PROVIDER_PREFIX + p["id"]
        env = os.environ.get(f"EP_{name.upper()}_API_KEY")
        if env:
            return env
        if self._keyring is not None:
            try:
                v = self._keyring.get_password(KEYRING_SERVICE, name)
                if v:
                    return v
            except Exception:
                log.exception("keyring read failed")
        return self._file().get(name, "")

    def set(self, name: str, value: str) -> None:
        if name not in SECRET_NAMES and not name.startswith(DYNAMIC_PREFIXES):
            raise KeyError(name)
        if self._keyring is not None:
            try:
                if value:
                    self._keyring.set_password(KEYRING_SERVICE, name, value)
                else:
                    try:
                        self._keyring.delete_password(KEYRING_SERVICE, name)
                    except Exception:
                        pass
                return
            except Exception:
                log.exception("keyring write failed, using file fallback")
        data = self._file()
        if value:
            data[name] = value
        else:
            data.pop(name, None)
        _write_fallback(data)

    def masked(self) -> dict[str, dict]:
        out = {}
        raw = settings.get(raw=True)
        names = (list(SECRET_NAMES) + [PROVIDER_PREFIX + p["id"] for p in raw["providers"]]
                 + ["mcp_" + m["id"] for m in raw["tools"]["mcp_servers"]])
        for n in names:
            v = self.get(n)
            out[n] = {"set": bool(v), "hint": "…" if v else ""}  # no part of the secret leaves the server
        return out

    @property
    def backend(self) -> str:
        return "keyring" if self._keyring is not None else "file"


settings = SettingsStore()
secrets = Secrets()


def background_llm_config(s: dict) -> tuple[dict, str]:
    """Return (config, secret_name) for the background agents' LLM."""
    bg = s["llm"]["background"]
    if bg.get("same_as_chat") or not bg.get("base_url") or not bg.get("model"):
        cfg = dict(s["llm"]["chat"])
        cfg["temperature"] = bg.get("temperature", 0.2)
        return cfg, "llm_chat"
    return bg, "llm_background"
