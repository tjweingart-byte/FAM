"""Trending's GNews comes first (PROBLEMS.md §848).

The owner, 12.10: "We need to limit GNews use for anything outside of
trending, there should be enough for trending everyday." The watcher's
requests used to be counted beside Trending's, each under its own ceiling,
and the two ceilings together were larger than the plan. Now there is one
day's allowance: Trending's reserve is set aside, and everything else
spends only what is left.
"""
from __future__ import annotations

import dataclasses
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import gnews  # noqa: E402
import trending_bank  # noqa: E402
import watch  # noqa: E402


@pytest.fixture()
def day(tmp_path, monkeypatch):
    def make(**over):
        settings = dataclasses.replace(
            config.settings, **{"gnews_daily_requests": 100,
                                "gnews_trending_reserve": 60,
                                "watch_gnews_daily": 600, **over})
        for mod in (config, gnews, trending_bank):
            monkeypatch.setattr(mod, "settings", settings)
        trending_bank.reset(trending_bank.BankStore(str(tmp_path / "bank.db")))
        return trending_bank.store()
    yield make
    trending_bank.reset(None)


def test_the_watcher_cannot_spend_into_trendings_reserve(day):
    day()
    assert trending_bank.gnews_room_outside() == 40
    assert watch._ceiling(watch.GNEWS) == 40  # not its own 600
    spent = sum(1 for _ in range(200) if watch._spend(watch.GNEWS))
    assert spent == 40
    # And Trending still has every request of its reserve.
    assert trending_bank.gnews_trending_limit() == 60
    got = sum(1 for _ in range(200)
              if trending_bank.store().spend(trending_bank.GNEWS,
                                             trending_bank.gnews_trending_limit()))
    assert got == 60


def test_the_watchers_own_ceiling_still_holds_when_it_is_lower(day):
    day(gnews_daily_requests=950, watch_gnews_daily=25)
    assert watch._ceiling(watch.GNEWS) == 25
    assert sum(1 for _ in range(100) if watch._spend(watch.GNEWS)) == 25


def test_trending_may_use_what_nobody_else_did(day):
    bank = day()
    for _ in range(10):
        assert watch._spend(watch.GNEWS)
    # 100 a day, 10 gone outside: Trending may go to 90, past its reserve.
    assert trending_bank.gnews_trending_limit() == 90
    for _ in range(75):
        assert bank.spend(trending_bank.GNEWS, trending_bank.gnews_trending_limit())
    # Trending has now taken 75, more than its reserve: the others' room
    # shrinks to what is really left, and they are the ones refused.
    assert trending_bank.gnews_room_outside() == 25
    assert sum(1 for _ in range(100) if watch._spend(watch.GNEWS)) == 15
    assert not watch._spend(watch.GNEWS)
    assert trending_bank.gnews_outside_spent() + bank.spent(trending_bank.GNEWS) == 100


def test_a_reserve_larger_than_the_day_leaves_the_watcher_nothing(day):
    day(gnews_daily_requests=50, gnews_trending_reserve=80)
    assert trending_bank.gnews_room_outside() == 0
    assert not watch._spend(watch.GNEWS)
    assert trending_bank.gnews_trending_limit() == 50


def test_health_says_who_spent_what(day):
    day()
    watch._spend(watch.GNEWS)
    assert watch._asked_today(None)[watch.GNEWS] == {"used": 1, "of": 40}
    report = trending_bank.report()["gnews"]
    assert report["reserved_for_trending"] == 60
    assert report["outside_trending_today"] == 1
    assert report["outside_trending_may_spend"] == 40


def test_every_other_asker_is_counted_inside_the_allowance():
    # A guard whose subject is enumerated by hand is decorative: the
    # watcher's ledger line must be the one Trending subtracts.
    assert watch.LEDGER[watch.GNEWS] in trending_bank.GNEWS_OUTSIDE


def test_a_refused_watcher_names_its_own_ceiling(day):
    import asyncio

    day(gnews_daily_requests=50, gnews_trending_reserve=80, gnews_key="k")
    client = gnews.Client(spend=lambda _e: watch._spend(watch.GNEWS),
                          ceiling="the watcher's share of GNews today is spent")
    with pytest.raises(gnews.QuotaSpent, match="watcher's share"):
        asyncio.run(client.search("anything"))


def test_the_setting_is_documented_where_it_is_copied():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    text = open(os.path.join(here, ".env.example"), encoding="utf-8").read()
    assert "GNEWS_TRENDING_RESERVE=80" in text
    assert config.Settings().gnews_trending_reserve == 80


def test_no_ceiling_is_nothing_to_share(day):
    """`GNEWS_DAILY_REQUESTS=0` is "no ceiling" (as `spend` reads it): the
    watcher keeps its own, rather than being left none."""
    day(gnews_daily_requests=0)
    assert trending_bank.gnews_room_outside() > 600
    assert trending_bank.gnews_trending_limit() == 0
