"""§887: a price card grows into its stock page (the owner 12.13.26, "Build
option 2"). The day's figures ride the sweep's one IEX request; a month of
daily closes is read inside the markets sweep, once a day per followed
company and capped; the page reads memory only; nothing is made before its
one button is pressed.
"""
import asyncio
import dataclasses
import re
import time
from pathlib import Path

import pytest

import live_sources
import story_sources
import tiingo
from config import settings


def _set(monkeypatch, **values):
    monkeypatch.setattr(story_sources, "settings", dataclasses.replace(settings, **values))

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static/index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios/FAM/FAM"


def _func(src, start, span=2400):
    at = src.index(start)
    return src[at:at + span]


# ---- the server ------------------------------------------------------------

def test_the_day_figures_come_from_the_same_row():
    row = {"ticker": "MRVL", "last": 80.0, "prevClose": 78.0, "open": 78.5,
           "high": 81.25, "low": 77.9, "volume": 12_345_678,
           "lastSaleTimestamp": "2026-12-11T20:59:00+00:00"}
    q = tiingo.to_quote(row)
    assert (q["o"], q["h"], q["l"], q["v"]) == (78.5, 81.25, 77.9, 12_345_678)
    # A row without them is the old shape, unchanged.
    assert set(tiingo.to_quote({"last": 5.0, "prevClose": 4.0})) == {"c", "pc", "dp"}


def test_daily_closes_are_one_request_oldest_first(monkeypatch):
    asked = []

    async def fake_get(path, params, timeout=None):
        asked.append((path, params))
        return [{"date": "2026-12-11T00:00:00.000Z", "close": 80.0},
                {"date": "2026-12-10T00:00:00.000Z", "close": 79.0},
                {"date": "bad", "close": 1.0}, {"date": "2026-12-09T00:00:00Z", "close": None}]

    monkeypatch.setattr(tiingo, "get", fake_get)
    now = time.mktime((2026, 12, 13, 12, 0, 0, 0, 0, 0))
    closes = asyncio.run(tiingo.daily_closes("MRVL", now))
    assert [c for _, c in closes] == [79.0, 80.0]
    assert len(asked) == 1 and asked[0][0] == "/tiingo/daily/mrvl/prices"
    assert asked[0][1]["resampleFreq"] == "daily"


class _Sweep(story_sources.TiingoSignals):
    def __init__(self, followed):
        self._f = followed

    def followed(self):
        return self._f

    def chart_symbols(self):
        # §909 widened this to every card; these tests pin the reads alone.
        return list(self._f)


def test_the_sweep_reads_each_followed_company_once_a_day_and_capped(monkeypatch):
    calls = []

    async def fake_closes(symbol, now=None, timeout=None):
        calls.append(symbol)
        return [[1_765_000_000, 1.0], [1_765_086_400, 2.0]]

    monkeypatch.setattr(tiingo, "daily_closes", fake_closes)
    # The daily closes alone: §892's in-day line has its own tests.
    monkeypatch.setattr(live_sources, "intraday_due", lambda symbol, now=None: False)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=2)
    sweep = _Sweep({"AAA": "A", "BBB": "B", "CCC": "C"})
    now = time.time()
    assert asyncio.run(sweep.read_history(5.0, now)) == 2
    assert calls == ["AAA", "BBB"]
    # The next sweep the same day reads only what is left.
    assert asyncio.run(sweep.read_history(5.0, now)) == 1
    assert calls[-1] == "CCC"
    assert asyncio.run(sweep.read_history(5.0, now)) == 0
    # Tomorrow, again.
    assert asyncio.run(sweep.read_history(5.0, now + 86400)) == 2


def test_the_ration_ends_the_round_and_zero_reads_none(monkeypatch):
    async def refused(symbol, now=None, timeout=None):
        raise tiingo.Rationed("spent")

    monkeypatch.setattr(tiingo, "daily_closes", refused)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8)
    assert asyncio.run(_Sweep({"AAA": "A"}).read_history(5.0)) == 0
    assert not live_sources.HISTORY
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=0)
    assert asyncio.run(_Sweep({"AAA": "A"}).read_history(5.0)) == 0


def test_staging_reads_no_closes():
    import spend_guard

    assert spend_guard.FORCED["STOCK_HISTORY_PER_SWEEP"] == "0"
    example = (ROOT / ".env.example").read_text()
    assert "STOCK_HISTORY_PER_SWEEP=8" in example


def test_the_chart_ends_at_the_shown_price():
    day = 86400
    t0 = 1_765_411_200  # a midnight UTC
    live_sources.remember_history("MRVL", [[t0 - day, 78.0], [t0, 79.0]])
    held = {"data": {"c": 80.0, "t": t0 + day + 3600}}
    assert live_sources.chart_closes("MRVL", held)[-1] == [t0 + day + 3600, 80.0]
    # The same day as the last close: the close is replaced, not doubled.
    same = {"data": {"c": 79.5, "t": t0 + 3600}}
    line = live_sources.chart_closes("MRVL", same)
    assert len(line) == 2 and line[-1] == [t0 + 3600, 79.5]


def test_the_page_reads_memory_only(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    src = (ROOT / "app.py").read_text()
    body = src[src.index('@app.get("/api/live/stock")'):]
    body = body[:body.index("\n#: The most rows")]
    assert "tiingo." not in body
    # The one wait is Atlas's kept copy, never a provider (§902).
    assert body.count("await") == 1 and "restore_symbol" in body

    client = TestClient(appmod.app)
    empty = client.get("/api/v1/live/stock", params={"symbol": "ZZZZ"}).json()
    assert empty["quote"] is None and empty["closes"] == []
    assert client.get("/api/live/stock", params={"symbol": "no way"}).status_code == 400

    now = time.time()
    live_sources.remember_quote("MRVL", {"c": 80.0, "pc": 78.0, "dp": 2.564, "t": now - 60,
                                         "o": 78.5, "h": 81.25, "l": 77.9, "v": 1.2e7}, True)
    live_sources.remember_history("MRVL", [[int(now) - 3 * 86400, 76.0], [int(now) - 2 * 86400, 77.0]])
    page = client.get("/api/v1/live/stock", params={"symbol": "mrvl"}).json()
    q = page["quote"]
    assert (q["price"], q["high"], q["low"], q["open_price"], q["prev_close"]) == (80.0, 81.25, 77.9, 78.5, 78.0)
    assert q["volume"] == 12_000_000 and q["open"] is True
    assert page["closes"][-1][1] == 80.0 and len(page["closes"]) == 3
    assert page["why"] == "" and page["credit"] == "Market data powered by Tiingo."


def test_the_iphone_decodes_what_the_page_sends():
    api = (IOS / "API.swift").read_text(encoding="utf-8")
    block = api[api.index("struct StockPage: Decodable"):api.index("struct MatchupPage: Decodable")]
    keys = set(re.findall(r"case ([a-zA-Z, ]+)\n", block)[0].replace(" ", "").split(","))
    snake = {re.sub(r"(?<!^)([A-Z])", r"_\1", k).lower() for k in keys}
    assert snake == {"price", "change", "open_price", "high", "low", "prev_close", "volume",
                     "open", "as_of", "closed_at"}
    assert 'get("api/v1/live/stock"' in api


# ---- the pages -------------------------------------------------------------

def test_a_price_card_opens_its_page_on_the_web():
    ask = _func(HTML, "function askLiveCard(", 600)
    assert "if(t.symbol){ openStock(topicId); return; }" in ask
    assert 'id="screen-stock"' in HTML
    opened = _func(HTML, "function openStock(", 800)
    assert 'navigate("stock")' in opened and "/api/live/stock?symbol=" in opened
    draw = _func(HTML, "function drawStock(", 5000)
    # One button, nothing made before it; the credit, as every market page.
    assert draw.count("startBankTopic(") == 1
    assert '"Hear what moved " + (t.name || t.symbol)' in draw
    assert "Market data powered by Tiingo." in draw
    # No promise of a chart that will not come.
    assert 'd.why === "off"' in draw


def test_a_price_card_opens_its_page_on_the_iphone():
    cards = (IOS / "Views/LiveCards.swift").read_text(encoding="utf-8")
    assert "StockView(quote: quote, play: play)" in cards
    assert "quote: item.body) })" in cards
    view = (IOS / "Views/StockView.swift").read_text(encoding="utf-8")
    assert view.count("play(quote.tile)") == 1
    assert "Hear what moved" in view and "Market data powered by Tiingo." in view
    assert 'page.why == "off"' in view
