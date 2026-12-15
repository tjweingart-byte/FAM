"""§911: every stock page a card can open gets its chart. §887 and §892
read lines only for followed companies, eight a two-hour sweep, so Netflix
and Tesla - on the watchlist, followed by nobody - showed a price and "The
chart arrives with the next markets read" for good. Now every company a card
can show is read, a paid plan lifts the cap, and a fifteen-minute job reads
what is due, whoever is looking and never because of a page.
"""
import asyncio
import dataclasses
from pathlib import Path

import live_sources
import story_sources
import tiingo
from config import settings

ROOT = Path(__file__).resolve().parent.parent


def _set(monkeypatch, **values):
    monkeypatch.setattr(story_sources, "settings", dataclasses.replace(settings, **values))
    monkeypatch.setattr(tiingo, "settings", dataclasses.replace(settings, **values))


def _fakes(monkeypatch):
    asked = []

    async def closes(symbol, now=None, timeout=None):
        asked.append(("daily", symbol))
        return [[1797000000, 10.0], [1797086400, 11.0]]

    async def intraday(symbol, now=None, timeout=None):
        asked.append(("intraday", symbol))
        return []

    monkeypatch.setattr(tiingo, "daily_closes", closes)
    monkeypatch.setattr(tiingo, "intraday_prices", intraday)
    monkeypatch.setattr(live_sources, "HISTORY", {})
    monkeypatch.setattr(live_sources, "QUOTES", {})
    monkeypatch.setattr(live_sources, "_keep_market", lambda *a, **k: None)
    return asked


class _Nobody(story_sources.TiingoSignals):
    def followed(self):
        return {}


def test_every_card_is_charted_not_only_the_followed(monkeypatch):
    asked = _fakes(monkeypatch)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8,
         tiingo_plan="redistribution", markets_watchlist="")
    live_sources.QUOTES["MRVL"] = {"data": {"c": 80.0, "t": 1797086400}}
    symbols = _Nobody().chart_symbols()
    assert {"NFLX", "TSLA", "META"} <= set(symbols) and "MRVL" in symbols
    asyncio.run(_Nobody().read_history(5.0))
    daily = {s for kind, s in asked if kind == "daily"}
    assert {"NFLX", "TSLA", "MRVL"} <= daily
    assert daily == set(symbols)


def test_a_paid_plan_reads_everything_due_the_free_plan_keeps_its_cap(monkeypatch):
    asked = _fakes(monkeypatch)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8,
         tiingo_plan="free", markets_watchlist="")
    assert story_sources.stock_history_cap(40) == 8
    assert asyncio.run(_Nobody().read_history(5.0)) == 8
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8,
         tiingo_plan="power", markets_watchlist="")
    assert story_sources.stock_history_cap(40) == 40
    asked.clear()
    asyncio.run(_Nobody().read_history(5.0))
    # The free round's eight were read today; the rest are read now.
    assert len([a for a in asked if a[0] == "daily"]) == len(_Nobody().chart_symbols()) - 8


def test_zero_still_reads_nothing_on_any_plan(monkeypatch):
    asked = _fakes(monkeypatch)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=0, tiingo_plan="power")
    assert story_sources.stock_history_cap(40) == 0
    assert asyncio.run(_Nobody().read_history(5.0)) == 0 and not asked


def test_a_second_round_the_same_day_asks_nobody(monkeypatch):
    asked = _fakes(monkeypatch)
    _set(monkeypatch, tiingo_api_key="k", stock_history_per_sweep=8,
         tiingo_plan="power", markets_watchlist="")
    asyncio.run(_Nobody().read_history(5.0))
    asked.clear()
    assert asyncio.run(_Nobody().read_history(5.0)) == 0 and not asked


def test_the_chart_job_runs_on_its_clock_and_never_raises(monkeypatch):
    rounds = []

    class _Src(_Nobody):
        def active(self):
            return ""

        async def read_history(self, timeout, now=None):
            rounds.append(timeout)
            if len(rounds) == 1:
                raise RuntimeError("down")
            raise asyncio.CancelledError

    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(story_sources.asyncio, "sleep", fake_sleep)
    _set(monkeypatch, stock_charts_seconds=900)
    try:
        asyncio.run(story_sources.fill_charts_forever(_Src()))
    except asyncio.CancelledError:
        pass
    assert len(rounds) == 2 and slept == [30.0, 900.0]


def test_the_job_is_started_on_the_listeners_process_and_staging_reads_nothing():
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "fill_charts_forever()" in app_src
    assert 'runs_here("stock_charts") and worker_role.serves_listeners()' in app_src
    import spend_guard

    assert spend_guard.FORCED["STOCK_HISTORY_PER_SWEEP"] == "0"
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "STOCK_CHARTS_SECONDS=900" in example
    assert settings.stock_charts_seconds == 900
