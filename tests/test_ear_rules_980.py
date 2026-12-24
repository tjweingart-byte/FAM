"""§980 (voice quality plan, Packet 6): written for the ear - built, off,
counted by the one contract, and measured on real episodes before adoption."""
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
import episode_length as L
import script_generator as sg
import structured_script as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.append(os.path.join(ROOT, "tools"))

import length_eval  # noqa: E402


@pytest.fixture
def ear():
    with E.using(True):
        yield


def _plan(kind="myfam"):
    return dataclasses.replace(sg.plan_episode("the eagles", 1.5, search=False),
                               length_mode="content_driven", length_kind=kind,
                               structured=L.structured_output(kind))


def _codes(script, kind="myfam"):
    return C.codes(C.check(script, kind))


def _framed(**parts):
    base = dict(lede=["The Eagles beat the Giants on Sunday.", "It wasn't close."],
                nut_graf=["That puts them first in the East.", "Dallas is second."],
                body=[["The defence held the Giants to 61 rushing yards.", "Nobody ran on them."]],
                close=["They play Dallas on December 21.", "It's at home."])
    base.update(parts)
    return C.Script(**base)


# --- the default ---

def test_on_by_default_and_0_is_the_way_back(monkeypatch):
    """The owner, 12.23: "New rules sound better", "Turn it on" (§981)."""
    assert config.Settings().write_for_ear is True and E.on()
    assert "one voice to say" in sg.system_prompt()
    monkeypatch.setenv("WRITE_FOR_EAR", "0")
    assert config.Settings().write_for_ear is False


# --- off ---------------------------------------------------------------------

@pytest.mark.before_ear
def test_off_nothing_changes():
    assert not E.on()
    assert sg.house_rules() is sg.SYSTEM_PROMPT
    assert L.structure("myfam").max_sentence_words == 25
    for text in (sg.system_prompt(), sg.system_prompt(True), sg.build_prompt(_plan())):
        assert "one voice to say" not in text
    # A script that breaks every ear rule breaks none of today's.
    script = _framed(body=[["It rose 4%; it fell 3% - and 2% (again)."]])
    assert not set(_codes(script)) & set(E.CODES)


def test_the_setting_is_the_switch(monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, write_for_ear=True))
    assert E.on() and "one voice to say" in sg.house_rules()
    with E.using(False):
        assert not E.on() and sg.house_rules() is sg.SYSTEM_PROMPT
    assert E.on()


# --- on: what the writer is told ----------------------------------------------

def test_the_rules_reach_every_writer_and_ask_for_one_thing(ear):
    rules = sg.house_rules()
    assert E.note() in rules and rules == sg.house_rules()     # one cached block
    for stale in ("two or three sentences", "one or two sentences", "Vary your sentence lengths"):
        assert stale not in rules, stale
    for number in (E.AVERAGE_WORDS, E.MAX_WORDS, E.SHORT_WORDS, E.LONG_WORDS):
        assert str(number) in E.note()
    assert "after accuracy and after being brief" in " ".join(E.note().split())
    browse = sg.build_prompt(_plan())
    assert "1 to 3 sentences, at most 40 words" in browse
    assert f"at most {E.MAX_WORDS} words" in browse and "One number at most" in browse
    assert "One or two numbers" not in browse
    search = sg.build_prompt(sg.plan_episode("the eagles", 1.5, search=False))
    assert f"No sentence over {E.MAX_WORDS} words." in search
    for prompt in (browse, search):
        assert E.reminder() in prompt
    top_five = sg.build_prompt(dataclasses.replace(_plan("roundup"),
                                                   length_mode="content_driven_open"))
    assert "At most one number per sentence" in top_five
    assert "one or two" not in top_five.lower()


def test_it_wins_over_the_older_note(monkeypatch, ear):
    monkeypatch.setattr(sg, "settings", dataclasses.replace(sg.settings, voice_shape=True))
    assert sg.VOICE_SHAPE_NOTE[:60] not in sg.house_rules()


@pytest.mark.before_ear
def test_the_words_stay_the_same_only_the_sentences_grow():
    now = L.structure("myfam")
    with E.using(True):
        then = L.structure("myfam")
    assert then.max_sentence_words == E.MAX_WORDS
    for name in ("lede", "nut_graf", "close"):
        assert then.section(name).max_words == now.section(name).max_words
        assert then.section(name).max_sentences > now.section(name).max_sentences
    assert (then.target_words, then.script_cap_words, then.body_max_words) == \
        (now.target_words, now.script_cap_words, now.body_max_words)


def test_short_sentences_are_spoken_not_dropped(ear):
    doc = {"angle": "a", "lede": "They won on Sunday. It wasn't close. Nobody ran on them.",
           "nut_graf": "That puts them first. Dallas is second.", "body_points": [],
           "body": [], "close": "They play Dallas next. It's at home. Kick-off is at 1."}
    stream = S.StructuredStream(L.structure("myfam"))
    stream.feed(json.dumps(doc))
    stream.finish()
    assert not any(s.dropped for s in stream.sections.values())
    with E.using(False):
        stream = S.StructuredStream(L.structure("myfam"))
        stream.feed(json.dumps(doc))
        assert stream.sections["lede"].dropped


# --- the examples ---------------------------------------------------------------

def test_the_switched_on_writer_sees_only_the_ear_examples(ear):
    prose, structured = sg.system_prompt(), sg.system_prompt(True)
    assert len(sg.EAR_EXAMPLES) >= 6 and len(sg.EAR_STRUCTURED_EXAMPLES) >= 3
    assert prose.count("<example query=") == len(sg.EAR_EXAMPLES)
    assert structured.count("<example query=") == len(sg.EAR_STRUCTURED_EXAMPLES)
    # Lengths are still taught, short to long (§286).
    assert {1, 2, 4, 5} <= {minutes for _q, _s, minutes in sg.EAR_EXAMPLES}


def test_every_ear_example_keeps_the_rules_it_teaches(ear):
    for query, text, _minutes in sg.EAR_EXAMPLES:
        script = C.from_prose(text)
        assert script.framed, query
        # The body's cap is a browse episode's; a 4-minute search has more.
        found = [v for v in C.check(script) if v.code != "body_room"]
        assert not found, (query, found)
        assert 9.5 <= E.average(script.sentences()) <= 12.5, query    # not choppy either
    for query, doc in sg.EAR_STRUCTURED_EXAMPLES:
        stream = S.StructuredStream(L.structure("myfam"))
        spoken = stream.feed(json.dumps(doc))
        assert stream.violations() == [], query
        assert L.count_words(spoken) <= L.structure("myfam").target_words


def test_an_ear_example_adds_no_figure_its_original_lacks():
    import figure_guard

    originals = dict(sg.STYLE_EXAMPLES)
    head, _, body = (ROOT / "examples/candidates/2-miracle-on-ice.txt").read_text(
        encoding="utf-8").partition("\n\n")
    originals[head] = body

    def printed(text):
        return {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}

    for query, text, _minutes in sg.EAR_EXAMPLES:
        assert query in originals, query
        said = figure_guard._without_scaffolding(text)
        allowed = set(figure_guard.material_values(originals[query]))
        if "two and a half" in originals[query]:
            allowed.add(2.5)
        for sentence in S.split_sentences(originals[query]):
            tokens = figure_guard._TOKEN.findall(sentence.replace("-", " "))
            i = 0
            while i < len(tokens):
                value, _d, j = figure_guard._read_number(tokens, i)
                if value is not None:
                    allowed.add(value)
                i = max(j, i + 1)
        allowed |= {v / 1e9 for v in allowed if v >= 1e9}     # "$85 billion"
        # "Turn 1" is "Turn One" and "81 seconds" "eighty-one" in the original.
        assert {v for v in printed(re.sub(r"\d{4}s", "", said)) if v not in allowed} == set(), query


# --- what code counts -----------------------------------------------------------

@pytest.mark.parametrize("sentence,count", [
    ("The Eagles won 24-17 in Week 9.", 1),
    ("They lost thirty-nine to thirty-eight.", 1),
    ("The 49ers are 8-3-1.", 1),
    ("Apollo 13 lost 2 tanks and 40% of its power.", 2),
    ("It fell from 4.2% to 3.9%.", 2),
    ("At 7:30 p.m. on December 21 the 76ers meet the Celtics.", 0),
    ("In the 1990s GPT-5 and the F-16 did not cost $2 billion.", 1),
    ("Shares rose 4 to 5 percent.", 1),
    ("It is a hundred and twenty miles long.", 1),
    ("Her two sisters came third.", 0),
])
def test_figures_are_what_a_listener_has_to_hold(sentence, count):
    assert E.figures(sentence) == count


def test_a_script_for_the_ear_is_clean(ear):
    assert _codes(_framed()) == {}


LONG = "The board met again on Tuesday and agreed to hold the plan open until the spring review is done."


@pytest.mark.parametrize("parts,code", [
    (dict(lede=[LONG], nut_graf=[LONG], body=[], close=[LONG]), "ear_average"),
    (dict(close=["They play Dallas at home on December 21."]), "ear_short"),
    (dict(body=[[LONG, LONG.replace("board", "union"), LONG.replace("board", "court")]]), "ear_run"),
    (dict(body=[["He scored 31 points in 36 minutes."]]), "ear_figures"),
    (dict(body=[["It rose 4%.", "Then it lost 12 points.", "Volume hit 30 million."]]),
     "ear_chunk_figures"),
    (dict(lede=["Who won?", "The Eagles did."], nut_graf=["But how?", "The defence held."]),
     "ear_questions"),
    (dict(body=[["The defence held - again."]]), "ear_marks"),
    (dict(body=[["The defence held; Dallas lost."]]), "ear_marks"),
    (dict(body=[["The nut graf.", "The defence held."]]), "ear_label"),
])
def test_each_rule_is_counted(ear, parts, code):
    assert code in _codes(_framed(**parts))


def test_a_flat_script_is_not_asked_for_a_short_sentence_in_each_part(ear):
    flat = C.from_sentences(["The board met on Tuesday and agreed to wait."] * 2)
    assert "ear_short" not in _codes(flat)


def test_scores_and_hyphens_are_not_dashes():
    for fine in ("They won 24-17.", "They won 24–17.", "A go-ahead run."):
        assert not E._MARKS.search(fine), fine


@pytest.mark.before_ear
def test_the_one_revision_is_asked_to_split_and_never_to_drop_a_fact():
    doc = {"angle": "a", "lede": "The Eagles beat the Giants 24-17 on Sunday. It was close.",
           "nut_graf": "That puts them first in the East. Dallas is second.",
           "body_points": [], "body": ["He scored 31 points in 36 minutes. Nobody else did."],
           "close": "They play Dallas next. It's at home."}

    def ask():
        stream = S.StructuredStream(L.structure("myfam"))
        stream.feed(json.dumps(doc))
        return S.revise_instruction(stream)

    assert ask() == ""                                # off: no revision to pay for
    with E.using(True):
        request = ask()
    assert "2 figures" in request and "in no more words" in request
    assert "Never cut a fact the story needs" in request


@pytest.mark.before_ear
def test_the_rewrite_has_room_for_what_it_is_asked():
    assert sg._revision_room("medium") == {"max_tokens": 2000}
    with E.using(True):
        room = sg._revision_room("medium")
    assert room["max_tokens"] > 2000 and room["output_config"] == {"effort": "medium"}


def test_a_refused_rewrite_says_why():
    """The first ten: seven could be rewritten, two were, nothing said why."""
    doc = {"angle": "a", "lede": "The Eagles beat the Giants on Sunday at home.",
           "nut_graf": "That puts them first in the East for now.", "body_points": [],
           "body": [], "close": "They play Dallas at home on December 21."}

    class _Messages:
        async def create(self, **asked):
            return type("M", (), {"usage": None, "stop_reason": "max_tokens",
                                  "content": [type("B", (), {"type": "text", "text": "{"})()]})()

    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = type("C", (), {"messages": _Messages()})()
    notes = sg.ScriptNotes()
    notes.length = {}
    with E.using(True):
        stream = S.StructuredStream(L.structure("myfam"))
        said = stream.feed(json.dumps(doc)).split("  ")
        notes.structured_stream = stream
        kept = asyncio.run(gen._settle_structure(_plan(), notes, said))
    assert kept == said and notes.length["revised"] is False
    assert notes.length["revision"]["stop"] == "max_tokens" and notes.length["revision"]["left"]


@pytest.mark.before_ear
def test_a_search_is_told_part_by_part():
    """A tap has no rewrite, so its writer is told where each part is
    described: 0 of 6 searches kept it as a general rule."""
    asked = f"one of them {E.SHORT_WORDS} words or fewer"
    assert asked not in sg.selected_structure(200)
    with E.using(True):
        assert sg.selected_structure(200).count(asked) == 3


@pytest.mark.before_ear
def test_the_rewrite_leaves_what_broke_nothing():
    import structured_script

    assert structured_script._for_the_ear() == ""
    with E.using(True):
        said = structured_script._for_the_ear()
    assert "stays as it is" in said and E.reminder() in said


# --- the measurement --------------------------------------------------------------

class _Gen:
    """Writes the same script whichever way it is asked, noting how."""

    def __init__(self):
        self.asked, self.prepared = [], 0

    async def prepare(self, plan, notes):
        self.prepared += 1
        return plan

    async def _with_length(self, plan, notes):
        return plan

    async def stream_prepared(self, plan, notes):
        self.asked.append((E.on(), notes.ahead))
        for sentence in ("They won on Sunday.", sg.SectionStart("That puts them first."),
                         "Dallas is second.", sg.SectionStart("They play Dallas next.")):
            yield sentence

    async def settle_length(self, plan, notes, sentences):
        return sentences


@pytest.mark.before_ear
def test_the_ear_arm_writes_both_ways_from_one_retrieval():
    gen = _Gen()
    row = asyncio.run(length_eval.ear_one(gen, "myfam", "the eagles"))
    assert gen.prepared == 1 and gen.asked == [(False, True), (True, True)]
    assert row["ear"]["parts"] == [["They won on Sunday."],
                                   ["That puts them first.", "Dallas is second."],
                                   ["They play Dallas next."]]
    assert row["now"]["ear"]["broken_rules"] == []
    search = _Gen()
    asyncio.run(length_eval.ear_one(search, "search", "the eagles"))
    assert search.asked == [(False, False), (True, False)], "a search is written as a tap"
    report = "\n".join(length_eval.ear_report([row, {"question": "x", "error": "Boom"}]))
    assert "rule 9 held (must be all) | 1 of 1 | 1 of 1" in report and "Failed: Boom" in report
    assert not E.on()


def test_the_gate_hands_on_where_a_section_starts(monkeypatch):
    """Every sentence passes `_gate` on its way out of the writer, and it made
    each a plain `str`: §931's section starts never reached the voice."""
    doc = {"angle": "a", "lede": "They won on Sunday.",
           "nut_graf": "That puts them first. Dallas is second.", "body_points": [],
           "body": ["The defence held all day."], "close": "They play Dallas next."}

    def opens():
        reader = sg._ScriptReader(_plan(), None)
        read = reader.feed(json.dumps(doc)) + reader.finish()
        return [sg.starts_section(sg._gate(s, _plan())) for s in read]

    monkeypatch.setattr(sg, "settings", dataclasses.replace(
        config.settings, voice_seams=False, voice_chunking="sentence"))
    assert opens() == [False] * 5                     # the old joins, unchanged
    for on in (dict(voice_seams=True), dict(voice_seams=False, voice_chunking="thought")):
        monkeypatch.setattr(sg, "settings", dataclasses.replace(config.settings, **on))
        assert opens() == [False, True, False, True, True], on


def test_the_ear_arm_keeps_the_parts_and_puts_the_setting_back():
    before = sg.settings
    with length_eval._sections_kept():
        assert sg.settings.voice_seams
    assert sg.settings is before


def test_ten_episodes_and_not_in_all():
    assert len(length_eval.EAR_TOPICS) == 10
    assert set(length_eval.EAR_MUST_PASS) <= set(E.RULES.values())
