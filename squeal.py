"""A held, sung note the voice added after its words: found, so it can be retaken.

PROBLEMS.md §856. The owner, 12.10, with three screen recordings: "the voice
randomly makes a loud, high pitched noise. It doesn't show up in the script
and doesn't fit into anything within the episode."

**What it is.** Measured in the recordings: about half a second of one held
vowel - an "eee" - at 350-400 Hz, more than twice the narrator's speaking
pitch (130-170 Hz), about 10 dB above the speech around it and clipping.
In 20 ms frames it is 14 to 24 frames in a row that are almost pure tone
(normalised autocorrelation 0.92-0.97, a steady pitch); speech in the same
clips never holds more than four frames like that, and never at that pitch.
It comes after a sentence's last word ("Nvidia added to the nerves." then the
note, then the pause into the next sentence), so it is the model running on
past its text: Chatterbox's English model (0.1.7) has no check that ends its
speech when the words are done, and the "Lively" settings (§812:
exaggeration 0.75, cfg_weight 0.3 - the text held less tightly, the
delivery pushed further) made it more likely. Both recordings were made after
§812 reached the worker. (§854 has since eased every voice to 0.7 / 0.35, a
little under Lively; this check stands whatever the settings.) A chunk is seeded from voice + words (§176), so a
sentence that sings once sings every time it is voiced.

**What this measures.** `find(pcm, rate)` returns the longest run of frames
that are (a) voiced, (b) nearly pure tone (`TONAL`) and (c) pitched at least
`PITCH_RATIO` times the chunk's own speaking pitch, when that run lasts at
least `MIN_SECONDS`; otherwise None. The pitch is judged against the chunk
itself, so a high voice is not a squeal for being high, and a chunk that is
one steady tone throughout (a test's sine) has nothing above its own pitch.

`tts.ChatterboxEngine._retake_if_squealed` takes such a chunk again from a
second seed and keeps the take without one; if both have one, the shorter
note is kept and silenced (`silence`) - a pause where the noise was, never
words in its place (no-filler).

Pure numpy, nothing stored, never raises (a chunk it cannot measure has no
squeal). Thresholds come from the two recordings above, through a phone's
screen recorder: **not yet measured on the worker's own 24 kHz output**.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger(__name__)

#: Analysis frames: 40 ms windows every 20 ms.
WINDOW_SECONDS = 0.04
HOP_SECONDS = 0.02
#: Pitches the analysis looks for, Hz. Wide enough for any speaking voice
#: and the note above it.
LOWEST_HZ = 60.0
HIGHEST_HZ = 1000.0
#: A frame is speech when louder than this fraction of the chunk's loud
#: frames (95th percentile) - the same measure as `pace_level`.
VOICED_FRACTION = 0.08
#: A frame is "nearly pure tone" at or above this normalised autocorrelation.
#: The squeal measured 0.92-0.97; speech peaked at 0.85.
TONAL = 0.9
#: How far above the chunk's speaking pitch a frame must be. The squeal was
#: 2.1-2.7x the narrator's; a question's rise at a sentence end is well short
#: of this for anything like a fifth of a second.
PITCH_RATIO = 1.7
#: How long the run must hold. The squeal held 0.3-0.5 s; speech never held
#: tone for more than 0.08 s.
MIN_SECONDS = 0.2
#: Below this much voiced audio there is no speaking pitch to judge against.
MIN_VOICED_FRAMES = 10

# A note that breaks or slides (§877). The owner's 12.11 recording: after
# "The term has outlived the scandal." the voice held 279 Hz, nearly pure
# (0.92-0.99), for 0.1 s, broke for 0.06 s, then slid down from 430 Hz for
# another 0.12 s - 0.36 s of noise, three times the speaking pitch, that no
# unbroken run of `TONAL` frames covers. So a note is also a strict run of at
# least `CORE_SECONDS`, grown outwards through frames still above the pitch
# line and at least `LOOSE` tonal (a slide blurs a 40 ms window), across gaps
# of up to `GAP_SECONDS`; the whole must still last `MIN_SECONDS`. Speech in
# both recordings never held `CORE_SECONDS` of strict frames (one at most);
# a male voice's octave slips (450-580 Hz at 0.5-0.88) are never a core.
#: The strict run a note must hold somewhere.
CORE_SECONDS = 0.08
#: How tonal the frames around that core must still be.
LOOSE = 0.6
#: The longest break a note is followed across.
GAP_SECONDS = 0.1


@dataclass(frozen=True)
class Squeal:
    """Where the note is in the chunk, and what it sounds like."""
    start: float      # seconds
    end: float        # seconds
    pitch: float      # Hz, the run's median
    speaking: float   # Hz, the chunk's median speaking pitch

    @property
    def seconds(self) -> float:
        return self.end - self.start

    def describe(self) -> str:
        return (f"{self.seconds:.2f}s held at {self.pitch:.0f} Hz "
                f"({self.pitch / self.speaking:.1f}x the speaking "
                f"{self.speaking:.0f} Hz) from {self.start:.2f}s")


def _frames(samples, rate: int):
    """Per frame: loudness, tonality (normalised autocorrelation at the best
    lag) and pitch. One batched FFT, so a 20-second chunk costs milliseconds
    on the worker's CPU, not the listener's wait."""
    import numpy as np

    win = max(32, int(rate * WINDOW_SECONDS))
    hop = max(1, int(rate * HOP_SECONDS))
    if len(samples) < win:
        return None
    count = 1 + (len(samples) - win) // hop
    index = np.arange(win)[None, :] + hop * np.arange(count)[:, None]
    frames = samples[index] * np.hanning(win).astype(np.float32)[None, :]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    size = 1 << int(np.ceil(np.log2(2 * win)))
    spectrum = np.fft.rfft(frames, n=size, axis=1)
    ac = np.fft.irfft(np.abs(spectrum) ** 2, n=size, axis=1)[:, :win]
    lo = max(1, int(rate / HIGHEST_HZ))
    hi = min(win - 1, int(rate / LOWEST_HZ))
    lag = lo + np.argmax(ac[:, lo:hi], axis=1)
    energy = ac[:, 0]
    peak = ac[np.arange(count), lag]
    # A windowed frame's autocorrelation falls off with lag even for a pure
    # tone; dividing by the window's own autocorrelation at that lag undoes it.
    w = np.hanning(win)
    w_ac = np.correlate(w, w, "full")[win - 1:]
    tonality = np.where(energy > 0, peak / np.maximum(energy, 1e-12)
                        * (w_ac[0] / np.maximum(w_ac[lag], 1e-12)), 0.0)
    pitch = rate / lag
    return rms, np.clip(tonality, 0.0, 1.0), pitch, hop


def _runs(flags):
    """(start, end) of each run of true frames, end exclusive."""
    start = None
    for i, flag in enumerate(list(flags) + [False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            yield start, i
            start = None


def _grow(near, edge: int, step: int, gap: int) -> int:
    """From the frame `edge`, the farthest `near` frame reached in direction
    `step` without crossing more than `gap` frames that are not."""
    i, missed = edge, 0
    while 0 <= i + step < len(near):
        i += step
        if near[i]:
            edge, missed = i, 0
        else:
            missed += 1
            if missed > gap:
                break
    return edge


def find(pcm: bytes, rate: int) -> Optional[Squeal]:
    """The longest held note above the chunk's speaking pitch, or None."""
    try:
        import numpy as np

        samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2"
                                ).astype(np.float32) / 32768.0
        measured = _frames(samples, int(rate))
        if measured is None:
            return None
        rms, tonality, pitch, hop = measured
        loud = float(np.percentile(rms, 95))
        if loud <= 0:
            return None
        voiced = rms > loud * VOICED_FRACTION
        if int(voiced.sum()) < MIN_VOICED_FRAMES:
            return None
        # The speaking pitch: the median over voiced frames with any pitch
        # at all, so unvoiced consonants and silence do not drag it.
        pitched = voiced & (tonality > 0.5)
        if int(pitched.sum()) < MIN_VOICED_FRAMES:
            return None
        speaking = float(np.median(pitch[pitched]))
        above = voiced & (pitch >= PITCH_RATIO * speaking)
        high = above & (tonality >= TONAL)
        near = above & (tonality >= LOOSE)
        seconds_per_frame = hop / float(rate)
        core = max(1, int(round(CORE_SECONDS / seconds_per_frame)))
        gap = int(round(GAP_SECONDS / seconds_per_frame))
        best = None
        for a, b in _runs(high):
            if b - a < core:
                continue
            # Grow the strict run through what is still the note.
            a = _grow(near, a, -1, gap)
            b = _grow(near, b - 1, 1, gap) + 1
            if best is None or b - a > best[1] - best[0]:
                best = (a, b)
        if best is None:
            return None
        length = (best[1] - best[0]) * seconds_per_frame
        if length < MIN_SECONDS:
            return None
        return Squeal(start=best[0] * seconds_per_frame,
                      end=best[1] * seconds_per_frame + WINDOW_SECONDS - HOP_SECONDS,
                      pitch=float(np.median(pitch[best[0]:best[1]][near[best[0]:best[1]]])),
                      speaking=speaking)
    except Exception:  # noqa: BLE001 - an unmeasurable chunk has no squeal
        log.debug("squeal: could not measure a chunk", exc_info=True)
        return None


#: The fade either side of a silenced note, so the cut itself does not click.
FADE_SECONDS = 0.01


def silence(pcm: bytes, rate: int, squeal: Squeal) -> bytes:
    """`pcm` with the note replaced by silence of the same length.

    Kept length, so captions measured afterwards (`_sentence_starts`) and the
    chunk's place in the episode are untouched; the listener hears a pause at
    a sentence's end. Never raises: the chunk is returned as it came."""
    try:
        import numpy as np

        samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2"
                                ).astype(np.float32)
        a = max(0, int(squeal.start * rate))
        b = min(len(samples), int(round(squeal.end * rate)))
        if b <= a:
            return pcm
        fade = int(FADE_SECONDS * rate)
        out = samples.copy()
        out[a:b] = 0.0
        if fade:
            lo = max(0, a - fade)
            out[lo:a] *= np.linspace(1.0, 0.0, a - lo, dtype=np.float32)
            hi = min(len(out), b + fade)
            out[b:hi] *= np.linspace(0.0, 1.0, hi - b, dtype=np.float32)
        return np.clip(out, -32768, 32767).astype("<i2").tobytes()
    except Exception:  # noqa: BLE001
        log.warning("squeal: could not silence a note", exc_info=True)
        return pcm
