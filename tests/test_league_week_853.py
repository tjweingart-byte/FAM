"""A picked league is each team's next game within the week (§853, the
owner 12.10: "When you click a specific sport/league, it should show every
teams next game within the week(only one per team, unless 1 team hasn't
played yet and the other has) in chronological order, with the users
favorited teams showing first even if they are playing later"; and, over a
pill reading "N...": "the NFL shouldn't be cutoff")."""
from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import balldontlie
import balldontlie_scores as bs
import config
import live_sources
import story_sources
import topics as T

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text(encoding="utf-8")
API = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text(encoding="utf-8")


def _team(n, name):
    return {"id": n, "full_name": name, "name": name.split()[-1]}


LAKERS, SUNS = _team(14, "Los Angeles Lakers"), _team(24, "Phoenix Suns")
CELTICS, KNICKS = _team(2, "Boston Celtics"), _team(20, "New York Knicks")
PISTONS, HAWKS = _team(9, "Detroit Pistons"), _team(1, "Atlanta Hawks")


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("TEAMS", "STANDINGS", "SCHEDULES", "CARDS", "WEEK", "WEEK_AT",
                 "SWEPT_AT", "FAILURES"):
        monkeypatch.setattr(bs, name, {})


def _row(gid, home, away, start, state="scheduled", hs=None, as_=None):
    return {"id": gid, "home_team": home, "visitor_team": away,
            "home_team_score": hs, "visitor_team_score": as_, "status_state": state,
            "datetime": start.isoformat(), "date": start.date().isoformat()}


def _store(monkeypatch, store, key, rows, read_at):
    by_day: dict = {}
    for row in rows:
        by_day.setdefault(bs._day_of(row), (read_at, []))[1].append(row)  # noqa: SLF001
    monkeypatch.setitem(store, key, by_day)


def _titles(sports):
    return [d["title"] for d in sports]


def test_each_teams_next_game_within_the_week_soonest_first(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    _store(monkeypatch, bs.CARDS, "nba", [
        _row(1, LAKERS, SUNS, now + timedelta(hours=3)),
        # Finished an hour ago: nobody's next game.
        _row(2, HAWKS, PISTONS, now - timedelta(hours=3), state="final", hs=101, as_=99),
    ], t)
    _store(monkeypatch, bs.WEEK, "nba", [
        _row(3, CELTICS, KNICKS, now + timedelta(days=4)),
        # The Lakers again, against a team already listed: not shown.
        _row(4, LAKERS, CELTICS, now + timedelta(days=5)),
        # The Lakers again, but it is the Hawks' next game: shown.
        _row(5, HAWKS, LAKERS, now + timedelta(days=2)),
        # Past the week.
        _row(6, PISTONS, SUNS, now + timedelta(days=9)),
    ], t)
    sports = T.score_rails((), t, held=[], quotes={}, leagues=("nba",))["sports"]
    assert _titles(sports) == ["Los Angeles Lakers vs Phoenix Suns",
                               "Atlanta Hawks vs Los Angeles Lakers",
                               "Boston Celtics vs New York Knicks"]
    assert all(d["card"]["state"] == "scheduled" for d in sports)
    # The day is the game's own, for a card that is not today's.
    assert sports[2]["card"]["starts_at"] == int((now + timedelta(days=4)).timestamp())


def test_a_favourited_team_leads_though_it_plays_later(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    _store(monkeypatch, bs.CARDS, "nba", [_row(1, LAKERS, SUNS, now + timedelta(hours=3))], t)
    _store(monkeypatch, bs.WEEK, "nba", [_row(3, CELTICS, KNICKS, now + timedelta(days=4))], t)
    sports = T.score_rails(("Boston Celtics",), t, held=[], quotes={}, leagues=("nba",))["sports"]
    assert _titles(sports) == ["Boston Celtics vs New York Knicks",
                               "Los Angeles Lakers vs Phoenix Suns"]
    assert sports[0]["following"] == ["Boston Celtics"]


def test_a_game_under_way_is_that_teams_game(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    _store(monkeypatch, bs.CARDS, "nba", [
        _row(1, LAKERS, SUNS, now - timedelta(hours=1), state="in_progress", hs=50, as_=48)], t)
    _store(monkeypatch, bs.WEEK, "nba", [_row(4, LAKERS, SUNS, now + timedelta(days=3))], t)
    sports = T.score_rails((), t, held=[], quotes={}, leagues=("nba",))["sports"]
    assert [d["card"]["state"] for d in sports] == ["live"]


def test_no_pick_never_reads_the_week(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    _store(monkeypatch, bs.WEEK, "nba", [_row(3, CELTICS, KNICKS, now + timedelta(days=4))], t)
    assert T.score_rails(("Boston Celtics",), t, held=[], quotes={})["sports"] == []


def test_the_week_is_read_inside_the_sweep_once_a_day(monkeypatch):
    patched = dataclasses.replace(config.settings, balldontlie_api_key="bdl-key",
                                  balldontlie_tier="goat")
    for module in (balldontlie, bs, live_sources, story_sources):
        monkeypatch.setattr(module, "settings", patched)
    monkeypatch.setattr(bs, "SWEPT", ("nba",))
    now = datetime.now(timezone.utc)
    later = now + timedelta(days=4)
    asked: list = []

    async def fake_json(url, headers, params, timeout):
        asked.append(dict(params))
        return {"data": [_row(3, CELTICS, KNICKS, later)]}

    monkeypatch.setattr(live_sources, "_json", fake_json)
    source = bs.make_signals()()
    asyncio.run(source.collect(10))
    week = [p for p in asked if later.date().isoformat() in str(p)]
    assert len(week) == 1
    assert [r["id"] for r in bs.WEEK["nba"][later.date().isoformat()][1]] == [3]
    # The day cards keep only their own three days: `due` reads them.
    assert later.date().isoformat() not in bs.CARDS["nba"]
    # A second sweep the same day asks for the cards, never the week again.
    bs.SWEPT_AT.clear()
    bs.CARDS.clear()
    asyncio.run(source.collect(10))
    assert len([p for p in asked if later.date().isoformat() in str(p)]) == 1


def test_a_week_that_could_not_be_read_costs_the_sweep_nothing(monkeypatch):
    now = datetime.now(timezone.utc).timestamp()

    class Broken:
        async def get(self, *a, **k):
            raise RuntimeError("refused")

    with pytest.raises(RuntimeError):
        asyncio.run(bs.league_week(Broken(), bs.LEAGUES["nba"], now))
    # Asked again in an hour, not a day and not at once.
    assert now - bs.WEEK_AT["nba"] == pytest.approx(bs.WEEK_SECONDS - bs.WEEK_RETRY_SECONDS)
    source = (ROOT / "balldontlie_scores.py").read_text()
    call = source[source.index("await league_week(self.client"):][:500]
    assert "except RateLimited" in call and "except Exception" in call


def test_both_clients_say_the_day_and_never_cut_the_pick():
    assert "function scoreStart(utc, startsAt)" in HTML
    assert "scoreStart(c.starts_utc, c.starts_at)" in HTML
    assert 'games this week."' in HTML and "games today." not in HTML
    assert "LiveCardText.start(card.startsUtc, at: card.startsAt)" in SWIFT
    assert "let startsAt: Double?" in API
    pill = SWIFT[SWIFT.index("private var sportsPill"):][:1800]
    # Sized first in its row, so the pick is whole while there is room;
    # never fixed, so the largest text cannot push the search off screen.
    assert ".layoutPriority(1)" in pill
    assert ".fixedSize(horizontal: true" not in pill and ".truncationMode" not in pill


def test_the_week_waits_when_the_minute_cannot_hold_it(monkeypatch):
    """The week reads come after every day card and only while the minute
    holds its pages and listeners' reserve both (`rule:sweep-on-demand`)."""
    patched = dataclasses.replace(config.settings, balldontlie_api_key="bdl-key",
                                  balldontlie_tier="all-star")
    for module in (balldontlie, bs, live_sources, story_sources):
        monkeypatch.setattr(module, "settings", patched)
    monkeypatch.setattr(bs, "SWEPT", ("nba",))
    now = datetime.now(timezone.utc)
    asked: list = []

    async def fake_json(url, headers, params, timeout):
        if "balldontlie" in url:
            asked.append(dict(params))
        return {"data": [_row(1, LAKERS, SUNS, now + timedelta(hours=2))]}

    monkeypatch.setattr(live_sources, "_json", fake_json)
    busy = balldontlie.Client()
    # Room for the day card and a few more, not for a week's pages too.
    for _ in range(balldontlie.PER_MINUTE["all-star"] - bs.SWEEP_RESERVE - 3):
        busy.pace()
    asyncio.run(bs.make_signals()(client=busy).collect(10))
    assert len(asked) == 1, "the week spent the listeners' room"
    assert "nba" not in bs.WEEK_AT, "a week not asked for is due next sweep"
