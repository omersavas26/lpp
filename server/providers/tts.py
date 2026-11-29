"""Text-to-speech providers. Each returns (audio_bytes, mime_type) per sentence.

- kokoro: local Kokoro-82M via kokoro-onnx (CPU friendly; int8 model ~90 MB).
  Model files are downloaded on first use into data/models/kokoro.
- piper: local Piper voices via piper-tts (offline, many languages incl. Turkish).
  Voices are downloaded on first use into data/models/piper.
- edge: Microsoft Edge online voices via edge-tts (free, no key, many languages).
- openai_compatible: any /audio/speech endpoint (OpenAI, Kokoro-FastAPI, ...).
"""
from __future__ import annotations

import asyncio
import gc
import logging
import threading
import time
from pathlib import Path

import httpx
import numpy as np

from ..audio import float32_to_wav
from ..config import MODELS_DIR
from .llm import client

log = logging.getLogger(__name__)

KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = {"int8": "kokoro-v1.0.int8.onnx", "fp32": "kokoro-v1.0.onnx"}
KOKORO_VOICES = "voices-v1.0.bin"
# Kokoro voice prefix -> espeak language code
KOKORO_LANG = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi", "i": "it", "p": "pt-br", "j": "ja", "z": "cmn"}
# Practice-language code -> Kokoro voice prefixes (lets the UI say "supported" without loading the model).
KOKORO_PREFIXES = {"en": "ab", "es": "e", "fr": "f", "hi": "h", "it": "i", "pt": "p", "ja": "j", "zh": "z"}

download_status: dict[str, dict] = {}


def _download(url: str, dest: Path, attempts: int = 3) -> None:
    for i in range(attempts):
        try:
            return _download_once(url, dest)
        except httpx.TransportError:
            if i == attempts - 1:
                raise
            log.warning("download of %s failed, retrying", dest.name)
            time.sleep(1 + i)


def _download_once(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    st = download_status.setdefault(dest.name, {})
    st.update(done=0, total=0, state="downloading")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        st["total"] = int(r.headers.get("content-length", 0))
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
                st["done"] += len(chunk)
    tmp.replace(dest)
    st["state"] = "done"


class KokoroTTS:
    def __init__(self):
        self._engine = None
        self._variant = None
        self._lock = threading.Lock()
        self.last_used = 0.0

    def _ensure(self, variant: str):
        if self._engine is not None and self._variant == variant:
            return self._engine
        from kokoro_onnx import Kokoro  # heavy import, lazy

        self.unload()
        d = MODELS_DIR / "kokoro"
        model = d / KOKORO_FILES.get(variant, KOKORO_FILES["int8"])
        voices = d / KOKORO_VOICES
        for p in (model, voices):
            if not p.exists():
                log.info("Downloading %s ...", p.name)
                _download(KOKORO_URL + p.name, p)
        log.info("Loading Kokoro (%s)", variant)
        self._engine = Kokoro(str(model), str(voices))
        self._variant = variant
        return self._engine

    def synth_sync(self, text: str, cfg: dict, speed: float = 1.0) -> bytes:
        with self._lock:
            eng = self._ensure(cfg.get("variant", "int8"))
            voice = cfg.get("voice", "af_heart")
            lang = KOKORO_LANG.get(voice[:1], "en-us")
            samples, sr = eng.create(text, voice=voice, speed=speed, lang=lang)
            self.last_used = time.time()
            return float32_to_wav(samples, sr)

    def voices(self) -> list[str]:
        try:
            with self._lock:
                return sorted(self._ensure("int8" if self._variant is None else self._variant).get_voices())
        except Exception:
            log.exception("could not list kokoro voices")
            return []

    def unload(self):
        if self._engine is not None:
            log.info("Unloading Kokoro")
            self._engine = None
            self._variant = None
            gc.collect()

    @property
    def loaded(self) -> bool:
        return self._engine is not None


kokoro = KokoroTTS()

PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"


class PiperTTS:
    def __init__(self):
        self._voice = None
        self._name = None
        self._lock = threading.Lock()
        self.last_used = 0.0

    def _ensure(self, name: str):
        if self._voice is not None and self._name == name:
            return self._voice
        from piper import PiperVoice  # lazy: loads onnxruntime

        self.unload()
        self.download(name)
        log.info("Loading Piper voice %s", name)
        self._voice = PiperVoice.load(str(MODELS_DIR / "piper" / (name + ".onnx")))
        self._name = name
        return self._voice

    @staticmethod
    def downloaded(name: str) -> bool:
        return all((MODELS_DIR / "piper" / (name + ext)).exists() for ext in (".onnx", ".onnx.json"))

    @staticmethod
    def download(name: str) -> None:
        # e.g. tr_TR-dfki-medium -> tr/tr_TR/dfki/medium/tr_TR-dfki-medium.onnx
        locale, speaker, quality = name.split("-", 2)
        remote = f"{locale.split('_')[0]}/{locale}/{speaker}/{quality}/{name}"
        for ext in (".onnx", ".onnx.json"):
            p = MODELS_DIR / "piper" / (name + ext)
            if not p.exists():
                log.info("Downloading %s ...", p.name)
                _download(PIPER_URL + remote + ext, p)

    def synth_sync(self, text: str, cfg: dict, speed: float = 1.0) -> bytes:
        from piper.config import SynthesisConfig

        with self._lock:
            voice = self._ensure(cfg.get("voice", "tr_TR-dfki-medium"))
            syn = SynthesisConfig(length_scale=1.0 / speed)
            chunks = list(voice.synthesize(text, syn_config=syn))
            self.last_used = time.time()
        if not chunks:
            return float32_to_wav(np.zeros(1, np.float32), 22050)
        pcm = b"".join(c.audio_int16_bytes for c in chunks)
        return float32_to_wav(np.frombuffer(pcm, "<i2").astype(np.float32) / 32768, chunks[0].sample_rate)

    def unload(self):
        if self._voice is not None:
            log.info("Unloading Piper")
            self._voice = None
            self._name = None
            gc.collect()

    @property
    def loaded(self) -> bool:
        return self._voice is not None


piper = PiperTTS()
_piper_catalog: list[str] = []


async def piper_voices(lang: str = "") -> list[str]:
    """Voice names from the Piper catalogue (fetched once), filtered by language code."""
    for attempt in range(3):
        if _piper_catalog:
            break
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=20) as c:
                r = await c.get(PIPER_URL + "voices.json")
                r.raise_for_status()
                _piper_catalog.extend(sorted(r.json()))
        except httpx.TransportError:
            if attempt == 2:
                raise
    return [v for v in _piper_catalog if v.lower().startswith(lang.lower())]


async def _edge(text: str, cfg: dict, speed: float = 1.0) -> bytes:
    import edge_tts

    rate = f"{round((speed - 1) * 100):+d}%"
    comm = edge_tts.Communicate(text, voice=cfg.get("voice", "en-US-AvaMultilingualNeural"), rate=rate)
    out = bytearray()
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            out += chunk["data"]
    return bytes(out)


async def edge_voices(locale_prefix: str = "") -> list[dict]:
    import edge_tts

    vs = await edge_tts.list_voices()
    return [
        {"name": v["ShortName"], "locale": v["Locale"], "gender": v.get("Gender")}
        for v in vs
        if v["Locale"].lower().startswith(locale_prefix.lower())
    ]


async def synthesize(text: str, settings: dict, api_key: str) -> tuple[bytes, str]:
    tts = settings["tts"]
    p = tts["provider"]
    speed = min(2.0, max(0.5, float(tts.get("speed", 1.0))))
    if p == "kokoro":
        return await asyncio.to_thread(kokoro.synth_sync, text, tts["kokoro"], speed), "audio/wav"
    if p == "piper":
        return await asyncio.to_thread(piper.synth_sync, text, tts["piper"], speed), "audio/wav"
    if p == "edge":
        return await _edge(text, tts["edge"], speed), "audio/mpeg"
    cfg = tts["openai_compatible"]
    c = client(cfg["base_url"], api_key)
    resp = await c.audio.speech.create(model=cfg["model"], voice=cfg["voice"], input=text, response_format="mp3",
                                       speed=speed)
    return resp.content, "audio/mpeg"
