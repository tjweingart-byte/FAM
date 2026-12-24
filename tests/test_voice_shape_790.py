"""§790: what the voice can perform, said to the writer - built, off, measurable.

The scripts are half of why the voice sounds flat: a dash, a colon and a
semicolon all reach Chatterbox as commas, the house examples hold no
question and no exclamation mark, and many of their sentences run past forty
words. The note and the example that answer that change what every episode
is written from, so they land where nothing loads them and are measured
first (§629 is why).
"""
from __future__ import annotations

import pytest
import dataclasses
import importlib.util
import os
import pathlib

import config
import episode_quality
import script_generator as sg

ROOT = pathlib.Path(__file__).resolve().parent.parent
CANDIDATE = ROOT / "examples" / "candidates" / "2-miracle-on-ice.txt"


def _eval():
    spec = importlib.util.spec_from_file_location(
        "editor_eval", os.path.join(ROOT, "tools", "editor_eval.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _on(monkeypatch):
    monkeypatch.setattr(sg, "settings", dataclasses.replace(sg.settings, voice_shape=True))


@pytest.mark.before_ear
def test_off_by_default_and_the_instructions_are_untouched():
    assert config.Settings().voice_shape is False
    assert sg.house_rules() is sg.SYSTEM_PROMPT
    assert sg.VOICE_SHAPE_NOTE[:60] not in sg.system_prompt()


@pytest.mark.before_ear
def test_on_it_is_one_bullet_among_the_format_rules(monkeypatch):
    plain = sg.system_prompt()
    _on(monkeypatch)
    rules = sg.house_rules()
    assert rules.replace(sg.VOICE_SHAPE_NOTE, "") == sg.SYSTEM_PROMPT
    # After the sentence-length rule, before the next format rule.
    before, _, after = rules.partition(sg.VOICE_SHAPE_NOTE)
    # After the figures rule (digits since §930, decision D2).
    assert before.endswith(sg.NUMBERS_RULE + "\n")
    assert after.startswith("- No greeting, no sign-off")
    # Fixed text, so the cached block is the same from call to call.
    assert sg.system_prompt() == sg.system_prompt() != plain


def test_the_note_says_what_the_voice_is_actually_handed():
    """Each claim in it is something the code does to the text."""
    from spoken_text import speakable

    note = " ".join(sg.VOICE_SHAPE_NOTE.split())
    for word in ("dash", "colon", "semicolon", "question", "exclamation"):
        assert word in note
    assert "never at its end" in note            # [endings-do-not-tease]
    # FAM's half: a dash is a comma by the time the voice has it...
    assert speakable("He won - from pole - again.") == "He won, from pole, again."
    assert speakable("He won—again.") == "He won, again."
    # ...and the marks the note allows are left alone, and end a sentence.
    assert speakable("So how did he win? He waited!") == "So how did he win? He waited!"
    assert sg.split_sentences("So how did he win? He waited! Then it rained.") == [
        "So how did he win?", "He waited!", "Then it rained."]
    assert sg.clean_for_speech("Did it hold? Yes!") == "Did it hold? Yes!"


def test_the_candidate_example_is_written_the_way_the_note_asks():
    head, _, body = CANDIDATE.read_text(encoding="utf-8").partition("\n\n")
    assert head.strip() == "what was the miracle on ice"
    sentences = sg.split_sentences(body)
    lengths = [len(s.split()) for s in sentences]
    assert max(lengths) <= 30
    for mark in (" - ", "—", "–", ":", ";", "(", "..."):
        assert mark not in body, mark
    # One question in the middle, answered at once; never the last line.
    assert body.count("?") == 2 and not body.rstrip().endswith("?")
    asked = next(i for i, s in enumerate(sentences) if s.startswith("So what changed"))
    assert 0 < asked < len(sentences) - 3
    # The one exclamation mark is inside the real quotation.
    assert body.count("!") == 1 and '"Do you believe in miracles? Yes!"' in body
    # Numbers in words, as the format rules ask - only the year is in digits.
    assert [w for w in body.split() if any(c.isdigit() for c in w)] == ["1980,"]
    # The ear's checks pass every sentence, and the ending is no question.
    assert episode_quality.ear(sentences)["score"] == 1.0
    measured = episode_quality.measure(sentences, head)
    assert not measured["checks"]["ending"]["question"]


@pytest.mark.before_ear
def test_the_arms_measure_the_note_alone_and_with_its_example():
    tool = _eval()
    plain = sg.system_prompt()
    query = CANDIDATE.read_text(encoding="utf-8").partition("\n")[0].strip()
    with tool._Settings("none"):
        assert sg.system_prompt() == plain
    with tool._Settings("none_voice_note"):
        noted = sg.system_prompt()
        assert sg.VOICE_SHAPE_NOTE in noted and query not in noted
        assert noted.replace(sg.VOICE_SHAPE_NOTE, "") == plain
    with tool._Settings("none_voice"):
        shown = sg.system_prompt()
        assert sg.VOICE_SHAPE_NOTE in shown and f'query="{query}"' in shown
        # That example and no other candidate, and no pair it would not see.
        others = [q for q, _, stem in tool.candidate_examples() if stem != CANDIDATE.stem]
        assert others and all(f'query="{q}"' not in shown for q in others)
        assert shown.count("<pair query=") == plain.count("<pair query=")
        assert sg.EXAMPLE_MINUTES[query] == 2
    # Taken back afterwards, and each arm's scripts are told apart.
    assert sg.system_prompt() == plain and query not in sg.EXAMPLE_MINUTES
    marks = {tool.instructions_mark(a) for a in ("none", "none_voice_note", "none_voice")}
    assert len(marks) == 3
    assert {"none_voice_note", "none_voice"} <= set(tool.ARMS)
    assert not set(tool.DEFAULT_ARMS) & tool.VOICE_ARMS
