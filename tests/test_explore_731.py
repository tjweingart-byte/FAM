"""The 12.01 packet (§731): no "ready" on tiles; swipe right out of a chat;
Explore's Markets rail holds twenty prices with a stock search beside it;
the Sports rail shows the major leagues' games later today with a team
search beside it; every card's favourite is a star that stays, a check
once followed, and pressed again it unfollows."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as appmod
import balldontlie_scores
import categories as C
import live_sources
import stories
import story_sources
import topics as T

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(rel: str) -> str:
    return (IOS / rel).read_text(encoding="utf-8")


# --- "Remove 'ready' from tiles" ----------------------------------------

def test_no_tile_says_ready():
    assert "sec-ready" not in HTML
    assert "play\") + \" instantly" not in HTML and "instantly.\"" not in HTML
    daily = _swift("Views/DailyView.swift")
    assert 'Text("ready")' not in daily and 'of these play instantly."' not in daily
    assert 'Text("READY")' not in _swift("Views/MixDeck.swift")


# --- swipe right out of a chat -------------------------------------------

def test_a_chat_can_be_swiped_away_on_both_clients():
    # The web: a rightward drag on the conversation goes back.
    assert 'document.getElementById("screen-thread")' in HTML
    assert 'el.addEventListener("touchmove"' in HTML and "goBack();" in HTML
    chat = _swift("Views/ChatView.swift")
    assert ".simultaneousGesture(swipeOut)" in chat
    assert "social.back()" in chat
    # iOS's own edge swipe keeps the edge on the Messages tab.
    assert "inCover ? 0 : 28" in chat


def test_the_chat_swipe_on_the_messages_tab_is_one_back_and_ios_own_slide():
    # §777: a pushed chat has nothing behind it, so moving it by its own
    # offset slid it off over black and then popped it a second time. On
    # the tab the swipe goes back once and the stack's own slide plays; the
    # offset is the cover's alone.
    chat = _swift("Views/ChatView.swift")
    swipe = chat[chat.index("private var swipeOut"):chat.index("private func presentations")]
    changed = swipe[:swipe.index(".onEnded")]
    assert "if inCover {" in changed and "swipeX = value.translation.width" in changed
    tab = changed[changed.index("} else if !swipedBack"):]
    assert "swipedBack = true" in tab and "social.back()" in tab and "swipeX" not in tab
    ended = swipe[swipe.index(".onEnded"):]
    assert ended.index("if !inCover {") < ended.index("return") < ended.index("social.back()")
    # A chat opens at its foot; it is not scrolled there as it slides in.
    opening = chat[chat.index("if old == 0 || !popReady {"):]
    assert opening.index('proxy.scrollTo("bottom", anchor: .bottom)') < opening.index("withAnimation")


# --- Markets: twenty, then a search --------------------------------------

def _quote(price, change, now):
    return {"data": {"c": price, "dp": change, "t": int(now)}, "is_open": True, "at": now - 30}


def test_the_watchlist_can_fill_the_markets_rail():
    companies = [s for s, label in story_sources.WATCHLIST.items()
                 if not label.lower().startswith("the ")]
    assert len(story_sources.WATCHLIST) >= T.MARKETS_RAIL_SIZE == 20
    assert len(companies) >= 20


def test_the_markets_rail_holds_twenty_whatever_moved():
    now = time.time()
    quotes = {s: _quote(100.0 + i, 0.1 * (i % 5), now)
              for i, s in enumerate(story_sources.WATCHLIST)}
    rows = T.score_rails((), now, held=[], quotes=quotes)["markets"]
    assert len(rows) == 20
    # Nothing moved past the bar: all twenty are the watchlist, and every
    # company's card carries a star.
    assert {r["why"] for r in rows} == {"Watchlist"}
    assert all(r["follow"] == [r["name"]] for r in rows if not r["name"].startswith("the "))


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    stories.seed([])
    yield store
    stories.seed([])
    T.reset_topic_tags()


@pytest.fixture()
def client(monkeypatch, tmp_path, tree):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "EVENTS", T.EventStore(str(tmp_path / "api.db")))
    c = TestClient(appmod.app)
    c.post("/api/auth/signup", json={"email": f"s{time.time_ns()}@fam.test",
                                     "password": "a-long-enough-password"})
    return c


def test_the_stock_search_names_listings_with_their_prices(client, monkeypatch):
    import dataclasses

    import tiingo

    monkeypatch.setattr(appmod, "settings", dataclasses.replace(appmod.settings, tiingo_api_key="k"))
    monkeypatch.setattr(live_sources, "configured", lambda: {"markets": "tiingo"})
    asked = []

    async def search(self, query):
        asked.append(query)
        return [{"ticker": "NFLX", "name": "Netflix Inc", "assetType": "Stock",
                 "countryCode": "US", "isActive": True},
                {"ticker": "NFLY", "name": "YieldMax NFLX Option Income", "assetType": "ETF",
                 "countryCode": "US", "isActive": True},
                {"ticker": "NFLX.L", "name": "Netflix London", "assetType": "Stock",
                 "countryCode": "GB", "isActive": True}]

    async def iex(symbols, timeout=None):
        return {"NFLX": {"c": 98.5, "pc": 100.0, "dp": -1.5, "t": int(time.time())}}

    monkeypatch.setattr(tiingo.TiingoSource, "_search", search)
    monkeypatch.setattr(tiingo, "iex", iex)
    appmod.MARKET_SEARCHES.clear()
    live_sources.QUOTES.pop("NFLX", None)
    rows = client.get("/api/markets/search", params={"q": "netflix"}).json()["stocks"]
    assert [r["symbol"] for r in rows] == ["NFLX", "NFLY"]
    # The watchlist's own name; a price that stands; a fund has no star.
    assert rows[0]["name"] == "Netflix" and rows[0]["price"] == 98.5
    assert rows[0]["follow"] == ["Netflix"] and rows[1]["follow"] == []
    assert rows[1]["price"] is None
    # A second ask is answered from memory.
    client.get("/api/markets/search", params={"q": "Netflix"})
    assert asked == ["netflix"]
    live_sources.QUOTES.pop("NFLX", None)


def test_without_tiingo_the_stock_search_says_so(client, monkeypatch):
    monkeypatch.setattr(live_sources, "configured", lambda: {"markets": ""})
    r = client.get("/api/markets/search", params={"q": "apple"})
    body = r.json()
    assert r.status_code == 503 and "aren’t available" in (body.get("detail") or body.get("error"))


# --- Sports: later today, then a search ----------------------------------

def _scheduled(id_, home, away, starts, tags=("sports", "nba")):
    return T.Topic(id=id_, title=f"{home} vs {away}", subtitle="", query=f"q {id_}",
                   tags=tags, icon="", domain=stories.SPORTS,
                   live_line=f"Starts {starts} UTC", live_status="scheduled", live_as_of=0.0)


def test_games_later_today_fill_the_sports_rail_with_nothing_live(monkeypatch):
    now = time.time()
    hhmm = lambda at: datetime.fromtimestamp(at, tz=timezone.utc).strftime("%H:%M")  # noqa: E731
    held = [_scheduled("tonight", "Boston Celtics", "Utah Jazz", hhmm(now + 2 * 3600)),
            _scheduled("gone", "Phoenix Suns", "Utah Jazz", hhmm(now - 3 * 3600)),
            # The Premier League joined in the 12.1.26 packet (§734).
            _scheduled("epl", "Arsenal FC", "Chelsea FC", hhmm(now + 2 * 3600),
                       tags=("sports", "premier league")),
            # On the day card below too: the card's game plays this story.
            _scheduled("held-nhl", "Boston Bruins", "Buffalo Sabres",
                       hhmm(now + 3 * 3600), tags=("sports",))]
    at = datetime.fromtimestamp(now + 3 * 3600, tz=timezone.utc)
    row = {"id": 7, "status_state": "scheduled", "datetime": at.isoformat(),
           "date": at.date().isoformat(),
           "home_team": {"full_name": "Boston Bruins"},
           "visitor_team": {"full_name": "Buffalo Sabres"}}
    monkeypatch.setitem(balldontlie_scores.CARDS, "nhl", {at.date().isoformat(): (now, [row])})
    sports = T.score_rails((), now, held=held, quotes={})["sports"]
    ids = [d["id"] for d in sports]
    # The held game plays its story; one that started this morning is not
    # "later today".
    assert "tonight" in ids and "gone" not in ids and "epl" in ids
    tonight = next(d for d in sports if d["id"] == "tonight")
    # No "Later today" since §734: the league is the card's top right.
    assert tonight["popular"] and tonight["why"] == "" and tonight["league"] == "NBA"
    # The sweep's own card for the day, playing the held story about it;
    # either side can be starred.
    bruins = next(d for d in sports if d["title"] == "Boston Bruins vs Buffalo Sabres")
    assert bruins["id"] == "held-nhl" and bruins["why"] == "" and bruins["league"] == "NHL"
    assert ids.count("held-nhl") == 1
    assert bruins["card"]["state"] == "scheduled"
    assert set(bruins["follow"]) == {"Boston Bruins", "Buffalo Sabres"}
    assert len(sports) <= T.POPULAR_PER_RAIL + T.LATER_PER_RAIL


def test_a_day_card_game_nobody_asked_about_asks_about_the_game(monkeypatch):
    """It played nothing until the 12.9.26 packet (§833, the owner: "some of
    the sports buttons don't generate an episode so make sure they all
    can"): it asks about the game, by an id the server answers for anybody."""
    import app as app_mod

    now = time.time()
    at = datetime.fromtimestamp(now + 3 * 3600, tz=timezone.utc)
    row = {"id": 8, "status_state": "scheduled", "datetime": at.isoformat(),
           "date": at.date().isoformat(),
           "home_team": {"full_name": "Denver Nuggets"},
           "visitor_team": {"full_name": "Utah Jazz"}}
    monkeypatch.setitem(balldontlie_scores.CARDS, "nba", {at.date().isoformat(): (now, [row])})
    sports = T.score_rails((), now, held=[], quotes={})["sports"]
    game = next(d for d in sports if d["title"] == "Denver Nuggets vs Utah Jazz")
    assert game["id"] == "game-nba-8" and game["why"] == "" and game["league"] == "NBA"
    # A game to come asks for its preview (§854).
    assert game["query"] == "a preview of the NBA game between the Utah Jazz and the Denver Nuggets"
    # The server serves that question for that id, to a listener who follows
    # neither side, so the tap is a browse episode; a made-up id buys nothing.
    assert app_mod._served_tile_query("game-nba-8", "") == game["query"]  # noqa: SLF001
    assert app_mod._served_tile_query("game-nba-9", "") == ""  # noqa: SLF001


def test_a_price_nobody_follows_asks_what_is_moving_it(monkeypatch):
    """12.9.26 packet (§833): a sweep price with no story held plays too."""
    import app as app_mod
    import live_sources

    now = time.time()
    quotes = {"NVDA": {"data": {"c": 132.88, "dp": 2.33}, "is_open": True, "at": now},
              "SPY": {"data": {"c": 600.0, "dp": 0.4}, "is_open": True, "at": now}}
    monkeypatch.setattr(live_sources, "QUOTES", quotes)
    monkeypatch.setattr(live_sources, "usable_sweep", lambda q, n: True)
    import story_sources
    monkeypatch.setattr(story_sources, "WATCHLIST", {"NVDA": "Nvidia", "SPY": "the S&P 500"})
    markets = {q["symbol"]: q for q in T.score_rails((), now, held=[], quotes=quotes)["markets"]}
    assert markets["NVDA"]["id"] == "quote-NVDA"
    assert markets["NVDA"]["query"] == "what is moving Nvidia stock today"
    assert markets["SPY"]["query"] == "what is moving the S&P 500 today"
    assert app_mod._served_tile_query("quote-NVDA", "") == markets["NVDA"]["query"]  # noqa: SLF001
    assert app_mod._served_tile_query("quote-ZZZZ", "") == ""  # noqa: SLF001


def test_the_team_search_is_the_trees_own_list(client):
    rows = client.get("/api/teams/search", params={"q": "bos"}).json()["teams"]
    names = {r["name"]: r["league"] for r in rows}
    assert names.get("Boston Celtics") == "NBA" and names.get("Boston Bruins") == "NHL"
    assert all(r["following"] is False for r in rows)
    assert client.get("/api/teams/search", params={"q": "zzzz"}).json()["teams"] == []


# --- the star: follow, and pressed again, unfollow ------------------------

def test_a_star_follows_and_pressed_again_unfollows(client):
    assert client.post("/api/follow", json={"topic": "Boston Celtics"}).json()["following"]
    found = client.get("/api/teams/search", params={"q": "celtics"}).json()["teams"]
    assert found[0]["following"] is True
    gone = client.post("/api/follow/remove", json={"topic": "boston celtics"}).json()
    assert gone["following"] is False and "Boston Celtics" not in gone["topics"]
    assert client.get("/api/teams/search", params={"q": "celtics"}).json()["teams"][0]["following"] is False


def test_a_guest_cannot_unfollow(tree, monkeypatch):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    guest = TestClient(appmod.app)
    assert guest.post("/api/follow/remove", json={"topic": "x"}).status_code in (401, 403)


def test_the_star_is_drawn_on_both_clients():
    assert "var LR_STAR" in HTML and "aria-pressed" in HTML
    assert "function setLiveFollow(name, on, symbol)" in HTML
    cards = _swift("Views/LiveCards.swift")
    assert "struct LiveStar: View" in cards and "LiveStar.star" in cards
    assert "struct LiveSearchSheet: View" in cards
    api = _swift("API.swift")
    for route in ('"api/v1/follow/remove"', '"api/v1/teams/search"', '"api/v1/markets/search"'):
        assert route in api, route
