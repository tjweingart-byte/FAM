"""The voice quality plan's Phase 0 tools (PROBLEMS.md §973): what they
measure, on audio whose answer is known. No key, no voice, no network."""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest

import pipeline as P
import speech_assembly
from script_generator import split_sentences

ROOT = Path(__file__).resolve().parent.parent
RATE = 24000


def _tool(name: str):
    """By path: `tools/` never goes on sys.path (it shadows app modules, §925)."""
    spec = importlib.util.spec_from_file_location(f"tool_{name}", ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


measure = _tool("voice_measure")
takes = _tool("voice_takes")
plan = _tool("chunk_plan")


def voice(seconds: float, start_hz: float, end_hz: float) -> np.ndarray:
    """A buzz gliding between two pitches, with a voice's harmonics."""
    hz = np.geomspace(start_hz, end_hz, int(seconds * RATE))
    phase = 2 * np.pi * np.cumsum(hz) / RATE
    return (0.1 * sum(np.sin(k * phase) / k for k in range(1, 9))).astype(np.float32)


def quiet(seconds: float) -> np.ndarray:
    """What a clip carries at its ends: not digital silence."""
    noise = np.random.default_rng(1).normal(0, 3e-4, int(seconds * RATE))
    return noise.astype(np.float32)


def zeros(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE), np.float32)


def test_one_take_gives_its_silence_pitch_and_fall():
    m = measure.take(np.concatenate((quiet(.3), voice(2, 200, 150), quiet(.5))), RATE)
    assert m["lead"] == pytest.approx(.3, abs=.03)
    assert m["trail"] == pytest.approx(.5, abs=.03)
    assert m["pitch_hz"] == pytest.approx(173, abs=4)
    assert m["arc"] == pytest.approx(12 * np.log2(200 / 150), abs=1)
    assert m["pops"] == []


@pytest.mark.parametrize("hz", [80, 110, 160, 220, 300])
def test_pitch_is_the_note_and_not_its_octave(hz):
    assert measure.take(voice(1.5, hz, hz * .98), RATE)["pitch_hz"] == pytest.approx(hz, rel=.03)


def test_a_pause_inside_a_take_is_counted_and_a_closed_consonant_is_not():
    m = measure.take(np.concatenate((voice(1, 150, 140), quiet(.25), voice(1, 150, 140),
                                     quiet(.06), voice(1, 150, 140))), RATE)
    assert m["pauses"] == [pytest.approx(.25, abs=.03)]


def test_a_brief_leap_is_a_pop():
    m = measure.take(np.concatenate((voice(1, 150, 145), voice(.08, 330, 330),
                                     voice(1, 145, 140))), RATE)
    assert len(m["pops"]) == 1 and m["pops"][0] == pytest.approx(1.0, abs=.06)


def _episode():
    """Three takes joined as the pipeline joins them; the second holds two
    sentences, and the third is a different performance."""
    clips = [np.concatenate((quiet(.1), voice(2.0, 160, 140), quiet(.2))),
             np.concatenate((quiet(.1), voice(1.5, 160, 140), quiet(.25),
                             voice(1.5, 160, 140), quiet(.2))),
             np.concatenate((quiet(.1), voice(2.0, 215, 185), quiet(.2)))]
    gaps, x, at = (.12, .35), [], []
    for n, clip in enumerate(clips):
        at.append(sum(len(p) for p in x) / RATE)
        x += [clip, zeros(gaps[n])] if n < 2 else [clip]
    said = ["The first one is here.", "The second goes on.", "And it goes on.", "The third is here."]
    starts = [at[0], *P._sentence_starts(said[1:3], at[1], len(clips[1]) / RATE), at[2]]
    return np.concatenate(x), said, starts


@pytest.mark.parametrize("packed", [False, True])
def test_a_finished_episode_is_taken_apart_again(packed):
    x, said, starts = _episode()
    if packed:                      # as it is kept: Opus, §237
        import audio_codec

        if not audio_codec.available()[0]:
            pytest.skip("no Opus here")
        pcm = (x * 32767).astype("<i2").tobytes()
        codec, blob = audio_codec.encode(pcm, RATE)
        x = measure.from_pcm(audio_codec.decode(codec, blob, RATE, len(x)))
    r = measure.finished(x, RATE, said, starts)
    assert r["takes"] == 3 and r["sentences_a_take"] == 1.33
    assert [m["text"] for m in r["take_list"]][1] == "The second goes on. And it goes on."
    assert [j["inserted"] for j in r["join_list"]] == [pytest.approx(.12, abs=.03),
                                                       pytest.approx(.35, abs=.03)]
    # 0.2 s at one end and 0.1 s at the other are the clips' own.
    assert r["join_carried"] == pytest.approx(.3, abs=.05)
    assert r["pitch_in_gate"] == pytest.approx(.67, abs=.01)
    assert r["pauses_inside"] == 1


def test_kept_episodes_are_read_and_not_marked_played(monkeypatch, tmp_path):
    import cache

    monkeypatch.setenv("CACHE_PATH", str(tmp_path / "scripts.db"))
    store = cache.SqliteScriptCache(str(tmp_path / "scripts.db"))
    x, said, starts = _episode()
    pcm = (x * 32767).astype("<i2").tobytes()
    for key, origin in (("k1", "myfam"), ("k2", "myfam"), ("k3", cache.PRIVATE_ORIGIN)):
        store.put(key, said, 3600, query=f"q {key}", minutes=1.5, origin=origin)
        assert store.put_audio(key, "arthur" if key == "k1" else "ellie", RATE, pcm, said, starts)
    played = "SELECT key, played FROM episode_audio ORDER BY key"
    before = [tuple(r) for r in store._conn().execute(played).fetchall()]
    time.sleep(.01)
    found = [r for r, _ in measure.from_kept(12, 7)]
    assert sorted(r["voice"] for r in found) == ["arthur", "ellie"]   # never the private one
    assert all(r["takes"] == 3 for r in found)
    assert [tuple(r) for r in store._conn().execute(played).fetchall()] == before
    assert "takes" in measure.table(found) and "Hz" in measure.summary(found[0])


def test_words_are_compared_as_they_are_said():
    d = measure.differences("They won 31 to 17 in Los Angeles.",
                            "They won thirty-one to seventeen in lost Angeles, Angeles.")
    assert d["missing"] == [] and d["added"] == ["angeles"] and d["swapped"] == [["los", "lost"]]


@pytest.mark.parametrize("word,n", [("race", 1), ("rules", 1), ("walked", 1), ("wanted", 2),
                                    ("table", 2), ("changes", 2), ("economy", 4), ("the", 1)])
def test_syllables(word, n):
    assert measure.syllables(word) == n


# --- the takes ---------------------------------------------------------------

@pytest.mark.parametrize("how", takes.CUTS)
def test_every_cut_says_the_same_words_and_keeps_sections_apart(how):
    for sections in takes.passages().values():
        pieces = takes.cut(sections, how)
        assert " ".join(t for t, _ in pieces).split() == " ".join(sections).split()
        assert sum(opens for _, opens in pieces) == len(sections) - 1
        if how == "thought":
            assert max(len(t) for t, _ in pieces) <= speech_assembly.MOST_CHARACTERS


def test_the_passages_are_the_ones_already_heard():
    import expression_trial

    held = takes.passages()
    for name, trial in (("A-race", "race"), ("B-collapse", "collapse")):
        words = next(p for p in expression_trial.PASSAGES if p["id"] == trial)["voiced"]
        assert "\n\n".join(held[name]) == words


def test_takes_are_written_and_measured(tmp_path):
    import asyncio

    class Speaker:
        async def say(self, text, voice_, generation):
            x = np.concatenate((quiet(.1), voice(len(split_sentences(text)) * 1.5, 160, 140), quiet(.1)))
            return (x * 32767).astype("<i2").tobytes(), RATE

    asyncio.run(takes.make(Speaker(), tmp_path, [""], ["alone", "thought"], [(.7, .35)], ["B"]))
    found = {r["cut"]: r for r, _ in measure.from_takes(tmp_path)}
    assert found["alone"]["takes"] == 6 and found["thought"]["takes"] == 2
    assert found["alone"]["join_carried"] == pytest.approx(.2, abs=.05)


# --- how many sentences travel together --------------------------------------

def _row(mode, wait, sections=True):
    import pipeline_errors  # noqa: F401 - conftest keeps its store in a temp folder

    path = ROOT / "examples" / "2-singapore-sprint.txt"
    return plan.run(plan.script(path), wait, .35, 2.7, .3, mode, sections)


def test_the_wait_before_the_first_word_costs_the_voice_its_sentences():
    """The finding, pinned: today's headroom is counted from the request, so
    a long wait sends the voice one sentence at a time, though the listener
    has audio in hand throughout. `VOICE_CHUNKING=joined` (§975) puts the
    clock right."""
    waited, at_once = _row("sentence", 18.0), _row("sentence", 0.0)
    fair = _row("joined", 18.0)
    assert waited["alone"] > at_once["alone"] > fair["alone"]
    assert waited["chunks"] > fair["chunks"]
    assert waited["lowest"] > 0 and fair["lowest"] > 0


def test_the_simulation_puts_everything_back():
    was = (time.monotonic, time.perf_counter, P.SpeechAssembler,
           P.PodcastPipeline._headroom_probe)
    _row("thought", 4.0)
    assert was == (time.monotonic, time.perf_counter, P.SpeechAssembler,
                   P.PodcastPipeline._headroom_probe)


def test_the_passage_file_is_plain_json():
    assert json.loads((ROOT / "tools" / "voice_passages.json").read_text())["_doc"]


def test_the_silence_after_the_last_word_is_measured():
    """§973: three website samples ended on up to 6 s of it, seen only by hand."""
    x, said, starts = _episode()
    before = measure.finished(x, RATE, said, starts)["end_silence"]
    longer = measure.np.concatenate([x, measure.np.zeros(int(6 * RATE), dtype=x.dtype)])
    r = measure.finished(longer, RATE, said, starts)
    assert abs(r["end_silence"] - before - 6.0) < 0.05
    assert "of silence after the last word" in measure.summary(r)
