"""The last touch on the voice's sound (Packet 8 of the voice plan, §983).

With `VOICE_FINISH=1` every clip goes through one fixed chain, in this order:

1. **High-pass** (`FINISH_HIGHPASS_HZ`): rumble no phone plays, which only uses
   up level.
2. **Warmth** (`FINISH_WARMTH_DB` below about `FINISH_WARMTH_HZ`): a low shelf.
3. **Light compression** (`FINISH_COMPRESS_RATIO` above the target plus
   `FINISH_COMPRESS_FROM_DB`): loud syllables come down, so the whole can go up.
4. **Loudness** (`FINISH_LUFS`): the gain that puts the episode *so far* on the
   target, so it can be streamed as it is voiced and still end on it. The gain
   moves only between clips, and a clip keeps its own place against the rest.
5. **Ceiling** (`FINISH_PEAK_DB`): peaks between samples held under it.

A clip's length never changes, so captions and seeking are untouched. The tap
waits a few hundredths of a second. Only the voice's clips
(`TTSEngine.levels_pace`), numpy only, and it never raises: anything unexpected
returns the clip as it came.

Loudness is ITU-R BS.1770 (LUFS), the measure other audio apps publish. An
episode is one channel; a phone plays it on both speakers.
"""
from __future__ import annotations

import logging
from typing import Optional

from config import settings

log = logging.getLogger(__name__)

FRAME_SECONDS = 0.005
ATTACK_SECONDS, RELEASE_SECONDS = 0.010, 0.120
KNEE_DB = 6.0
#: The most an episode is turned up or down. Further away is not a quiet voice
#: but a broken one, and turning it up would only make the fault loud.
MOST_DB = 12.0
BLOCK_SECONDS, HOP_SECONDS = 0.4, 0.1


def _response(rate: int, n: int, stages):
    """The frequency response of second-order sections `(b, a)` for `rfft(n)`."""
    import numpy as np

    z = np.exp(-2j * np.pi * np.fft.rfftfreq(n))
    whole = np.ones(len(z), complex)
    for b, a in stages:
        whole *= np.polyval(b[::-1], z) / np.polyval(a[::-1], z)
    return whole


def _highpass(rate: int, hz: float, q: float = 0.7071):
    import math

    w = 2 * math.pi * hz / rate
    alpha, c = math.sin(w) / (2 * q), math.cos(w)
    return ([(1 + c) / 2, -(1 + c), (1 + c) / 2], [1 + alpha, -2 * c, 1 - alpha])


def _low_shelf(rate: int, hz: float, db: float):
    import math

    a = 10 ** (db / 40)
    w = 2 * math.pi * hz / rate
    c, two = math.cos(w), 2 * math.sqrt(a) * math.sin(w) / 2 * math.sqrt(2)
    return ([a * ((a + 1) - (a - 1) * c + two), 2 * a * ((a - 1) - (a + 1) * c),
             a * ((a + 1) - (a - 1) * c - two)],
            [(a + 1) + (a - 1) * c + two, -2 * ((a - 1) + (a + 1) * c),
             (a + 1) + (a - 1) * c - two])


def _k_weighting(rate: int):
    """BS.1770's two filters at any rate (its table is for 48 kHz)."""
    import math

    k = math.tan(math.pi * 1681.974450955533 / rate)
    q, high = 0.7071752369554196, 10 ** (3.999843853973347 / 20)
    mid, a0 = high ** 0.4996667741545416, 1 + k / q + k * k
    head = ([(high + mid * k / q + k * k) / a0, 2 * (k * k - high) / a0,
             (high - mid * k / q + k * k) / a0],
            [1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0])
    k = math.tan(math.pi * 38.13547087602444 / rate)
    q = 0.5003270373238773
    a0 = 1 + k / q + k * k
    return head, ([1.0, -2.0, 1.0], [1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0])


def _filtered(x, rate: int, stages):
    """`x` through `stages`, same length. Room is left at the end so what rings
    past it does not wrap round to the start."""
    import numpy as np

    n = 1 << int(np.ceil(np.log2(len(x) + rate // 4)))
    return np.fft.irfft(np.fft.rfft(x, n) * _response(rate, n, stages), n)[: len(x)]


def blocks(x, rate: int):
    """The power of each 0.4 s of `x`, every 0.1 s, weighted as an ear hears."""
    import numpy as np

    size, hop = int(rate * BLOCK_SECONDS), int(rate * HOP_SECONDS)
    x = np.pad(x, (0, max(0, size - len(x))))
    total = np.concatenate(([0.0], np.cumsum(_filtered(x, rate, _k_weighting(rate)) ** 2)))
    starts = np.arange(0, len(x) - size + 1, hop)
    return (total[starts + size] - total[starts]) / size


def loudness(power) -> Optional[float]:
    """LUFS of blocks of power, silence left out as BS.1770 leaves it out."""
    import numpy as np

    lufs = lambda p: -0.691 + 10 * float(np.log10(p))   # noqa: E731
    power = np.asarray(power, float)
    power = power[power > 10 ** ((-70 + 0.691) / 10)]
    if not len(power):
        return None
    return lufs(np.mean(power[power > np.mean(power) / 10]))


def _between(x):
    """The highest `x` reaches at or just after each sample, between samples too."""
    import numpy as np

    n = 1 << int(np.ceil(np.log2(len(x) + 64)))
    up = np.fft.irfft(np.fft.rfft(x, n), 4 * n) * 4
    return np.abs(up[: 4 * len(x)]).reshape(-1, 4).max(axis=1)


def peak_db(x) -> float:
    """The true peak in dB of full scale."""
    import numpy as np

    return 20 * float(np.log10(max(float(_between(x).max()), 1e-9))) if len(x) else -180.0


def _compressed(x, rate: int, above: float, ratio: float):
    """`x` with what rises over `above` dB brought down by `ratio`, eased in
    over `KNEE_DB`, quickly down and slowly back."""
    import numpy as np

    size = max(1, int(rate * FRAME_SECONDS))
    count = -(-len(x) // size)
    power = np.mean(np.pad(x, (0, count * size - len(x))).reshape(count, size) ** 2, axis=1)
    over = 10 * np.log10(power + 1e-12) - above
    bent = np.where(over > KNEE_DB / 2, over,
                    np.maximum(over + KNEE_DB / 2, 0) ** 2 / (2 * KNEE_DB))
    want = bent * (1 - 1 / ratio)
    down, back = (1 - np.exp(-FRAME_SECONDS / t) for t in (ATTACK_SECONDS, RELEASE_SECONDS))
    now, cut = 0.0, np.empty(count)
    for i, w in enumerate(want.tolist()):
        now += (w - now) * (down if w > now else back)
        cut[i] = now
    middles = (np.arange(count) + 0.5) * size
    return x * 10 ** (-np.interp(np.arange(len(x)), middles, cut) / 20)


def _held(x, rate: int, ceiling: float):
    """`x` with its true peaks under `ceiling`; the gain dips round each one."""
    import numpy as np

    size = max(1, int(rate * 0.0025))
    count = -(-len(x) // size)
    top = np.pad(_between(x), (0, count * size - len(x))).reshape(count, size).max(axis=1)
    need = np.minimum(1.0, ceiling / np.maximum(top, 1e-9))
    near = np.pad(need, 1, mode="edge")
    need = np.minimum(np.minimum(near[:-2], near[1:-1]), near[2:])
    middles = (np.arange(count) + 0.5) * size
    return x * np.interp(np.arange(len(x)), middles, need)


class Finish:
    """One episode's chain. `warmth` and `lufs` are a trial's own (/admin)."""

    def __init__(self, warmth: Optional[float] = None, lufs: Optional[float] = None) -> None:
        self.warmth = settings.finish_warmth_db if warmth is None else float(warmth)
        self.lufs = settings.finish_lufs if lufs is None else float(lufs)
        self._came: list = []     # power as voiced, filtered: sets the compressor
        self._made: list = []     # power after it: sets the gain

    def _gain(self, seen: list) -> float:
        import numpy as np

        now = loudness(np.concatenate(seen))
        return 0.0 if now is None else max(-MOST_DB, min(MOST_DB, self.lufs - now))

    @staticmethod
    def _under(y, rate: int, ceiling: float):
        """`y` under the ceiling and as loud as it was: a spiky voice loses
        level with its peaks, so what it lost is put back once."""
        held = _held(y, rate, ceiling)
        lost = (loudness(blocks(y, rate)) or 0) - (loudness(blocks(held, rate)) or 0)
        return held if lost < 0.3 else _held(y * 10 ** (min(lost * 1.5, 4.0) / 20), rate, ceiling)

    def clip(self, pcm: bytes, rate: int) -> bytes:
        """`pcm` (16-bit mono) finished; exactly as long as it came."""
        try:
            import numpy as np

            x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64) / 32768
            if not len(x) or not np.any(x):
                return pcm
            stages = [_highpass(rate, settings.finish_highpass_hz)]
            if self.warmth:
                stages.append(_low_shelf(rate, settings.finish_warmth_hz, self.warmth))
            y = _filtered(x, rate, stages)
            power = blocks(y, rate)
            if loudness(power) is None:
                return pcm
            self._came.append(power)
            y *= 10 ** (self._gain(self._came) / 20)
            y = _compressed(y, rate, self.lufs + settings.finish_compress_from_db,
                            max(1.0, settings.finish_compress_ratio))
            self._made.append(blocks(y, rate))
            y *= 10 ** (self._gain(self._made) / 20)
            y = self._under(y, rate, 10 ** (settings.finish_peak_db / 20))
            fade = min(len(y), int(rate * 0.003))   # the filters ring on; the clip ends
            y[len(y) - fade:] *= np.linspace(1.0, 0.0, fade)
            return (np.clip(y, -1.0, 32767 / 32768) * 32768).astype("<i2").tobytes()
        except Exception:  # noqa: BLE001 - the clip as it came, never none
            log.exception("could not finish a clip; played as it came")
            return pcm
