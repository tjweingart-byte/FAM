"""Which episodes wear a team logo (§820, TEAM_LOGOS.md step 2).

One function decides for every surface: at most two logos, from what the
episode is about, in code - never a model. These run on the real category
tree and the real team catalogue; the logos are drawn with Pillow and
approved as a person would.
"""
from __future__ import annotations

import dataclasses
import io

import pytest
from PIL import Image

import categories as C
import episode_logos as TL
import topics as T


@pytest.fixture(autouse=True)
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    TL._INDEX.update(at=0.0, names={}, nodes={})
    return t


def _teams(text, category="", game=None):
    """Each team's first league and key, in order."""
    return [team[0] for team in TL.subjects(text, category, game)]


def _approve(league, key):
    out = io.BytesIO()
    Image.new("RGBA", (300, 300), (len(key), 9, 9, 255)).save(out, "PNG")
    held = TL.store()
    held.put_file(league, key, key, {"idTeam": "1", "strTeam": key},
                  f"https://r2.thesportsdb.com/{league}/{key}.png",
                  out.getvalue(), "image/png")
    assert held.decide(league, key, "approve") == TL.STATUS_LIVE


# --------------------------------------------------------------- subjects --

@pytest.mark.parametrize("text, category, expected", [
    # One team the words name.
    ("Philadelphia Eagles sign a new kicker", "nfl",
     [("nfl", "philadelphia eagles")]),
    ("Lakers trade rumors heat up", "nba", [("nba", "los angeles lakers")]),
    ("Alabama's recruiting class", "college football",
     [("ncaaf", "alabama crimson tide")]),
    ("Arsenal title race", "premier league", [("epl", "arsenal")]),
    # The category is the team: its logo though the words name none.
    ("Mahomes injury update", "dallas cowboys", [("nfl", "dallas cowboys")]),
    # Two teams in one sport are a game, in the order named.
    ("Eagles beat the Cowboys 24-20", "nfl",
     [("nfl", "philadelphia eagles"), ("nfl", "dallas cowboys")]),
    ("Miami Heat vs Boston Celtics", "nba",
     [("nba", "miami heat"), ("nba", "boston celtics")]),
    ("Michigan beats Ohio State", "college football",
     [("ncaaf", "michigan wolverines"), ("ncaaf", "ohio state buckeyes")]),
])
def test_an_episode_about_a_team_or_a_game_wears_its_logos(text, category, expected):
    assert _teams(text, category) == expected


@pytest.mark.parametrize("text, category", [
    # Not sports: a state, a bird, a governor.
    ("Michigan governor signs budget", "politics"),
    ("Texas special session on property tax", "politics"),
    ("Bald eagles return to the river", "nature"),
    # League-wide: three or more teams.
    ("Eagles, Chiefs and Bills lead the AFC", "nfl"),
    ("NFL playoff picture: Chiefs, Bills and Ravens", "nfl"),
    # A player story naming no team.
    ("Patrick Mahomes injury update", "nfl"),
    # The category's league rules out the school: "Miami" in an NBA story.
    ("Miami beat Boston in overtime", "nba"),
    # An everyday nickname outside its league is a team we cannot place,
    # so neither side is drawn rather than the one we can.
    ("Lakers and Chiefs both win", "sports"),
    ("Giants win", "sports"),
])
def test_nothing_is_drawn_when_the_episode_is_not_about_one_team_or_one_game(
        text, category):
    assert TL.subjects(text, category) == []


def test_the_longest_name_wins_and_names_never_overlap():
    # "Miami Heat" is the Heat, never Miami the school as well.
    assert TL.named_teams("Miami Heat") == [{("nba", "miami heat")}]
    # "heat up" in lower case names nobody.
    assert _teams("Lakers trade rumors heat up", "nba") == [
        ("nba", "los angeles lakers")]


def test_an_everyday_nickname_names_a_team_only_under_its_league():
    assert _teams("Giants win the pennant", "mlb") == [("mlb", "san francisco giants")]
    assert _teams("Giants win the division", "nfl") == [("nfl", "new york giants")]


def test_a_college_sport_is_read_from_the_category_then_the_words():
    assert TL.subjects("Duke Blue Devils beat North Carolina",
                       "college football")[0][0][0] == "ncaaf"
    # Under "college sports" the words decide: women's first.
    first = TL.subjects("Duke women beat South Carolina", "college sports")
    assert [team[0][0] for team in first] == ["ncaaw", "ncaaw"]
    hoops = TL.subjects("Duke basketball beats Virginia", "college sports")
    assert hoops[0][0][0] == "ncaab"


def test_a_game_from_a_card_is_away_first_and_home_first_in_soccer():
    nfl = {"league": "nfl", "home": "Dallas Cowboys", "away": "Philadelphia Eagles"}
    assert _teams("", game=nfl) == [("nfl", "philadelphia eagles"),
                                    ("nfl", "dallas cowboys")]
    epl = {"league": "epl", "home": "Arsenal", "away": "Chelsea"}
    assert _teams("", game=epl) == [("epl", "arsenal"), ("epl", "chelsea")]
    # A side we do not know is no pair at all.
    assert TL.subjects("", game={"league": "nfl", "home": "Dallas Cowboys",
                                 "away": "London Monarchs"}) == []


# ------------------------------------------------------------ for_episode --

def test_only_approved_logos_are_drawn():
    assert TL.for_episode("Philadelphia Eagles sign a new kicker", "nfl") == []
    _approve("nfl", "philadelphia eagles")
    got = TL.for_episode("Philadelphia Eagles sign a new kicker", "nfl")
    assert [(g["league"], g["key"], g["team"]) for g in got] == [
        ("nfl", "philadelphia eagles", "Philadelphia Eagles")]
    assert got[0]["crc"]


def test_a_pair_is_both_or_none():
    _approve("nfl", "philadelphia eagles")
    assert TL.for_episode("Eagles beat the Cowboys 24-20", "nfl") == []
    _approve("nfl", "dallas cowboys")
    got = TL.for_episode("Eagles beat the Cowboys 24-20", "nfl")
    assert [g["key"] for g in got] == ["philadelphia eagles", "dallas cowboys"]


def test_a_school_wears_the_next_sport_with_a_live_logo():
    # Nothing says which sport; football is not approved, men's basketball is.
    _approve("ncaab", "alabama crimson tide")
    got = TL.for_episode("Alabama's season", "college sports")
    assert [(g["league"], g["key"]) for g in got] == [
        ("ncaab", "alabama crimson tide")]


def test_a_college_pair_shares_one_sport():
    _approve("ncaaf", "duke blue devils")
    _approve("ncaab", "north carolina tar heels")
    # Each has a logo, but not in one sport: no pair.
    assert TL.for_episode("Duke vs North Carolina", "college sports") == []
    _approve("ncaab", "duke blue devils")
    got = TL.for_episode("Duke vs North Carolina", "college sports")
    assert {g["league"] for g in got} == {"ncaab"}


def test_episode_logos_off_draws_nothing(monkeypatch):
    _approve("nfl", "philadelphia eagles")
    monkeypatch.setattr(TL, "settings",
                        dataclasses.replace(TL.settings, episode_logos=False))
    assert TL.for_episode("Philadelphia Eagles sign a new kicker", "nfl") == []


def test_a_blocked_team_is_never_drawn():
    _approve("nfl", "philadelphia eagles")
    TL.store().decide("nfl", "philadelphia eagles", "block")
    assert TL.for_episode("Philadelphia Eagles sign a new kicker", "nfl") == []


def test_a_blocked_team_cannot_be_approved_or_rejected_whatever_waits():
    # §823's review: approving a blocked row's waiting file made it live.
    _approve("nfl", "philadelphia eagles")
    held = TL.store()
    held.decide("nfl", "philadelphia eagles", "block")
    held._upsert("nfl", "philadelphia eagles", pending_image=b"x",
                 pending_mime="image/png", pending_crc="abc")
    held.reload()
    assert held.decide("nfl", "philadelphia eagles", "approve") is None
    assert held.decide("nfl", "philadelphia eagles", "reject") is None
    assert held.get("nfl", "philadelphia eagles").status == TL.STATUS_BLOCKED
    assert TL.for_episode("Philadelphia Eagles sign a new kicker", "nfl") == []


def test_blocking_drops_a_waiting_file():
    _approve("nfl", "philadelphia eagles")
    held = TL.store()
    out = io.BytesIO()
    Image.new("RGBA", (300, 300), (1, 2, 3, 255)).save(out, "PNG")
    held.put_file("nfl", "philadelphia eagles", "philadelphia eagles",
                  {"idTeam": "1"}, "https://r2.thesportsdb.com/x.png",
                  out.getvalue(), "image/png")
    assert held.get("nfl", "philadelphia eagles").pending
    held.decide("nfl", "philadelphia eagles", "block")
    assert not held.get("nfl", "philadelphia eagles").pending
