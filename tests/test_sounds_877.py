"""§877: the two loud noises in the owner's 12.11 recordings.

1. The writer's own sentence "Hmm." between two news lines: the voice sings
   a hum. A sentence that is only a sound is never spoken; one leading a
   sentence is cut.
2. A note run on after "The term has outlived the scandal." that breaks and
   slides, so no unbroken run of pure tone lasts §856's 0.2 s: it is a strict
   core grown through what is still the note.
"""
from __future__ import annotations

import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import squeal  # noqa: E402
from script_generator import (ScriptNotes, _ScriptReader, clean_for_speech,  # noqa: E402
                              drop_sounds, plan_episode)
from test_squeal_856 import RATE, _gap, _note, _pcm, _speech  # noqa: E402


# -- the hum the writer wrote --------------------------------------------------


def test_the_recorded_hum_is_not_spoken():
    text = ("A former military chief now governs on the votes his predecessor "
            "refused to court. Hmm. Putin, at his year-end news conference this "
            "week, boasted about war gains and nuclear weapons.")
    out = clean_for_speech(text)
    assert "Hmm" not in out
    assert out.startswith("A former military chief") and "Putin, at his" in out


def test_a_sentence_that_is_only_a_sound_is_dropped():
    for sound in ("Hmm.", "Hmmm...", "Hm!", "Mm.", "Mm-hmm.", "Uh-huh.", "Um.",
                  "Uh.", "Ah.", "Oh.", "Huh?", "Hmm. Hmm."):
        assert clean_for_speech(sound) == "", sound


def test_a_leading_hesitation_is_cut_and_the_rest_said():
    assert clean_for_speech("Hmm, that is odd.") == "That is odd."
    assert clean_for_speech("Uh, the vote passed.") == "The vote passed."
    assert clean_for_speech("Um... the bill died.") == "The bill died."


def test_words_and_quotes_are_left_alone():
    for kept in ("No.", "Wow.", "Well, the vote passed.", "Oh, and the vote passed.",
                 '"Hmm," she said.', "The ohm is a unit.", "The Um River rose.",
                 "Mmm-good was the slogan.", "J. M. Barrie wrote it.",
                 "The play is by J. M. Barrie. It opened in 1904."):
        assert drop_sounds(kept) == kept, kept


def test_the_reader_never_yields_the_hum():
    reader = _ScriptReader(plan_episode("Friday's headlines", 1), ScriptNotes())
    said = reader.feed("Eisenkot's coalition was backed by Arab parties. Hmm. "
                       "Putin boasted about war gains. ")
    said += reader.finish()
    assert [str(s) for s in said] == ["Eisenkot's coalition was backed by Arab parties.",
                                     "Putin boasted about war gains."]


# -- the note that breaks and slides -------------------------------------------


def _slide(seconds: float, start: float, end: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    f0 = np.linspace(start, end, len(t))
    phase = 2 * np.pi * np.cumsum(f0) / RATE
    return (0.6 * sum((0.7 / k) * np.sin(k * phase) for k in range(1, 8))
            ).astype(np.float32)


def _broken(seed: int = 0) -> bytes:
    """As recorded: a short held note at ~2.5x the speaking pitch, a break,
    then a slide down from higher still - no 0.2 s of unbroken pure tone."""
    return _pcm(_speech(4.0, pitch=110.0, seed=seed), _gap(0.3),
                _note(0.12, 280.0), _gap(0.06), _slide(0.14, 430.0, 300.0),
                _gap(0.3))


def test_a_note_that_breaks_and_slides_is_found():
    found = squeal.find(_broken(), RATE)
    assert found is not None
    assert 4.25 < found.start < 4.35 and found.end > 4.55
    assert found.seconds >= squeal.MIN_SECONDS


def test_silencing_it_leaves_nothing_found():
    pcm = _broken()
    quiet = squeal.silence(pcm, RATE, squeal.find(pcm, RATE))
    assert squeal.find(quiet, RATE) is None


def test_the_core_alone_is_still_a_blip():
    """A strict core with nothing around it stays under the floor."""
    pcm = _pcm(_speech(4.0, pitch=110.0), _gap(0.3), _note(0.12, 280.0), _gap(0.3))
    assert squeal.find(pcm, RATE) is None


def test_speech_with_slips_upward_has_no_core():
    """A low voice's octave slips are loose frames above the line; without a
    strict core they are never a note, however many there are."""
    for seed in range(5):
        parts = [_speech(4.0, pitch=100.0, seed=seed)]
        for _ in range(4):
            parts += [_slide(0.05, 240.0, 220.0) * 0.5, _speech(0.4, pitch=100.0, seed=seed)]
        assert squeal.find(_pcm(*parts, _gap(0.3)), RATE) is None
