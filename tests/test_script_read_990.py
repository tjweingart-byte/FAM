"""Mclovin reads the finished script (§990, `agents/supervisor_facts.py`):
off, and only under the rule book the owner signed to allow it."""
from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
import pathlib
from types import SimpleNamespace as NS

import pytest

import config
import script_generator as sg
from agents import models, names, rulebooks
from agents import supervisor_facts as facts

#: The scripts here break the ear rules (§980), which would ask for the
#: structure's own revision before the read; the two together are tested below.
pytestmark = pytest.mark.before_ear

ROOT = pathlib.Path(__file__).resolve().parents[1]
BOOK = ROOT / "docs" / "agent_rules" / "mclovin.md"

EVIDENCE = """SOURCE 1
Title: Eagles beat Giants 24-17
Published: 2026-12-21 (yesterday)
Source type: wire service, paper of record or primary source
Key evidence:
The Eagles beat the Giants 24-17 on Sunday in Philadelphia. It was the team's fifth straight win.
The defence held New York to 61 rushing yards. Philadelphia is 11-4 and leads the NFC East by one game.
They play Dallas on December 27. Saquon Barkley ran for 112 yards and a touchdown.
"""
DOC = {
    "angle": "five in a row",
    "lede": "The Eagles beat the Giants 24-17 on Sunday, their fifth straight win.",
    "nut_graf": "That puts Philadelphia at 11-4. It leads the NFC East by one game.",
    "body_points": ["the defence", "the run game"],
    "body": ["The defence held New York to 61 rushing yards, so the Giants had to throw.",
             "Saquon Barkley ran for 112 yards and a touchdown. "
             "Philadelphia finishes the season at 11-4."],
    "close": "Dallas comes to town on December 27.",
}
FALSE = "Philadelphia finishes the season at 11-4."
FIXED = dict(DOC, body=[DOC["body"][0], "Saquon Barkley ran for 112 yards and a touchdown. "
                        "The Eagles still have games to play."])


class Runs:
    def __init__(self, *roles):
        self.roles = roles

    def runs(self, role):
        return role in self.roles


def _plan():
    plan = sg.plan_episode("how are the Eagles doing", 1.5, search=False)
    return dataclasses.replace(plan, evidence=EVIDENCE, structured=True, length_kind="myfam",
                               length_mode="content_driven")


def _written(doc=DOC, ahead=True, roles=("supervisor",)):
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_plan(), notes)
    said = reader.feed(json.dumps(doc)) + reader.finish()
    notes.ahead, notes.agents = ahead, Runs(*roles)
    return notes, said


def _note(part="BODY", sentence=3, verdict="unsupported"):
    return facts.FactNote(part=part, sentence=sentence, fault="C5", verdict=verdict,
                          why="Games are still to play.")


def _switch(monkeypatch, value):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, supervisor_fact_check=value))


@pytest.fixture
def on(monkeypatch):
    """The switch on and the lock saying yes - what a signed v4 would do."""
    facts.reset()
    _switch(monkeypatch, True)
    monkeypatch.setattr(facts, "allowed", lambda: "")
    yield
    facts.reset()


def _settle(monkeypatch, reads, revisions=(), notes=None, said=None, plan=None):
    """`(sentences, notes, what the reader was asked, what the writer was)`.
    `reads` is each read's notes, or a status that is not an answer."""
    if notes is None:
        notes, said = _written()
    asked, wrote, reads, revisions = [], [], list(reads), list(revisions)

    async def ask(request, notes=None, client=None):
        asked.append(request)
        got = reads.pop(0)
        if isinstance(got, str):
            return models.AgentResult(got, "supervisor", "check the script")
        return models.AgentResult(models.OK, "supervisor", "check the script",
                                  value=facts.FactNotes(notes=got))

    class Messages:
        async def create(self, **kw):
            wrote.append(kw)
            got = revisions.pop(0)
            if isinstance(got, Exception):
                raise got
            text = got if isinstance(got, str) else json.dumps(got)
            return NS(content=[NS(type="text", text=text)], usage=None)

    monkeypatch.setattr(models, "ask", ask)
    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = NS(messages=Messages())
    out = asyncio.run(gen.settle_length(plan or _plan(), notes, said))
    return out, notes, asked, wrote


# --------------------------------------------------------------- off, and locked
def test_it_is_off_in_the_code():
    assert config.Settings().supervisor_fact_check is False
    assert facts.switched_on() is False


def _never(*_a, **_k):
    raise AssertionError("nothing may be asked")


def test_off_asks_nothing_not_even_the_lock(monkeypatch):
    monkeypatch.setattr(facts, "allowed", _never)
    notes, said = _written()
    before = json.dumps(notes.length, default=str)
    out, notes, asked, wrote = _settle(monkeypatch, [], notes=notes, said=said)
    assert out is said and not asked and not wrote
    assert "facts" not in notes.length
    assert "facts" not in before


def _lock(monkeypatch, text, ok=True, reason=""):
    monkeypatch.setattr(rulebooks, "check",
                        lambda book: rulebooks.Lock(ok=ok, reason=reason, text=text))


def test_a_rule_book_that_does_not_allow_it_keeps_it_off(monkeypatch):
    """v3 said no model reads the whole script: the switch alone did nothing."""
    _switch(monkeypatch, True)
    _lock(monkeypatch, "These checks are done by FAM's code - no model reads the whole\n   script.")
    facts.reset()
    out, notes, asked, _ = _settle(monkeypatch, [])
    assert not asked and FALSE in out and "facts" not in notes.length
    assert facts.report()["allowed"] is False
    assert "does not allow" in facts.report()["why_not"]
    assert facts.SINCE_BOOT["not_allowed"] == 1


def test_the_signed_book_allows_it_and_a_broken_signature_does_not(monkeypatch):
    """mclovin.md v4, signed 2026-12-23 (manifest version 11, §991)."""
    rulebooks.reset()
    assert facts.allowed() == ""
    _lock(monkeypatch, BOOK.read_text(), ok=False, reason="the signature does not match")
    assert facts.allowed() == "the signature does not match"


def test_the_signed_book_says_what_the_code_holds_it_to():
    book = " ".join(BOOK.read_text().split())
    for said in ("never on searchFAM, never while a listener waits",
                 'If you are not certain, say "unsure"',
                 "You may read the rewrite once, and that is the last read",
                 "the close are never left out by this read",
                 "the script stands as written and the miss is recorded"):
        assert said in book, said


def test_nothing_is_left_waiting_to_be_signed():
    assert not (ROOT / "docs" / "agent_rule_proposals" / "mclovin.md").exists()


# ---------------------------------------------------------- where it may run
def test_never_on_a_tap_and_never_without_mclovin(monkeypatch, on):
    for ahead, roles in ((False, ("supervisor",)), (True, ()), (True, ("editor",))):
        notes, said = _written(ahead=ahead, roles=roles)
        out, _, asked, _ = _settle(monkeypatch, [], notes=notes, said=said)
        assert out is said and not asked


def test_never_on_prose(monkeypatch, on):
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_plan(), notes)
    said = reader.feed("The Eagles beat the Giants. They lead the East. ") + reader.finish()
    notes.ahead, notes.agents = True, Runs("supervisor")
    revised = "The Eagles beat the Giants 24-17."
    out, _, asked, _ = _settle(monkeypatch, [], [revised], notes=notes, said=said)
    assert not asked and list(map(str, out)) == list(map(str, said))


def test_nothing_to_check_against_is_not_read(monkeypatch, on):
    bare = dataclasses.replace(_plan(), evidence="")
    notes, said = _written()
    notes.structured_plan = bare
    out, _, asked, _ = _settle(monkeypatch, [], notes=notes, said=said, plan=bare)
    assert not asked and FALSE in out


def test_a_script_streamed_one_at_a_time_is_read_against_its_research(monkeypatch, on):
    """Its caller still holds the plan from before the research: with that one
    the read had no packets, and every such script would have gone unread."""
    before = dataclasses.replace(_plan(), evidence="")
    out, _, asked, wrote = _settle(monkeypatch, [[_note()], []], [FIXED], plan=before)
    assert "The Eagles beat the Giants 24-17" in dict(asked[0].material)["evidence"]
    assert "Philadelphia is 11-4" in wrote[0]["messages"][0]["content"]
    assert "still have games to play" in " ".join(map(str, out))


# --------------------------------------------------------------- what he is asked
def test_the_read_is_one_typed_call_with_no_listener_waiting(monkeypatch, on):
    out, notes, asked, wrote = _settle(monkeypatch, [[]])
    assert len(asked) == 1 and not wrote and FALSE in out
    request, material = asked[0], dict(asked[0].material)
    assert request.agent == "supervisor" and request.surface == "ahead"
    assert request.rule_book == "mclovin.md"
    assert request.switch_setting == "supervisor"
    assert request.model_setting == "supervisor_model"
    assert (request.timeout, request.max_tokens) == (60.0, 4000)
    assert material["request"].startswith("how are the Eagles doing")
    assert "[P1.1] The Eagles beat the Giants 24-17" in material["evidence"]
    assert f"[BODY:3] {FALSE}" in material["script"]
    assert "[CLOSE:1] Dallas" in material["script"]
    assert notes.length["facts"]["outcome"] == "clean"
    assert facts.report()["since_boot"] == {"clean": 1}


def test_a_listeners_own_words_go_where_consent_is_checked(monkeypatch, on):
    """The question is in the `request` tag, the one the consent check reads."""
    _, _, asked, _ = _settle(monkeypatch, [[]])
    assert [tag for tag, _ in asked[0].material] == ["request", "evidence", "script"]


def test_an_unsure_note_is_kept_and_changes_nothing(monkeypatch, on):
    out, notes, asked, wrote = _settle(monkeypatch, [[_note(verdict="unsure")]])
    assert FALSE in out and not wrote and len(asked) == 1
    assert notes.length["facts"]["flagged"][0]["verdict"] == "unsure"


def test_a_note_on_no_sentence_is_not_a_note(monkeypatch, on):
    out, _, _, wrote = _settle(monkeypatch, [[_note(sentence=9), _note(part="NUT", sentence=0)]])
    assert FALSE in out and not wrote and facts.SINCE_BOOT["note_on_nothing"] == 2


# --------------------------------------------------------------- the rewrite
def test_the_writer_rewrites_and_it_is_read_once_more(monkeypatch, on):
    out, notes, asked, wrote = _settle(monkeypatch, [[_note()], []], [FIXED])
    text = " ".join(map(str, out))
    assert FALSE not in text and "still have games to play." in text
    assert len(asked) == 2 and len(wrote) == 1
    request = wrote[0]["messages"][0]["content"]
    assert f'body, "{FALSE}": Games are still to play.' in request
    assert wrote[0]["max_tokens"] == facts.REWRITE_TOKENS
    assert wrote[0]["output_config"] == {"effort": "medium"}
    record = notes.length["facts"]
    assert record["outcome"] == "rewritten" and record["still"] == []
    assert notes.length["final_words"] == sg.count_words(text)
    assert "still have games" in notes.structured_stream.paragraphs[1]


def test_never_more_than_two_reads(monkeypatch, on):
    _, notes, asked, wrote = _settle(
        monkeypatch, [[_note()], [_note(sentence=3)]], [FIXED])
    assert len(asked) == 2 and len(wrote) == 1
    assert notes.length["facts"]["left_out"] == 1


def test_a_body_sentence_still_unsupported_is_left_out(monkeypatch, on):
    out, notes, _, _ = _settle(monkeypatch, [[_note()], [_note()]], [DOC])
    assert FALSE not in out and out[-1] == DOC["close"]
    assert notes.length["facts"]["still"] == [FALSE]


def test_a_sentence_he_let_stand_is_not_left_out_on_a_second_opinion(monkeypatch, on):
    """§992's pilot: "unsure" on the first read, "unsupported" on the second,
    and a sentence nobody had asked the writer about was gone."""
    first = [_note(), _note(sentence=1, verdict="unsure")]
    out, notes, _, _ = _settle(monkeypatch, [first, [_note(sentence=1)]], [FIXED])
    assert DOC["body"][0] in out
    record = notes.length["facts"]
    assert record["second_thoughts"] == 1 and record["still"] == [] and "left_out" not in record


def test_the_opening_the_nut_graf_and_the_close_are_never_left_out(monkeypatch, on):
    said = [_note(part=p, sentence=1) for p in ("LEDE", "NUT", "CLOSE")]
    out, notes, _, _ = _settle(monkeypatch, [said, said], [DOC])
    text = " ".join(map(str, out))
    assert all(DOC[name] in text for name in ("lede", "nut_graf", "close"))
    assert "left_out" not in notes.length["facts"]


def test_a_body_is_never_left_out_whole(monkeypatch, on):
    said = [_note(sentence=i) for i in (1, 2, 3)]
    out, _, _, _ = _settle(monkeypatch, [said, said], [DOC])
    assert FALSE in out and DOC["body"][0] in out


def test_a_rewrite_that_is_not_whole_is_asked_for_once_more_then_left(monkeypatch, on):
    broken = dict(FIXED, close="")
    out, notes, asked, wrote = _settle(monkeypatch, [[_note()]], [broken, broken])
    assert len(wrote) == 2 and len(asked) == 1
    assert "thrown away because it broke these" in wrote[1]["messages"][0]["content"]
    # The script stands, without the sentence nothing supports.
    assert FALSE not in out and out[0] == DOC["lede"] and out[-1] == DOC["close"]
    assert notes.length["facts"]["outcome"] == "left out"


def test_a_rewrite_that_breaks_a_new_limit_is_not_kept(monkeypatch, on):
    long = dict(FIXED, close="Dallas comes to town on December 27 "
                + "and the crowd " * 10 + "waits.")
    out, _, _, wrote = _settle(monkeypatch, [[_note()], []], [long, FIXED])
    assert len(wrote) == 2 and out[-1] == DOC["close"]
    assert "still have games to play" in " ".join(map(str, out))


def test_a_rewrite_his_own_checks_would_stop_is_not_kept(monkeypatch, on):
    worse = dict(FIXED, close='"We will win," said Jalen Hurts. '
                 "Dallas comes to town on December 27.")
    out, _, _, wrote = _settle(monkeypatch, [[_note()], []], [worse, FIXED])
    assert len(wrote) == 2 and out[-1] == DOC["close"]


# --------------------------------------------------------------- when it fails
@pytest.mark.parametrize("status", [models.TIMEOUT, models.OFF, models.INVALID, models.FAILED])
def test_a_read_that_fails_leaves_the_script(monkeypatch, on, status):
    out, notes, asked, wrote = _settle(monkeypatch, [status])
    assert FALSE in out and len(asked) == 1 and not wrote
    assert notes.length["facts"]["outcome"] == "unread"


def test_a_second_read_that_fails_keeps_the_rewrite(monkeypatch, on):
    out, notes, _, _ = _settle(monkeypatch, [[_note()], models.TIMEOUT], [FIXED])
    assert "still have games to play" in " ".join(map(str, out))
    assert notes.length["facts"]["read_again"] is False


def test_anything_raised_leaves_the_script_and_its_stream(monkeypatch, on):
    notes, said = _written()
    stream = notes.structured_stream
    monkeypatch.setattr(facts, "leave_out", _never)
    out, notes, _, _ = _settle(monkeypatch, [[_note()], []], [FIXED], notes=notes, said=said)
    assert list(out) == list(said) and notes.structured_stream is stream
    assert notes.length["facts"]["outcome"] == "failed"


def test_the_kept_script_may_still_be_kept(monkeypatch, on):
    """A sentence left out never takes an episode under its floor (§903)."""
    notes, said = _written()
    monkeypatch.setattr(sg, "incomplete_reason", lambda *_a: "too short")
    out, notes, _, _ = _settle(monkeypatch, [[_note()]], [FIXED, FIXED], notes=notes, said=said)
    assert list(out) == list(said) and "left_out" not in notes.length["facts"]


# --------------------------------------------------------------- the pieces
def test_the_sheet_holds_all_the_writer_had():
    """A club's transaction log is one long run of words, which Shakespeare is
    spared: without it the checker called real moves invented (§992)."""
    from agents import editor

    log = "Transactions " + " ".join(
        f"December {i % 28 + 1} Yankees signed player number{i} to a minor league contract"
        for i in range(60))
    long = EVIDENCE + "\nSOURCE 2\nTitle: Log\nPublished: 2026-12-20\nKey evidence:\n" + log + (
        "\nSOURCE 3\nTitle: Many\nPublished: 2026-12-20\nKey evidence:\n"
        + " ".join(f"Team number {i} played on that day." for i in range(60)))
    plan = dataclasses.replace(_plan(), evidence=long)
    sheet, _ = facts.fact_sheet(plan)
    assert "number0 " in sheet and "number59 " in sheet, "the dump, in pieces"
    assert "Team number 59 played" in sheet, "past forty sentences"
    assert "number59 " not in editor.packets_text(editor.number_packets(plan))[0], "his is cut"


def test_a_sentence_that_leans_on_one_left_out_goes_with_it(monkeypatch, on):
    doc = dict(DOC, body=[DOC["body"][0],
                          "The Court took up the Carroll case. The government wants to take "
                          "his place in that case. Philadelphia is 11-4."])
    notes, said = _written(doc)
    lines = facts.lines(notes.structured_stream, said)
    case = next(x for x in lines if "Carroll" in x.text)
    kept, dropped = facts.leave_out(said, [(case, _note())], lines)
    assert dropped == 2 and "Philadelphia is 11-4." in kept
    assert not any("that case" in s for s in kept)


def test_a_rule_of_rhythm_never_costs_a_true_sentence(monkeypatch, on):
    """As production writes since §981: its one structure revision first, then
    the read. The rewrite says only what the packets hold and breaks one more
    rule of rhythm; it was thrown away for that, and the mistake stayed."""
    import ear_rules

    true = "They have 2 games left and are 4 games clear of last place."
    fixed = dict(DOC, body=[DOC["body"][0],
                            f"Saquon Barkley ran for 112 yards and a touchdown. {true}"])
    monkeypatch.setattr("agents.supervisor_checks.Checker.check",
                        lambda *_a, **_k: NS(failing=False))
    with ear_rules.using(True):
        out, notes, _, wrote = _settle(monkeypatch, [[_note()], []], [DOC, fixed])
    assert len(wrote) == 2 and true in out and FALSE not in out
    record = notes.length
    assert record["facts"]["outcome"] == "rewritten" and "refused" not in record["facts"]
    assert len(record["facts_revision"]["left"]) > len(record["violations"]), "still counted"
    assert record["revision"]["left"] == record["violations"], "and the first one's record kept"


def test_a_section_whose_first_sentence_goes_still_opens():
    from script_generator import SectionStart, starts_section

    said = ["Lede.", SectionStart("Wrong."), "Right.", "Close."]
    kept, dropped = facts.leave_out(said, [(facts.Line(1, "body", 0, "Wrong."), _note())])
    assert (kept, dropped) == (["Lede.", "Right.", "Close."], 1)
    assert [starts_section(s) for s in kept] == [False, True, False]


def test_why_a_rewrite_was_refused_is_kept(monkeypatch, on):
    broken = dict(FIXED, close="")
    _, notes, _, _ = _settle(monkeypatch, [[_note()]], [broken, broken])
    assert notes.length["facts"]["refused"]


def test_tiingos_credit_is_not_a_sentence_to_check():
    notes, said = _written()
    lines = facts.lines(notes.structured_stream, [*said, "Market data powered by Tiingo."])
    assert [x.text for x in lines] == [str(s) for s in said]
    assert [x.part for x in lines] == ["lede", "nut_graf", "nut_graf", "body", "body",
                                      "body", "close"]


def test_a_reworded_sentence_keeps_its_place():
    notes, said = _written()
    said = list(map(str, said))
    said[4] = "Barkley ran for 112 yards."
    lines = facts.lines(notes.structured_stream, said)
    assert (lines[4].part, lines[4].text) == ("body", "Barkley ran for 112 yards.")
    assert facts.as_said(notes.structured_stream, lines).paragraphs[1].startswith("Barkley ran")
    assert notes.structured_stream.paragraphs[1].startswith("Saquon"), "a copy, never the original"


def test_the_agents_page_and_health_say_what_it_is():
    report = models.health()["supervisor"]["fact_check"]
    assert set(report) == {"switch", "allowed", "why_not", "since_boot"}
    assert "supervisor_model" in names.AGENTS["supervisor"][3]
