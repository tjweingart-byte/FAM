"""An episode that contradicts itself (§880).

The Warriors-Nuggets episode said, in order: "Denver had led for much of the
night, and the score was tight through three periods." / Curry's fourth
quarter / "Golden State had actually led from the first quarter on, so this
was never really close." Golden State led at the end of every quarter, and an
NBA game has quarters. The first two sentences came from the writer's opening
call, written before the length planner's plan was in; the third was the
first sentence of the call written from the plan.

Held here: the scoreboard's score at the end of each part and the league's
word for its parts (`balldontlie_scores.flow_facts`); ScoreGuard reading
those lines as history, putting a wrong part-word right and removing a "led
for much of the night" the scoreboard rules out; and the two prompts on the
hand-over - the opening says only what is settled, the continuation never
corrects what was spoken."""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import balldontlie
import balldontlie_scores as bs
import live_facts
import score_guard
import script_generator as sg

import pytest

from tests.test_length_planner import browse, settings_for


@pytest.fixture(autouse=True)
def _plain_text_writer(monkeypatch):
    """The hand-over is the plain-text writer's (`STRUCTURED_SCRIPTS=0`): a
    structured browse script is written in one call, with no opening spoken
    before its plan (§882)."""
    settings_for(monkeypatch, structured_scripts=False)

NBA = balldontlie.LEAGUES["nba"]

#: The game as BALLDONTLIE's NBA rows carry it: per-quarter points, not
#: running totals (its docs' example, read 12.12). Quarter scores are the
#: game's real ones, 12.10.
FINAL_ROW = {
    "id": 1, "status": "Final", "period": 4, "postseason": False,
    "home_team": {"id": 10, "full_name": "Golden State Warriors"},
    "visitor_team": {"id": 8, "full_name": "Denver Nuggets"},
    "home_team_score": 142, "visitor_team_score": 117,
    "home_q1": 35, "home_q2": 26, "home_q3": 38, "home_q4": 43,
    "visitor_q1": 26, "visitor_q2": 29, "visitor_q3": 31, "visitor_q4": 31,
    "home_ot1": None, "home_ot2": None, "home_ot3": None,
    "visitor_ot1": None, "visitor_ot2": None, "visitor_ot3": None,
}

CAPTIONS = (
    "Denver had led for much of the night, and the score was tight through "
    "three periods.",
    "Then Stephen Curry scored fourteen of his twenty-three points in the first "
    "six minutes of the fourth, and the Warriors pulled away and never gave it "
    "back.",
    "Golden State had actually led from the first quarter on, so this was never "
    "really close.",
)


def facts_for(row=FINAL_ROW, status=live_facts.FINAL, league=NBA):
    return bs.game_facts(league, row, status) + bs.flow_facts(league, row, status)


def lookup(facts, status):
    return live_facts.LiveLookup(
        domain="sports", outcome=live_facts.FACTS,
        facts=live_facts.LiveFacts(domain="sports", source="balldontlie",
                                   as_of=datetime.now(timezone.utc),
                                   facts=facts, status=status))


def guard(facts, status=live_facts.FINAL):
    plan = NS(brief=NS(live_domain="sports"), live=lookup(facts, status), players=None)
    return score_guard.ScoreGuard(plan)


# -- the scoreboard's account -------------------------------------------------
def test_a_final_gives_the_score_at_each_break_and_who_led():
    said = facts_for()
    assert said[0] == "Golden State Warriors beat Denver Nuggets 142 to 117."
    assert "NBA games are played in quarters; call them quarters, never anything else." in said
    assert ("At the end of the first quarter, Golden State Warriors led Denver "
            "Nuggets 35 to 26.") in said
    assert ("At the end of the second quarter, Golden State Warriors led Denver "
            "Nuggets 61 to 55.") in said
    assert ("At the end of the third quarter, Golden State Warriors led Denver "
            "Nuggets 99 to 86.") in said
    assert ("At the end of every quarter, Golden State Warriors were ahead; "
            "Denver Nuggets did not lead at the end of any.") in said
    assert any("who led inside one is not known" in s for s in said)


def test_a_game_under_way_gives_only_the_parts_it_has_finished():
    row = dict(FINAL_ROW, status="3rd Qtr", period=3, home_q3=20, visitor_q3=25,
               home_q4=None, visitor_q4=None)
    said = bs.flow_facts(NBA, row, live_facts.IN_PROGRESS)
    assert any("end of the second quarter" in s for s in said)
    assert not any("third quarter" in s for s in said)
    assert any("At the end of every quarter so far" in s for s in said)


def test_under_way_with_no_clock_says_no_break():
    row = dict(FINAL_ROW, period=None)
    said = bs.flow_facts(NBA, row, live_facts.IN_PROGRESS)
    assert not any(s.startswith("At the end of") for s in said)


def test_a_row_without_part_figures_gives_the_word_alone():
    row = {k: v for k, v in FINAL_ROW.items() if "_q" not in k and "_ot" not in k}
    assert bs.flow_facts(NBA, row, live_facts.FINAL) == [
        "NBA games are played in quarters; call them quarters, never anything else."]


def test_a_game_not_started_has_no_breaks():
    said = bs.flow_facts(NBA, FINAL_ROW, live_facts.SCHEDULED)
    assert not any(s.startswith("At the end of") for s in said)


def test_overtime_and_a_lead_that_changed_hands():
    row = dict(FINAL_ROW, home_q1=20, visitor_q1=30, home_q4=25, visitor_q4=19,
               home_ot1=10, visitor_ot1=8,
               home_team_score=119, visitor_team_score=117)
    # 20-30, 46-59, 84-90, level at 109, 119-117 after overtime.
    said = bs.flow_facts(NBA, row, live_facts.FINAL)
    assert any(s.startswith("At the end of the first quarter, Denver Nuggets led") for s in said)
    assert any("fourth quarter" in s and "level at 109" in s for s in said)
    assert ("At the end of overtime, Golden State Warriors led Denver Nuggets "
            "119 to 117.") in said
    assert not any("At the end of every" in s for s in said)


def test_a_level_break():
    row = dict(FINAL_ROW, home_q1=30, visitor_q1=30)
    said = bs.flow_facts(NBA, row, live_facts.FINAL)
    assert ("At the end of the first quarter, Golden State Warriors and Denver "
            "Nuggets were level at 30 points each.") in said


def test_each_league_has_its_word():
    assert bs.TERMS["nba"] == "quarters"
    assert bs.TERMS["nhl"] == "periods"
    assert bs.TERMS["ncaab"] == "halves"
    assert bs.TERMS["mlb"] == "innings"
    assert bs.TERMS["epl"] == "halves"
    assert bs.TERMS["nfl"] == "quarters"
    college = bs.flow_facts(balldontlie.LEAGUES["ncaab"], {}, live_facts.SCHEDULED)
    assert college == ["Men's college basketball games are played in halves; call "
                       "them halves, never anything else."]
    # Every league the scoreboard has a shape for has a word.
    assert set(bs.SHAPES) <= set(bs.TERMS)


# -- ScoreGuard reads them -----------------------------------------------------
def test_break_lines_vouch_for_their_own_pairs_and_no_others():
    g = guard(facts_for())
    assert g.why_not("Golden State led 99 to 86 after three quarters.") == ""
    assert g.why_not("Golden State led 61 to 55 at halftime.") == ""
    # Two numbers from two different lines were never a score.
    assert "not on the scoreboard" in g.why_not("Denver led 55 to 35 at one point.")


def test_a_break_is_never_where_the_game_stands_now():
    row = dict(FINAL_ROW, status="3rd Qtr", period=3, home_q3=20, visitor_q3=25,
               home_q4=None, visitor_q4=None, home_team_score=81,
               visitor_team_score=80, time="5:21")
    facts = facts_for(row, live_facts.IN_PROGRESS)
    g = guard(facts, live_facts.IN_PROGRESS)
    assert g.why_not("It's the second quarter right now.") != ""
    assert g.why_not("They are in the third quarter now.") == ""


def test_another_sports_word_is_put_right():
    g = guard(facts_for())
    assert g.reword(CAPTIONS[0]).endswith("tight through three quarters.")
    assert g.reword("Curry took over in the third period.") == \
        "Curry took over in the third quarter."
    assert g.reword("A third-period run sealed it.") == "A third-quarter run sealed it."
    assert g.reword("In the final period, Curry took over.") == \
        "In the final quarter, Curry took over."
    assert len(g.reworded) == 4


def test_words_that_are_not_a_part_of_the_game_are_left_alone():
    g = guard(facts_for())
    for sentence in ("Curry scored 20 in the second half.",
                     "It was the third period of his career with the team.",
                     "Over a period of weeks the injury healed.",
                     "Denver has lost three straight."):
        assert g.reword(sentence) == sentence
    assert g.reworded == []


def test_a_count_past_the_leagues_parts_is_removed_not_reworded():
    g = guard(facts_for())
    sentence = "The fifth period was where it turned."
    assert g.reword(sentence) == sentence
    assert "this league plays quarters" in g.why_not(sentence)


def test_hockey_keeps_periods_and_loses_quarters():
    nhl = balldontlie.LEAGUES["nhl"]
    g = guard(bs.flow_facts(nhl, {}, live_facts.FINAL))
    assert g.reword("They scored twice in the third period.") == \
        "They scored twice in the third period."
    assert g.reword("They scored twice in the third quarter.") == \
        "They scored twice in the third period."


def test_no_word_without_a_scoreboard_line():
    g = guard(["Golden State Warriors beat Denver Nuggets 142 to 117."])
    assert g.reword(CAPTIONS[0]) == CAPTIONS[0]


def test_the_episode_as_heard():
    """The three captions, against the game's scoreboard: the false opening
    is removed, the true account is spoken. (The "actually" in the third is
    the continuation prompt's to prevent; the guard does not police words.)"""
    g = guard(facts_for())
    first, second, third = (g.reword(c) for c in CAPTIONS)
    assert "the scoreboard says it led at the end of no part" in g.why_not(first)
    assert g.why_not(second) == ""
    assert g.why_not(third) == ""


def test_a_side_that_led_somewhere_is_not_ruled_out():
    g = guard(facts_for())
    for sentence in ("The Nuggets led briefly in the second quarter.",
                     "Golden State led for much of the night.",
                     "Last season, Denver led most of the series."):
        assert g.why_not(sentence) == "", sentence


def test_with_lead_changes_no_side_is_ruled_out():
    row = dict(FINAL_ROW, home_q1=20, visitor_q1=30)
    g = guard(facts_for(row))
    assert g.never_led == ""
    assert g.why_not("Denver had led for much of the night.") == ""


def test_the_reader_speaks_the_right_word_and_notes_it():
    plan = dataclasses.replace(browse(), live=lookup(facts_for(), live_facts.FINAL))
    notes = sg.ScriptNotes()
    reader = sg._ScriptReader(plan, notes)
    out = reader.feed("Golden State beat Denver 142 to 117. "
                      "Curry scored fourteen in the final period. ")
    out += reader.finish()
    assert "Curry scored fourteen in the final quarter." in out
    assert any(d.startswith("reworded, kept:") for d in notes.score_drops)


# -- the hand-over's prompts ---------------------------------------------------
def test_the_continuation_never_corrects_what_was_spoken():
    text = sg.TANDEM_CONTINUE.format(spoken="Denver led.", words=120)
    assert "What is already spoken stands" in text
    assert '"actually"' in text
    assert "leave that point out entirely" in text


def test_the_opening_before_the_plan_says_only_what_is_settled():
    opening = sg.build_prompt(dataclasses.replace(browse(), length_mode="content_driven_open"))
    assert "nothing spoken can be taken back" in opening
    assert "open only on what is settled" in opening


def test_the_planned_episode_is_not_told_it_is_unplanned():
    from tests.test_length_planner import lplan

    planned = sg.build_prompt(dataclasses.replace(browse(), length_plan=lplan()))
    assert "nothing spoken can be taken back" not in planned


def test_a_scoreboard_tells_the_writer_how_the_game_went_is_its_own():
    block = lookup(facts_for(), live_facts.FINAL).facts.as_prompt_block()
    assert "How the game went - who led and when" in block
    assert "Call the game's parts by the word given here." in block
    markets = live_facts.LiveFacts(domain="markets", source="tiingo",
                                   as_of=datetime.now(timezone.utc),
                                   facts=["AAPL closed at 190."], status=live_facts.FINAL)
    assert "How the game went" not in markets.as_prompt_block()


def test_a_real_hand_over_carries_both_rules_and_is_recorded(monkeypatch):
    """End to end on the tap path (fake Claude): the first call is told its
    opening cannot be taken back, the second that what was spoken stands, and
    the notes say after which sentence the second call took over."""
    import asyncio

    from tests.test_length_planner import _all, _tap, generator, lplan

    _tap(monkeypatch, lplan())
    gen, asked, _ = generator()
    notes = sg.ScriptNotes()
    said = asyncio.run(_all(gen, browse(), notes))
    assert len(asked) == 2
    first = asked[0]["messages"][0]["content"][-1]["text"]
    second = asked[1]["messages"][0]["content"][-1]["text"]
    assert "nothing spoken can be taken back" in first
    assert "What is already spoken stands" in second
    assert notes.length_tandem == "handed_over"
    assert notes.handover_after is not None and 0 < notes.handover_after < len(said)


def test_no_hand_over_records_none(monkeypatch):
    import asyncio

    from tests.test_length_planner import _all, _tap, generator

    _tap(monkeypatch, None)
    gen, _asked, _ = generator()
    notes = sg.ScriptNotes()
    asyncio.run(_all(gen, browse(), notes))
    assert notes.handover_after is None


# -- two teams named are one game ---------------------------------------------
def _two_team_wire(monkeypatch, window_rows, schedule_rows):
    from tests.test_sports_review_281 import use

    use(monkeypatch)
    import live_sources

    async def fake_json(url, headers, params, timeout):
        if "dates[]" in params:
            return {"data": window_rows}
        return {"data": schedule_rows}

    monkeypatch.setattr(live_sources, "_json", fake_json)


def _nba_game(gid, home, away, start, state="final"):
    return {"id": gid, "home_team": home, "visitor_team": away,
            "home_team_score": 142, "visitor_team_score": 117,
            "status_state": state, "date": start.isoformat()}


GSW = {"id": 10, "full_name": "Golden State Warriors", "name": "Warriors"}
DEN = {"id": 8, "full_name": "Denver Nuggets", "name": "Nuggets"}
CLE = {"id": 6, "full_name": "Cleveland Cavaliers", "name": "Cavaliers"}


def test_two_teams_never_resolve_to_a_game_only_one_of_them_plays(monkeypatch):
    """The run of 12.12: the Nuggets-Warriors final was outside the window,
    and Cleveland-Golden State tonight was taken for it."""
    import asyncio
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    tonight = _nba_game(2, GSW, CLE, now + timedelta(hours=3), state="scheduled")
    final = _nba_game(1, GSW, DEN, now - timedelta(days=2))
    _two_team_wire(monkeypatch, [tonight], [final, tonight])
    row = asyncio.run(bs.ScoreBoard()._find_game(  # noqa: SLF001
        NBA, [DEN, GSW], None, {}))
    assert row is not None and row["id"] == 1


def test_two_teams_with_no_meeting_this_week_are_no_game(monkeypatch):
    import asyncio
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    tonight = _nba_game(2, GSW, CLE, now + timedelta(hours=3), state="scheduled")
    _two_team_wire(monkeypatch, [tonight], [tonight])
    assert asyncio.run(bs.ScoreBoard()._find_game(  # noqa: SLF001
        NBA, [DEN, GSW], None, {})) is None


def test_one_team_still_takes_its_own_nearest_game(monkeypatch):
    import asyncio
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    tonight = _nba_game(2, GSW, CLE, now + timedelta(hours=3), state="scheduled")
    _two_team_wire(monkeypatch, [tonight], [])
    row = asyncio.run(bs.ScoreBoard()._find_game(  # noqa: SLF001
        NBA, [GSW], None, {}))
    assert row is not None and row["id"] == 2


# -- a final two wire reports agree on (the owner, 12.12) ---------------------
def _source(n, title, text, kind=None):
    import research

    kind = kind or research.TIER_LABELS["primary"]
    return (f"SOURCE {n}\nTitle: {title}\nPublished: 2026-12-11 (yesterday)\n"
            f"Source type: {kind}\nKey evidence:\n{text}\n")


AP = ("Yaxel Lendeborg had 25 points and the Golden State Warriors beat the "
      "Denver Nuggets 142-117 on Thursday night.")
ESPN = "Warriors 142-117 Nuggets (Dec 10, 2026) Final Score - ESPN. Curry had 23."


def no_scoreboard(evidence, query=""):
    plan = NS(brief=NS(live_domain="sports"), evidence=evidence, players=None,
              query=query,
              live=live_facts.LiveLookup(domain="sports", outcome=live_facts.TIMEOUT))
    return score_guard.ScoreGuard(plan)


def test_the_wire_label_is_the_packets():
    import research

    assert score_guard.WIRE_LABEL == research.TIER_LABELS["primary"]


def test_two_wire_reports_let_the_final_stand():
    g = no_scoreboard(_source(1, "Lendeborg scores 25 as Warriors beat Nuggets", AP)
                      + _source(2, "Warriors 142-117 Nuggets Final Score", ESPN))
    assert g.wire_finals == {frozenset((142, 117))}
    assert g.why_not("The Golden State Warriors beat the Denver Nuggets 142 to 117 "
                     "on Thursday night.") == ""
    # The score stands; the game's state is not taken from articles.
    assert g.status == live_facts.UNKNOWN
    assert g.why_not("It's the fourth quarter right now.") != ""
    assert "tonight's result" in g.why_not("Golden State beat Denver 142 to 117 tonight.")
    assert g.why_not("The game is under way.") != ""
    # Any other score is still unvouched.
    assert "not on the scoreboard" in g.why_not("Golden State led 80 to 78 late.")


def test_one_report_is_enough_for_the_asked_teams_final():
    # The owner, 12.16 (§933): no agreeing reports needed. One wire report
    # stating the final vouches for it, the asked team's own game included.
    g = no_scoreboard(_source(1, "Lendeborg scores 25", AP),
                      query="How did the Golden State Warriors do?")
    assert g.wire_finals == set()
    assert g.why_not("Golden State beat Denver 142 to 117.") == ""
    # Only the score it gives; the game's state never comes from it.
    assert "not on the scoreboard" in g.why_not("Golden State beat Denver 140 to 117.")
    assert g.why_not("It's the fourth quarter right now.") != ""
    assert "tonight's result" in g.why_not("Golden State beat Denver 142 to 117 tonight.")


def test_one_report_carries_a_game_nobody_asked_for():
    # §932, the owner's decision: a question naming no team is a round-up,
    # and a game in it is vouched for by one report of an accepted grade.
    g = no_scoreboard(_source(1, "Lendeborg scores 25", AP),
                      query="What happened in the NBA last night?")
    assert g.why_not("Golden State beat Denver 142 to 117.") == ""
    # Only the score the report gives, and never a live state.
    assert "not on the scoreboard" in g.why_not("Golden State beat Denver 140 to 117.")
    assert g.why_not("Golden State lead Denver 80 to 78 right now.") != ""


def test_one_page_read_twice_is_one_report():
    g = no_scoreboard(_source(1, "Warriors 142-117 Nuggets Final Score", ESPN)
                      + _source(2, "Warriors 142-117 Nuggets  Final Score", ESPN))
    assert g.wire_finals == set()


def test_outlets_below_the_wire_do_not_count():
    import research

    g = no_scoreboard(_source(1, "A", AP, research.TIER_LABELS["established"])
                      + _source(2, "B", AP, research.TIER_LABELS["established"]))
    assert g.wire_finals == set()


def test_a_score_at_a_break_is_not_a_final():
    text = "The first half ended with Golden State ahead 61-55."
    won_half = "Golden State won the first quarter 35-26."
    g = no_scoreboard(_source(1, "A", text) + _source(2, "B", text)
                      + _source(3, "C", won_half) + _source(4, "D", won_half))
    assert g.wire_finals == set()


def test_a_scoreboard_overrules_the_wire():
    evidence = (_source(1, "Lendeborg scores 25", AP)
                + _source(2, "Warriors 142-117 Nuggets Final Score", ESPN))
    plan = NS(brief=NS(live_domain="sports"), evidence=evidence, players=None,
              live=lookup(["Golden State Warriors and Denver Nuggets have not "
                           "started yet."], live_facts.SCHEDULED))
    g = score_guard.ScoreGuard(plan)
    assert g.wire_finals == set()
    assert g.why_not("Golden State beat Denver 142 to 117.") != ""


def test_recaps_of_an_earlier_meeting_never_make_tonight_final():
    old = ("Golden State beat Denver 134-114 in October.")
    g = no_scoreboard(_source(1, "October recap", old) + _source(2, "October AP", old))
    assert g.wire_finals == {frozenset((134, 114))}
    assert g.status == live_facts.UNKNOWN
    assert g.why_not("Golden State won tonight.") != ""
