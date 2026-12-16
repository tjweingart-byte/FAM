"""§921, the 12.15.26 episode-quality packet: an episode never speaks half a
sentence, and nothing that is not a sentence reaches the voice.

- P1.1: a script stopped at its word valve - on a stream, in the tandem, on
  a batched message - never speaks the unfinished sentence it stopped on; a
  writer that ended on its own without a full stop still has its last
  sentence said; the one-sentence rewrite is never spoken cut off.
- P1.4: `speakable_sentence`, the one gate in front of the voice.

No key, no model, no voice.
"""
from __future__ import annotations

import dataclasses
import asyncio
import types

import pytest

import pipeline_errors
import script_generator as sg
from script_generator import ScriptNotes

QUERY = "where did the indoor christmas tree begin"
LONG = " ".join(
    f"In the year fifteen {i} the town of Strasbourg kept a record of fir "
    "trees cut for the winter feast and sold at market." for i in range(1, 20))


@pytest.fixture(autouse=True)
def _fresh_errors(monkeypatch):
    monkeypatch.setattr(pipeline_errors, "FLUSH_SECONDS", 10 ** 9)
    pipeline_errors._PENDING.clear()
    yield
    pipeline_errors._PENDING.clear()


def _kinds():
    return {(r["stage"], r["kind"]) for r in pipeline_errors._PENDING}


def _plan():
    return sg.plan_episode(QUERY, 1.5)


def _whole(sentences):
    return all(sg._TERMINATED.search(s) for s in sentences)


# --- P1.1: the valve ---------------------------------------------------------

def test_the_valve_never_speaks_the_sentence_it_stopped_on(monkeypatch):
    # The word valve as it was (§921); with the close kept (§929) the valve
    # only stops reading - `test_close_reserve_929` holds that reader.
    monkeypatch.setattr(sg, "settings", dataclasses.replace(sg.settings, close_reserve=False))
    reader = sg._ScriptReader(_plan(), ScriptNotes())
    for i in range(0, len(LONG), 48):
        reader.feed(LONG[i:i + 48])
        if reader.over_budget:
            break
    assert reader.over_budget
    assert reader.finish() == []


def test_a_writer_that_ended_without_a_full_stop_is_still_heard():
    reader = sg._ScriptReader(_plan(), ScriptNotes())
    out = reader.feed("The tree came from Alsace. It reached London in the 1840s")
    out += reader.finish()
    assert out[-1] == "It reached London in the 1840s."


def test_a_script_cut_by_its_ceiling_still_drops_its_tail():
    reader = sg._ScriptReader(_plan(), ScriptNotes())
    out = reader.feed("The tree came from Alsace. Historians don't agree on who first dec")
    out += reader.finish(cut_off=True)
    assert out == ["The tree came from Alsace."]


class _Final:
    def __init__(self, stop="end_turn", text=""):
        self.stop_reason = stop
        self.usage = types.SimpleNamespace(input_tokens=100, output_tokens=50,
                                           cache_read_input_tokens=0,
                                           cache_creation_input_tokens=0)
        self.model = "claude-haiku-5-5"
        self.content = [types.SimpleNamespace(type="text", text=text)] if text else []


def _writer(text, stop="end_turn"):
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)

    class _Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        @property
        def text_stream(self):
            async def chunks():
                for i in range(0, len(text), 7):
                    yield text[i:i + 7]
            return chunks()

        async def get_final_message(self):
            return _Final(stop)

    gen.client = types.SimpleNamespace(messages=types.SimpleNamespace(
        stream=lambda **kw: _Stream()))
    return gen


def test_the_valve_on_a_stream_ends_on_a_whole_sentence(monkeypatch):
    # The word valve as it was (§921); with the close kept (§929) this script
    # is trimmed, not stopped - `test_close_reserve_929`.
    monkeypatch.setattr(sg, "settings", dataclasses.replace(sg.settings, close_reserve=False))
    gen = _writer(LONG)

    async def go():
        return [str(s) async for s in gen.stream_prepared(_plan(), ScriptNotes())]

    said = asyncio.run(go())
    assert said and _whole(said)
    assert ("writer", "stopped at its word valve") in _kinds()
    row = next(r for r in pipeline_errors._PENDING
               if r["kind"] == "stopped at its word valve")
    assert row["query"] == QUERY and "of about" in row["detail"]


def test_the_valve_on_a_batched_message_ends_on_a_whole_sentence():
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    said = gen.sentences_from_message(_plan(), ScriptNotes(), _Final(text=LONG))
    assert said and _whole(said)


def test_the_tandem_finish_reads_the_valve_the_same_way():
    # One line in `_ScriptReader.finish` covers the tandem's `finish` too:
    # it calls `reader.finish()` with no `cut_off` once the valve fired.
    source = open(sg.__file__, encoding="utf-8").read()
    assert "if cut_off or self.over_budget:" in source
    tandem = source[source.index("async def finish(stream_):"):]
    assert "tail = reader.finish()" in tandem[:900]


# --- P1.1: the one-sentence rewrite -------------------------------------------

class _Checker:
    def __init__(self):
        self.repairs = 0
        self.summary: dict = {}

    def nearest(self, _s):
        return []


def _repair(monkeypatch, reply_text, stop):
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    asked = []

    async def create(**kw):
        asked.append(kw)
        return _Final(stop, reply_text)

    gen.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    reader = types.SimpleNamespace(mclovin=_Checker(), recheck=lambda t: True,
                                   emitted_words=0)
    item = sg.Repair("Historians agree the Germans began it.", "dates", reader)
    from agents import supervisor_checks
    monkeypatch.setattr(supervisor_checks, "repair_prompt", lambda *a, **k: "rewrite")
    return asyncio.run(gen._repair(_plan(), ScriptNotes(), item)), asked


def test_a_rewrite_cut_at_its_ceiling_is_left_out(monkeypatch):
    text, asked = _repair(monkeypatch, "Historians don't agree on who first dec", "max_tokens")
    assert text == ""
    assert asked[0]["max_tokens"] >= 1000
    assert asked[0]["output_config"]["effort"]


def test_a_rewrite_with_no_end_is_left_out(monkeypatch):
    text, _ = _repair(monkeypatch, "Historians don't agree on who first dec", "end_turn")
    assert text == ""


def test_a_whole_rewrite_is_said(monkeypatch):
    text, _ = _repair(monkeypatch, "Historians do not agree on who decorated the first tree.",
                      "end_turn")
    assert text == "Historians do not agree on who decorated the first tree."


# --- P1.4: the gate in front of the voice ------------------------------------

@pytest.mark.parametrize("sentence", [
    "],. :.", ",. : [.", "In the year fifteen 15 the town of St",
    "Historians don't agree on who first dec", "<<TITLE: x>>", "  ",
])
def test_what_is_not_a_sentence_never_reaches_the_voice(sentence):
    assert sg.speakable_sentence(sentence)[0] == ""


def test_a_remnant_is_mended_when_a_sentence_is_left():
    kept, why = sg.speakable_sentence(
        "SAY: Sélestat = say-lay-STAH Strasbourg Cathedral raised a tree in 1539.")
    assert kept == "Strasbourg Cathedral raised a tree in 1539." and why


@pytest.mark.parametrize("sentence", [
    "The Eagles won 24-17.", 'He said "Go."', "Why now?", "Rates fell 0.25%.",
    "It rose (again).", "No. 1 Ohio State lost.",
])
def test_a_sentence_passes_untouched(sentence):
    assert sg.speakable_sentence(sentence) == (sentence, "")


def test_the_gate_records_what_it_kept_from_the_voice():
    assert sg._gate("],. :.", _plan()) == ""
    assert ("writer", "a sentence that was not speech was kept from the voice") in _kinds()
