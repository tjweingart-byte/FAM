"""One take of the voice, in numbers: pitch, pace, loudness, silence, pops.

The measuring half of the voice quality plan (PROBLEMS.md §977), apart from
`tools/voice_measure.py` because the pipeline judges takes with the same
numbers while an episode is being made (`take_gate.py`, §978). Pure numpy:
nothing stored, no model asked.

What the numbers are not: a verdict. Pitch is tracked by autocorrelation
(checked against Praat, §977), syllables are counted from spelling, and
"level" is RMS over speech, not LUFS. The ear decides.
"""
from __future__ import annotations

import re
from typing import Optional

import numpy as np

HOP = 0.01                 # analysis step, seconds
SPEECH_DB = 28.0           # speech is within this of the 95th-percentile level
MERGE_SILENCE = 0.12       # a shorter silence is part of the word
IGNORE_BLIP = 0.08         # a shorter sound is not speech
PAUSE = 0.18               # a shorter gap is a consonant closing, not a pause
#: The pipeline's own silence, after Opus: nothing speaks this quietly.
DEAD_DBFS = -80.0
DEAD_SECONDS = 0.08
LOWEST_HZ, HIGHEST_HZ = 65.0, 400.0
VOICED = 0.55              # normalised autocorrelation of a pitched frame
#: The plan's gates (`docs/VOICE_QUALITY.md`): a take this far from the
#: episode's middle take is a different performance.
PITCH_GATE = 1.5           # semitones
PACE_GATE = 0.10           # share
POP_SECONDS, POP_SEMITONES = 0.12, 9.0


def from_pcm(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm[: len(pcm) // 2 * 2], "<i2").astype(np.float32) / 32768.0


# --- one stretch of audio ----------------------------------------------------

def _framed(x: np.ndarray, rate: int, window: float) -> np.ndarray:
    win, hop = int(rate * window), int(rate * HOP)
    pad = np.pad(x, (win // 2, win))
    count = max(1, len(x) // hop)
    return pad[np.arange(win)[None, :] + hop * np.arange(count)[:, None]]


def level_db(x: np.ndarray, rate: int) -> np.ndarray:
    """dBFS every 10 ms."""
    f = _framed(x, rate, 0.02)
    return 10 * np.log10(np.mean(f * f, axis=1) + 1e-12)


def runs(flags) -> list:
    """[(start, end)] of each run of true frames, end exclusive."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], np.asarray(flags, int), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def speech(db: np.ndarray) -> np.ndarray:
    """Which frames are speech, blips dropped and short closures joined."""
    on = db > np.percentile(db, 95) - SPEECH_DB
    for a, b in runs(~on):
        if 0 < a and b < len(on) and (b - a) * HOP < MERGE_SILENCE:
            on[a:b] = True
    for a, b in runs(on):
        if (b - a) * HOP < IGNORE_BLIP:
            on[a:b] = False
    return on


def pitch(x: np.ndarray, rate: int, on: Optional[np.ndarray] = None) -> tuple:
    """(cleaned, raw) semitones above 1 Hz every 10 ms, NaN where unpitched."""
    f = _framed(x, rate, 0.04)
    win = f.shape[1]
    f = (f - f.mean(axis=1, keepdims=True)) * np.hanning(win).astype(np.float32)
    size = 1 << int(np.ceil(np.log2(2 * win)))
    ac = np.fft.irfft(np.abs(np.fft.rfft(f, size)) ** 2, size)[:, :win]
    w = np.hanning(win)
    ac /= np.maximum(np.correlate(w, w, "full")[win - 1:] / np.dot(w, w), 1e-3)
    lo, hi = int(rate / HIGHEST_HZ), min(win - 2, int(rate / LOWEST_HZ))
    span = ac[:, lo:hi] / np.maximum(ac[:, :1], 1e-9)
    # A small cost for a long lag, so a voice is not heard an octave down.
    lag = lo + np.argmax(span - 0.04 * np.log2(np.arange(lo, hi) / lo), axis=1)
    strength = ac[np.arange(len(ac)), lag] / np.maximum(ac[:, 0], 1e-9)
    raw = 12 * np.log2(rate / lag)
    raw[(strength < VOICED) | (~on[:len(raw)] if on is not None else False)] = np.nan
    clean = raw.copy()
    for a, b in runs(~np.isnan(raw)):
        if (b - a) * HOP < 0.06:
            clean[a:b] = np.nan
    kept = clean.copy()
    for i in np.flatnonzero(~np.isnan(kept)):
        near = kept[max(0, i - 7): i + 8]
        if abs(kept[i] - np.nanmedian(near)) > 5:
            clean[i] = np.nan
    return clean, raw


def pops(raw: np.ndarray) -> list:
    """Times of a brief leap far above the second around it (suspected)."""
    out = []
    steady = np.concatenate(([True], np.abs(np.diff(raw)) < 4))   # NaN: False
    voiced = ~np.isnan(raw)
    starts = [a for a, _ in runs(voiced)] + list(np.flatnonzero(voiced & ~steady))
    for a in sorted(set(int(s) for s in starts)):
        b = a + 1
        while b < len(raw) and voiced[b] and steady[b]:
            b += 1
        if not 0.03 <= (b - a) * HOP < POP_SECONDS:
            continue
        around = np.concatenate((raw[max(0, a - 50): a], raw[b: b + 50]))
        around = around[~np.isnan(around)]
        if len(around) >= 20 and np.median(raw[a:b]) - np.median(around) > POP_SEMITONES:
            out.append(round(a * HOP, 2))
    return out


_VOWELS = re.compile(r"[aeiouy]+")


def syllables(text: str) -> int:
    """Syllables in words already spelled as said, from their spelling."""
    total = 0
    for word in re.findall(r"[a-z']+", text.lower()):
        word = word.replace("'", "")
        n = len(_VOWELS.findall(word))
        if n > 1 and re.search(r"[^aeiouyl]e$|[^aeiouytd]ed$|[^aeiouyscxzgh]es$", word):
            n -= 1
        total += max(1, n)
    return total


def said(text: str) -> str:
    """The words as the voice is handed them (respelled only by numbers)."""
    from spoken_text import speakable

    return speakable(text)


def take(x: np.ndarray, rate: int, text: str = "") -> dict:
    """One synthesis call's numbers. Times are inside the clip."""
    db = level_db(x, rate)
    on = speech(db)
    where = np.flatnonzero(on)
    seconds = len(x) / rate
    if not len(where):
        return {"seconds": round(seconds, 3), "silent": True}
    first, last = where[0] * HOP, min(seconds, (where[-1] + 1) * HOP)
    clean, raw = pitch(x, rate, on)
    tones = clean[~np.isnan(clean)]
    pauses = [round((b - a) * HOP, 2) for a, b in runs(~on)
              if a > where[0] and b <= where[-1] and (b - a) * HOP >= PAUSE]
    speaking = float(on.sum() * HOP)
    out = {"seconds": round(seconds, 3), "lead": round(first, 3),
           "trail": round(seconds - last, 3), "speech_seconds": round(speaking, 2),
           "level_db": round(float(10 * np.log10(np.mean(10 ** (db[on] / 10)))), 1),
           "pauses": pauses, "pops": pops(raw)}
    if len(tones) >= 10:
        low, middle, high = np.percentile(tones, (5, 50, 95))
        out.update(pitch=round(float(middle), 2), pitch_hz=round(float(2 ** (middle / 12))),
                   pitch_range=round(float(high - low), 1))
        a, b = int(first / HOP), int(last / HOP)
        opening, ending = clean[a: a + 35], clean[max(a, b - 30): b]
        if (~np.isnan(opening)).sum() > 4 and (~np.isnan(ending)).sum() > 4:
            out["starts_at"] = round(float(np.nanmedian(opening)), 2)
            out["ends_at"] = round(float(np.nanmedian(ending)), 2)
            out["arc"] = round(out["starts_at"] - out["ends_at"], 1)
    if text:
        out["text"] = text
        out["characters"] = len(text)
        out["syllables_a_second"] = round(syllables(said(text)) / speaking, 2)
    return out


# --- what was heard ----------------------------------------------------------

def differences(text: str, transcript: str) -> dict:
    """Words missing, added and swapped, both sides written as they are said."""
    import difflib

    a, b = (re.findall(r"[a-z]+", said(t).lower().replace("'", "")) for t in (text, transcript))
    out: dict = {"missing": [], "added": [], "swapped": []}
    for op, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "delete":
            out["missing"].append(" ".join(a[i:j]))
        elif op == "insert":
            out["added"].append(" ".join(b[k:m]))
        elif op == "replace" and "".join(a[i:j]) != "".join(b[k:m]):
            out["swapped"].append([" ".join(a[i:j]), " ".join(b[k:m])])
    return out
