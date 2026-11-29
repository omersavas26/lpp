"""Speech-to-text providers.

- local_whisper: faster-whisper on CPU or CUDA, loaded lazily, unloaded when idle.
- openai_compatible: any /audio/transcriptions endpoint (Groq, OpenAI, local
  whisper servers such as speaches / faster-whisper-server).
"""
from __future__ import annotations

import asyncio
import gc
import logging
import threading
import time

import numpy as np

from ..audio import float32_to_wav
from ..config import MODELS_DIR
from .llm import client

log = logging.getLogger(__name__)
SAMPLE_RATE = 16000


def cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


class LocalWhisper:
    def __init__(self):
        self._model = None
        self._key: tuple | None = None
        self._lock = threading.Lock()
        self.last_used = 0.0

    def _ensure(self, cfg: dict):
        device = cfg.get("device", "auto")
        if device == "auto":
            device = "cuda" if cuda_available() else "cpu"
        compute = cfg.get("compute_type", "auto")
        if compute == "auto":
            compute = "float16" if device == "cuda" else "int8"
        key = (cfg["model"], device, compute)
        if self._model is None or self._key != key:
            from faster_whisper import WhisperModel  # imported lazily: heavy

            self.unload()
            log.info("Loading faster-whisper %s on %s (%s)", *key)
            self._model = WhisperModel(
                cfg["model"],
                device=device,
                compute_type=compute,
                download_root=str(MODELS_DIR / "whisper"),
                cpu_threads=0,
            )
            self._key = key
        return self._model

    def transcribe_sync(self, audio: np.ndarray, cfg: dict, language: str) -> str:
        with self._lock:
            model = self._ensure(cfg)
            self.last_used = time.time()
            lang = None if cfg["model"].endswith(".en") else (language or None)
            segments, _ = model.transcribe(
                audio,
                language=lang,
                beam_size=1,
                vad_filter=False,
                condition_on_previous_text=False,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
            self.last_used = time.time()
            return text

    def unload(self):
        if self._model is not None:
            log.info("Unloading whisper model")
            self._model = None
            self._key = None
            gc.collect()

    @property
    def loaded(self) -> bool:
        return self._model is not None


local_whisper = LocalWhisper()


async def transcribe(audio: np.ndarray, settings: dict, api_key: str) -> str:
    stt = settings["stt"]
    language = settings["conversation"].get("language", "en")
    if len(audio) < SAMPLE_RATE * 0.25:
        return ""
    if stt["provider"] == "local_whisper":
        return await asyncio.to_thread(local_whisper.transcribe_sync, audio, stt["local_whisper"], language)
    cfg = stt["openai_compatible"]
    wav = float32_to_wav(audio, SAMPLE_RATE)
    c = client(cfg["base_url"], api_key)
    kwargs = {"model": cfg["model"], "file": ("speech.wav", wav, "audio/wav")}
    if language:
        kwargs["language"] = language
    resp = await c.audio.transcriptions.create(**kwargs)
    return (getattr(resp, "text", None) or str(resp)).strip()
