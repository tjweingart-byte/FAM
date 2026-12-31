"""Mistral reading FAM's episodes, for admins who ask for it (§1009).

**Off unless `MISTRAL_VOICE=1`, and then only for an admin's own plays.** An admin
picks one of `VOICES` on /admin/voices; from then on the episodes they play,
on the web or the phone, are read by it. No listener can reach it: there is no
setting that turns it on for them, because adopting a hosted voice is a
decision nobody has made (rule:op-voice). What is owed first: Mistral's written
terms on training and keeping audio, the rights to the voices, and a listening
test with real listeners.

What makes it safe to have beside the voice everybody hears:

- **Nothing it says is kept.** `keeps_audio` is False, so its audio is never
  stored, never replayed to somebody else and never becomes the voice an
  episode is remembered in. The script is kept as any episode's is.
- **It never leaves an episode silent.** `instead` is the engine the episode
  would have had. If Mistral fails, is out of money or passes the day's ceiling,
  that engine reads the rest, and it is said on /admin. Why the rest and not
  the one piece: two voices taking turns is worse than one change.
- **A daily ceiling in dollars** (`MISTRAL_DAILY_DOLLARS`), taken before a piece is
  sent, because a ceiling checked afterwards is not one.

It is sent the words as spoken (`spoken_text`), without FAM's respellings:
those are written for Chatterbox and break a name Mistral says correctly.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import re
import threading
import time
import wave
from collections import deque
from typing import Optional

import httpx

from audio_utils import silence
from config import settings
from tts import TTSEngine

log = logging.getLogger("fam.mistral")

HOST = "api.mistral.ai"
MODEL = "voxtral-mini-tts-3-1"
#: Billed on the characters sent (docs.mistral.ai, the model's page, 2026-12-31).
DOLLARS_PER_MILLION_CHARACTERS = 13.0
#: Mistral's own voices, which it may retire with 30 days' notice: the two the
#: bake-off read with most (§987, §997).
VOICES = {
    "sky": {"id": "voice_1786", "name": "Sky", "about": "British woman"},
    "howard": {"id": "voice_3147", "name": "Howard", "about": "British man"},
}
#: What Mistral makes: one rate, which is FAM's own. Nothing is resampled.
RATE = 24000
#: 800 characters took it eight seconds, and FAM sends at most about 400.
TIMEOUT = httpx.Timeout(30.0, connect=5.0)
#: Nobody speaks this fast: less audio than this is a broken answer.
MOST_WORDS_A_SECOND = 7.0

_LOCK = threading.Lock()
#: Dollars sent today: {UTC day: dollars}. Read once from the day's count, so
#: a restart does not forget what was spent.
_SPENT: dict = {}
#: The last plays, newest first, for the admin who asked for them.
_RECENT: deque = deque(maxlen=40)


class MistralError(RuntimeError):
    """Said to the admin, so in plain words."""


def _key() -> str:
    return os.environ.get("MISTRAL_API_KEY", "").strip()


def ready() -> tuple[bool, str]:
    """(whether an admin may be read to by Mistral, why not)."""
    if not settings.mistral_voice:
        return False, "Switched off. Set MISTRAL_VOICE=1 on the server to try it."
    if not _key():
        return False, "MISTRAL_API_KEY is not set on the server."
    return True, ""


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def spent_today() -> float:
    """Dollars sent to Mistral today. Reads the count once a day; never raises."""
    day = _day()
    with _LOCK:
        if day not in _SPENT:
            before = 0.0
            try:
                import provider_usage

                if provider_usage.exists():
                    provider_usage.flush()
                    before = sum(float(r["usd"] or 0) for r in provider_usage.store().spend_since(day)
                                 if r["model"] == f"mistral:{MODEL}")
            except Exception as exc:  # noqa: BLE001 - counted from here then
                log.warning("could not read what Mistral has cost today: %s", exc)
            _SPENT.clear()
            _SPENT[day] = before
        return _SPENT[day]


def _take(dollars: float) -> None:
    """Take this much of the day's ceiling, or refuse."""
    spent_today()
    with _LOCK:
        day = _day()
        if _SPENT.get(day, 0.0) + dollars > float(settings.mistral_daily_dollars):
            raise MistralError(f"today's ${settings.mistral_daily_dollars:g} for Mistral is spent")
        _SPENT[day] = _SPENT.get(day, 0.0) + dollars


def _give_back(dollars: float) -> None:
    with _LOCK:
        for day in _SPENT:
            _SPENT[day] = max(0.0, _SPENT[day] - dollars)


def plain(text: str) -> str:
    """The words with nothing Mistral would read as an instruction: it takes
    `[pause]` and `[emotion=sad]` as tags, and says neither."""
    return " ".join(re.sub(r"[\[\]]", " ", text).split())


def _samples(answer: httpx.Response) -> bytes:
    """The 16-bit samples in the WAV it sends inside JSON. Its `pcm` is floats."""
    try:
        with wave.open(io.BytesIO(base64.b64decode(answer.json()["audio_data"]))) as sound:
            shape = (sound.getnchannels(), sound.getsampwidth(), sound.getframerate())
            pcm = sound.readframes(sound.getnframes())
    except (ValueError, KeyError, TypeError, EOFError, wave.Error) as exc:
        raise MistralError("Mistral sent something that is not a recording") from exc
    if shape != (1, 2, RATE):
        raise MistralError(f"Mistral sent sound FAM cannot play as it is {shape}")
    return pcm


async def _ask(text: str, voice_id: str) -> bytes:
    """One request. Raises `MistralError` with why; `.again` says it may pass."""
    import provider_usage

    # No `expressiveness`: turned up, it slurred one ending of six (§1007).
    body = {"model": MODEL, "input": text, "voice_id": voice_id,
            "response_format": "wav", "language": "en"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            answer = await client.post(f"https://{HOST}/v1/audio/speech", json=body, headers={
                "Authorization": f"Bearer {_key()}"})
    except httpx.HTTPError as exc:
        why = type(exc).__name__
        provider_usage.record("mistral", False, why=why)
        error = MistralError(f"Mistral did not answer ({why})")
        error.again = not isinstance(exc, httpx.ReadTimeout)
        raise error from exc
    provider_usage.record("mistral", answer.status_code < 400,
                          why="" if answer.status_code < 400 else f"HTTP {answer.status_code}")
    if answer.status_code >= 400:
        said = {401: "the key was refused", 402: "the account has no credit left, or "
                "pay-as-you-go is off", 404: "it no longer has this voice",
                429: "too much at once"}.get(answer.status_code, "an error on its side"
                                             if answer.status_code >= 500 else "it refused the request")
        error = MistralError(f"Mistral answered {answer.status_code}: {said}")
        error.again = answer.status_code == 429 or answer.status_code >= 500
        raise error
    return _samples(answer)


async def say(text: str, slug: str) -> tuple[bytes, float]:
    """`(audio, dollars)` for these words. Raises `MistralError`."""
    text = plain(text)
    if not text:
        return b"", 0.0
    dollars = len(text) / 1e6 * DOLLARS_PER_MILLION_CHARACTERS
    await asyncio.to_thread(_take, dollars)
    try:
        try:
            pcm = await _ask(text, VOICES[slug]["id"])
        except MistralError as exc:
            if not getattr(exc, "again", False):
                raise
            await asyncio.sleep(0.5)
            pcm = await _ask(text, VOICES[slug]["id"])
    except MistralError:
        # Mistral bills only what it answers.
        _give_back(dollars)
        raise
    import provider_usage

    provider_usage.spend("voice", f"mistral:{MODEL}", usd=dollars)
    if len(pcm) / 2 / RATE < len(text.split()) / MOST_WORDS_A_SECOND:
        raise MistralError("Mistral sent back less speech than the words need")
    return pcm, dollars


class MistralEngine(TTSEngine):
    """One episode read by Mistral, or by `instead` from where Mistral fails."""

    name = "mistral"
    keeps_audio = False       # never stored, never served to anybody else
    levels_pace = True        # FAM's joins and finish, as on the recordings

    def __init__(self, slug: str, instead: TTSEngine, instead_voice: Optional[str] = None,
                 listener: str = "", asked: str = "") -> None:
        self.slug, self.instead, self.instead_voice = slug, instead, instead_voice
        #: Read by the pipeline. Mistral keeps its own pace and says names itself.
        self.own_pace, self.respells = True, False
        self.hosted = True
        self.why = ""
        self._owed = 0.0
        self.play = {"listener": listener, "asked": asked, "voice": VOICES[slug]["name"],
                     "at": time.time(), "dollars": 0.0, "pieces": 0, "why": ""}
        self._noted = False

    @property
    def sample_rate(self) -> int:
        return self.instead.sample_rate

    def take_cost(self) -> float:
        """Dollars spent since this was last asked, for the ledger."""
        owed, self._owed = self._owed, 0.0
        return owed

    async def synth(self, text: str, wpm: float, voice: str | None = None) -> bytes:
        if not self._noted:
            self._noted = True
            _RECENT.appendleft(self.play)
        if not self.why:
            try:
                pcm, dollars = await say(text, self.slug)
                self._owed += dollars
                self.play["dollars"] += dollars
                self.play["pieces"] += 1
                return pcm
            except MistralError as exc:
                self._give_up(str(exc))
            except Exception as exc:  # noqa: BLE001 - never a silent episode
                log.exception("Mistral failed")
                self._give_up(f"Mistral failed ({type(exc).__name__})")
        return await self._read_instead(text, wpm)

    def _give_up(self, why: str) -> None:
        import pipeline_errors

        self.why = self.play["why"] = why
        self.name, self.own_pace, self.hosted = self.instead.name, False, False
        log.warning("%s; FAM's own voice reads the rest", why)
        pipeline_errors.record("voice", "Mistral could not read an admin's episode",
                               f"{why}. FAM's own voice read the rest.",
                               severity=pipeline_errors.NOTICE)

    async def _read_instead(self, text: str, wpm: float) -> bytes:
        """In pieces FAM's own voice can hold, and with its respellings."""
        from pronunciation import respell
        from speech_assembly import by_thought

        groups = by_thought(re.split(r"(?<=[.!?])\s+", text.strip()))
        out = []
        for group in groups:
            pcm = await self.instead.synth(respell(" ".join(group)), wpm, self.instead_voice)
            if out and pcm:
                out.append(silence(settings.seam_gap, self.sample_rate))
            out.append(pcm)
        return b"".join(out)


def engine_for(slug: str, instead: TTSEngine, instead_voice: Optional[str] = None,
               listener: str = "", asked: str = "") -> Optional[MistralEngine]:
    """The engine for an admin who chose `slug`, or None to leave it as it was."""
    if slug not in VOICES or not ready()[0] or instead.sample_rate != RATE:
        return None
    return MistralEngine(slug, instead, instead_voice, listener, asked)


def recent(listener: str) -> list:
    """This admin's own last plays: what they asked is nobody else's to read."""
    mine = [p for p in list(_RECENT) if listener and p["listener"] == listener]
    return [{k: (round(v, 4) if k == "dollars" else v) for k, v in p.items() if k != "listener"}
            for p in mine[:8]]


def status() -> dict:
    """For /api/health: the switch, and whether it could work. No key, no
    store opened."""
    on, why = ready()
    return {"on": bool(settings.mistral_voice), "ready": on, "why": why, "heard_by": "admins who choose it"}
