"""Hardware info and idle unloading of local models (keeps RAM low)."""
from __future__ import annotations

import asyncio
import logging
import platform
import time

import psutil

from .providers.stt import cuda_available, local_whisper
from .providers.tts import kokoro, piper

log = logging.getLogger(__name__)


def system_info() -> dict:
    vm = psutil.virtual_memory()
    proc = psutil.Process()
    return {
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "cpu_count": psutil.cpu_count(logical=True),
        "cuda": cuda_available(),
        "ram_total_mb": vm.total // 2**20,
        "ram_available_mb": vm.available // 2**20,
        "app_rss_mb": proc.memory_info().rss // 2**20,
        "whisper_loaded": local_whisper.loaded,
        "kokoro_loaded": kokoro.loaded,
        "piper_loaded": piper.loaded,
        "local_stt_installed": _installed("faster_whisper"),
        "local_tts_installed": _installed("kokoro_onnx"),
        "piper_installed": _installed("piper"),
    }


def _installed(mod: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(mod) is not None


async def idle_unloader(settings_getter, active_connections: set):
    while True:
        await asyncio.sleep(60)
        try:
            minutes = float(settings_getter()["resources"].get("unload_after_minutes", 10))
            if minutes <= 0 or active_connections:
                continue
            now = time.time()
            if local_whisper.loaded and now - local_whisper.last_used > minutes * 60:
                local_whisper.unload()
            for model in (kokoro, piper):
                if model.loaded and now - model.last_used > minutes * 60:
                    model.unload()
        except Exception:
            log.exception("idle unloader error")
