"""The generate-while-you-listen pipeline.

    Claude tokens -> sentences -> TTS -> raw PCM -> HTTP response -> speakers

Nothing is written to disk and nothing is encoded. The bytes leaving the TTS
engine are the bytes the browser plays.

Hitting the requested duration takes three mechanisms, because no single one is
enough on its own:

* **Budget** - the script is commissioned at the right word count up front.
* **Pacing** - the speaking rate is re-planned before every sentence, so small
  misses are absorbed invisibly (clamped to a range a listener accepts).
* **Trim / top-up** - a script that is too long is cut at a sentence boundary;
  one that is too short is extended with a second, smaller Claude request.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Optional

import time

from audio_utils import PaceController, pcm_duration, silence, streaming_wav_header
import pipeline_errors
import voice_register
import voice_schedule
import live_keep
import prefetch
from agents import netenyahu
from cache import (PRIVATE_ORIGIN, ScriptCache, build_cache, cache_key, canonical_key,
                   episode_id,
                   is_shareable, parse_episode_id,
                   key_bucket, ttl_for)
import metering
from episode_marks import EpisodeMarks, TimedClient
from config import STREAMING_PIPELINES, settings
import content_filter
import audio_codec
import audio_store
import live_captions
import provenance as provenance_mod
from pronunciation import respell
import spoken_text
from spoken_text import residue as _voice_residue, speakable
import finishing
import seams
import take_gate
from script_buffer import ASSEMBLER_TICK, ScriptBuffer
from script_generator import (EpisodePlan, ScriptGenerator, ScriptNotes, count_words, starts_section,
                              plan_episode)
from speech_assembly import (AssembledChunk, AssemblyPolicy,
                             SPARE_SECONDS, SpeechAssembler,
                             ThoughtAssembler, fit_to_budget)
from tts import TTSEngine, TTSUnavailable, build_engine

log = logging.getLogger(__name__)

# How many sentences may sit synthesised-and-waiting. Small on purpose: this is
# the whole memory budget of a 10-minute episode.
#: Sentinel meaning "use the configured cache" - see PodcastPipeline.__init__.
AUTO = "auto"


def _note_cut_at_length(stats, spoken, unspoken) -> None:
    """An episode stopped at its length with script still to say, on
    /admin's errors ([failures-visible]).

    The length is a ceiling ([duration-ceiling]) and the cut is at a
    sentence boundary, so this is by design - but the listener hears an
    episode that stops before its own ending, and a tester reported one that
    "ended in the middle of a sentence". Nothing counted how often. Report
    only, once an episode; never raises.
    """
    try:
        if stats.truncated:
            return
        last = str(spoken[-1]) if spoken else ""
        nxt = str(unspoken[0]) if unspoken else ""
        pipeline_errors.record(
            "episode", "stopped at its length before the script's end",
            f"last said: {last[-90:]!r}; not said: {nxt[:90]!r}",
            getattr(stats, "query", "") or getattr(stats, "title", ""),
            # With the close kept in the reader (§929) the clock should
            # never cut: a cut then is a fault, not the design.
            pipeline_errors.ERROR if settings.close_reserve
            else pipeline_errors.NOTICE)
    except Exception:  # noqa: BLE001 - a notice is never worth an episode
        log.debug("could not note an episode cut at its length", exc_info=True)


def _note_voice_residue(voiced: str, stats) -> str:
    """Text that is not words reached the voice (§925,
    `rule:voice-text-is-words`): a NOTICE with the tokens and the question,
    once an episode. Report only - the chunk is voiced as it is - so the
    next gap in `spoken_text` is found without anyone having to hear it.
    Answers `voiced` unchanged, so it wraps the text on its way to the voice.
    Never raises."""
    try:
        if getattr(stats, "voice_residue_noted", False):
            return voiced
        tokens = _voice_residue(voiced)
        if not tokens:
            return voiced
        stats.voice_residue_noted = True
        pipeline_errors.record(
            "voice", "voice text residue", " ".join(tokens)[:300],
            getattr(stats, "query", "") or getattr(stats, "title", ""),
            pipeline_errors.NOTICE)
    except Exception:  # noqa: BLE001 - a notice is never worth an episode
        log.debug("could not note voice text residue", exc_info=True)
    return voiced


#: How far past its selected time a kept script may run before a search or
#: Go Deeper writes its own instead (§882): the estimate's own error, not
#: a way past the choice.
SELECTED_SLACK = 1.1


def _runs_past_selected(plan, sentences) -> bool:
    """Whether a kept script would run past the length a search or Go Deeper
    selected (§882). Only for a selected-length plan - never a
    content-driven browse plan, a replay of a heard episode or a replay
    surface (`cached_only`), which play what was kept. Never raises."""
    try:
        if (getattr(plan, "episode", "") or getattr(plan, "cached_only", False)
                or str(getattr(plan, "length_mode", "") or "").startswith("content_driven")):
            return False
        import episode_length

        words = episode_length.count_words(" ".join(str(s) for s in (sentences or ())))
        selected = float(getattr(plan, "minutes", 0) or 0) * 60.0
        return selected > 0 and episode_length.estimated_seconds(words) > selected * SELECTED_SLACK
    except Exception:  # noqa: BLE001
        log.debug("could not compare a kept script with its length", exc_info=True)
        return False


def _kept_length(pace, cache, key: str, sentences) -> None:
    """A written browse episode voiced from its script - a cache hit, the
    write-ahead's voicing - is never cut at the old fixed minute and a half
    (rule:content-driven-length): its length was decided by its material, so
    the clock is moved to fit the script it is. Only for rows a covered
    kind wrote (myFAM, DailyFAM, Trending, Start here, push), or a warmed row
    longer than the legacy budget (prefetch stamps every row "prefetch"); a
    search or Go Deeper row keeps exactly the clock it had. Never raises."""
    try:
        import episode_length

        origin = getattr(cache, "origin_of", lambda _k: "")(key) or ""
        warmed = origin == "prefetch"
        if origin not in episode_length.COVERED_KINDS and not warmed:
            return
        words = episode_length.count_words(" ".join(str(s) for s in (sentences or ())))
        # A warmed row may be a browse tile's (content-driven) or a search
        # warm's (legacy): only a script longer than the legacy budget it is
        # voiced against was written content-driven, so a search warm keeps
        # exactly the clock it had.
        if warmed and words <= int(pace.total_words or 0):
            return
        needed = episode_length.replay_seconds(words)
        if needed > pace.target_seconds:
            pace.target_seconds = float(needed)
            pace.total_words = max(int(pace.total_words or 0), words)
    except Exception:  # noqa: BLE001
        log.debug("could not fit the clock to a kept script", exc_info=True)


def _with_sections(cache, key: str, sentences) -> list:
    """A kept script with its section starts put back (§976), so voiced later
    it pauses and is cut where it did when it was written. Only for the two
    voice changes that need them: without either it is what it always was."""
    if not (settings.voice_seams or settings.voice_chunking == "thought"):
        return list(sentences or ())
    from script_generator import SectionStart

    opens = set(getattr(cache, "sections", lambda _k: ())(key))
    return [SectionStart(s) if i in opens else s for i, s in enumerate(sentences or ())]


def _kept_close(pace, cache, key: str, sentences, voice: str, stats=None) -> list:
    """A kept search or Go Deeper script voiced in a slower voice keeps its
    close (§929, P3.1b, rule:close-is-kept): when its words run past what the
    playing voice says in the plan's time, the body is cut from the bottom
    and the last one or two sentences kept (`episode_length.keep_close`) -
    the same as the reader does for a new one. The kept row is not
    rewritten; `trimmed_words` goes on the stats. A browse row is left to
    `_kept_length`, whose clock fits its script. Off with `CLOSE_RESERVE=0`.
    Never raises: on any failure, the script as it was."""
    sentences = list(sentences or ())
    try:
        if not settings.close_reserve or not sentences:
            return sentences
        import episode_length

        # Only a voice whose rate has been measured: a guessed rate would
        # trim what the clock fits (P2.6 measures each voice).
        if not episode_length.voice_rate_known(voice):
            return sentences
        origin = getattr(cache, "origin_of", lambda _k: "")(key) or ""
        if origin in episode_length.COVERED_KINDS:
            return sentences
        sizes = [episode_length.count_words(str(s)) for s in sentences]
        if origin == "prefetch" and sum(sizes) > int(pace.total_words or 0):
            return sentences                      # a browse tile's, warmed
        room = int(float(pace.target_seconds) * episode_length.voice_rate(voice) / 60.0)
        if sum(sizes) <= room:
            return sentences
        # The opening is never cut, as the reader never holds it.
        said = sentences[:1] + [sentences[1 + i] for i in episode_length.keep_close(
            sizes[1:], room - sizes[0])]
        trimmed = sum(sizes) - sum(episode_length.count_words(str(s)) for s in said)
        if stats is not None:
            stats.trimmed_words = trimmed
        log.info("a kept script trimmed to keep its close: %d word(s) left out "
                 "for %s", trimmed, voice or "the voice")
        return said
    except Exception:  # noqa: BLE001 - the script as it was, never none
        log.debug("could not keep a kept script's close", exc_info=True)
        return sentences


def _log_length(stats) -> None:
    """A content-driven episode's length line, once its audio's real length
    is known (Phase 6): what was planned beside what was heard, and how long
    the listener waited for the first word. Nothing for a legacy episode.
    Never raises."""
    record = getattr(stats, "length", None)
    if not isinstance(record, dict):
        return
    try:
        import json as _json

        line = {k: record.get(k) for k in (
            "episode_type", "status", "path", "assessment", "selected", "held",
            "widened_retrieval", "budget_words", "estimated_sec", "tandem",
            "revised")}
        # A structured script's sections, as spoken (§882).
        structure = record.get("structure")
        if isinstance(structure, dict):
            line["structure"] = {k: structure.get(k) for k in (
                "mode", "spoken_words", "trimmed", "long_sentences",
                "trimmed_words", "repeats", "framed")}
            line["structure"]["body_paragraphs"] = (
                structure.get("body") or {}).get("spoken_paragraphs")
        words = int(getattr(stats, "words", 0) or 0)
        line.update(final_words=words, actual_audio_sec=round(stats.audio_seconds, 1),
                    section_pause_sec=round(getattr(stats, "section_pause_seconds", 0.0) or 0.0, 2),
                    first_audio_at=round(getattr(stats, "first_audio_at", 0.0) or 0.0, 2))
        log.info("LENGTH heard %r: %s", getattr(stats, "query", ""),
                 _json.dumps(line, sort_keys=True))
    except Exception:  # noqa: BLE001
        log.debug("could not log the length line", exc_info=True)


class NotCached(Exception):
    """A replay-only request found nothing in the cache.

    Explore is built on the promise that it never spends a model call. If that
    promise lived only in the interface it would be one refactor away from
    being broken silently and expensively, so the pipeline refuses instead.
    """


async def key_for(plan: EpisodePlan, client=None) -> str:
    """Where an episode lives in the shared cache.

    **Module-level, and that is the point.** Prefetch writes a script before
    anyone asks for it, and a tap finds that script only if both sides compute
    the same key. Two implementations that agree today drift the first time one
    of them gains a field, and the failure is silent and total: every
    speculative script is paid for and never read, while the feed looks exactly
    as it did before. One function means they cannot disagree.

    Returns "" for an episode that is nobody else's business. An attachment
    makes it personal, and no key means no read, no write, and nothing that
    could reach another listener or Explore.
    """
    if plan.attachments:
        return ""
    plan = _pinned_plan(plan)
    if settings.cache_semantic_key and client is not None:
        canonical = await canonical_key(plan.query, client)
        return cache_key(plan.query, plan.minutes, canonical, plan.context, plan.search)
    return _key_without_model(plan)


def _pinned_plan(plan: EpisodePlan) -> EpisodePlan:
    """The plan of the house episode this question is pinned to (§858),
    else `plan`. Here, inside the only key, so a tap, a prefetch and a
    write-ahead all find the same words, whatever the question's wording."""
    try:
        import house_episodes

        ep = house_episodes.pinned(plan.query, plan.context)
    except Exception:  # noqa: BLE001 - a pin is never worth a tap
        log.warning("could not read the pinned episodes", exc_info=True)
        return plan
    if ep is None or ep.query == plan.query:
        return plan

    return plan_episode(ep.query, ep.minutes)


def _key_without_model(plan: EpisodePlan) -> str:
    return cache_key(plan.query, plan.minutes, None, plan.context, plan.search)


def plain_key_for(plan: EpisodePlan) -> Optional[str]:
    """The key `key_for` gives a tap on this plan, where finding it needs no
    model: computed by the same line, without a client. None when
    `CACHE_SEMANTIC_KEY=1`, because a tap's key is then a model's naming
    and only `key_for` with a client knows it. "" for an attachment, as
    `key_for` answers. A process that never ran a write can still find what
    another wrote (§843, the website reading the worker's house episodes)."""
    if plan.attachments:
        return ""
    if settings.cache_semantic_key:
        return None
    return _key_without_model(_pinned_plan(plan))


def bucket_for(plan: EpisodePlan) -> str:
    """The set of entries an episode could stand in for. Shared for the same
    reason as `key_for`: a near-match bucket computed two ways is a bucket
    nothing is ever found in."""
    if plan.attachments or not settings.cache_vector:
        return ""
    return key_bucket(plan.minutes, plan.context, plan.search)

QUEUE_DEPTH = 4
# Silence inserted between sentences so the delivery does not sound rushed.
SENTENCE_GAP = 0.12
# A sentence may overshoot the remaining time by this much before it is cut.
OVERRUN_GRACE = 0.6
OPENER_BUFFER_TARGET = 6.0

# How far ahead of the listener the opener keeps the stream. Enough that a slow
# script cannot cause silence; small enough that a fast one wastes no preamble.
OPENER_HEADROOM_TARGET = 8.0

# Hard ceiling on opener fetches, so a wedged script call cannot fan out into
# unbounded API calls. The real limit is COLD_OPEN_MAX_SECONDS.
MAX_OPENER_FILLS = 12
# Residual gap after the last top-up, closed with room tone rather than a cut.
# A breath, not five seconds of nothing (§931, P5.4, decision D9): it was 6 s,
# and a browse clock is always far away, so every browse episode ended on a
# median 4.8 to 6 s of silence. The owner tunes it by ear (/admin's Pauses).
MAX_TAIL_SILENCE = 1.5
# A chunk whose speech lasts this many times what its words take at the
# planned rate is reported on /admin (`_note_if_said_twice`): the voice has
# no check of its own against saying a short chunk again, and the first chunk
# is one sentence on its own. Report only; never under this many words.
# One definition, shared with the voice worker's retake (`pace_level`, §652).
from pace_level import SAID_TWICE_MIN_WORDS, SAID_TWICE_RATIO  # noqa: E402,F401


@dataclass
class _Pump:
    """A sentence stream that is already running in the background."""

    queue: asyncio.Queue
    task: asyncio.Task
    #: Items pulled off the queue early by prime(), consumed before it.
    pending: list = field(default_factory=list)
    primed: bool = False

    async def prime(self) -> object:
        """Wait for this stream's first item, without consuming it.

        Used to answer "is there more audio ready to follow?" before committing
        to play something that would otherwise run into silence.
        """
        if not self.primed:
            self.pending.append(await self.queue.get())
            self.primed = True
        return self.pending[0] if self.pending else None

    async def peek(self) -> None:
        """Wait until an item is available, without consuming it."""
        if self.pending:
            return
        item = await self.queue.get()
        self.pending.append(item)

    def ready(self) -> bool:
        """Is there an item available right now, without waiting?"""
        return bool(self.pending) or not self.queue.empty()

    async def next(self) -> object:
        if self.pending:
            return self.pending.pop(0)
        return await self.queue.get()

    async def close(self) -> None:
        self.task.cancel()
        try:
            await self.task
        except BaseException:
            pass


#: Episodes being finished after their listener left (§614), held so the
#: event loop does not collect them part-way.
_FINISHING: set = set()


def _finished_in_background(task: "asyncio.Future") -> None:
    _FINISHING.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        log.warning("finishing a kept episode in the background failed: %s", exc)
        pipeline_errors.record(
            "episode", "not finished in the background",
            f"{type(exc).__name__}: {exc}"[:300], "", pipeline_errors.NOTICE)


async def _without_labels(sentences, stats=None) -> AsyncIterator:
    """The stream without a script's own part names (§974, "The angle."): the
    one place every sentence passes on its way to the voice, a new script's
    and a kept one's alike. Here and not in `speakable`, because a sentence
    that is not said must not be captioned, counted or kept either. A label
    that opened a section hands that on (`SectionStart`), so its pause stays.
    Each is recorded: a writer that types them is a fault to see. A `Repair`
    passes untouched."""
    from script_generator import SectionStart

    opens = False
    try:
        async for sentence in sentences:
            if not isinstance(sentence, str):
                yield sentence
                continue
            opens = opens or starts_section(sentence)
            said = spoken_text.without_label(sentence)
            if said != sentence:
                pipeline_errors.record(
                    "voice", "a script's label was kept from the voice",
                    sentence[:200], getattr(stats, "query", ""),
                    pipeline_errors.NOTICE)
            if not said:
                continue
            yield SectionStart(said) if opens else said
            opens = False
    finally:
        close = getattr(sentences, "aclose", None)
        if close is not None:
            await close()


async def _replay(sentences: list[str]) -> AsyncIterator[str]:
    """Feed a cached script back through the normal speaking path."""
    for sentence in sentences:
        yield sentence


@dataclass
class GenerationStats:
    """Everything the UI needs to show, and the tests need to assert on."""

    #: The question this episode answers (§269).
    query: str = ""
    plan_seconds: int = 0
    audio_seconds: float = 0.0
    words: int = 0
    sentences: int = 0
    engine: str = ""
    voice: str = ""
    sample_rate: int = settings.sample_rate
    truncated: bool = False
    #: Silence put before sections (§931, P5.1): audio that is not words.
    section_pause_seconds: float = 0.0
    #: Words of a kept script left out of its body to keep its close in the
    #: playing voice (§929, `_kept_close`); 0 when it was said whole.
    trimmed_words: int = 0
    #: Whether this episode has reported text that was not words reaching
    #: the voice (§925): once an episode.
    voice_residue_noted: bool = False
    #: The register this episode is read in (§792, `voice_register`): None
    #: until its first chunk decides, then "plain" or "lively" - and "plain"
    #: for good after a grave sentence.
    register: Optional[str] = None
    #: The episode's notes while it is written, for its category.
    register_notes: object = field(default=None, repr=False, compare=False)
    #: Chunks the voice has finished with, said or not (§975): the thought
    #: assembler chooses the next one only when the voice is free for it.
    chunks_taken: int = 0
    #: The episode's `seams.Seams` (§976), None with `VOICE_SEAMS` off.
    seams: object = field(default=None, repr=False, compare=False)
    #: The episode's `finishing.Finish` (§983), None with `VOICE_FINISH` off.
    finish: object = field(default=None, repr=False, compare=False)
    #: Exactly what the voice was sent, a call at a time (§974): `{"at":
    #: seconds, "sentences": how many, "text": as sent}`. Kept with the audio,
    #: so a bad take is traced to its words without guessing.
    sent: list = field(default_factory=list, repr=False, compare=False)
    #: This episode's pace, chunk by chunk (`pace_level`, 11.12 notes).
    pace_leveller: Any = field(default=None, repr=False, compare=False)
    #: Always 0 (§921): the top-up was deleted - filler by another name,
    #: [no-filler]. Kept so a report that reads it keeps working.
    topups: int = 0
    #: The episode's own title, off the model's trailing marker line. Empty
    #: when it wrote none, and every caller falls back to the question.
    title: str = ""
    #: One sentence on what the episode is, off `<<SUMMARY:>>` (§127).
    summary: str = ""
    #: "hit" | "miss" | "off" - whether this episode reused a shared script.
    #: "exact" | "near" | "" - *how* a hit was found. A near hit replayed an
    #: episode written for a differently-worded question, which is worth being
    #: able to see: it is the one kind of hit that can be wrong.
    match: str = ""
    #: Cosine of a near hit, 0.0 otherwise.
    match_score: float = 0.0
    #: True when this hit was on a script prefetch had written before anybody
    #: asked. The number CLAUDE.md's "how much to prefetch?" turns on, recorded
    #: on the serving path because a hit rate inferred anywhere else is a hit
    #: rate nobody should trust.
    prefetched: bool = False
    #: A mark name for the next synthesis to record, set once and consumed by
    #: whichever of `_speak_chunk`/`_speak_one` runs next. Lets a caller name
    #: one synthesis without threading a parameter through call sites that do
    #: not otherwise care about it.
    pending_synthesis_mark: str = ""

    def take_synthesis_mark(self, marks: EpisodeMarks) -> None:
        """Record and clear the one-shot mark, if one is waiting."""
        if self.pending_synthesis_mark:
            marks.mark(self.pending_synthesis_mark)
            self.pending_synthesis_mark = ""

    def note_headroom(self, made: float) -> float:
        """Audio made so far less audio a listener could have played, kept as
        `min_headroom`; below zero is silence, recorded once (§602).

        **Counted from the first audio, never from the tap.** The wait in
        front of the first word is the loading screen's, measured and shown
        as its own steps (§263): nobody is listening to anything during it.
        Counted from the tap, the first chunk of any episode whose first word
        took longer than that chunk lasts was "the voice fell behind" - a
        search with a brief and research in front of it, nearly every time -
        and /admin read a wait as silence in the middle of an episode. The
        first chunk is therefore never behind: playback starts with it.
        Conservative still, because the app holds the audio until its last
        loading step, so the listener's buffer is larger than this.
        """
        if self.ahead:
            # Voiced ahead (§610): nobody is listening, and the voicing
            # pauses for every listener - a wall clock here measures that,
            # not silence.
            return made
        now = time.perf_counter() - self.started_at
        played = now - self.first_audio_at if self.first_audio_at else 0.0
        headroom = made - played
        if headroom < self.min_headroom:
            self.min_headroom = headroom
        if headroom < 0 and not self.starved:
            self.starved = True
            log.warning(
                "STARVED %.1fs into playback: only %.1fs of audio made. "
                "The listener hears silence here. Synthesis so far: %.1fs.",
                played, made, self.synth_seconds)
            # The listener heard silence: on /admin's errors (§269).
            # Which cause (§609): time queued behind other listeners on the
            # shared worker, apart from time the worker spent voicing.
            waiting = (f"; {self.voice_wait:.1f}s of {self.synth_seconds:.1f}s "
                       "voicing was waiting for the worker"
                       if self.voice_wait >= 0.05 else
                       f"; voiced at {made / self.synth_seconds:.1f}x realtime, "
                       "never waiting for the worker" if self.synth_seconds else "")
            pipeline_errors.record(
                "episode", "voice fell behind",
                f"silence {played:.1f}s into playback: {made:.1f}s of audio made"
                + waiting,
                self.query or self.title, pipeline_errors.NOTICE)
        return headroom
    cache: str = "off"
    #: When generation began, for audio-produced vs wall-clock comparisons.
    started_at: float = field(default_factory=time.perf_counter)
    #: Total seconds spent inside the speech engine.
    synth_seconds: float = 0.0
    #: Of those, seconds spent waiting for a turn on the shared worker
    #: behind other listeners' chunks (§609), not voicing.
    voice_wait: float = 0.0
    #: True once the listener left an episode that is being finished in the
    #: background because it was saved, shared or vibed (§614): its chunks
    #: are voiced behind every live listener and never paced.
    detached: bool = False
    #: Called once a background finish ends (§614), so whatever needs the
    #: final numbers - the ledger row - is written when they are final.
    after_background: list = field(default_factory=list, repr=False, compare=False)
    #: Smallest margin between audio produced and wall clock. Negative means
    #: the listener heard silence.
    min_headroom: float = 999.0
    #: True if the stream ever fell behind realtime.
    starved: bool = False
    #: True once a chunk that ran about twice its length was reported.
    said_twice: bool = False
    #: This episode's take gate (§978), or None while `VOICE_GATE` is off.
    gate: "take_gate.Gate | None" = field(default=None, repr=False)
    #: The one seed this episode is read from (`VOICE_SEED=episode`), or None.
    seed: int | None = None
    #: Voiced ahead of any tap, with nobody listening (§610).
    ahead: bool = False
    #: Wall clock at which the first audio left the pipeline.
    first_audio_at: float = 0.0
    #: Named instants and per-synthesis records for this episode. Written to,
    #: never read back: instrumentation must not be able to change what a
    #: listener hears.
    marks: EpisodeMarks = field(default_factory=EpisodeMarks)
    script: list[str] = field(default_factory=list)
    #: Where each sentence in `script` starts in the audio, in seconds - kept
    #: with the audio (§132) so a stored replay can caption itself.
    starts: list[float] = field(default_factory=list)
    #: "stored" when the audio came out of the episode cache and the voice
    #: engine was never called; "kept" when this play's audio was written
    #: there for next time; "" otherwise.
    audio: str = ""
    #: The script key to keep this play's audio under, set by the path that
    #: knows it is allowed to - "" means keep nothing. On a near hit it is the
    #: neighbour's key, because the audio is the neighbour's script.
    audio_key: str = ""
    #: The cache key live captions are published under while this episode is
    #: being spoken, or "" for an episode that has none (an attachment, which
    #: is deliberately uncacheable and therefore deliberately uncaptioned).
    #:
    #: It is the *cache* key rather than a key of its own, so a live track and
    #: the cached script that replaces it a few seconds later are the same
    #: episode by construction - `/api/transcript` reads one and then the
    #: other under one key, and two key schemes could not silently disagree
    #: about which episode a caption belonged to.
    caption_key: str = ""
    #: Which opening of `caption_key`'s live track this stream is
    #: (`live_captions.open_track`); a reconnect opens it again, and this
    #: stream's later sentences are then not published (12.1.26: captions
    #: doubled). 0 when nothing was opened.
    caption_owner: int = 0
    #: §242: the client asked for Opus (`fmt=opus`). A kept Opus episode is
    #: then passed through as stored (`opus_passthrough`), and its encoder's
    #: pre-skip (48 kHz samples) is what the response tells the client.
    opus: bool = False
    opus_passthrough: bool = False
    opus_preskip: int = 0
    #: The thread the episode left open, phrased as the follow-up a listener
    #: would ask for. Drives the one-tap suggestion in Go Deeper; empty when
    #: the model named none.
    thread: str = ""
    #: The content-driven length record (`ScriptNotes.length`,
    #: rule:content-driven-length), logged once the audio's real length is
    #: known. None for every legacy episode.
    length: object = None
    #: The episode's other loose ends (§710), for Go Deeper beside `thread`.
    threads: tuple = ()
    #: What this episode consumed. Copied off ScriptNotes when generation
    #: finishes, because `stats` is the object that reaches the endpoint and
    #: the endpoint is the only place that knows *whose* episode this was.
    usage: metering.Usage = field(default_factory=metering.Usage)
    #: §173: the key the episode being heard is stored under, and the notes
    #: whose `sourced_at` will stamp it - together, `episode`. Set on every
    #: path that serves a keyed episode; "" for an attachment.
    episode_key: str = ""
    episode_sourced: float = 0.0
    episode_notes: object = field(default=None, repr=False)
    #: Wall clock when this play began: the sourced stamp of an episode whose
    #: writer recorded none, fixed here so the id sent at the first byte and
    #: the row written at the last agree.
    began_at: float = field(default_factory=time.time)

    @property
    def sourced_stamp(self) -> float:
        return (self.episode_sourced
                or float(getattr(self.episode_notes, "sourced_at", 0.0) or 0.0)
                or self.began_at)

    @property
    def episode(self) -> str:
        """This heard episode's identity (`cache.episode_id`), or "" (§173).

        What the listening history keeps, so a row replays *this* episode
        rather than whatever its question is answered with today."""
        return episode_id(self.episode_key, self.sourced_stamp) if self.episode_key else ""

    @property
    def voiced_seconds(self) -> float:
        """Seconds of audio the voice engine actually made for this play.

        What metering allocates GPU cost from. A replay out of kept audio made
        none (§132), and billing it as though it had would put the saving
        this whole mechanism exists for back into the ledger as a cost.
        """
        if self.audio == "stored":
            return 0.0
        # A take made again (§978) was made by the card too.
        return self.audio_seconds + (self.gate.retake_seconds if self.gate else 0.0)

    @property
    def drift(self) -> float:
        return self.audio_seconds - self.plan_seconds

    def as_dict(self) -> dict:
        return {
            "requested_seconds": self.plan_seconds,
            "audio_seconds": round(self.audio_seconds, 2),
            "drift_seconds": round(self.drift, 2),
            "words": self.words,
            "sentences": self.sentences,
            "engine": self.engine,
            "voice": self.voice,
            "truncated": self.truncated,
            "topups": self.topups,
            "cache": self.cache,
            "audio_cache": self.audio,
            "match": self.match,
            "match_score": round(self.match_score, 3),
            "prefetched": self.prefetched,
            "synth_seconds": round(self.synth_seconds, 2),
            "min_headroom": round(self.min_headroom, 1) if self.min_headroom < 999 else None,
            "starved": self.starved,
            "first_audio_at": round(self.first_audio_at, 2),
            "thread": self.thread,
            **({"gate": self.gate.summary()} if self.gate else {}),
        }


def _sentence_starts(spoken, chunk_start: float, audio_seconds: float) -> list:
    """Where each sentence of one synthesised chunk starts, in seconds.

    The chunk's own start is measured - it is how much audio came before it -
    and its length is measured too. Only the split *inside* one chunk is by
    characters, which is a handful of sentences at most, rather than the whole
    episode estimated against its planned length (§127).
    """
    lengths = [max(1, len(str(s))) for s in spoken]
    total = float(sum(lengths)) or 1.0
    starts, run = [], 0
    for n in lengths:
        starts.append(chunk_start + audio_seconds * (run / total))
        run += n
    return starts


async def _refuse_ahead() -> None:
    raise RuntimeError("voicing ahead needs a check that only an always-on "
                       "worker can take the chunk (§610)")


class PodcastPipeline:
    def __init__(
        self,
        generator: Optional[ScriptGenerator] = None,
        engine: Optional[TTSEngine] = None,
        cache: ScriptCache | None | str = AUTO,
        voice: Optional[str] = None,
        cache_writes: bool = True,
        author: str = "",
    ):
        """`cache` takes a store, or AUTO to build the configured one, or None
        to disable caching.

        `cache_writes=False` reads the cache but never adds to it. That is not
        a tuning knob - it is what demo mode needs. Without credentials the
        writer is a canned sample script that describes how the audio pipeline
        works, and caching it stores that text under whatever the listener
        actually asked, where Explore and every other listener will later be
        served it as a real episode. Reads must stay on, because replaying is
        the one thing that needs no credentials at all.

        The explicit AUTO sentinel exists because `cache=None` previously meant
        "build the default", so passing None to switch caching *off* silently
        turned it on. That misread caused two separate test failures before it
        was noticed; a caller saying None now unambiguously gets no cache.
        """
        self.generator = generator or ScriptGenerator()
        self.engine = engine or build_engine()
        self.cache = build_cache() if cache is AUTO else cache
        self.cache_writes = cache_writes
        #: Passed to the engine on every sentence. The script is unaffected by
        #: it, which is why the script cache deliberately ignores voice.
        self.voice = voice
        #: Who is paying for this episode, stamped on anything written to the
        #: shared cache so Explore can leave them out of their own feed.
        #:
        #: **Deliberately not on `EpisodePlan`.** The plan is what an episode
        #: *is*, and `key_for` is built from it: a listener id there would be
        #: one field away from becoming part of the key, which would give
        #: every listener their own cache and throw away the shared-cost
        #: design the whole app rests on. It is a property of the request, so
        #: it lives on the thing built per request.
        self.author = author
        #: Which surface this episode was asked for on ("search", "myfam",
        #: "dailyfam", ...), stamped on the cache row it writes (§147) so
        #: Explore can be searched episodes only. Like `author`, a property
        #: of the request and never of the plan: it is not part of the key.
        self.origin = ""
        #: True for a guest's tap (§237): `/api/audio` let it through because
        #: its audio is kept, so it may play only that. With the audio in a
        #: bucket, "kept" is a row naming an object; if the bucket does not
        #: answer, this stops the episode before the voice engine rather than
        #: waking the GPU for a listener the gate promised would cost nothing.
        self.stored_only = False
        #: Voicing an episode nobody is waiting for, on an always-on worker
        #: that would otherwise be idle (§610, `voice_ahead`): every chunk
        #: waits for no listener to be in progress, then queues behind any.
        self.ahead = False
        self._ahead_wait: Callable[[], Any] = _refuse_ahead

    def _note_tap(self, how: str) -> None:
        """How a listener's tap was voiced, by surface (§783): `kept` audio
        (no GPU), a ready `script` voiced on the GPU while they waited, or
        `written` and voiced. Never for voicing ahead, which nobody tapped."""
        if self.ahead or getattr(getattr(self, "engine", None), "hosted", False):
            return  # nobody tapped, or no GPU of ours voiced it (§1009)
        import gpu_busy

        gpu_busy.tap(self.origin or "tap", how)

    def _may_voice(self) -> None:
        if self.stored_only:
            raise TTSUnavailable(
                "This episode's kept audio could not be read, and it is not"
                " voiced again for a listener without an account.")

    def _start(self, sentences: AsyncIterator[str],
               marks: Optional[EpisodeMarks] = None,
               completion_mark: str = "claude_complete",
               first_sentence_mark: str = "") -> "_Pump":
        """Begin consuming a sentence stream *now*, into a bounded queue.

        Starting is separated from speaking so two model calls can be in flight
        at once: the researched main script begins the moment the request
        arrives, while the cold open is what actually reaches the speakers
        first. The queue depth caps memory at a few seconds of audio however
        long the episode is.
        """
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_DEPTH)

        async def produce() -> None:
            try:
                async for sentence in sentences:
                    if marks is not None and first_sentence_mark:
                        marks.mark(first_sentence_mark)
                    await queue.put(sentence)
                # Here, and only here, is where the model stopped writing.
                # This used to be marked by the *consumer* on receiving the
                # sentinel, which is the end of speaking rather than the end of
                # generation - and on a truncated episode the consumer breaks
                # before the sentinel arrives, so it was never marked at all.
                # Most episodes truncate, so `claude_total` was usually absent
                # and the decoupling verdict had nothing to stand on.
                if marks is not None:
                    marks.mark(completion_mark)
            except asyncio.CancelledError:
                # `close()` cancelled us. The sentinel is deliberately NOT sent
                # here, and this must not be a `finally`: on the close path
                # nobody is draining, so a blocking put on a full queue would
                # suspend, swallow the cancellation that `close()` just
                # delivered, and `close()` would wait for a task that can never
                # finish. Re-raising ends the task, which is what `close()`
                # is waiting for. Nothing is lost - the sentinel only tells a
                # consumer the stream ended, and there is no consumer left.
                raise
            except Exception as exc:  # surfaced to the consumer, never swallowed
                await queue.put(exc)
            else:
                await queue.put(None)

        return _Pump(queue, asyncio.create_task(produce()))

    def _start_phase6(
        self,
        sentences: AsyncIterator[str],
        policy: Optional[AssemblyPolicy] = None,
        marks: Optional[EpisodeMarks] = None,
        completion_mark: str = "claude_complete",
        headroom: Optional[Callable[[], Optional[float]]] = None,
        first_sentence_mark: str = "",
        thoughts: Optional[Callable[[int], tuple]] = None,
        first_alone: bool = True,
    ) -> "_Pump":
        """`_start`, with the reader decoupled and the sentences assembled.

        **This is the production path.** `STREAMING_PIPELINE` defaults to
        `phase6`, so an ordinary request arrives here; `_start` is reached only
        by naming `legacy` deliberately.

            Claude stream
              -> reader          its own task, never touches this queue
              -> ScriptBuffer    bounded by CHARACTERS, ~20 episodes
              -> SpeechAssembler whole sentences -> speech-sized chunks
              -> this queue      bounded at QUEUE_DEPTH, as `_start`'s is
              -> _speak_phase6

        `_start` puts sentences straight onto the bounded queue, so a slow
        voice fills it and stops the reader - the Phase 6 4090 run reported a
        12.5s Claude stream as 66.7s, 64.3s of it that backpressure. Here the
        queue holds *chunks* and sits below the buffer, so filling it suspends
        the assembler and never the reader.

        Returns the same `_Pump` the rest of the pipeline expects. Its items
        are `AssembledChunk` rather than `str`, which is why the companion
        `_speak_phase6` exists: `_speak_one` synthesises one item per call and
        appends it to `stats.script`, so handing it a chunk would both coarsen
        the duration check and put a multi-sentence blob in the cache.
        """
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_DEPTH)


        async def produce() -> None:
            """Reader, buffer and assembler, with the reader owned explicitly.

            `script_buffer.assemble_chunks` composes the same three pieces and
            is the tested primitive, but it owns its reader inside an async
            generator - and cancelling a task that is iterating a generator
            which owns another task does not unwind reliably. Here the reader
            is a task this coroutine holds and cancels itself, and every await
            is a `sleep` or a `wait_for`, both of which always cancel.
            """
            buffer = ScriptBuffer()
            assembler = SpeechAssembler(policy=policy or AssemblyPolicy())

            async def read() -> None:
                try:
                    async for sentence in sentences:
                        if sentence and sentence.strip():
                            # The model produced a sentence. Separate from when
                            # the assembler releases it and from when it is
                            # spoken - which is the only way to tell research
                            # being slow apart from batching holding it.
                            if marks is not None and first_sentence_mark:
                                marks.mark(first_sentence_mark)
                            await buffer.put(sentence)
                    # The model stopped writing. Marked in the reader because
                    # this is the only place that knows it: the consumer's
                    # sentinel means speaking ended, which on a truncated
                    # episode never happens at all.
                    if marks is not None:
                        marks.mark(completion_mark)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    buffer.fail(exc)
                finally:
                    buffer.close()

            reader = asyncio.create_task(read())
            #: The pending `buffer.get()`, held across ticks and owned here.
            #:
            #: This used to be `await asyncio.wait_for(buffer.get(), tick)`,
            #: and that was the teardown defect: `wait_for` cancels its inner
            #: task on timeout, and when the inner task completes in the same
            #: turn it returns the result and *drops* the outer cancellation
            #: it was supposed to propagate. The producer then carried on
            #: round its loop having eaten the cancel `close()` sent, so it
            #: could never be shut down. `asyncio.wait` never cancels what it
            #: waits on, so an outer cancel passes straight through.
            waiting: Optional[asyncio.Task] = None
            try:
                if thoughts is not None:
                    # Packet 2 (§975): the size is chosen when the voice is
                    # free, not when the sentence arrives.
                    thinker = ThoughtAssembler(first_alone=first_alone)
                    # A writer that breaks off: what it wrote is still said,
                    # as chunks already queued always were, then it fails.
                    broke: Optional[Exception] = None
                while thoughts is not None:
                    if waiting is None and not thinker.ended:
                        waiting = asyncio.ensure_future(buffer.get())
                    if waiting is None:
                        await asyncio.sleep(ASSEMBLER_TICK)
                    else:
                        await asyncio.wait({waiting}, timeout=ASSEMBLER_TICK)
                    while waiting is not None and waiting.done():
                        try:
                            sentence, waiting = waiting.result(), None
                        except Exception as exc:
                            sentence, waiting, broke = None, None, exc
                        if sentence is None:
                            thinker.ended = True
                        else:
                            thinker.offer(sentence)
                            waiting = asyncio.ensure_future(buffer.get())
                            await asyncio.sleep(0)
                    free, room = thoughts(thinker.released)
                    chunk = thinker.next(room) if free else None
                    if chunk is not None:
                        await queue.put(chunk)
                    if thinker.ended and not thinker.pending:
                        await queue.put(broke)
                        return
                while True:
                    if waiting is None:
                        waiting = asyncio.ensure_future(buffer.get())
                    done, _ = await asyncio.wait({waiting},
                                                 timeout=ASSEMBLER_TICK)
                    # What the listener has left to play. The assembler's
                    # headroom rule - "batching stops mattering when the
                    # listener is about to catch up" - is the whole defence
                    # against a mid-episode gap, and it was dead: both calls
                    # below passed no headroom, so it never once fired. The
                    # margin it guards is thin by design, because the first
                    # chunk is deliberately tiny: ~9 words is 3.6s of audio,
                    # and a 45-word chunk takes ~3.9s to synthesise at 4.6x
                    # realtime. Batching to the cap on a thin buffer is
                    # silence.
                    left = headroom() if headroom is not None else None
                    if not done:
                        # Nothing new: run the assembler's timer and headroom
                        # rules so text is never held indefinitely.
                        for chunk in assembler.due(left):
                            await queue.put(chunk)
                        continue
                    sentence, waiting = waiting.result(), None
                    if sentence is None:
                        for chunk in assembler.flush():
                            await queue.put(chunk)
                        break
                    for chunk in assembler.offer(sentence, left):
                        await queue.put(chunk)
                await queue.put(None)
            except asyncio.CancelledError:
                # Closed early. No sentinel: nobody is draining, and sending
                # one would only be another chance to block.
                raise
            except Exception as exc:  # surfaced to the consumer, never swallowed
                await queue.put(exc)
            finally:
                # Everything this coroutine started, it ends. The reader owns
                # nothing else, and the pending get is cancelled here rather
                # than left for the loop to finalise.
                if waiting is not None:
                    waiting.cancel()
                reader.cancel()

        return _Pump(queue, asyncio.create_task(produce()))


    async def _speak_phase6(
        self,
        pump: "_Pump",
        pace: PaceController,
        stats: GenerationStats,
        fatal: bool = True,
    ) -> AsyncIterator[bytes]:
        """`_speak` for a pump of assembled chunks. The production path.

        Deliberately a copy of `_speak`'s loop rather than a refactor of it.
        That was written when `_speak` was the shipped path and this one could
        not be allowed to disturb it; the reason has inverted but the shape is
        still right, because `tests/test_phase6_equivalence.py` compares the
        two columns and a shared implementation would compare nothing.
        """
        try:
            while True:
                item = await pump.next()
                if item is None:
                    # The sentinel means the *queue* is drained, not that the
                    # model finished - that is marked in the producer, which is
                    # the only place that knows. Recorded here: what was still
                    # waiting, as corroboration for the verdict, never as it.
                    stats.marks.backlog_at_claude_complete = pump.queue.qsize()
                    break
                if isinstance(item, Exception):
                    if fatal:
                        raise item
                    log.warning("optional stream failed; continuing", exc_info=item)
                    break
                async for chunk in self._speak_chunk(item, pace, stats):
                    yield chunk
                stats.chunks_taken += 1
                if stats.truncated:
                    break
        finally:
            stats.marks.mark("speaking_complete")
            if stats.marks.backlog_at_claude_complete is None:
                # Truncation stops the loop before the sentinel arrives, which
                # is most episodes. The queue depth at the moment speaking
                # ended answers the same question: was synthesis behind?
                stats.marks.backlog_at_claude_complete = pump.queue.qsize()
            # `_Pump.close()`, the same as `_speak`: it cancels the producer
            # *and* awaits it, so nothing this method started outlives it.
            await pump.close()

    async def _speak_chunk(
        self, chunk: AssembledChunk, pace: PaceController, stats: GenerationStats
    ) -> AsyncIterator[bytes]:
        """Synthesise one assembled chunk, cut to what still fits.

        `_speak_one` asks "does this sentence fit" once. A chunk is several
        sentences in one synthesis call, so the same question is asked for each
        of them first, by `fit_to_budget`, and the chunk is cut at the last
        boundary that fits. Only the final spoken sentence may cross the
        budget, and by at most `OVERRUN_GRACE` - the same bound `_speak_one`
        allows, rather than that plus a whole chunk.

        Accounting is per sentence even though synthesis is per chunk:
        `stats.script` stays a list of sentences, because the cache stores it
        and `_replay` feeds it back through the speaking path.
        """
        await self._keep_pace(stats, pace)
        gap = silence(self._gaps()[0], self.engine.sample_rate)
        # Keep the controller's view of "words left" honest, as `_speak_one`
        # does: the model rarely hits the budget exactly.
        pace.total_words = max(pace.total_words, pace.spoken_words + chunk.words)

        wpm = pace.next_wpm()
        # The section's pause is time spent too (§931): the chunk must fit
        # in what is left after it, or the pause buys an overrun.
        pause = self._pause_before(chunk.starts_section, stats)
        # A thought is one clip with one gap after it (§1002). A gap counted
        # for each of its sentences dropped a last one that had six seconds
        # to spare: the planned rate is what fills the time exactly, so any
        # extra was over it.
        each, once = ((0.0, SENTENCE_GAP) if settings.voice_chunking == "thought"
                      else (SENTENCE_GAP, 0.0))
        fit = fit_to_budget(chunk.parts, pace.remaining_seconds - pause - once,
                            self._real_wpm(wpm, stats), each, OVERRUN_GRACE)
        if fit.truncated:
            _note_cut_at_length(stats, fit.spoken or stats.script, fit.remainder)
            stats.truncated = True
        if not fit.spoken:
            return
        for pad in self._section_pause(pause, pace, stats):
            yield pad

        # Marked here, in the synthesis path itself, rather than in the pump
        # loop. A mark placed in the loop once recorded the wrong item and
        # produced `first_sentence_to_synthesis` of -26.13s on the 4090 -
        # synthesis apparently beginning 26 seconds before a sentence existed.
        # Impossible numbers are how a misplaced mark announces itself.
        stats.marks.mark("first_sentence")
        tts_start = stats.marks.mark("first_tts_start")
        stats.take_synthesis_mark(stats.marks)
        started = time.perf_counter()
        # The voice is handed numbers and abbreviations as they are said
        # (`spoken_text`) and hard names respelled (`pronunciation`, §165);
        # the captions and the cache keep the digits and the real spelling.
        self._may_voice()
        voiced = _note_voice_residue(speakable(self._respelled(fit.text)), stats)
        try:
            pcm, matched = await self._matched(voiced, fit.text, wpm, stats, pace)
        except Exception as exc:  # noqa: BLE001 - only a refusal is handled
            if not getattr(exc, "refused", ""):
                raise
            async for piece in self._refused(chunk, fit.spoken, exc, pace, stats):
                yield piece
            return
        synth_seconds = time.perf_counter() - started
        tts_done = stats.marks.mark("first_tts_complete")
        if not pcm:
            return
        pcm = self._tidy(self._level_pace(pcm, voiced, stats), stats)
        pcm = await self._finished(pcm, stats)
        self._note_if_said_twice(voiced, pcm, chunk.index, stats)

        audio_seconds = pcm_duration(len(pcm), self.engine.sample_rate)
        stats.marks.add_chunk(fit.text, len(fit.spoken),
                              tts_done - synth_seconds, tts_done, audio_seconds)
        stats.synth_seconds += synth_seconds
        headroom = stats.note_headroom(pace.elapsed + audio_seconds)
        log.debug(
            "chunk %d: %d sentence(s), %.2fs audio in %.2fs (%.0fx realtime), "
            "headroom %.1fs", chunk.index, len(fit.spoken), audio_seconds,
            synth_seconds, audio_seconds / synth_seconds if synth_seconds else 0,
            headroom,
        )
        # Where each sentence starts in the audio, measured before this chunk
        # is counted, so the caption panel follows the voice rather than
        # estimating it (§127).
        starts = _sentence_starts(fit.spoken, pace.elapsed, audio_seconds)
        stats.sent.append({"at": round(pace.elapsed, 2),
                           "sentences": len(fit.spoken), "text": voiced, **matched})
        pace.observe(len(pcm) + len(gap), fit.words)
        stats.sentences += len(fit.spoken)
        stats.words += fit.words
        stats.script.extend(fit.spoken)
        # On screen the moment it is handed to the voice, rather than when the
        # finished script reaches the cache. Captions used to poll the cache
        # and give up after twelve seconds, which is nothing like how long a
        # researched ten-minute episode takes to write - see live_captions.py.
        live_captions.publish(stats.caption_key, fit.spoken, starts,
                              owner=stats.caption_owner or None)
        stats.starts.extend(starts)
        if not stats.first_audio_at:
            stats.first_audio_at = time.perf_counter() - stats.started_at
            log.info("first audio ready after %.2fs", stats.first_audio_at)
        yield pcm
        yield gap

    async def _refused(self, chunk: AssembledChunk, spoken, exc: Exception,
                       pace: PaceController, stats: GenerationStats) -> AsyncIterator[bytes]:
        """A chunk the voice's own service will not read (§1020): its sentences
        one at a time, as written, so only the one refused is left out."""
        if len(spoken) < 2:
            for sentence in spoken:
                self._leave_out(sentence, exc, pace, stats)
            return
        for sentence in spoken:
            alone = dataclasses.replace(
                chunk, text=str(sentence), parts=[sentence], sentences=1,
                words=count_words(sentence), characters=len(sentence), starts_section=False)
            async for piece in self._speak_chunk(alone, pace, stats):
                yield piece

    def _leave_out(self, sentence: str, exc: Exception, pace: PaceController,
                   stats: GenerationStats) -> None:
        """A sentence that is not heard. It stays in the script and passes in the
        captions with no time of its own, so the kept script is whole and can be
        read whole by a voice that will."""
        stats.script.append(sentence)
        stats.starts.append(pace.elapsed)
        live_captions.publish(stats.caption_key, (sentence,), (pace.elapsed,),
                              owner=stats.caption_owner or None)
        note = getattr(self.engine, "note_left_out", None)
        if note is not None:
            note()
        # The words, unless they are somebody's private search or their file:
        # neither has captions or is kept.
        named = self.ahead or (stats.caption_key and self.origin != PRIVATE_ORIGIN)
        log.warning("a line was left out: %s", exc)
        pipeline_errors.record(
            "voice", "a line was left out of an episode",
            f"{exc}: {str(sentence)[:200]!r}" if named else str(exc),
            (stats.query or stats.title) if named else "", pipeline_errors.NOTICE)

    @staticmethod
    def _real_wpm(planned: float, stats: "GenerationStats") -> float:
        """The rate a take is measured against the time left at. Near the end
        `planned` rises to `MAX_WPM`, which Chatterbox cannot do: 23% out on
        one sentence is inside the grace, on a whole thought it ran three
        seconds past the ceiling. So with `thought` (§975), no faster than
        this episode has been spoken so far."""
        made = stats.marks.chunks
        if settings.voice_chunking != "thought" or not made:
            return planned
        seconds = sum(c.audio_seconds for c in made)
        return min(planned, sum(c.words for c in made) * 60 / seconds) if seconds else planned

    def _seams_on(self) -> bool:
        """§976: only for a voice that says a clip at a time."""
        return bool(settings.voice_seams and getattr(self.engine, "levels_pace", False))

    def _gaps(self) -> tuple:
        """Silence put after a chunk, and before one that opens a section."""
        if self._seams_on():
            return seams.inserted(settings.seam_gap), seams.inserted(settings.seam_section_gap)
        return SENTENCE_GAP, float(getattr(settings, "section_gap", SENTENCE_GAP) or 0.0)

    def _tidy(self, pcm: bytes, stats: "GenerationStats") -> bytes:
        """The clip trimmed, levelled and faded (`seams`), before anything is
        measured from it, so captions and the budget see what is heard."""
        if not self._seams_on():
            return pcm
        if stats.seams is None:
            stats.seams = seams.Seams()
        return stats.seams.tidy(pcm, self.engine.sample_rate)

    async def _finished(self, pcm: bytes, stats: "GenerationStats") -> bytes:
        """The clip through the finishing chain (§983), the same length. In a
        thread: a tenth of a second here would hold up every other listener."""
        if not (settings.voice_finish and getattr(self.engine, "levels_pace", False)):
            return pcm
        if stats.finish is None:
            stats.finish = finishing.Finish()
        return await asyncio.to_thread(stats.finish.clip, pcm, self.engine.sample_rate)

    def _pause_before(self, opens: bool, stats: "GenerationStats") -> float:
        """Seconds of silence to add before a sentence or chunk (§931, P5.1,
        rule:section-gap): `SECTION_GAP` in all for one that opens a section,
        the sentence gap already after the last one included. None before
        the first word, none with `SECTION_GAP` at or under the sentence gap."""
        between, section = self._gaps()
        extra = section - between
        if not opens or stats.sentences == 0 or extra <= 0.005:
            return 0.0
        return extra

    def _section_pause(self, seconds: float, pace: PaceController,
                       stats: "GenerationStats"):
        """`_pause_before`'s silence, observed by the pace and counted as
        audio that is not words (`stats.section_pause_seconds`)."""
        if seconds <= 0:
            return
        pad = silence(seconds, self.engine.sample_rate)
        pace.observe(len(pad), 0)
        stats.section_pause_seconds += pcm_duration(len(pad), self.engine.sample_rate)
        yield pad

    async def _synth(self, text: str, wpm: float, stats: "GenerationStats",
                     pace: PaceController, ask: dict | None = None) -> bytes:
        """`engine.synth`, telling a shared worker when this listener runs out
        of audio (§609): now for the first chunk, else the audio already made
        less what has been played. The worker serves the nearest silence
        first, and how long this chunk waited for it is kept. `ask` is the
        take gate's (§978), handed over only when it has something in it."""
        asked = {"ask": ask} if ask else {}
        if self.ahead:
            # Nobody is listening (§610): start nothing while a listener's
            # episode is in progress, and queue behind any that arrives.
            await voice_schedule.wait_for_quiet(settings.voice_ahead_quiet_seconds)
            await self._ahead_wait()
            deadline = voice_schedule.NO_DEADLINE
        elif stats.detached:
            deadline = voice_schedule.NO_DEADLINE  # nobody is listening (§614)
        elif stats.first_audio_at:
            played = (time.perf_counter() - stats.started_at) - stats.first_audio_at
            deadline = time.monotonic() + pace.elapsed - played
        else:
            deadline = time.monotonic()
        turn = voice_schedule.VoiceTurn(deadline=deadline, ahead=self.ahead,
                                        first=not stats.first_audio_at)
        token = voice_schedule.CURRENT.set(turn)
        generation = self._register(stats, text)
        try:
            if generation:
                pcm = await self.engine.synth(text, wpm, self.voice,
                                              generation=generation, **asked)
                if getattr(self.engine, "generation_ignored", False):
                    # A worker from before the field read it at today's
                    # settings (§792): the rest is asked for the same way.
                    stats.register = voice_register.PLAIN
                return pcm
            # Today's register is the call every episode has always made.
            return await self.engine.synth(text, wpm, self.voice, **asked)
        finally:
            voice_schedule.CURRENT.reset(token)
            stats.voice_wait += turn.waited
            # A voice paid for by the word (§1009), in this episode's row.
            owed = getattr(self.engine, "take_cost", None)
            if owed is not None:
                stats.usage.add_voice(owed())

    def _respelled(self, text: str) -> str:
        """Hard names as Chatterbox needs them written. A voice that says them
        itself (`respells = False`, §1009) is given the real spelling."""
        return respell(text) if getattr(self.engine, "respells", True) else text

    def _episode_seed(self, stats: "GenerationStats") -> int | None:
        """The one seed every take of this episode is read from (§978), or
        None for a seed per text as always. From the episode's key, so the same
        episode voiced again is the same reading."""
        if (settings.voice_seed != "episode"
                or not getattr(self.engine, "takes_ask", False)):
            return None
        if stats.seed is None:
            import tts

            key = stats.audio_key or stats.episode_key or stats.caption_key or repr(stats.began_at)
            stats.seed = tts.chunk_seed("episode", key, settings.chatterbox_seed_salt)
        return stats.seed

    def _retake_fits(self, took: float, pace: PaceController,
                     stats: "GenerationStats") -> bool:
        """Whether making a take again would cost the listener nothing: nobody
        is listening, or what they have in hand outlasts it."""
        if self.ahead or stats.detached:
            return True
        if not stats.first_audio_at:
            return False
        played = (time.perf_counter() - stats.started_at) - stats.first_audio_at
        return pace.elapsed - played - took >= take_gate.SPARE_SECONDS

    async def _matched(self, voiced: str, text: str, wpm: float,
                       stats: "GenerationStats", pace: PaceController) -> tuple:
        """`_synth`, with the take held against the episode's others (§978,
        `take_gate`): `(audio, what to keep beside it)`.

        Off (`VOICE_GATE=off`, `VOICE_SEED=words`) this is `_synth`. On, a take
        that does not match is read again from another seed while that costs the
        listener no silence, and the one with the least wrong is used. The first
        take always stands when anything here fails."""
        seed = self._episode_seed(stats)
        nobody = self.ahead or stats.detached
        judging = (getattr(self.engine, "keeps_audio", False)
                   and (settings.voice_gate == "all" or (settings.voice_gate == "ahead" and nobody)))
        if seed is None and not judging:
            return await self._synth(voiced, wpm, stats, pace), {}
        able = getattr(self.engine, "takes_ask", False)
        # The words are only worth hearing when the take could be made again.
        ask = {"seed": seed, "transcribe": judging and self._retake_fits(0, pace, stats)}
        started = time.perf_counter()
        pcm = await self._synth(voiced, wpm, stats, pace, ask if able else None)
        took = time.perf_counter() - started
        kept = {"seed": seed} if ask.get("seed_used") is not None else {}
        if not judging or not pcm:
            return pcm, kept
        try:
            if stats.gate is None:
                stats.gate = take_gate.Gate(
                    levelled=settings.pace_level_max if settings.pace_level
                    and getattr(self.engine, "levels_pace", False) else 0.0)
            gate, rate = stats.gate, self.engine.sample_rate
            best = await asyncio.to_thread(gate.judge, pcm, rate, voiced, text,
                                           ask.get("transcript"))
            gate.takes += 1
            gate.unheard += ask.get("transcript") is None
            first, tries = best.faults, 0
            if first:
                gate.failed += 1
                for kind in first:
                    gate.kinds[kind] = gate.kinds.get(kind, 0) + 1
            while (best.faults and able and not gate.stuck
                   and tries < settings.voice_gate_retakes
                   and self._retake_fits(took, pace, stats)):
                tries += 1
                import tts

                other = {"seed": tts.chunk_seed(f"retake {tries}", voiced, str(seed or "")),
                         "transcribe": True}
                try:
                    again = await self._synth(voiced, wpm, stats, pace, other)
                except Exception as exc:  # noqa: BLE001 - there is a take already
                    log.warning("take gate: could not be read again (%s)", exc)
                    break
                if not again:
                    break
                gate.retakes += 1
                gate.retake_seconds += pcm_duration(len(again), rate)
                if other.get("seed_used") is None:
                    # A worker from before the field reads the same take again.
                    gate.stuck = True
                    log.warning("take gate: the voice worker ignored the seed asked "
                                "for (an image from before §978); no more retakes")
                    break
                judged = await asyncio.to_thread(gate.judge, again, rate, voiced, text,
                                                 other.get("transcript"))
                if judged.cost < best.cost:
                    pcm, best = again, judged
                    kept = {"seed": other["seed_used"]}
            gate.accept(best)
            if first:
                kept["gate"] = {"first": first, "tries": tries, "left": best.faults}
                log.info("take gate: %s after %d more for %r (first: %s, left: %s)",
                         "still failing" if best.faults else "matched", tries,
                         voiced[:80], first, best.faults or "nothing")
            if best.faults:
                gate.kept_failing += 1
                if gate.kept_failing == 1:
                    pipeline_errors.record(
                        "voice", "a take did not match its episode",
                        f"{best.faults} after {tries} more: {voiced[:200]}",
                        stats.query or stats.title, pipeline_errors.NOTICE)
        except Exception:  # noqa: BLE001 - what was voiced is spoken
            log.exception("take gate: could not finish; the best take so far stands")
        return pcm, kept

    def _register(self, stats: "GenerationStats", text: str) -> dict:
        """The voice's settings for this chunk (§792, `voice_register`): `{}`
        for today's. Decided once, at the episode's first chunk, from the
        category it already has - Nando's placement or the brief's while it
        is being written, the stored node on a replay - and lowered for good
        by the first grave sentence. Code only, local reads only; anything
        that goes wrong is today's register."""
        try:
            if not voice_register.step() or not getattr(
                    self.engine, "takes_generation", False):
                return {}
            if stats.register is None:
                if getattr(self.engine, "generation_ignored", False):
                    stats.register = voice_register.PLAIN
                else:
                    node, words = self._register_basis(stats)
                    stats.register = voice_register.for_episode(node, *words)
                log.info("voice register %s for %r", stats.register, stats.query)
            stats.register = voice_register.after(stats.register, text)
            return voice_register.generation(stats.register)
        except Exception:  # noqa: BLE001 - never a reason not to speak
            log.exception("voice register could not be decided; today's")
            stats.register = voice_register.PLAIN
            return {}

    def _register_basis(self, stats: "GenerationStats") -> tuple:
        """`(category node, words)` an episode's register is decided from."""
        notes, key = stats.register_notes, stats.audio_key or stats.episode_key
        words = [stats.query]
        node = ""
        placed = getattr(notes, "category_placement", None)
        node = getattr(placed, "node", "") or ""
        brief = getattr(notes, "register_brief", None)
        if brief is not None:
            words += [getattr(brief, "subject", "") or "",
                      getattr(brief, "category", "") or ""]
            path = list(getattr(brief, "category_path", ()) or ())
            if not node and path:
                node = path[-1]
            if not node and getattr(brief, "category", ""):
                import stories

                node = stories.resolve_category(brief.category) or ""
        if self.cache and key and notes is None:
            node = node or self.cache.category_node(key) or ""
            words.append(getattr(self.cache, "title", lambda _k: "")(key) or "")
        return node, tuple(w for w in words if w)

    async def _keep_pace(self, stats: "GenerationStats", pace: PaceController) -> None:
        """Voice just in time on a shared worker (§614): wait while this
        listener already has more than `VOICE_LEAD_SECONDS` of audio, so the
        worker serves somebody else, and an episode left part-way has voiced
        no more than that past where they stopped.

        Played time is counted from the first audio, while the app holds it
        until its last loading step - so the listener is really further
        behind than this, and the margin errs towards voicing early. Never
        for an engine on this machine, which nobody else is waiting for, nor
        for an episode finished in the background, which nobody hears."""
        ahead = float(settings.voice_lead_seconds or 0)
        if (ahead <= 0 or self.ahead
                or not getattr(self.engine, "shares_workers", False)):
            return  # voicing ahead (§610) has nobody to keep pace with
        while stats.first_audio_at and not stats.detached:
            played = (time.perf_counter() - stats.started_at) - stats.first_audio_at
            spare = pace.elapsed - played - ahead
            if spare <= 0:
                return
            await asyncio.sleep(min(spare, 1.0))

    def _note_if_said_twice(self, voiced: str, pcm: bytes, index: int,
                            stats: "GenerationStats") -> None:
        """A chunk the voice took about twice as long over as its words
        need, on /admin's errors - once an episode. Report only.

        The owner (2026-11-16) heard an episode's first sentence twice in a
        row. The first chunk is that sentence alone (`speech_assembly`), and
        Chatterbox's English model has no check against reading a short text
        again (`chatterbox_speed`), so a voice that did is one way to hear
        exactly that - with the script and the captions showing it once.
        Nothing here could tell: this measures the speech in the chunk
        (silence at either end not counted) against its words at the planned
        rate. Only a production voice; never raises; changes no audio."""
        if stats.said_twice or not getattr(self.engine, "keeps_audio", False):
            return
        try:
            import pace_level

            words = count_words(voiced)
            ratio = pace_level.said_ratio(pcm, self.engine.sample_rate, voiced,
                                          float(settings.target_wpm or 0))
            if ratio is None or ratio < SAID_TWICE_RATIO:
                return
            expected = words * 60.0 / float(settings.target_wpm)
            heard = ratio * expected
            stats.said_twice = True
            which = "the first chunk" if index == 0 else f"chunk {index + 1}"
            log.warning("the voice spoke %.1fs for %d words in %s (about %.1fs "
                        "expected): %r", heard, words, which, expected, voiced[:120])
            pipeline_errors.record(
                "voice", "a chunk ran twice its length",
                f"{heard:.1f}s of speech for {words} words in {which} (about "
                f"{expected:.1f}s expected): {voiced[:200]}",
                stats.query or stats.title, pipeline_errors.NOTICE)
        except Exception:  # noqa: BLE001 - a report, never the episode
            log.debug("could not measure a chunk's length", exc_info=True)

    def _level_pace(self, pcm: bytes, voiced: str, stats: "GenerationStats") -> bytes:
        """The chunk at the episode's own pace (`pace_level`): only for an
        engine with no rate control (Chatterbox), and before anything is
        measured from it, so the captions and the budget see what is heard."""
        if not getattr(self.engine, "levels_pace", False) or getattr(self.engine, "own_pace", False):
            return pcm
        if stats.pace_leveller is None:
            import pace_level

            stats.pace_leveller = pace_level.PaceLeveller()
        return stats.pace_leveller.level(pcm, self.engine.sample_rate, voiced,
                                         self._voice_speed(stats))

    def _voice_speed(self, stats: "GenerationStats") -> float:
        """The speaking voice's playback speed (§925, P2.5): 1.0 unless
        `episode_length_config.json`'s `voice_speed` lists it (empty until
        the owner has heard the proposed speeds). Never raises."""
        try:
            import episode_length

            if not episode_length.config().get("voice_speed"):
                return 1.0  # off: no voice is asked for
            voice = stats.voice or self.voice or ""
            if not voice:
                import voice_bank

                voice = voice_bank.house_slug()
            return episode_length.voice_speed(voice)
        except Exception:  # noqa: BLE001 - as voiced, never silence
            return 1.0

    async def _speak(
        self,
        pump: "_Pump",
        pace: PaceController,
        stats: GenerationStats,
        fatal: bool = True,
    ) -> AsyncIterator[bytes]:
        """Synthesise an already-running sentence stream inside the time budget.

        `fatal=False` means a failure in this stream is logged and skipped
        rather than ending the episode - used for the optional cold open.
        """
        try:
            while True:
                item = await pump.next()
                if item is None:
                    break
                if isinstance(item, Exception):
                    if fatal:
                        raise item
                    log.warning("optional stream failed; continuing", exc_info=item)
                    break
                async for chunk in self._speak_one(item, pace, stats):
                    yield chunk
                if stats.truncated:
                    break
        finally:
            stats.marks.mark("speaking_complete")
            await pump.close()

    async def _speak_one(
        self, sentence: str, pace: PaceController, stats: GenerationStats
    ) -> AsyncIterator[bytes]:
        """Synthesise one sentence, or stop the episode if it no longer fits."""
        await self._keep_pace(stats, pace)
        gap = silence(self._gaps()[0], self.engine.sample_rate)
        words = count_words(sentence)
        # Keep the controller's view of "words left" honest: the model rarely
        # hits the budget exactly, so grow the total when it overshoots rather
        # than sprinting through the remainder.
        pace.total_words = max(pace.total_words, pace.spoken_words + words)

        wpm = pace.next_wpm()
        # Will this sentence fit in the time that is left? Speeding up is
        # already clamped to a rate a listener accepts, so an over-long script
        # has to be cut rather than gabbled. Cutting at a sentence boundary is
        # why the pipeline works in sentences.
        pause = self._pause_before(starts_section(sentence), stats)
        estimated = words / (wpm / 60.0) + SENTENCE_GAP + pause
        if estimated > pace.remaining_seconds + OVERRUN_GRACE:
            _note_cut_at_length(stats, stats.script, [sentence])
            stats.truncated = True
            return
        for pad in self._section_pause(pause, pace, stats):
            yield pad

        stats.marks.mark("first_sentence")
        stats.marks.mark("first_tts_start")
        stats.take_synthesis_mark(stats.marks)
        started = time.perf_counter()
        self._may_voice()
        voiced = _note_voice_residue(speakable(self._respelled(sentence)), stats)
        try:
            pcm, matched = await self._matched(voiced, sentence, wpm, stats, pace)
        except Exception as exc:  # noqa: BLE001 - only a refusal is handled
            if not getattr(exc, "refused", ""):
                raise
            self._leave_out(sentence, exc, pace, stats)
            return
        synth_seconds = time.perf_counter() - started
        tts_done = stats.marks.mark("first_tts_complete")
        if not pcm:
            return
        pcm = self._tidy(self._level_pace(pcm, voiced, stats), stats)
        pcm = await self._finished(pcm, stats)

        # Compare audio produced against wall clock consumed. A listener hears
        # silence exactly when the second overtakes the first, so this is the
        # number that matters, and it is logged for every sentence.
        audio_seconds = pcm_duration(len(pcm), self.engine.sample_rate)
        stats.synth_seconds += synth_seconds
        headroom = stats.note_headroom(pace.elapsed + audio_seconds)
        log.debug(
            "sentence %d: %.2fs audio in %.2fs (%.0fx realtime), headroom %.1fs",
            stats.sentences + 1, audio_seconds, synth_seconds,
            audio_seconds / synth_seconds if synth_seconds else 0, headroom,
        )
        stats.marks.add_chunk(sentence, 1, tts_done - synth_seconds, tts_done,
                              pcm_duration(len(pcm), self.engine.sample_rate))
        start = pace.elapsed
        stats.sent.append({"at": round(start, 2), "sentences": 1, "text": voiced, **matched})
        pace.observe(len(pcm) + len(gap), words)
        stats.sentences += 1
        stats.words += words
        stats.script.append(sentence)
        stats.starts.append(start)
        live_captions.publish(stats.caption_key, (sentence,), (start,),
                              owner=stats.caption_owner or None)
        if not stats.first_audio_at:
            stats.first_audio_at = time.perf_counter() - stats.started_at
            log.info("first audio ready after %.2fs", stats.first_audio_at)
        yield pcm
        yield gap

    # ---- which streaming architecture this request uses -------------------
    #
    # One decision, read from `settings.streaming_pipeline` at request time
    # and applied at every point a pump is made or spoken. **The default is
    # `phase6`**: an installation that has never heard of this setting gets the
    # validated architecture, and reaching the older one takes naming it.
    # Rolling back is still one environment variable and a restart.
    #
    # The two architectures are not blended: a pump made by `_start_phase6`
    # carries `AssembledChunk` and must be spoken by `_speak_phase6`, so the
    # three helpers below always agree with each other.

    def _phase6(self) -> bool:
        """True for Phase 6, False for legacy, and an error for anything else.

        Written as a membership test rather than `== "phase6"` on purpose.
        Equality makes every unrecognised value mean *legacy* - silently, at
        request time, on the listener's episode. That is the failure mode this
        project has lost the most time to, and now that phase6 is the default
        it would turn a typo into a downgrade nobody chose.

        `Settings.__post_init__` already refuses an unknown value at import.
        This is the second gate, because the first one is bypassable: a test
        substituting a settings object, or any code path that builds one
        without validation, would otherwise reach production semantics through
        a name that means nothing.
        """
        choice = settings.streaming_pipeline
        if choice not in STREAMING_PIPELINES:
            raise ValueError(
                f"STREAMING_PIPELINE={choice!r} is not a pipeline. Use one of: "
                f"{', '.join(STREAMING_PIPELINES)}. Refusing rather than "
                "falling back - an unrecognised value must never quietly "
                "select an architecture.")
        return choice == "phase6"

    @staticmethod
    def _headroom_probe(pace: PaceController, stats: GenerationStats):
        """Seconds of audio made but not yet played, read live.

        The same quantity `_speak_chunk` compares against zero to declare
        starvation, so there is one definition of "the listener is about to run
        out" rather than two. It is deliberately conservative - it counts from
        the start of generation rather than from the first byte, so it
        understates the buffer by the time-to-first-audio and therefore ships
        early rather than late.

        **Early is not free** (§975): each sentence shipped alone is a seam,
        and after an ordinary wait this reads "run out" for the whole
        episode. With `VOICE_CHUNKING` set, it counts from the first audio,
        as `note_headroom` has since §602, and is None - no opinion - before
        there is any and when nobody is listening.
        """
        def probe() -> Optional[float]:
            made = pace.elapsed - (time.perf_counter() - stats.started_at)
            if settings.voice_chunking == "sentence":
                return made
            if stats.ahead or stats.detached or not stats.first_audio_at:
                return None
            return made + stats.first_audio_at

        return probe

    @staticmethod
    def _thought_room(pace: PaceController, stats: GenerationStats):
        """For `ThoughtAssembler` (§975): given how many chunks it has let
        go, whether the voice is free for another and how many words it may
        hold. As many as can be made *twice* - the worker retakes a chunk
        that came out wrong - while the listener hears what they have, and
        still leave `SPARE_SECONDS`, at the speed the last two chunks of
        *this* episode were made - queueing behind other listeners and a cold
        start are in that number. None: nobody is listening."""
        before = stats.chunks_taken

        def look(released: int) -> tuple:
            if stats.chunks_taken - before < released:
                return False, 0.0
            if stats.ahead or stats.detached:
                return True, None
            made = stats.marks.chunks
            if not stats.first_audio_at or not made:
                return True, 0.0
            left = pace.elapsed + stats.first_audio_at - (
                time.perf_counter() - stats.started_at)
            speed = min(c.audio_seconds / max(c.generate_seconds, 0.01) for c in made[-2:])
            a_second = sum(c.words for c in made) / max(sum(c.audio_seconds for c in made), 0.1)
            return True, max(0.0, left - SPARE_SECONDS) / 2 * speed * a_second

        return look

    def _pump_for(self, sentences: AsyncIterator[str],
                  stats: Optional[GenerationStats] = None,
                  pace: Optional[PaceController] = None,
                  completion_mark: str = "claude_complete",
                  first_sentence_mark: str = "") -> "_Pump":
        """Start a sentence stream under whichever architecture is selected.

        Each call builds its own pump, and under Phase 6 its own script buffer
        and assembler with it, so two streams in one episode - the body and a
        top-up - can never share assembler state or interleave their text into
        one chunk.
        """
        marks = stats.marks if stats is not None else None
        if spoken_text.strict():
            sentences = _without_labels(sentences, stats)
        if not self._phase6():
            return self._start(sentences, marks, completion_mark,
                               first_sentence_mark)
        probe = (self._headroom_probe(pace, stats)
                 if pace is not None and stats is not None else None)
        thoughts = (self._thought_room(pace, stats) if probe is not None
                    and settings.voice_chunking == "thought" else None)
        return self._start_phase6(sentences, None, marks, completion_mark,
                                  probe, first_sentence_mark, thoughts,
                                  first_alone=not getattr(stats, "ahead", False))

    def _speak_pump(self, pump: "_Pump", pace: PaceController,
                    stats: GenerationStats, fatal: bool = True) -> AsyncIterator[bytes]:
        return (self._speak_phase6(pump, pace, stats, fatal) if self._phase6()
                else self._speak(pump, pace, stats, fatal))

    async def _cache_key(self, plan: EpisodePlan) -> str:
        """Where this episode lives in the shared cache. "" when caching is off."""
        if not self.cache:
            return ""
        # `getattr`, not an attribute access: before this was extracted, the
        # client was only reached when CACHE_SEMANTIC_KEY was on, so a
        # generator without one worked fine. Reading it eagerly here made the
        # pipeline require an attribute it had never required.
        return await key_for(plan, getattr(self.generator, "client", None))

    def _bucket(self, plan: EpisodePlan) -> str:
        """The set of entries this episode could stand in for. "" when off."""
        if not self.cache:
            return ""
        return bucket_for(plan)

    async def title_for(self, plan: EpisodePlan) -> str:
        """The episode's own name, or "". Mirrors `thread_for` exactly.

        Only known once the script has been written, which is after the audio
        response headers have gone out - so the player opens on a provisional
        title derived from the question and swaps this in when it lands, the
        same way the Go Deeper chip fills.
        """
        title, _final = await self.title_state(plan)
        return title

    async def title_state(self, plan: EpisodePlan) -> tuple[str, bool]:
        """`(title, final)`: the best name this episode has right now.

        The cache's is the writer's own and is final. Failing that, the live
        track - which holds the brief's provisional title from before the
        first word, then the writer's when the script finishes (§127). The
        interface keeps asking until `final`, so a provisional title is
        replaced rather than kept.
        """
        if not is_shareable(plan.query):
            return "", False
        key = await self._cache_key(plan) if self.cache else ""
        if self.cache:
            reader = getattr(self.cache, "title", None)
            stored = reader(key) if reader is not None else ""
            if stored:
                return stored, True
        return live_captions.read_title(key)

    async def episode_meta(self, plan: EpisodePlan,
                           current_only: bool = False) -> dict:
        """Thread, title (and whether it is final) and summary, from one key.

        One `_cache_key` rather than one per field: with `CACHE_SEMANTIC_KEY`
        on, computing the key is a model call, and `/api/next` is polled
        every couple of seconds while an episode is being written.

        `current_only` is for the player asking about the episode it is
        playing (§143). A row is kept a week but served to a new request only
        while current, so past that window the episode being heard is a new
        one being written under the same key - and the kept row's title,
        thread and sourced time belong to the old one. Read them and the
        player would stop asking, holding the wrong name. A card naming an
        episode (`_episode_blurb`) wants the kept row and does not pass it.
        """
        empty = {"thread": "", "threads": [], "title": "", "title_final": False,
                 "summary": "", "sourced_at": 0.0, "explicit": False, "subject": ""}
        if not is_shareable(plan.query):
            return empty
        key = await self._cache_key(plan) if self.cache else ""
        out = dict(empty)
        # Who or what the brief said it is about, while the track lives
        # (§696). Never stored: a replay offers what the words name.
        out["subject"] = live_captions.read_subject(key)
        # Whether it swears (§171), from what this generation has said so far
        # when one is in flight, else from the kept script - the same order
        # captions read in. It can only turn on as an episode is written, so
        # the player keeps its E once it has drawn it.
        live = live_captions.read(key)
        if live is not None:
            out["explicit"] = content_filter.is_explicit(live[0])
        elif self.cache and not (current_only and not self._is_current(key)):
            out["explicit"] = bool(
                getattr(self.cache, "explicit", lambda _k: False)(key))
        if self.cache and current_only and not self._is_current(key):
            out["title"], out["title_final"] = live_captions.read_title(key)
            return out
        if self.cache:
            out["thread"] = self.cache.thread(key) or ""
            # The other ways down (§710), for Go Deeper's further chips.
            out["threads"] = list(getattr(self.cache, "threads", lambda _k: ())(key) or ())
            stored = getattr(self.cache, "title", lambda _k: "")(key)
            if stored:
                out["title"], out["title_final"] = stored, True
            out["summary"] = getattr(self.cache, "summary", lambda _k: "")(key) or ""
            # When the information it was written from was sourced (§143), so
            # the player can say how old what it is hearing is.
            out["sourced_at"] = float(
                getattr(self.cache, "sourced_at", lambda _k: None)(key) or 0.0)
        if not out["title"]:
            out["title"], out["title_final"] = live_captions.read_title(key)
        return out

    def _is_current(self, key: str) -> bool:
        """Would a new request be served the row under `key`? No hit counted.
        A cache without the §143 reader answers as it always did: yes."""
        reader = getattr(self.cache, "written_at", None)
        if reader is None:
            return True
        try:
            return reader(key) is not None
        except Exception:  # noqa: BLE001 - a broken read is not a current row
            return False

    async def summary_for(self, plan: EpisodePlan) -> str:
        """The episode's one-sentence summary from the cache, or ""."""
        if not self.cache or not is_shareable(plan.query):
            return ""
        reader = getattr(self.cache, "summary", None)
        if reader is None:
            return ""
        return reader(await self._cache_key(plan))

    async def thread_for(self, plan: EpisodePlan) -> str:
        """The go-deeper thread of an episode that has already been generated.

        Read out of the cache, so it costs nothing and needs no second call.
        The thread is only known once the script has been written, which is
        after the audio response headers have gone out - hence a separate
        lookup rather than a header on /api/audio.
        """
        if not self.cache or not is_shareable(plan.query):
            return ""
        return self.cache.thread(await self._cache_key(plan))

    async def sources_for(self, plan: EpisodePlan) -> str:
        """Provenance JSON for an episode already generated, or "".

        Mirrors `thread_for` exactly, and for the same reason: what an episode
        drew on is only known once the script has been written, which is after
        the audio response headers have gone out.
        """
        if not is_shareable(plan.query):
            return ""
        key = await self._cache_key(plan) if self.cache else ""
        # In flight first, for the same reason captions read their live track
        # first: on the retrieval path the evidence packet exists before the
        # first sentence does, and the cache does not have it until the
        # episode has finished. A panel that can only appear after the last
        # word has answered "where is this coming from?" too late to matter.
        live = live_captions.read_sources(key)
        # A live track with nothing on it yet must not hide what the cache
        # holds (§288): a replay's track is opened empty. But while this
        # key is being written again the cache holds the episode it
        # replaces, whose sources are not this one's: "" until it is done.
        if live and provenance_mod.Provenance.from_json(live).items:
            return live
        if live_captions.is_writing(key):
            return live
        if not self.cache:
            return ""
        reader = getattr(self.cache, "sources", None)
        if reader is None:
            return ""
        return reader(key)

    async def script_for(self, plan: EpisodePlan) -> list:
        """The written sentences for an episode already generated, or [].

        What live captions read. Mirrors `sources_for` and `thread_for`
        exactly, including the part that matters most: **it never generates.**
        A caption track that could trigger a write would be a second full
        Claude call for every episode somebody chose to read along with, which
        is the expensive half of an episode paid twice for one listen.

        So captions are available once the script is in the cache, which is
        well before the audio finishes - the script is written far faster than
        it is spoken - and are honestly unavailable for an episode that is not
        cached at all, which is what an attachment episode is by design.
        """
        if not self.cache or not is_shareable(plan.query):
            return []
        reader = getattr(self.cache, "get", None)
        if reader is None:
            return []
        return list(reader(await self._cache_key(plan)) or [])

    async def captions_for(self, plan: EpisodePlan) -> tuple:
        """`(sentences, live, done)` for live captions. Never generates.

        The live track first, the cache behind it - and that order is the
        whole point. `script_for` reads the cache, which is written once when
        the episode finishes, so on a first listen it holds nothing under this
        key until after the last word has been spoken. That is the one moment
        a caption panel is no use, and it is why the panel used to say "no
        transcript for this one" about perfectly ordinary long episodes.

        A live track is *this* generation; a cache entry may be an older one
        under the same key while a re-write is in flight. So a live track wins
        where both exist, rather than being a fallback for a cache miss.

        `done` distinguishes "still being written" from "that is all of it",
        which is what lets a client stop asking. Anything with no live track
        is finished as far as this process can tell - it is either cached, or
        an attachment episode, which has no captions by design.
        """
        key = await self._cache_key(plan) if is_shareable(plan.query) else ""
        live = live_captions.read(key)
        if live is not None:
            sentences, done = live
            return list(sentences), True, bool(done)
        return list(await self.script_for(plan)), False, True

    async def progress_for(self, plan: EpisodePlan) -> dict:
        """Which loading-screen steps this episode has finished (§148).

        Read from the live track only, never the cache: it describes an
        episode being made right now, and asking it can never start one.
        """
        key = await self._cache_key(plan) if is_shareable(plan.query) else ""
        return live_captions.read_progress(key)

    async def caption_starts(self, plan: EpisodePlan) -> list:
        """Where each live sentence starts in the audio, or [] if unmeasured.

        A separate read rather than a fourth element of `captions_for`, whose
        shape callers and tests already unpack. Only a live track has these:
        the cache stores sentences, and a replay publishes a fresh live track
        of its own as it is spoken, so a replay gets measured timings too.
        """
        key = await self._cache_key(plan) if is_shareable(plan.query) else ""
        return live_captions.read_starts(key)

    def _count_play(self, key: str) -> None:
        """One real play of `key`, for Explore's count. Never raises."""
        counter = getattr(self.cache, "record_play", None)
        if key and counter is not None:
            try:
                counter(key)
            except Exception:  # noqa: BLE001 - a counter never costs a play
                log.debug("could not count a play of %s", key, exc_info=True)

    # ---- kept audio (§132) -------------------------------------------------

    def _keeps_audio(self) -> bool:
        """Whether this pipeline reads and writes finished audio.

        A production voice only (`TTSEngine.keeps_audio`), and a cache that
        knows how - a test double standing in for the script cache does not,
        and must not be asked to.
        """
        return bool(settings.audio_cache and self.cache is not None
                    and getattr(self.engine, "keeps_audio", False)
                    and hasattr(self.cache, "get_audio"))

    def _settle_voice(self, stats: "GenerationStats") -> None:
        """About to be voiced, so in a voice of the engine that will speak. A
        play may name a voice only for the audio kept in it (§1010: an episode
        read by FAM's own voice before Mistral took over, or the other way):
        once there is none, the engine's own default speaks, under its name."""
        engine = getattr(self.engine, "name", "")
        named = (self.voice or "").split(":", 1)[0] if ":" in (self.voice or "") else ""
        if named and named != engine and "mistral" in (named, engine) and self._keeps_audio():
            self.voice = None
            stats.voice = ""

    def _audio_voice(self) -> str:
        """The voice half of an audio row's key. The engine is named even when
        no voice was chosen, so a default that moves to a different engine is
        a different voice rather than somebody else's audio.

        **No voice chosen means the default voice, by its own id** (§134).
        The app sends `remote:reference_3` - the first voice `/api/voices`
        lists - while a shared link, a tap made before that list loaded and
        every other caller that names no voice sent nothing, and nothing was
        keyed `remote:default`. Same engine, same weights, same reference
        recording: one episode stored twice and voiced on RunPod twice, by
        the one knob whose whole job is to stop that. The default is resolved
        to the id the app would have sent, but only when it belongs to *this*
        engine - a default on some other engine is not what this one speaks.
        """
        if self.voice:
            return self.voice
        # From the engine's own class rather than `tts.default_voice()`, which
        # asks every engine whether it is reachable: a remote engine that blips
        # for a second would answer with the placeholder's id, and the episode
        # would be keyed `remote:default` again - the double storage this
        # exists to stop.
        try:
            default = type(self.engine).default_voice_id() or ""
        except Exception:  # noqa: BLE001 - a key, never a reason to fail a play
            default = ""
        if default.split(":", 1)[0] == self.engine.name:
            return default
        return f"{self.engine.name}:default"

    async def has_stored_audio(self, plan: EpisodePlan) -> bool:
        """True when this exact episode can be played without the voice engine.

        For `/api/audio` to decide whether to wake a serverless GPU: waking one
        for an episode that will be read out of SQLite is paying for a boot
        nobody uses. A hint only, and it answers False rather than spend a
        model call when the key needs one. Since §134 a near match counts: see
        `_stored_audio_key`.
        """
        return bool(await self._stored_audio_key(plan))

    async def stored_link(self, plan: EpisodePlan, expires: int) -> Optional[dict]:
        """A signed link to this episode's kept audio in the bucket, for a
        client to read itself (§252), or None to stream it as before.

        Only where the serving path would replay kept audio - the same key
        `has_stored_audio` finds, near matches included - and only for Opus
        in a bucket. Nothing here calls a model or the voice; signing the
        link is arithmetic. The answer carries what the stream's headers and
        captions would have: the episode's id, its true length, and the
        sentences and starts in that audio.
        """
        key = await self._stored_audio_key(plan)
        if not key:
            return None
        store = audio_store.get_store()
        if store is None or not hasattr(store, "link"):
            return None
        info = await asyncio.to_thread(
            self.cache.audio_link, key, self._audio_voice(), self.engine.sample_rate)
        if not info:
            return None
        # S3 refuses X-Amz-Expires outside one second to a week.
        expires = max(1, min(604800, int(expires)))
        url = store.link(info["object_key"], expires)
        if not url:
            return None
        # The id the stream would send (`GenerationStats.episode`): an
        # `episode=` replay keeps its own key, stamped with what it resolved to.
        named = parse_episode_id(plan.episode)[0] if plan.episode else key
        episode = episode_id(named, info["sourced"] or time.time())
        # Everything a streamed cache hit does at this point except the bytes
        # (`_stream_pcm`): the play counted - it is what slides an evergreen
        # entry and its audio forward (§134) - prefetch's hit recorded, and
        # the captions and the final title published under the *listener's*
        # key, which on a near hit is not `key`.
        self._count_play(key)
        prefetch.note_consumed(key)
        caption_key = await self._cache_key(plan) if is_shareable(plan.query) else ""
        if caption_key:
            starts = info["starts"] if len(info["starts"]) == len(info["sentences"]) else None
            owner = live_captions.open_track(caption_key)
            live_captions.mark_cached(caption_key)
            live_captions.publish_title(
                caption_key, getattr(self.cache, "title", lambda _k: "")(key), final=True)
            live_captions.publish(caption_key, info["sentences"], starts, owner=owner or None)
            live_captions.close(caption_key, owner=owner or None)
        return {**info, "url": url, "key": key, "episode": episode,
                "expires": expires}

    async def _stored_audio_key(self, plan: EpisodePlan) -> str:
        """The key whose kept audio the serving path would replay for this
        plan, or "" when it would voice the episode. The one definition behind
        `has_stored_audio` (whether to wake the GPU) and `stored_link`."""
        if plan.episode and self._keeps_audio() and self.cache:
            # A heard episode, replayed by its identity (§173).
            key = self.cache.resolve_episode(plan.episode)
            return key if key and self.cache.has_audio(
                key, self._audio_voice(), self.engine.sample_rate) else ""
        if (not self._keeps_audio() or settings.cache_semantic_key
                or not is_shareable(plan.query) or plan.attachments):
            return ""
        key = await self._cache_key(plan)
        if not key:
            return ""
        voice, rate = self._audio_voice(), self.engine.sample_rate
        # Kept audio is played only when the serving path will play its
        # script: a replay plays anything kept, anything else only a current
        # one - past its window the episode is written again, and that needs
        # the voice (§143).
        if self.cache.has_audio(key, voice, rate) and (
                plan.cached_only or self.cache.get(key)):
            return key
        # **A near match plays the neighbour's audio, so it must not wake the
        # GPU either** (§134). The serving path already swaps to the
        # neighbour's key and reads its stored audio; this hint answered for
        # the exact key only, so every re-phrased replay of a kept episode
        # booted a serverless worker to read nothing. The same local scan the
        # serving path makes (milliseconds, no model call), and only when the
        # exact key has no live script - otherwise the serving path would
        # never look at a neighbour and nor may this.
        if plan.cached_only or self.cache.get(key):
            return ""
        bucket = self._bucket(plan)
        near = self.cache.nearest(bucket, plan.query) if bucket else None
        return near[0] if near and self.cache.has_audio(near[0], voice, rate) else ""

    async def _play_stored(self, stored, stats: GenerationStats) -> AsyncIterator[bytes]:
        """Stream kept audio exactly as it was first streamed. No engine call.

        In one-second slices rather than one blob, so it reaches the player
        through the same streaming path, primes the same pre-roll and can be
        cancelled mid-episode like anything else.
        """
        stats.audio = "stored"
        stats.script = list(stored.sentences)
        stats.starts = list(stored.starts)
        stats.sentences = len(stored.sentences)
        stats.words = sum(count_words(s) for s in stored.sentences)
        live_captions.publish(stats.caption_key, stored.sentences,
                              stored.starts if len(stored.starts)
                              == len(stored.sentences) else None,
                              owner=stats.caption_owner or None)
        stats.first_audio_at = time.perf_counter() - stats.started_at
        sent = 0
        if (stats.opus and stored.codec == audio_codec.OPUS
                and audio_codec.can_stream(stored.sample_rate)):
            # §242: the stored packets themselves - no decode, no re-encode,
            # no second generation of loss. Each chunk says how much PCM it
            # stands for, so the pre-roll and the length below are unchanged.
            stats.opus_preskip, pieces = await asyncio.to_thread(
                audio_codec.stored_packets, stored.blob, stored.frames,
                stored.sample_rate)
            stats.opus_passthrough = True
        else:
            pieces = stored.slices()
        try:
            while True:
                # A slice at a time, off the loop: an Opus second decodes in
                # a few milliseconds, so the first word waits for one slice
                # and never for the whole episode (§237).
                piece = await asyncio.to_thread(next, pieces, None)
                if piece is None:
                    break
                sent += audio_codec.pcm_len(piece)
                yield piece
        finally:
            # The episode's length, not how much of it was heard - as before.
            stats.audio_seconds = pcm_duration(
                stored.frames * 2 or sent, stats.sample_rate)
            log.info("stored audio for this episode: %.1fs (%s), no synthesis",
                     stats.audio_seconds, stored.codec)
            live_captions.close(stats.caption_key, owner=stats.caption_owner or None)

    async def _keep_audio(self, pcm: bytes, stats: GenerationStats) -> None:
        """Write this play's audio for next time. Never raises.

        Off the event loop: compressing ten minutes of PCM is a few hundred
        milliseconds, and it happens after the last byte has already gone.

        Not when the voice could not say it spoke the voice asked for
        (§333): kept under that voice's name, it would replay as that voice
        for a week whatever it actually was.
        """
        if getattr(self.engine, "voice_unconfirmed", False):
            log.info("audio for %s not kept: the voice did not confirm %s",
                     stats.audio_key[:12], self._audio_voice())
            return
        try:
            # Where each sentence began (§522), for `episode_quality.drop_off`.
            import episode_quality

            await asyncio.to_thread(
                episode_quality.note_starts, stats.episode_key or stats.audio_key,
                stats.sourced_stamp, list(stats.script), list(stats.starts),
                pcm_duration(len(pcm), self.engine.sample_rate))
        except Exception:  # noqa: BLE001
            log.exception("could not keep the sentence starts; continuing")
        try:
            kept = await asyncio.to_thread(
                self.cache.put_audio, stats.audio_key, self._audio_voice(),
                self.engine.sample_rate, pcm, list(stats.script),
                list(stats.starts))
            if kept:
                stats.audio = "kept"
                log.info("kept %.1fs of audio for %s", pcm_duration(
                    len(pcm), self.engine.sample_rate), stats.audio_key[:12])
                note = getattr(self.cache, "note_sent", None)
                if note is not None:
                    await asyncio.to_thread(note, stats.audio_key,
                                            self._audio_voice(), list(stats.sent))
        except Exception:
            log.exception("could not keep this episode's audio; continuing")

    async def voice_ahead(self, key: str, query: str, minutes,
                          wait: Callable[[], Any]) -> str:
        """Voice the script kept under `key` and keep its audio, with nobody
        listening (§610). Returns what happened, in a word.

        The speaking path a tap on this episode would take - the same replay
        of the same sentences through the same pacing, voice and lexicon - so
        the kept audio is what that tap would have voiced and kept, under the
        same row. Nothing a tap records happens here: no play is counted, no
        prefetch hit, no caption track, no "voice fell behind". Every chunk
        waits for no listener to be in progress and then for `wait()` - the
        caller's proof that only an idle always-on worker can take it, so it
        costs nothing extra (`voice_ahead.wait_for_the_active_worker`).
        Required: there is no way to voice ahead without saying how.
        """
        if not (self._keeps_audio() and self.cache_writes and key):
            return "off"
        voice, rate = self._audio_voice(), self.engine.sample_rate
        if self.cache.has_audio(key, voice, rate):
            return "kept"
        # Only a script a tap would still be served (§143): past its window
        # the tap writes a new one, and this audio would be for nobody.
        if not self.cache.holds(key):
            return "gone"
        sentences = self.cache.script(key)
        if not sentences:
            return "gone"
        plan = plan_episode(query, minutes)
        stats = GenerationStats(ahead=True, audio_key=key, episode_key=key)
        stats.query = query
        stats.engine, stats.voice, stats.sample_rate = (
            self.engine.name, self.voice or "", rate)
        pace = PaceController(target_seconds=float(plan.target_seconds),
                              total_words=plan.word_budget, sample_rate=rate)
        _kept_length(pace, self.cache, key, sentences)
        said = _kept_close(pace, self.cache, key,
                           _with_sections(self.cache, key, sentences), self._audio_voice(), stats)
        self.ahead = True
        self._ahead_wait = wait
        pcm = bytearray()
        async for chunk in self._speak_pump(
                self._pump_for(_replay(said), stats, pace), pace, stats):
            pcm.extend(chunk)
        async for chunk in self._finish(pace, stats):
            pcm.extend(chunk)
        # The script may have been written again while it was voiced: this
        # audio is of the old words, and is not kept under the new ones.
        if self.cache.script(key) != sentences or not stats.sentences:
            return "changed"
        await self._keep_audio(bytes(pcm), stats)
        return "voiced" if stats.audio == "kept" else "not kept"

    async def stream_pcm(
        self, plan: EpisodePlan, stats: Optional[GenerationStats] = None
    ) -> AsyncIterator[bytes]:
        """Yield raw PCM for the whole episode, starting as soon as possible.

        Records what it yields when the audio may be kept, and keeps it once
        the whole episode has gone out - never a partial one, because a stream
        the listener abandoned stops here without reaching the end.
        """
        stats = stats if stats is not None else GenerationStats()
        # What the episode was asked, for anything that reports on it
        # mid-stream (`pipeline_errors`, §269).
        stats.query = stats.query or plan.query
        recorded = bytearray() if (self._keeps_audio() and self.cache_writes) else None
        inner = self._stream_pcm(plan, stats)
        # A listener's episode is in progress: voicing ahead stands aside
        # until it is over, or until it turns out to be kept audio (§610).
        listening = voice_schedule.listener_started()

        def stop_listening() -> None:
            nonlocal listening
            if listening:
                voice_schedule.listener_finished(listening)
                listening = 0

        # §614: the episode runs in a task of its own, so one saved, shared or
        # vibed while playing (`live_keep.hold`) can be finished and kept after
        # its listener leaves. Any other is stopped the moment they do,
        # exactly as before: the task is cancelled with the stream.
        live = live_keep.register(plan.query, plan.minutes) if recorded is not None else None
        out: asyncio.Queue = asyncio.Queue()
        done = object()

        async def run() -> None:
            try:
                async for chunk in inner:
                    if listening and stats.audio == "stored":
                        stop_listening()
                    if recorded is not None and stats.audio != "stored":
                        recorded.extend(chunk)
                    if not stats.detached:
                        out.put_nowait(chunk)
                if recorded and stats.audio_key and stats.sentences:
                    await self._keep_audio(bytes(recorded), stats)
            finally:
                # The inner stream owns the model call and the synthesis
                # queue; closing it here stops both at once.
                await inner.aclose()
                if live is not None:
                    live_keep.unregister(live)
                out.put_nowait(done)

        task = asyncio.ensure_future(run())
        finished = False
        try:
            while True:
                chunk = await out.get()
                if chunk is done:
                    break
                yield chunk
            finished = True
            await task  # raises what the episode raised
        finally:
            # Nobody hears the rest either way: voicing ahead may go on (§610).
            stop_listening()
            if not finished and not task.done():
                if live is not None and live.held:
                    # Saved, shared or vibed: finish it behind every live
                    # listener and keep the whole of it.
                    stats.detached = True
                    _FINISHING.add(task)
                    task.add_done_callback(_finished_in_background)
                    task.add_done_callback(
                        lambda _t, s=stats: [f() for f in list(s.after_background)])
                    log.info("listener left %r part-way; it was kept, so it "
                             "is finished in the background", plan.query)
                else:
                    task.cancel()
                    try:
                        await task
                    except BaseException:
                        pass

    async def _stream_pcm(
        self, plan: EpisodePlan, stats: GenerationStats
    ) -> AsyncIterator[bytes]:
        # Somebody is waiting on this one. Prefetch reads the clock this sets
        # and stands aside - a speculative episode that delays a real one has
        # inverted the entire point of prefetching.
        prefetch.note_live_generation()
        stats.plan_seconds = plan.target_seconds
        stats.engine = self.engine.name
        stats.voice = self.voice or ""
        stats.sample_rate = self.engine.sample_rate

        pace = PaceController(
            target_seconds=float(plan.target_seconds),
            total_words=plan.word_budget,
            sample_rate=self.engine.sample_rate,
        )

        # --- Cache: has anyone already asked for this? --------------------
        shareable = is_shareable(plan.query)
        key = await self._cache_key(plan) if shareable else ""
        bucket = self._bucket(plan) if shareable else ""
        # Captions are published under the cache key, so they are available
        # while the episode is being spoken rather than only once the finished
        # script has been written. Opened here - before the cache is consulted
        # - so that a replay publishes too: the same panel reads both, and a
        # replayed episode that produced no live track would be the one case
        # where the sentences existed and nothing showed them.
        stats.caption_key = key
        stats.caption_owner = live_captions.open_track(key)
        # The loading screen checks off each step from this episode's own
        # marks as they happen - see `live_captions.read_progress`.
        live_captions.attach_marks(key, stats.marks)
        if self.cache and shareable:
            # A replay surface replays anything still kept, stamped with when
            # it was sourced; every other request is served only a script
            # that is still current, and otherwise writes a new one (§143).
            if plan.episode:
                # The listening history (§173): *this* heard episode, from the
                # key or the archive copy made when its question was written
                # again. Kept, not current, and never a neighbour - a replay
                # of something already heard, which never writes.
                key = self.cache.resolve_episode(plan.episode)
                cached = self.cache.get(key, current=False) if key else None
            else:
                cached = self.cache.get(key, current=not plan.cached_only)
            #: The key this request writes under if nothing kept is played:
            #: always its own, never a neighbour's (§883 review).
            own_key = key
            if cached and _runs_past_selected(plan, cached):
                # A search or Go Deeper chose its length: a kept script
                # longer than that - a browse row under the same words - is
                # not its episode, so it writes its own (§882).
                log.info("LENGTH kept script for %r runs past its %s min; "
                         "writing it at the length chosen", plan.query, plan.minutes)
                cached = None
            elif cached:
                stats.match = "exact"
            elif bucket and not plan.cached_only:
                # Nobody has asked this in these words. Someone may have asked
                # it in different ones - which is most of what the cache misses,
                # since the key is an exact token set and people do not phrase
                # questions the same way twice.
                #
                # Not for `cached_only`: Explore offers a specific episode that
                # a listener has already seen the title of, and handing them a
                # near neighbour instead would be answering a question they did
                # not tap. A replay surface has to replay.
                near = self.cache.nearest(bucket, plan.query)
                if near:
                    cached = self.cache.get(near[0])
                    if cached and _runs_past_selected(plan, cached):
                        # A neighbour longer than the length chosen is not
                        # this episode either (§882), and its row is never
                        # written over (§883 review): the key stays our own.
                        log.info("LENGTH near script for %r runs past its %s "
                                 "min; writing it at the length chosen",
                                 plan.query, plan.minutes)
                        cached = None
                    if cached:
                        key = near[0]
                        stats.match, stats.match_score = "near", near[1]
                        log.info("near cache hit %.3f for %r", near[1], plan.query)
            if not cached:
                key = own_key
            if cached:
                stats.cache = "hit"
                if plan.episode:
                    stats.episode_key = parse_episode_id(plan.episode)[0]
                else:
                    stats.episode_key = key
                stats.episode_sourced = self.cache.sourced_at(key) or 0.0
                live_captions.mark_cached(stats.caption_key)
                # Counted here, where an episode is about to be *played*, and
                # nowhere that merely looks: `get` also runs for the pacing
                # probe and for prefetch, which is why `hits` could never be
                # the number on an Explore card (§134).
                self._count_play(key)
                stats.thread = self.cache.thread(key)
                _kept_length(pace, self.cache, key, cached)
                said = _kept_close(pace, self.cache, key,
                                   _with_sections(self.cache, key, cached),
                                   self._audio_voice(), stats)
                # A replay knows its name before its first word, so the player
                # can show it from the first frame (§127).
                # Under the *listener's* key, which is the one their player
                # asks with - on a near hit `key` is the neighbour's.
                live_captions.publish_title(
                    stats.caption_key,
                    getattr(self.cache, "title", lambda _k: "")(key),
                    final=True)
                # If prefetch put this here, the guess came true. Counted at
                # the moment of the hit and with the key that actually hit,
                # because "how much to prefetch" cannot be answered by
                # anything except the hit rate - and a rate inferred from
                # anywhere but the serving path is a rate nobody should trust.
                stats.prefetched = prefetch.note_consumed(key)
                log.info("cache %s hit for %r (%s min)%s", stats.match, plan.query,
                         plan.minutes, " [warmed ahead of the tap]"
                         if stats.prefetched else "")
                # The audio, if it has been made before in this voice: read
                # from the database and the voice engine is never called. That
                # is the whole of §132 - a cached episode used to cost a GPU
                # round trip on every play.
                if self._keeps_audio():
                    # Off the loop (§237): with a bucket this can be a
                    # network read, and Opus is decoded as it plays.
                    stored = await asyncio.to_thread(
                        self.cache.get_audio, key, self._audio_voice(),
                        self.engine.sample_rate)
                    # `blob`, not `pcm`: `pcm` decodes the whole episode,
                    # on the loop, only to ask whether it is empty (§242).
                    if stored is not None and stored.blob:
                        self._note_tap("kept")
                        async for chunk in self._play_stored(stored, stats):
                            yield chunk
                        return
                    # Not kept yet - a script from before §132, another voice,
                    # or evicted. Synthesised once more, and kept this time.
                    stats.audio_key = key
                self._settle_voice(stats)
                self._note_tap("script")
                # Replaying the same sentences through the same controller
                # reproduces the episode - the same script, in the same order,
                # for zero API tokens. Not sample-identical under Phase 6: the
                # assembler batches partly on elapsed time, and a replay feeds
                # sentences instantly where the original was paced by a model,
                # so the chunk boundaries differ and with them the number of
                # inter-chunk gaps. Measured at 0.161s over three minutes.
                async for chunk in self._speak_pump(
                        self._pump_for(_replay(said), stats, pace), pace, stats):
                    yield chunk
                async for chunk in self._finish(pace, stats):
                    yield chunk
                return
        if plan.cached_only or plan.episode:
            # Nothing to replay, and generating is exactly what this request
            # promised not to do.
            if plan.episode:
                raise NotCached("That episode is no longer kept.")
            raise NotCached(
                "That episode is no longer in the cache. Explore only replays "
                "episodes other listeners have already generated."
            )

        stats.cache = "miss" if self.cache else "off"

        # Time-to-first-token is invisible from outside `stream_sentences`,
        # which yields whole sentences. Wrapping the client observes the first
        # delta and changes nothing about the request - the same wrapper Phase
        # 6 measured with. Guarded because a test generator has no client.
        client = getattr(self.generator, "client", None)
        if client is not None and not isinstance(client, TimedClient):
            self.generator.client = TimedClient(client, stats.marks)

        # A DailyFAM edition nobody wrote ahead: told what the earlier days'
        # editions were, as the background edition is, so a tap never gets
        # yesterday's lesson again. Local reads only; a no-op for anything
        # that is not a dated daily prompt.
        if self.cache:
            import daily_edition

            plan = await daily_edition.with_earlier_editions(plan, self.cache)

        self._settle_voice(stats)
        self._note_tap("written")
        # --- Generate ------------------------------------------------------
        # Nothing is spoken until the real script arrives. The opener that used
        # to cover this wait is gone: see PROBLEMS.md 55.
        notes = ScriptNotes()
        # §173: what the history will call this episode, once `prepare` has
        # stamped when its information was sourced.
        if key:
            stats.episode_key, stats.episode_notes = key, notes
        # So the generator can publish sources the moment retrieval produces
        # them, rather than leaving the panel waiting for the cache write at
        # the end of the episode. Same key as the captions beside them.
        notes.caption_key = key
        stats.register_notes = notes
        # The same clock for the steps in front of the writing call - brief,
        # live lookup, retrieval - which `claude_ttft` used to swallow whole.
        notes.marks = stats.marks
        # Pointed at the live accumulator *now*, not when generation finishes.
        # `Usage` is mutable and shared, so this makes `stats.usage` track the
        # episode as it goes - which is the difference between an episode that
        # dies after the search has already billed being recorded and being free.
        stats.usage = notes.usage
        # Which agents work on this episode (§350): Netenyahu, as code - no
        # model, no wait in front of the first word. With `AGENTS=0` it is
        # `netenyahu.OFF`, decided before anything is read, and nothing below
        # changes. A listener is waiting on every episode streamed here, so
        # it is the search surface; a private search or an attached file
        # gets no agent at all.
        notes.agents = netenyahu.for_episode(
            "search", private=self.origin == PRIVATE_ORIGIN,
            attached=bool(getattr(plan, "attachments", ())))

        # One call, one stream, and it does not start until the writer has
        # everything: the brief, the live state and the evidence are all
        # settled inside `stream_sentences`' own `prepare` step before the
        # first token. There used to be a second, tool-less call racing this
        # one to the first word - see PROBLEMS.md §108 for why the thing it
        # bought was not worth what it cost.
        stats.marks.mark("claude_start")
        body = self._pump_for(
            self.generator.stream_sentences(plan, notes), stats, pace)
        async for chunk in self._speak_pump(body, pace, stats):
            yield chunk

        stats.thread = notes.thread
        stats.threads = tuple(getattr(notes, "threads", ()) or ())
        stats.title = notes.title
        stats.summary = notes.summary
        # The writer's own name replaces the brief's provisional one, on the
        # live track as well as in the cache - an episode that is not cached
        # (a live game, ttl 0) would otherwise keep the guess for good.
        live_captions.publish_title(stats.caption_key, notes.title, final=True)
        # And the writer's category replaces the brief's, on the same terms:
        # the player's picture follows it (`/api/episode/card`).
        if getattr(notes, "category", ""):
            live_captions.publish_category(stats.caption_key, notes.category)

        # An advice request planned as facts (§425): did the script still
        # recommend? Counted for /api/health, never a block.
        from agents import contextualizer

        contextualizer.advice_audit(notes, stats.script)

        writes = bool(self.cache and self.cache_writes and shareable
                      and stats.script)
        # Short or without its close (§903): heard by this listener, never
        # kept - a game card's result would be everybody's for a week.
        if writes:
            import script_generator

            writes = not script_generator.not_kept(notes, plan.query, "tap")
        ttl = 0
        if writes:
            # How long this stays *current*, from what the episode was
            # actually built from - carried home on `notes` because the plan
            # this scope holds is the unprepared one. It is always written
            # now (§143): every episode is kept a week and stamped with when
            # it was sourced, and zero means only that no new request is ever
            # served it - a game in progress is replayable as what it was at
            # that moment and never handed to somebody asking about it now.
            ttl = ttl_for(plan.query, live_status=notes.live_status,
                          outcome_dependent=notes.outcome_dependent,
                          recency_days=notes.recency_days,
                          live_domain=getattr(notes, "live_domain", ""),
                          intent=getattr(notes, "intent", ""))
            # A game card's tap (§859): current for as long as the
            # scoreboard says that phase of the game lasts - a preview until
            # kick-off, the game as it stands for fifteen minutes, the result
            # for the ordinary ceiling - so the first listener's episode is
            # everyone's. Over EI's reading, which made a game update never
            # current and so wrote one per tap.
            game_window = None
            game_state = getattr(plan, "game_state", "")
            if game_state:
                from cache import game_ttl

                # The scoreboard called it over, but the script was built on
                # evidence of a game still under way (a provider a read
                # behind): it is the game as it stood, never a result kept
                # for a week.
                if (game_state == "final"
                        and (notes.live_status or "") == "in_progress"):
                    game_state = "live"
                game_window = game_ttl(game_state,
                                       getattr(plan, "game_starts_at", 0.0))
                if game_window is not None:
                    ttl = game_window
            # An older client's episode on the likeliest reading of a shared
            # name (§426): kept for its own replays, never current, so a
            # client that can ask is never served the guess under this key.
            if getattr(notes, "reading_assumed", ""):
                ttl = 0
        if writes and ttl <= 0 and settings.cache_life_seconds <= 0:
            # `CACHE_LIFE_SECONDS=0` is the pre-§143 cache: a never-current
            # episode is not written at all, and whatever the key held stays.
            log.info("not caching %r: never current, and nothing is kept "
                     "(CACHE_LIFE_SECONDS=0)", plan.query)
        elif writes:
            # The shareable half only: an attachment's title is the
            # listener's own document, and the script cache is shared and
            # feeds Explore. `Provenance.shareable` drops anything private.
            sources = ""
            if notes.provenance is not None:
                sources = notes.provenance.to_json()
            # The summary rides as a keyword and only when there is one,
            # so a cache written before it existed - and every test
            # double that stands in for one - is still called exactly as
            # it always was.
            extra = {"summary": stats.summary} if stats.summary else {}
            # The writer's `<<CATEGORY:>>` words (§189), on the same terms.
            if getattr(notes, "category", ""):
                extra["category"] = notes.category
            # Whether a play may keep this alive past its first lifetime
            # (§134): only an episode that makes no claim about a window of
            # time - no recency window, not a question about a result, not
            # a fixture that has yet to happen. "This week" must not be
            # replayed for a month. Passed only when true, so a cache
            # written before the keyword existed is called as it was.
            if (not notes.recency_days and not notes.outcome_dependent
                    and (notes.live_status or "") not in ("in_progress",
                                                          "scheduled")
                    # A game's preview or its state mid-game never outlives
                    # its phase by being played (§859); its result may.
                    and (game_window is None or game_state == "final")):
                extra["slide"] = True
            # When its information was sourced (§143), on the same terms -
            # always the stamp `stats.episode` already told the listener's
            # history (§173), so the id and the row agree.
            extra["sourced_at"] = stats.sourced_stamp
            # Where it was asked for, and the voice it was first spoken in
            # (§147), so Explore can hold searches only and every later play
            # of a browse episode is the same voice - and hits its kept audio.
            # A production voice only: a placeholder tone is not a voice.
            if self.origin:
                extra["origin"] = self.origin
            if getattr(self.engine, "keeps_audio", False):
                import voice_bank

                extra["voice"] = voice_bank.slug_of(self._audio_voice())
            # Nando's node, confirmed after the writer (§371), only when he
            # filed it - so a cache written before it existed is called as
            # it always was.
            from agents import categorizer

            node = categorizer.settle(notes, plan.query)
            if node:
                extra["category_node"] = node
            if stats.threads:
                extra["threads"] = stats.threads
            self.cache.put(key, stats.script, ttl, plan.query, stats.thread,
                           plan.minutes, bucket, sources, self.author,
                           stats.title, **extra)
            # The teams it means, with why (§1028).
            import team_resolver

            team_resolver.keep(self.cache, key, notes)
            # Stored without a way down: one small call fills it in, after
            # the store, never holding the stream's end (§807).
            import go_deeper

            go_deeper.fill_after_store(self.cache, key, stats.script, stats.thread,
                                       plan.query, plan.context, stats.title,
                                       summary=stats.summary or "")
            # What each categoriser said about it (§209), for the audit.
            import category_audit

            category_audit.note(plan.query, getattr(notes, "category", ""),
                                self.origin or "tap",
                                nando=getattr(notes, "category_settled", None), key=key)
            # Its articles, for the history archive (§308). Never awaited;
            # a private search is refused there.
            import history_archive

            history_archive.after_episode(notes, key, stats.sourced_stamp,
                                          self.origin)
            # And how well it was written (§309), kept beside it.
            import episode_quality

            episode_quality.note(key, stats.sourced_stamp, plan.query,
                                 plan.minutes, self.origin or "tap",
                                 stats.script, notes)
            stats.length = getattr(notes, "length", None) or None
            # The listen that wrote it is its first play (§134).
            self._count_play(key)
            # The audio goes beside it once the tail pad is out, and only
            # when the script itself was kept - audio with no script row
            # would be an episode nothing can find or expire.
            stats.audio_key = key
            log.info("cached %d sentences for %r (current for %ds, kept %ds)",
                     len(stats.script), plan.query, ttl,
                     settings.cache_life_seconds)

        async for chunk in self._finish(pace, stats):
            yield chunk

    async def _finish(
        self, pace: PaceController, stats: GenerationStats
    ) -> AsyncIterator[bytes]:
        """Close any residual gap with room tone.

        A second or two of quiet at the end reads as the episode finishing; a
        hard cut reads as a bug.

        Also where the live caption track is closed, because this is the one
        place both paths reach - a replay returns straight after it, and a
        generation ends with it. Before the empty-episode return below, so an
        episode that produced no speech is reported as finished rather than
        leaving a caption panel waiting for sentences that are not coming.
        """
        live_captions.close(stats.caption_key, owner=stats.caption_owner or None)
        # Never pad an episode that has no speech in it. Doing so manufactures
        # a few seconds of silence that looks like a valid episode to every
        # layer above, which is how an empty script reached listeners as
        # "it generated something but I hear nothing".
        if stats.sentences == 0:
            stats.audio_seconds = pace.elapsed
            return
        # With seams made on purpose (§976) the gap after the last clip is
        # part of the silence that ends the episode, not added to it.
        already = seams.PAD_SECONDS + self._gaps()[0] if self._seams_on() else 0.0
        shortfall = min(pace.remaining_seconds, MAX_TAIL_SILENCE - already)
        if shortfall > 0.05:
            pad = silence(shortfall, self.engine.sample_rate)
            pace.observe(len(pad), 0)
            yield pad
        stats.audio_seconds = pace.elapsed
        _log_length(stats)

    async def stream_wav(
        self, plan: EpisodePlan, stats: Optional[GenerationStats] = None
    ) -> AsyncIterator[bytes]:
        """Same stream, prefixed with a live WAV header for <audio> playback."""
        yield streaming_wav_header(sample_rate=self.engine.sample_rate)
        async for chunk in self.stream_pcm(plan, stats):
            yield chunk
