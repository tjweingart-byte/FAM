"""§757, the owner's 12.3.26 packet: a live card's clock in one form for
every league, a team badge from the first two words, and a shared link's
card that says "MINUTE AUDIO EPISODE"."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import balldontlie
import balldontlie_scores as bs
import link_preview
import live_facts

ROOT = Path(__file__).resolve().parent.parent
LAKERS = {"id": 1, "full_name": "Los Angeles Lakers"}
PELICANS = {"id": 2, "full_name": "New Orleans Pelicans"}


def _row(**extra):
    row = {"id": 7, "home_team": LAKERS, "visitor_team": PELICANS,
           "home_team_score": 63, "visitor_team_score": 69,
           "status_state": "in_progress",
           "date": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
    row.update(extra)
    return row


def _detail(key, **extra):
    status, line = bs.live_line(balldontlie.LEAGUES[key], _row(**extra))
    assert status == live_facts.IN_PROGRESS
    return bs.score_card(line)["detail"]


def test_a_built_clock_reads_as_the_provider_s_own_does():
    # The Cal game's, as the provider gave it, and the Lakers', built here.
    assert _detail("ncaab", period_detail="14:58 - 1st Half") == "14:58 - 1st Half"
    assert _detail("nba", period=2, time="5:21") == "5:21 - 2nd Quarter"
    assert _detail("nba", period=2) == "2nd Quarter"
    # A clock field that names the quarter itself, or is a word, not a time.
    assert _detail("nba", period=2, time="Q2 5:21") == "5:21 - 2nd Quarter"
    assert _detail("nba", period=4, time="38.4") == "38.4 - 4th Quarter"
    # The break, not a clock (§951): "Half" in the clock field is halftime.
    assert _detail("nba", period=2, time="Half") == "Halftime"
    assert _detail("nhl", period=2, in_intermission=True) == "End of 2nd Period"
    assert _detail("mlb", period=7, time="x") == "7th Inning"


def test_no_card_says_the_before_a_period():
    for extra in ({"period": 2}, {"period": 3, "time": "0:40"},
                  {"period": 1, "in_intermission": True}):
        assert not re.search(r"\bthe\b", _detail("nba", **extra))


def test_the_spoken_sentence_is_untouched():
    # The card's form never reaches the spoken sentence; since §951 that
    # sentence ties the score to its moment of the game.
    said = bs.game_facts(balldontlie.LEAGUES["nba"], _row(period=2, time="5:21"),
                         live_facts.IN_PROGRESS)
    assert said[-1] == ("The score of 69 to 63 is the score with 5:21 left in "
                        "the 2nd quarter, which is where the game stands now.")


def test_a_badge_is_the_first_two_words():
    page = (ROOT / "static" / "index.html").read_text()
    body = page[page.index("function teamBadge("):]
    body = body[:body.index("\n  }")]
    assert "words.slice(0, 2)" in body and "slice(-2)" not in body
    # The iPhone app draws the same badge.
    swift = (ROOT / "ios/FAM/FAM/Views/LiveCards.swift").read_text()
    badge = swift[swift.index("static func badge("):]
    badge = badge[:badge.index("\n    }")]
    assert "words.prefix(2)" in badge and "suffix(2)" not in badge


def test_a_link_s_card_says_audio():
    assert link_preview._length(1.5) == "1.5 MINUTE AUDIO EPISODE"
    assert link_preview._length(3) == "3 MINUTE AUDIO EPISODE"


def test_an_nfl_card_says_its_quarter_and_clock():
    # 12.14.26, the owner over a live Bills-Packers card: "can we add
    # quarter and time to the NFL tiles?"
    # The NFL row's own `status` is where it says the quarter (its spec has
    # no period or clock field); a `period`, should it come, is read too.
    assert _detail("nfl", status="8:41 - 2nd Quarter") == "8:41 - 2nd Quarter"
    assert _detail("nfl", status="Q3 0:12") == "Q3 0:12"
    assert _detail("nfl", status="Halftime") == "Halftime"
    assert _detail("nfl", status="In Progress") == ""
    assert _detail("nfl", period=2, time="8:41") == "8:41 - 2nd Quarter"
    # A status that is only a start time is not where the game stands.
    assert _detail("nfl", status="2026-12-14T18:00:00Z") == ""


def test_a_quarter_past_the_fourth_is_overtime():
    assert _detail("nfl", period=5, time="4:00") == "4:00 - OT"
    assert _detail("nba", period=6, time="1:12") == "1:12 - 2OT"
    # A half past the second, too (college basketball plays halves).
    assert _detail("ncaab", period=3, time="2:40") == "2:40 - OT"
    said = bs.game_facts(balldontlie.LEAGUES["nfl"], _row(period=5, time="4:00"),
                         live_facts.IN_PROGRESS)
    assert said[-1] == ("The score of 69 to 63 is the score with 4:00 left in "
                        "overtime, which is where the game stands now.")


def test_a_built_clock_beats_a_status_word():
    # An NBA row says "2nd Qtr" beside its period and clock: the clock stays.
    assert _detail("nba", period=2, time="5:21", status="2nd Qtr") == "5:21 - 2nd Quarter"
