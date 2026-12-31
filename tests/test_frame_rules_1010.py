"""§1010 (`docs/EPISODE_STRUCTURE_PLAN.md`): how an episode opens and lands -
built, off, counted by the one contract, compared before it is adopted."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import pathlib
import re
import sys

import pytest

import config
import ear_rules as E
import episode_contract as C
import episode_intelligence as ei
import episode_length as L
import frame_rules as F
import script_generator as sg
import structured_script as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.append(os.path.join(ROOT, "tools"))

import length_eval  # noqa: E402


@pytest.fixture
def frame():
    with E.using(True), F.using(True):
        yield


def _plan(kind="myfam"):
    return dataclasses.replace(sg.plan_episode("the eagles", 1.5, search=False),
                               length_mode="content_driven", length_kind=kind,
                               structured=L.structured_output(kind))


def _script(**parts):
    base = dict(lede=["The Eagles beat the Giants on Sunday.", "It wasn't close."],
                nut_graf=["That puts them first in the East.", "But Dallas is one win behind."],
                body=[["The defence held the Giants to 61 rushing yards.", "Nobody ran on them."]],
                close=["Everything the Eagles built this year now comes down to one game with Dallas.",
                       "They only have to win it."])
    base.update(parts)
    return C.Script(**base)


def _codes(kind="myfam", **parts):
    return C.codes(C.check(_script(**parts), kind))


# --- off ----------------------------------------------------------------------

def test_off_by_default_and_nothing_without_the_writing_for_the_ear(monkeypatch):
    monkeypatch.delenv("STORY_FRAME", raising=False)
    assert config.Settings().story_frame is False and not F.on()
    with E.using(False), F.using(True):
        assert not F.on() and sg.house_rules() is sg.SYSTEM_PROMPT


def test_off_no_writer_is_told_any_of_it():
    texts = [sg.system_prompt(), sg.system_prompt(True),
             sg.build_prompt(sg.plan_episode("the eagles", 1.5, search=False)),
             *(sg.build_prompt(_plan(k)) for k in ("myfam", "roundup")),
             ei.build_structure_note(ei.Brief(structure="breaking"))]
    for text in texts:
        for said in ("pays off the lede", "is a promise", "For this one", "Yours included.\n\nThe Fed is"):
            assert said not in text
    assert "a close that repeats the lede is a recap" in sg.build_prompt(_plan())
    weak = _codes(close=["They play Dallas next.", "Holiday trading is thin."])
    assert not set(weak) & set(F.CODES)


# --- on: one close, said the same everywhere --------------------------------------

def test_every_writer_is_given_the_same_close(frame):
    said = F.close_what()
    for text in (sg.house_rules(), sg.build_prompt(_plan()),
                 sg.build_prompt(sg.plan_episode("the eagles", 1.5, search=False)),
                 sg.the_close("search"), sg.the_close("myfam")):
        assert text.count(said) == 1
        assert "a close that repeats the lede is a recap" not in text
        assert sg.CLOSE_WHAT not in text and "most\n  concrete thing you have" not in text
    assert sg.system_prompt() == sg.system_prompt()                 # one cached block


def test_the_top_five_keeps_its_own_close(frame):
    assert sg.CLOSE_WHAT in sg.the_close(L.ROUNDUP)
    assert F.shape_note("breaking", L.ROUNDUP) == ""
    assert not set(_codes(L.ROUNDUP, close=["That's five."])) & {
        "frame_close_count", "frame_landing_words", "frame_callback"}


def test_the_last_line_is_not_asked_for_a_new_fact(frame):
    """The short sentence a part must have "carries a fact"; the last line has
    none to carry, and the writer was asked for both."""
    assert "instead of giving a new fact" in E.reminder()
    with F.using(False):
        assert "instead of giving a new fact" not in E.reminder()


def test_every_signed_shape_has_its_opening_and_close(frame):
    assert set(F.MENU) == {s for s, text in ei.STRUCTURES.items() if text}
    for shape, text in ei.STRUCTURES.items():
        note = ei.build_structure_note(ei.Brief(structure=shape))
        assert text in note                                         # signed words, untouched
        assert ("For this one" in note) == bool(text)


def test_the_phrase_list_is_what_the_writer_is_told(frame):
    rules = sg.house_rules()
    for name in ("lede", "close"):
        for phrase in F.PHRASES[name]:
            assert f'"{phrase}"' in rules


# --- the examples -----------------------------------------------------------------

def test_the_examples_keep_the_rules_they_teach(frame):
    assert len(sg.FRAME_EXAMPLES) == len(sg.EAR_EXAMPLES)
    assert sg.system_prompt().count("<example query=") == len(sg.FRAME_EXAMPLES)
    closes = []
    for query, text, _minutes in sg.FRAME_EXAMPLES:
        script = C.from_prose(text)
        found = [v for v in C.check(script) if v.code != "body_room"]
        assert script.framed and not found, (query, found)
        assert 9.5 <= E.average(script.sentences()) <= 12.5, query
        assert F.measure(script)["turn"], query
        closes.append(script.close[0])
    for query, doc in sg.FRAME_STRUCTURED_EXAMPLES:
        stream = S.StructuredStream(L.structure("myfam"))
        stream.feed(json.dumps(doc))
        assert stream.violations() == [], query
    # Matched closely, so one habit in all of them would be every ending.
    assert sum(c.startswith("So ") for c in closes) <= 1


def test_the_examples_add_no_figure_to_the_ear_ones():
    def printed(text):
        return set(re.findall(r"\d[\d,.]*\d|\d", text))

    ear = {q: t for q, t, _m in sg.EAR_EXAMPLES}
    for query, text, _minutes in sg.FRAME_EXAMPLES:
        assert printed(text) <= printed(ear[query] + " " + query), query


# --- what code counts ---------------------------------------------------------------

def test_a_good_frame_is_clean(frame):
    assert _codes() == {}


@pytest.mark.parametrize("parts,code", [
    (dict(lede=["The Eagles beat the Giants on Sunday in a game that was over well before "
                "the half and never got any closer after it.", "Nobody blinked."]), "frame_lede_first"),
    (dict(lede=["The Eagles beat the Giants on Sunday."] * 1 + [
        "It was cold and it was loud and the home crowd had been there since the morning.",
        "The stands were still full when the fourth quarter began."]), "frame_lede_words"),
    (dict(lede=["The Eagles beat the Giants 24-17 on Sunday.", "It was their 11 in a row."]),
     "frame_lede_figures"),
    (dict(lede=["So the Eagles beat the Giants on Sunday.", "It wasn't close."]), "frame_lede_phrase"),
    (dict(close=["The Eagles only have to win once more."]), "frame_close_count"),
    (dict(close=["It all comes down to one game for the Eagles.", "Just one."]), "frame_landing_words"),
    (dict(close=["It all comes down to one game for the Eagles.", "Dallas is the team to look at."]),
     "frame_landing_end"),
    (dict(close=["It all comes down to one game for the Eagles.", "Dallas has won 9 of them."]),
     "frame_landing_figure"),
    (dict(close=["Holiday trading is usually thin this week.", "Most desks are already empty."]),
     "frame_callback"),
    (dict(close=["At the end of the day, the Eagles are first.", "Nobody can catch them."]),
     "frame_close_phrase"),
    (dict(close=["It all comes down to one game for the Eagles.", "They are first, for now."]),
     "frame_close_phrase"),
])
def test_each_rule_is_counted(frame, parts, code):
    assert code in _codes(**parts)


def test_december_s_flat_endings(frame):
    """Two of the endings the owner's complaint is about."""
    assert "frame_callback" in _codes(close=["Christmas Day brings Miami.", "It's a noon start there."])
    assert _codes(close=["Holiday trading is thin."])["frame_close_count"] == 1


def test_a_callback_is_not_a_retelling_and_a_recap_still_is(frame):
    again = ["The Eagles held the Giants to 61 rushing yards on Sunday at home.",
             "They only have to win it."]
    body = [["The Eagles held the Giants to 61 rushing yards on Sunday at home."]]
    assert "repeat" in _codes(body=body, close=again)
    assert "repeat" not in _codes()


def test_the_data_credit_is_not_the_last_line(frame):
    close = _script().close + ["Market data powered by Tiingo."]
    assert not set(_codes(close=close)) & {"frame_close_count", "frame_landing_words"}


def test_the_turn_is_counted_and_never_asked_for(frame):
    flat = _script(nut_graf=["That puts them first in the East.", "Dallas is second."],
                   close=["Everything the Eagles built comes down to one game with Dallas.",
                          "They have to win it."])
    assert F.measure(flat)["turn"] is False
    assert C.check(flat, "myfam") == []


# --- the comparison -----------------------------------------------------------------

class _Gen:
    def __init__(self):
        self.asked, self.prepared = [], 0

    async def prepare(self, plan, notes):
        self.prepared += 1
        return plan

    async def _with_length(self, plan, notes):
        return plan

    async def stream_prepared(self, plan, notes):
        self.asked.append((E.on(), F.on()))
        for sentence in ("They won on Sunday.", sg.SectionStart("That puts them first."),
                         "Dallas is second.", sg.SectionStart("They play Dallas next.")):
            yield sentence


def test_the_frame_arm_writes_both_ways_from_one_retrieval():
    gen = _Gen()
    row = asyncio.run(length_eval.frame_one(gen, "myfam", "the eagles"))
    assert gen.prepared == 1 and gen.asked == [(True, False), (True, True)]
    assert "frame_close_count" in row["now"]["frame"]["broken"], "both are counted the same"
    report = "\n".join(length_eval.frame_report([row, {"question": "x", "error": "Boom"}]))
    assert "broke `frame_close_count` | 1 | 1" in report and "Failed: Boom" in report
    assert not F.on()
    ear = _Gen()
    asyncio.run(length_eval.ear_one(ear, "myfam", "the eagles"))
    assert ear.asked == [(False, False), (True, False)]
