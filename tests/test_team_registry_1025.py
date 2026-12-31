"""§1025: every team once, by id, and every name more than one team has."""
import subprocess
import sys

import pytest

import balldontlie_scores as bs
import episode_logos
import team_registry as tr
from tools import team_registry_report as report


@pytest.fixture()
def reg():
    return tr.seed()


@pytest.fixture()
def feed(monkeypatch):
    """The feed's catalogues as these rows, put back afterwards."""
    monkeypatch.setattr(tr, "_CURRENT", {"stamp": None, "registry": None})
    held = {}
    monkeypatch.setattr(bs, "TEAMS", held)

    def give(league, *rows, at=1.0):
        held[league] = (at, {r["id"]: r for r in rows})
        return tr.current()
    return give


def clubs(reg, name):
    return {c.replace("school:", "") for c in reg.clubs(reg.candidates(name))}


def test_the_plans_record_for_cal(reg):
    cal = reg.get("ncaaf-california")
    assert (cal.sport, cal.level, cal.gender, cal.league) == ("football", "college", "men", "ncaaf")
    assert (cal.place, cal.nickname) == ("California", "Golden Bears")
    assert (cal.display_name, cal.spoken_name) == ("California Golden Bears", "Cal")
    assert {"cal", "california", "cal bears", "golden bears", "bears"} <= cal.aliases


def test_a_schools_three_sides_are_three_teams_of_one_club(reg):
    sides = [reg.get(f"{lg}-california") for lg in tr.COLLEGE]
    assert len({t.team_id for t in sides}) == 3 and len({t.club for t in sides}) == 1
    assert [(t.sport, t.gender) for t in sides] == [
        ("football", "men"), ("basketball", "men"), ("basketball", "women")]
    # One school in three sports is not a name to be confused about.
    assert not reg.shared("Cal")


@pytest.mark.parametrize("name, some", [
    ("Bears", {"nfl-chicago-bears", "California", "Baylor", "Missouri State", "Brown"}),
    ("Cardinals", {"nfl-arizona-cardinals", "mlb-st-louis-cardinals", "Louisville", "Ball State"}),
    ("Giants", {"nfl-new-york-giants", "mlb-san-francisco-giants"}),
    ("Panthers", {"nfl-carolina-panthers", "nhl-florida-panthers", "Pittsburgh", "Georgia State"}),
    ("Rangers", {"mlb-texas-rangers", "nhl-new-york-rangers"}),
    ("Kings", {"nhl-los-angeles-kings", "nba-sacramento-kings"}),
    ("Jets", {"nfl-new-york-jets", "nhl-winnipeg-jets"}),
    ("Tigers", {"mlb-detroit-tigers", "LSU", "Clemson", "Auburn", "Missouri", "Memphis"}),
    ("Wildcats", {"Kentucky", "Arizona", "Northwestern", "Villanova", "Kansas State"}),
    ("Bulldogs", {"Georgia", "Gonzaga", "Mississippi State", "Fresno State", "Butler"}),
    ("Huskies", {"Washington", "UConn", "Northern Illinois"}),
    ("Cowboys", {"nfl-dallas-cowboys", "Oklahoma State", "Wyoming"}),
    ("Broncos", {"nfl-denver-broncos", "Boise State", "Western Michigan"}),
    ("Eagles", {"nfl-philadelphia-eagles", "Boston College", "Eastern Washington"}),
    ("Hurricanes", {"nhl-carolina-hurricanes", "Miami"}),
    ("USC", {"USC", "South Carolina"}),
    ("OSU", {"Ohio State", "Oklahoma State", "Oregon State"}),
    ("Miami", {"nfl-miami-dolphins", "nba-miami-heat", "mlb-miami-marlins", "Miami", "Miami (OH)"}),
    ("Washington", {"nfl-washington-commanders", "mlb-washington-nationals",
                    "nba-washington-wizards", "nhl-washington-capitals", "Washington"}),
    ("Carolina", {"nfl-carolina-panthers", "nhl-carolina-hurricanes", "North Carolina",
                  "South Carolina"}),
    ("United", {"soccer-manchester-united", "soccer-newcastle-united", "soccer-atlanta-united",
                "soccer-dc-united"}),
])
def test_the_plans_shared_names_are_found_by_the_code(reg, name, some):
    lower = {c.lower() for c in clubs(reg, name)}
    assert {s.lower() for s in some} <= lower
    assert reg.shared(name)


def test_a_name_only_one_club_has_is_not_shared(reg):
    for name in ("Chicago Bears", "California Golden Bears", "Gonzaga", "LSU", "Celtics",
                 "Tottenham", "Cal Poly", "Nobody At All"):
        assert not reg.shared(name), name


def test_the_longest_name_at_a_place_wins(reg):
    said = [m.alias for m in reg.mentions("Cal Poly quarterback enters portal as Cal watches")]
    assert said == ["cal poly", "cal"]
    [fullerton] = reg.mentions("Cal State Fullerton wins")
    assert reg.clubs(fullerton.team_ids) == {"school:Cal State Fullerton"}
    [bears] = reg.mentions("Bears win")
    assert len(reg.clubs(bears.team_ids)) > 5      # says who it may be, picks no one
    assert reg.mentions("") == [] and reg.mentions("Rates held again") == []


def test_every_team_can_be_found_by_its_own_name_and_says_what_it_is(reg):
    for team_id, team in reg.teams.items():
        assert team_id == team.team_id
        assert team_id in reg.candidates(team.display_name), team_id
        assert team.sport and team.level in ("pro", "college")
        # What is said first aloud never means a second club.
        assert not reg.shared(team.spoken_name), team.spoken_name


def test_a_first_mention_is_never_a_bare_place_or_two_schools(reg):
    for team_id, said in (("ncaaf-miami", "Miami Hurricanes"), ("ncaaf-usc", "USC Trojans"),
                          ("ncaaf-michigan", "Michigan Wolverines"),
                          ("ncaaf-army", "Army Black Knights"),
                          ("nascar-team-penske", "Team Penske in NASCAR"),
                          ("nfl-chicago-bears", "Chicago Bears"), ("ncaab-gonzaga", "Gonzaga")):
        assert reg.get(team_id).spoken_name == said


def test_every_league_the_scoreboard_sweeps_has_its_teams(reg):
    held = {lg for t in reg.teams.values() for lg in t.leagues}
    # The World Cup's sides are countries and the Champions League's are the
    # clubs of the leagues here, joined from the feed.
    assert set(bs.SWEPT) - {"fifa", "ucl"} <= held
    count = {lg: sum(lg in t.leagues for t in reg.teams.values()) for lg in held}
    assert (count["nfl"], count["nba"], count["mlb"], count["nhl"]) == (32, 30, 30, 32)


# ------------------------------------------------------------ ids are for good
def test_no_id_ever_given_is_gone_or_means_another_team(reg):
    given = tr.given_ids()
    assert not set(given) - set(reg.teams), "a team lost its id: use KEPT_IDS"
    assert not set(reg.teams) - set(given), "run tools/team_registry_report.py --write"
    assert {i: t.display_name for i, t in reg.teams.items()} == given


def test_a_team_that_moves_keeps_its_id(monkeypatch):
    monkeypatch.setitem(tr.KEPT_IDS, "mlb-las-vegas-athletics", "mlb-oakland-athletics")
    moved = tr._pro("mlb", "Las Vegas Athletics")
    assert moved.team_id == "mlb-oakland-athletics"
    assert moved.display_name == "Las Vegas Athletics"


def test_the_report_refuses_to_drop_an_id(reg):
    every, gone = report.ids(reg, {"nfl-st-louis-rams": "St. Louis Rams"})
    assert gone == ["nfl-st-louis-rams"] and "nfl-st-louis-rams" in every


def test_the_page_of_shared_names_is_the_codes(reg):
    assert report.PAGE.read_text(encoding="utf-8") == report.page(reg), (
        "run python tools/team_registry_report.py --write")
    said = subprocess.run([sys.executable, "tools/team_registry_report.py"],
                          capture_output=True, text=True, cwd=tr.IDS_PATH.parent, timeout=120)
    assert said.returncode == 0 and "shared by more than one club" in said.stdout


# -------------------------------------------------------------- the feed's ids
def test_the_feeds_ids_are_joined_and_nothing_is_guessed(feed):
    live = feed("nfl", {"id": 4, "full_name": "Chicago Bears", "name": "Bears",
                        "abbreviation": "CHI"},
                {"id": 99, "full_name": "Springfield Bears", "name": "Bears"})
    assert live.by_provider("nfl", 4) == "nfl-chicago-bears"
    assert live.by_provider("nfl", 99) == ""                 # never Chicago by its nickname
    assert live.unmatched == {"nfl": ["Springfield Bears"]}
    assert live.by_provider("ncaaf", 4) == ""                # an id is the league's own
    assert "chi" in live.get("nfl-chicago-bears").aliases
    # The tables' own registry is not touched by what a feed said.
    assert "chi" not in tr.seed().get("nfl-chicago-bears").aliases


def test_the_feeds_spellings_find_their_team(feed):
    live = feed("ncaaf", {"id": 1, "full_name": "California Golden Bears", "abbreviation": "CAL"},
                {"id": 2, "full_name": "San Diego St Aztecs", "abbreviation": "SDSU"},
                {"id": 3, "full_name": "Miami (OH) RedHawks"})
    assert [live.by_provider("ncaaf", i) for i in (1, 2, 3)] == [
        "ncaaf-california", "ncaaf-san-diego-state", "ncaaf-miami-oh"]
    live = feed("nba", {"id": 13, "full_name": "LA Clippers", "abbreviation": "LAC"},
                {"id": 23, "full_name": "Philadelphia 76ers", "abbreviation": "PHI"})
    assert live.by_provider("nba", 13) == "nba-los-angeles-clippers"
    assert live.by_provider("nba", 23) == "nba-philadelphia-sixers"


def test_a_city_the_feed_shortens_two_ways_is_shared(feed):
    feed("nfl", {"id": 4, "full_name": "Chicago Bears", "abbreviation": "CHI"})
    live = feed("nba", {"id": 5, "full_name": "Chicago Bulls", "abbreviation": "CHI"})
    assert live.shared("CHI") and len(live.candidates("chi")) == 2


def test_a_catalogue_read_again_is_read_again_here(feed):
    first = feed("nfl", {"id": 4, "full_name": "Chicago Bears"})
    assert tr.current() is first
    later = feed("nfl", {"id": 5, "full_name": "Chicago Bears"}, at=2.0)
    assert later.by_provider("nfl", 5) and not later.by_provider("nfl", 4)


# --------------------------------------------- one list, not one more list
def test_the_logos_read_their_teams_from_here(reg):
    ours = episode_logos.our_teams()
    assert episode_logos.ALSO_CALLED is tr.ALSO_CALLED
    for team in reg.teams.values():
        for league in team.leagues:
            if league in episode_logos.LEAGUES:
                assert (league, episode_logos._key(team.display_name)) in ours, team.team_id
    assert episode_logos.SAID_SHORT is tr.SAID_SHORT
    for short, full in tr.SAID_SHORT.items():
        assert full in {reg.get(t).display_name.lower() for t in reg.candidates(short)}, short
    # A nickname alone is never a logo's name.
    assert "bears" not in ours[("nfl", "chicago bears")][1]
