"""The joins between takes, made on purpose (Packet 3 of the voice plan, §976).

A finished clip carries its own silence at each end, a different amount every
time, and FAM added its gap on top: 0.12 s asked for was 0.33 to 0.75 s heard.
With `VOICE_SEAMS=1` every clip is trimmed to its speech, brought to the
episode's level and faded at both ends, and the silence between two clips is
the one that was asked for: `SEAM_GAP` inside a section, `SEAM_SECTION_GAP`
before a new one, `pipeline.MAX_TAIL_SILENCE` after the last word.

Only the voice's clips, never an engine with its own pacing or the placeholder
tone (`TTSEngine.levels_pace`). Pure numpy, no model. Never raises: anything
unexpected returns the clip as it came.
"""
from __future__ import annotations

import logging
from typing import Optional

log = logging.getLogger(__name__)

#: Silence is this far under the clip's own peak.
FLOOR_DB = 40.0
#: Left at each end, so a soft consonant is not clipped. The gap asked for is
#: heard gap, so the pipeline puts in this much less on each side.
PAD_SECONDS = 0.02
#: A ramp at each end, inside the pad: a join never steps, so never clicks.
FADE_SECONDS = 0.008
#: Speech is what lies within this of the clip's loud frames.
SPEECH_DB = 30.0
#: The most a clip is moved. Further apart than this is a bad take, not a
#: quiet one, and turning it up would only make it loud.
MOST_DB = 6.0
#: A clip turned up has its peaks held under this (of 1.0), by turning down a
#: few milliseconds around each. Chatterbox's clips nearly all peak at 1.0, so
#: without it a quiet clip could not be brought up at all.
CEILING = 0.98
FRAME_SECONDS = 0.01


def _frames(x, rate: int):
    import numpy as np

    size = max(1, int(rate * FRAME_SECONDS))
    count = -(-len(x) // size)
    padded = x if len(x) == count * size else np.pad(x, (0, count * size - len(x)))
    return padded.reshape(count, size), size


def level(x, rate: int) -> Optional[float]:
    """The clip's speech level in dBFS, its pauses not counted; None if silent."""
    import numpy as np

    frames, _ = _frames(x, rate)
    power = np.mean(frames ** 2, axis=1)
    loud = float(np.percentile(power, 95))
    if loud <= 0:
        return None
    speech = power[power > loud * 10 ** (-SPEECH_DB / 10)]
    return float(10 * np.log10(np.mean(speech)))


def edges(x, rate: int) -> Optional[tuple]:
    """(first, last) sample of what is within `FLOOR_DB` of the clip's peak."""
    import numpy as np

    frames, size = _frames(x, rate)
    peaks = np.max(np.abs(frames), axis=1)
    loud = np.flatnonzero(peaks > float(peaks.max()) * 10 ** (-FLOOR_DB / 20))
    if not len(loud) or peaks.max() <= 0:
        return None
    return int(loud[0]) * size, min(len(x), (int(loud[-1]) + 1) * size)


def held(x, rate: int, ceiling: float = CEILING):
    """`x` with its peaks under `ceiling`: the gain dips smoothly around each
    one, so nothing is clipped."""
    import numpy as np

    size = max(1, int(rate * 0.0025))
    count = -(-len(x) // size)
    padded = np.pad(np.abs(x), (0, count * size - len(x))).reshape(count, size)
    need = np.minimum(1.0, ceiling / np.maximum(padded.max(axis=1), 1e-9))
    # The lowest of each frame and its neighbours, so the line drawn between
    # two frames is never above what either needs.
    near = np.pad(need, 1, mode="edge")
    need = np.minimum(np.minimum(near[:-2], near[1:-1]), near[2:])
    middles = (np.arange(count) + 0.5) * size
    return x * np.interp(np.arange(len(x)), middles, need).astype(np.float32)


class Seams:
    """One episode's clips. The first sets the level the rest are brought to."""

    def __init__(self) -> None:
        self.level: Optional[float] = None

    def tidy(self, pcm: bytes, rate: int) -> bytes:
        """`pcm` (16-bit mono) trimmed, levelled and faded."""
        try:
            import numpy as np

            x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
            found = edges(x, rate) if len(x) else None
            if found is None:
                return pcm
            pad = int(rate * PAD_SECONDS)
            # Always a whole pad: a clip that begins on its first word gets
            # silence there, or the fade would eat the word.
            x = np.concatenate((np.zeros(pad, np.float32), x, np.zeros(pad, np.float32)))
            x = x[found[0]: found[1] + 2 * pad]
            now = level(x, rate)
            if now is not None:
                if self.level is None:
                    self.level = now
                move = max(-MOST_DB, min(MOST_DB, self.level - now))
                x *= 10 ** (move / 20)
                if move > 0 and float(np.max(np.abs(x))) > CEILING:
                    x = held(x, rate)
            fade = min(len(x) // 2, int(rate * FADE_SECONDS))
            if fade:
                ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
                x[:fade] *= ramp
                x[-fade:] *= ramp[::-1]
            return (np.clip(x, -1.0, 32767 / 32768) * 32768).astype("<i2").tobytes()
        except Exception:  # noqa: BLE001 - the clip as it came, never none
            log.exception("could not tidy a clip's ends; played as it came")
            return pcm


def inserted(heard: float) -> float:
    """The silence to put between two tidied clips for `heard` seconds of it."""
    return max(0.0, float(heard) - 2 * PAD_SECONDS)
