"""The December packet (PROBLEMS.md §1019): college logos on game tiles,
today's date on the playlist tiles, one wait for every sport."""
from __future__ import annotations

import io
import json
import pathlib
import shutil
import subprocess

import pytest
from PIL import Image

import app as appmod
import categories as C
import episode_logos as TL
import topics as T

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"
LINE = "Live · James Madison Dukes 14–10 Pittsburgh Panthers · 5:21 - 2nd Quarter"


def _fn(name):
    return "function " + name + "(" + INDEX.split(f"function {name}(", 1)[1].split("\n  }\n", 1)[0] + "\n  }\n"


@pytest.fixture(autouse=True)
def tree():
    C.apply_seed(T.category_tree())
    TL._INDEX.update(at=0.0, names={}, nodes={})


def _approve(league, *keys):
    held = TL.store()
    for key in keys:
        out = io.BytesIO()
        Image.new("RGBA", (300, 300), (len(key), 9, 9, 255)).save(out, "PNG")
        held.put_file(league, key, key, {"idTeam": "1", "strTeam": key},
                      f"https://r2.thesportsdb.com/{league}/{key}.png", out.getvalue(), "image/png")
        assert held.decide(league, key, "approve") == TL.STATUS_LIVE


def _tile(line=LINE, subject="James Madison Dukes vs Pittsburgh Panthers",
          tags=("sports", "college football"), title="Panthers and Dukes clash in bowl season",
          category="college football", query="what the bowl game means for the Panthers and the Dukes"):
    return T.Topic(id="s1", title=title, subtitle="", query=query, tags=tags, icon="leaf",
                   category=category, live_line=line, subject=subject)


def _worn(tile):
    return [(l["team"], l["league"]) for l in tile.as_dict()["logos"]]


# ---- 1. college logos on a game's tile ----

BOTH = [("Pittsburgh Panthers", "ncaaf"), ("James Madison Dukes", "ncaaf")]


@pytest.mark.parametrize("line", [LINE, "Starts 20:15 UTC",
                                  "Final · James Madison Dukes 14–10 Pittsburgh Panthers"])
def test_a_college_game_told_by_nickname_wears_both_logos(line):
    _approve("ncaaf", "pittsburgh panthers", "james madison dukes")
    assert _worn(_tile(line)) == BOTH


@pytest.mark.parametrize("league", ["ncaab", "ncaaw"])
def test_college_basketball_does_too(league):
    _approve(league, "duke blue devils", "saint mary s gaels")
    tile = _tile("Starts 20:15 UTC", "Duke Blue Devils vs Saint Mary's Gaels",
                 ("sports", "college basketball"), "Blue Devils host the Gaels", "college basketball",
                 "what to watch as the Blue Devils host the Gaels")
    assert [lg for _t, lg in _worn(tile)] == [league, league]


def test_one_side_without_a_logo_leaves_the_card_as_it_was():
    _approve("ncaaf", "pittsburgh panthers")
    assert _worn(_tile()) == []


def test_a_pro_game_is_read_from_its_words_as_before(monkeypatch):
    _approve("nfl", "philadelphia eagles", "dallas cowboys")
    monkeypatch.setattr(T, "college_logos", lambda _t: pytest.fail("a pro game asked for college logos"))
    # In the order the words name them, never the scoreboard's.
    tile = _tile("Final · Philadelphia Eagles 24–20 Dallas Cowboys", "Philadelphia Eagles vs Dallas Cowboys",
                 ("sports", "nfl"), "Eagles beat the Cowboys", "nfl", "how the Eagles beat the Cowboys")
    assert [t for t, _ in _worn(tile)] == ["Philadelphia Eagles", "Dallas Cowboys"]


def test_a_college_story_that_is_no_game_is_read_from_its_words_as_before():
    _approve("ncaaf", "alabama crimson tide", "pittsburgh panthers", "james madison dukes")
    tile = _tile("", "", title="Alabama's recruiting class", query="Alabama recruiting")
    assert [t for t, _ in _worn(tile)] == ["Alabama Crimson Tide"]
    assert _worn(_tile("", "")) == []


def test_a_written_tile_keeps_its_games_logos():
    _approve("ncaaf", "pittsburgh panthers", "james madison dukes")
    tile = _tile().as_dict()
    appmod._categorise_written_tile(tile, "college football")
    assert [(l["team"], l["league"]) for l in tile["logos"]] == BOTH


@pytest.mark.parametrize("text, category, expected", [
    # The word belongs to the school's whole name: not Carolina, not Arizona.
    ("Pittsburgh Panthers at James Madison Dukes", "nfl", []),
    ("Kentucky Wildcats vs Louisville Cardinals", "american football",
     ["kentucky wildcats", "louisville cardinals"]),
    # Alone, it is still the pro team's.
    ("Hurricanes win in Miami", "nhl", ["carolina hurricanes"]),
    ("Panthers sign a new kicker", "nfl", ["carolina panthers"]),
])
def test_a_schools_nickname_is_not_a_pro_team(text, category, expected):
    assert [team[0][1] for team in TL.subjects(text, category)] == expected
