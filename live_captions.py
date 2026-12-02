"""The sentences being spoken right now, while they are being spoken.

`/api/transcript` reads the script cache, and the cache is written **once, at
the end**, when the whole episode is finished. That is the right place for a
replay to read from and the wrong place for a first listen to read from: a
listener who turns captions on during a fresh episode is asking what is being
said *now*, and the answer does not exist under that key until after the last
word has been spoken.

The interface papered over the gap by polling six times over twelve seconds and
then giving up. Twelve seconds is roughly how long a two-minute episode's
script takes to write and nothing like how long a researched ten-minute one
takes, so the panel settled on "no transcript for this one" - a sentence about
attachments - for every long episode anybody read along with. The bug was not
the poll count. Polling a place the answer is not yet in cannot be fixed by
polling it more.

So this is the other half, and it is deliberately tiny:

    speaking a sentence  ->  publish(key, sentence)   <- this module
    /api/transcript      ->  read(key) or the cache

**The sources panel had the same shape of bug and gets the same answer.** An
episode's provenance is known when retrieval returns, which on the research
path is *before the first sentence* - and it was stored only in the cache, so
"where is this coming from?" could not be answered until the episode had
finished. `publish_sources` / `read_sources` are the same two functions for the
same fact under the same key, which is why they live here rather than in a
registry of their own: two tables keyed identically and closed at the same two
moments are one idea maintained twice, and the copy is the one that stops
being closed.

**It never generates, and it cannot.** It holds text that has already been
paid for, on its way to the voice, and the one thing it does is let somebody
read it a few seconds before the cache does. The rule `script_for` is written
under is unchanged: a caption track that could trigger a write would be a
second full Claude call for every episode somebody chose to read along with.

## Why in-process, with no store behind it

A live track describes a generation happening *in this worker*, now. It is
worthless to another process - by the time a second worker could read it the
episode is finished and in the cache, which is the thing to read instead. So
there is no database, no serialisation and nothing to keep in step, and a
deployment that adds a second worker loses nothing: a listener whose caption
poll lands on the wrong worker sees "catching up with the script" until the
cache fills, which is exactly what they saw before this existed.

## What it is bounded by

Tracks are dropped oldest-first past `MAX_TRACKS`, and a finished one is
dropped after `KEEP_SECONDS`. Both are generous, because the thing being held
is characters: a three-minute episode is about 2,700 of them, so the whole
table at its ceiling is well under a megabyte. The bound exists so that a long
running server cannot accumulate one entry per episode ever generated, not
because the memory is close to mattering - the same reasoning `ScriptBuffer`
is sized by.

## The one thing to be careful about

The key is the **cache key**, so a live track and a cached script are the same
episode by construction and a caption panel cannot show one listener's episode
to another. An episode with no key - an attachment, which is deliberately
uncacheable - gets no live track either, which keeps "an attachment episode
has no captions" true rather than making it a special case here.
"""
from __future__ import annotations

import threading
import time
from typing import Iterable, Optional

#: How many episodes' sentences to hold at once. Generous: each is kilobytes.
MAX_TRACKS = 64

#: How long a finished track stays readable after its last sentence. Long
#: enough that a listener who turns captions on near the end of an episode
#: still finds it, short enough that nothing accumulates. The cache has it
#: after this anyway, so expiry costs a listener nothing.
KEEP_SECONDS = 900.0


class _Track:
    __slots__ = ("sentences", "starts", "sources", "title", "title_final",
                 "category", "done", "touched", "marks", "cached", "readings",
                 "likeliest", "subject", "owner")

    def __init__(self) -> None:
        #: Which opening of this key the track belongs to (`open_track`'s
        #: number). A speaker holding an older number is a stream that was
        #: replaced - a player that reconnected (§685) asks the same episode
        #: again while the first stream may still be voicing - and its
        #: sentences are not this track's (12.1.26 packet: "Captions
        #: appeared double").
        self.owner = 0
        self.sentences: list[str] = []
        #: Where each sentence starts in the audio, in seconds from the first
        #: sample, parallel to `sentences` (§127). Measured on the speaking
        #: path from the audio actually produced, so captions follow the voice
        #: instead of a character-count estimate against the *planned* length -
        #: which ran about a sentence behind whenever an episode came in under
        #: its ceiling, and it usually does.
        self.starts: list[float] = []
        #: What this episode is called, as soon as anything knows. The brief's
        #: title first, before the first word; the writer's own `<<TITLE:>>`
        #: replaces it when the script finishes, and `title_final` says which.
        self.title: str = ""
        self.title_final: bool = False
        #: What kind of thing the episode is about, in the brief's words
        #: (`Brief.category`), before the first word: the player's picture
        #: is chosen from it until the writer's own category is cached.
        self.category: str = ""
        #: Who or what the episode is about, as its brief resolved it
        #: (`Brief.subject`, §696): what "Follow this?" offers after a search.
        self.subject: str = ""
        #: Provenance JSON for this episode, as soon as it is known.
        #:
        #: Here rather than in a module of its own because it is the same fact
        #: about the same thing: what this in-flight episode, under this key,
        #: knows about itself before the cache does. Two registries keyed the
        #: same way, opened and closed at the same two moments, would be one
        #: idea maintained twice - and the second copy is the one that stops
        #: being closed.
        #:
        #: It matters most on the retrieval path, where the evidence packet is
        #: built *before the first sentence*. Stored only in the cache, that
        #: was a panel which could not appear until the episode had finished -
        #: forty seconds after the question it answers ("where is this coming
        #: from?") stopped being interesting.
        self.sources: str = ""
        #: The episode's `EpisodeMarks`, so the loading screen can check off
        #: each step as it really finishes (`read_progress`). Held by
        #: reference and only ever read: the marks are the pipeline's clock,
        #: and a checklist that kept its own would be a second, guessed one.
        self.marks = None
        #: True when this episode was replayed from the cache - nothing is
        #: being written, so there are no steps to walk through.
        self.cached = False
        #: The readings of a name that means two things, when the episode
        #: stopped to ask which one the listener means (§426), and C3P0's
        #: likeliest. Empty for every episode that was not stopped.
        self.readings: tuple = ()
        self.likeliest: str = ""
        self.done = False
        self.touched = time.time()


#: key -> _Track. Guarded by `_LOCK`: sentences are published from whichever
#: task is speaking and read from a request handler, which on this server are
#: the same event loop but not the same call stack, and a plain dict mutated
#: while another coroutine iterates it is a bug waiting for a slow day.
_TRACKS: dict = {}
_LOCK = threading.Lock()
#: The last number `open_track` handed out.
_OPENED = [0]


def open_track(key: str) -> int:
    """Start (or restart) the live track for one episode, and say which
    opening it is: the number the speaker passes back as `owner`.

    Restarting matters: the same key is generated again when its cache entry
    expires, and a second generation must not append to the first one's
    sentences - that would show a listener the episode twice, once stale.
    The same holds for a stream that is still running when its key is opened
    again (a reconnect): its later sentences are dropped by `owner`.
    """
    if not key:
        return 0
    with _LOCK:
        _OPENED[0] += 1
        number = _OPENED[0]
        # A title published before the track was opened - the brief can land
        # first on a warmed path - belongs to this episode and is kept.
        old = _TRACKS.get(key)
        track = _TRACKS[key] = _Track()
        if old is not None and old.title and not old.done:
            track.title, track.title_final = old.title, old.title_final
        if old is not None and old.category and not old.done:
            track.category = old.category
        if old is not None and old.subject and not old.done:
            track.subject = old.subject
        track.owner = number
        _evict()
    return number


def publish(key: str, sentences: Iterable[str],
            starts: Optional[Iterable[float]] = None,
            owner: Optional[int] = None) -> None:
    """Add sentences that have just been handed to the voice.

    `starts` is where each one begins in the audio, in seconds, when the
    speaking path knows it - which it always does, because it is the thing
    producing the audio. A caller that passes none leaves the track without
    timings and the interface falls back to estimating, which is what it did
    before timings existed.

    `owner` is the number `open_track` gave the speaker: a speaker whose
    track has since been opened again is not this track's and adds nothing
    (12.1.26 packet: "Captions appeared double"). None, from a caller that
    opened nothing, adds as before.

    Called from the speaking path, so it must never raise and never block for
    long: an exception here would take down an episode to fix a caption.
    """
    if not key:
        return
    raw = [str(x).strip() for x in sentences]
    marks = list(starts) if starts is not None else []
    lines, times = [], []
    for i, line in enumerate(raw):
        if not line:
            continue
        lines.append(line)
        if len(marks) == len(raw):
            times.append(round(float(marks[i]), 3))
    if not lines:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is not None and owner and track.owner and track.owner != owner:
            return
        if track is None:
            track = _TRACKS[key] = _Track()
            track.owner = owner or 0
            _evict()
        # Timings are all-or-nothing per track: one sentence without a start
        # would shift every later index, and a caption a sentence off is the
        # bug this exists to fix.
        if times and len(track.starts) == len(track.sentences):
            track.starts.extend(times)
        else:
            track.starts = []
        track.sentences.extend(lines)
        track.touched = time.time()


def publish_title(key: str, title: str, final: bool = False) -> None:
    """Record what this episode is called, while it is still being made.

    The brief publishes a provisional one before the first word; the finished
    script publishes the writer's own with `final=True`. A provisional title
    never replaces a final one - a slow brief landing after a replay must not
    rename an episode back to a guess.
    """
    if not key or not str(title or "").strip():
        return
    with _LOCK:
        track = _TRACKS.get(key)
        # Never creates one. Only the speaking path opens a track, and only
        # the speaking path closes it - a track made here would never be
        # marked done, would never expire, and would hide the cached
        # transcript behind an empty live one.
        if track is None:
            return
        if track.title_final and not final:
            return
        track.title = str(title).strip()
        track.title_final = bool(final)
        track.touched = time.time()


def publish_readings(key: str, readings, likeliest: str = "") -> None:
    """Record that this episode stopped to ask which reading of a name the
    listener means (§426), for `/api/progress`. Never opens a track and
    never raises."""
    clean = tuple(" ".join(str(r).split())[:200] for r in readings or () if str(r).strip())
    if not key or len(clean) < 2:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is None:
            return
        track.readings = clean[:4]
        track.likeliest = " ".join(str(likeliest or "").split())[:200]
        track.touched = time.time()


def publish_category(key: str, words: str) -> None:
    """Record what kind of thing this episode is about, from its brief.

    Like a provisional title: never opens a track, and is only a guess the
    written episode's own category overrides (`app._episode_category` is
    asked first). Never raises."""
    words = " ".join(str(words or "").split())[:80]
    if not key or not words:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is None:
            return
        track.category = words
        track.touched = time.time()


def publish_subject(key: str, subject: str) -> None:
    """Record who or what this episode is about, from its brief (§696).
    Never opens a track; never raises."""
    subject = " ".join(str(subject or "").split())[:80]
    if not key or not subject:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is None:
            return
        track.subject = subject
        track.touched = time.time()


def read_subject(key: str) -> str:
    """The brief's subject for an episode in flight, or ""."""
    if not key:
        return ""
    with _LOCK:
        _expire()
        track = _TRACKS.get(key)
        return track.subject if track is not None else ""


def read_category(key: str) -> str:
    """The brief's category words for an episode in flight, or ""."""
    if not key:
        return ""
    with _LOCK:
        _expire()
        track = _TRACKS.get(key)
        return track.category if track is not None else ""


def read_title(key: str) -> tuple[str, bool]:
    """`(title, final)` for an episode in flight, or `("", False)`."""
    if not key:
        return "", False
    with _LOCK:
        _expire()
        track = _TRACKS.get(key)
        if track is None:
            return "", False
        return track.title, track.title_final


def read_starts(key: str) -> list:
    """Where each live sentence starts, in seconds - or [] when unknown."""
    if not key:
        return []
    with _LOCK:
        track = _TRACKS.get(key)
        if track is None or len(track.starts) != len(track.sentences):
            return []
        return list(track.starts)


def close(key: str, owner: Optional[int] = None) -> None:
    """Mark an episode finished, so the client can stop asking.

    Without this the interface cannot tell "still being written" from "that is
    the whole thing", and the only honest rendering of the difference is the
    one the panel already draws - so it has to be told. A replaced speaker
    (`owner`, as `publish`) closes nothing: the track is the new stream's.
    """
    if not key:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is not None and owner and track.owner and track.owner != owner:
            return
        if track is not None:
            track.done = True
            track.touched = time.time()


def read(key: str) -> Optional[tuple[list, bool]]:
    """`(sentences, done)` for a live episode, or None if there is no track.

    None rather than `([], False)`: "nothing is being spoken under this key"
    and "an episode is under way and has said nothing yet" are different, and
    the caller falls back to the cache for only one of them.
    """
    if not key:
        return None
    with _LOCK:
        _expire()
        track = _TRACKS.get(key)
        if track is None:
            return None
        return list(track.sentences), track.done


def forget(key: str) -> None:
    """Drop one track. Used by tests and by nothing else."""
    with _LOCK:
        _TRACKS.pop(key, None)


def reset() -> None:
    """Empty the table. Tests only - there is no runtime reason to."""
    with _LOCK:
        _TRACKS.clear()


def _expire(now: float = 0.0) -> None:
    """Drop finished tracks that nobody came back for. Caller holds the lock."""
    now = now or time.time()
    for key in [k for k, t in _TRACKS.items()
                if t.done and now - t.touched > KEEP_SECONDS]:
        _TRACKS.pop(key, None)


def _evict() -> None:
    """Hold the table to `MAX_TRACKS`, oldest touch first. Caller holds the lock."""
    if len(_TRACKS) <= MAX_TRACKS:
        return
    for key, _t in sorted(_TRACKS.items(), key=lambda kv: kv[1].touched)[
            : len(_TRACKS) - MAX_TRACKS]:
        _TRACKS.pop(key, None)


def publish_sources(key: str, raw: str) -> None:
    """Record this episode's provenance while it is still being spoken.

    `raw` is `Provenance.to_json()` - already the shareable half, because that
    is what `to_json` returns and what the cache stores. Passing the object
    would make this module import `provenance`, and it has no business knowing
    what a source is: it holds a string under a key until the cache has one.
    """
    if not key or not raw:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is None:
            track = _TRACKS[key] = _Track()
            _evict()
        track.sources = raw
        track.touched = time.time()


def is_writing(key: str) -> bool:
    """Whether an episode is being written under `key` in this worker now:
    a track that is neither a replay nor done (§288). While it is, the
    cache under the same key may still hold the episode it replaces, so
    nothing about this one is read from there."""
    if not key:
        return False
    with _LOCK:
        _expire()
        track = _TRACKS.get(key)
        return track is not None and not track.cached and not track.done


def read_sources(key: str) -> str:
    """Provenance JSON for an episode in flight, or "" if there is none yet.

    "" rather than None: unlike the sentences, the caller's fallback is the
    same either way - read the cache - so there is no distinction to carry.
    """
    if not key:
        return ""
    with _LOCK:
        _expire()
        track = _TRACKS.get(key)
        return track.sources if track is not None else ""


#: The loading screen's checklist, in the order a listener waits through it,
#: each named by the `EpisodeMarks` event that finishes it. Four, not five:
#: the fifth - the audio starting - is only known where it is heard.
#:
#: "verified" is the writer's first token, which is the end of its hidden
#: planning over the brief and the evidence; "written" is its first whole
#: sentence, handed to the voice. The script goes on being written while the
#: episode plays - that is the streaming design - so the end of the *whole*
#: script is never in front of the first word, and waiting for it would put
#: the entire writing time there. These are the two moments inside the wait
#: that actually happen, in the order they happen.
#:
#: "contextualized" is the brief's understanding half answering (§288), not
#: the whole brief: the search half and the plan of the piece run beside it
#: and the slowest of the three held the first check for five to seven
#: seconds on Haiku, long enough for the screen to look frozen.
PROGRESS_STEPS = (
    ("contextualized", "brief_understood"),
    ("retrieved", "evidence_ready"),
    ("verified", "claude_first_token"),
    ("written", "first_sentence"),
)


def attach_marks(key: str, marks) -> None:
    """Let the loading screen read this episode's clock while it is made."""
    if not key or marks is None:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is not None:
            track.marks = marks
            track.touched = time.time()


def mark_cached(key: str) -> None:
    """Say this episode is a replay, so the checklist has nothing to walk."""
    if not key:
        return
    with _LOCK:
        track = _TRACKS.get(key)
        if track is not None:
            track.cached = True
            track.touched = time.time()


def read_progress(key: str) -> dict:
    """Which of the loading screen's steps have finished, for one episode.

    `known` is False when no episode is being made under this key in this
    worker - an attachment, a poll that reached another worker, or a request
    that has not opened its track yet. The interface then walks the steps
    when the audio arrives, which is honest in the other direction: audio
    existing means every step before it has happened.

    A step is done when its own mark or any later one exists, so the list
    can only ever fill from the top.
    """
    steps = {name: False for name, _ in PROGRESS_STEPS}
    if not key:
        return {"known": False, "cached": False, "steps": steps}
    with _LOCK:
        track = _TRACKS.get(key)
        if track is None:
            return {"known": False, "cached": False, "steps": steps}
        cached = track.cached
        has_marks = track.marks is not None
        events = dict(getattr(track.marks, "events", None) or {})
        readings, likeliest = track.readings, track.likeliest
    if readings:
        # Stopped to ask (§426): the brief is done and nothing after it ran.
        # The two fields only on an episode that asked, so every other answer
        # is the shape it always was.
        steps = {name: name == PROGRESS_STEPS[0][0] for name in steps}
        return {"known": True, "cached": False, "steps": steps,
                "readings": list(readings), "likeliest": likeliest}
    if cached:
        return {"known": True, "cached": True,
                "steps": {name: True for name in steps}}
    reached = False
    for name, mark in reversed(PROGRESS_STEPS):
        reached = reached or mark in events
        steps[name] = reached
    return {"known": has_marks, "cached": False, "steps": steps}
