"""§892: a stock page picks between the last day, week, month and six months
(the owner 12.14.26, "Build option 1" of six). The in-day line behind 1D and
1W is one IEX request per followed company, read inside the markets sweep
when the sweep's own price has moved past it; the daily closes reach six
months in the same one request as before; the page reads memory only and
offers only the ranges it has.
"""
import asyncio
import dataclasses
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import live_sources
import story_sources
import tiingo
from config import settings

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static/index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios/FAM/FAM"
NY = ZoneInfo("America/New_York")


def _set(monkeypatch, **values):
    monkeypatch.setattr(story_sources, "settings", dataclasses.replace(settings, **values))


def _ny(*args) -> int:
    return int(datetime(*args, tzinfo=NY).timestamp())


def _session(y, m, d, start_price=100.0, step=0.1):
    """A regular session's five-minute line, 9:30 to 4:00 New York time."""
    t0 = _ny(y, m, d, 9, 30)
    return [[t0 + 300 * i, round(start_price + step * i, 2)] for i in range(79)]


class _Sweep(story_sources.TiingoSignals):
    def __init__(self, followed):
        self._f = followed

    def followed(self):
        return self._f

    def chart_symbols(self):
        # §909 widened this to every card; these tests pin the reads alone.
        return list(self._f)


# ---- the requests ----------------------------------------------------------

def test_the_in_day_line_is_one_request_oldest_first(monkeypatch):
    asked = []

    async def fake_get(path, params, timeout=None):
        asked.append((path, params))
        return [{"date": "2026-12-11T20:55:00.000Z", "close": 687.0},
                {"date": "2026-12-11T14:30:00.000Z", "close": 668.05},
                {"date": "bad", "close": 1.0}, {"date": "2026-12-11T15:00:00Z", "close": None}]

    monkeypatch.setattr(tiingo, "get", fake_get)
    now = _ny(2026, 12, 13, 12, 0)
    line = asyncio.run(tiingo.intraday_prices("META", now))
    assert [p for _, p in line] == [668.05, 687.0]
    assert len(asked) == 1 and asked[0][0] == "/iex/meta/prices"
    assert asked[0][1]["resampleFreq"] == "5min"
    assert asked[0][1]["startDate"] == time.strftime("%Y-%m-%d", time.gmtime(now - 7 * 86400))


def test_the_daily_request_reaches_six_months(monkeypatch):
    asked = []

    async def fake_get(path, params, timeout=None):
        asked.append(params)
        return []

    monkeypatch.setattr(tiingo, "get", fake_get)
    now = time.time()
    asyncio.run(tiingo.daily_closes("META", now))
    assert tiingo.HISTORY_DAYS >= 182
    assert asked[0]["startDate"] == time.strftime("%Y-%m-%d", time.gmtime(now - tiingo.HISTORY_DAYS * 86400))


def test_the_sweep_asks_the_line_only_when_the_price_moved_past_it(monkeypatch):
    calls = []
    friday = _session(2026, 12, 11)

    async def fake_closes(symbol, now=None, timeout=None):
        calls.append(("daily", symbol))
        return [[1_765_000_000, 1.0], [1_765_086_400, 2.0]]

    async def fake_intraday(symbol, now=None, timeout=None):
        calls.append(("intraday", symbol))
        return friday

    monkeypatch.setattr(tiingo, "daily_closes", fake_closes)
    monkeypatch.setattr(tiingo, "intraday_prices", fake_intraday)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8)
    sweep = _Sweep({"META": "Meta"})
    now = _ny(2026, 12, 11, 16, 30)
    live_sources.remember_quote("META", {"c": 107.8, "pc": 99.0, "dp": 1.0,
                                         "t": _ny(2026, 12, 11, 16, 0)}, False)
    # First sweep: both lines, one request each.
    assert asyncio.run(sweep.read_history(5.0, now)) == 2
    assert calls == [("daily", "META"), ("intraday", "META")]
    # The close is five minutes past the last bar: nothing new to draw.
    assert asyncio.run(sweep.read_history(5.0, now + 7200)) == 0
    # Monday's price, an hour into the session: the line is asked again.
    live_sources.remember_quote("META", {"c": 109.0, "pc": 107.8, "dp": 1.1,
                                         "t": _ny(2026, 12, 14, 10, 30)}, True)
    assert asyncio.run(sweep.read_history(5.0, _ny(2026, 12, 14, 10, 35))) == 2
    assert calls[-1] == ("intraday", "META")


def test_an_empty_line_is_not_asked_again_that_day(monkeypatch):
    calls = []

    async def fake_intraday(symbol, now=None, timeout=None):
        calls.append(symbol)
        return []

    monkeypatch.setattr(tiingo, "intraday_prices", fake_intraday)
    monkeypatch.setattr(live_sources, "history_read_today", lambda symbol, now=None: True)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8)
    sweep = _Sweep({"META": "Meta"})
    now = _ny(2026, 12, 14, 7, 0)               # noon UTC
    assert asyncio.run(sweep.read_history(5.0, now)) == 1
    assert asyncio.run(sweep.read_history(5.0, now + 7200)) == 0
    assert asyncio.run(sweep.read_history(5.0, now + 86400)) == 1


def test_the_cap_counts_every_request_and_the_ration_ends_the_round(monkeypatch):
    async def fake(symbol, now=None, timeout=None):
        return [[1, 1.0], [2, 2.0]]

    monkeypatch.setattr(tiingo, "daily_closes", fake)
    monkeypatch.setattr(tiingo, "intraday_prices", fake)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=3)
    assert asyncio.run(_Sweep({"A": "", "B": "", "C": ""}).read_history(5.0)) == 3

    async def refused(symbol, now=None, timeout=None):
        raise tiingo.Rationed("spent")

    monkeypatch.setattr(live_sources, "HISTORY", {})
    monkeypatch.setattr(tiingo, "daily_closes", refused)
    assert asyncio.run(_Sweep({"A": ""}).read_history(5.0)) == 0
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=0)
    assert asyncio.run(_Sweep({"A": ""}).read_history(5.0)) == 0


def test_a_long_follow_list_shares_the_cap_oldest_line_first(monkeypatch):
    calls = []

    async def fake_intraday(symbol, now=None, timeout=None):
        calls.append(symbol)
        return _session(2026, 12, 14)

    monkeypatch.setattr(tiingo, "intraday_prices", fake_intraday)
    monkeypatch.setattr(live_sources, "history_read_today", lambda symbol, now=None: True)
    monkeypatch.setattr(live_sources, "intraday_due", lambda symbol, now=None: True)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=2)
    sweep = _Sweep({s: s for s in ("A", "B", "C", "D")})
    for _ in range(2):
        asyncio.run(sweep.read_history(5.0, _ny(2026, 12, 14, 12, 0)))
    # Two sweeps of two: every company once, not A and B twice.
    assert sorted(calls) == ["A", "B", "C", "D"]


def test_a_refused_line_is_asked_once_a_day(monkeypatch):
    calls = []

    async def broken(symbol, now=None, timeout=None):
        calls.append(symbol)
        raise RuntimeError("HTTP 403: not on this plan")

    monkeypatch.setattr(tiingo, "intraday_prices", broken)
    monkeypatch.setattr(live_sources, "history_read_today", lambda symbol, now=None: True)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8)
    sweep = _Sweep({"META": "Meta"})
    now = _ny(2026, 12, 14, 7, 0)
    assert asyncio.run(sweep.read_history(5.0, now)) == 1
    assert asyncio.run(sweep.read_history(5.0, now + 7200)) == 0
    assert calls == ["META"]


def test_six_months_waits_for_closes_past_the_month():
    t = _ny(2026, 12, 11, 19, 0)
    live_sources.remember_history("META", [[t - 86400 * k, 1.0 + k] for k in range(21, -1, -1)])
    assert list(live_sources.chart_ranges("META")) == ["1M"]


# ---- the ranges --------------------------------------------------------------

def _week():
    line = []
    for day in (7, 8, 9, 10, 11):
        line += _session(2026, 12, day, 100.0 + day, 0.01)
    return line


def test_the_four_ranges_end_at_the_shown_price():
    closes = [[int(datetime(2026, 6, 12).timestamp()) + 86400 * i, 50.0 + i] for i in range(183)]
    live_sources.remember_history("META", closes)
    live_sources.remember_intraday("META", _week())
    shown = {"data": {"c": 112.5, "pc": 110.0, "t": _ny(2026, 12, 11, 16, 0)}}
    r = live_sources.chart_ranges("META", shown)
    assert list(r) == ["1D", "1W", "1M", "6M"]
    for key in r:
        assert r[key]["points"][-1][1] == 112.5, key
    # The day: Friday's session alone, measured from the previous close.
    day = r["1D"]["points"]
    assert len(day) == 79 and r["1D"]["base"] == 110.0
    assert all(datetime.fromtimestamp(t, NY).day == 11 for t, _ in day)
    # The week: five sessions, half-hourly, each session's last bar kept.
    week = r["1W"]["points"]
    assert {datetime.fromtimestamp(t, NY).day for t, _ in week} == {7, 8, 9, 10, 11}
    assert len(week) == 5 * 14 and r["1W"]["base"] == week[0][1]
    # The month is the last 31 days of the six months.
    assert r["1M"]["points"][0][0] >= r["6M"]["points"][-1][0] - 32 * 86400
    assert len(r["6M"]["points"]) > 150


def test_a_line_from_another_session_is_not_offered():
    live_sources.remember_history("META", [[_ny(2026, 12, 9, 19, 0), 1.0], [_ny(2026, 12, 10, 19, 0), 2.0]])
    live_sources.remember_intraday("META", _week())
    monday = {"data": {"c": 120.0, "pc": 112.0, "t": _ny(2026, 12, 14, 11, 0)}}
    assert list(live_sources.chart_ranges("META", monday)) == ["1M"]
    assert list(live_sources.chart_ranges("NONE", monday)) == []


def test_the_page_sends_ranges_beside_the_old_month(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    now = time.time()
    live_sources.remember_quote("META", {"c": 80.0, "pc": 78.0, "dp": 2.56, "t": now - 60}, True)
    live_sources.remember_history("META", [[int(now) - k * 86400, 70.0 + k] for k in range(120, 1, -1)])
    page = TestClient(appmod.app).get("/api/v1/live/stock", params={"symbol": "META"}).json()
    # `closes` stays the month every installed client draws (rule:old-clients).
    assert page["closes"][0][0] >= now - 33 * 86400 and page["closes"][-1][1] == 80.0
    assert list(page["ranges"]) == ["1M", "6M"]
    assert page["ranges"]["6M"]["points"][0][1] == 190.0


# ---- the clients -------------------------------------------------------------

def test_the_web_page_offers_only_what_it_has_and_reads_a_moment():
    body = HTML[HTML.index("function stockRangesOf"):HTML.index("function drawStock")]
    assert 'STOCK_RANGES = ["1D", "1W", "1M", "6M"]' in HTML
    assert "points.length >= 2" in body            # a range without a line is no pill
    assert "tabs.length > 1" in body               # one range: no pills at all
    assert 'role="slider"' in body and "ArrowLeft" in body
    assert "America/New_York" in body
    assert "fetch(" not in body                    # dragging asks nothing


def test_the_iphone_draws_the_same_ranges():
    view = (IOS / "Views/StockView.swift").read_text(encoding="utf-8")
    api = (IOS / "API.swift").read_text(encoding="utf-8")
    assert 'static let rangeOrder = ["1D", "1W", "1M", "6M"]' in api
    assert "struct StockRange: Decodable" in api and "case symbol, quote, closes, ranges, why" in api
    assert "struct StockChart: View" in view and "DragGesture(minimumDistance: 0)" in view
    assert "accessibilityAdjustableAction" in view
    assert 'TimeZone(identifier: "America/New_York")' in view
    assert "StockLine" not in view
