"""The writers' room trial (PROBLEMS.md §988): `tools/writers_room.py` and
`tools/editor_eval.py --room`, with a stand-in for the model. No key."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import pathlib
import re
import sys
from types import SimpleNamespace as NS

import pytest

import episode_length as L
import script_generator as sg

#: The trial was run on the writing as it was before §981.
pytestmark = pytest.mark.before_ear

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _tool(name):
    spec = importlib.util.spec_from_file_location(f"{name}_982", ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


R = _tool("writers_room")
E = _tool("editor_eval")

EVIDENCE = """SOURCE 1
Title: Eagles beat Giants
Published: 2026-12-20
Source type: wire
Key evidence:
The Eagles beat the Giants 24-17 on Sunday. It was their fifth straight win. The defence held the Giants to 61 rushing yards.

SOURCE 2
Title: The run-in
Published: 2026-12-20
Source type: wire
Key evidence:
One more win clinches the division for Philadelphia. They play Dallas on December 27. Philadelphia's last three games are at home.
"""

DOC = {"angle": "The win puts them top of the division.",
       "lede": "Philadelphia won again on Sunday. It was a fifth straight win.",
       "nut_graf": "That puts the team first in the East. One more win clinches the division.",
       "body_points": ["the defence", "the schedule"],
       "body": ["The defence stopped the run all afternoon. New York never led.",
                "The last three games are all at home."],
       "close": "Dallas comes to town on December 27."}
FIXED = dict(DOC, nut_graf="First place in the East is theirs. One more win clinches the division.")

PITCHES = """[PITCH 1]
ANGLE: The defence is why they are winning (P1.3)
WHY NOW: a fifth straight win (P1.2)
LEDE: Philadelphia won again on Sunday, and the defence did it.
KEY NUMBER: 61 rushing yards (P1.3)
BEATS: the run was stopped (P1.3) / the streak (P1.2, P9.9) / one win from the title (P2.1)
CUT: the Giants' season

**[PITCH 2]**
ANGLE: The division is one win away
WHY NOW: Sunday's result (P1.1)
LEDE: One more win and it is over.
KEY NUMBER: five in a row (P1.2)
BEATS:
- the result (P1.1)
- what is left (P2.3)
CUT: nothing

[PITCH 3]
ANGLE: A story with nothing behind it
WHY NOW: nothing
LEDE: Something is happening.
KEY NUMBER: none
BEATS: an idea with no number
CUT: everything"""


class _Usage:
    input_tokens = 1000
    output_tokens = 100
    cache_creation_input_tokens = 0
    cache_read_input_tokens = 0


class Client:
    """Answers each stage by what it was asked. `say` overrides a stage's
    answer: a string, a list used in turn, or an exception."""

    def __init__(self, **say):
        self.say = {"pitch": PITCHES, "pick": "PICK: 2\nSHARPEN: Say what clinching means.",
                    "ear": "PASS", "facts": "PASS", "writer": json.dumps(DOC),
                    "revise": json.dumps(FIXED), "plan": "{}", **say}
        self.asked = []
        self.messages = self

    def _stage(self, kw):
        system = kw["system"] if isinstance(kw["system"], str) else ""
        content = kw["messages"][0]["content"]
        for stage, text in (("pitch", R.PITCH), ("pick", R.PICK), ("ear", R.EAR),
                            ("facts", R.FACTS)):
            if system == text:
                return stage, content
        return ("revise" if "You wrote this FAM episode" in str(content) else "plan"), content

    def _answer(self, stage):
        said = self.say[stage]
        if isinstance(said, list):
            said = said.pop(0)
        if isinstance(said, Exception):
            raise said
        return said

    async def create(self, **kw):
        stage, content = self._stage(kw)
        self.asked.append((stage, content))
        return NS(content=[NS(type="text", text=self._answer(stage))], usage=_Usage(),
                  stop_reason="end_turn")

    def stream(self, **kw):
        text = self._answer("writer")
        self.asked.append(("writer", str(kw["messages"][0]["content"])))

        class Stream:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            @property
            def text_stream(self):
                async def go():
                    for i in range(0, len(text), 40):
                        yield text[i:i + 40]
                return go()

            async def __aiter__(self):
                for i in range(0, len(text), 40):
                    yield NS(type="content_block_delta",
                             delta=NS(type="text_delta", text=text[i:i + 40]))

            async def get_final_message(self):
                return NS(content=[NS(type="text", text=text)], usage=_Usage(),
                          stop_reason="end_turn", model="claude-haiku-5-5")
        return Stream()

    def stages(self):
        return [s for s, _ in self.asked]


def _generator(client):
    gen = sg.ScriptGenerator(api_key="x")
    gen.client = client
    return gen


def _plan():
    import dataclasses

    return dataclasses.replace(
        sg.plan_episode("how are the Philadelphia Eagles doing this season", 1.5, search=False),
        evidence=EVIDENCE)


def _write(**say):
    client = Client(**say)
    return asyncio.run(R.write(_generator(client), _plan())), client


# ------------------------------------------------------------- what is read
def test_the_sheet_numbers_both_sources():
    text, facts = R.fact_sheet(_plan())
    assert facts["P1.1"].startswith("The Eagles beat the Giants 24-17")
    assert "[P2.2] They play Dallas on December 27." in text


def test_a_sheet_is_longer_than_shakespeares_and_puts_his_limit_back():
    from agents import editor

    before = editor.SENTENCES_PER_SOURCE
    import dataclasses
    long = "SOURCE 1\nTitle: t\nPublished: 2026-12-20\nKey evidence:\n" + " ".join(
        f"Team number {i} played on that day." for i in range(30))
    _, facts = R.fact_sheet(dataclasses.replace(_plan(), evidence=long))
    assert len(facts) == 30 and editor.SENTENCES_PER_SOURCE == before


def test_pitches_keep_only_beats_that_rest_on_the_sheet():
    _, facts = R.fact_sheet(_plan())
    pitches = R.read_pitches(PITCHES, facts)
    assert [p["angle"][:12] for p in pitches] == ["The defence ", "The division"]
    assert pitches[0]["beats"][1] == ("the streak", ["P1.2"])     # P9.9 is nothing
    assert [b for b, _ in pitches[1]["beats"]] == ["the result", "what is left"]


def test_the_writer_never_sees_a_sheet_number():
    _, facts = R.fact_sheet(_plan())
    block = R.pitch_block(R.read_pitches(PITCHES, facts)[0], "Say why (P1.1).", facts)
    assert not re.search(r"\b[PA]\d+\.\d+", block), block
    assert "- The defence held the Giants to 61 rushing yards." in block


def test_a_note_must_name_a_sentence_that_is_there():
    parts = {"lede": ["One."], "nut_graf": [], "body": ["Two.", "Three."], "close": ["Four."]}
    notes, unread = R.read_notes(
        "BLOCKER | BODY:2 | E4 | the source comes last\n"
        "- suggest | lede:1 | E3 | stiff\n"
        "BLOCKER | BODY:9 | E4 | no such sentence\n"
        "Here are my notes.\n\nPASS", parts, "ear")
    assert [(n.level, n.part, n.sentence) for n in notes] == [
        ("BLOCKER", "body", "Three."), ("SUGGEST", "lede", "One.")]
    assert unread == 2


# ------------------------------------------------------------- the three arms
def test_nothing_to_fix_leaves_todays_script_word_for_word():
    out, client = _write()
    assert out["today"]["sentences"][0] == "Philadelphia won again on Sunday."
    assert out["today_notes"]["sentences"] == out["today"]["sentences"]
    assert out["today_notes"]["unchanged"]
    assert "revise" not in client.stages()
    assert out["today_notes"]["dollars"] > out["today"]["dollars"], "the editors were paid"


def test_a_suggestion_alone_never_starts_a_rewrite():
    out, client = _write(ear="SUGGEST | NUT:1 | E3 | a little stiff")
    assert "revise" not in client.stages() and out["today_notes"]["unchanged"]
    assert len(out["today_notes"]["room"]["notes"]) == 1


def test_a_must_fix_is_revised_once_and_checked_again():
    out, client = _write(ear="BLOCKER | NUT:1 | E6 | that could be anything")
    got = out["today_notes"]
    assert got["room"]["revised"] and "First place in the East is theirs." in got["sentences"]
    assert "That puts the team first in the East." in out["today"]["sentences"]
    asked = next(c for s, c in client.asked if s == "revise")
    assert "Must fix, nut graf" in asked and "that could be anything" in asked
    assert client.stages().count("facts") == 4      # each of two arms, twice


def test_a_body_claim_still_untraced_is_dropped_and_the_frame_never_is():
    out, _ = _write(facts="BLOCKER | BODY:2 | C1 | not on the sheet\n"
                          "BLOCKER | CLOSE:1 | C1 | not on the sheet")
    got = out["today_notes"]
    assert "New York never led." not in got["sentences"]
    assert got["sentences"][-1] == "Dallas comes to town on December 27."
    assert got["room"]["dropped"] == 1 and not got["unchanged"]


def test_a_rewrite_that_is_not_whole_is_not_kept():
    out, _ = _write(ear="BLOCKER | NUT:1 | E6 | unclear", revise="I could not.")
    got = out["today_notes"]
    assert got["unchanged"] and not got["room"]["revised"]
    assert [c["stage"] for c in got["room"]["calls"]].count("revise") == 2, "asked twice, no more"
    assert got["room"]["calls"][-1]["why"] == "the rewrite was not in sections"


def test_a_second_rewrite_is_told_what_the_first_broke():
    long = dict(FIXED, close="Dallas comes to town on December 27 " + "and the crowd " * 8 + "waits.")
    out, client = _write(ear=["BLOCKER | NUT:1 | E6 | unclear", "PASS"],
                         revise=[json.dumps(long), json.dumps(FIXED)])
    got = max((out[a] for a in ("today_notes", "room")), key=lambda x: x["room"]["revised"])
    assert got["room"]["revised"] and "First place in the East is theirs." in got["sentences"]
    second = [c for s, c in client.asked if s == "revise"][1]
    assert "thrown away because it broke these" in second and "none may pass 25" in second


def test_the_checker_is_shown_what_the_writer_was_shown_beside_the_packets():
    import dataclasses

    plan = dataclasses.replace(_plan(), players=NS(as_prompt_block=lambda: "Hurts is listed as out."))
    assert "Hurts is listed as out." in R.fact_sheet(plan)[0]


def test_a_failed_editor_costs_nothing_but_is_counted():
    out, _ = _write(ear=RuntimeError("busy"))
    got = out["today_notes"]
    assert got["unchanged"]
    assert [c["ok"] for c in got["room"]["calls"]] == [False, True]


def test_the_room_writes_from_the_picked_pitch():
    out, client = _write()
    pitched = [c for s, c in client.asked if s == "writer" and "<pitch>" in c]
    assert len(pitched) == 1 and "The story: The division is one win away" in pitched[0]
    assert "Make it clearer: Say what clinching means." in pitched[0]
    assert out["room"]["room"]["pitched"]
    assert out["room"]["room"]["calls"][1]["chosen"] == 2


def test_no_pitch_writes_as_today():
    out, client = _write(pitch="I have no ideas.")
    assert not out["room"]["room"]["pitched"] and out["room"]["sentences"]
    assert not [c for s, c in client.asked if s == "writer" and "<pitch>" in c]


# ------------------------------------------------------------ FAM's decisions
def test_the_room_is_never_asked_for_what_fam_ruled_out():
    text = " ".join((R.PITCH, R.PICK, R.EAR)).lower()
    assert "never predicts" in text and "never teases" in text
    assert "never announces its own structure" in text
    assert "keeps the answer back is not a pitch" in text
    assert "looks forward" not in text and "road map" not in text


def test_nothing_in_the_app_uses_it():
    for path in list(ROOT.glob("*.py")) + list((ROOT / "agents").glob("*.py")):
        assert "writers_room" not in path.read_text(encoding="utf-8"), path.name


# --------------------------------------------------------------- the comparison
def test_the_run_keeps_provider_text_out_of_the_attached_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert E._packets(tmp_path / "x") == tmp_path / "x"
    inside = E._packets(ROOT / "writing-run" / "room")
    assert ROOT not in inside.parents and inside.is_dir()


def test_an_unchanged_script_is_graded_once(tmp_path, monkeypatch):
    import pickle

    graded = []

    async def grade(client, frozen, result):
        graded.append(result["arm"])
        metric = {"score": 4, "quote": "x", "reason": ""}
        import episode_quality
        return {"grade": {**{m: metric for m in episode_quality.METRICS},
                          "unsupported_claims": []}, "grader": "g", "grade_dollars": 0.05,
                "grade_failed": ""}

    monkeypatch.setattr(E, "grade", grade)
    (tmp_path / "q18.plan.pickle").write_bytes(pickle.dumps(
        {"group": "sports", "question": "q", "plan": _plan()}))
    asyncio.run(E.run_room(_generator(Client()), tmp_path, [], 2, 2))
    assert sorted(graded) == ["room", "room", "today", "today"], "each twice, the unchanged never"
    kept = {arm: json.loads((tmp_path / f"q18.{arm}.json").read_text()) for arm in R.ARMS}
    assert kept["today_notes"]["grade"] == kept["today"]["grade"]
    assert kept["today_notes"]["grade_dollars"] == 0.0
    assert "plan" not in kept["today"], "provider text is not in a result"
    assert len(kept["today_notes"]["more_grades"]) == 1
    table = E.report(tmp_path)
    assert table["today_notes"]["room:left_alone"] == 1
    assert E.compare(tmp_path, "today_notes", "today")["mean of six"]["difference"] == 0


def test_the_length_an_arm_is_held_to_is_the_editions():
    assert L.structured_output(R.KIND)


def test_two_grades_are_averaged_and_a_broken_one_is_left_out():
    import episode_quality

    def marks(n):
        return {**{m: {"score": n} for m in episode_quality.METRICS}, "unsupported_claims": ["a"] * n}

    short = {k: v for k, v in marks(1).items() if k != "flow"}
    got = E._graded({"grade": marks(4), "more_grades": [marks(3), short], "ear": 0.8})
    assert got["mean of six"] == 3.5 and got["unsupported claims"] == 3.5
    assert got["code: ear"] == 0.8
    assert E._graded({"grade": short}) == {}
