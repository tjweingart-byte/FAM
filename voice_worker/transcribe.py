"""What the voice said, written down as words (PROBLEMS.md §978).

`hearing.py` writes sounds, for judging one name's pronunciation. This writes
words, for finding a sentence the voice skipped, repeated or changed
(`take_gate.word_faults`). A request asks with `transcribe`; nothing else
loads it.

**Not in the image unless asked for.** `VOICE_TRANSCRIBER` names the model
(`openai/whisper-small.en`, MIT, about 1 GB), and `Dockerfile.voice` bakes it
only when built with that argument: a bigger image is a slower cold start for
every worker, and nothing uses this while `VOICE_GATE` is off. Without it a
reply says why there is no transcript, and the gate judges sound alone.
"""
from __future__ import annotations

import logging
import os
import threading

log = logging.getLogger(__name__)

RATE = 16000
#: Silence put round a take before it is read. One that opens on its first word
#: was heard without it: two of nine misheard openings came right (§978).
PAD_SECONDS = 0.4
_LOCK = threading.Lock()
_LOADED: dict = {}


def model() -> str:
    return (os.environ.get("VOICE_TRANSCRIBER") or "").strip()


def available() -> tuple[bool, str]:
    if not model():
        return False, "no transcriber: this image was built without VOICE_TRANSCRIBER"
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return False, f"cannot transcribe: {type(exc).__name__}: {exc}"
    return True, model()


def write_down(pcm: bytes, rate: int) -> str:
    """The words in 16-bit mono `pcm`. Raises if the model cannot be loaded."""
    import numpy as np

    from voice_worker.hearing import _resample

    with _LOCK:
        if not _LOADED:
            import torch
            from transformers import pipeline

            _LOADED["asr"] = pipeline(
                "automatic-speech-recognition", model(),
                device=0 if torch.cuda.is_available() else -1)
            log.info("transcribing with %s", model())
    samples = _resample(np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0, int(rate))
    samples = np.pad(samples, int(PAD_SECONDS * RATE))
    # Timestamps are what lets a take past 30 s be read whole.
    return _LOADED["asr"]({"raw": samples, "sampling_rate": RATE},
                          return_timestamps=True)["text"].strip()
