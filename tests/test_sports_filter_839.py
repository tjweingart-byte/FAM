"""Explore's sport filter (§839): a picked league is its games and
nothing else (each team's next within the week, §853,
`tests/test_league_week_853.py`); no pick is the old rail."""
from __future__ import annotations

import re
import time
from pathlib import Path

import topics as T

ROOT = Path(__file__).resolve().parent.parent


def _fake(monkeypatch, games):
    calls = {}

    def fake_followed(interests, now=None, held=None, every_game_in=(), week=False):
        calls["every"] = frozenset(every_game_in)
        return [dict(g) for g in games]

    monkeypatch.setattr(T, "followed_games", fake_followed)
    return calls


def test_a_picked_league_is_its_whole_day_and_nothing_else(monkeypatch):
    games = [
        {"id": "a", "title": "Utah State vs BYU", "league": "NCAAB", "card": {"state": "scheduled"}},
        {"id": "b", "title": "Navy vs Army", "league": "CFB", "card": {"state": "live"}},
        {"id": "c", "title": "Tiny vs Small", "league": "CFB", "card": {"state": "scheduled"}},
        {"id": "d", "title": "Chiefs vs Bills", "league": "NFL", "card": {"state": "live"}},
    ]
    calls = _fake(monkeypatch, games)
    rails = T.score_rails((), time.time(), held=[], quotes={}, leagues=("ncaaf",))
    assert calls["every"] == {"ncaaf"}
    # Every college football game, whatever its conference; nothing else.
    assert [d["id"] for d in rails["sports"]] == ["b", "c"]
    assert "markets" in rails


def test_unknown_keys_are_ignored_and_no_pick_is_the_old_rail(monkeypatch):
    calls = _fake(monkeypatch, [])
    T.score_rails((), time.time(), held=[], quotes={}, leagues=("cricket",))
    # An unknown key is no pick: the old rail asks for no league's whole day.
    assert calls.get("every", frozenset()) == frozenset()
    assert {"nfl", "ncaaf", "nba", "ncaab", "nhl", "mlb"} <= T.SPORT_FILTER_LEAGUES


def test_the_page_draws_the_pill_and_never_stores_the_pick():
    html = (ROOT / "static" / "index.html").read_text()
    assert 'onclick="openSportsFilter()"' in html
    assert '"?leagues=" + encodeURIComponent' in html
    assert "var sportsFilter = { label: \"\", keys: [] };" in html
    # Never stored: All on every open.
    start = html.index("function setSportsFilter")
    body = html[start:html.index("function placeSportsFilter")]
    assert "localStorage" not in body and "localPrefs" not in body
    # Every client key is one the server accepts.
    import re
    keys = set(re.findall(r'\["([a-z]+)", "', html[html.index("var SPORT_LEAGUES"):start]))
    assert keys == set(T.SPORT_FILTER_LEAGUES)


def test_the_pick_is_a_grid_of_leagues_from_the_pill():
    """§853, the owner 12.10: no sub categories, the most popular first,
    the league's mark over its name, three columns, scrolling; names on up
    to two lines, every square the same."""
    html = (ROOT / "static" / "index.html").read_text()
    css = html[html.index(".sf-menu{"):html.index("@keyframes sfMenuIn")]
    assert "position:fixed" in css and "overflow-y:auto" in css
    grid = html[html.index(".sf-grid{"):][:120]
    assert "repeat(3, minmax(0, 1fr))" in grid
    mark = html[html.index(".sf-mark{"):][:120]
    assert "aspect-ratio:1" in mark
    name = html[html.index(".sf-name{"):][:300]
    assert "-webkit-line-clamp:2" in name
    fn = html[html.index("function openSportsFilter"):html.index("function placeSportsFilter")]
    assert "showActionSheet" not in fn and '"All sports"' in fn
    order = re.findall(r'\["([a-z]+)", "', html[html.index("var SPORT_LEAGUES"):html.index("function setSportsFilter")])
    assert order[:5] == ["nfl", "nba", "ncaaf", "mlb", "nhl"]
