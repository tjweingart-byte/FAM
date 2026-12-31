"""§1036 (`docs/BODY_STORYTELLING_PLAN.md`): the body in beats - built, off,
counted by the one contract, compared before it is adopted."""
from __future__ import annotations

import dataclasses
import json
import pathlib
import re

import pytest

import beat_rules as B
import config
import ear_rules as E
import episode_contract as C
import episode_intelligence as ei
import episode_length as L
import frame_rules as F
import script_generator as sg
import structured_script as S

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def beats():
    with E.using(True), F.using(False), B.using(True):
        yield


def _plan(kind="myfam"):
    return dataclasses.replace(sg.plan_episode("the eagles", 1.5, search=False),
                               length_mode="content_driven", length_kind=kind,
                               structured=L.structured_output(kind))


def _prompts():
    return [sg.system_prompt(), sg.system_prompt(True), E.reminder(),
            sg.build_prompt(sg.plan_episode("the eagles", 1.5, search=False)),
            *(sg.build_prompt(_plan(k)) for k in ("myfam", "roundup")),
            ei.build_structure_note(ei.Brief(structure="sports_preview"))]


# --- off ----------------------------------------------------------------------

def test_off_by_default_and_nothing_without_the_writing_for_the_ear(monkeypatch):
    monkeypatch.delenv("BODY_BEATS", raising=False)
    assert config.Settings().body_beats is False and not B.on()
    with E.using(False), B.using(True):
        assert not B.on() and sg.house_rules() is sg.SYSTEM_PROMPT


def test_off_no_writer_is_told_any_of_it():
    for text in _prompts():
        for said in ('"beats"', "which means", "Its beats", "let off", "old bridge"):
            assert said not in text
    assert "Each stands alone" in sg.build_prompt(_plan())


# --- what the writer is told --------------------------------------------------

def test_no_writer_is_told_a_paragraph_stands_alone(beats):
    """The line that asked for a list: cutting from the bottom only needs a
    paragraph never to lean on a later one."""
    for text in _prompts():
        assert "stands alone" not in text and "stands on its" not in text
    rules = sg.house_rules()
    assert "The body follows one angle" in rules and "list; causation is a story" in rules
    for old, _new in B.HOUSE:
        assert old in sg.SYSTEM_PROMPT


def test_the_beats_stay_after_the_nut_graf(beats):
    """Before the lede they would be about a second a tap waits for."""
    said = sg.build_prompt(_plan())
    shape = next(line for line in said.splitlines() if line.startswith('{"angle"'))
    assert re.findall(r'"(\w+)":', shape) == ["angle", "lede", "nut_graf", "beats", "body", "close"]
    assert "body_points" not in said and "- beats: never spoken" in said


def test_the_top_five_is_left_alone(beats):
    said = sg.build_prompt(_plan(L.ROUNDUP))
    with B.using(False):
        assert sg.build_prompt(_plan(L.ROUNDUP)) == said
    assert B.shape_note(ei.Brief(structure="breaking"), L.ROUNDUP) == ""


def test_an_order_only_where_the_plan_gives_one(beats):
    """The signed outline is untouched, and a shape the plan does not name is
    reported in the findings, not given an order."""
    assert set(B.ORDER) <= set(ei.STRUCTURES)
    for shape, text in ei.STRUCTURES.items():
        note = ei.build_structure_note(ei.Brief(structure=shape))
        assert text in note
        assert ("Its beats, in this order" in note) == (shape in B.ORDER)


def test_the_rhythm_is_loosened_in_the_body_alone(beats):
    """The owner, 12.31: "Loosen the body only"."""
    for old, new in B.RHYTHM_IN_THE_RULES:
        assert old in E._note() and new in E.note()
    assert "The body needs none" in E.reminder("myfam")
    assert E.reminder(L.ROUNDUP) != E.reminder("myfam")
    long_ = "They kept the line open all night because the pumps had failed and the river was still rising fast."
    assert 14 < L.count_words(long_) <= E.MAX_WORDS
    short = "Nobody left."
    script = C.Script(lede=["The river broke its banks.", short], nut_graf=["It reached the town.", short],
                      body=[[long_, long_, long_]], close=["The water is falling.", short])
    assert not {c for c, _m, _s in E.check(script, "myfam")} & {"ear_short", "ear_run"}
    assert {c for c, _m, _s in E.check(script, L.ROUNDUP)} >= {"ear_short", "ear_run"}
    with B.using(False):
        assert {c for c, _m, _s in E.check(script, "myfam")} >= {"ear_short", "ear_run"}
    tight = dataclasses.replace(script, lede=[long_, long_, long_])
    assert {c for c, _m, _s in E.check(tight, "myfam")} >= {"ear_short", "ear_run"}
    assert E.average_limit("myfam") == B.AVERAGE_WORDS and E.average_limit(L.ROUNDUP) == 14


# --- the examples ---------------------------------------------------------------

@pytest.mark.parametrize("framed", [False, True])
def test_the_examples_keep_the_rules_they_teach(beats, framed):
    with F.using(framed):
        shown = sg._in_beats(sg.FRAME_STRUCTURED_EXAMPLES if framed else sg.EAR_STRUCTURED_EXAMPLES)
        assert len(sg.BEAT_EXAMPLES) == len(shown) == 3
        for query, doc in shown:
            assert list(doc) == ["angle", "lede", "nut_graf", "beats", "body", "close"]
            assert len(doc["beats"]) == len(doc["body"]) and "which means" in " ".join(doc["beats"])
            stream = S.StructuredStream(L.structure("myfam"))
            stream.feed(json.dumps(doc))
            assert stream.points == doc["beats"]
            assert stream.violations() == [], query
        assert '"beats"' in sg.system_prompt(True) and "body_points" not in sg.system_prompt(True)


# --- the planning is never heard --------------------------------------------------

PLAN = "STAKES: Jackson is out; which means the Ravens lose their best runner."
SAID = ["The Bengals host the Ravens tonight.", "They have won 3 in a row.",
        "Baltimore has not lost there since 2021.", "Kickoff is at 8:15."]


def _read(text, plan=None, step=7):
    reader = sg._ScriptReader(plan or sg.plan_episode("the bengals", 1.5, search=False), None)
    out = []
    for at in range(0, len(text), step):
        out.extend(reader.feed(text[at:at + step]))
    return " ".join(str(s) for s in out + reader.finish())


@pytest.mark.parametrize("step", [1, 7, 10_000])
@pytest.mark.parametrize("planning", [
    f"<angle>Can the Bengals hold on? It is their season.</angle>\n<beats>\n{PLAN}\nEVIDENCE: home form.\n</beats>\n",
    f"<ANGLE>Can the Bengals hold on?</ANGLE>\n\n<beats>\n{PLAN}\n\nCAUSE: he is hurt. He sat out.\n</beats>\n\n",
    f"<angle>Can the Bengals hold on?\n\n<beats>\n{PLAN}\n\nCAUSE: he is hurt. He sat out.\n\n",   # never closed
    "<points>home form. the injury</points>",
])
@pytest.mark.parametrize("structured", [False, True])
def test_a_planning_tag_never_reaches_the_voice(beats, planning, step, structured):
    """The plan calls this blocking. Every word of the plan is dropped and
    every word of the episode is said, at a tap as ahead of one."""
    heard = _read(planning + "\n\n".join(SAID), _plan() if structured else None, step)
    for word in ("Jackson", "STAKES", "EVIDENCE", "CAUSE", "hurt", "sat out", "home form",
                 "hold on", "their season", "angle", "beats", "<", ">"):
        assert word not in heard, heard
    for sentence in SAID:
        assert sentence in heard


def test_the_last_gate_refuses_a_planning_tag():
    for text in ("<angle>The Bengals have to win.", "They have to win.</beats>", "<beats>CAUSE: he is out."):
        assert sg.speakable_sentence(text) == ("", sg.STRUCTURE_LEAK)
    # A spoken section's tag is taken off and its sentence said, as before.
    assert sg.speakable_sentence("<lede>The Bengals beat the Ravens at home.")[0] == "The Bengals beat the Ravens at home."


def test_text_with_no_planning_tag_is_untouched():
    tags = S.PlanningTags()
    text = "<<SAY: Nguyen = win>>\nIt fell < 5 percent. A <b>bold</b> claim, <an old one> too. <<TITLE: X>>"
    assert "".join(tags.feed(c) for c in text) + tags.finish() == text


def test_json_beats_are_read_and_kept_beside_what_was_written(beats):
    doc = {"angle": "Can they hold on?", "lede": "The Bengals host the Ravens tonight. It is loud.",
           "nut_graf": "They have won 3 in a row. They need 1 more.", "beats": [PLAN],
           "body": ["Baltimore has not lost there since 2021."], "close": "Kickoff is at 8:15."}
    stream = S.StructuredStream(L.structure("myfam"))
    said = stream.feed(json.dumps(doc)) + stream.finish()
    assert "Jackson" not in said and stream.points == [PLAN] and not stream.unknown
    assert stream.record()["plan"] == {"angle": "Can they hold on?", "beats": [PLAN]}
    assert "beats" in stream.as_json()
    with B.using(False):
        assert "plan" not in stream.record() and "body_points" in stream.as_json()
