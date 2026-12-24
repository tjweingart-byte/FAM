"""§976, Packet 3: the joins between takes are the ones asked for."""
from __future__ import annotations

import asyncio
import dataclasses
import json

import numpy as np
import pytest

import cache as cache_mod
import expression_trial
import pipeline as P
import seams
from audio_utils import PaceController
from pipeline import GenerationStats
from script_generator import SectionStart, starts_section

RATE = 24000


def clip(lead: float, seconds: float, trail: float, loud: float = .3, hz: float = 200.0) -> bytes:
    t = np.arange(int(seconds * RATE)) / RATE
    speech = loud * np.sin(2 * np.pi * hz * t) * (1 + .3 * np.sin(2 * np.pi * 4 * t)) / 1.3
    room = np.random.default_rng(1).normal(0, 1e-4, int((lead + trail + seconds) * RATE))
    x = room.astype(np.float32)
    x[int(lead * RATE): int(lead * RATE) + len(speech)] += speech
    return (x * 32767).astype("<i2").tobytes()


def samples(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, "<i2").astype(np.float32) / 32768


# --- one clip ----------------------------------------------------------------

@pytest.mark.parametrize("lead,trail", [(0, 0), (.05, .4), (.6, .02), (.3, 1.5)])
def test_a_clip_is_trimmed_to_its_speech(lead, trail):
    out = seams.Seams().tidy(clip(lead, 1.0, trail), RATE)
    assert len(out) / 2 / RATE == pytest.approx(1.0 + 2 * seams.PAD_SECONDS, abs=.025)


def test_the_ends_never_step():
    """A clip that starts and stops in the middle of a wave would click."""
    out = samples(seams.Seams().tidy(clip(0, .7, 0, hz=333), RATE))
    assert out[0] == 0 == out[-1]
    assert np.abs(out[:20]).max() < .05 and np.abs(out[-20:]).max() < .05


def test_clips_come_out_equally_loud_and_never_clip():
    episode = seams.Seams()
    levels = []
    for loud in (.4, .25, .6, .75):
        pcm = clip(.1, 1.2, .1, loud)
        out = samples(episode.tidy(pcm, RATE))
        levels.append(seams.level(out, RATE))
        assert np.abs(out).max() <= 1.0
    assert max(levels) - min(levels) < .5


def test_a_quiet_clip_with_one_tall_peak_is_still_brought_up():
    """Chatterbox's clips nearly all touch full scale, so a rule of "no louder
    than the peak allows" left them 2 dB apart (measured on real takes)."""
    x = samples(clip(0, 2.0, 0, .3)).copy()
    x[24000:24010] = .99
    held = seams.held(x * 1.5, RATE)
    assert np.abs(held).max() <= seams.CEILING + 1e-4
    far = np.r_[0:23000, 25000:48000]
    assert np.allclose(held[far], (x * 1.5)[far])


def test_a_clip_is_never_moved_far_and_silence_never_raised():
    episode = seams.Seams()
    episode.tidy(clip(0, 1, 0, .5), RATE)
    faint = seams.level(samples(episode.tidy(clip(0, 1, 0, .02), RATE)), RATE)
    assert faint == pytest.approx(seams.level(samples(clip(0, 1, 0, .02)), RATE) + seams.MOST_DB, abs=.5)
    for nothing in (b"", b"\0\0" * 2400, b"\0"):
        assert episode.tidy(nothing, RATE) == nothing


# --- an episode --------------------------------------------------------------

class Voice:
    name, sample_rate, levels_pace = "test", RATE, True

    def __init__(self):
        self.n = 0

    async def synth(self, text, wpm, voice=None, **kw):
        self.n += 1
        return clip(.05 * self.n, 2.0, .3 / self.n, .2 + .1 * (self.n % 3))


def speak(monkeypatch, on=True, engine=None, script=None, **more) -> tuple:
    monkeypatch.setattr(P, "settings", dataclasses.replace(P.settings, voice_seams=on, **more))
    script = script or ["One two three four five.", "Six seven eight nine ten eleven.",
                        SectionStart("Twelve thirteen fourteen fifteen."), SectionStart("It ends here now.")]

    async def source():
        for s in script:
            yield s

    async def episode():
        pipe = P.PodcastPipeline(engine=engine or Voice(), cache=None)
        monkeypatch.setattr(pipe, "_level_pace", lambda pcm, voiced, stats: pcm)
        stats, pace = GenerationStats(), PaceController(
            target_seconds=120, total_words=60, sample_rate=RATE)
        out = b"".join([c async for c in pipe._speak_pump(pipe._pump_for(source(), stats, pace), pace, stats)])
        return out + b"".join([c async for c in pipe._finish(pace, stats)]), stats

    return asyncio.run(asyncio.wait_for(episode(), 30))


def silences(pcm: bytes) -> list:
    x = np.abs(samples(pcm))
    size = RATE // 100
    quiet = x[: len(x) // size * size].reshape(-1, size).max(axis=1) < .005
    found, run = [], 0
    for q in [*quiet, False]:
        if q:
            run += 1
        else:
            if run >= 8:
                found.append(run / 100)
            run = 0
    return found


def test_every_join_is_the_one_asked_for(monkeypatch):
    pcm, stats = speak(monkeypatch)
    assert silences(pcm) == pytest.approx([.30, .50, .50, 1.5], abs=.05)
    # What the captions follow is where each sentence really starts.
    x = samples(pcm)
    for start in stats.starts:
        at = int((start + seams.PAD_SECONDS) * RATE)
        assert np.abs(x[at: at + 480]).max() > .05
        assert start == 0 or np.abs(x[max(0, at - 2400): at - 480]).max() < .02


def test_the_gaps_are_settings(monkeypatch):
    pcm, _ = speak(monkeypatch, seam_gap=.2, seam_section_gap=.8)
    assert silences(pcm)[:3] == pytest.approx([.2, .8, .8], abs=.05)


def test_off_or_not_a_voice_nothing_is_touched(monkeypatch):
    monkeypatch.setattr(seams.Seams, "tidy", lambda *a: pytest.fail("a clip was changed"))
    off, _ = speak(monkeypatch, on=False)
    assert max(silences(off)[:2]) > .35                 # as it was: uneven

    class Tone(Voice):
        levels_pace = False

    speak(monkeypatch, on=True, engine=Tone())
    from config import Settings
    monkeypatch.delenv("VOICE_SEAMS", raising=False)
    now = Settings()
    assert (now.voice_seams, now.seam_gap, now.seam_section_gap) == (True, .30, .50)


# --- a kept script remembers its sections ------------------------------------

@pytest.mark.parametrize("kind", ["sqlite", "memory"])
def test_a_kept_script_keeps_its_section_starts(monkeypatch, tmp_path, kind):
    store = (cache_mod.SqliteScriptCache(str(tmp_path / "s.db")) if kind == "sqlite"
             else cache_mod.MemoryScriptCache())
    script = ["A lede.", SectionStart("A nut graf."), "More.", SectionStart("A close.")]
    store.put("k", script, 600, "q")
    assert store.sections("k") == [1, 3] and store.script("k") == script
    plain = store.script("k") if kind == "sqlite" else [str(s) for s in script]

    def opens():
        return [i for i, s in enumerate(P._with_sections(store, "k", plain)) if starts_section(s)]

    monkeypatch.setattr(P, "settings", dataclasses.replace(P.settings, voice_seams=False, voice_chunking="sentence"))
    assert opens() == []                                # off: exactly as before
    monkeypatch.setattr(P, "settings", dataclasses.replace(P.settings, voice_seams=True))
    assert opens() == [1, 3]
    monkeypatch.setattr(P, "settings", dataclasses.replace(
        P.settings, voice_seams=False, voice_chunking="thought"))
    assert opens() == [1, 3]
    store.put("k", ["New words.", "Here."], 600, "q")
    assert store.sections("k") == [] and store.sections("nothing") == []


def test_the_same_words_kept_again_keep_their_sections(tmp_path):
    store = cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))
    store.put("k", ["A lede.", SectionStart("A close.")], 600, "q")
    store.put("k", ["A lede.", "A close."], 600, "q")
    assert store.sections("k") == [1]


# --- hearing it, and measuring it --------------------------------------------

def test_the_pauses_card_can_say_it_trimmed(monkeypatch):
    async def say(text, voice, generation):
        return clip(.2, 1.0, .4), RATE

    monkeypatch.setattr(expression_trial, "_say", say)
    monkeypatch.setattr(expression_trial, "voice_for", lambda v="": "")
    import base64

    r = asyncio.run(expression_trial.take_pauses(.5, 1.5, seams=True))
    pcm = base64.b64decode(r["audio"].split(",")[1])[44:]
    assert r["seams"] and silences(pcm)[-1] == pytest.approx(1.5, abs=.05)
    assert all(min(abs(s - .3), abs(s - .5)) <= .05 for s in silences(pcm)[:-1])


def test_takes_already_made_are_joined_again(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "voice_takes_976", Path(__file__).resolve().parent.parent / "tools" / "voice_takes.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    made = [(clip(.2, 1, .3), RATE, "One.", P.SENTENCE_GAP), (clip(.1, 1, .5), RATE, "Two.", .35),
            (clip(.1, 1, .1), RATE, "Three.", 0.0)]
    tool.write(tmp_path / "in" / "A", made, {"passage": "A"})
    tool.rejoin(tmp_path / "in", tmp_path / "out")
    about = json.loads((tmp_path / "out" / "A" / "manifest.json").read_text())
    assert about["about"]["seams"] and [round(c["gap_after"], 2) for c in about["clips"]] == [.26, .46, 0]
    tool.rejoin(tmp_path / "in", tmp_path / "bed", bed=-60)
    assert (tmp_path / "bed" / "A" / "joined.wav").stat().st_size == \
        (tmp_path / "out" / "A" / "joined.wav").stat().st_size
