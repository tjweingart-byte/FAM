"""PROBLEMS.md §979: the settings heard again with Packets 2 to 4 on, and the
measured numbers beside each take. Nothing a listener hears changes."""
import asyncio
import json
from pathlib import Path

import numpy as np
import pytest

import expression_trial
import tts
import voice_numbers

ROOT = Path(__file__).resolve().parents[1]
RATE = 24000


def tone(hz: float, seconds: float = 4.0) -> bytes:
    """A buzz with a syllable-like beat: pitched, and never silent long."""
    t = np.arange(int(RATE * seconds)) / RATE
    wave = sum(np.sin(2 * np.pi * hz * k * t) / k for k in (1, 2, 3))
    return (wave * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)) * 9000).astype("<i2").tobytes()


@pytest.fixture
def voice(monkeypatch):
    """Answers `hz` readings in turn, with the seed each was asked for."""
    class Voice:
        hz, asked, echoes = [], [], True

    async def say(text, voice, generation, ask=None):
        Voice.asked.append((text, (ask or {}).get("seed")))
        if ask and Voice.echoes:
            ask["seed_used"] = ask["seed"]
        # As long as its words need, so only the pitch differs.
        return tone(Voice.hz.pop(0), voice_numbers.syllables(voice_numbers.said(text)) / 4.5), RATE

    Voice.asked = []
    monkeypatch.setattr(expression_trial, "_say", say)
    monkeypatch.setattr(expression_trial, "voice_for", lambda v="": v)
    return Voice


def run(**asked):
    return asyncio.run(expression_trial.take(passage="race", wording="voiced",
                                             cut="thought", **asked))


def test_the_plans_five_settings_are_offered():
    offered = {(r["exaggeration"], r["cfg_weight"]) for r in expression_trial.settings()}
    assert offered >= {(.5, .5), (.6, .4), (.65, .4), (.7, .35), (.75, .3)}
    now = tts.CHATTERBOX_GENERATION
    assert (now["exaggeration"], now["cfg_weight"], now["temperature"]) == (.7, .35, .8)


def test_the_page_says_the_passages_the_tools_measured():
    fixed = json.loads((ROOT / "tools" / "voice_passages.json").read_text())
    for name, letter in zip(expression_trial.TEST_PASSAGES, ("A-race", "B-collapse", "C-canal")):
        assert expression_trial.text_for(name, "voiced") == "\n\n".join(fixed[letter])
    with pytest.raises(expression_trial.TrialError, match="one wording"):
        expression_trial.text_for("canal", "written")


def test_the_numbers_are_of_the_first_readings(voice):
    voice.hz = [120, 121, 170, 120]            # the third, and it read again
    made = run(finished=True)
    assert made["chunks"] == 3 and made["numbers"]["judged"] == 3
    assert made["numbers"]["pitch_in"] == 2 and made["numbers"]["furthest"] > 5
    assert (made["retakes"], made["kept_failing"]) == (1, 0)
    assert [seed is None for _, seed in voice.asked] == [True, True, True, False]
    assert voice.asked[3][1] == tts.chunk_seed("retake 1", voice.asked[2][0])


def test_two_more_readings_at_most_and_the_nearest_is_used(voice):
    voice.hz = [120, 120, 200, 150, 180]
    made = run(finished=True)
    assert (made["retakes"], made["kept_failing"], voice.hz) == (2, 1, [])


def test_a_worker_from_before_the_seed_is_asked_once_and_said_to_be(voice):
    voice.hz, voice.echoes = [120, 120, 200, 200], False
    made = run(finished=True)
    assert made["retakes_ignored"] and made["retakes"] == 0 and made["kept_failing"] == 1


def test_a_retake_that_fails_leaves_the_first(voice):
    voice.hz = [120, 120, 200]                 # nothing left to answer with
    made = run(finished=True)
    assert made["retakes"] == 0 and made["kept_failing"] == 1 and made["seconds"] > 12


def test_unfinished_reads_nothing_again_and_has_an_episodes_pauses(voice, monkeypatch):
    import pace_level

    monkeypatch.setattr(pace_level.PaceLeveller, "level", lambda self, pcm, *a: pcm)
    voice.hz = [120, 120, 200]
    made = run()
    assert made["retakes"] == 0 and voice.hz == [] and made["numbers"]["pitch_in"] == 2
    from config import settings
    from pipeline import SENTENCE_GAP

    # One new section, one join inside it.
    pauses = SENTENCE_GAP + max(SENTENCE_GAP, settings.section_gap)
    spoken = sum(voice_numbers.syllables(voice_numbers.said(c)) / 4.5 for c in made["sent"])
    assert made["seconds"] == pytest.approx(spoken + pauses, abs=.15)


def test_a_take_that_cannot_be_measured_is_still_heard(voice, monkeypatch):
    voice.hz = [120, 120, 120]
    monkeypatch.setattr(expression_trial, "numbers", lambda takes: 1 / 0)
    made = run()
    assert made["numbers"] == {} and made["audio"].startswith("data:audio/wav")


def test_the_remote_voice_is_sent_the_seed_and_says_it_was_used(monkeypatch):
    from tests.test_voice_expression_790 import PCM, _audio, _remote

    asked = {"exaggeration": .6, "cfg_weight": .4}
    _, engine, sent = _remote(monkeypatch, [_audio(generation=asked, seed=7), _audio(generation=asked)])
    ask = {"seed": 7}
    assert asyncio.run(engine.trial("Hello.", None, asked, ask)) == PCM
    assert sent[0]["seed"] == 7 and ask["seed_used"] == 7
    older = {"seed": 8}
    asyncio.run(engine.trial("Hello.", None, asked, older))
    assert "seed_used" not in older
