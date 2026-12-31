"""The one rewrite sends back only the sentences it changes (PROBLEMS.md §1009)."""
import asyncio
import json
import types

import pytest

import ear_rules
import episode_contract as C
import episode_length as L
import frame_rules
import pipeline_errors
import script_edits as X
import script_generator as sg
import structured_script as S

DOC = {
    "angle": "a", "body_points": ["p"],
    "lede": "The Eagles beat the Giants 24-17 on Sunday, and it was close.",
    "nut_graf": "That puts them first in the East for now. Dallas is second.",
    "body": ["He scored 31 points in 36 minutes against a tired defence. Nobody else came near.",
             "The coach said on Monday that the line had finally held together."],
    "close": "They play Dallas next week, and this time it is at home.",
}


@pytest.fixture(autouse=True)
def _ear():
    with ear_rules.using(True), frame_rules.using(False):
        yield


def _stream(doc=DOC):
    stream = S.StructuredStream(L.structure("myfam"))
    stream.feed(json.dumps(doc))
    return stream


def test_off_by_default_and_the_old_request_is_what_it_was():
    from config import Settings

    assert Settings().rewrite_edits is False and X.on() is False
    with X.using(True):
        assert X.on() is True


def test_the_script_is_numbered_by_part_with_the_body_straight_through():
    said = X.numbered(_stream().contract_script())
    assert said.startswith("LEDE 1: The Eagles beat")
    assert "NUT 2: Dallas is second." in said
    assert "BODY 2: Nobody else came near.\n\nBODY 3: The coach said" in said
    assert "CLOSE 1: They play Dallas" in said


def test_the_request_names_numbers_and_asks_for_no_new_fact():
    asked = X.ask(_stream())
    assert "LEDE has no sentence of 6 words or fewer. Split" in asked
    assert "BODY 1 has 2 figures" in asked
    # The two orders that could not both be followed (§1009).
    assert "a fact not already said" not in asked and "word for word" not in asked
    assert "Nothing new has to be found" in asked
    assert X.ask(_stream({**DOC, "lede": "The Eagles won on Sunday. It was close.",
                          "body": ["He scored 31 points. Nobody else came near."],
                          "close": "They play Dallas next. It's at home."})) == ""


def test_the_close_is_offered_the_room_the_frame_gives_it():
    assert "CLOSE 3" in X.ask(_stream())
    with frame_rules.using(True):
        assert "CLOSE 2" in X.ask(_stream())


@pytest.mark.parametrize("line, want", [
    ("LEDE 1: It was close.", {("LEDE", 1): "It was close."}),
    ("- [BODY 3]: CUT", {("BODY", 3): ""}),
    ("**NUT 2:** Dallas is second.", {("NUT", 2): "Dallas is second."}),
    ("BODY 2: \"CUT.\"", {("BODY", 2): ""}),
    ("Here are the changes:", {}),
    ("BODY 4:", {}),
])
def test_an_answer_is_read(line, want):
    assert X.parse(line) == want


def test_an_answer_cut_off_keeps_the_lines_it_finished():
    text = "LEDE 1: The Eagles won. It was close.\nBODY 1: He scored 31 poi"
    assert X.parse(text, cut_off=True) == {("LEDE", 1): "The Eagles won. It was close."}


def test_only_what_is_named_can_change():
    stream = _stream()
    held, record = X.rewritten(
        stream, "LEDE 1: The Eagles beat the Giants 24-17 on Sunday. It was close.\n"
                "BODY 1: He scored 31 points against a tired defence.", "")
    after = held.as_json()
    assert after["lede"].endswith("It was close.")
    assert after["body"][0] == ("He scored 31 points against a tired defence. "
                                "Nobody else came near.")
    assert after["body"][1] == DOC["body"][1] and after["nut_graf"] == DOC["nut_graf"]
    assert record["kept"] == 2
    assert stream.as_json()["lede"] == DOC["lede"]          # the first is untouched


def test_a_bad_fix_does_not_cost_a_good_one():
    long = "The coach said " + " ".join(["again"] * 40) + "."
    held, record = X.rewritten(
        _stream(), f"LEDE 1: The Eagles beat the Giants on Sunday. It was close.\nBODY 3: {long}",
        "")
    assert list(record["edits"]) == ["LEDE 1"]
    assert "BODY 3: made it no better" in record["left_out"]
    assert held.as_json()["body"][1] == DOC["body"][1]


def test_a_change_nobody_asked_for_is_left_out():
    held, record = X.rewritten(_stream(), "NUT 2: Dallas sits second.", "")
    assert held is None and record["kept"] == 0


@pytest.mark.parametrize("line, why", [
    ("LEDE 1: The Eagles won by 9. It was close.", "a figure nothing holds"),
    ("BODY 9: Nobody hit him.", "no such sentence"),
    ("LEDE 1: One. Two. Three. Four.", "more than 3 sentences"),
    ("LEDE 1: It was close. <<TITLE: x>>", "not speech"),
])
def test_what_may_not_go_in(line, why):
    held, record = X.rewritten(_stream(), line, "They trailed by 3.")
    assert held is None and why in record["left_out"][0]


def test_a_figure_from_the_material_may():
    good, _out = X.allowed({("LEDE", 1): "They won by 7. It was close."},
                           _stream().contract_script(), "The Eagles won by 7 points.")
    assert good


def test_the_opening_and_the_close_are_never_edited_away():
    held, _record = X.rewritten(_stream(), "LEDE 1: CUT\nCLOSE 1: CUT", "")
    assert held is None


def test_a_lost_close_can_be_written():
    stream = _stream({**DOC, "close": ""})
    held, _record = X.rewritten(stream, "CLOSE 1: They play Dallas next. It's at home.", "")
    assert held.as_json()["close"] == "They play Dallas next. It's at home."


# --- through the writer ------------------------------------------------------------

def _settled(answer, stop="end_turn", edits=True, monkeypatch=None):
    asked = {}
    steps = []
    if monkeypatch is not None:
        monkeypatch.setattr(pipeline_errors, "step", lambda *a, **k: steps.append(a))

    class _Messages:
        async def create(self, **kw):
            asked.update(kw)
            if answer is None:
                raise TimeoutError()
            return types.SimpleNamespace(
                usage=None, stop_reason=stop,
                content=[types.SimpleNamespace(type="text", text=answer)])

    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = types.SimpleNamespace(messages=_Messages())
    import dataclasses

    plan = dataclasses.replace(sg.plan_episode("eagles", 1.5), length_kind="myfam",
                               structured=True, evidence="The Eagles won 24-17.")
    notes = sg.ScriptNotes()
    notes.ahead, notes.length = True, {}
    notes.structured_stream = _stream()
    said = [s for t in ("lede", "nut_graf") for s in S.split_sentences(DOC[t])]
    with X.using(edits):
        out = asyncio.run(gen._settle_structure(plan, notes, said))
    return out, notes, asked, steps, said


def test_the_edits_are_put_in_and_read_by_the_same_reader(monkeypatch):
    out, notes, asked, steps, _said = _settled(
        "LEDE 1: The Eagles beat the Giants 24-17 on Sunday. It was close.",
        monkeypatch=monkeypatch)
    assert notes.length["revised"] is True
    assert "It was close." in [str(s).strip() for s in out]
    assert any("line had finally held" in str(s) for s in out)      # the rest came along
    request = asked["messages"][0]["content"]
    assert "BODY 3: The coach" in request and "JSON object" not in request
    assert notes.length["revision"]["edits"]["kept"] == 1
    assert steps[0][:3] == ("rewrite", "ahead", "ok")


def test_a_cut_off_answer_still_mends_what_it_finished(monkeypatch):
    _out, notes, _asked, steps, _said = _settled(
        "LEDE 1: The Eagles beat the Giants 24-17 on Sunday. It was close.\nBODY 1: He sco",
        stop="max_tokens", monkeypatch=monkeypatch)
    assert notes.length["revised"] is True and steps[0][2] == "ok"


@pytest.mark.parametrize("answer, stop, edits, outcome", [
    ("", "max_tokens", True, "out_of_room"), ("{", "max_tokens", False, "out_of_room"),
    ("NUT 2: Dallas sits second.", "end_turn", True, "not_better"),
    (None, "", True, "failed"),
])
def test_a_rewrite_thrown_away_is_counted_on_admin(monkeypatch, answer, stop, edits, outcome):
    out, notes, _asked, steps, said = _settled(answer, stop, edits, monkeypatch)
    assert out == said and notes.length["revised"] is False
    assert steps[0][:3] == ("rewrite", "ahead", outcome)
    assert "rewrite" in dict(pipeline_errors.STEPS)


def test_the_whole_script_is_still_asked_for_while_it_is_off(monkeypatch):
    *_, asked, _steps, _said = _settled("{", "max_tokens", False, monkeypatch)
    request = asked["messages"][0]["content"]
    assert "Reply with the revised JSON object alone" in request and "BODY 3:" not in request


def test_the_four_ways_are_reported():
    from tools import length_eval as E

    way = {"kept": True, "record": {"stop": "end_turn", "out": 900}, "left": [], "codes": {},
           "script": ["LEDE 1: It was close."], "words": 3, "seconds": 9.0, "dollars": 0.001}
    text = "\n".join(E.rewrites_report([
        {"question": "q", "kind": "myfam", "draft": ["LEDE 1: It was so close."],
         "faults": ["f"], "prepare_dollars": 0.0, "draft_dollars": 0.0,
         "ways": {w: [way, {**way, "kept": False, "record": None}] for w, _t in E.REWRITE_WAYS}},
        {"question": "clean", "faults": [], "ways": {}},
        {"question": "broken", "error": "x"}]))
    assert "| kept | 1 of 2 |" in text and "+ LEDE 1: It was close." in text
    assert "not rewritten: clean" in text and "Failed: broken" in text
