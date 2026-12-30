"""A script's own JSON is never spoken (PROBLEMS.md §1005).

The owner, 2026-12-30, over a caption reading `This de{"angle.`: a tile tapped
before it was written ahead is written by two writer calls (Shakespeare's
tandem, §456), and since §882 both answer with a JSON object. One reader read
the second object *inside* the first one's half-written string, so a scrap of
JSON was said, and then the planning line that is never meant to be heard - or
nothing more at all, when the hand-over fell between two fields.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import re

import pytest

import cache as cache_mod
import script_generator as sg
import structured_script as ss
import test_editor_tandem_456 as tandem
from agents import editor, netenyahu

ANGLE = ("Insiders call the Davis deal a sensible gamble, but losing Green is "
         "the part that hurts.")
CLOSING = ("\n<<TITLE: Davis and Green Swap Coasts>>\n<<SUMMARY: The trade.>>\n"
           "<<NEXT: what the 2032 pick is worth>>")
LEDE = ("The Warriors are trading for Anthony Davis, sending out Draymond Green, "
        "Kristaps Porzingis, Moses Moody and a first-round pick. "
        "It is not official yet.")
FIRST = json.dumps({
    "angle": "Why the trade happened.", "lede": LEDE,
    "nut_graf": "This deal ends an era in San Francisco. Four banners hang from it.",
    "body_points": ["age"], "body": ["Davis is hurt often."],
    "close": "The league hears it Thursday."}) + CLOSING
SECOND_DOC = {
    "angle": ANGLE, "lede": "",
    "nut_graf": "Green anchored four title teams. Davis gives Curry one more run.",
    "body_points": ["the medical history"],
    "body": ["Davis has missed long stretches in three straight seasons.",
             "Moody was their best young wing, and he had started forty games "
             "by the time the two front offices agreed on the last pick."],
    "close": "The trade can be filed on Thursday morning."}
SECOND = json.dumps(SECOND_DOC) + CLOSING
REST = ["Green anchored four title teams.", "Davis gives Curry one more run.",
        "Davis has missed long stretches in three straight seasons.",
        SECOND_DOC["body"][1],
        "The trade can be filed on Thursday morning."]


@pytest.fixture(autouse=True)
def fresh():
    editor.reset()
    yield
    editor.reset()


def _plan():
    return dataclasses.replace(
        sg.plan_episode("davis green trade", 1.5), search=False,
        evidence=tandem.EVIDENCE, structured=True, length_kind="myfam",
        length_mode="content_driven")


def _run(monkeypatch, texts=(FIRST, SECOND), chunk=3, words=20, **kw):
    tandem.settings_for(monkeypatch, words=words)
    changed = dataclasses.replace(sg.settings, continue_short=False)
    monkeypatch.setattr(sg, "settings", changed)
    tandem.shakespeare(monkeypatch, delay=0.01)
    gen, asked, _ = tandem.generator(texts=texts, chunk=chunk, **kw)
    notes = sg.ScriptNotes()
    notes.agents = netenyahu.EpisodeRun(("editor",), {})

    async def go():
        return [str(s) async for s in gen.stream_prepared(_plan(), notes)]

    return asyncio.run(go()), notes, asked


def _clean(spoken):
    said = " ".join(spoken)
    assert not re.search(r'[{}]|"angle|nut_graf|body_points', said), said
    assert "sensible gamble" not in said and "Why the trade happened" not in said, said


@pytest.mark.parametrize("words", (20, 28))
@pytest.mark.parametrize("chunk", (1, 2, 3, 4, 5, 7))
def test_a_hand_over_reads_the_second_answer_from_its_start(monkeypatch, chunk, words):
    """Wherever the hand-over falls: mid-sentence, or between two fields."""
    spoken, notes, _ = _run(monkeypatch, chunk=chunk, words=words)
    assert notes.editor_tandem == "handed_over"
    _clean(spoken)
    assert spoken[0].startswith("The Warriors are trading for Anthony Davis")
    assert spoken[-len(REST):] == REST
    assert notes.title == "Davis and Green Swap Coasts"
    assert notes.incomplete == "" and not notes.structure_leaked


def test_the_second_call_is_told_which_parts_were_heard(monkeypatch):
    _, _, asked = _run(monkeypatch)
    text = asked[1]["messages"][0]["content"][-1]["text"]
    assert 'The listener has heard "lede"' in text and "leave it empty" in text
    assert "The listener has heard" not in asked[0]["messages"][0]["content"][-1]["text"]


def test_a_lede_told_again_in_other_words_is_not_said_twice(monkeypatch):
    again = json.dumps(dict(SECOND_DOC, lede="Golden State has agreed to land "
                                             "Davis for Green.")) + CLOSING
    spoken, notes, _ = _run(monkeypatch, texts=(FIRST, again))
    assert "Golden State has agreed" not in " ".join(spoken)
    assert spoken[-len(REST):] == REST


def test_a_second_call_that_fails_gives_the_first_back_its_place(monkeypatch):
    for chunk in (1, 3):
        spoken, notes, _ = _run(monkeypatch, chunk=chunk, second_open_fails=True)
        assert notes.editor_tandem == "second_failed"
        alone = sg._ScriptReader(_plan(), sg.ScriptNotes())
        assert spoken == [str(s) for s in alone.feed(FIRST) + alone.finish()]


def test_a_second_call_cut_off_at_its_start_still_reads_as_no_close(monkeypatch):
    spoken, notes, _ = _run(monkeypatch, texts=(FIRST, " "))
    _clean(spoken)
    assert notes.incomplete == "it ended without its close"


def test_a_tagged_hand_over_is_the_same(monkeypatch):
    monkeypatch.setattr(ss, "tagged", lambda *_: True)

    def tags(doc):
        return (f"<angle>{doc['angle']}</angle>\n<lede>{doc['lede']}</lede>\n"
                f"<nut>{doc['nut_graf']}</nut>\n<points>one; two</points>\n<body>\n"
                + "".join(f"<p>{p}</p>\n" for p in doc["body"])
                + f"</body>\n<close>{doc['close']}</close>" + CLOSING)

    first = json.loads(FIRST.split("\n<<")[0])
    for chunk in (1, 3, 5):
        spoken, notes, asked = _run(monkeypatch, texts=(tags(first), tags(SECOND_DOC)),
                                    chunk=chunk)
        _clean(spoken)
        assert "<" not in " ".join(spoken) and spoken[-len(REST):] == REST
        assert "The listener has heard <lede>" in \
            asked[1]["messages"][0]["content"][-1]["text"]


# -- the reader on its own ---------------------------------------------------
def _read(text, step, plan=None):
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(plan or _plan(), notes)
    out = []
    for i in range(0, len(text), step):
        out += reader.feed(text[i:i + step])
    out += reader.finish()
    return [str(s) for s in out], notes, reader


@pytest.mark.parametrize("step", (1, 3, 7, 48, 5000))
def test_one_answer_that_begins_again_anywhere(step):
    """Cut the first answer at every place and let the whole second follow."""
    first = FIRST.split("\n<<")[0]
    for cut in range(1, len(first), 1 if step == 7 else 9):
        spoken, notes, _ = _read(first[:cut] + SECOND, step)
        said = " ".join(spoken)
        assert not re.search(r'[{}]|"angle|nut_graf|body_points', said), (cut, said)
        # Past the angle: its first few letters may still be read as prose.
        if cut > first.index('"lede"'):
            assert "sensible gamble" not in said, (cut, said)
            assert spoken[-1] == REST[-1], (cut, said)


@pytest.mark.parametrize("step", (1, 7, 5000))
@pytest.mark.parametrize("field", ("nut_graf", "body_points", "close"))
def test_a_string_never_closed_ends_where_the_next_field_starts(step, field):
    text = SECOND.replace(f'", "{field}"', f', "{field}"')
    text = text.replace(f'"], "{field}"', f', "{field}"')
    spoken, _, _ = _read(text, step)
    _clean(spoken)
    assert spoken == REST


def test_quotation_marks_before_a_colon_are_words():
    doc = json.dumps(dict(SECOND_DOC, nut_graf="He called it QQaQQ: a mess. It was."))
    spoken, _, _ = _read(doc.replace("QQ", '"'), 3)
    assert spoken[0] == 'He called it "a": a mess.'
    assert spoken[-1] == REST[-1]


@pytest.mark.parametrize("step", (1, 5, 5000))
@pytest.mark.parametrize("lead", ("", "```json\n", "Here is the rest:\n"))
def test_a_plain_writer_that_answers_in_json_is_read_as_one(step, lead):
    """Search, Go Deeper and the continuation (§903) read plain text; the
    continuation is asked under the structured prompt."""
    plan = dataclasses.replace(_plan(), structured=False, length_kind="",
                               length_mode="")
    spoken, notes, _ = _read(lead + SECOND, step, plan)
    _clean(spoken)
    assert spoken == REST
    assert notes.title == "Davis and Green Swap Coasts"


def test_plain_text_passes_untouched():
    text = 'The deal is done. He said "no": it was "a mess", and {odd} marks stay.'
    for step in (1, 4, 500):
        stream = ss.prose_stream("search")
        out = "".join(stream.feed(text[i:i + step]) for i in range(0, len(text), step))
        assert out + stream.finish() == text


# -- the last gate, what is kept, and what already was -----------------------
LEAKS = ('This de{"angle.', '{"angle.', 'Two titles., "nut_graf.',
         'It ended so.", "close": "The trade is filed.')
FINE = ('He said "no": the deal was "a mess".', 'The word "close" was used twice.',
        'What an angle: "never again," she said.',
        'He called it "a mess": "never again," she said.',
        'She praised its "angle on the war" twice.', 'They buried the "lede".',
        'The vote was "close": "we lost by one," he said.',
        'He said "no", "never": both were lies.')


def test_the_gate_refuses_every_piece_of_json():
    for text in LEAKS:
        assert sg.speakable_sentence(text) == ("", sg.STRUCTURE_LEAK)
    for text in FINE:
        assert sg.speakable_sentence(text) == (text, "")


def test_an_episode_that_leaked_is_never_kept():
    notes = sg.ScriptNotes()
    assert sg._gate(LEAKS[0], _plan(), notes) == "" and notes.structure_leaked
    sg._note_incomplete(_plan(), notes, REST)
    assert sg.not_kept(notes, "davis green trade", "tap")


@pytest.mark.parametrize("store", ("memory", "sqlite"))
def test_kept_episodes_that_leaked_are_retired_once(store, tmp_path):
    kept = (cache_mod.MemoryScriptCache() if store == "memory" else
            cache_mod.SqliteScriptCache(str(tmp_path / "scripts.db")))
    bad, worse, good = "a" * 64, "b" * 64, "c" * 64
    kept.put(bad, [LEDE, LEAKS[0], ANGLE], 3600, query="davis trade")
    kept.put(worse, [LEDE, LEAKS[2]], 3600, query="davis again")
    kept.put(good, list(FINE), 3600, query="another")
    heard = cache_mod.episode_id(bad, kept.sourced_at(bad))
    assert kept.retire_leaked() == 2
    assert kept.get(bad) is None and kept.get(worse) is None
    assert kept.get(good) == list(FINE)
    # A listener's history still replays what they heard.
    assert kept.resolve_episode(heard)
    assert kept.retire_leaked() == 0


def test_two_servers_retiring_one_episode_keep_its_audio(tmp_path):
    """The second to reach it finds the row gone and touches nothing."""
    kept = cache_mod.SqliteScriptCache(str(tmp_path / "scripts.db"))
    key = "a" * 64
    kept.put(key, [LEDE, LEAKS[0]], 3600, query="davis trade")
    sourced = kept.sourced_at(key)
    kept.put_audio(key, "v", 24000, b"\0\0" * 2400, [LEDE], [0.0])
    target = kept.retire(key)
    assert target and kept.has_audio(target, "v", 24000)
    assert kept._archive(key, sourced) == ""
    assert kept.has_audio(target, "v", 24000)


def test_the_sweep_runs_at_boot():
    import inspect

    import app

    assert "retire_leaked" in inspect.getsource(app._warm_filing)
