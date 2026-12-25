"""§975, Packet 2: how many sentences the voice is given at a time.

`VOICE_CHUNKING` is `sentence` (as always), `joined` (the clock put right) or
`thought` (a section at a time, sized to the audio the listener has)."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

import expression_trial
import pipeline as P
from audio_utils import PaceController
from pipeline import GenerationStats
from script_generator import SectionStart
from speech_assembly import (LEAST_CHARACTERS, MOST_CHARACTERS, ThoughtAssembler, by_thought)

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("chunk_plan_975", ROOT / "tools" / "chunk_plan.py")
plan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan)

S = "Every one of these sentences is made exactly ninety characters long so sums are easy {}."


def lines(n: int, start: int = 0) -> list:
    return [S.format(chr(97 + start + i)) for i in range(n)]


def use(monkeypatch, mode: str) -> None:
    import dataclasses

    monkeypatch.setattr(P, "settings", dataclasses.replace(P.settings, voice_chunking=mode))


# --- the setting -------------------------------------------------------------

@pytest.mark.parametrize("given,used", [
    ("", "thought"), ("sentence", "sentence"), (" Thought ", "thought"),
    ("joined", "joined"), ("typo", "thought")])
def test_the_setting_and_its_default(monkeypatch, given, used):
    from config import Settings

    monkeypatch.setenv("VOICE_CHUNKING", given)
    assert Settings().voice_chunking == used
    monkeypatch.delenv("VOICE_CHUNKING")
    assert Settings().voice_chunking == "thought"          # §1002
    assert "\nVOICE_CHUNKING=thought\n" in (ROOT / ".env.example").read_text()


def test_a_sentence_at_a_time_the_clock_is_the_one_it_was(monkeypatch):
    use(monkeypatch, "sentence")
    stats = GenerationStats()
    stats.started_at -= 20.0
    stats.first_audio_at = 18.0
    pace = PaceController(target_seconds=180, total_words=450)
    probe = P.PodcastPipeline._headroom_probe(pace, stats)
    assert P.settings.voice_chunking == "sentence"
    assert probe() == pytest.approx(-20.0, abs=0.5)
    use(monkeypatch, "joined")
    assert probe() == pytest.approx(-2.0, abs=0.5)


def test_with_nobody_waiting_the_buffer_has_no_opinion(monkeypatch):
    use(monkeypatch, "joined")
    pace = PaceController(target_seconds=180, total_words=450)
    assert P.PodcastPipeline._headroom_probe(pace, GenerationStats())() is None
    for flag in ("ahead", "detached"):
        stats = GenerationStats(first_audio_at=1.0, **{flag: True})
        assert P.PodcastPipeline._headroom_probe(pace, stats)() is None
        assert P.PodcastPipeline._thought_room(pace, stats)(0) == (True, None)


# --- the sizes ---------------------------------------------------------------

@pytest.mark.parametrize("count", range(1, 14))
def test_a_thought_keeps_every_sentence_whole_and_in_order(count):
    groups = by_thought(lines(count))
    assert [s for g in groups for s in g] == lines(count)
    sizes = [len(" ".join(g)) for g in groups]
    assert max(sizes) <= MOST_CHARACTERS
    assert len(groups) == 1 or min(sizes) >= 80


def test_a_short_last_sentence_is_not_left_alone():
    """It joins the take before it - and does not raise: `out[-2] +=
    out.pop()` moved the slot it was writing to."""
    groups = by_thought([*lines(3), "It held."])
    assert len(groups) == 1 and groups[0][-1] == "It held."
    groups = by_thought([*lines(6), "It held."])
    assert len(groups) == 2 and len(" ".join(groups[-1])) >= LEAST_CHARACTERS


def test_one_very_long_sentence_is_a_take_not_a_cut():
    long = "word " * 120 + "end."
    assert by_thought([long, *lines(1)])[0] == [long]


# --- the assembler -----------------------------------------------------------

def assembler(sentences, ended=True, first_alone=False, clock=lambda: 0.0):
    a = ThoughtAssembler(first_alone=first_alone, clock=clock)
    for s in sentences:
        assert a.offer(s) == []
    a.ended = ended
    return a


def test_the_first_sentence_goes_alone_only_when_somebody_waits():
    assert len(assembler(lines(3), first_alone=True).next(0.0).parts) == 1
    assert len(assembler(lines(3)).next(None).parts) == 3


def test_a_take_never_crosses_a_section():
    two = lines(2)
    a = assembler([*two, SectionStart(lines(1, 5)[0]), lines(1, 6)[0]])
    first, second = a.next(None), a.next(None)
    assert list(first.parts) == two and not first.starts_section
    assert second.starts_section and len(second.parts) == 2
    assert a.next(None) is None


def test_the_audio_in_hand_decides_the_size():
    assert len(assembler(lines(3)).next(0.0).parts) == 1
    assert len(assembler(lines(4)).next(34.0).parts) == 2
    # Two of three would leave one on its own: one goes, and two follow.
    assert len(assembler(lines(3)).next(34.0).parts) == 1
    assert len(assembler(lines(4)).next(500.0).parts) == 4


def test_it_waits_for_the_thought_but_not_for_long():
    now = [0.0]
    a = assembler(lines(2), ended=False, clock=lambda: now[0])
    assert a.next(None) is None
    now[0] = a.policy.max_wait_seconds
    assert len(a.next(None).parts) == 2
    # Nothing more would fit: waiting would only spend the listener's audio.
    assert len(assembler(lines(2), ended=False).next(35.0).parts) == 2


# --- through the real pipeline, on a virtual clock ---------------------------

def row(mode, wait=8.0, realtime=2.7, every=.35):
    path = ROOT / "examples" / "2-singapore-sprint.txt"
    return plan.run(plan.script(path), wait, every, realtime, .3, mode, True)


@pytest.mark.parametrize("realtime", [1.2, 2.7])
def test_thoughts_mean_fewer_seams_and_no_more_silence(realtime):
    now, thought = row("sentence", realtime=realtime), row("thought", realtime=realtime)
    assert thought["chunks"] < now["chunks"]
    assert thought["alone"] < now["alone"]
    assert thought["silences"] <= now["silences"]
    # Bigger takes spend some of the audio in hand, and stop short of none.
    assert thought["lowest"] >= min(now["lowest"], 2.0)


@pytest.mark.parametrize("ahead", [False, True])
def test_every_sentence_is_said_once_in_order(monkeypatch, ahead):
    use(monkeypatch, "thought")
    script = [*lines(4), SectionStart(lines(1, 5)[0]), *lines(5, 6), SectionStart("It ends here.")]
    calls = []

    class Engine:
        name, sample_rate, rate_control = "test", 24000, False

        async def synth(self, text, wpm, voice=None, **kw):
            calls.append(text)
            return b"\0\0" * int(24000 * len(text) / 15)

    async def source():
        for s in script:
            yield s

    async def episode():
        pipe = P.PodcastPipeline(engine=Engine(), cache=None)
        stats = GenerationStats(ahead=ahead)
        pace = PaceController(target_seconds=300, total_words=300)
        pump = pipe._pump_for(source(), stats, pace)
        async for _ in pipe._speak_pump(pump, pace, stats):
            pass
        return stats

    stats = asyncio.run(asyncio.wait_for(episode(), 30))
    assert stats.script == script and " ".join(calls) == " ".join(script)
    assert calls[-1] == "It ends here."
    assert (len(calls[0]) > 200) is ahead           # a whole lede when nobody waits


def test_a_last_sentence_with_time_to_spare_is_said(monkeypatch):
    """§1002: the planned speed is the one that fills the time exactly, so a gap
    counted for every sentence of a take put the last one over. It was dropped
    with six seconds to go."""
    from speech_assembly import ThoughtAssembler
    from tts import DebugEngine

    use(monkeypatch, "thought")
    parts = [" ".join(["word"] * n) + "." for n in (5, 9, 10, 10, 5, 5)]
    stats = GenerationStats()
    pace = PaceController(target_seconds=60, total_words=120)
    pace.spoken_words = 76
    pace.emitted_bytes = int(38.0 * 24000) * 2

    class Voice(DebugEngine):
        async def synth(self, text, wpm, voice=None, **_):
            return await DebugEngine.synth(self, text, 160.0)

    async def say():
        pipe = P.PodcastPipeline(generator=None, engine=Voice(), cache=None)
        thinker = ThoughtAssembler(first_alone=False, ended=True)
        for part in parts:
            thinker.offer(part)
        chunk = thinker.next(None)
        assert len(chunk.parts) == len(parts)
        return [c async for c in pipe._speak_chunk(chunk, pace, stats)]

    asyncio.run(say())
    assert stats.script == parts and not stats.truncated


@pytest.mark.parametrize("minutes", [1, 3, 5])
def test_a_long_take_does_not_run_past_the_ceiling(monkeypatch, minutes):
    """Found by running the suite with the switch on: 62.9 s of a 60 s
    episode, because the last take was fitted at a speed the voice has not."""
    from pipeline import OVERRUN_GRACE
    from script_generator import plan_episode
    from tests.test_pipeline_selector import FakeGenerator
    from tts import DebugEngine
    from audio_utils import pcm_duration

    use(monkeypatch, "thought")

    class Deaf(DebugEngine):
        async def synth(self, text, wpm, voice=None):
            return await DebugEngine.synth(self, text, 150.0, voice)

    async def main():
        plan_ = plan_episode("q", minutes)
        pipe = P.PodcastPipeline(generator=FakeGenerator(1.6), engine=Deaf(), cache=None)
        total = 0
        async for chunk in pipe.stream_pcm(plan_, GenerationStats()):
            total += len(chunk)
        return pcm_duration(total, Deaf().sample_rate), plan_.target_seconds

    seconds, target = asyncio.run(asyncio.wait_for(main(), 60))
    assert target * .9 < seconds <= target + OVERRUN_GRACE


def test_a_writer_that_fails_still_fails_the_episode(monkeypatch):
    use(monkeypatch, "thought")

    calls = []

    async def source():
        for s in lines(5):
            yield s
        raise RuntimeError("the writer stopped")

    class Engine:
        name, sample_rate = "test", 24000

        async def synth(self, text, wpm, voice=None, **kw):
            calls.append(text)
            await asyncio.sleep(.01)
            return b"\0\0" * 24000 * 5

    async def episode():
        pipe = P.PodcastPipeline(engine=Engine(), cache=None)
        stats, pace = GenerationStats(), PaceController(target_seconds=300, total_words=90)
        async for _ in pipe._speak_pump(pipe._pump_for(source(), stats, pace), pace, stats):
            pass

    with pytest.raises(RuntimeError, match="the writer stopped"):
        asyncio.run(asyncio.wait_for(episode(), 30))
    # What was written before it broke is still said (found in review: the
    # sentences waiting for the voice were thrown away).
    assert " ".join(calls) == " ".join(lines(5))


# --- hearing them side by side on /admin -------------------------------------

def test_the_trial_says_the_same_words_each_way():
    words = expression_trial.text_for("race", "written")
    cut = {how: expression_trial.chunks(words, how) for how in expression_trial.CUTS}
    assert len({" ".join(c) for c in cut.values()}) == 1
    assert len(cut["alone"]) > len(cut["joined"]) >= len(cut["thought"])
    assert expression_trial.chunks(words) == cut["joined"]      # as it was
    with pytest.raises(expression_trial.TrialError, match="way to cut"):
        expression_trial.chunks(words, "sideways")
    page = (ROOT / "admin_ui" / "tracker.html").read_text()
    assert all(f'<option value="{how}"' in page for how in expression_trial.CUTS)
