"""§709: Tiingo has prices, not news - so a followed company's ticker joins
the markets sweep.

The owner, 11.30: "Tiingo should be able to support market episodes though."

Pinned here:

* a followed organisation is looked up once in Tiingo's own listing search,
  and only a row that is named for it is taken - never the first result;
* a team or a town is never searched for as a stock;
* its ticker is priced with the watchlist in the same one request, and a
  move is a market story that says the name the listener follows;
* that story leads the follower's Made for you;
* nothing is added with the watcher off, the ceiling at 0, or markets not
  on Tiingo.
"""
import asyncio
import dataclasses
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import live_sources  # noqa: E402
import stories  # noqa: E402
import story_sources  # noqa: E402
import tiingo  # noqa: E402
import topics as T  # noqa: E402
import watch  # noqa: E402
from test_watch_706 import model, on  # noqa: E402,F401

ROWS = {
    "Palantir": [{"ticker": "PLTX", "name": "Some Leveraged Palantir Fund",
                  "assetType": "ETF", "countryCode": "US", "isActive": True},
                 {"ticker": "PLTR", "name": "Palantir Technologies Inc",
                  "assetType": "Stock", "countryCode": "US", "isActive": True}],
    "Zorblat Quarterly": [{"ticker": "ZZZ", "name": "Sleep Number Corp",
                           "assetType": "Stock", "countryCode": "US"}],
}


@pytest.fixture()
def markets(on, monkeypatch):
    settings = dataclasses.replace(config.settings, tiingo_api_key="t",
                                   gdelt=True, watch_gnews_daily=0,
                                   watch_search_daily=0)
    monkeypatch.setattr(config, "settings", settings)
    monkeypatch.setattr(story_sources, "settings", settings)
    monkeypatch.setattr(live_sources, "configured",
                        lambda: {"markets": "tiingo"})
    asked = []

    async def search(self, query):
        asked.append(query)
        return ROWS.get(query, [])

    monkeypatch.setattr(tiingo.TiingoSource, "_search", search)
    return asked


def run(subjects, kind="organisation", monkeypatch=None, now=None):
    model(monkeypatch, spec={"kind": kind, "names": [], "people": [],
                             "exclude": []})
    return asyncio.run(watch.run_pass(subjects, now))


def subject(label, followers=2):
    return {"label": label, "followers": followers, "sendable": True}


def test_a_followed_company_is_looked_up_once_by_its_own_name(markets, monkeypatch):
    report = run([subject("Palantir")], monkeypatch=monkeypatch)
    assert markets == ["Palantir"] and report["listings_asked"] == 1
    # The stock named for it, not the fund that came back first.
    assert watch.listings() == {"PLTR": "Palantir"}
    run([subject("Palantir")], monkeypatch=monkeypatch, now=time.time() + 900)
    assert markets == ["Palantir"]


def test_a_row_not_named_for_the_subject_is_never_taken(markets, monkeypatch):
    run([subject("Zorblat Quarterly")], monkeypatch=monkeypatch)
    assert markets == ["Zorblat Quarterly"] and watch.listings() == {}
    # Believed for a week, then asked again.
    run([subject("Zorblat Quarterly")], monkeypatch=monkeypatch,
        now=time.time() + 3600)
    assert len(markets) == 1
    run([subject("Zorblat Quarterly")], monkeypatch=monkeypatch,
        now=time.time() + watch.LISTING_RETRY_SECONDS + 60)
    assert len(markets) == 2


def test_a_team_is_never_searched_for_as_a_stock(markets, monkeypatch):
    run([subject("Boston Celtics")], kind="team", monkeypatch=monkeypatch)
    assert markets == [] and watch.listings() == {}


def test_its_move_is_a_market_story_that_names_what_they_follow(
        markets, monkeypatch, tmp_path):
    run([subject("Palantir")], monkeypatch=monkeypatch)
    source = story_sources.TiingoSignals()
    priced = []

    async def quotes(symbols, timeout):
        priced.append(list(symbols))
        return ([(s, {"c": 100.0, "dp": 7.5 if s == "PLTR" else 0.1,
                      "pc": 93.0, "t": time.time()}) for s in symbols], True)

    monkeypatch.setattr(source, "quotes", quotes)
    monkeypatch.setattr(story_sources, "_keep_prices", lambda *a, **k: None)
    signals = asyncio.run(source.collect(8))
    # One request, the fixed dozen and the followed one together.
    assert len(priced) == 1 and "PLTR" in priced[0] and "AAPL" in priced[0]
    assert [s.subject for s in signals] == ["Palantir"]
    assert "up about 7.5 percent" in signals[0].observation

    # And on the rail of somebody who follows it, it leads.
    monkeypatch.setattr(T, "world_inventory", lambda *a, **k: ([], []))
    stories.seed([stories.template(signals[0])])
    log = T.EventStore(str(tmp_path / "events.db"))
    feed = T.build_feed(log, "me", has_account=True, country="US",
                        interests=["Palantir"])
    made = next(s for s in feed["sections"] if s["key"] == "from_history")
    assert made["topics"][0]["title"] == "Palantir"
    assert made["topics"][0]["why"] == "Palantir"


def test_nothing_is_added_when_it_should_not_be(markets, monkeypatch):
    run([subject("Palantir")], monkeypatch=monkeypatch)
    assert story_sources.TiingoSignals().followed() == {"PLTR": "Palantir"}
    for change in ({"watch_listings": 0}, {"watch": False}):
        monkeypatch.setattr(config, "settings",
                            dataclasses.replace(config.settings, **change))
        assert watch.listings() == {}
        assert story_sources.TiingoSignals().watchlist() == list(story_sources.WATCHLIST)


def test_markets_elsewhere_ask_tiingo_nothing(markets, monkeypatch):
    monkeypatch.setattr(live_sources, "configured", lambda: {"markets": ""})
    report = run([subject("Palantir")], monkeypatch=monkeypatch)
    assert markets == [] and report["listings_asked"] == 0


def test_looking_up_tickers_alone_is_not_watching_the_news(markets, monkeypatch):
    """No copy and no news service: the listing is still found, and no
    playlist topic is called quiet on the strength of it."""
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, gdelt=False))
    run([subject("Palantir")], monkeypatch=monkeypatch)
    assert watch.listings() == {"PLTR": "Palantir"}
    assert not watch.alive("Palantir")
    assert watch.for_names(["Palantir"]) is None
