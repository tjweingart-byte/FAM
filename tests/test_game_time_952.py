"""§952: a kept score carries the moment of the game it belongs to.

The owner, 12.17.26: a Warriors game was at halftime and the episode said
it was "halfway through the second half" while giving the halftime score.
BALLDONTLIE's NBA row at the break is `period` 2, `time` "Half", status
"Halftime"; the scoreboard read "Half" as a clock ("the 2nd quarter, Half
left") and gave the score and the clock as two sentences for the writer to
pair up. Now one sentence says the score and its moment, the break is read
as a break, and ScoreGuard knows a game at halftime has not reached its
second half."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

import balldontlie
import balldontlie_scores as bs
import live_facts
import score_guard

NBA = balldontlie.LEAGUES["nba"]
WARRIORS = {"id": 1, "full_name": "Golden State Warriors"}
NUGGETS = {"id": 2, "full_name": "Denver Nuggets"}


def _row(**extra):
    row = {"id": 7, "home_team": WARRIORS, "visitor_team": NUGGETS,
           "home_team_score": 60, "visitor_team_score": 55,
           "status_state": "in_progress",
           "date": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
    row.update(extra)
    return row


HALFTIME = _row(period=2, time="Half", status="Halftime")


@pytest.mark.parametrize("key,extra,phrase", [
    ("nba", dict(period=2, time="Half", status="Halftime"), "at halftime"),
    ("nba", dict(period=2, time="Half"), "at halftime"),
    ("nba", dict(period=2, time="5:21"), "with 5:21 left in the 2nd quarter"),
    ("nba", dict(period=3, time="0.0"), "at the end of the 3rd quarter"),
    ("nba", dict(period=1, status="End of 1st Qtr", time=" "),
     "at the end of the 1st quarter"),
    ("nba", dict(period=5, time="4:00"), "with 4:00 left in overtime"),
    ("nfl", dict(status="Halftime"), "at halftime"),
    ("nfl", dict(status="Q3 0:12"), "with 0:12 left in the 3rd quarter"),
    ("nfl", dict(status="End of 3rd Quarter"), "at the end of the 3rd quarter"),
    ("ncaab", dict(period_detail="14:58 - 1st Half"), "with 14:58 left in the 1st half"),
    ("nhl", dict(period=2, in_intermission=True),
     "in the intermission after the 2nd period"),
    ("mlb", dict(period=7, time="x"), "in the 7th inning"),
])
def test_the_moment_is_read_from_the_provider(key, extra, phrase):
    assert bs.game_time(_row(**extra), bs.SHAPES[key]) == phrase


def test_a_word_in_the_clock_field_is_never_time_left():
    said = " ".join(bs.game_facts(NBA, HALFTIME, live_facts.IN_PROGRESS))
    assert "Half left" not in said and "2nd quarter" not in said


def test_the_score_and_its_moment_are_one_sentence():
    said = bs.game_facts(NBA, HALFTIME, live_facts.IN_PROGRESS)
    assert said == ["Golden State Warriors lead Denver Nuggets 60 to 55.",
                    "The score of 60 to 55 is the score at halftime, which is "
                    "where the game stands now."]
    # A game under way with no score still says where it stands.
    bare = _row(period=2, time="Half", home_team_score=None, visitor_team_score=None)
    assert bs.game_facts(NBA, bare, live_facts.IN_PROGRESS)[-1] == \
        "The game stands at halftime."


def test_a_kept_reading_carries_its_moment(monkeypatch):
    import history_archive

    kept = []
    monkeypatch.setattr(history_archive, "keep_readings", kept.extend)
    monkeypatch.setattr(history_archive, "reading_from", lambda r: r)
    bs._keep_readings(NBA, [HALFTIME], {}, "balldontlie",  # noqa: SLF001
                      datetime.now(timezone.utc))
    assert kept and "60 to 55 is the score at halftime" in kept[0]["lines"][0]


def test_the_card_says_halftime():
    status, line = bs.live_line(NBA, HALFTIME)
    assert line.endswith("· Halftime")
    assert bs.score_card(line)["clock"] == "Half"


def _guard(row):
    said = bs.game_facts(NBA, row, live_facts.IN_PROGRESS)
    said += bs.flow_facts(NBA, row, live_facts.IN_PROGRESS)
    facts = live_facts.LiveFacts(domain="sports", source="x",
                                 as_of=datetime.now(timezone.utc), facts=said,
                                 status=live_facts.IN_PROGRESS)
    return score_guard.ScoreGuard(NS(
        brief=NS(live_domain="sports"), players=None,
        live=live_facts.LiveLookup("sports", live_facts.FACTS, facts=facts)))


@pytest.mark.parametrize("sentence", [
    "Halfway through the second half, the Warriors lead the Nuggets 60 to 55.",
    "The Warriors lead 60-55 in the third quarter.",
])
def test_a_halftime_score_is_never_moved_into_the_second_half(sentence):
    assert _guard(HALFTIME).why_not(sentence)


@pytest.mark.parametrize("sentence", [
    "At halftime, the Warriors lead the Nuggets 60 to 55.",
    "The Warriors lead the Nuggets 60 to 55 at the half.",
    "Golden State took a 60-55 lead into the break.",
])
def test_a_halftime_score_said_at_halftime_stands(sentence):
    assert _guard(HALFTIME).why_not(sentence) == ""


def test_the_third_quarter_is_the_second_half():
    g = _guard(_row(period=3, time="5:21"))
    assert g.why_not("Midway through the second half, the Warriors lead 60 to 55.") == ""
    assert g.why_not("The Warriors lead 60 to 55 in the fourth quarter.")


def test_the_writer_is_told_to_keep_the_moment():
    facts = live_facts.LiveFacts(domain="sports", source="x",
                                 as_of=datetime.now(timezone.utc),
                                 facts=bs.game_facts(NBA, HALFTIME, live_facts.IN_PROGRESS),
                                 status=live_facts.IN_PROGRESS)
    block = facts.as_prompt_block()
    assert "say it with that moment and no other" in " ".join(block.split())


def test_the_clock_never_vouches_for_a_score():
    g = _guard(_row(period=3, time="5:21"))
    assert frozenset((60, 55)) in g.allowed
    for pair in ((60, 21), (55, 5), (5, 21)):
        assert frozenset(pair) not in g.allowed
    assert g.why_not("The Warriors lead 60 to 21.")
