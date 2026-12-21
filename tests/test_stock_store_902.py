"""The stock pages' lines and prices kept in MongoDB Atlas beside the
matchup pages' figures (§902).

The owner, 12.14: "The market data should be stored in mongoDB(atlas) with
the sports data, and should be able to show up already." A fake collection
stands in for Atlas; nothing here reaches a network."""
from __future__ import annotations

import asyncio

import pytest

import live_sources
import matchup_store
from tests.test_matchup_store_876 import _Collection

DAY = 86400
NOW = 1_797_000_000.0  # a Monday afternoon in December 2026


def _closes(days=120):
    return [[int(NOW - (days - i) * DAY), 100.0 + i] for i in range(days)]


@pytest.fixture()
def atlas(monkeypatch):
    monkeypatch.setattr(live_sources, "HISTORY", {})
    monkeypatch.setattr(live_sources, "QUOTES", {})
    collection = _Collection()
    monkeypatch.setattr(matchup_store, "THREADED", False)
    matchup_store.reset()
    matchup_store.use({"matchup": collection})
    yield collection
    matchup_store.reset()


def _redeploy(monkeypatch):
    monkeypatch.setattr(live_sources, "HISTORY", {})
    monkeypatch.setattr(live_sources, "QUOTES", {})
    matchup_store._SYMBOLS_ASKED.clear()  # noqa: SLF001


def test_a_sweep_keeps_the_lines_and_the_price(atlas):
    live_sources.remember_quote("BA", {"c": 153.82, "pc": 159.87, "dp": -3.78, "t": NOW},
                                True, NOW)
    live_sources.remember_history("BA", _closes(), NOW)
    live_sources.remember_intraday("BA", [[int(NOW - 600), 154.0], [int(NOW - 300), 153.9]], NOW)
    assert matchup_store.flush() >= 3
    kinds = {d["kind"] for d in atlas.docs.values()}
    assert kinds == {"quote", "stock"}
    stock = matchup_store.unpack(atlas.docs[matchup_store.doc_id("stock", "BA")]["body"])
    assert len(stock["closes"]) == 120 and len(stock["intraday"]) == 2


def test_a_redeploy_starts_with_its_charts(atlas, monkeypatch):
    """Read once, then a restart: the page has its price and every range
    back at once, and the day's closes are not asked of Tiingo again."""
    live_sources.remember_quote("META", {"c": 665.07, "pc": 687.34, "dp": -3.24, "t": NOW},
                                True, NOW)
    live_sources.remember_history("META", _closes(), NOW)
    matchup_store.flush()
    _redeploy(monkeypatch)
    # The store's read is current by the clock; this test's clock is NOW,
    # not the day it runs (it failed from 12.16.26, when NOW's quote expired).
    load_all = matchup_store.load_all
    monkeypatch.setattr(matchup_store, "load_all", lambda **kw: load_all(now=NOW, **kw))
    assert live_sources.chart_ranges("META") == {}
    assert live_sources.restore_market_from_store() == 2
    assert live_sources.swept_quote("META")["data"]["c"] == 665.07
    assert set(live_sources.chart_ranges("META")) == {"1M", "6M"}
    assert live_sources.history_read_today("META", NOW)


def test_memory_newer_than_atlas_wins(atlas, monkeypatch):
    live_sources.remember_quote("BA", {"c": 150.0, "t": NOW - 3600}, True, NOW - 3600)
    matchup_store.flush()
    _redeploy(monkeypatch)
    live_sources.remember_quote.__globals__["QUOTES"]["BA"] = {
        "data": {"c": 153.82, "t": NOW}, "is_open": True, "at": NOW}
    live_sources.restore_market_from_store()
    assert live_sources.swept_quote("BA")["data"]["c"] == 153.82


def test_a_page_memory_lacks_reads_that_company_once_a_minute(atlas, monkeypatch):
    live_sources.remember_history("BA", _closes(), NOW)
    matchup_store.flush()
    _redeploy(monkeypatch)
    assert live_sources.restore_symbol("BA") == 1
    assert len(live_sources.chart_closes("BA")) == 120
    before = atlas.finds
    assert live_sources.restore_symbol("BA") == 0  # asked within the minute
    assert atlas.finds == before


def test_the_endpoint_answers_from_atlas_after_a_restart(atlas, monkeypatch):
    from fastapi.testclient import TestClient

    import app as app_mod

    live_sources.remember_history("BA", _closes(), NOW)
    matchup_store.flush()
    _redeploy(monkeypatch)
    body = TestClient(app_mod.app).get("/api/live/stock?symbol=BA").json()
    assert body["why"] == "" and len(body["closes"]) >= 2 and "6M" in body["ranges"]


def test_the_store_off_keeps_to_memory(monkeypatch):
    matchup_store.reset()
    monkeypatch.setattr(live_sources, "HISTORY", {})
    assert not matchup_store.active(markets=True)
    live_sources.remember_history("BA", _closes(), NOW)
    assert matchup_store._QUEUE.qsize() == 0  # noqa: SLF001
    assert live_sources.restore_market_from_store() == 0


def test_markets_do_not_wait_on_the_matchup_pages(monkeypatch):
    import dataclasses

    monkeypatch.setattr(matchup_store, "settings",
                        dataclasses.replace(matchup_store.settings, matchup_stats=False))
    assert matchup_store.diagnose()[1].startswith("the matchup pages are off")
    assert "matchup pages" not in matchup_store.diagnose(markets=True)[1]


def test_sports_boot_read_takes_no_stock_rows(atlas):
    live_sources.remember_history("BA", _closes(), NOW)
    matchup_store.flush()
    assert matchup_store.load_all(now=NOW) == []
    assert len(matchup_store.load_all(now=NOW, kinds=matchup_store.MARKET_KINDS)) == 1
