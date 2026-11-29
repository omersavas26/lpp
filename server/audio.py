"""Small audio helpers (no heavy deps beyond numpy)."""
from __future__ import annotations

import io
import wave

import numpy as np


def float32_to_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    samples = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    pcm = (samples * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def bytes_to_float32(data: bytes) -> np.ndarray:
    """The browser sends raw little-endian float32 PCM at 16 kHz."""
    return np.frombuffer(data, dtype="<f4").copy()
