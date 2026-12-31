"""The December packet (PROBLEMS.md §1026): college logos on game tiles,
today's date beside Your playlists, one wait for every sport."""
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


@pytest.mark.parametrize("line", [LINE, "Starts 20:15 UTC"])
def test_a_written_tile_keeps_its_games_logos(line):
    # Before the game too: a tile leaves with its start on the listener's
    # clock ("Starts 3:15 PM", §1027), which is not the line that was held.
    _approve("ncaaf", "pittsburgh panthers", "james madison dukes")
    tile = _tile(line).as_dict()
    assert "UTC" not in tile["live_line"]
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


# ---- 2. today's date beside Your playlists ----

def _node(script, tz="America/Los_Angeles"):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True,
                         env={"TZ": tz, "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/node22/bin:"
                              + str(pathlib.Path(shutil.which("node")).parent)})
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_date_is_this_devices_day_in_the_owners_words():
    # 05:00 UTC on the 30th is 9 p.m. on the 29th in San Diego; three hours
    # and a second later it is the 30th there.
    at = ["2026-12-30T05:00:00Z", "2026-12-30T08:00:01Z", "2026-09-30T19:00:00Z"]
    said = _node(_fn("todayWords") + "console.log(JSON.stringify(" + json.dumps(at)
                 + ".map(function(t){ return todayWords(new Date(t)); })))")
    assert [s.replace("\u00a0", " ") for s in said] == [
        "Tuesday December 29", "Wednesday December 30", "Wednesday September 30"]
    assert all(s.count("\u00a0") == 1 for s in said), "the month and the day can part"


def test_it_is_drawn_again_when_the_day_turns():
    said = _node("""
      var RealDate = Date, now = Date.parse("2026-12-30T07:59:50Z"), waits = [], paints = 0;
      global.Date = class extends RealDate { constructor(...a){ a.length ? super(...a) : super(now); } };
      global.setTimeout = function(f, ms){ waits.push([f, ms]); };
      function paintHomeMixes(){ paints++; }
      """ + _fn("homeMixesAtMidnight") + """
      homeMixesAtMidnight();
      var first = waits[0][1]; now += first; waits[0][0]();
      console.log(JSON.stringify({ first: first, paints: paints, next: waits[1][1] }));""")
    assert said["first"] == 11000 and said["paints"] == 1
    assert 23.9 * 3600e3 < said["next"] <= 24 * 3600e3
    assert 'if(!document.hidden) paintHomeMixes();' in INDEX


def test_the_date_is_beside_the_heading_and_on_no_tile():
    """On the web it is at the right of the chips (§1037), the heading it sat
    beside being gone; the iPhone keeps the heading until its own port."""
    paint = _fn("paintHomeMixes")
    assert paint.index('class="hg-chip"') < paint.index('class="hm-date"') < paint.index('class="hg-grid"')
    assert 'el.querySelector(".hm-date"), today = todayWords()' in paint
    assert "todayWords" not in _fn("homeMixTileHTML")
    daily = (IOS / "Views" / "DailyView.swift").read_text(encoding="utf-8")
    home = daily[daily.index("struct HomePlaylists: View"):]
    assert "HStack(spacing: 8) { heading; date(today) }" in home
    assert "todayWords" not in home[home.index("private func tile("):home.index("static func todayWords")].replace("(`todayWords`)", "")
    assert "\"EEEE MMMM'\\u{00A0}'d\"" in home


# ---- 3. one wait for every sport, from the score page ----

def test_a_games_wait_is_its_two_teams_in_the_titles_order():
    wait = _fn("loaderGameHTML")
    assert wait.index("side(c.home") < wait.index("side(c.away")
    assert 'return c.home + " vs " + c.away;' in _fn("loaderGameTitle")
    assert "teamShort(name, abbr)" in wait and 'onerror="this.remove()"' in wait
    daily = _fn("paintLoadingVariant")
    assert "if(!game && !thumb && t.prompt){" in daily, "the painting replaces the logos again"


def test_only_the_matchup_page_opens_it():
    assert INDEX.count("', true)\">'") == 1
    assert "', true)\">'" in _fn("drawMatchup")
    assert "loaderGame: game && t.card" in _fn("startBankTopic")
    cards = (IOS / "Views" / "LiveCards.swift").read_text(encoding="utf-8")
    assert "MatchupView(tile: ask.tile, play: { model.play($0, fromMatchup: true) })" in cards
    model = (IOS / "AppModel.swift").read_text(encoding="utf-8")
    assert "if waiting.picture == nil && !waiting.game {" in model
    game = model.split("func gameDial(", 1)[1].split("\n    }\n", 1)[0]
    assert game.index("card.home, card.homeAbbr") < game.index("card.away, card.awayAbbr")
    assert game.index("card.homeLogo") < game.index("card.awayLogo")
