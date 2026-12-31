"""Mistral reading FAM's episodes: for admins who ask (§1009), or for everybody (§1010).

Two switches, both off, and both need `MISTRAL_API_KEY`.

**`MISTRAL_VOICE=1`: an admin's own plays.** An admin picks one of `VOICES` on
/admin/voices, and the episodes they play are read by it (`MistralEngine`). Nothing
it says is kept or reaches anybody else.

**`MISTRAL_LISTENERS=1`: the voice everybody hears** (`ListenerVoice`). It takes the
one production slot (`tts.production_engines`), its voices are the bank every
surface draws from and lists (`voice_bank.catalogue`), and its audio is kept and
replayed as any production voice's is, under its own ids. With no key the switch
does nothing and says so, rather than leave FAM with no voice.

What holds for both:

- **An episode is not left silent while FAM's own voice can speak.** If Mistral
  fails or the day's ceiling is reached, FAM's own voice (`spare`: the one
  `VOICE_BACKEND` names, for as long as it is set up) reads the rest, and /admin says so.
  Why the rest and not the one piece: two voices taking turns is worse than one
  change. Such a reading is never kept under Mistral's name.
- **A daily ceiling in dollars**, taken before a piece is sent, because a
  ceiling checked afterwards is not one.
- **Private searches and attached files go to the listeners' voice too** (the owner,
  §1014), and listeners are told: its models are previews, which it may learn
  from. `MISTRAL_PRIVATE=0` keeps them with FAM's own voice, and with none of it
  left refuses them in words. An admin's trial is never sent them.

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
#: Mistral's own voices for English, as it listed them on 2026-12-31. It may
#: retire one with 30 days' notice. Three of them have moods, which are voices of
#: their own to Mistral. An admin can try any; listeners get `LISTENERS_HEAR`.
VOICES = {
    "sky": {"id": "voice_1786", "name": "Sky", "about": "British woman"},
    "howard": {"id": "voice_3147", "name": "Howard", "about": "British man"},
    "harriet": {"id": "voice_590", "name": "Harriet", "about": "British woman"},
    "mary": {"id": "voice_1787", "name": "Mary", "about": "British woman"},
    "jane": {"id": "gb_jane_neutral", "name": "Jane", "about": "British woman"},
    "david": {"id": "voice_1788", "name": "David", "about": "British man"},
    "fred": {"id": "voice_591", "name": "Fred", "about": "British man"},
    "hugo": {"id": "voice_3149", "name": "Hugo", "about": "British man"},
    "oliver": {"id": "gb_oliver_neutral", "name": "Oliver", "about": "British man"},
    "sheila": {"id": "voice_478", "name": "Sheila", "about": "American woman"},
    "margaret": {"id": "voice_447", "name": "Margaret", "about": "American woman"},
    "james": {"id": "voice_3150", "name": "James", "about": "American man"},
    "rob": {"id": "voice_485", "name": "Rob", "about": "American man"},
    "paul": {"id": "en_paul_neutral", "name": "Paul", "about": "American man"},
    "oliver-curious": {"id": "gb_oliver_curious", "name": "Oliver, Curious", "about": "British man"},
    "oliver-confident": {"id": "gb_oliver_confident", "name": "Oliver, Confident",
                         "about": "British man"},
    "jane-confident": {"id": "gb_jane_confident", "name": "Jane, Confident",
                       "about": "British woman"},
    "paul-confident": {"id": "en_paul_confident", "name": "Paul, Confident",
                       "about": "American man"},
}
#: The owner's ten, in the order they gave them (§1013). The first is the house
#: voice: the one that reads when nobody picked. `MISTRAL_VOICES` replaces the list.
LISTENERS_HEAR = ("howard", "harriet", "oliver-curious", "oliver-confident", "mary", "david",
                  "jane-confident", "margaret", "james", "paul-confident")
#: What Mistral makes: one rate, which is FAM's own. Nothing is resampled.
RATE = 24000
#: 800 characters took it eight seconds, and FAM sends at most about 400.
TIMEOUT = httpx.Timeout(30.0, connect=5.0)
#: Nobody speaks this fast: less audio than this is a broken answer.
MOST_WORDS_A_SECOND = 7.0
#: Pauses before asking a listener's piece again, when asking again may help.
AGAIN_SECONDS = (0.5, 1.5)
#: After a failure, new episodes start in FAM's own voice for this long, rather
#: than each waiting for the same answer.
REST_SECONDS = 60.0
#: A voice Mistral said it no longer has is not offered for this long.
GONE_SECONDS = 3600.0

_LOCK = threading.Lock()
#: Dollars sent today: {UTC day: dollars}. FAM and fam-worker write one count, so
#: it is read again every `SHARED_SECONDS` and one ceiling holds for both (§1014).
_SPENT: dict = {}
SHARED_SECONDS = 15.0
_READ: dict = {"at": 0.0}
#: The last plays, newest first, for the admin who asked for them.
_RECENT: deque = deque(maxlen=40)
#: The listeners' voice since this process started, for /admin and health.
_SINCE: dict = {"pieces": 0, "failed": 0, "left_out": 0, "last_failure": "", "last_failure_at": 0.0,
                "last_spoke_at": 0.0}
#: Voices Mistral said it does not have: {slug: when}.
_GONE: dict = {}
#: When new episodes may start with Mistral again (`time.monotonic`).
_REST: dict = {"until": 0.0}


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


def for_listeners() -> bool:
    """Whether Mistral is the voice everybody hears. Never without a key: a
    switch thrown too early leaves FAM's own voice speaking."""
    return bool(settings.mistral_listeners) and bool(_key())


def cast() -> list:
    """The slugs listeners are read to in, the house voice first: the owner's
    list, or `MISTRAL_VOICES`, less any Mistral has just said it has retired."""
    named = [w.strip().lower() for w in (settings.mistral_voices or "").split(",")]
    chosen = list(dict.fromkeys(w for w in named if w in VOICES)) or list(LISTENERS_HEAR)
    now = time.time()
    held = [w for w in chosen if now - _GONE.get(w, 0.0) >= GONE_SECONDS]
    return held or chosen


def unknown_voices() -> list:
    """Names in `MISTRAL_VOICES` that are no voice of Mistral's, for the page."""
    return [w.strip() for w in (settings.mistral_voices or "").split(",")
            if w.strip() and w.strip().lower() not in VOICES]


def ceiling() -> float:
    """Dollars a UTC day: the listeners' once they are read to by Mistral."""
    return float(settings.mistral_listener_dollars if for_listeners()
                 else settings.mistral_daily_dollars)


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def spent_today() -> float:
    """Dollars sent to Mistral today, by FAM and fam-worker together: what the
    other sent is seen within about half a minute. Never raises."""
    day, now = _day(), time.monotonic()
    with _LOCK:
        if day in _SPENT:
            if now - _READ["at"] < SHARED_SECONDS:
                return _SPENT[day]
            # One caller looks; the others go on with what is known.
            _READ["at"] = now
    counted = 0.0
    try:
        import provider_usage

        if provider_usage.exists():
            provider_usage.flush()
            counted = sum(float(r["usd"] or 0) for r in provider_usage.store().spend_since(day)
                          if r["model"] == f"mistral:{MODEL}")
    except Exception as exc:  # noqa: BLE001 - counted from here then
        log.warning("could not read what Mistral has cost today: %s", exc)
    with _LOCK:
        # Never less than is known here: what was just taken may not be written yet.
        spent = max(counted, _SPENT.get(day, 0.0))
        _SPENT.clear()
        _SPENT[day] = spent
        _READ["at"] = time.monotonic()
        return spent


def _take(dollars: float) -> None:
    """Take this much of the day's ceiling, or refuse."""
    spent_today()
    with _LOCK:
        day = _day()
        if _SPENT.get(day, 0.0) + dollars > ceiling():
            raise MistralError(f"today's ${ceiling():g} for Mistral is spent")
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


def _refused_for(answer: httpx.Response) -> str:
    """What Mistral's own filter took these words for ("hate and discrimination"),
    or "" when this is any other failure (§1019)."""
    try:
        said = answer.json()
        if said.get("type") != "guardrail_violation":
            return ""
        kinds = [kind.replace("_", " ") for guard in said.get("guardrails") or []
                 for found in guard.values()
                 for kind, about in (found.get("categories") or {}).items()
                 if about.get("violated")]
        return ", ".join(dict.fromkeys(kinds)) or "it did not say what for"
    except (ValueError, AttributeError, TypeError):
        return ""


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
    if answer.status_code < 400:
        provider_usage.record("mistral", True)
    else:
        # Its own words, for /admin: a 403 on a good key said nothing (§1014).
        try:
            told = answer.json()
            told = str(told.get("message") or told.get("detail") or "")
        except (ValueError, AttributeError):
            told = ""
        refused = _refused_for(answer)
        if refused:
            told = f"{told} ({refused})".strip()
        provider_usage.record("mistral", False, why=f"HTTP {answer.status_code} {told}".strip())
        log.warning("Mistral answered %s: %s", answer.status_code, told[:300])
        said = {401: "the key was refused", 402: "the account has no credit left, or "
                "pay-as-you-go is off", 404: "it no longer has this voice",
                429: "too much at once"}.get(answer.status_code, "an error on its side"
                                             if answer.status_code >= 500 else "it refused the request")
        if refused:
            said = f"its filter refused these words ({refused})"
        error = MistralError(f"Mistral answered {answer.status_code}: {said}")
        # Its filter says the same about the same words every time (§1019).
        error.refused = refused
        error.again = not refused and (answer.status_code in (403, 429)
                                       or answer.status_code >= 500)
        error.gone = answer.status_code == 404
        raise error
    return _samples(answer)


async def say(text: str, slug: str, pauses: tuple = AGAIN_SECONDS[:1],
              source: str = "voice") -> tuple[bytes, float]:
    """`(audio, dollars)` for these words, asked again after each of `pauses`
    while that may help. Raises `MistralError`."""
    text = plain(text)
    if not text:
        return b"", 0.0
    dollars = len(text) / 1e6 * DOLLARS_PER_MILLION_CHARACTERS
    await asyncio.to_thread(_take, dollars)
    try:
        for pause in (*pauses, None):
            try:
                pcm = await _ask(text, VOICES[slug]["id"])
                break
            except MistralError as exc:
                if pause is None or not getattr(exc, "again", False):
                    raise
                await asyncio.sleep(pause)
    except MistralError:
        # Mistral bills only what it answers.
        _give_back(dollars)
        raise
    import provider_usage

    provider_usage.spend(source, f"mistral:{MODEL}", usd=dollars)
    if len(pcm) / 2 / RATE < len(text.split()) / MOST_WORDS_A_SECOND:
        raise MistralError("Mistral sent back less speech than the words need")
    return pcm, dollars


async def _read_by_fam(engine: TTSEngine, voice: Optional[str], text: str, wpm: float) -> bytes:
    """In pieces FAM's own voice can hold, and with its respellings."""
    from pronunciation import respell
    from speech_assembly import by_thought

    out = []
    for group in by_thought(re.split(r"(?<=[.!?])\s+", text.strip())):
        pcm = await engine.synth(respell(" ".join(group)), wpm, voice)
        if out and pcm:
            out.append(silence(settings.seam_gap, engine.sample_rate))
        out.append(pcm)
    return b"".join(out)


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
        return await _read_by_fam(self.instead, self.instead_voice, text, wpm)


# ---------------------------------------------------------------------------
# The voice everybody hears (§1010)
# ---------------------------------------------------------------------------
def spare() -> tuple[Optional[TTSEngine], Optional[str]]:
    """`(FAM's own engine, the voice to ask it for)` while it is set up, else
    `(None, None)`. "Set up" is `available()`: with RunPod's endpoint gone from
    the environment there is no spare, and nothing has to be told so."""
    import voice_bank
    from tts import own_engines

    for cls in own_engines():
        try:
            if not cls.available():
                continue
            engine = cls()
            if int(engine.sample_rate) != RATE:
                continue
            slug = voice_bank.own_house_slug()
            return engine, (f"{cls.name}:{slug}" if slug else None)
        except Exception:  # noqa: BLE001 - then there is no spare
            log.exception("could not look at FAM's own voice")
    return None, None


def _gate():
    """Turns at Mistral, the listener nearest silence first (§609). One for
    each event loop: its futures belong to the loop that made them."""
    import voice_schedule

    loop = asyncio.get_running_loop()
    held = getattr(loop, "_fam_mistral_gate", None)
    if held is None or held.size != max(1, settings.mistral_concurrency):
        held = voice_schedule.DeadlineGate(settings.mistral_concurrency)
        try:
            loop._fam_mistral_gate = held
        except AttributeError:  # a loop with fixed attributes: no queue
            pass
    return held


class ListenerVoice(TTSEngine):
    """Mistral in the production slot. One is made for each episode."""

    name = "mistral"
    keeps_audio = True
    levels_pace = True        # FAM's joins and finish, as for the voice before it
    #: Voiced just in time, so an episode left part-way is not paid for whole.
    shares_workers = True
    respells = False

    def __init__(self) -> None:
        self.own_pace = True
        self.hosted = True
        #: Set once anything but the voice asked for has spoken: not kept.
        self.voice_unconfirmed = False
        self.why = ""
        self._slug = ""
        self._spare: tuple = (None, None)
        self._owed = 0.0

    @classmethod
    def available(cls) -> bool:
        return for_listeners()

    @classmethod
    def diagnose(cls) -> tuple[bool, str]:
        if not settings.mistral_listeners:
            return False, "MISTRAL_LISTENERS is off"
        if not _key():
            return False, "MISTRAL_API_KEY is not set on the server"
        return True, f"Mistral, {MODEL}"

    @classmethod
    def voices(cls) -> list:
        from tts import Voice

        return [Voice(id=f"mistral:{slug}", engine=cls.name,
                      # "Sky (British)", as FAM's own are "Arthur (English)".
                      label=f"{VOICES[slug]['name']} ({VOICES[slug]['about'].split()[0]})",
                      detail=VOICES[slug]["about"]) for slug in cast()]

    @classmethod
    def default_voice_id(cls) -> str:
        return f"mistral:{cast()[0]}"

    @property
    def sample_rate(self) -> int:
        return RATE

    def take_cost(self) -> float:
        owed, self._owed = self._owed, 0.0
        return owed

    async def synth(self, text: str, wpm: float, voice: str | None = None) -> bytes:
        import voice_schedule

        turn = voice_schedule.CURRENT.get()
        ahead = bool(turn and turn.ahead)
        if not self._slug:
            slug = (voice or "").split(":", 1)[-1].strip().lower()
            self._slug = slug if slug in VOICES else cast()[0]
            if not ahead and time.monotonic() < _REST["until"]:
                # It failed for somebody a moment ago. With no spare it is asked.
                self._spare = spare()
                if self._spare[0] is not None:
                    self._hand_over("Mistral failed for another episode just before", quiet=True)
        if not self.why:
            try:
                return await self._speak(text, ahead)
            except MistralError as exc:
                why = str(exc)
                if getattr(exc, "refused", "") and spare()[0] is None:
                    # Not Mistral failing: `pipeline._refused` leaves out the
                    # line it will not read and the episode goes on (§1019).
                    raise
            except Exception as exc:  # noqa: BLE001 - never a silent episode
                log.exception("Mistral failed")
                why = f"Mistral failed ({type(exc).__name__})"
            self._note_failure(why)
            if ahead:
                # Nobody is waiting: tried again later, never at the spare's price.
                raise MistralError(why)
            self._spare = spare()
            if self._spare[0] is None:
                _record("Mistral could not read an episode",
                        f"{why}. FAM has no other voice set up, so the episode stopped.")
                raise MistralError(why)
            self._hand_over(why)
        return await _read_by_fam(self._spare[0], self._spare[1], text, wpm)

    async def _speak(self, text: str, ahead: bool) -> bytes:
        source = AHEAD if ahead else "voice"
        async with _gate():
            tried = {self._slug}
            while True:
                try:
                    pcm, dollars = await say(text, self._slug, AGAIN_SECONDS, source)
                    break
                except MistralError as exc:
                    if not getattr(exc, "gone", False):
                        raise
                    _GONE[self._slug] = time.time()
                    left = [w for w in cast() if w not in tried]
                    if not left:
                        raise
                    _record("Mistral no longer has a voice listeners are given",
                            f"{VOICES[self._slug]['name']} was refused, so "
                            f"{VOICES[left[0]]['name']} is read instead. Take it out of "
                            "MISTRAL_VOICES.")
                    self._slug = left[0]
                    tried.add(self._slug)
                    self.voice_unconfirmed = True
        self._owed += dollars
        _SINCE["pieces"] += 1
        _SINCE["last_spoke_at"] = time.time()
        return pcm

    @staticmethod
    def note_left_out() -> None:
        """One line Mistral refused is not in what was heard (§1019)."""
        _SINCE["left_out"] += 1

    @staticmethod
    def _note_failure(why: str) -> None:
        _SINCE.update(failed=_SINCE["failed"] + 1, last_failure=why,
                      last_failure_at=time.time())
        _REST["until"] = time.monotonic() + REST_SECONDS

    def _hand_over(self, why: str, quiet: bool = False) -> None:
        """FAM's own voice reads from here, and none of it is kept as Mistral's."""
        self.why = why
        self.own_pace, self.hosted, self.voice_unconfirmed = False, False, True
        log.warning("%s; FAM's own voice reads the rest", why)
        if not quiet:
            _record("Mistral could not read an episode", f"{why}. FAM's own voice read the rest.")


#: What voicing ahead is counted as, so its own allowance outlives a restart.
AHEAD = "voice ahead"


def _record(what: str, detail: str) -> None:
    import pipeline_errors

    pipeline_errors.record("voice", what, detail)


def spent_ahead() -> float:
    """Dollars spent today on episodes nobody had asked for yet."""
    import provider_usage

    if not provider_usage.exists():
        return 0.0
    provider_usage.flush()
    return sum(float(r["usd"] or 0) for r in provider_usage.store().spend_since(_day())
               if r["source"] == AHEAD)


def may_voice_ahead() -> tuple[bool, str]:
    """Whether to voice an episode nobody has asked for yet, and why: every one
    is paid for whether or not it is heard, so it has an allowance of its own."""
    allowance = float(settings.mistral_ahead_dollars)
    if allowance <= 0:
        return False, "Mistral is paid by the word and MISTRAL_AHEAD_DOLLARS is 0"
    try:
        spent = spent_ahead()
    except Exception as exc:  # noqa: BLE001 - not known is not free
        log.warning("could not read what voicing ahead has cost today: %s", exc)
        return False, "what voicing ahead cost today could not be read"
    if spent >= allowance:
        return False, f"today's ${allowance:g} for voicing ahead with Mistral is spent"
    if spent_today() >= ceiling():
        return False, f"today's ${ceiling():g} for Mistral is spent"
    if time.monotonic() < _REST["until"]:
        return False, "Mistral has just failed; trying again in a minute"
    return True, f"Mistral, ${spent:.2f} of today's ${allowance:g} for voicing ahead"


def reset() -> None:
    """For tests."""
    _SPENT.clear()
    _READ["at"] = 0.0
    _RECENT.clear()
    _GONE.clear()
    _REST["until"] = 0.0
    _SINCE.update(pieces=0, failed=0, left_out=0, last_failure="", last_failure_at=0.0, last_spoke_at=0.0)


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
    """For /api/health: the switches, and whether they could work. No key, no
    store opened."""
    on, why = ready()
    report = {"on": bool(settings.mistral_voice), "ready": on, "why": why,
              "heard_by": "everybody" if for_listeners() else "admins who choose it",
              "notice": bool(settings.mistral_notice)}
    if settings.mistral_listeners:
        ok, reason = ListenerVoice.diagnose()
        report["listeners"] = {
            "on": ok, "why": "" if ok else reason, "voices": cast(),
            "unknown_voices": unknown_voices(), "spare": bool(spare()[0]),
            "spare_wanted": settings.voice_backend != "none",
            "private": bool(settings.mistral_private), "ceiling": ceiling(), **_SINCE}
    return report
