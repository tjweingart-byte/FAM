"""§769, the 12.3.26 II packet: the team search lists every team, a league
can be followed whole, college sports sit under NCAAF / NCAAM / NCAAW with
their conferences and a Top 25, and a sideways swipe on the player moves
through a playlist."""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as app_module
import balldontlie_scores as bs
import category_seed
import followable_teams as ft
import topics

ROOT = Path(__file__).resolve().parent.parent
WEB = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(bs, "CARDS", {})
    monkeypatch.setattr(bs, "TEAMS", {})
    monkeypatch.setattr(bs, "RANKINGS", {})
    ft._SEEN.update(at=0.0, teams={}, leagues={})  # noqa: SLF001
    yield TestClient(app_module.app)
    ft._SEEN.update(at=0.0, teams={}, leagues={})  # noqa: SLF001


def _page(client, q=""):
    return client.get("/api/teams/search", params={"q": q}).json()


# --------------------------------------------------------------------------
# Every team
# --------------------------------------------------------------------------
def test_every_team_of_every_league_is_listed(client):
    """The owner's screenshot: the NBA chip held Atlanta, Boston, Brooklyn
    and the one team they follow - the answer was the first 200 by name."""
    rows = _page(client)["teams"]
    for league, count in (("NBA", 30), ("NFL", 32), ("MLB", 30), ("NHL", 32)):
        assert sum(1 for r in rows if league in r["groups"]) == count, league
    names = {r["name"] for r in rows}
    assert {"Utah Jazz", "Washington Wizards", "Los Angeles Lakers",
            "St. Louis Cardinals", "St. Louis Blues", "Utah Mammoth"} <= names
    assert len(rows) >= len(category_seed.all_teams())


def test_a_typed_search_is_still_short(client):
    assert len(_page(client, "new")["teams"]) <= app_module.LIVE_SEARCH_ROWS


def test_the_old_league_field_is_kept_for_installed_clients(client):
    rows = {r["name"]: r for r in _page(client)["teams"]}
    assert rows["Boston Celtics"]["league"] == "NBA"
    assert rows["Duke Blue Devils"]["league"] == "ACC"


# --------------------------------------------------------------------------
# The top row
# --------------------------------------------------------------------------
def test_the_top_row_names_the_college_sports_not_their_conferences(client):
    page = _page(client)
    keys = [l["key"] for l in page["leagues"]]
    assert keys[:7] == ["NFL", "NBA", "MLB", "NHL", "NCAAF", "NCAAM", "NCAAW"]
    for conference in ("SEC", "Big Ten", "Big 12", "ACC"):
        assert conference not in keys
    by = {l["key"]: l for l in page["leagues"]}
    # 12.14.26: every Division I conference, the power four first.
    assert by["NCAAF"]["conferences"][:4] == ["SEC", "Big Ten", "Big 12", "ACC"]
    assert {"Pac-12", "Mountain West", "Big Sky", "SWAC"} <= set(by["NCAAF"]["conferences"])
    assert "Big East" in by["NCAAM"]["conferences"] and "Big East" not in by["NCAAF"]["conferences"]
    assert by["NBA"]["conferences"] == []
    duke = next(r for r in page["teams"] if r["name"] == "Duke Blue Devils")
    assert duke["groups"] == ["NCAAF", "NCAAM", "NCAAW"]
    assert duke["conference"] == "ACC"


def test_the_top_row_is_whole_while_typing(client):
    assert [l["key"] for l in _page(client, "lak")["leagues"]][:4] == ["NFL", "NBA", "MLB", "NHL"]


def test_every_chip_follows_a_league_the_rail_understands(client):
    for chip, key, follow in app_module.TEAM_SEARCH_LEAGUES:
        assert topics.followed_leagues([follow]) == (key,), chip
        assert key in bs.SWEPT


# --------------------------------------------------------------------------
# A followed league's games
# --------------------------------------------------------------------------
def _game(gid, home, away, at, state="scheduled"):
    return {"id": gid, "home_team": {"full_name": home},
            "visitor_team": {"full_name": away},
            "home_team_score": None, "visitor_team_score": None,
            "status_state": state, "datetime": at.isoformat(),
            "date": at.date().isoformat()}


def _hold(monkeypatch, key, rows):
    now = time.time()
    day = datetime.now(timezone.utc).date().isoformat()
    monkeypatch.setattr(bs, "CARDS", {key: {day: (now, rows)}})
    return now


def test_following_a_league_shows_every_game_on_its_card(monkeypatch):
    soon = datetime.now(timezone.utc) + timedelta(hours=2)
    now = _hold(monkeypatch, "nba", [
        _game(1, "Utah Jazz", "Memphis Grizzlies", soon),
        _game(2, "Orlando Magic", "Detroit Pistons", soon)])
    titles = {d["title"] for d in topics.followed_games(["NBA"], now, held=[])}
    assert titles == {"Utah Jazz vs Memphis Grizzlies", "Orlando Magic vs Detroit Pistons"}
    assert topics.followed_games(["NHL"], now, held=[]) == []


def test_a_followed_college_league_is_its_major_and_ranked_games(monkeypatch):
    assert topics._league_game("ncaaf", "Alabama Crimson Tide", "Troy Trojans")  # noqa: SLF001
    assert not topics._league_game("ncaaf", "Troy Trojans", "Akron Zips")  # noqa: SLF001
    monkeypatch.setattr(bs, "RANKINGS", {"ncaaf": (time.time(), [(19, "Troy Trojans")])})
    assert topics._league_game("ncaaf", "Troy Trojans", "Akron Zips")  # noqa: SLF001
    assert topics._league_game("nba", "Utah Jazz", "Memphis Grizzlies")  # noqa: SLF001


def test_a_league_nobody_follows_changes_nothing():
    assert topics.followed_leagues(["Boston Celtics", "Technology"]) == ()
    assert topics.followed_leagues(["College basketball"]) == ("ncaab",)
    assert topics.followed_leagues(["Women's college basketball"]) == ("ncaaw",)


# --------------------------------------------------------------------------
# Women's college basketball: read for its card alone
# --------------------------------------------------------------------------
def test_the_womens_game_is_swept_but_never_offered_to_everybody():
    assert "ncaaw" in bs.SWEPT and "ncaaw" in bs.CARD_ONLY
    assert "ncaaw" not in dict(topics.LATER_LEAGUES)
    assert topics.league_label("ncaaw") == "NCAAW"
    src = (ROOT / "balldontlie_scores.py").read_text(encoding="utf-8")
    assert "for row in () if key in CARD_ONLY else rows:" in src


# --------------------------------------------------------------------------
# Top 25
# --------------------------------------------------------------------------
def test_the_poll_read_is_the_newest_week_of_the_ap():
    rows = [
        {"poll": "AP Top 25", "season": 2026, "week": 13, "rank": 1, "team": {"full_name": "Old Leaders"}},
        {"poll": "AP Top 25", "season": 2026, "week": 14, "rank": 2, "team": {"full_name": "Texas Longhorns"}},
        {"poll": "AP Top 25", "season": 2026, "week": 14, "rank": 1, "team": {"full_name": "Ohio State Buckeyes"}},
        {"poll": "Coaches Poll", "season": 2026, "week": 14, "rank": 1, "team": {"full_name": "Georgia Bulldogs"}},
        {"poll": "AP Top 25", "season": 2026, "week": 14, "rank": 31, "team": {"full_name": "Receiving Votes"}},
        {"poll": "AP Top 25", "season": 2026, "week": 14, "rank": None, "team": {"full_name": "No Rank"}},
    ]
    assert bs._poll_rows(rows) == [(1, "Ohio State Buckeyes"), (2, "Texas Longhorns")]  # noqa: SLF001
    assert bs._poll_rows([]) == []  # noqa: SLF001
    assert bs._poll_rows([{"something": "else"}]) == []  # noqa: SLF001


def test_no_poll_held_draws_no_top_25(client):
    by = {l["key"]: l for l in _page(client)["leagues"]}
    assert by["NCAAF"]["top25"] == []
    assert "(lg.top25 || []).length ? [[\"top25\", \"Top 25\"]] : []" in WEB


def test_the_top_25_is_in_order_with_each_team_s_game(client, monkeypatch):
    monkeypatch.setattr(bs, "RANKINGS", {"ncaaf": (time.time(), [
        (1, "Ohio State Buckeyes"), (2, "Texas Longhorns"), (3, "Oregon Ducks")])})
    by = {l["key"]: l for l in _page(client)["leagues"]}
    ranked = by["NCAAF"]["top25"]
    assert [(t["rank"], t["name"]) for t in ranked] == [
        (1, "Ohio State Buckeyes"), (2, "Texas Longhorns"), (3, "Oregon Ducks")]
    assert all(t["card"] is None for t in ranked)
    assert by["NCAAM"]["top25"] == []


def test_a_failed_poll_read_is_not_asked_again_that_day():
    import asyncio

    class Refusing:
        asked = 0

        async def get(self, league, kind, path, params):
            Refusing.asked += 1
            raise RuntimeError("404")

    league = bs.LEAGUES["ncaab"]
    bs.RANKINGS.pop("ncaab", None)
    try:
        with pytest.raises(RuntimeError):
            asyncio.run(bs.league_rankings(Refusing(), league))
        assert asyncio.run(bs.league_rankings(Refusing(), league)) == []
        assert Refusing.asked == 1
    finally:
        bs.RANKINGS.pop("ncaab", None)


# --------------------------------------------------------------------------
# The screens
# --------------------------------------------------------------------------
def test_the_web_screen_draws_the_league_row_and_the_second_row():
    for needed in ("function liveLeagueFollowHTML", "function liveTop25HTML",
                   "function pickLiveSub", "liveRowGroups(x.row).indexOf(liveSearchLeague)"):
        assert needed in WEB, needed
    assert "Any NFL, NBA, MLB or NHL team" not in WEB


def test_the_player_swipes_sideways_through_a_playlist():
    block = WEB[WEB.index("**Sideways through a playlist**"):]
    block = block[:block.index("if(down > 90")]
    assert '"mixSkipBtn" : "mixPrevBtn"' in block
    assert "!mixBtn.hidden" in block      # nothing outside a playlist
    assert "> 28" in block                # never the edge's back drag
    swift = (ROOT / "ios/FAM/FAM/Views/PlayerView.swift").read_text(encoding="utf-8")
    drag = swift[swift.index("private var collapseDrag"):swift.index("private func showMyStory")]
    assert "model.skipMixItem()" in drag and "model.prevMixItem()" in drag
    assert re.search(r"across < 0, showsNext", drag)
    assert re.search(r"across > 0, model\.mixPlay != nil", drag)


def test_the_app_draws_what_the_web_draws():
    cards = (ROOT / "ios/FAM/FAM/Views/LiveCards.swift").read_text(encoding="utf-8")
    api = (ROOT / "ios/FAM/FAM/API.swift").read_text(encoding="utf-8")
    for needed in ("func leagueRow", "func rankedRow", "private var subChips",
                   "row.groups.contains(league)"):
        assert needed in cards, needed
    for needed in ("struct TeamSearchLeague", "struct RankedTeam", "let groups: [String]"):
        assert needed in api, needed
    assert "Any NFL, NBA, MLB or NHL team" not in cards


# --------------------------------------------------------------------------
# Found on review
# --------------------------------------------------------------------------
def test_a_ranked_team_s_game_is_today_s_never_one_further_off(client, monkeypatch):
    """A card's start is "HH:MM", read as today's: a game two days off
    would be printed on the wrong day, so it is not printed."""
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(bs, "RANKINGS", {"ncaaf": (time.time(), [
        (1, "Ohio State Buckeyes"), (2, "Texas Longhorns"), (3, "Oregon Ducks")])})
    day = now.date().isoformat()
    monkeypatch.setattr(bs, "CARDS", {"ncaaf": {day: (time.time(), [
        _game(1, "Ohio State Buckeyes", "Michigan Wolverines", now + timedelta(hours=3)),
        _game(2, "Texas Longhorns", "Texas A&M Aggies", now + timedelta(hours=40)),
        _game(3, "Oregon Ducks", "Washington Huskies", now - timedelta(hours=30), "post"),
    ])}})
    ranked = {t["name"]: t for t in
              {l["key"]: l for l in _page(client)["leagues"]}["NCAAF"]["top25"]}
    assert ranked["Ohio State Buckeyes"]["card"]["state"] == "scheduled"
    assert ranked["Texas Longhorns"]["card"] is None
    assert ranked["Oregon Ducks"]["card"] is None


def test_the_womens_card_is_all_that_is_kept():
    """No archive rows, score series or odds for a league nobody is
    offered: the listeners' database has no room to spare (§763)."""
    src = (ROOT / "balldontlie_scores.py").read_text(encoding="utf-8")
    sweep = src[src.index("for row in () if key in CARD_ONLY else rows:"):]
    assert sweep.index("if key in CARD_ONLY:") < sweep.index("_keep_finals(league, rows")


def test_typing_never_leaves_a_filter_on_that_shows_nothing():
    assert "if(typed && !kept.length) return out + rows(indexed);" in WEB
    cards = (ROOT / "ios/FAM/FAM/Views/LiveCards.swift").read_text(encoding="utf-8")
    assert "if typed && kept.isEmpty { return [(\"\", teams.sorted(by: byName))] }" in cards


def test_a_sideways_scroller_keeps_its_own_drag():
    block = WEB[WEB.index("Nor one inside something that itself scrolls sideways"):]
    assert "n.scrollWidth > n.clientWidth + 1" in block[:500]


def test_the_search_s_follows_are_gathered_a_step_at_a_time():
    """§773: Main's iOS build failed on three key-path chains joined in
    one expression ("unable to type-check this expression in reasonable
    time"). Each list is typed before they are joined."""
    cards = (ROOT / "ios/FAM/FAM/Views/LiveCards.swift").read_text(encoding="utf-8")
    search = cards[cards.index("private func search() async"):cards.index("private func teamRow")]
    assert "let followedTeams: [String]" in search
    assert "+ page.leagues" not in search
