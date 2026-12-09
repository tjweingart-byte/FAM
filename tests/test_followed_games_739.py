"""A followed team's game is always on its listener's Sports rail (§739,
the owner 12.2, over a screenshot of Explore: "The Lakers (a team I follow)
are playing today and it's not being displayed. I don't follow Minnesota or
Michigan State and it's being recommended for some reason").

Four causes, each pinned here:

1. The sweep asked BALLDONTLIE for today's and yesterday's games and filed
   each under its UTC start: a 7:30 PM Pacific tip-off is 03:30 UTC
   tomorrow, so it was read and thrown away until UTC midnight.
2. The listener's own games came only from the live story pool, which
   keeps the sweep's 24 strongest signals - alphabetically, among a hundred
   college games - so a followed game on the card was not theirs.
3. "Lakers", followed as typed, was no team: only full names were.
4. A card the server gave no reason was printed "Popular" by both clients,
   and a start past UTC midnight was dated yesterday.
"""
from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import time

from fastapi.testclient import TestClient

import app as appmod
import balldontlie
import categories as C
import stories
import balldontlie_scores as bs
import config
import live_sources
import story_sources
import topics as T

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text(encoding="utf-8")

LAKERS = {"id": 14, "full_name": "Los Angeles Lakers", "name": "Lakers"}
SUNS = {"id": 24, "full_name": "Phoenix Suns", "name": "Suns"}
GOPHERS = {"id": 301, "full_name": "Minnesota Golden Gophers", "name": "Golden Gophers"}
SPARTANS = {"id": 302, "full_name": "Michigan State Spartans", "name": "Spartans"}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("TEAMS", "STANDINGS", "SCHEDULES", "CARDS", "SWEPT_AT", "FAILURES"):
        monkeypatch.setattr(bs, name, {})


def _row(gid, home, away, start, state="scheduled", hs=None, as_=None, date=None):
    return {"id": gid, "home_team": home, "visitor_team": away,
            "home_team_score": hs, "visitor_team_score": as_, "status_state": state,
            "datetime": start.isoformat(),
            "date": date or start.date().isoformat()}


# --- 1. the sweep keeps an evening game in the West ----------------------

def test_the_sweep_asks_for_tomorrow_and_files_a_pacific_tip_off(monkeypatch):
    patched = dataclasses.replace(config.settings, balldontlie_api_key="bdl-key",
                                  balldontlie_tier="goat")
    for module in (balldontlie, bs, live_sources, story_sources):
        monkeypatch.setattr(module, "settings", patched)
    monkeypatch.setattr(bs, "SWEPT", ("nba",))
    now = datetime.now(timezone.utc)
    today = now.date()
    tomorrow = today + timedelta(days=1)
    # Listed under today's US date; it starts at 03:30 UTC tomorrow.
    tip = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 3, 30, tzinfo=timezone.utc)
    asked: list = []

    async def fake_json(url, headers, params, timeout):
        asked.append(dict(params))
        return {"data": [_row(55, LAKERS, SUNS, tip, date=today.isoformat())]}

    monkeypatch.setattr(live_sources, "_json", fake_json)
    source = bs.make_signals()()
    days = source.due("nba", now.timestamp())
    assert tomorrow.isoformat() in days and today.isoformat() in days
    asyncio.run(source.collect(10))
    assert any(tomorrow.isoformat() in str(p) for p in asked)
    held = bs.CARDS["nba"][tomorrow.isoformat()][1]
    assert [r["id"] for r in held] == [55]


def test_the_sweep_reads_every_page_of_a_busy_day(monkeypatch):
    patched = dataclasses.replace(config.settings, balldontlie_api_key="bdl-key",
                                  balldontlie_tier="goat")
    for module in (balldontlie, bs, live_sources, story_sources):
        monkeypatch.setattr(module, "settings", patched)
    monkeypatch.setattr(bs, "SWEPT", ("nba",))
    start = datetime.now(timezone.utc) + timedelta(hours=2)

    async def fake_json(url, headers, params, timeout):
        if params.get("cursor"):
            return {"data": [_row(56, LAKERS, SUNS, start)]}
        return {"data": [_row(1, GOPHERS, SPARTANS, start)], "meta": {"next_cursor": 9}}

    monkeypatch.setattr(live_sources, "_json", fake_json)
    asyncio.run(bs.make_signals()().collect(10))
    ids = {r["id"] for _at, rows in bs.CARDS["nba"].values() for r in rows}
    assert ids == {1, 56}


# --- 2. theirs from the scoreboard, ahead of anything popular ------------

def _card(monkeypatch, key, rows, read_at):
    by_day: dict = {}
    for row in rows:
        by_day.setdefault(bs._day_of(row), (read_at, []))[1].append(row)  # noqa: SLF001
    monkeypatch.setitem(bs.CARDS, key, by_day)


def test_the_screenshot_the_lakers_lead_and_the_college_game_is_not_called_popular(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    lakers = _row(55, LAKERS, SUNS, now + timedelta(hours=8))
    college = _row(9, GOPHERS, SPARTANS, now + timedelta(hours=4))
    # A full NBA night before the Lakers: the later-today cap is twelve.
    others = [_row(100 + i, {"id": 900 + i, "full_name": f"Team {i} Alphas"},
                   {"id": 950 + i, "full_name": f"Team {i} Betas"},
                   now + timedelta(hours=1, minutes=i)) for i in range(20)]
    _card(monkeypatch, "nba", [lakers] + others, t)
    _card(monkeypatch, "ncaab", [college], t)
    sports = T.score_rails(("Lakers",), t, held=[], quotes={})["sports"]
    first = sports[0]
    assert first["title"] == "Los Angeles Lakers vs Phoenix Suns"
    assert first["following"] == ["Los Angeles Lakers"] and not first["popular"]
    assert first["id"].startswith(T.GAME_TILE_PREFIX) and "Lakers" in first["query"]
    gophers = next(d for d in sports if "Gophers" in d["title"])
    # Offered as a major-conference game, with no reason it cannot back.
    assert gophers["why"] == "" and gophers["following"] == []


def test_followed_games_reads_the_card_whatever_the_pool_holds(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    live = _row(55, LAKERS, SUNS, now - timedelta(hours=1), state="in_progress", hs=60, as_=58)
    old_final = _row(54, SUNS, LAKERS, now - timedelta(hours=30), state="final", hs=99, as_=101)
    far = _row(57, LAKERS, SUNS, now + timedelta(hours=40))
    _card(monkeypatch, "nba", [live, old_final, far], t - T.SCORE_CARD_MAX_AGE - 60)
    games = T.followed_games(("LA Lakers",), t, held=[])
    assert [g["id"] for g in games] == [f"{T.GAME_TILE_PREFIX}nba-55"]
    # Live, but read too long ago to say the score.
    card = games[0]["card"]
    assert card["state"] == "live" and card["home_score"] is None
    assert T.followed_games(("Kings",), t, held=[]) == []


def test_a_game_card_tap_is_answered_for_a_game_on_the_card(monkeypatch):
    """Theirs first; since the 12.9.26 packet (§832) any game on the
    scoreboard's card is answered too, as Explore offers it to anybody. A
    game the card does not hold still buys nothing."""
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    _card(monkeypatch, "nba", [_row(55, LAKERS, SUNS, now + timedelta(hours=3))], t)
    monkeypatch.setattr(appmod.PREFS, "get",
                        lambda user: SimpleNamespace(interests=["Lakers"], topics=[]))
    query = appmod._served_tile_query(f"{T.GAME_TILE_PREFIX}nba-55", "u1")  # noqa: SLF001
    assert "Los Angeles Lakers" in query and "Phoenix Suns" in query
    assert appmod._served_tile_query(f"{T.GAME_TILE_PREFIX}nba-99", "u1") == ""  # noqa: SLF001
    assert appmod._served_tile_query(f"{T.GAME_TILE_PREFIX}nba-55", "") == query  # noqa: SLF001
    assert appmod._served_tile_query(f"{T.GAME_TILE_PREFIX}nba-99", "") == ""  # noqa: SLF001


def test_a_series_game_is_not_hidden_by_last_nights_final(monkeypatch):
    # The same matchup two nights running: one card each, by the game's id.
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    last_night = _row(60, LAKERS, SUNS, now - timedelta(hours=15), state="final", hs=110, as_=104)
    tonight = _row(61, LAKERS, SUNS, now + timedelta(hours=8))
    _card(monkeypatch, "nba", [last_night, tonight], t)
    games = T.followed_games(("Lakers",), t, held=[])
    assert [g["card"]["state"] for g in games] == ["final", "scheduled"]
    assert {g["id"] for g in games} == {f"{T.GAME_TILE_PREFIX}nba-60",
                                        f"{T.GAME_TILE_PREFIX}nba-61"}


def test_a_held_story_plays_in_its_games_place_once(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    tonight = now + timedelta(hours=3)
    _card(monkeypatch, "nba", [_row(61, LAKERS, SUNS, tonight)], t)
    story = T.Topic(id="held-lakers", title="Lakers host the Suns", subtitle="",
                    query="what to watch in Lakers vs Suns", tags=("sports", "nba"), icon="",
                    domain=stories.SPORTS, subject="Los Angeles Lakers vs Phoenix Suns",
                    live_line=f"Starts {tonight:%H:%M} UTC", live_status="scheduled",
                    live_as_of=t - 600)
    games = T.followed_games(("Lakers",), t, held=[story])
    assert [g["id"] for g in games] == ["held-lakers"]
    assert games[0]["query"] == "what to watch in Lakers vs Suns"


def test_a_scheduled_game_read_before_it_began_is_not_still_to_come(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    began = now - timedelta(hours=1)
    _card(monkeypatch, "nba", [_row(62, LAKERS, SUNS, began)], t - 3 * 3600)
    assert T.followed_games(("Lakers",), t, held=[]) == []


@pytest.fixture()
def signed_in(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "EVENTS", T.EventStore(str(tmp_path / "api.db")))
    c = TestClient(appmod.app)
    c.post("/api/auth/signup", json={"email": f"s{time.time_ns()}@fam.test",
                                     "password": "a-long-enough-password"})
    yield c
    T.reset_topic_tags()


def test_the_lit_star_unfollows_a_team_saved_by_its_short_name(signed_in):
    # Saved as typed; the rail's star names it in full.
    assert signed_in.post("/api/follow", json={"topic": "Lakers"}).json()["following"]
    assert signed_in.post("/api/follow", json={"topic": "Boston sports"}).json()["following"]
    gone = signed_in.post("/api/follow/remove", json={"topic": "Los Angeles Lakers"}).json()
    assert gone["following"] is False and "Lakers" not in gone["topics"]
    # A wider choice that also names a team is not taken with it.
    assert "Boston sports" in gone["topics"]


# --- 3. a team followed by its short name is the team ---------------------

@pytest.mark.parametrize("typed", ["Lakers", "LA Lakers", "Lakers basketball",
                                   "lakers fan", "Los Angeles Lakers"])
def test_a_short_name_is_the_team(typed):
    assert T.followed_teams((typed,)) == ("los angeles lakers",)


@pytest.mark.parametrize("typed", ["Kings", "Heat", "Jazz", "Giants", "Thunder"])
def test_a_name_that_means_something_else_is_left_alone(typed):
    assert T.followed_teams((typed,)) == ()


def test_a_tile_that_says_only_the_nickname_names_the_team():
    watch = T.FamiliarWords().naming(T.followed_names(("Los Angeles Lakers",)))
    said = T.Topic(id="x", title="Lakers rally past the Suns", subtitle="",
                   query="how did the Lakers come back", tags=("sports",), icon="")
    other = T.Topic(id="y", title="Kings win in overtime", subtitle="",
                    query="kings overtime", tags=("sports",), icon="")
    assert T.followed_name(said, watch) == "los angeles lakers"
    assert T.followed_name(other, watch) == ""


# --- 4. the clients ------------------------------------------------------

def test_no_client_prints_popular_without_the_servers_reason():
    assert '(t.popular ? "Popular" : "")' not in HTML
    assert 'escapeHtml(t.why || "")' in HTML
    assert 'why.isEmpty && popular ? "Popular"' not in SWIFT


def test_a_start_past_utc_midnight_is_dated_tomorrow_on_both_clients():
    assert "if(at.getTime() < d.getTime() - 6 * 3600 * 1000) at = new Date(at.getTime() + 86400 * 1000);" in HTML
    assert "if at < now.addingTimeInterval(-6 * 3600) { at = at.addingTimeInterval(86400) }" in SWIFT


# --- 12.8.26: a shared nickname is not the team ---------------------------

def _held_game(gid, title, subject, tags=("sports",)):
    t = datetime.now(timezone.utc).timestamp()
    return T.Topic(id=gid, title=title, subtitle="", query=f"what to watch in {title}",
                   tags=tags, icon="", domain=stories.SPORTS, subject=subject,
                   live_line="Live · " + subject.replace(" vs ", " 70–60 ") + " · 3:10 - 2nd Half",
                   live_status="in_progress", live_as_of=t - 60)


def test_following_the_lakers_does_not_bring_the_mercyhurst_lakers():
    # The owner, 12.8.26: "following the los angeles lakers somehow adds the
    # Mercyhurst lakers to my liked teams". The short name "Lakers" matched
    # a college game's title; the card's sides are asked instead.
    t = datetime.now(timezone.utc).timestamp()
    mercyhurst = _held_game("merc", "Mercyhurst Lakers vs Coppin State Eagles",
                            "Mercyhurst Lakers vs Coppin State Eagles",
                            ("sports", "college basketball"))
    la = _held_game("la", "Lakers host the Suns", "Los Angeles Lakers vs Phoenix Suns",
                    ("sports", "nba"))
    for follow in ("Los Angeles Lakers", "Lakers"):
        assert [g.id for g in T.team_scores((follow,), t, held=[mercyhurst, la])] == ["la"]


def test_a_side_said_by_its_city_initials_is_still_the_team():
    t = datetime.now(timezone.utc).timestamp()
    la = _held_game("la", "Lakers rally", "LA Lakers vs Phoenix Suns", ("sports", "nba"))
    assert [g.id for g in T.team_scores(("Los Angeles Lakers",), t, held=[la])] == ["la"]
