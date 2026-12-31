"""The one rewrite sends back only the sentences it changes (PROBLEMS.md §1012)."""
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


def test_on_by_default_with_the_old_way_one_setting_back(monkeypatch):
    """The owner, 12.31: "Turn it on"."""
    from config import Settings

    assert Settings().rewrite_edits is True and X.on() is True
    monkeypatch.setenv("REWRITE_EDITS", "0")
    assert Settings().rewrite_edits is False
    with X.using(False):
        assert X.on() is False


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
    # The two orders that could not both be followed (§1012).
    assert "a fact not already said" not in asked and "word for word" not in asked
    assert "Nothing new has to be found" in asked
    # A sample answer with numbers in it was copied, numbers and all: NUT 2 and
    # BODY 5 came back for scripts where neither was at fault.
    assert "NUT 2" not in asked and "BODY 5" not in asked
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
        _stream(), f"LEDE 1: The Eagles beat the Giants 24-17 on Sunday. It was close.\nBODY 3: {long}",
        "")
    assert list(record["edits"]) == ["LEDE 1"]
    assert record["left_out"][0].startswith("BODY 3: made it no better: The coach said again")
    assert held.as_json()["body"][1] == DOC["body"][1]


def test_a_change_nobody_asked_for_is_left_out():
    held, record = X.rewritten(_stream(), "NUT 2: Dallas sits second.", "")
    assert held is None and record["kept"] == 0


@pytest.mark.parametrize("line, why", [
    ("NUT 2: Dallas is 9 games back.", "a figure nothing holds"),
    ("BODY 9: Nobody hit him.", "no such sentence"),
    ("LEDE 1: One. Two. Three. Four.", "more than 3 sentences"),
    ("LEDE 1: It was close. <<TITLE: x>>", "not speech"),
])
def test_what_may_not_go_in(line, why):
    held, record = X.rewritten(_stream(), line, "They trailed by 3.")
    assert held is None and why in record["left_out"][0]


def test_a_figure_from_the_material_may():
    good, _out = X.allowed({("NUT", 2): "Dallas is 7 games back."},
                           _stream().contract_script(), "Dallas trails by 7.")
    assert good


def test_the_opening_and_the_close_are_never_edited_away():
    held, _record = X.rewritten(_stream(), "LEDE 1: CUT\nCLOSE 1: CUT", "")
    assert held is None


def test_a_lost_close_can_be_written():
    stream = _stream({**DOC, "close": ""})
    held, _record = X.rewritten(stream, "CLOSE 1: They play Dallas next. It's at home.", "")
    assert held.as_json()["close"] == "They play Dallas next. It's at home."


# What the first run of the comparison let through, word for word (§1012).
RUN = {**DOC,
       "lede": "The Philadelphia Eagles lost 17-13 to the Houston Texans, and fell to 4-11.",
       "body": ["Far away in Ukraine, Russia launched around 55 missiles and nearly 350 "
                "drones overnight. The aim is to level the field in the second year of the "
                "rules. The stock closed Tuesday at $140.11, down about 25% this year. Payton "
                "Pritchard has 17, and he is 7 of 13 from the field."],
       "close": "Until that tanking test is done, the rocket is on the ground at the "
                "United Nations."}


@pytest.mark.parametrize("line, why", [
    ("BODY 1: Far away in Ukraine, Russia launched around 55 missiles and drones overnight.",
     "a figure went and what it counts stayed"),
    ("LEDE 1: The Philadelphia Eagles lost to the Houston Texans on Christmas Eve. "
     "Now they're 4-11.", "the lede lost its figure"),
    ("CLOSE 1: The rocket is on the ground. Until that tanking test is done.",
     "not a whole sentence"),
    ("CLOSE 1: The rocket is on the ground. At the United Nations.", "not a whole sentence"),
    ("LEDE 1: The Eagles lost 17-13 and fell to 4-11. Without its upper stage or the capsule.",
     "not a whole sentence"),
])
def test_the_bad_lines_of_the_first_run_stay_out(line, why):
    held, record = X.rewritten(_stream(RUN), line, "")
    assert held is None and why in record["left_out"][0], record


@pytest.mark.parametrize("line", [
    "LEDE 1: The Philadelphia Eagles lost 17-13 to the Houston Texans. They fell to 4-11.",
    "BODY 1: Far away in Ukraine, Russia launched around 55 missiles overnight. It also "
    "sent nearly 350 drones.",
    "BODY 1: Far away in Ukraine, Russia launched around 55 missiles overnight.",
    "BODY 3: The stock closed Tuesday down about 25% this year.",
    "BODY 4: Payton Pritchard has 17, and he is hot from the field.",
    "CLOSE 1: In 1913 it ended. For 6 days nothing moved. At the hearing, nobody spoke.",
])
def test_a_true_and_whole_sentence_is_not_refused(line):
    good, out = X.allowed(X.parse(line), _stream(RUN).contract_script(), "6 1913")
    assert good and not out


def test_a_score_is_matched_whole_and_a_date_is_not_a_figure():
    assert X._told("They won 24-17.") == X._told("It was 24 to 17.") == {"24-17"}
    assert X._told("It rolled out on Monday, December 28.") == set()


def test_it_may_leave_a_part_as_it_is():
    asked = X.ask(_stream())
    assert "a true, natural sentence comes before the rhythm" in asked
    assert "Those four got it." in asked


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
    if edits and answer is not None:
        assert notes.length["revision"]["left"] == notes.length["violations"]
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
    only = "\n".join(E.rewrites_report([
        {"question": "q", "kind": "myfam", "draft": ["LEDE 1: It was so close."],
         "faults": ["f"], "prepare_dollars": 0.0, "draft_dollars": 0.0,
         "ways": {"edits": [way] * 3}}]))
    assert "| kept | 3 of 3 |" in only and "Double the room" not in only
    assert "not rewritten: clean" in text and "Failed: broken" in text


def test_it_is_shown_the_live_state(monkeypatch):
    """The whole-script rewrite was not: five of five told a game in its third
    quarter as a preview (§1012)."""
    from agents import supervisor_facts

    monkeypatch.setattr(supervisor_facts, "beside", lambda plan: "LIVE: third quarter")
    *_, asked, _s, _said = _settled("NUT 2: CUT", monkeypatch=monkeypatch)
    assert "LIVE: third quarter" in asked["messages"][0]["content"]


def _lede_script():
    import episode_contract

    return episode_contract.Script(
        lede=["The Eagles lost 17-13 to the Texans on Christmas Eve in a mostly empty stadium.",
              "Houston scored late in the fourth quarter to win it."],
        nut_graf=["It is the fourth loss in a row for the team, and the season is over."],
        body=[["The defense held for most of the night.", "It was cold."]],
        close=["They play Miami on Friday."])


def test_a_score_is_never_lost_with_the_edit_that_carried_it():
    """LEDE 1 gave the score to LEDE 2, and LEDE 2, which mended nothing, was
    left out: the episode never said who won by what (the branch's review)."""
    import ear_rules

    script = _lede_script()
    offered = X.parse("LEDE 1: The Eagles lost on Christmas Eve.\n"
                      "LEDE 2: The Houston Texans won 17-13.")
    with ear_rules.using(True):
        good, _ = X.allowed(offered, script, "")
        kept, _ = X.best(script, good, "dailyfam")
    assert "17-13" in " ".join(X.applied(script, kept).lede)
    assert ("LEDE", 1) in kept, "both of the pair, not neither"


def test_a_close_edited_away_costs_no_good_edit():
    import ear_rules

    script = _lede_script()
    offered = X.parse("NUT 1: It is the fourth loss in a row for the team. "
                      "The season is over.\nCLOSE 1: CUT")
    with ear_rules.using(True):
        good, _ = X.allowed(offered, script, "")
        kept, _ = X.best(script, good, "dailyfam")
    assert list(kept) == [("NUT", 1)]


# --- a cut that strands the next sentence (§1041) ----------------------------------

def _nvidia():
    import episode_contract as C

    return C.Script(
        lede=["Nvidia closed Tuesday at $140.11."],
        nut_graf=["Since then, distributors report customers cancelling orders."],
        body=[["Under the plan Nvidia keeps ownership of its chips.",
               "That lets it track where they end up.",
               "He also said Nvidia will build models.", "He gave no date.", "Investors liked it."]],
        close=["The high was near $243."])


@pytest.mark.parametrize("on", [False, True])
def test_a_sentence_the_next_one_points_at_is_not_cut(on):
    """Heard: "distributors report customers cancelling orders. That lets it
    track where they end up." With the switch off too: it is the live rewrite."""
    import beat_rules
    import script_edits as X

    with beat_rules.using(on):
        kept, out = X.allowed({("BODY", 1): ""}, _nvidia(), "")
        assert kept == {} and out == ["BODY 1: the next sentence points at it"]
        # The two together, or the next one reworded, leave nothing pointing.
        for more in ({("BODY", 2): ""}, {("BODY", 2): "Nvidia can now track its chips."}):
            kept, _out = X.allowed({("BODY", 1): "", **more}, _nvidia(), "")
            assert ("BODY", 1) in kept or more == {("BODY", 2): ""}
        assert X.allowed({("BODY", 5): ""}, _nvidia(), "")[0]


def test_a_run_about_one_person_can_lose_a_sentence():
    import episode_contract as C
    import script_edits as X

    script = C.Script(lede=["Huang resigned."], body=[["He stays on the board.", "He gave no date."]],
                      close=["The stock fell."])
    assert X.strands({("BODY", 1): ""}, script) == []
    assert X.strands({("LEDE", 1): ""}, script) == []         # a new part's own subject
    script.body[0][0] = "Colette Kress stepped in."
    assert X.strands({("BODY", 1): ""}, script) == [("BODY", 1)]


def test_a_sentence_put_back_may_point_at_the_cut_before_it():
    import episode_contract as C
    import script_edits as X

    script = C.Script(lede=["It rained."], close=["It stopped."],
                      body=[["He signed the lease.", "That upset fans.", "That was in June.", "Kress moved."]])
    kept, _out = X.allowed({("BODY", 1): "", ("BODY", 2): "", ("BODY", 4): ""}, script, "")
    assert X.strands(kept, script) == [] and ("BODY", 4) in kept and ("BODY", 1) not in kept


@pytest.mark.parametrize("sentence", ["This week the court sits.", "So far nobody has resigned."])
def test_the_calendar_is_not_the_sentence_before(sentence):
    import episode_contract as C
    import script_edits as X

    script = C.Script(lede=["It rained."], body=[["The mayor spoke.", sentence]], close=["It stopped."])
    assert X.strands({("BODY", 1): ""}, script) == []
