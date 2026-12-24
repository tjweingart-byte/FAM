"""The small contracts point at the big one (PROBLEMS.md §930, P4.4, P4.5).

The tandem's second call, the continuation and the top five render their
limits from `episode_length.structure()` and their close from one sentence,
`script_generator.the_close`; a JSON writer puts every SAY line before the
object. No key.
"""
from __future__ import annotations

import pytest
import dataclasses

import episode_length as L
import script_generator as sg


def _structure(monkeypatch, **over):
    real = L.structure

    def changed(kind=""):
        s = real(kind)
        close = dataclasses.replace(s.close, **{k: v for k, v in over.items()
                                                if k in ("min_sentences", "max_sentences")})
        return dataclasses.replace(s, close=close, max_sentence_words=over.get(
            "max_sentence_words", s.max_sentence_words))

    monkeypatch.setattr(L, "structure", changed)


@pytest.mark.before_ear
def test_the_close_and_the_limit_come_from_the_structure(monkeypatch):
    assert "1 to 2 sentences" in sg.the_close()
    assert sg.the_sentence_limit() == "No sentence over 25 words."
    _structure(monkeypatch, min_sentences=2, max_sentences=3, max_sentence_words=20)
    assert "2 to 3 sentences" in sg.the_close()
    assert sg.the_sentence_limit() == "No sentence over 20 words."
    assert "2 to 3 sentences" in sg.roundup_how()
    assert "No sentence over 20 words." in sg.roundup_how()


def test_the_top_five_carries_the_one_close():
    assert sg.the_close(L.ROUNDUP) in sg.roundup_how()


def test_the_continuation_carries_the_one_close():
    text = sg.CONTINUE_INSTRUCTIONS.format(why="short", words=80,
                                           close=sg.the_close(), limit=sg.the_sentence_limit())
    assert sg.the_close() in text and sg.the_sentence_limit() in text
    assert "one or two sentences whose last line" not in text


def test_the_tandem_second_call_carries_the_one_close(monkeypatch):
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    plan = sg.plan_episode("what did the fed decide", 1.5)
    monkeypatch.setattr(gen, "_request_kwargs", lambda p, n: {
        "messages": [{"content": [{"type": "text", "text": "base"}]}]})
    reader = sg._ScriptReader(plan, None)
    kwargs = gen._continuation_kwargs(plan, None, ["It held."], reader)
    text = kwargs["messages"][0]["content"][-1]["text"]
    assert text.endswith(f"{sg.the_close()} {sg.the_sentence_limit()}")


def test_a_json_writer_puts_every_say_line_before_the_object():
    plan = sg.plan_episode("who is Sagapolutele", 1.5)
    structured = sg.build_prompt(dataclasses.replace(plan, structured=True))
    assert "before the JSON object - every one of them" in structured
    assert "immediately before the first" not in structured
    assert "immediately before the first" in sg.build_prompt(plan)   # prose unchanged
