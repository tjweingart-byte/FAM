"""Structured scripts in tagged sections, not JSON (PROBLEMS.md §930, P4.8,
decision D12). Each feed-based test of `test_structured_script.py` has a twin
here with the same expectation; then the forgiving cases (a missing
`</body>`, a `<closing>` alias, a stray `<note>`) and the four quotation rows
that cost JSON episodes their rest. No key, no model.
"""
from __future__ import annotations

import dataclasses
import random

import pytest

import config
import episode_length as L
import script_generator as sg
import structured_script as S


def _feed(stream, text, seed=0):
    rng = random.Random(seed)
    out, i = "", 0
    while i < len(text):
        n = rng.randint(1, 9)
        out += stream.feed(text[i:i + n])
        i += n
    return out + stream.finish()


def _doc(**over):
    doc = {"angle": "The win puts them top of the division.",
           "lede": "The Eagles beat the Giants 24-17 on Sunday. It was their fifth straight win.",
           "nut_graf": "That puts them first in the East. One more win clinches the division.",
           "body_points": ["the defence", "the schedule"],
           "body": ["The defence held the Giants to 61 rushing yards.",
                    "Philadelphia's last three games are at home."],
           "close": "They play Dallas on December 21."}
    doc.update(over)
    return doc


def _tags(doc) -> str:
    body = "\n".join(f"<p>{p}</p>" for p in doc["body"])
    return (f"<angle>{doc['angle']}</angle>\n<lede>{doc['lede']}</lede>\n"
            f"<nut>{doc['nut_graf']}</nut>\n<points>{'; '.join(doc['body_points'])}</points>\n"
            f"<body>\n{body}\n</body>\n<close>{doc['close']}</close>")


def _stream(kind="myfam"):
    return S.TaggedStream(L.structure(kind))


@pytest.fixture()
def tags_on(monkeypatch):
    on = dataclasses.replace(config.settings, structured_format="tags")
    monkeypatch.setattr(config, "settings", on)
    monkeypatch.setattr(sg, "settings", on)


# --- the twins ------------------------------------------------------------------
def test_any_chunking_speaks_the_same_text():
    text = ("<<SAY: Saquon = SACK-won>>\n" + _tags(_doc())
            + "\n<<TITLE: Eagles top the East>>\n<<SUMMARY: x>>")
    outs = {_feed(_stream(), text, seed) for seed in range(12)}
    assert len(outs) == 1
    out = outs.pop()
    assert out.startswith("<<SAY: Saquon = SACK-won>>\n")
    assert "The Eagles beat the Giants 24-17 on Sunday." in out
    assert "puts them top" not in out
    assert "the schedule" not in out
    assert out.index("Dallas") < out.index("<<TITLE:")
    assert "<lede>" not in out and "<p>" not in out


@pytest.mark.before_ear
def test_a_section_past_its_sentence_limit_is_cut():
    stream = _stream()
    out = _feed(stream, _tags(_doc(lede="One. Two. Three. Four.")))
    assert "One. Two." in out and "Three." not in out
    assert stream.record()["lede"]["dropped_sentences"] == 2
    assert any("The lede is 4 sentences" in v for v in stream.violations())


def test_the_body_is_trimmed_from_the_bottom_and_the_close_kept():
    para = " ".join(["Word"] * 19) + "."
    stream = _stream()
    out = _feed(stream, _tags(_doc(body=[para] * 14)))
    record = stream.record()
    assert record["body"]["trimmed_paragraphs"] > 0 and record["trimmed"]
    assert out.rstrip().endswith("They play Dallas on December 21.")
    assert L.count_words(out) <= L.structure("myfam").script_cap_words
    assert stream.kept == list(range(record["body"]["spoken_paragraphs"]))
    assert any("The body is" in v for v in stream.violations())


@pytest.mark.before_ear
def test_a_clean_script_has_no_violations():
    stream = _stream()
    _feed(stream, _tags(_doc()))
    assert stream.violations() == []
    assert S.revise_instruction(stream) == ""
    assert stream.points == ["the defence", "the schedule"]
    assert stream.record()["mode"] == "tags"


def test_a_long_sentence_is_named_with_its_count():
    stream = _stream()
    _feed(stream, _tags(_doc(body=[" ".join(["word"] * 30) + "."])))
    found = S.revise_instruction(stream)
    assert "30 words" in found and "never by squeezing" in found


def test_prose_is_spoken_as_prose():
    text = "The Eagles beat the Giants on Sunday, and that matters. <<TITLE: x>>"
    stream = _stream()
    assert _feed(stream, text) == text
    assert stream.mode == "prose"
    assert stream.violations() == ["It was not written in the tagged sections asked for."]


def test_an_answer_cut_off_mid_lede_hands_on_its_tail():
    stream = _stream()
    out = stream.feed("<angle>a</angle><lede>The Eagles won. They are fir")
    out += stream.finish()
    assert out.strip() == "The Eagles won. They are fir"


@pytest.mark.before_ear
def test_json_written_anyway_is_read_as_json():
    import json

    stream = _stream()
    out = _feed(stream, json.dumps(_doc()))
    assert "The Eagles beat the Giants 24-17 on Sunday." in out
    assert stream.format == "json" and stream.violations() == []


# --- the forgiving cases ------------------------------------------------------
@pytest.mark.before_ear
def test_a_missing_close_body_tag_is_closed_by_the_next_section():
    text = _tags(_doc()).replace("</body>", "")
    stream = _stream()
    out = _feed(stream, text)
    assert "Philadelphia's last three games are at home." in out
    assert out.rstrip().endswith("They play Dallas on December 21.")
    assert stream.violations() == []


def test_a_closing_alias_is_the_close():
    text = _tags(_doc()).replace("<close>", "<closing>").replace("</close>", "</closing>")
    stream = _stream()
    out = _feed(stream, text)
    assert out.rstrip().endswith("They play Dallas on December 21.")
    assert stream.unknown == []


def test_a_stray_note_is_not_spoken_and_is_recorded():
    text = _tags(_doc()).replace("<close>", "<note>check the date</note>\n<close>")
    stream = _stream()
    out = _feed(stream, text)
    assert "check the date" not in out
    assert stream.unknown == ["note"]
    assert out.rstrip().endswith("They play Dallas on December 21.")


def test_text_outside_every_tag_is_not_spoken_and_a_lone_angle_bracket_is_text():
    text = "Here it is:\n" + _tags(_doc(nut_graf="Scores went 3 < 4 in the end. One more win clinches it."))
    stream = _stream()
    out = _feed(stream, text)
    assert "Here it is" not in out
    assert "Scores went 3 < 4 in the end." in out


def test_closing_lines_end_an_open_close():
    text = _tags(_doc()).replace("</close>", "") + "\n<<TITLE: Eagles top the East>>"
    stream = _stream()
    out = _feed(stream, text)
    assert "They play Dallas on December 21." in out
    assert out.index("Dallas") < out.index("<<TITLE: Eagles top the East>>")


# --- the four quotation rows (section 1b), through the writer's reader ---------
def _structured_plan():
    plan = sg.plan_episode("eagles", 1.5)
    return dataclasses.replace(plan, structured=True, length_kind="myfam",
                               evidence="Eagles 24 Giants 17.")


def _read(text, step=7):
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_structured_plan(), notes)
    spoken = []
    for i in range(0, len(text), step):
        spoken += reader.feed(text[i:i + step])
    spoken += reader.finish()
    return [str(getattr(s, "sentence", s)) for s in spoken], notes, reader


@pytest.mark.parametrize("lede,body1", [
    ('The Eagles beat the Giants. The coach called the stretch "concerning" in a radio interview.',
     "The defence held them to 61 yards."),
    ('The Eagles beat the Giants. Hurts left the field and said "not today" to reporters.',
     "The defence held them to 61 yards."),
    ("The Eagles beat the Giants. It was their fifth straight win.",
     'The line moved to 3" on the spread.'),
    ("The Eagles beat the Giants. It was their fifth straight win.",
     'The coach said "we are not good enough right now.'),
])
def test_quotation_marks_are_text_and_every_section_is_spoken(tags_on, lede, body1):
    doc = _doc(lede=lede, body=[body1, "Philadelphia has three home games left."],
               nut_graf="That puts them first in the East. One more win clinches it.")
    text = _tags(doc) + "\n<<TITLE: Eagles top the East>>\n<<NEXT: how the Eagles clinch>>"
    for step in (1, 7, 48):
        spoken, notes, reader = _read(text, step)
        said = " ".join(spoken)
        assert isinstance(reader.structured, S.TaggedStream)
        assert lede.split(". ", 1)[1].split('"')[0] in said
        assert "Philadelphia has three home games left." in said
        assert "They play Dallas on December 21." in said
        assert notes.title == "Eagles top the East"
        assert notes.thread == "how the Eagles clinch"


# --- the switch, the prompt and the revision ---------------------------------
def test_json_is_the_default_until_the_examples_are_in():
    assert config.settings.structured_format == "json"
    assert type(S.new_stream(_structured_plan())) is S.StructuredStream
    assert "one JSON object" in sg.structured_length_blocks(_structured_plan())[0]


def test_tags_ask_for_tags_and_say_lines_before_the_angle(tags_on):
    assert isinstance(S.new_stream(_structured_plan()), S.TaggedStream)
    block = sg.structured_length_blocks(_structured_plan())[0]
    assert "<lede>...</lede>" in block and "nothing escaped" in block
    assert "JSON" not in block
    plan = dataclasses.replace(_structured_plan(), query="who is Sagapolutele")
    assert "before <angle> - every one of them" in sg.build_prompt(plan)


@pytest.mark.before_ear
def test_the_revision_shows_the_tags():
    stream = _stream()
    _feed(stream, _tags(_doc()))
    text = stream.as_text()
    again = _stream()
    out = _feed(again, text)
    assert "The Eagles beat the Giants 24-17 on Sunday." in out
    assert again.violations() == [] and again.points == stream.points
