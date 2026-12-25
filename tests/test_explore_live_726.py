"""Explore's live rails (§726): Sports above Markets, the listener's own
first, then popular ones, each popular card with a + of its own and no +
for the rail."""
from __future__ import annotations

import time
from pathlib import Path

import live_sources
import stories
import topics as T

ROOT = Path(__file__).resolve().parent.parent


def _game(id_, home, hs, away, as_, as_of, state="Live"):
    if state == "Live":
        line = f"Live · {home} {hs}–{as_} {away} · the 2nd quarter"
    elif state == "Final":
        line = f"Final · {home} {hs}–{as_} {away}"
    else:
        line = "Starts 23:00 UTC"
    return T.Topic(id=id_, title=f"{home} vs {away}", subtitle="", query=f"q {id_}",
                   tags=("sports",), icon="", domain=stories.SPORTS, live_line=line,
                   live_status="in_progress", live_as_of=as_of)


def test_theirs_first_then_popular_live_games_by_followers():
    now = time.time()
    held = [
        _game("mine", "Boston Celtics", 50, "New York Knicks", 48, now - 60),
        _game("quiet", "Utah Jazz", 10, "Orlando Magic", 12, now - 60),
        _game("big", "Kansas City Chiefs", 10, "Buffalo Bills", 14, now - 60),
        _game("later", "Dallas Cowboys", 0, "New York Giants", 0, now - 60, state="Starts"),
        _game("stale", "Denver Broncos", 3, "Miami Dolphins", 0,
              now - T.SCORE_CARD_MAX_AGE - 5),
    ]
    rails = T.score_rails(("Boston Celtics",), now, held=held, quotes={},
                          team_followers={"kansas city chiefs": 40, "utah jazz": 2})
    ids = [d["id"] for d in rails["sports"]]
    # Theirs first and once; then live games, most followed first; never one
    # whose score is too old to show. A game to come follows them when it
    # starts later today (12.01 packet; §731), which depends on the clock.
    assert ids[:3] == ["mine", "big", "quiet"]
    assert set(ids[3:]) <= {"later"}
    assert [d["popular"] for d in rails["sports"]][:3] == [False, True, True]
    assert rails["sports"][1]["why"] == "Popular"
    # Both sides of a seeded matchup can be followed; theirs carries its star
    # too (§731), lit for the side they follow.
    assert set(rails["sports"][1]["follow"]) == {"Kansas City Chiefs", "Buffalo Bills"}
    assert rails["sports"][1]["following"] == []
    assert rails["sports"][0]["following"] == ["Boston Celtics"]


def test_a_side_the_tree_does_not_seed_has_no_plus():
    now = time.time()
    held = [_game("ars", "Arsenal FC", 2, "Nowhere Town FC", 1, now - 60)]
    # A Premier League game (§734: offered to anybody since the 12.1.26
    # packet), its league said as BALLDONTLIE's sweep tags it.
    held[0] = T.Topic(**{**held[0].__dict__, "tags": ("sports", "premier league")})
    card = T.score_rails((), now, held=held, quotes={})["sports"][0]
    # Since §746 a club is a team (Arsenal gets its +); a side nothing
    # knows would put nothing in the listener's own cards, so it gets none.
    assert card["popular"] and card["follow"] == ["Arsenal FC"]


def test_popular_games_are_capped():
    now = time.time()
    # In a major league (§734): a game of an unknown one is not offered.
    held = [T.Topic(**{**_game(f"g{i}", f"Home{i} Club", i, f"Away{i} Club", 0,
                               now - 60).__dict__, "tags": ("sports", "nba")})
            for i in range(T.POPULAR_PER_RAIL + 3)]
    assert len(T.score_rails((), now, held=held, quotes={})["sports"]) == T.POPULAR_PER_RAIL


def _quote(price, change, now, age=60):
    return {"data": {"c": price, "dp": change, "t": "2026-12-01T15:00:00Z"},
            "is_open": True, "at": now - age}


def test_markets_theirs_first_then_big_movers(monkeypatch):
    import watch
    from config import settings

    now = time.time()
    bar = float(settings.stories_market_move_percent)
    monkeypatch.setattr(watch, "symbol_for", lambda name: "NVDA" if name == "nvidia" else "")
    monkeypatch.setitem(live_sources.QUOTES, "NVDA", _quote(182.4, 0.3, now))
    quotes = {
        "NVDA": _quote(182.4, 0.3, now),
        "TSLA": _quote(248.9, -(bar + 2), now),
        "AAPL": _quote(231.1, bar + 1, now),
        "MSFT": _quote(400.0, bar / 4, now),           # too small to be a mover
        "META": _quote(500.0, bar + 5, now, age=10 ** 6),  # an old sweep
        "SPY": _quote(640.0, bar + 0.5, now),
    }
    story = T.Topic(id="m-tsla", title="Tesla slides", subtitle="",
                    query="why is tesla stock down today", tags=("money",), icon="",
                    domain=stories.MARKETS)
    rails = T.score_rails(("Nvidia",), now, held=[story], quotes=quotes)
    rows = rails["markets"]
    # The movers, then the rest of the sweep's fresh prices (§731): never
    # an old one.
    assert [r["symbol"] for r in rows] == ["NVDA", "TSLA", "AAPL", "SPY", "MSFT"]
    assert [r["popular"] for r in rows] == [False, True, True, True, True]
    assert rows[0]["following"] == ["nvidia"] or rows[0]["following"] == [rows[0]["name"]]
    assert rows[4]["why"] == "Watchlist"
    tsla = rows[1]
    assert (tsla["why"], tsla["follow"], tsla["id"]) == ("Big mover", ["Tesla"], "m-tsla")
    # No story held: it asks what is moving the price (12.9.26 packet,
    # §833 - it used to be a price to read with nothing to play).
    assert rows[2]["id"] == "quote-AAPL" and rows[2]["follow"] == ["Apple"]
    assert rows[2]["query"] == T.market_query("Apple")
    # An index is not a company to follow.
    assert rows[3]["follow"] == []
    # One already chosen whose ticker the watcher has not resolved keeps its
    # star, lit (§731: pressed again, it unfollows).
    again = T.score_rails(("Nvidia", "Tesla"), now, held=[story], quotes=quotes)
    tsla = next(r for r in again["markets"] if r["symbol"] == "TSLA")
    assert (tsla["follow"], tsla["following"]) == (["Tesla"], ["Tesla"])


def test_the_endpoint_answers_from_memory():
    from fastapi.testclient import TestClient

    import app

    body = TestClient(app.app).get("/api/explore/live").json()
    assert set(body) >= {"sports", "markets", "signed_in"}
    assert body["signed_in"] is False


def test_the_page_draws_two_rails_and_no_rail_plus():
    # §731: a star on each followable card, not a +, and a search beside
    # each heading.
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for needle in ('id="liveRails"', "function loadLiveRails(", 'liveRailHTML("Sports"',
                   'liveRailHTML("Markets"', "Market data powered by Tiingo",
                   "' lr-pop'", "function followFromRail(", "function unfollowFromRail(",
                   "LR_STAR", "function openLiveSearch(", 'id="screen-livesearch"',
                   'fetch(on ? "/api/follow" : "/api/follow/remove"',
                   ):
        assert needle in page, needle
    # Sports is drawn before Markets.
    assert page.index('liveRailHTML("Sports"') < page.index('liveRailHTML("Markets"')
    # They sit above the playlists since §1000, and nowhere else on the page.
    pane = page[page.index('id="mixesPane"'):]
    assert pane.index('id="liveRails"') < pane.index('id="mixListHead"') < pane.index('id="mixList"')
    assert page.count('id="liveRails"') == 1
