"""§917: a pregame card's betting lines - the main line, and kept fresh
until the start.

The owner, 12.16.26: "Need the betting lines on sports episodes. We want the
money line for each team under their name, then the games over/under (point
total) and the spread of the game in the middle (under the start time)."
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import balldontlie_scores as bs
import game_odds


def _market(question, outcomes, prices, group=None):
    return {"question": question, "groupItemTitle": group,
            "outcomes": json.dumps(outcomes), "outcomePrices": json.dumps(prices)}


# Polymarket's Leafs-Wild event as it was read on 12.16.26, cut down: a
# ladder of totals and of spreads, the first of each far from even.
EVENT = {"title": "Maple Leafs vs. Wild", "slug": "nhl-tor-min-2026-12-15",
         "eventDate": "2026-12-15", "markets": [
             _market("Maple Leafs vs. Wild", ["Maple Leafs", "Wild"], ["0.395", "0.605"]),
             _market("Maple Leafs vs. Wild: O/U 4.5", ["Over", "Under"], ["0.945", "0.055"]),
             _market("Maple Leafs vs. Wild: O/U 6.5", ["Over", "Under"], ["0.645", "0.355"]),
             _market("Maple Leafs vs. Wild: O/U 7.5", ["Over", "Under"], ["0.4", "0.6"]),
             _market("Spread: Wild (-2.5)", ["Wild", "Maple Leafs"], ["0.23", "0.77"]),
             _market("Spread: Wild (-1.5)", ["Wild", "Maple Leafs"], ["0.385", "0.615"]),
             _market("Spread: Maple Leafs (-1.5)", ["Maple Leafs", "Wild"], ["0.205", "0.795"]),
             _market("Maple Leafs vs. Wild: 1st Period O/U 1.5", ["Over", "Under"],
                     ["0.5", "0.5"]),
         ]}


def test_each_ladder_keeps_the_rung_nearest_even():
    odds = game_odds.parse_event(EVENT, "Minnesota Wild", "Toronto Maple Leafs")
    assert odds["home_moneyline"] == "-153" and odds["away_moneyline"] == "+153"
    assert odds["total_points"] == "7.5" and odds["total"] == "O/U 7.5"
    assert odds["spread_side"] == "home" and odds["spread_points"] == "-1.5"
    assert odds["spread"] == "Wild -1.5"


def _row(start: datetime, status="scheduled"):
    return {"id": 1, "status_state": status, "datetime": start.isoformat().replace("+00:00", "Z"),
            "home_team": {"full_name": "Minnesota Wild", "name": "Wild"},
            "visitor_team": {"full_name": "Toronto Maple Leafs", "name": "Maple Leafs"}}


def test_a_held_game_s_prices_are_asked_between_sweeps(monkeypatch):
    now = time.time()
    start = datetime.fromtimestamp(now, tz=timezone.utc) + timedelta(hours=8)
    row = _row(start)
    assert bs.status_of(row) == bs.live_facts.SCHEDULED and bs.start_of(row) == start.replace(microsecond=start.microsecond)
    day = bs._day_of(row)
    monkeypatch.setattr(bs, "CARDS", {"nhl": {day: (now, [row])}})
    monkeypatch.setattr(game_odds, "enabled", lambda: True)
    monkeypatch.setattr(game_odds, "ODDS", {})
    due = bs.odds_due(now)
    assert list(due) == ["nhl"] and due["nhl"] == [row]
    # Held and fresh: not due again inside the window.
    home, away = bs.sides(row, {})
    game_odds.ODDS[game_odds._key(bs.team_said(home), bs.team_said(away))] = {
        "at": now - 60, "odds": {"total_points": "6.5"}}
    assert bs.odds_due(now) == {}
    assert bs.odds_due(now + game_odds.ODDS_SECONDS + 1) != {}
    # Started, or too far ahead: nothing to price.
    assert bs.odds_due(start.timestamp() + 60) == {}
    monkeypatch.setattr(game_odds, "ODDS", {})
    assert bs.odds_due(start.timestamp() - bs.ODDS_AHEAD_SECONDS - 60) == {}
    # Off (staging, GAME_ODDS=0): never due.
    monkeypatch.setattr(game_odds, "enabled", lambda: False)
    assert bs.odds_due(now) == {}


def test_the_pass_runs_on_the_sweep_s_tick_one_at_a_time(monkeypatch):
    asked = []

    async def fake_ask(league, rows, catalogue):
        asked.append((league, len(rows)))
        await asyncio.sleep(0)

    monkeypatch.setattr(bs, "odds_due", lambda now: {"nhl": [{}]})
    monkeypatch.setattr(bs, "_ask_odds", fake_ask)
    monkeypatch.setattr(bs, "ODDS_PASS", None)
    # Outside a running loop it schedules nothing and never raises.
    assert bs.start_odds_pass(0.0) is False

    async def tick():
        first = bs.start_odds_pass(0.0)
        second = bs.start_odds_pass(0.0)
        await bs.ODDS_PASS
        return first, second

    assert asyncio.run(tick()) == (True, False)
    assert asked == [("nhl", 1)]


def test_the_sweep_s_idle_check_starts_the_pass():
    src = open(bs.__file__, encoding="utf-8").read()
    idle = src.split("        def idle(self, now: float) -> str:", 1)[1][:400]
    assert "start_odds_pass(now)" in idle
