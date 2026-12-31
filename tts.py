"""Text-to-speech engines that emit raw PCM.

Design rule for this project: no engine is allowed to produce a file, and no
step encodes MP3. Each engine takes a short chunk of text plus a speaking rate
and returns 16-bit PCM bytes that are written straight to the HTTP response.

The production engine, Chatterbox, is in-process and keeps one model resident
for the life of the server: it is a GPU model that costs ~10s to load, so a
process per sentence would dominate everything else. The development engines
below are subprocess-based, which is why the abstraction has both shapes.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import pathlib
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from abc import ABC, abstractmethod
from typing import Optional

import voice_store
from audio_utils import strip_wav_header
from config import settings


log = logging.getLogger(__name__)


class TTSUnavailable(RuntimeError):
    """No usable speech engine is installed."""


@dataclass(frozen=True)
class Voice:
    """A voice a listener can choose.

    `id` is prefixed with the engine that owns it ("say:Samantha"), so a voice
    id alone is enough to route a request to the right engine.
    """

    id: str
    label: str
    engine: str
    detail: str = ""

    def as_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "engine": self.engine, "detail": self.detail}


class TTSEngine(ABC):
    name = "base"
    #: Whether audio made by this engine may be kept in the episode cache and
    #: replayed in place of it (§132). Only the production voice: a tone or a
    #: development voice written there would be served to listeners long after
    #: the machine that produced it was fixed.
    keeps_audio = False
    #: Rate the engine speaks at with default settings, used to derive scales.
    nominal_wpm = 165.0
    #: Whether each chunk's pace is levelled to the episode's (`pace_level`):
    #: only an engine with no rate control of its own, whose chunks each
    #: settle on their own tempo - Chatterbox, here or on a worker.
    levels_pace = False

    @abstractmethod
    async def synth(self, text: str, wpm: float, voice: str | None = None) -> bytes:
        """Return raw PCM for `text` spoken at roughly `wpm`.

        `voice` is an id from `voices()`, or None for the engine's default.
        """

    @classmethod
    def voices(cls) -> list[Voice]:
        """Voices this engine can offer right now. Empty if unavailable."""
        return []

    @classmethod
    def default_voice_id(cls) -> str:
        """The id this engine's default voice is known by, or "".

        For keying kept audio (§134), so it must not depend on whether the
        engine happens to be reachable this second: a blip would otherwise key
        one episode two ways. Engines whose `voices()` checks availability
        override this to name the voice without asking.
        """
        found = list(cls.voices())
        return found[0].id if found else ""

    @staticmethod
    def _voice_arg(voice: str | None, engine_name: str) -> str | None:
        """Strip the "engine:" prefix from a voice id, if present."""
        if not voice:
            return None
        prefix = engine_name + ":"
        return voice[len(prefix):] if voice.startswith(prefix) else voice

    @property
    def sample_rate(self) -> int:
        """The engine's real output rate. Callers must trust this, not config."""
        return settings.sample_rate

    @staticmethod
    async def _run(cmd: list[str], stdin_text: Optional[str] = None) -> bytes:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if stdin_text is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        payload = stdin_text.encode("utf-8") if stdin_text is not None else None
        out, err = await proc.communicate(payload)
        if proc.returncode != 0:
            raise RuntimeError(
                f"{cmd[0]} exited {proc.returncode}: {err.decode('utf-8', 'replace')[:400]}"
            )
        return out


def _wav_sample_rate(buf: bytes) -> int | None:
    """Read the sample rate out of a WAV header, if this looks like one."""
    if len(buf) >= 28 and buf[0:4] == b"RIFF" and buf[8:12] == b"WAVE":
        import struct

        return struct.unpack("<I", buf[24:28])[0]
    return None


class EspeakEngine(TTSEngine):
    """espeak-ng: tiny, instant, robotic. Great default for latency.

    Speaking rate is a first-class flag (-s WPM), so the pacing controller maps
    onto it directly with no resampling.
    """

    name = "espeak"

    def __init__(self) -> None:
        self._rate: int | None = None

    #: A short curated list. espeak exposes dozens of accents and hundreds of
    #: variants; offering all of them is worse for a listener than offering a
    #: few that sound genuinely different from each other.
    CURATED = [
        ("en-us", "American"),
        ("en-us+f2", "American, higher"),
        ("en-gb", "British"),
        ("en-gb-x-rp", "British, received pronunciation"),
        ("en-gb-scotland", "Scottish"),
        ("en-au", "Australian"),
    ]

    @classmethod
    def voices(cls) -> list[Voice]:
        if not cls.available():
            return []
        return [
            Voice(id=f"espeak:{vid}", label=label, engine="espeak", detail="robotic, instant")
            for vid, label in cls.CURATED
        ]

    async def synth(self, text: str, wpm: float, voice: str | None = None) -> bytes:
        chosen = self._voice_arg(voice, "espeak") or settings.espeak_voice
        cmd = [
            settings.espeak_binary,
            "-v", chosen,
            "-s", str(int(round(wpm))),
            "--stdout",
        ]
        wav = await self._run(cmd, stdin_text=text)
        detected = _wav_sample_rate(wav)
        if detected:
            self._rate = detected
        return strip_wav_header(wav)

    @property
    def sample_rate(self) -> int:
        # espeak-ng emits 22050 Hz for every stock voice; the value observed on
        # the first synthesis wins if a build differs.
        return self._rate or 22050

    @staticmethod
    def available() -> bool:
        return shutil.which(settings.espeak_binary) is not None


class SayEngine(TTSEngine):
    """macOS built-in speech. Pre-installed on every Mac - nothing to download.

    `say` writes its output through CoreAudio, which wants a seekable
    destination for a WAV container, so each sentence goes to a scratch file
    that is read and deleted immediately. That is a per-sentence temporary of a
    second or two, not an episode file: no encoding happens, the episode is
    never assembled on disk, and streaming latency is unchanged.

    Rate is a direct flag (-r words per minute), so the pacing controller maps
    onto it exactly as it does for espeak.
    """

    name = "say"

    def __init__(self) -> None:
        self._rate: int | None = None

    #: Preferred first, when present. macOS ships dozens; these are the ones
    #: that read long-form prose well.
    PREFERRED = ["Samantha", "Alex", "Ava", "Tom", "Serena", "Daniel", "Karen", "Moira", "Fiona"]

    @classmethod
    @lru_cache(maxsize=1)
    def voices(cls) -> tuple:  # tuple so the cache can hold it
        if not cls.available():
            return ()
        try:
            out = subprocess.run(
                [settings.say_binary, "-v", "?"], capture_output=True, text=True, timeout=10
            ).stdout
        except Exception:  # pragma: no cover - depends on the host
            return ()
        found = {}
        for line in out.splitlines():
            # "Samantha            en_US    # Hello, my name is Samantha."
            parts = line.split()
            if len(parts) < 2 or not parts[1].startswith("en"):
                continue
            found[parts[0]] = parts[1].replace("_", "-")
        ordered = [v for v in cls.PREFERRED if v in found] + [
            v for v in sorted(found) if v not in cls.PREFERRED
        ]
        return tuple(
            Voice(id=f"say:{v}", label=v, engine="say", detail=found[v]) for v in ordered
        )

    async def synth(self, text: str, wpm: float, voice: str | None = None) -> bytes:
        import os
        import tempfile

        chosen = self._voice_arg(voice, "say") or settings.say_voice
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            cmd = [
                settings.say_binary,
                "-r", str(int(round(wpm))),
                "--data-format=LEI16@22050",
                "--file-format=WAVE",
                "-o", path,
            ]
            if chosen:
                cmd[1:1] = ["-v", chosen]
            await self._run(cmd, stdin_text=text)
            with open(path, "rb") as handle:
                wav = handle.read()
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        detected = _wav_sample_rate(wav)
        if detected:
            self._rate = detected
        return strip_wav_header(wav)

    @property
    def sample_rate(self) -> int:
        return self._rate or 22050

    @staticmethod
    def available() -> bool:
        import sys as _sys

        return _sys.platform == "darwin" and shutil.which(settings.say_binary) is not None


class DebugEngine(TTSEngine):
    """No speech: a soft tone whose length matches what the text would take.

    This exists so the timing logic, the streaming transport and the browser
    player can all be exercised on a machine with no TTS installed. It is never
    selected unless explicitly requested or nothing else is present.
    """

    name = "debug"

    #: 220 Hz carrier and a 2 Hz tremolo both complete a whole number of cycles
    #: in exactly one second, so one second of samples tiles seamlessly. Building
    #: it once and repeating it is ~50x faster than a per-sample Python loop,
    #: which otherwise dominates the test suite.
    _CYCLE_SECONDS = 1

    @staticmethod
    @lru_cache(maxsize=4)
    def _one_second(sample_rate: int) -> bytes:
        import array
        import math

        samples = array.array("h")
        for i in range(sample_rate):
            env = 0.15 * (0.6 + 0.4 * math.sin(2 * math.pi * 2.0 * i / sample_rate))
            samples.append(int(32767 * env * math.sin(2 * math.pi * 220.0 * i / sample_rate)))
        if sys.byteorder == "big":
            samples.byteswap()  # the stream is little-endian everywhere
        return samples.tobytes()

    @classmethod
    def voices(cls) -> list[Voice]:
        return [Voice(id="debug:tone", label="Placeholder tone", engine="debug",
                      detail="no speech engine installed")]

    async def synth(self, text: str, wpm: float, voice: str | None = None) -> bytes:
        words = max(1, len(text.split()))
        seconds = words / (max(wpm, 1.0) / 60.0)
        rate = settings.sample_rate
        cycle = self._one_second(rate)
        frames = int(seconds * rate)
        whole, remainder = divmod(frames, rate)
        return cycle * whole + cycle[: remainder * settings.sample_width]

    @staticmethod
    def available() -> bool:
        return True


#: The engines production is allowed to serve.
#:
#: The generation settings Phase 2 chose and Phase 6 measured. Copied from
#: `experiments/voice_identity.GENERATION` deliberately rather than imported:
#: the experiment layer is not a production dependency. Changing a number here
#: changes the voice, and invalidates every listening judgement made on it.
#:
#: §812, the owner 12.8, after hearing /admin's "How much feeling" card:
#: "change all voices in the app to the lively settings" - exaggeration 0.75
#: and cfg_weight 0.3 for every episode in every voice, from Chatterbox's
#: neutral 0.5 / 0.5. Every category, the grave ones included.
#:
#: §854, the owner 12.10, after hearing "Your own" on the same card: 0.7 /
#: 0.35 - Lively was "just a little too excited". Still every voice and
#: every category.
#:
#: §979: measured against 0.5/0.5, 0.6/0.4, 0.65/0.4 and 0.75/0.3 with takes a
#: thought long, 20 each: none was steadier or had more range. Kept; the
#: owner's choice by ear is still to come.
CHATTERBOX_GENERATION = {
    "exaggeration": 0.7,
    "cfg_weight": 0.35,
    "temperature": 0.8,
    "repetition_penalty": 1.2,
    "min_p": 0.05,
    "top_p": 1.0,
}


#: What a listening trial may ask for in place of the two settings that
#: decide how much feeling a reading carries (/admin's "How much feeling",
#: `expression_trial.py`). Chatterbox's own demo offers exaggeration from
#: 0.25 to 2 and its guidance for expressive speech is about 0.7 with
#: `cfg_weight` near 0.3; past 1.5 it stops being a reading. Temperature is how
#: far each draw may stray: today's 0.8 or calmer, to hear whether takes match
#: better and what it costs in life (§978). Nothing else in
#: `CHATTERBOX_GENERATION` can be asked for, and an episode never asks.
GENERATION_BOUNDS = {"exaggeration": (0.25, 1.5), "cfg_weight": (0.0, 1.0),
                     "temperature": (0.5, 0.8)}


def generation_with(overrides) -> dict:
    """`CHATTERBOX_GENERATION` with a trial's own numbers.

    Raises `ValueError`, naming the field, for anything that is not one of
    those numbers inside `GENERATION_BOUNDS`: a setting quietly clamped
    or ignored would be a take labelled as something it is not."""
    out = dict(CHATTERBOX_GENERATION)
    if not overrides:
        return out
    if not isinstance(overrides, dict):
        raise ValueError("generation must be an object")
    for name, value in overrides.items():
        if name not in GENERATION_BOUNDS:
            raise ValueError(f"{name!r} is not a setting a trial may change")
        low, high = GENERATION_BOUNDS[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not low <= float(value) <= high:
            raise ValueError(f"{name} must be a number from {low} to {high}")
        out[name] = round(float(value), 3)
    return out


def file_sha256(path) -> str:
    """The sha256 of a recording, the fingerprint `voice_bank` already uses."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def chunk_seed(reference_sha: str, text: str, salt: str = "") -> int:
    """The sampling seed for one chunk: the voice and the words, nothing else.

    §176. Every chunk used to be a fresh random draw at temperature 0.8, so
    the accent was re-rolled sentence by sentence and a regenerated episode
    never sounded like the first one. Seeded from what is being said and whose
    voice says it, the same sentence in the same voice is the same audio on
    every card and every run - a take that sounds right stays right, and one
    that does not can be named and reproduced. Neither the episode nor the
    chunk's position is in it, so a sentence two episodes share sounds alike.

    `salt` (`CHATTERBOX_SEED_SALT`) is the way out of a bad take: a seeded
    sentence that came out wrong comes out wrong every time, so changing the
    salt re-rolls every sentence at once while keeping them reproducible.
    """
    digest = hashlib.sha256(
        f"{reference_sha}\n{salt}\n{text}".encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def pcm_from_float(samples) -> bytes:
    """Float waveform in [-1, 1] to 16-bit little-endian PCM."""
    import numpy as np

    clipped = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


class ChatterboxEngine(TTSEngine):
    """Chatterbox Base: FAM's production voice.

    A thin adapter around the call Phase 6 validated on an RTX 4090
    (`phase6_4090_20260908T064113Z`: 2.992s search-to-first-listen warm, zero
    playback stalls). Nothing about the synthesis is reinvented here - the
    settings, the `inference_mode` wrapper, the tensor-to-PCM conversion and
    the 24 kHz rate are the measured ones.

    Three things this must get right, and one it deliberately cannot:

    * **Load the model once.** The cold load is ~10s on a 4090. Loaded models
      are cached on the class for the life of the process and `warm_up()` pays
      it at startup, so no listener ever does.
    * **Do not block the event loop.** Generation is blocking GPU work and runs
      in a worker thread, which is what lets Claude keep streaming underneath -
      the Phase 6 decoupling depends on it.
    * **One generation at a time.** A single card cannot run concurrent
      generations safely, so they serialise on a semaphore. A second listener
      queues behind the first; at ~4.6x realtime that is fine for a few and is
      a real capacity limit worth knowing.
    * **`wpm` is ignored.** Chatterbox exposes no speaking-rate control, so the
      pacing half of the duration contract does not apply: length is held by
      the budget and by trimming at a sentence boundary, not by speeding the
      voice up. This is a decided trade, not an oversight - see PROBLEMS.md.
      The parameter stays in the signature because `TTSEngine` defines it.
    """

    #: An episode's register is passed to `synth` (§792).
    takes_generation = True
    #: A seed may be asked for (§978, `ask`).
    takes_ask = True

    name = "chatterbox"
    levels_pace = True
    keeps_audio = True
    #: The rate the model emits at. Read back from the model once loaded, but
    #: needed before that for the stream header on the very first chunk.
    SAMPLE_RATE = 24000

    #: device -> loaded model. Shared by every request in the process.
    _loaded: dict = {}
    #: One card, one generation. Class-level so it is shared, and built lazily
    #: because a semaphore binds to the loop that first awaits it.
    _gate: "asyncio.Semaphore | None" = None
    #: Memoised availability, so /api/health does not re-import torch.
    _available: bool | None = None
    #: (device, recording sha) -> the model's prepared conditionals. Chatterbox
    #: re-read and re-embedded the recording on every chunk when handed a
    #: path; the result was identical each time, so it is computed once per
    #: recording (§176). Keyed on the fingerprint, not the path, so a file
    #: replaced on disk is a new voice rather than a stale cache.
    _conds: dict = {}
    #: path -> (mtime, size, sha): hashing a recording once, not per chunk.
    _shas: dict = {}
    #: Readings taken again for running twice their length (§652), since
    #: the worker started. Reported by the worker's health.
    retakes: int = 0
    #: Readings taken again for a held, sung note after the words (§856),
    #: and notes silenced because the retake sang too. Reported likewise.
    squeal_retakes: int = 0
    squeals_silenced: int = 0
    #: Readings that ran short (§931, P5.3): under `SAID_SHORT_RATIO` of
    #: their words' length. Reported only.
    short_readings: int = 0
    #: Every reading by its chunk's size in words (§931, P5.2): readings,
    #: retakes, squeal retakes and short readings under each bucket, so the
    #: worker's health says whether short chunks carry more than their share.
    by_words: dict = {}

    # -- configuration -----------------------------------------------------

    @staticmethod
    def reference_path() -> pathlib.Path:
        """The voice Chatterbox clones. Per-machine state, never in the repo."""
        configured = (settings.chatterbox_reference or "").strip()
        if configured:
            return pathlib.Path(configured).expanduser()
        return voice_store.voices_dir() / "reference_3.wav"

    @classmethod
    def reference_sha256(cls, reference: pathlib.Path | None = None) -> str:
        """The fingerprint of the recording being cloned, or "" if it is missing.

        What a worker reports in its identity (§176), so the app can tell two
        workers holding different recordings apart before a listener can.
        """
        path = pathlib.Path(reference or cls.reference_path())
        try:
            stat = path.stat()
        except OSError:
            return ""
        held = cls._shas.get(str(path))
        if held and held[0] == stat.st_mtime and held[1] == stat.st_size:
            return held[2]
        sha = file_sha256(path)
        cls._shas[str(path)] = (stat.st_mtime, stat.st_size, sha)
        return sha

    #: Where Chatterbox's weights come from. `from_pretrained` downloads them
    #: with no revision, so "which weights" is whatever `main` was on the day
    #: this machine first fetched them.
    WEIGHTS_REPO = "ResembleAI/chatterbox"

    @classmethod
    def weights_revision(cls) -> str:
        """The commit of the weights this machine holds, or "" if unknown.

        Read from the Hugging Face cache's `refs/main`, which records what
        `main` resolved to when the files were downloaded (§176). Reported by
        the worker so two pods on different weights can be told apart - the
        weights are not pinned, and this is how the revision to pin is found.
        """
        import os

        roots = []
        try:
            from huggingface_hub import constants

            roots.append(pathlib.Path(constants.HF_HUB_CACHE))
        except Exception:
            pass
        home = os.environ.get("HF_HOME")
        if home:
            roots.append(pathlib.Path(home) / "hub")
        roots.append(pathlib.Path.home() / ".cache" / "huggingface" / "hub")
        folder = "models--" + cls.WEIGHTS_REPO.replace("/", "--")
        for root in roots:
            ref = root / folder / "refs" / "main"
            try:
                return ref.read_text(encoding="utf-8").strip()
            except OSError:
                continue
        return ""

    @staticmethod
    def rights_path(reference: pathlib.Path) -> pathlib.Path:
        return reference.with_suffix(".rights.json")

    @classmethod
    def rights_cleared(cls, reference: pathlib.Path) -> tuple[bool, str]:
        """A cloned voice is somebody's voice. No record, no synthesis.

        The same three fields `tools/check_reference_audio.py` requires, asked
        again here because a gate that only runs in a tool is not a gate.
        """
        path = cls.rights_path(reference)
        if not path.exists():
            return False, f"no rights record at {path.name}"
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return False, f"{path.name} is not valid JSON: {exc}"
        for field_name in ("consent", "commercial_use", "synthetic_voice_cleared"):
            value = record.get(field_name)
            if str(value).strip().lower() not in ("yes", "true"):
                return False, f"{path.name} does not clear {field_name!r}"
        return True, "consent, commercial use and synthetic voice cleared"

    @classmethod
    def device(cls) -> str:
        """Where the model runs. CPU is refused, not chosen."""
        configured = (settings.chatterbox_device or "auto").strip().lower()
        if configured != "auto":
            return configured
        try:
            import torch

            if torch.cuda.is_available():
                return "cuda"
            if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
                return "mps"
        except Exception:
            pass
        return "cpu"

    # -- discovery ---------------------------------------------------------

    @classmethod
    def diagnose(cls) -> tuple[bool, str]:
        """Why this engine can or cannot serve, in one sentence."""
        try:
            import chatterbox.tts  # noqa: F401
        except Exception as exc:
            return False, f"chatterbox is not installed ({type(exc).__name__})"
        device = cls.device()
        if device == "cpu":
            # ~1x realtime or worse: the listener would hear silence. Refusing
            # is better than serving an episode that starves.
            return False, "no GPU: Chatterbox on CPU is slower than speech"
        reference = cls.reference_path()
        if not reference.exists():
            return False, f"no reference voice at {reference}"
        cleared, detail = cls.rights_cleared(reference)
        if not cleared:
            return False, detail
        pinned = settings.voice_reference_sha256
        if pinned and cls.reference_sha256(reference) != pinned:
            # §176: the wrong recording is a different voice. Refused here as
            # well as by the app's ladder, so a worker told the fingerprint
            # fails its own boot check instead of speaking in someone else's.
            return False, (f"{reference.name} is not the pinned recording "
                           f"(VOICE_REFERENCE_FINGERPRINT={pinned[:12]}…)")
        return True, f"{device}, cloning {reference.name}"

    @classmethod
    def available(cls) -> bool:
        if cls._available is None:
            cls._available = cls.diagnose()[0]
        return cls._available

    @classmethod
    def voices(cls) -> list:
        """Every voice in the bank (§147); the built-in recording only while
        the bank is empty (§703)."""
        if not cls.available():
            return []
        import voice_bank

        return [Voice(id=f"chatterbox:{v.slug}", label=v.label,
                      engine=cls.name, detail=v.description or "Chatterbox")
                for v in voice_bank.own_catalogue()]

    @classmethod
    def reference_for(cls, voice: str | None, sha: str = "") -> pathlib.Path:
        """The recording to clone for `voice`: the default, or a bank voice.

        A bank voice this machine was told about by fingerprint and has no
        copy of is an error naming `voice_bank.MISSING_MARKER`, never the
        default voice instead: the remote app reads that marker and sends the
        recording (§147). A voice id nobody knows any more - no fingerprint,
        no copy, not in the bank - is a stale choice, and gets the default
        voice rather than silence, as it always has.
        """
        import voice_bank

        # No voice named is the house voice (§703). A worker's own bank is
        # empty - it is sent recordings, it stores none - so there this is
        # still the recording it was built with, which the app only asks
        # for while its bank is empty too.
        house = voice_bank.own_house_slug()
        if voice_bank.is_default(voice):
            if not house:
                return cls.reference_path()
            voice, sha = house, ""
        slug = voice_bank.slug_of(voice)
        found = (voice_bank.local_reference(slug, sha)
                 or voice_bank.reference_from_bank(slug))
        if found is None and not sha:
            if house and house != slug:
                log.warning("voice %r is not in the bank; speaking %r", slug, house)
                return cls.reference_for(house)
            log.warning("voice %r is not in the bank; speaking the built-in "
                        "recording", slug)
            return cls.reference_path()
        if found is None:
            raise TTSUnavailable(
                f"{voice_bank.MISSING_MARKER}: voice {slug!r} is not on this "
                "machine; send its recording with the request")
        cleared, detail = cls.rights_cleared(found)
        if not cleared:
            raise TTSUnavailable(f"voice {slug!r}: {detail}")
        return found

    @classmethod
    def default_voice_id(cls) -> str:
        import voice_bank

        house = voice_bank.own_house_slug()
        return f"chatterbox:{house or cls.reference_path().stem}"

    # -- synthesis ---------------------------------------------------------

    @classmethod
    def _model(cls):
        device = cls.device()
        if device not in cls._loaded:
            from chatterbox.tts import ChatterboxTTS

            log.info("loading chatterbox on %s (one-time, ~10s)", device)
            model = ChatterboxTTS.from_pretrained(device=device)
            actual = str(getattr(model, "device", device))
            if actual.split(":")[0] != device.split(":")[0]:
                raise TTSUnavailable(
                    f"asked chatterbox for {device!r}, it loaded on {actual!r}")
            cls._loaded[device] = model
        return cls._loaded[device]

    def _synth_blocking(self, text: str, seed: int | None = None) -> tuple[bytes, int]:
        """The validated call and settings, plus the tensor-to-PCM conversion.

        Clones `self._reference` - the voice `synth` resolved (§147) - or the
        default recording when nothing resolved one. Two things changed in
        §176 and neither is a generation setting: the recording is prepared
        once rather than per chunk, and the chunk's sampling is seeded from
        the voice and its words (`CHATTERBOX_SEEDED=0` removes the seed). §446:
        `CHATTERBOX_FAST=1` runs the same settings through `chatterbox_speed`."""
        import numpy as np
        import torch

        reference = getattr(self, "_reference", None) or self.reference_path()
        sha = self.reference_sha256(reference)
        model = self._model()
        rate = int(getattr(model, "sr", self.SAMPLE_RATE))
        with torch.inference_mode():
            self._condition(model, reference, sha,
                            self._settings()["exaggeration"])
            salt = settings.chatterbox_seed_salt
            before = (type(self).retakes, type(self).squeal_retakes)
            self._seed_asked = seed
            pcm = self._take(model, text, sha, salt)
            # A retake is a different draw whatever was asked: its salt is
            # what `chunk_seed` is for, so the asked seed is for this take only.
            self._seed_asked = None
            if seed is not None:
                salt = f"{salt}\n{seed}"
            if settings.chatterbox_retake:
                pcm = self._retake_if_said_twice(model, text, sha, salt, pcm, rate)
            if settings.chatterbox_squeal_retake:
                pcm = self._retake_if_squealed(model, text, sha, salt, pcm, rate)
        self._count_reading(text, pcm, rate, before)
        return pcm, rate

    @classmethod
    def _count_reading(cls, text: str, pcm: bytes, rate: int, before: tuple) -> None:
        """One reading counted by its size (§931, P5.2), and a reading that
        ran short logged (P5.3) - "a reading ran short", with its ratio and
        words. Report only: nothing is retaken for it yet. Never raises."""
        try:
            import pace_level

            bucket = pace_level.word_bucket(text)
            row = cls.by_words.setdefault(
                bucket, {"readings": 0, "retakes": 0, "squeal_retakes": 0, "short": 0})
            row["readings"] += 1
            row["retakes"] += cls.retakes - before[0]
            row["squeal_retakes"] += cls.squeal_retakes - before[1]
            ratio = pace_level.said_ratio(pcm, rate, text, float(settings.target_wpm or 0))
            if ratio is not None and ratio < pace_level.SAID_SHORT_RATIO:
                cls.short_readings += 1
                row["short"] += 1
                log.warning("chatterbox: a reading ran short (%.2fx its words' "
                            "length, %d words): %r", ratio, len(text.split()), text[:120])
        except Exception:  # noqa: BLE001 - a count, never the reading
            log.debug("could not count a reading", exc_info=True)

    def _settings(self) -> dict:
        """The generation settings of this call: `CHATTERBOX_GENERATION`,
        unless a listening trial asked for its own (`synth(generation=)`)."""
        return getattr(self, "_generation", None) or CHATTERBOX_GENERATION

    def _take(self, model, text: str, sha: str, salt: str) -> bytes:
        """One reading of `text`, seeded from the voice, the words and `salt`."""
        import torch

        asked = getattr(self, "_seed_asked", None)
        if asked is not None:
            torch.manual_seed(asked)
        elif settings.chatterbox_seeded:
            torch.manual_seed(chunk_seed(sha, text, salt))
        # §446: the same call through a loop without Chatterbox's waste
        # when CHATTERBOX_FAST is on and the model is the one it mirrors;
        # otherwise exactly `model.generate`. The settings are the voice.
        import chatterbox_speed

        wav = chatterbox_speed.speak(model, text, self._settings())
        samples = wav.squeeze(0).detach().cpu().numpy()
        del wav
        return pcm_from_float(samples)

    #: Mixed into the seed of a second reading, so it is a different draw
    #: and still the same one every time (§176's reproducibility kept).
    RETAKE_SALT = "retake"

    def _retake_if_said_twice(self, model, text: str, sha: str, salt: str,
                              pcm: bytes, rate: int) -> bytes:
        """A reading that ran about twice its words' length, read once more.

        The owner heard an episode's first sentence twice in a row (11.16
        notes, and again 11.18 after §637's guard on the writer). The first
        chunk is that sentence alone (`speech_assembly`); Chatterbox's
        English model has no check against reading a text again; and a
        chunk is seeded from voice + words (§176), so a reading that went
        wrong went wrong every time that sentence was voiced - "some of the
        episodes", always the same ones. Measured with
        `pace_level.said_ratio`, the same measure /admin's report uses.

        Taken again from a second seed, and whichever take is nearer the
        planned length is kept - so a retake that comes out short, cut off,
        is not swapped in either. One retake at most; nothing is said in
        place of anything (no-filler). Never raises: the first take stands.
        `CHATTERBOX_RETAKE=0` turns it off."""
        try:
            import math

            import pace_level

            wpm = float(settings.target_wpm or 0)
            first = pace_level.said_ratio(pcm, rate, text, wpm)
            if first is None or first < pace_level.SAID_TWICE_RATIO:
                return pcm
            again = self._take(model, text, sha, f"{salt}\n{self.RETAKE_SALT}")
            second = pace_level.said_ratio(again, rate, text, wpm) or 0.0
            keep = second > 0 and abs(math.log(second)) < abs(math.log(first))
            type(self).retakes += 1
            log.warning("chatterbox: a reading ran %.1fx its words' length; taken "
                        "again (%.1fx), kept the %s: %r", first, second,
                        "retake" if keep else "first", text[:120])
            return again if keep else pcm
        except Exception:  # noqa: BLE001 - the first take stands
            log.warning("chatterbox: could not retake a long reading", exc_info=True)
            return pcm

    #: Mixed into the seed of a reading taken again for a squeal (§856): a
    #: different draw from the first take and from §652's retake.
    SQUEAL_SALT = "squeal"

    def _retake_if_squealed(self, model, text: str, sha: str, salt: str,
                            pcm: bytes, rate: int) -> bytes:
        """A reading with a held, sung note after its words, read once more.

        The owner, 12.10, with three recordings: "the voice randomly makes a
        loud, high pitched noise. It doesn't show up in the script". It is
        Chatterbox running on past its text - half a second of one vowel at
        twice the speaking pitch, clipping - more often since §812's Lively
        settings; `squeal.py` says how it is found. Seeded per chunk (§176),
        so a sentence that sang once sang every time: a second seed is the
        fix, as §652's is for a sentence said twice.

        The retake is kept when it has no note, or a shorter one, and is not
        itself said twice. When no clean take can be kept, the kept take's
        note is silenced (`squeal.silence`): a pause where the noise was, nothing
        said in its place. One retake at most. Never raises: the first take
        stands. `CHATTERBOX_SQUEAL_RETAKE=0` turns it off."""
        try:
            import squeal

            first = squeal.find(pcm, rate)
            if first is None:
                return pcm
            again = self._take(model, text, sha, f"{salt}\n{self.SQUEAL_SALT}")
            second = squeal.find(again, rate)
            type(self).squeal_retakes += 1
            keep_again = second is None or second.seconds < first.seconds
            if keep_again and self._said_twice(again, rate, text):
                keep_again = False
            kept, note = (again, second) if keep_again else (pcm, first)
            log.warning("chatterbox: a reading sang a held note (%s); taken again "
                        "(%s), kept the %s: %r", first.describe(),
                        second.describe() if second else "clean",
                        "retake" if keep_again else "first", text[:120])
            if note is not None:
                type(self).squeals_silenced += 1
                log.warning("chatterbox: no clean take to keep; silenced %s",
                            note.describe())
                kept = squeal.silence(kept, rate, note)
            return kept
        except Exception:  # noqa: BLE001 - the first take stands
            log.warning("chatterbox: could not retake a squeal", exc_info=True)
            return pcm

    @staticmethod
    def _said_twice(pcm: bytes, rate: int, text: str) -> bool:
        """§652's measure, asked of a squeal's retake before it is kept."""
        import pace_level

        ratio = pace_level.said_ratio(pcm, rate, text, float(settings.target_wpm or 0))
        return ratio is not None and ratio >= pace_level.SAID_TWICE_RATIO

    @classmethod
    def _condition(cls, model, reference: pathlib.Path, sha: str,
                   exaggeration: float | None = None) -> None:
        """Point the model at `reference`'s conditionals, preparing them once.

        The same call `generate(audio_prompt_path=...)` made on every chunk,
        made once per recording instead; `generate` with no path then uses
        `model.conds`. Only ever called under the one-generation gate.
        """
        if exaggeration is None:
            exaggeration = CHATTERBOX_GENERATION["exaggeration"]
        # Exaggeration is in the key because `generate` rewrites `conds.t3` in
        # place when asked for a different one - a shared cache entry must
        # never be one call's edit of another's.
        key = (str(getattr(model, "device", "")), sha or str(reference), exaggeration)
        held = cls._conds.get(key)
        if held is None:
            model.prepare_conditionals(str(reference), exaggeration=exaggeration)
            cls._conds[key] = model.conds
        else:
            model.conds = held

    async def synth(self, text: str, wpm: float, voice: str | None = None,
                    voice_sha: str = "", generation: dict | None = None,
                    ask: dict | None = None) -> bytes:
        """`wpm` is accepted and ignored - Chatterbox has no rate control.

        `voice` picks the recording to clone (§147): the default, or a voice
        from the bank. `voice_sha` is the worker's fingerprint for it.
        `generation` is a listening trial's exaggeration and cfg_weight
        (`generation_with`); an episode passes none and is spoken with
        `CHATTERBOX_GENERATION`.
        `ask` (§978) may name the `seed` to read from; `ask["seed_used"]`
        answers that it was."""
        seed = (ask or {}).get("seed")
        self._generation = generation_with(generation) if generation else None
        self._reference = self.reference_for(voice, voice_sha)
        if type(self)._gate is None:
            type(self)._gate = asyncio.Semaphore(1)
        async with type(self)._gate:
            # Off the event loop: generation is blocking GPU work, and Claude
            # has to keep streaming while it runs.
            pcm, rate = await asyncio.to_thread(
                self._synth_blocking, text, *(() if seed is None else (int(seed),)))
        if seed is not None:
            ask["seed_used"] = int(seed)
        self._rate = rate
        return pcm

    @property
    def sample_rate(self) -> int:
        rate = getattr(self, "_rate", None)
        if rate:
            return int(rate)
        model = self._loaded.get(self.device())
        return int(getattr(model, "sr", self.SAMPLE_RATE)) if model else self.SAMPLE_RATE


#: Chatterbox is FAM's production voice. It gates itself on being able to run:
#: no package, no GPU, no reference voice or uncleared rights and it reports
#: unavailable, `build_engine` falls through to the interim engine, and the
#: health report says `interim: true`. So this is live everywhere it can be and
#: nowhere it cannot, which is the switch - no separate flag to forget.
#:
#: espeak and macOS `say` are deliberately absent and are no longer production
#: options at all. They exist only if the host OS happens to provide them, so
#: relying on either means the deployed app sounds different, and worse, than
#: the laptop it was built on.
#:
#: **It is now chosen, not detected.** `settings.voice_backend` names which
#: machine fills the slot - `chatterbox` for the card in this process, `remote`
#: for the same model on a GPU somewhere else - and it defaults to
#: `chatterbox`, so a deployment that says nothing behaves exactly as it did
#: before the remote backend existed. That default is the guard PROBLEMS.md §61
#: asked for by name: a rented or hosted voice must never become what every
#: listener gets merely because nothing local was installed.
def _remote_engine():
    """Imported late: remote_voice.py imports this module for its base class."""
    from remote_voice import RemoteChatterboxEngine

    return RemoteChatterboxEngine


def production_engines() -> tuple:
    """The engine classes this deployment may serve, in preference order.

    Exactly one, always. There is no falling back from the remote voice to the
    local one or the other way round: substituting a different engine means a
    listener judging one backend by another's behaviour, and an operator
    debugging a GPU that was never being asked to speak.

    `MISTRAL_LISTENERS=1` puts Mistral in the slot (§1010). FAM's own voice is
    then not a second production engine: `mistral_voice.spare` reads out the
    episode Mistral failed in, and /admin says so.
    """
    import mistral_voice

    if mistral_voice.for_listeners():
        return (mistral_voice.ListenerVoice,)
    return own_engines()


def own_engines() -> tuple:
    """FAM's own voice, wherever its card is: what `VOICE_BACKEND` names."""
    if settings.voice_backend == "remote":
        return (_remote_engine(),)
    if settings.voice_backend == "none":
        return ()
    return PRODUCTION_ENGINES


def own_engine(voice: str | None = None) -> TTSEngine:
    """FAM's own voice for /admin's tools that try or check it, whoever reads
    to listeners. `engine_for_voice` unless that is Mistral."""
    engine = engine_for_voice(voice)
    if engine.name != "mistral":
        return engine
    for cls in own_engines():
        if cls.available():
            return cls()
    return PLACEHOLDER_ENGINE()


#: The in-process slot, and what `production_engines()` returns for every
#: backend but `remote`. Left as a module constant deliberately: it is what
#: `verify_voice.py` and the engine-contract tests name, and what they
#: substitute in order to exercise the fallback without a GPU.
PRODUCTION_ENGINES: tuple = (ChatterboxEngine,)

#: What a machine that cannot run the production engine gets instead: a tone,
#: not a voice.
#:
#: **There is no interim voice any more.** Piper held this slot and is gone -
#: package, engine class, config and dependency (PROBLEMS.md, and the commit
#: that removed it). It was removed rather than switched off because a
#: second engine that can speak is a second engine that can be *selected*, and
#: an app that quietly sounds worse than intended is the failure this project
#: has lost the most time to. A tone cannot be mistaken for FAM; a flat neural
#: voice can.
#:
#: So the honest states are exactly two: Chatterbox speaks, or nothing does and
#: everything says so - `engine_report()` reports `interim: true`, `demo.sh`
#: refuses to start quietly broken, and `build_engine` logs a warning naming
#: the reason Chatterbox was unavailable.
PLACEHOLDER_ENGINE = DebugEngine

#: Reachable only through `TTS_ENGINE`, which is a **development** override -
#: for deterministic tests and local work, never for a deployment. Production
#: ignores it entirely unless it names a production engine.
#:
#: `debug` is why this exists: the suite must run with no GPU, no model and no
#: credentials. espeak and macOS `say` remain reachable here for local work and
#: are not production voices - they exist only if the host OS happens to
#: provide them.
DEV_ENGINES = {
    "espeak": EspeakEngine,
    "say": SayEngine,
    "debug": DebugEngine,
}


def production_engine() -> TTSEngine | None:
    """The first production engine this machine can actually run, or None."""
    for cls in production_engines():
        if cls.available():
            return cls()
    return None


def build_engine(preference: str | None = None) -> TTSEngine:
    """The engine this process speaks with.

    Production does not choose. There is one production slot, filled by
    `PRODUCTION_ENGINES`; when it is empty there is no voice at all, only the
    placeholder tone, and the health report says so. `TTS_ENGINE` names a
    development engine and is honoured only because deterministic local tests
    need it - it cannot name a production engine into existence.
    """
    choice = (preference or settings.tts_engine or "auto").lower()
    if choice != "auto":
        cls = DEV_ENGINES.get(choice)
        if cls is None:
            raise TTSUnavailable(f"TTS engine '{choice}' is not a known engine")
        if not cls.available():
            raise TTSUnavailable(f"TTS engine '{choice}' is not installed or not configured")
        return cls()

    engine = production_engine()
    if engine is not None:
        return engine
    # Nothing can speak. Say why, at WARNING, every time an engine is built:
    # this used to be a flat-sounding voice nobody had chosen, which is a
    # failure that plays. A tone is a failure that is heard as one.
    for cls in production_engines():
        log.warning("%s is unavailable (%s); serving a placeholder tone, not a "
                    "voice", cls.name, cls.diagnose()[1])
    return PLACEHOLDER_ENGINE()


ENGINES = dict(DEV_ENGINES)


def list_voices() -> list[Voice]:
    """Every voice production may serve on this machine.

    espeak and `say` are gone from this list: they were never a production
    voice, and offering them in the picker made them one in practice.
    """
    voices: list[Voice] = []
    for cls in production_engines():
        voices.extend(cls.voices())
    if not voices:
        # Never empty: the picker must always have something in it, and a
        # placeholder tone that says what it is beats an empty control.
        voices.extend(PLACEHOLDER_ENGINE.voices())
    return voices


def default_voice() -> str | None:
    voices = list_voices()
    return voices[0].id if voices else None


def engine_for_voice(voice: str | None) -> TTSEngine:
    """Route a voice id to the engine that owns it.

    **A development engine is never selectable by a request.** This used to
    route on `ENGINES`, which is `DEV_ENGINES` - so `voice=debug:tone` from a
    browser returned the placeholder tone even on a machine where Chatterbox
    was loaded and working, because `DebugEngine.available()` is
    unconditionally True. `/api/health` went on reporting
    `selected: chatterbox`, since that asks `build_engine()`, which never sees
    the parameter. The interface said "voice: chatterbox" while a 220 Hz sine
    with a 2 Hz envelope played - which is exactly what a listener would
    describe as humming or buzzing.

    A page acquires that id honestly: `list_voices` offers the placeholder
    whenever the production slot is empty, so a tab opened while the voice
    file was still being placed, or during warm-up, picks it up and keeps
    sending it for the life of the session. Nothing later takes it back.

    This is the Piper failure in a new place, and CLAUDE.md already names it:
    an engine reached listeners three ways nobody chose, one of which was
    `engine_for_voice` falling back to it. Announcing was not enough then
    either. So production engines are matched first and a development id is
    refused outright while a real voice exists.

    What still works: `TTS_ENGINE=debug` selects a development engine, because
    that is a decision made on the server by whoever started it rather than by
    a query string, and `build_engine` honours it. And with no production
    engine at all, `build_engine` returns the placeholder anyway, so a machine
    that genuinely cannot speak still serves the tone rather than failing.
    """
    if voice and ":" in voice:
        name = voice.split(":", 1)[0]
        # `production_engines()`, not the static tuple: with VOICE_BACKEND=remote
        # the slot holds the remote engine, and matching against the in-process
        # one would let a request name a *different* backend than the deployment
        # serves - the substitution `production_engines()` exists to forbid.
        for cls in production_engines():
            if cls.name == name:
                if cls.available():
                    return cls()
                log.warning("voice %r is unavailable; falling back", voice)
                break
        else:
            # Only worth saying when there is a real voice being passed over.
            # With none, the placeholder is the honest answer, not an override.
            if name in DEV_ENGINES and production_engine() is not None:
                log.warning(
                    "ignoring development voice %r from a request: production "
                    "speaks with %s, and an engine nobody chose is how this "
                    "app has lost the most time", voice,
                    production_engine().name)
    return build_engine()


async def warm_up() -> None:
    """Load the speech model before the first listener needs it.

    A neural voice takes a second or more to load, and that cost would otherwise
    land on the first episode of the day - exactly where it is most visible.
    Doing it at startup makes every request behave like the second one.
    """
    engine = build_engine()
    if engine.name == "mistral":
        return  # nothing to load here, and it is paid by the word
    if engine.name == "remote":
        # Not for a remote voice (§338). The model lives on the worker, not
        # here: a pinned pod runs continuously with it loaded, and the
        # supervisor already verifies that worker by asking it. A synth from
        # here went to the transport the environment names - the serverless
        # endpoint, before the ladder had held the pod - so every boot
        # cold-started a serverless GPU for a sentence nobody heard, and held
        # the server's startup ~95 s while it did.
        log.info("speech engine remote: no warm-up - the worker holds the "
                 "model, and the voice supervisor verifies it")
        return
    try:
        await engine.synth("Ready.", 150)
        log.info("speech engine %s warmed up", engine.name)
    except Exception as exc:  # pragma: no cover - never block startup
        log.warning("could not warm up %s: %s", engine.name, exc)
        # For a remote voice this is the *only* moment anything performs the
        # real action before a listener does, so the answer is kept rather than
        # only logged: `/api/health` reports it, and "configured but never
        # reachable" stops looking like "configured".
        if engine.name == "remote":
            import remote_voice

            remote_voice.RemoteChatterboxEngine.record_failure(str(exc))


def engine_report() -> dict:
    """What the server can actually do right now — surfaced in /api/health.

    `interim` is the honest bit, and it now means something stronger than it
    used to: not "a stand-in voice is speaking" but "no voice is speaking at
    all". With Piper gone there is nothing between Chatterbox and the tone.

    The keys are unchanged so that `/api/health` keeps its shape; only what
    fills `interim_engine` changed, from a voice to the placeholder.
    """
    selected = build_engine()
    engines = production_engines()
    report = {
        "selected": selected.name,
        "backend": settings.voice_backend,
        "production_engines": [cls.name for cls in engines],
        "interim": not engines or production_engine() is None,
        "interim_engine": PLACEHOLDER_ENGINE.name,
        "debug": True,
        "voices": [v.as_dict() for v in list_voices()],
        "default_voice": default_voice(),
    }
    if settings.voice_backend == "remote":
        # Where the card is, and whether a real call has ever succeeded against
        # it. "Configured" and "reachable" are different questions and this
        # answers both separately - reporting only the first is the cheaper
        # question PROBLEMS.md §52 is about.
        import remote_voice
        import voice_control

        report["remote"] = remote_voice.report()
        # *How* the worker is found, beside whether it spoke. Two questions
        # that fail differently and are fixed in different places: a red
        # ladder is an infrastructure problem, and a green ladder with a
        # failed synthesis is a worker problem. Reporting one as the other is
        # what turns a five-minute fix into an afternoon (PROBLEMS.md §112).
        report["control"] = voice_control.report()
    return report
