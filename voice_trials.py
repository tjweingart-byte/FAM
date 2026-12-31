"""/admin/voices: recordings of other services' voices beside FAM's own (§997).

The owner, 24 December 2026: "I need a place in the admin page where I can hear
the Fish and Mistral trials and properly compare them against the chatterbox
voice we have now".

**The server never asks another voice** ([op-voice], §986). Their recordings are
made elsewhere (`tools/bakeoff/trials.py`), and an admin brings them here as one
file. FAM's own readings are made here, on request, down the path an episode
written ahead takes, waiting for the voice machine to be free so no listener is
held up. No listener ever hears either.

Alike in everything but the voice: the same words, FAM's finish (§983), FAM's
Opus, then one MP3 so any browser plays it. Everything is in the bucket kept
audio uses, under `voice-trials/`, which no rule there deletes:

    set.json      the stories, the voices, and which clip is whose
    fam.json      FAM's own readings
    votes.json    what was picked with the names hidden
    clips/        the MP3s, each named by its bytes
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import re
import threading
import time
import zipfile
from typing import Optional

log = logging.getLogger(__name__)

PREFIX = "voice-trials/"
FORMAT = 1
RATE = 24000
MAX_FILE = 90_000_000
MAX_CLIP = 8_000_000
MAX_PAGE = 2_000_000          # set.json: words and starts, no sound
VOTES_KEPT = 5000
FAM = "fam"

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
_CLIP = re.compile(r"^[0-9a-f]{64}\.mp3$")
_LOCK = threading.RLock()
#: What is being read or waiting: {(voice, story): "waiting" | "reading" | why not}.
_WORK: dict = {}
_TASKS: set = set()


class TrialsError(ValueError):
    """Said to the admin as it stands."""


# -- the sound -----------------------------------------------------------------

def mp3(pcm: bytes, rate: int) -> bytes:
    """What a listener gets of it, as a file every browser plays: through
    FAM's own Opus, then MP3."""
    import av
    import numpy as np

    import audio_codec

    pcm = audio_codec.as_heard(pcm[: len(pcm) // 2 * 2], rate)
    out = io.BytesIO()
    with av.open(out, mode="w", format="mp3", options={"id3v2_version": "0"}) as box:
        stream = box.add_stream("libmp3lame", rate=rate)
        stream.bit_rate, stream.layout = 48000, "mono"
        frame = av.AudioFrame.from_ndarray(np.frombuffer(pcm, "<i2")[None, :], format="s16",
                                           layout="mono")
        frame.sample_rate = rate
        frame.pts = 0
        resampler = av.AudioResampler(format=stream.codec_context.format.name, layout="mono",
                                      rate=rate, frame_size=stream.codec_context.frame_size or 576)
        for part in [*resampler.resample(frame), *resampler.resample(None)]:
            box.mux(stream.encode(part))
        box.mux(stream.encode(None))
    return out.getvalue()


# -- the bucket ----------------------------------------------------------------

def _store():
    import audio_store

    store = audio_store.get_store()
    if store is None:
        raise TrialsError("There is no audio bucket on this server, so there is nowhere "
                          "to keep recordings.")
    return store


def _read(name: str, empty):
    data = _store().get(PREFIX + name)
    return json.loads(data) if data else empty


def _write(name: str, value) -> None:
    _store().put(PREFIX + name, json.dumps(value).encode(), content_type="application/json")


def _keep_clip(data: bytes) -> str:
    name = hashlib.sha256(data).hexdigest() + ".mp3"
    _store().put(PREFIX + "clips/" + name, data, content_type="audio/mpeg")
    return name


def clip(name: str) -> tuple:
    """`(link, bytes)`, one of them None: a signed link good for an hour where
    the bucket can sign one."""
    if not _CLIP.match(name):
        return None, None
    store = _store()
    link = store.link(PREFIX + "clips/" + name, 3600)
    if link and link.startswith("https://"):
        return link, None
    return None, store.get(PREFIX + "clips/" + name)


# -- bringing the recordings in ------------------------------------------------

def _checked(page: dict) -> dict:
    """The file's own list, rebuilt from the parts this page reads."""
    def text(v, most: int) -> str:
        return " ".join(str(v or "").split())[:most]

    if page.get("format") != FORMAT:
        raise TrialsError("This file was made for another version of this page.")
    stories, voices, clips = [], [], {}
    for s in list(page["stories"])[:40]:
        sections = [[text(x, 1200) for x in part] for part in s["sections"]]
        if not _ID.match(s["id"]) or not any(sections):
            raise TrialsError("A story in this file cannot be read.")
        stories.append({"id": s["id"], "title": text(s["title"], 120), "sections": sections})
    counts = {s["id"]: sum(map(len, s["sections"])) for s in stories}
    for v in list(page["voices"])[:120]:
        if not _ID.match(v["id"]) or v["id"].startswith(FAM + ":"):
            raise TrialsError("A voice in this file cannot be read.")
        voices.append({"id": v["id"], **{k: text(v.get(k), 200) for k in ("service", "name", "about")}})
        clips[v["id"]] = {}
        for story, c in (page["clips"].get(v["id"]) or {}).items():
            starts = [round(float(x), 2) for x in c.get("starts") or []]
            if story not in counts or not re.match(r"^[\w-]+\.mp3$", c["file"]):
                raise TrialsError("A recording in this file belongs to no story.")
            clips[v["id"]][story] = {
                "file": c["file"], "seconds": round(float(c["seconds"]), 1),
                "words": int(c.get("words") or 0), "missed": text(c.get("missed"), 200),
                "starts": starts if len(starts) == counts[story] else []}
    if not stories or not any(clips.values()):
        raise TrialsError("There are no recordings in this file.")
    services = [{k: text(s.get(k), 400) for k in ("name", "model", "price", "note")}
                for s in list(page.get("services") or [])[:10]]
    return {"stories": stories, "voices": voices, "clips": clips, "services": services}


def bring(path) -> dict:
    """Take in one file from `tools/bakeoff/trials.py --pack`. It replaces the
    recordings here; FAM's readings and the picks stay."""
    try:
        box = zipfile.ZipFile(path)
        inside = {i.filename: i for i in box.infolist()}
        if inside["trials.json"].file_size > MAX_PAGE:
            raise TrialsError("The list in this file is too long.")
        page = _checked(json.loads(box.read("trials.json")))
        wanted = [c for of in page["clips"].values() for c in of.values()]
        for c in wanted:
            if inside["clips/" + c["file"]].file_size > MAX_CLIP:
                raise TrialsError("A recording in this file is too long.")
    except TrialsError:
        raise
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise TrialsError("That is not a voice recordings file.") from exc
    with _LOCK:
        before = _read("set.json", {})
        # One at a time: the file is never whole in memory.
        for c in wanted:
            c["file"] = _keep_clip(box.read("clips/" + c["file"]))
        _write("set.json", {**page, "at": time.time()})
        _forget(before.get("clips") or {}, page["clips"], _read("fam.json", {}))
    return {"recordings": len(wanted), "voices": len(page["voices"])}


def _forget(before: dict, *kept: dict) -> None:
    """Delete the clips of `before` that nothing in `kept` names."""
    def files(of: dict) -> set:
        return {c["file"] for by in of.values() for c in by.values()}

    for name in files(before) - set().union(*map(files, kept)):
        _store().delete(PREFIX + "clips/" + name)


# -- FAM's own voice -----------------------------------------------------------

def _words_of(story: dict) -> str:
    return hashlib.sha256(json.dumps(story["sections"]).encode()).hexdigest()[:16]


def made_with(voice: str) -> str:
    """Today's recording and settings for this voice, as one short mark: a
    reading with another mark is not how FAM sounds now."""
    import episode_length
    import voice_bank
    from config import settings
    from tts import CHATTERBOX_GENERATION

    found = next((v for v in voice_bank.own_catalogue() if v.slug == voice), None)
    how = {k: v for k, v in vars(settings).items() if k.startswith((
        "voice_seams", "voice_finish", "voice_chunking", "voice_gate", "voice_seed", "voice_register",
        "seam_", "finish_", "section_gap", "speakable_text", "pace_level", "audio_opus"))}
    return hashlib.sha256(json.dumps([getattr(found, "sha256", ""), episode_length.voice_speed(voice),
                                      CHATTERBOX_GENERATION, how],
                                     sort_keys=True, default=str).encode()).hexdigest()[:12]


async def speak(sections: list, voice: str, *, ahead: bool, engine=None, name: str = "",
                heard=None):
    """`(pcm, rate, stats)`: a script in one of FAM's voices, down the path an
    episode takes. `sections` are lists of sentences. `ahead` is an episode
    voiced before anyone asked: it waits until no listener is. `heard` is told
    each piece as it comes. Nothing is cached, counted or kept."""
    import tts
    import voice_ahead
    from audio_utils import PaceController
    from pipeline import GenerationStats, PodcastPipeline, _replay
    from script_generator import SectionStart

    given, engine = engine, engine or tts.own_engine(voice)
    if given is None and engine.name not in ("chatterbox", "remote"):
        raise TrialsError("FAM's voice does not speak on this server.")
    sentences = [SectionStart(s) if n and not i else s
                 for n, part in enumerate(sections) for i, s in enumerate(part)]
    line = PodcastPipeline(generator=object(), engine=engine, cache=None, voice=voice,
                           cache_writes=False)
    # Room for every word: the clock never cuts a finished script.
    words = sum(len(s.split()) for s in sentences)
    pace = PaceController(target_seconds=words + 60.0, total_words=words,
                          sample_rate=engine.sample_rate)
    stats = GenerationStats(ahead=ahead, query=name)
    stats.engine, stats.voice, stats.sample_rate = engine.name, voice, engine.sample_rate
    if ahead:
        line.ahead = True
        line._ahead_wait = lambda: voice_ahead.wait_for_the_active_worker(engine)
    pcm = bytearray()
    async for chunk in line._speak_pump(
            line._pump_for(_replay(sentences), stats, pace), pace, stats):
        pcm.extend(chunk)
        if heard:
            heard(len(pcm))
    if getattr(engine, "voice_unconfirmed", False):
        raise TrialsError(f"the voice machine did not confirm it spoke as {voice}")
    if not pcm:
        raise TrialsError("no audio came back")
    return bytes(pcm), engine.sample_rate, stats


def _kept_reading(voice: str, story: dict, pcm: bytes, rate: int, stats, mark: str) -> None:
    sentences = [s for part in story["sections"] for s in part]
    starts = [round(float(x), 2) for x in stats.starts]
    file = _keep_clip(mp3(pcm, rate))
    with _LOCK:
        fam = _read("fam.json", {})
        before = {voice: {story["id"]: fam.get(voice, {}).get(story["id"])}} \
            if fam.get(voice, {}).get(story["id"]) else {}
        fam.setdefault(voice, {})[story["id"]] = {
            "file": file, "seconds": round(len(pcm) / 2 / rate, 1), "at": time.time(),
            "words": sum(len(s.split()) for s in sentences), "of": _words_of(story), "with": mark,
            "starts": starts if len(starts) == len(sentences) else []}
        _write("fam.json", fam)
        _forget(before, fam, _read("set.json", {}).get("clips") or {})


async def _read_all(voice: str, stories: list) -> None:
    for story in stories:
        key = (voice, story["id"])
        _WORK[key] = "reading"
        try:
            mark = made_with(voice)
            pcm, rate, stats = await speak(story["sections"], voice, ahead=True,
                                           name=f"trial {story['id']}")
            await asyncio.to_thread(_kept_reading, voice, story, pcm, rate, stats, mark)
            _WORK.pop(key, None)
        except Exception as exc:  # noqa: BLE001 - said on the page
            log.exception("voice trials: %s could not read %s", voice, story["id"])
            _WORK[key] = f"Could not be read: {exc}"[:200]


def to_read(voice: str, wanted: list) -> list:
    """The stories asked for, or a `TrialsError`."""
    import voice_bank

    if voice not in {v.slug for v in voice_bank.own_catalogue()}:
        raise TrialsError("That voice is not in the voice bank.")
    stories = {s["id"]: s for s in _read("set.json", {}).get("stories") or []}
    if not set(wanted) <= set(stories):
        raise TrialsError("There is no such story here.")
    return [stories[i] for i in dict.fromkeys(wanted)]


def read_in(voice: str, stories: list) -> int:
    """Start FAM's voice on these, one after another. How many it began."""
    todo = [s for s in stories if _WORK.get((voice, s["id"])) not in ("waiting", "reading")]
    for s in todo:
        _WORK[(voice, s["id"])] = "waiting"
    if todo:
        task = asyncio.get_running_loop().create_task(_read_all(voice, todo))
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)
    return len(todo)


# -- picking with the names hidden ----------------------------------------------

def vote(story: str, heard: list, picked: str) -> None:
    page = overview()
    here = {v["id"] for v in page["voices"] if story in v["clips"]}
    if not 2 <= len(set(heard)) <= 6 or not set(heard) <= here or (picked and picked not in heard):
        raise TrialsError("Those recordings are not on this page any more.")
    with _LOCK:
        votes = _read("votes.json", [])
        votes.append({"at": time.time(), "story": story, "heard": list(dict.fromkeys(heard)),
                      "picked": picked})
        _write("votes.json", votes[-VOTES_KEPT:])


def tally(votes: list) -> dict:
    out: dict = {}
    for v in votes:
        for voice in v["heard"]:
            row = out.setdefault(voice, {"heard": 0, "picked": 0})
            row["heard"] += 1
            row["picked"] += voice == v["picked"]
    return out


def overview() -> dict:
    """Everything the page draws."""
    import voice_bank

    with _LOCK:
        page, fam, votes = _read("set.json", {}), _read("fam.json", {}), _read("votes.json", [])
    stories = page.get("stories") or []
    now = {s["id"]: _words_of(s) for s in stories}
    house, ours = voice_bank.own_house_slug(), []
    for v in voice_bank.own_catalogue():
        mark = made_with(v.slug)
        ours.append({
            "id": f"{FAM}:{v.slug}", "service": "FAM", "name": v.label, "about": "", "house": v.slug == house,
            "work": {story: said for (slug, story), said in _WORK.items() if slug == v.slug},
            "clips": {i: {**{k: c[k] for k in ("file", "seconds", "words", "starts", "at")},
                          "old": c["with"] != mark}
                      for i, c in (fam.get(v.slug) or {}).items() if now.get(i) == c["of"]}})
    ours.sort(key=lambda v: not v["house"])
    return {"at": page.get("at"), "stories": stories, "services": page.get("services") or [],
            "voices": ours + [{**v, "clips": page["clips"].get(v["id"], {})}
                              for v in page.get("voices") or []],
            "tally": tally(votes), "rounds": len(votes)}
