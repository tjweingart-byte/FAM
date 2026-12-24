"""Every clip made equally loud and the same file, before anyone hears it.

The louder of two readings is preferred for being louder, and a tail of
silence or a finer format would tell a listener which voice is which. So each
is cut to its speech, set to -16 LUFS with its peaks held to -1 dB (Apple's
figures for speech), and written as the same mono 24 kHz MP3 with no tags.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

import voice_numbers as N
from tools.bakeoff.voices import wav_bytes

TARGET, PEAK, RATE, EDGE = -16.0, -1.0, 24000, 0.15
#: A clip further than this from the target is not played to anyone.
CLOSE = 0.5


def _ffmpeg(args: list, data: bytes = b"") -> subprocess.CompletedProcess:
    if not shutil.which("ffmpeg"):
        raise SystemExit("this needs ffmpeg (apt-get install ffmpeg)")
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args] if not data else
                          ["ffmpeg", "-hide_banner", *args], input=data, capture_output=True)
    if done.returncode:
        raise RuntimeError(done.stderr.decode(errors="replace")[-400:])
    return done


def loudness(pcm: bytes, rate: int) -> tuple:
    """(integrated LUFS, true peak dB)."""
    said = _ffmpeg(["-i", "pipe:0", "-af", "ebur128=peak=true", "-f", "null", "-"],
                   wav_bytes(pcm, rate)).stderr.decode(errors="replace")
    summary = said[said.rfind("Summary:"):]
    return (float(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary).group(1)),
            float(re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary).group(1)))


def trimmed(pcm: bytes, rate: int) -> bytes:
    x = N.from_pcm(pcm)
    where = np.flatnonzero(N.speech(N.level_db(x, rate)))
    if not len(where):
        return pcm
    a = max(0, int((where[0] * N.HOP - EDGE) * rate))
    b = int(((where[-1] + 1) * N.HOP + EDGE) * rate)
    return pcm[2 * a: 2 * b]


def levelled(pcm: bytes, rate: int) -> tuple:
    """(pcm at 24 kHz, its LUFS, its peak). Limiting takes a little loudness
    off, so the gain is found by looking, a few times at most."""
    pcm, gain = trimmed(pcm, rate), 0.0
    now = loudness(pcm, rate)[0]
    out, peak = pcm, 0.0
    for _ in range(7):
        gain += TARGET - now
        chain = (f"volume={gain:.2f}dB,aresample=96000,alimiter=limit={10 ** ((PEAK - 0.3) / 20):.4f}"
                 f":level=disabled:attack=5:release=50,aresample={RATE}")
        out = _ffmpeg(["-i", "pipe:0", "-af", chain, "-ac", "1", "-f", "s16le", "pipe:1"],
                      wav_bytes(pcm, rate)).stdout
        now, peak = loudness(out, RATE)
        if abs(now - TARGET) < 0.1:
            break
    return out, now, peak


def mp3(pcm: bytes, path: Path, rate: int = RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg(["-y", "-i", "pipe:0", "-map_metadata", "-1", "-c:a", "libmp3lame", "-b:a", "64k",
             "-ac", "1", "-id3v2_version", "0", "-write_id3v1", "0", str(path)],
            wav_bytes(pcm, rate))


def clip(wav: Path, out: Path) -> dict:
    """One take as a listener will get it. Refuses one it could not level."""
    from tools.bakeoff.voices import read_wav

    pcm, rate = read_wav(wav.read_bytes())
    pcm, lufs, peak = levelled(pcm, rate)
    if abs(lufs - TARGET) > CLOSE or peak > PEAK + 0.3:
        raise RuntimeError(f"{wav}: could not be levelled ({lufs} LUFS, peak {peak} dB)")
    mp3(pcm, out)
    return {"lufs": lufs, "peak": peak, "seconds": round(len(pcm) / 2 / RATE, 1)}
