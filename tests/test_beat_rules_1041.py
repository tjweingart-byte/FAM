"""§1041 (`docs/BODY_STORYTELLING_PLAN.md`): the body in beats - built, off,
counted by the one contract, compared before it is adopted."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import time
import pathlib
import os
import re
import sys

import pytest

import beat_rules as B
import config
import ear_rules as E
import episode_contract as C
import episode_intelligence as ei
import episode_length as L
import frame_rules as F
import script_edits as X
import script_generator as sg
import structured_script as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.append(os.path.join(ROOT, "tools"))

import length_eval  # noqa: E402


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
    for text in (sg.system_prompt(True), sg.build_prompt(_plan())):
        assert "stands alone" not in text and "stands on its" not in text
    rules = sg.house_rules(True)
    assert "The body follows one angle" in rules and "list; causation is a story" in rules
    for old, _new in B.HOUSE:
        assert old in sg.SYSTEM_PROMPT


def test_a_search_is_told_exactly_what_it_was(beats):
    """It plans nothing before it speaks, and all three searches in the first
    comparison came out worse."""
    def told():
        return [sg.system_prompt(), E.reminder(), sg.selected_structure(300),
                sg.build_prompt(sg.plan_episode("the eagles", 1.5, search=False)),
                ei.build_structure_note(ei.Brief(structure="explainer")),
                L.structure("search"), C.check(LISTED, "search")]

    on = told()
    with B.using(False):
        assert told() == on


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
        note = ei.build_structure_note(ei.Brief(structure=shape), "myfam")
        assert text in note
        assert ("Its beats, in this order" in note) == (shape in B.ORDER)


def test_the_rhythm_is_loosened_in_the_body_alone(beats):
    """The owner, 12.31: "Loosen the body only"."""
    for old, new in B.RHYTHM_IN_THE_RULES:
        assert old in E._note() and new in E.note(True) and new not in E.note()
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


@pytest.mark.parametrize("step", [1, 7, 10_000])
@pytest.mark.parametrize("text", [
    "<angle>Can the Bengals hold on?\n" + "\n".join(SAID),
    "<angle>Can the Bengals hold on? " + " ".join(SAID),
    "<points>\n- home form\n- the injury\n" + "\n".join(SAID),
    f"<beats>\n{PLAN}\nCAUSE: he is hurt.\n" + "\n".join(SAID),
    "<angle>Can the Bengals hold on? " + " ".join(SAID) + " It is loud there tonight." * 80,
])
def test_a_tag_nobody_closed_never_costs_the_episode(text, step):
    """An outside review's: each of these came out empty."""
    heard = _read(text, None, step)
    assert "hold on" not in heard and "home form" not in heard and "hurt" not in heard, heard
    for sentence in SAID:
        assert sentence in heard, heard


@pytest.mark.parametrize("step", [1, 7, 10_000])
def test_a_tag_inside_the_json_answer_costs_its_own_sentence_at_most(step):
    doc = {"angle": "Can they?", "lede": "<angle>Can they hold on? " + SAID[0], "nut_graf": SAID[1] + " They need 1.",
           "body_points": ["home form"], "body": ["<points>It is loud. " + SAID[2]], "close": SAID[3]}
    for before in ("", "<angle>Can they hold on?\n", "<angle>Can they hold on?\n\n"):
        heard = _read(before + json.dumps(doc), _plan(), step)
        assert "hold on" not in heard and "<" not in heard
        for sentence in SAID:
            assert sentence in heard, heard


def test_a_tag_in_the_middle_of_a_sentence_is_text():
    text = "The team scores <points> on every drive tonight. They have won 3 in a row."
    tags = S.PlanningTags()
    assert "".join(tags.feed(c) for c in text) + tags.finish() == text


def test_a_quotation_after_a_name_is_still_speech():
    assert not S.leaks_structure('Three songs lead the chart, "Golden": "it is loud," said one fan.')
    assert S.leaks_structure("<ANGLE>Can they hold on?")


def test_a_list_of_capitals_is_read_at_once():
    began = time.perf_counter()
    B.surnames(["The bill funds " + ", ".join(["FEMAFEMAFEMAFEMAFEMA"] * 40) + "."])
    assert time.perf_counter() - began < 1


@pytest.mark.parametrize("limits", [None, [], 3, {"beats": 3}, {"beats": [1]}, {"beats": ["a", "b"]},
                                    {"average_words": "17"}, {"unlinked_run": True}])
def test_a_slip_in_the_file_costs_a_limit_and_never_the_app(limits):
    shipped = {"beats": [2, 3], "average_words": 17, "unlinked_run": 3}
    assert B._limits(shipped, limits) == shipped
    assert B._limits(shipped, {"beats": [1, 2]})["beats"] == [1, 2]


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


# --- what code counts ---------------------------------------------------------------

#: The lines the plan quotes from the Bengals preview, in the order it gives
#: them, with an opening and a close made of what it says those did. The whole
#: script is not in the repository.
LISTED = C.Script(
    lede=["The Cincinnati Bengals host the Baltimore Ravens at Paycor Stadium tonight at 8:15 Eastern.",
          "They can win the division."],
    nut_graf=["A win tonight settles it with a week to spare.", "Baltimore is already out."],
    body=[["Joe Burrow has 36 touchdown passes this season.",
           "Baltimore beat Cleveland 23 to 20 last Sunday, and it was their first win in a long stretch."],
          ["Jacoby Brissett has thrown 12 interceptions.",
           "Lamar Jackson is listed on injured reserve.",
           "Bozeman, Cedric Johnson and Shemar Stewart are all listed out for the Bengals.",
           "It is Week 17, and the game has not been played yet."]],
    close=["Kickoff is at 8:15 at Paycor Stadium."])

#: The plan's own rewrite, word for word.
TOLD = """The Cincinnati Bengals can wrap up the division tonight. They host the Baltimore Ravens at Paycor Stadium in Week 17, with kickoff at 8:15 Eastern.

Cincinnati comes in as the AFC's fourth seed, and a win puts the division in hand with a week to spare. Baltimore, at 5-9-1, is already eliminated, so the only thing the Ravens can win tonight is the role of spoiler.

The matchup tilts toward the home team. Joe Burrow has thrown 36 touchdown passes this season, and he faces a Ravens side without Lamar Jackson, who is on injured reserve. In his place, Jacoby Brissett has thrown 12 interceptions, and those are the openings Cincinnati's defense will be hunting.

But the Bengals are not at full strength either: Bozeman, Cedric Johnson and Shemar Stewart are all listed out. And Baltimore does not arrive flat, after beating Cleveland 23-20 last Sunday.

So the Bengals are favored, and the division is theirs to take. The question is whether a shorthanded Cincinnati can finish the job against a rival with nothing left to lose."""


def _codes(script, kind="myfam"):
    return {v.code for v in C.check(script, kind)}


def test_the_bengals_script_fails_and_its_rewrite_does_not(beats):
    assert set(B.CODES) - {"beat_count", "beat_again"} <= _codes(LISTED)
    assert set(B.warnings(LISTED, "myfam")) == {"beat_switches", "beat_surname"}
    told = C.from_prose(TOLD)
    assert not _codes(told) & set(B.CODES)
    assert B.warnings(told, "myfam") == ["beat_surname"], "Bozeman has no first name there either"
    with B.using(False):
        assert not _codes(LISTED) & set(B.CODES)


def test_a_topics_top_five_is_not_held_to_it(beats):
    assert not _codes(LISTED, L.ROUNDUP) & set(B.CODES)
    assert B.warnings(LISTED, L.ROUNDUP) == []


@pytest.mark.parametrize("before,after,linked", [
    ("The council closed the bridge.", "The bridge carried 9 buses an hour.", True),
    ("The council closed the bridge.", "It carried 9 buses an hour.", True),
    ("The council closed the bridge.", "So buses go round.", True),
    ("Heavy rain fell on the camps.", "Flooding hit them.", True),
    ("Some were riskier.", "The risk was hard to see.", True),
    ("The council closed the bridge.", "Two days later the river froze.", True),
    ("Terms were not disclosed.", "Boston has not lost a game this month.", False),
    ("Boston has not lost a game this month.", "Christmas Day is Friday.", False),
])
def test_what_counts_as_following(before, after, linked):
    assert B.linked(before, after) is linked


def test_three_unlinked_joins_running_are_a_list_and_two_are_not():
    body = ["Rain fell on Leeds.", "Terms were not disclosed.", "Christmas Day is Friday.",
            "Boston plays Miami."]
    assert B.unlinked_runs(body) == [body]
    assert B.unlinked_runs(body[:3]) == []
    assert B.unlinked_runs(body[:2] + ["So nobody went.", "Boston plays Miami."]) == []


def test_a_figure_time_or_venue_given_twice():
    def again(lede, close):
        return [w for _s, w in B.said_again(C.Script(lede=[lede], close=[close]))]

    assert again("They won 24-17.", "It was 24-17.") == ["24-17"]
    assert again("It starts at 8:15.", "Be there by 8:15.") == ["8:15"]
    assert again("They play at Paycor Stadium.", "Paycor Stadium is full.") == ["Paycor Stadium"]
    assert again("The Fed met on December 9.", "It took effect on December 9.") == ["9"]
    # A name and a year are not figures given twice.
    assert again("Voyager 1 went quiet in 2025.", "By 2025 Voyager 1 was old.") == []
    assert again("They won 24-17.", "They play Dallas next.") == []


@pytest.mark.parametrize("before,after,again", [
    # The first comparison's own, which `repeat` was too short-sighted to see.
    ("Their next game is Friday at Utah.", "The next one is Friday at Utah.", True),
    ("Trump is also weighing renewed strikes on Iran.",
     "Now Trump is weighing renewed strikes on Iran, and Israel has gone on high alert.", True),
    ("Joe Milton's season ended with an ankle injury.", "Jalen Hurts is on injured reserve.", False),
    ("The Boston Celtics beat the Chicago Bulls.", "The Boston Celtics are first in the East.", False),
])
def test_a_short_sentence_said_twice(beats, before, after, again):
    script = C.Script(lede=["It rained on Leeds."], nut_graf=[before], body=[[after]], close=["It stopped."])
    assert ("beat_again" in _codes(script)) is again


def test_a_beat_is_three_sentences_and_a_body_two_or_three_beats(beats):
    said = sg.build_prompt(_plan())
    assert "1 to 3 sentences" in said and "Aim for about 80 words in all" in said
    assert "about 170 words for the whole episode" in said
    assert L.structure("myfam").paragraph_sentences == (1, 3)
    with B.using(False):
        assert L.structure("myfam").paragraph_sentences == (1, 5)


def test_too_many_beats(beats):
    four = C.Script(lede=["It rained."], nut_graf=["It mattered."], close=["It stopped."],
                    body=[["It rained on Monday."]] * 4)
    assert "beat_count" in _codes(four, "myfam")


def test_the_phrases_and_limits_are_read_from_the_config():
    data = json.loads((ROOT / "beat_rules.json").read_text())
    assert tuple(data["limits"]["beats"]) == B.BEATS
    assert data["limits"]["average_words"] == B.AVERAGE_WORDS
    for name in ("vague", "meta"):
        for phrase in data[name]:
            assert B.held(f"We saw {phrase} there.") and phrase == phrase.lower()
    assert B.held("The long stretches of road were empty.") == ""


def test_what_is_only_guessed_is_never_asked_for(beats):
    assert not set(B.WARNINGS) & set(B.CODES)
    stream = S.StructuredStream(L.structure("myfam"))
    stream = stream.holding({"lede": " ".join(LISTED.lede), "nut_graf": " ".join(LISTED.nut_graf),
                             "close": " ".join(LISTED.close)}, [" ".join(p) for p in LISTED.body])
    stream.mode = "post"
    assert "beat_surname" in stream.record()["beat_warnings"]
    assert "beat_unlinked" in stream.record()["contract"]


def test_the_long_examples_are_not_lists(beats):
    """One run in the five-minute one: two names for the same money."""
    found = [q for q, text, _m in sg.EAR_EXAMPLES + sg.FRAME_EXAMPLES
             for v in C.check(C.from_prose(text), "myfam")
             if v.code in ("beat_unlinked", "beat_again", "beat_phrase", "beat_close_figure")]
    assert set(found) <= {"what caused the 2008 financial crisis"} and len(found) <= 2


# --- the one rewrite ------------------------------------------------------------------

def _stream(script):
    stream = S.StructuredStream(L.structure("myfam")).holding(
        {n: " ".join(script.part(n)) for n in ("lede", "nut_graf", "close")},
        [" ".join(p) for p in script.body])
    stream.mode = "post"
    return stream


def test_the_rewrite_is_told_what_to_join_by_number(beats):
    asked = X.ask(_stream(LISTED))
    assert re.search(r"- BODY \d to BODY \d do not follow from each other", asked)
    assert "- CLOSE 1 gives a figure, time or place the lede gave" in asked
    assert "BODY 2" in asked and "a long stretch" in asked
    assert B.JOINING in asked and "The body has no sentence of" not in asked
    with B.using(False):
        assert "do not follow" not in X.ask(_stream(LISTED)) and B.JOINING not in X.ask(_stream(LISTED))


def test_a_rewrite_never_adds_a_cause(beats):
    """The plan's section 3: no new facts. "Joined" with a because, two true
    sentences make a claim nobody reported."""
    script = _stream(LISTED).contract_script()
    edits = {("BODY", 3): "Jacoby Brissett starts because Lamar Jackson is hurt.",
             ("BODY", 4): "Jackson is on injured reserve, so Baltimore will struggle.",
             ("BODY", 5): "The Bengals are without Bozeman, Cedric Johnson and Shemar Stewart."}
    kept, out = X.allowed(edits, script, "")
    assert set(kept) == {("BODY", 5)}
    assert sum("a cause the script did not give" in why for why in out) == 2
    with B.using(False):
        assert len(X.allowed(edits, script, "")[0]) == 3
    assert not B.claims_a_cause("He left because it rained.", "It rained, so he left.")
    assert not B.claims_a_cause("They have won 9.", "They have won 9 so far.")


def test_edits_that_join_the_list_are_put_in(beats):
    answer = "\n".join([
        "BODY 2: Burrow faces a Baltimore side that beat Cleveland 23-20 last Sunday.",
        "BODY 3: Jacoby Brissett starts for Baltimore, and he has thrown 12 interceptions.",
        "BODY 4: CUT", "BODY 6: CUT", "CLOSE 1: They only have to win it."])
    before = _stream(LISTED)
    after, record = X.rewritten(before, answer, "23-20")
    assert after is not None and record["kept"] >= 3, record
    left = {v.code for v in C.check(after.contract_script(), "myfam")}
    assert not left & {"beat_unlinked", "beat_close_figure", "beat_phrase"}
    assert len(after.violations()) < len(before.violations())


def test_a_beat_too_many_is_cut_whole(beats):
    script = C.Script(lede=["It rained on Leeds.", "Nobody left."], nut_graf=["The river rose.", "It is still rising."],
                      body=[["The river reached the bridge.", "It closed at noon."], ["The trains stopped."],
                            ["The schools shut."], ["The market moved.", "It opens on Friday."]],
                      close=["The rain is easing.", "The river is not."])
    asked = X.ask(_stream(script))
    assert "BODY 5 to BODY 6 are one beat too many" in asked
    after, _record = X.rewritten(_stream(script), "BODY 5: CUT\nBODY 6: CUT", "")
    assert len(after.contract_script().body) == 3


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
        self.asked.append((E.on(), F.on(), B.on()))
        for sentence in ("They won on Sunday.", sg.SectionStart("That puts them first."),
                         "Dallas is second.", sg.SectionStart("Rain fell on Leeds."),
                         "Terms were not disclosed.", "Christmas Day is Friday.", "Boston plays Miami.",
                         sg.SectionStart("They play Dallas next.")):
            yield sentence


def test_the_beats_arm_writes_both_ways_from_one_retrieval():
    gen = _Gen()
    row = asyncio.run(length_eval.beats_one(gen, "myfam", "the eagles"))
    assert gen.prepared == 1 and gen.asked == [(True, False, False), (True, False, True)]
    assert row["now"]["beats"]["broken"] == ["beat_unlinked"], "both are counted the same"
    report = "\n".join(length_eval.beats_report([row, {"question": "x", "error": "Boom"}]))
    assert "broke `beat_unlinked` | 1 | 1" in report and "Failed: Boom" in report
    assert not B.on()


def test_the_beats_arm_leaves_the_searches_out():
    source = (ROOT / "tools" / "length_eval.py").read_text()
    assert 'arm not in ("rewrites", "beats") or t[0] != "search"' in source
