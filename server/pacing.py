"""TTS pacing: cut what is spoken into chunks sized so the next chunk is ready before the previous one finishes playing.

Speech synthesis often runs at 0.5-1x real time (CPU Kokoro ~0.6x, cloud models can be slower). Sending one sentence at
a time then leaves a silence whenever the next sentence is long and the previous one short ("Yes, loud and clear!" is 1.4 s
of audio, the next sentence needs 4 s to synthesise). The pacer keeps a running estimate of

  rtf = synth seconds per audio second      cps = characters per audio second

and, before each synthesis, allows a chunk of at most  max(MIN_AUDIO_S, buffered_audio_s / rtf)  seconds: with a full
buffer chunks grow, right after the start they stay short so speech begins quickly."""
from __future__ import annotations

import io
import re
import time
import wave

MIN_AUDIO_S = 3.0  # never cut a chunk shorter than this (about 40 characters)
CLAUSE = re.compile(r"[,;:،؛—–]\s|\.\s|[!?؟…]\s")


def wav_seconds(data: bytes) -> float | None:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / w.getframerate()
    except Exception:
        return None  # mp3 and friends: the caller falls back to chars / cps


def split_chunk(text: str, max_chars: float) -> tuple[str, str]:
    """(chunk, rest). Cuts at a clause boundary near max_chars, else at a space; never inside a word."""
    text = text.strip()
    if len(text) <= max_chars * 1.25:
        return text, ""
    lo, hi = int(max_chars * 0.35), int(max_chars * 1.25)
    cuts = [m.end() for m in CLAUSE.finditer(text[:hi + 1]) if m.end() >= lo]
    if cuts:
        cut = cuts[-1]
    else:
        sp = text.rfind(" ", lo, int(max_chars) + 1)
        if sp == -1:
            sp = text.find(" ", int(max_chars))
        cut = sp + 1 if sp != -1 else len(text)
    return text[:cut].strip(), text[cut:].strip()


class TtsPacer:
    def __init__(self, rtf: float = 0.7, cps: float = 13.0):
        self.rtf, self.cps = rtf, cps  # learned across replies (EMA)
        self.reset()

    def reset(self):
        self.play_end = 0.0  # monotonic time at which everything sent so far will have been played

    def buffered_s(self) -> float:
        """Audio the browser still has to play (it plays a chunk as soon as it arrives, or right after the previous one)."""
        return max(0.0, self.play_end - time.monotonic())

    def max_chars(self) -> float:
        return max(MIN_AUDIO_S, self.buffered_s() / max(self.rtf, 0.2)) * self.cps

    def done(self, text: str, synth_s: float, audio_s: float | None):
        """Record one finished chunk (call right after synthesis, before it is sent)."""
        if audio_s is None:
            audio_s = max(0.3, len(text) / self.cps)
        if audio_s > 0.3:
            self.rtf = 0.5 * self.rtf + 0.5 * min(3.0, synth_s / audio_s)
            self.cps = 0.5 * self.cps + 0.5 * min(30.0, max(6.0, len(text) / audio_s))
        self.play_end = max(self.play_end, time.monotonic()) + audio_s
