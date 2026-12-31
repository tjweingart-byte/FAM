"""Structured scripts (PROBLEMS.md §882): the JSON reader, its limits, the
config's derived numbers and the writer's reader around it. No key, no model."""
import pytest
import dataclasses
import json
import random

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


def _stream(kind="myfam"):
    return S.StructuredStream(L.structure(kind))


# --- the config and its derived numbers ---------------------------------------

def test_the_numbers_are_derived_from_one_config():
    s = L.structure("myfam")
    assert s.target_words == 225                # 90 s at 150 wpm
    # (135 - 10 margin - 5 non-script audio) * 150 / 60; 8 s of non-script
    # audio (292 words) until the tail became a 1.5 s breath (§931, P5.4)
    assert s.script_cap_words == 300
    assert s.body_target_words == s.target_words - s.typical_frame_words
    assert s.body_max_words == s.script_cap_words - s.frame_max_words + 45
    assert s.body_room(0) == s.script_cap_words - s.section("close").max_words


def test_the_valve_and_voice_stop_are_the_cap_now():
    assert L.valve_words("myfam") == L.structure("myfam").script_cap_words
    assert L.valve_seconds("myfam") <= 135


def test_only_browse_kinds_are_structured():
    for kind in ("myfam", "dailyfam", "trending", "startup", "push"):
        assert L.structured_output(kind)
    assert not L.structured_output("search")
    assert not L.structured_output("")


# --- the splitter ---------------------------------------------------------------

def test_the_splitter_keeps_abbreviations_decimals_and_quotes():
    got = S.split_sentences('He said "Go." Then Dr. Smith left at 7 p.m. Friday. '
                            'Prices rose 3.5% on the U.S. market. Done')
    assert got == ['He said "Go."', "Then Dr. Smith left at 7 p.m. Friday.",
                   "Prices rose 3.5% on the U.S. market.", "Done"]


# --- the stream -----------------------------------------------------------------

def test_any_chunking_speaks_the_same_text():
    text = "<<SAY: Saquon = SACK-won>>\n```json\n" + json.dumps(_doc()) \
        + "\n```\n<<TITLE: Eagles top the East>>\n<<SUMMARY: x>>"
    outs = {_feed(_stream(), text, seed) for seed in range(12)}
    assert len(outs) == 1
    out = outs.pop()
    assert out.startswith("<<SAY: Saquon = SACK-won>>\n")
    assert "The Eagles beat the Giants 24-17 on Sunday." in out
    assert "puts them top" not in out          # the angle is never spoken
    assert "the defence held" not in out.lower().replace("the defence held the", "")
    assert "the schedule" not in out           # nor the points
    assert out.index("Dallas") < out.index("<<TITLE:")
    assert "```" not in out


def test_escapes_and_unicode_are_read():
    text = json.dumps(_doc(lede="LEDE")).replace(
        '"LEDE"', r'"Their \"fifth\" win.\nIt came in Cr\u00e8vecoeur."')
    out = _feed(_stream(), text)
    assert 'Their "fifth" win. It came in Crèvecoeur.' in out


@pytest.mark.before_ear
def test_a_section_past_its_sentence_limit_is_cut():
    doc = _doc(lede="One. Two. Three. Four.")
    stream = _stream()
    out = _feed(stream, json.dumps(doc))
    assert "One. Two." in out and "Three." not in out
    assert stream.record()["lede"]["dropped_sentences"] == 2
    assert any("The lede is 4 sentences" in v for v in stream.violations())


def test_the_body_is_trimmed_from_the_bottom_and_the_close_kept():
    para = " ".join(["Word"] * 19) + "."          # 20 words a paragraph
    doc = _doc(body=[para] * 14)
    stream = _stream()
    out = _feed(stream, json.dumps(doc))
    record = stream.record()
    assert record["body"]["trimmed_paragraphs"] > 0
    assert record["trimmed"]
    assert out.rstrip().endswith("They play Dallas on December 21.")
    assert L.count_words(out) <= L.structure("myfam").script_cap_words
    kept = record["body"]["spoken_paragraphs"]
    assert stream.kept == list(range(kept))     # from the top, in order
    assert any("The body is" in v for v in stream.violations())


@pytest.mark.before_ear
def test_a_clean_script_has_no_violations():
    stream = _stream()
    _feed(stream, json.dumps(_doc()))
    assert stream.violations() == []
    assert S.revise_instruction(stream) == ""
    assert stream.as_json()["body_points"] == ["the defence", "the schedule"]


def test_a_long_sentence_is_named_with_its_count():
    long = " ".join(["word"] * 30) + "."
    stream = _stream()
    _feed(stream, json.dumps(_doc(body=[long])))
    found = S.revise_instruction(stream)
    assert "30 words" in found and "never by squeezing" in found


def test_prose_is_spoken_as_prose():
    text = "The Eagles beat the Giants on Sunday, and that matters. <<TITLE: x>>"
    stream = _stream()
    assert _feed(stream, text) == text
    assert stream.mode == "prose"
    assert stream.violations() == ["It was not written as the JSON object asked for."]


def test_an_answer_cut_off_mid_lede_hands_on_its_tail():
    stream = _stream()
    out = stream.feed('{"angle": "a", "lede": "The Eagles won. They are fir')
    out += stream.finish()
    assert out.strip() == "The Eagles won. They are fir"


def test_new_stream_only_for_structured_plans():
    plan = sg.plan_episode("eagles", 1.5, search=False)
    assert S.new_stream(plan) is None
    plan = dataclasses.replace(plan, structured=True, length_kind="myfam")
    assert isinstance(S.new_stream(plan), S.StructuredStream)


# --- inside the writer's reader -------------------------------------------------

def _structured_plan():
    plan = sg.plan_episode("eagles giants", 1.5, search=False)
    return dataclasses.replace(plan, structured=True, length_kind="myfam",
                               length_mode="content_driven")


def test_the_reader_speaks_the_sections_and_keeps_the_markers():
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_structured_plan(), notes)
    text = json.dumps(_doc()) + "\n<<TITLE: Eagles top the East>>\n" \
        "<<NEXT: how the Eagles clinch the division>>"
    spoken = []
    for i in range(0, len(text), 7):
        spoken += reader.feed(text[i:i + 7])
    spoken += reader.finish()
    said = " ".join(spoken)
    assert said.startswith("The Eagles beat the Giants 24-17 on Sunday.")
    assert "They play Dallas on December 21." in said
    assert "{" not in said and "angle" not in said
    assert notes.thread == "how the Eagles clinch the division"
    assert notes.length["structure"]["mode"] == "json"
    assert notes.structured_stream is reader.structured


def test_a_plain_plan_has_no_structured_reader():
    reader = sg._ScriptReader(sg.plan_episode("eagles", 1.5, search=False), None)
    assert reader.structured is None


# --- the prompt, the examples, the one revision ---------------------------------

def test_the_prompt_takes_every_number_from_the_config():
    s = L.structure("myfam")
    prompt = sg.build_prompt(_structured_plan())
    for number in (s.target_words, s.script_cap_words, s.body_target_words,
                   s.body_max_words, s.max_sentence_words, s.lede.max_words,
                   s.nut_graf.max_words, s.close.max_words):
        assert str(number) in prompt
    assert prompt.index('"angle"') < prompt.index('"lede"') \
        < prompt.index('"body_points"') < prompt.index('"close"')
    assert "Begin." in prompt and "<<TITLE:" in prompt
    # A search plan keeps its own passage.
    assert '"angle"' not in sg.build_prompt(sg.plan_episode("eagles", 1.5, search=False))


def test_the_structured_system_shows_short_examples_without_counts():
    text = sg.system_prompt(True)
    assert sg.STRUCTURED_EXAMPLES and '<example query="how did apollo 13 get home">' in text
    assert 'words="' not in text
    assert text != sg.system_prompt()
    assert sg.system_prompt(False) == sg.system_prompt()


@pytest.mark.before_ear
def test_every_structured_example_holds_the_limits():
    assert len(sg.STRUCTURED_EXAMPLES) >= 2
    for query, script in sg.STRUCTURED_EXAMPLES:
        stream = _stream()
        out = _feed(stream, json.dumps(script))
        assert stream.violations() == [], query
        assert L.count_words(out) <= L.structure("myfam").target_words, query


class _Usage:
    input_tokens, output_tokens = 100, 10
    cache_read_input_tokens = cache_creation_input_tokens = 0


class _Message:
    usage = _Usage()

    def __init__(self, text):
        self.content = [type("B", (), {"type": "text", "text": text})()]


def _generator(answer):
    asked = []

    class _Messages:
        async def create(self, **kwargs):
            asked.append(kwargs)
            return _Message(answer)

    gen = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
    gen.client = type("C", (), {"messages": _Messages()})()
    return gen, asked


def _written(doc):
    import asyncio  # noqa: F401

    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_structured_plan(), notes)
    sentences = reader.feed(json.dumps(doc)) + reader.finish()
    return notes, sentences


@pytest.mark.before_ear
def test_a_script_that_broke_a_limit_is_revised_once():
    import asyncio

    notes, sentences = _written(_doc(lede="One. Two. Three."))
    gen, asked = _generator(json.dumps(_doc()))
    import script_edits

    # The whole script again: `REWRITE_EDITS=0` since §1011, whose own way is
    # `tests/test_script_edits_1011.py`.
    with script_edits.using(False):
        out = asyncio.run(gen.settle_length(_structured_plan(), notes, sentences))
    assert len(asked) == 1
    ask = asked[0]["messages"][0]["content"]
    assert "The lede is 3 sentences; it must be 1 to 2." in ask
    assert "cutting the lowest-value points" in ask
    assert notes.length["revised"] is True
    assert " ".join(out).startswith("The Eagles beat the Giants")


def test_a_revision_that_is_no_better_is_not_kept():
    import asyncio

    notes, sentences = _written(_doc(lede="One. Two. Three."))
    gen, _ = _generator("Sorry, here is prose instead of the object you asked for.")
    out = asyncio.run(gen.settle_length(_structured_plan(), notes, sentences))
    assert out == sentences
    assert notes.length["revised"] is False


@pytest.mark.before_ear
def test_a_clean_script_costs_no_call():
    import asyncio

    notes, sentences = _written(_doc())
    gen, asked = _generator("{}")
    assert asyncio.run(gen.settle_length(_structured_plan(), notes, sentences)) == sentences
    assert asked == []
    assert notes.length["violations"] == []


# --- search and Go Deeper: the length chosen holds ------------------------------

def test_a_search_prompt_has_the_four_parts_sized_by_its_time():
    for minutes, body in ((1.5, None), (3, None)):
        plan = sg.plan_episode("why did the fed hold rates", minutes, search=False)
        prompt = sg.build_prompt(plan)
        assert "Build it in four parts" in prompt
        expected = plan.body_budget - L.structure("search").typical_frame_words
        assert f"about {expected} words" in prompt
        assert '"angle"' not in prompt


def test_a_kept_browse_script_longer_than_a_search_chose_is_not_played():
    import pipeline

    search = sg.plan_episode("eagles giants", 1.5, search=False)
    long = ["word " * 20 + "."] * 14        # about 280 words, near two minutes
    short = ["word " * 20 + "."] * 9         # about 180 words, 72 seconds
    assert pipeline._runs_past_selected(search, long)
    assert not pipeline._runs_past_selected(search, short)
    # A browse tap, a replay of a heard episode, a replay surface: what was kept.
    browse = dataclasses.replace(search, length_mode="content_driven")
    assert not pipeline._runs_past_selected(browse, long)
    assert not pipeline._runs_past_selected(dataclasses.replace(search, cached_only=True), long)
    assert not pipeline._runs_past_selected(dataclasses.replace(search, episode="k:1"), long)
    # A five-minute search plays it.
    assert not pipeline._runs_past_selected(
        sg.plan_episode("eagles giants", 5, search=False), long)


# --- sports: injuries last, and only a major player's ---------------------------

def test_a_sports_episode_is_told_injuries_go_last_and_only_a_major_players():
    from episode_intelligence import Brief

    sports = dataclasses.replace(sg.plan_episode("nuggets warriors preview", 1.5, search=False),
                                 brief=Brief(live_domain="sports"))
    prompt = sg.build_prompt(sports)
    assert "never open with the injury report" in prompt
    assert "a major player" in prompt and "near the end" in prompt
    other = sg.plan_episode("why did the fed hold rates", 1.5, search=False)
    assert "injury report" not in sg.build_prompt(other)


def test_the_player_report_and_the_deep_preview_put_injuries_last():
    import inspect

    import episode_intelligence
    import live_facts

    assert "Never open on the injury report" in inspect.getsource(live_facts)
    preview = episode_intelligence.SPORTS_DEPTH_SHAPES["sports_preview"]
    assert preview.index("injur") > preview.index("forecast markets")
    assert "only when a leading player is out or doubtful" in preview


# --- the first measurement's four fixes (§882) ----------------------------------

def test_a_body_that_retells_the_lede_is_asked_to_change():
    doc = _doc(
        lede="Ukraine and Russia may pause fighting over the Christmas and New Year "
             "holidays. Ukrainian President Zelenskyy says he has agreed in principle.",
        body=["Zelenskyy says he has agreed in principle to a ceasefire over "
              "Christmas and New Year.", "The defence held the Giants to 61 yards."])
    stream = _stream()
    _feed(stream, json.dumps(doc))
    assert stream.repeats() == ["Zelenskyy says he has agreed in principle to a "
                                "ceasefire over Christmas and New Year."]
    assert any("retells what was already said" in v for v in stream.violations())
    assert stream.record()["repeats"] == 1


def test_the_examples_do_not_repeat_themselves():
    for _query, script in sg.STRUCTURED_EXAMPLES:
        stream = _stream()
        _feed(stream, json.dumps(script))
        assert stream.repeats() == []


def test_a_lede_a_check_removed_is_marked_for_the_revision():
    stream = _stream()
    _feed(stream, json.dumps(_doc()))
    stream.note_heard(["That puts them first in the East.",
                       "One more win clinches the division."])
    assert stream.lede_lost
    assert any("The lede was not spoken" in v for v in stream.violations())
    kept = _stream()
    _feed(kept, json.dumps(_doc()))
    kept.note_heard(["The Eagles beat the Giants 24-17 on Sunday."])
    assert not kept.lede_lost


def test_the_reader_notes_a_lede_the_score_guard_removed():
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_structured_plan(), notes)
    reader.feed(json.dumps(_doc()))
    # As the score guard would: the lede's sentences never passed on.
    reader.heard = [h for h in reader.heard if "24-17" not in h and "fifth" not in h]
    reader.finish()
    assert notes.structured_stream.lede_lost


def test_sports_is_known_by_team_league_or_sport_named():
    for query in ("What's new with the Philadelphia Eagles",
                  "The NFL's biggest storylines this week",
                  "What happened in curling this weekend"):
        assert sg._is_sports(sg.plan_episode(query, 1.5, search=False)), query
    for query in ("What did the Federal Reserve decide this week",
                  "Why is the stock market moving today"):
        assert not sg._is_sports(sg.plan_episode(query, 1.5, search=False)), query


def test_the_planner_holds_injuries_back_but_a_major_players():
    import length_planner

    assert "an injury is a beat only when a major player" in length_planner.PLANNER_PROMPT
    assert "never the lead" in length_planner.PLANNER_PROMPT


def test_the_writer_is_told_never_to_retell():
    prompt = sg.build_prompt(_structured_plan())
    assert "never retell the lede or the nut graf" in prompt
    assert "a close that repeats the lede is a recap" in prompt


# --- the next two fixes (§882, third run) ---------------------------------------

def test_the_figure_guard_reads_decimals_said_as_one_number():
    import figure_guard

    assert figure_guard.figures_in("four point fifteen percent") == [(4.15, 2, "percent")]
    assert figure_guard.figures_in("four point twenty-five percent") == [(4.25, 2, "percent")]
    assert figure_guard.figures_in("three point two five percent") == [(3.25, 2, "percent")]
    assert figure_guard.figures_in("one point zero five percent") == [(1.05, 2, "percent")]


def test_which_session_is_latest_is_never_said():
    for said in ("Markets are closed on Saturday, so the last session was Friday, "
                 "December eleventh.",
                 "Markets were shut today, so the last session with a reported close "
                 "is Thursday, December tenth.",
                 "So Thursday is the most recent day the story can describe.",
                 "The closing figures we can report are from Thursday."):
        assert sg.is_material_sentence(said), said
    for world in ("Markets are closed on Monday for Christmas.",
                  "The last session of Congress ended in March.",
                  "It was the last trading day of the year, so the most recent close "
                  "set a record.",
                  "Stocks were closed for Juneteenth, so the last day of the week was "
                  "Thursday."):
        assert not sg.is_material_sentence(world), world


def test_a_markets_episode_is_told_which_session_to_report():
    markets = sg.plan_episode("What happened in the markets today and why", 1.5, search=False)
    assert sg.MARKET_SESSIONS in sg.build_prompt(markets)
    fed = sg.plan_episode("What did the Federal Reserve decide this week", 1.5, search=False)
    assert sg.MARKET_SESSIONS not in sg.build_prompt(fed)


def test_a_plain_text_kind_keeps_its_margin_under_the_hard_cap():
    """Merging Main (§883): the top five (§877, ceiling 90 s, 225 words) is
    plain text, so its valve keeps the old margin - never 90 s and 180 words,
    which cut its fifth story and close - and never passes the 2:15 cap."""
    import episode_length as L

    assert not L.structured_output("roundup")
    assert L.valve_words("roundup") >= L.limits_for("roundup").ceiling_words
    assert 90 < L.valve_seconds("roundup") <= L.valve_seconds("dailyfam") == 135
    assert L.valve_words("roundup") <= L.limits_for("").ceiling_words


# --- §921: a quotation mark the writer did not escape -------------------------

def _raw_doc(lede, body1, close="They play Dallas on December 21."):
    """A six-section script written by hand, so a mark can be left unescaped
    exactly as a writer leaves it."""
    return ('{"angle": "The win puts them top.", '
            f'"lede": "{lede}", '
            '"nut_graf": "That puts them first in the East. One more win clinches it.", '
            '"body_points": ["the defence", "the schedule"], '
            f'"body": ["{body1}", "Philadelphia has three home games left."], '
            f'"close": "{close}"}}'
            "\n<<TITLE: Eagles top the East>>\n<<NEXT: how the Eagles clinch>>")


def _read(text, step=7):
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(_structured_plan(), notes)
    spoken = []
    for i in range(0, len(text), step):
        spoken += reader.feed(text[i:i + step])
    spoken += reader.finish()
    return [str(getattr(s, "sentence", s)) for s in spoken], notes, reader


def _letters_only(spoken):
    import re
    return all(len(re.findall(r"[A-Za-z]{2,}", s)) >= 2 for s in spoken)


def test_a_quoted_word_is_spoken_inside_its_sentence():
    for step in (1, 3, 7, 48):
        spoken, notes, reader = _read(_raw_doc(
            "The Eagles beat the Giants. The coach called the stretch "
            '"concerning" in a radio interview.',
            "The defence held them to 61 yards."), step)
        said = " ".join(spoken)
        assert 'called the stretch "concerning" in a radio interview.' in said
        assert "They play Dallas on December 21." in said
        assert not reader.structured.unknown and not reader.structured.lost_place


def test_a_quotation_in_the_lede_keeps_the_rest_of_its_sentence():
    spoken, _, _ = _read(_raw_doc(
        'The Eagles beat the Giants. Hurts left the field and said "not today" '
        "to reporters.", "The defence held them to 61 yards."))
    assert 'Hurts left the field and said "not today" to reporters.' in " ".join(spoken)


def test_one_stray_mark_costs_nothing():
    spoken, notes, reader = _read(_raw_doc(
        "The Eagles beat the Giants. It was their fifth straight win.",
        'The line moved to 3" on the spread.'))
    said = " ".join(spoken)
    assert "Philadelphia has three home games left." in said
    assert "They play Dallas on December 21." in said
    assert _letters_only(spoken)
    assert not reader.structured.unknown and not reader.structured.lost_place
    assert notes.thread == "how the Eagles clinch"
    assert notes.title == "Eagles top the East"


def test_a_quotation_never_closed_costs_nothing():
    spoken, notes, reader = _read(_raw_doc(
        "The Eagles beat the Giants. It was their fifth straight win.",
        'The coach said "we are not good enough right now.'))
    said = " ".join(spoken)
    assert "Philadelphia has three home games left." in said
    assert "They play Dallas on December 21." in said
    assert _letters_only(spoken)
    assert not reader.structured.unknown and not reader.structured.lost_place
    assert notes.title == "Eagles top the East"


def test_the_writers_own_keys_are_ignored_quietly():
    doc = _doc()
    doc["lede_check"] = "two sentences"
    doc["word_count"] = 212
    stream = _stream()
    _feed(stream, json.dumps(doc))
    assert stream.unknown == []


def test_a_punctuation_key_is_a_lost_place_not_a_section():
    stream = _stream()
    stream.key, stream.stack = "", ["{"]
    stream.mode, stream.expect = "json", "key"
    stream.raw = 'x' * 200
    for ch in '"],": "a"}':
        stream._char(ch)
    assert stream.unknown == [] and len(stream.lost_place) == 1


def test_an_object_that_never_closed_still_gives_its_closing_lines():
    text = ('{"angle": "x", "lede": "The Eagles won. They lead the East.", '
            '"body": ["The defence held.", ') + \
        "\n<<TITLE: Eagles top the East>>\n<<NEXT: how the Eagles clinch>>"
    spoken, notes, _ = _read(text)
    assert notes.title == "Eagles top the East"
    assert notes.thread == "how the Eagles clinch"


def test_known_limit_two_quoted_words_in_a_list_read_as_two_strings():
    # Pinned (§921): `"no", "never"` inside a sentence looks exactly like the
    # end of one string and the start of the next, so it is read that way.
    stream = _stream()
    _feed(stream, '{"lede": "She said "no", "never" again.", "close": "Done."}')
    assert stream.sections["lede"].raw == 'She said "no'
