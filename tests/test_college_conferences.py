"""Every Division I college side, by conference (PROBLEMS.md §901; the owner
12.14.26: "It doesn't seem like we have every college sports team within
the app right now. For all college sports, it should be broken down by
conference when you are looking through any sport. For example, San Diego
State is not in the app right now")."""
from __future__ import annotations

import os
import sys
import time
from collections import Counter

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import categories as C  # noqa: E402
import college_conferences as CC  # noqa: E402
import followable_teams as F  # noqa: E402
import power_conferences as P  # noqa: E402
import stories  # noqa: E402
import topics as T  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts: str) -> str:
    with open(os.path.join(HERE, *parts), encoding="utf-8") as fh:
        return fh.read()


# --- the table --------------------------------------------------------------

def test_every_division_one_basketball_school_once():
    schools = [s for v in CC.BASKETBALL.values() for s in v]
    assert len(CC.BASKETBALL) == 32 and len(schools) == 365  # 2026-27
    assert not [s for s, n in Counter(schools).items() if n > 1]


def test_every_fbs_school_once_and_the_fcs_too():
    fbs = [s for c, v in CC.FOOTBALL.items() if c in CC.FBS for s in v]
    assert len(fbs) == 138  # 2026
    every = [s for v in CC.FOOTBALL.values() for s in v]
    assert not [s for s, n in Counter(every).items() if n > 1]
    assert len(every) > 250


def test_san_diego_state_is_in_the_pac_12():
    assert "San Diego State Aztecs" in F.picker_teams("ncaaf")
    assert "San Diego State Aztecs" in F.picker_teams("ncaab")
    for said in ("San Diego State Aztecs", "San Diego St Aztecs", "SDSU", "San Diego State"):
        assert CC.conference_of(said, "ncaaf") == "Pac-12", said
        assert CC.conference_of(said, "ncaab") == "Pac-12", said
    # San Diego the city is not the school; the Toreros are another school.
    assert CC.canonical("San Diego Toreros") == "San Diego Toreros"
    assert CC.conference_of("San Diego Toreros", "ncaab") == "West Coast"


def test_a_conference_is_the_sports_own():
    assert CC.conference_of("Notre Dame Fighting Irish", "ncaaf") == "FBS Independents"
    assert CC.conference_of("Notre Dame Fighting Irish", "ncaab") == "ACC"
    assert CC.conference_of("Gonzaga Bulldogs", "ncaaf") == ""
    assert CC.conference_of("Northern Illinois Huskies", "ncaaf") == "Mountain West"
    assert CC.conference_of("Northern Illinois Huskies", "ncaab") == "Horizon"
    assert CC.conference_of("Villanova Wildcats", "ncaaf") == "Patriot League"
    assert CC.conference_of("Villanova Wildcats", "ncaaw") == "Big East"


def test_the_power_four_are_read_from_power_conferences_never_copied():
    for conference, schools in P.CONFERENCES.items():
        mine = {CC.full_name(s) for s in CC.BASKETBALL[conference]}
        theirs = {P.display(f"{a[0]} {n}") for a, n in schools}
        assert {F.key_of(x) for x in mine} == {F.key_of(x) for x in theirs}, conference


def test_the_rails_gate_is_still_the_power_four():
    """`power_conferences` decides which college games anybody is offered:
    listing every school changes who can be followed, not that gate."""
    assert not P.has_power_side("San Diego State Aztecs", "Gonzaga Bulldogs")
    assert P.has_power_side("Duke Blue Devils")


def test_the_order_is_power_first_then_a_to_z_fbs_before_fcs():
    assert CC.ORDER["ncaaf"][:4] == ("SEC", "Big Ten", "Big 12", "ACC")
    fbs_end = max(CC.ORDER["ncaaf"].index(c) for c in CC.FOOTBALL if c in CC.FBS)
    assert all(CC.ORDER["ncaaf"].index(c) > fbs_end for c in CC.FOOTBALL if c not in CC.FBS)
    assert CC.ORDER["ncaab"][:5] == ("SEC", "Big Ten", "Big 12", "ACC", "Big East")
    names = [n for n, _c in CC.teams("ncaab")]
    assert len(names) == 365 and names.index("Alabama Crimson Tide") < names.index("Air Force Falcons")


# --- following ----------------------------------------------------------------

def test_a_school_is_one_team_by_any_of_its_names():
    assert F.same_team("San Diego St Aztecs", "San Diego State Aztecs", "ncaab")
    assert not F.same_team("Miami (OH) RedHawks", "Miami Hurricanes", "ncaaf")
    key, name, _league = F.team_named("San Diego State")
    assert name == "San Diego State Aztecs"


def test_the_rail_knows_a_followed_school_by_the_scoreboards_spelling():
    own = {F.key_of("San Diego State Aztecs")}
    assert T._side_followed("San Diego St Aztecs", own, "ncaab")  # noqa: SLF001
    assert not T._side_followed("San Diego Toreros", own, "ncaab")  # noqa: SLF001
    assert not T._side_followed("San Diego St Aztecs", own, "nba")  # noqa: SLF001


def test_a_school_named_for_an_everyday_subject_is_never_followed_by_that_word():
    for word in ("Army", "Navy", "Liberty", "Temple", "Rice"):
        assert F.team_named(word) == ("", "", ""), word
    assert F.team_named("Army Black Knights")[1] == "Army Black Knights"


def test_the_providers_spelling_never_lists_a_school_twice(monkeypatch):
    import balldontlie_scores as bs

    monkeypatch.setitem(bs.TEAMS, "ncaab", (time.time(), {1: {"id": 1, "full_name": "San Diego St Aztecs"}}))
    monkeypatch.setitem(F._SEEN, "at", 0.0)  # noqa: SLF001
    names = [n for _k, (n, _lg) in F.known(now=time.time() + 10_000).items() if "San Diego" in n]
    assert "San Diego St Aztecs" not in names and "San Diego State Aztecs" in names
    F._SEEN["at"] = 0.0  # noqa: SLF001


# --- the picker ---------------------------------------------------------------

@pytest.fixture()
def tree(tmp_path, monkeypatch):
    cats = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", cats)
    C.apply_seed(cats)
    T.reset_topic_tags()
    stories.seed([])
    yield cats
    stories.seed([])
    T.reset_topic_tags()


def test_a_college_league_opens_to_every_school_by_conference(tree):
    dressed = F.dress_follow_tree(T.follow_tree())
    sports = [w for w in dressed["worlds"] if w["id"] == "sports"][0]
    for label, league in (("College Football", "ncaaf"), ("College Basketball", "ncaab")):
        sides = [m for s in sports["subtopics"] for m in s.get("more", [])
                 if m.get("under") == label]
        assert len(sides) == len(CC.teams(league)), label
        assert all(m.get("conference") for m in sides), label
        sdsu = [m for m in sides if m["label"] == "San Diego State Aztecs"][0]
        assert sdsu["conference"] == "Pac-12"
        assert sdsu["conference_rank"] == CC.ORDER[league].index("Pac-12")
    # The tree is memoised and shared: untouched.
    plain = [w for w in T.follow_tree()["worlds"] if w["id"] == "sports"][0]
    assert not any(m.get("conference") for s in plain["subtopics"] for m in s.get("more", []))


def test_web_and_iphone_put_a_heading_over_each_conference():
    web = _read("static", "index.html")
    opened = web.split("function openedHTML", 1)[1].split("function isLeague", 1)[0]
    assert "k.conference !== lastConf" in opened and "sec(k.conference)" in opened
    kids = web.split("function kidsOf", 1)[1].split("function sportsCircles", 1)[0]
    assert "conference_rank" in kids
    door = _read("ios", "FAM", "FAM", "Views", "Door.swift")
    view = door.split("@ViewBuilder private func sportsView(", 1)[1].split("private func circleGrid(", 1)[0]
    assert "section(conf)" in view
    assert "conferenceRank" in door


# --- the team search ------------------------------------------------------------

@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "EVENTS", T.EventStore(str(tmp_path / "api.db")))
    c = TestClient(appmod.app)
    c.post("/api/auth/signup", json={"email": f"c{time.time_ns()}@fam.test",
                                     "password": "a-long-enough-password"})
    yield c
    T.reset_topic_tags()


def test_the_team_search_finds_san_diego_state_with_its_conferences(client):
    page = client.get("/api/teams/search", params={"q": "san diego"}).json()
    rows = {r["name"]: r for r in page["teams"]}
    sdsu = rows["San Diego State Aztecs"]
    assert sdsu["conference"] == "Pac-12"
    assert sdsu["conferences"] == {"NCAAF": "Pac-12", "NCAAM": "Pac-12", "NCAAW": "Pac-12"}
    assert sdsu["groups"] == ["NCAAF", "NCAAM", "NCAAW"]
    nd = {r["name"]: r for r in client.get("/api/teams/search", params={"q": "notre"}).json()["teams"]}
    assert nd["Notre Dame Fighting Irish"]["conferences"]["NCAAF"] == "FBS Independents"
    every = client.get("/api/teams/search").json()["teams"]
    names = [r["name"] for r in every if "NCAAM" in r["groups"]]
    assert len(names) == len(set(names)) and len(names) >= 365


#: The NCAA's FCS standings (ncaa.com/standings/football/fcs, updated Dec.
#: 13, 2026), school by school - §904 found five places the table, built from
#: news reports, disagreed with it.
NCAA_FCS_2026 = {
    "Big Sky": {"Montana State", "Northern Arizona", "Weber State", "UC Davis", "Montana",
                "Idaho", "Southern Utah", "Idaho State", "Cal Poly", "Portland State",
                "Eastern Washington", "Northern Colorado", "Utah Tech"},
    "CAA": {"Monmouth", "Bryant", "Albany", "Campbell", "Stony Brook", "Elon", "Sacred Heart",
            "New Hampshire", "North Carolina A&T", "Towson", "Rhode Island", "Maine", "Hampton"},
    "FCS Independents": {"Merrimack", "Chicago State"},
    "Ivy League": {"Harvard", "Yale", "Brown", "Princeton", "Dartmouth", "Penn", "Columbia",
                   "Cornell"},
    "MEAC": {"South Carolina State", "North Carolina Central", "Delaware State", "Howard",
             "Morgan State", "Norfolk State"},
    "Missouri Valley": {"South Dakota State", "South Dakota", "Youngstown State",
                        "North Dakota", "Illinois State", "Southern Illinois", "Northern Iowa",
                        "Murray State", "Indiana State"},
    "Northeast": {"Central Connecticut", "Duquesne", "LIU", "Robert Morris", "Stonehill",
                  "Wagner", "Mercyhurst", "Saint Francis"},
    "Ohio Valley": {"Western Illinois", "Southeast Missouri State", "UT Martin", "Lindenwood",
                    "Eastern Illinois", "Tennessee State", "Gardner-Webb",
                    "Charleston Southern"},
    "Patriot League": {"Lehigh", "Holy Cross", "Villanova", "Colgate", "Richmond", "Fordham",
                       "Lafayette", "Georgetown", "William & Mary", "Bucknell"},
    "Pioneer": {"Stetson", "Marist", "Butler", "Dayton", "St. Thomas", "San Diego",
                "Valparaiso", "Presbyterian", "Drake", "Davidson", "Morehead State"},
    "Southern": {"Mercer", "Tennessee Tech", "Chattanooga", "East Tennessee State",
                 "Western Carolina", "Samford", "Wofford", "Furman", "The Citadel", "VMI"},
    "Southland": {"Stephen F. Austin", "Lamar", "Incarnate Word", "Southeastern Louisiana",
                  "UT Rio Grande Valley", "Houston Christian", "McNeese", "Nicholls",
                  "East Texas A&M", "Northwestern State"},
    "SWAC": {"Alabama A&M", "Jackson State", "Alabama State", "Bethune-Cookman", "Florida A&M",
             "Mississippi Valley State", "Prairie View A&M", "Arkansas-Pine Bluff", "Southern",
             "Alcorn State", "Grambling State", "Texas Southern"},
    "UAC": {"Tarleton State", "Abilene Christian", "Austin Peay", "North Alabama",
            "Central Arkansas", "Eastern Kentucky", "West Georgia"},
}


def test_the_fcs_is_the_ncaas_school_by_school():
    fcs = {c: set(v) for c, v in CC.FOOTBALL.items() if c not in CC.FBS}
    assert fcs == NCAA_FCS_2026


def test_a_school_in_one_sport_only_still_reads_right():
    assert CC.conference_of("Saint Francis Red Flash", "ncaaf") == "Northeast"
    assert CC.conference_of("St. Francis (PA) Red Flash", "ncaab") == ""
    assert CC.conference_of("West Florida Argonauts", "ncaaf") == ""
    assert CC.conference_of("West Florida Argonauts", "ncaab") == "ASUN"
    assert CC.conference_of("Sacred Heart Pioneers", "ncaaf") == "CAA"
    assert CC.conference_of("Sacred Heart Pioneers", "ncaab") == "Metro"
    assert CC.conference_of("Richmond Spiders", "ncaaf") == "Patriot League"
