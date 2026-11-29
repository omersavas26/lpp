"""Background-noise removal for one utterance (16 kHz float32), on the server CPU with RNNoise.

RNNoise is a tiny recurrent net (a few % of one core, no GPU, ~0.1 MB of weights, lib bundled in `pyrnnoise`).
It also scores every 10 ms frame with a speech probability, which lets us drop utterances that are only noise."""
from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger(__name__)
SAMPLE_RATE = 16000


def clean(audio: np.ndarray) -> tuple[np.ndarray, float, int]:
    """(denoised audio, share of frames that sound like speech 0..1, number of speech frames).
    On any failure the input is returned unchanged and reported as speech, so a missing lib never mutes the app."""
    try:
        from pyrnnoise import RNNoise

        pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
        den = RNNoise(SAMPLE_RATE)
        probs, frames = [], []
        for p, frame in den.denoise_chunk(pcm, partial=True):
            probs.append(float(np.mean(p)))
            frames.append(np.asarray(frame).reshape(-1))
        if not frames:
            return audio, 1.0, len(audio) // 160
        out = np.concatenate(frames).astype(np.float32) / 32768.0
        voiced = int(sum(p > 0.5 for p in probs))
        return out, voiced / len(probs), voiced
    except Exception:
        log.exception("denoise failed; using the raw audio")
        return audio, 1.0, len(audio) // 160  # report "all speech" so a broken lib never mutes the app
