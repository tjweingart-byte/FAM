"""§707: the watcher asks, as well as reads.

The owner, 11.30: "I don't think we are close to using our max GNEWS tokens
for each day, and we can definitely utilize GNEWS to fuel more of the
dailyfam stories, on top of that Perplexity, Parallel, and Tiingo news
should be used to fuel the headlines and directions for these stories."

Pinned here:

* GNews is asked about a followed subject and its headlines reach the judge;
* each service has its own daily ceiling, 0 never asks, and one subject is
  not asked about again inside its gap;
* Tiingo's news is for money, business and technology subjects, and a
  refused endpoint is not asked again that day;
* the web search is only for a subject nothing else found anything about,
  Perplexity and Parallel take turns, and an undated page is never new;
* a name that may not leave is asked of nobody;
* it runs with no news copy at all.
"""
import asyncio
import dataclasses
import os
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import gnews  # noqa: E402
import research  # noqa: E402
import tiingo  # noqa: E402
import trending_bank  # noqa: E402
import watch  # noqa: E402
from test_watch_706 import model, no, on, yes  # noqa: E402,F401


def iso(ago: float = 600.0) -> str:
    return datetime.fromtimestamp(time.time() - ago, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


FIRED = [("Cal fires head coach Tosh Lupoi after one season", "a.example"),
         ("Cal Football fires Tosh Lupoi, begins search", "b.example"),
         ("Tosh Lupoi out at Cal football after one year", "c.example")]


@pytest.fixture()
def asking(on, tmp_path, monkeypatch):
    """No news copy; GNews has a key; nothing else does."""
    settings = dataclasses.replace(
        config.settings, gdelt=False, gnews_key="k", tiingo_api_key="",
        watch_gnews_daily=50, watch_tiingo_daily=50, watch_search_daily=50)
    monkeypatch.setattr(config, "settings", settings)
    monkeypatch.setattr(gnews, "settings", settings)
    monkeypatch.setattr(research, "backend_available", lambda _r: False)
    trending_bank.reset(trending_bank.BankStore(str(tmp_path / "bank.db")))
    calls = []

    class Client:
        def __init__(self, spend=None, **_k):
            self._spend = spend

        async def search(self, words, since_iso="", limit=10):
            if not self._spend("search"):
                raise gnews.QuotaSpent("spent")
            calls.append(words)
            hits = FIRED if "Cal Football" in words else []
            return gnews.SearchResult(total=len(hits), articles=[
                gnews.Article(title=t, url=f"https://{h}/x", source=h,
                              published_date=iso()) for t, h in hits])

    monkeypatch.setattr(gnews, "Client", Client)
    yield calls
    trending_bank.reset()


def subject(label="Cal Football", sendable=True, followers=3):
    return {"label": label, "followers": followers, "sendable": sendable}


def run(subjects, now=None):
    return asyncio.run(watch.run_pass(subjects, now))


def test_gnews_is_asked_and_its_headlines_reach_the_judge(asking, monkeypatch):
    model(monkeypatch, verdicts=[yes()])
    report = run([subject()])
    assert asking == ['"Cal Football"']
    assert report["asked"][watch.GNEWS] == 1 and report["made"] == 1
    assert watch.events_for("Cal Football")[0].outlets >= 2
    assert watch.alive("Cal Football")
    assert watch.report()["asked_today"][watch.GNEWS] == {"used": 1, "of": 50}


def test_one_subject_is_not_asked_about_again_inside_its_gap(asking, monkeypatch):
    model(monkeypatch, verdicts=[yes()])
    now = time.time()
    run([subject()], now)
    run([subject()], now + 900)
    assert len(asking) == 1
    run([subject()], now + config.settings.watch_gnews_hours * 3600 + 60)
    assert len(asking) == 2


def test_a_ceiling_of_zero_never_asks_and_a_ceiling_holds(asking, monkeypatch):
    model(monkeypatch)
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, watch_gnews_daily=0))
    report = run([subject()])
    assert asking == [] and "nothing to read or ask" in report["detail"]

    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, watch_gnews_daily=2, watch_seconds=86400.0))
    many = [subject(f"Subject Number {n}") for n in "abcdefgh"]
    run(many)
    run(many, time.time() + 60)
    assert len(asking) == 2
    assert trending_bank.store().spent(watch.LEDGER[watch.GNEWS]) == 2
    # And the bank's own ledger line is untouched.
    assert trending_bank.store().spent(trending_bank.GNEWS) == 0


def test_a_name_that_may_not_leave_is_asked_of_nobody(asking, monkeypatch):
    calls = []
    model(monkeypatch, verdicts=[yes()], calls=calls)
    report = run([subject(sendable=False)])
    assert asking == [] and calls == [] and report["made"] == 0


def test_tiingo_news_is_for_money_subjects_and_a_refusal_ends_its_day(
        asking, monkeypatch):
    import live_sources

    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, tiingo_api_key="t", watch_gnews_daily=0))
    asked = []

    async def get(path, params, timeout=None):
        asked.append((path, params["tags"]))
        if params["tags"].startswith("stock"):
            raise live_sources.ProviderHTTPError(403, "api.tiingo.com/tiingo/news")
        return [{"title": "Nvidia shares fall as export rules tighten",
                 "url": "https://m.example/1", "publishedDate": iso()},
                {"title": "Nvidia warns on export rules",
                 "url": "https://n.example/2", "publishedDate": iso()}]

    monkeypatch.setattr(tiingo, "get", get)
    model(monkeypatch, spec={"kind": "organisation", "names": [], "people": [],
                             "exclude": []},
          verdicts=[yes(title="Nvidia warns on new export rules")])
    report = run([subject("Nvidia")])
    assert asked == [("/tiingo/news", "nvidia")] and report["made"] == 1
    # A team is not asked about there.
    model(monkeypatch, spec={"kind": "team", "names": [], "people": [],
                             "exclude": []})
    run([subject("Boston Celtics", followers=1)], time.time() + 1)
    assert [a[1] for a in asked] == ["nvidia"]
    model(monkeypatch, spec={"kind": "organisation", "names": [], "people": [],
                             "exclude": []})

    report = run([subject("Stock market")], time.time() + 5)
    assert report["asked"]["failed"] == 1
    asked.clear()
    watch.store().note_look("nvidia", watch.TIINGO, 0.0, 0)
    run([subject("Nvidia")], time.time() + 10)
    assert asked == [], "a refused endpoint was asked again the same day"


def test_the_web_search_is_the_last_resort_and_takes_turns(asking, monkeypatch):
    monkeypatch.setattr(research, "backend_available", lambda _r: True)
    used = []

    def backend(name):
        def call(query, num_results, recency_days=0, **_k):
            used.append((name, query, recency_days))
            day = iso()[:10]
            return ([SimpleNamespace(title="Zorblat Quarterly names a new editor",
                                     url="https://p.example/1", published_date=day,
                                     highlights=[]),
                     SimpleNamespace(title="New editor at Zorblat Quarterly",
                                     url="https://q.example/2", published_date=day,
                                     highlights=[]),
                     SimpleNamespace(title="Zorblat Quarterly: a history",
                                     url="https://r.example/3", published_date="",
                                     highlights=[])], 0.005)
        return call

    monkeypatch.setattr(research, "_search_perplexity", backend("perplexity"))
    monkeypatch.setattr(research, "_search_parallel", backend("parallel"))
    model(monkeypatch, verdicts=[
        yes(1), yes(2, title="Zorblat Quarterly names a new editor")])
    now = time.time()
    report = run([subject(), subject("Zorblat Quarterly", followers=1)], now)
    # GNews found Cal's story, so only the other subject is searched for.
    assert [u[1] for u in used] == ["Zorblat Quarterly news"]
    assert used[0][2] == 1 and report["asked"][watch.SEARCH] == 1
    event = watch.events_for("Zorblat Quarterly")
    assert event and event[0].outlets == 2, "the undated page counted as news"

    used.clear()
    later = now + config.settings.watch_search_hours * 3600 + 60
    run([subject("Another Quiet Thing", followers=1)], later)
    run([subject("A Third Quiet Thing", followers=1)], later + 1)
    assert {u[0] for u in used} == {"perplexity", "parallel"}


def test_a_failed_look_is_counted_said_and_never_raised(asking, monkeypatch):
    class Broken:
        def __init__(self, **_k):
            pass

        async def search(self, *a, **k):
            raise gnews.GNewsError("GNews search timed out after 10s")

    monkeypatch.setattr(gnews, "Client", Broken)
    model(monkeypatch)
    report = run([subject()])
    assert report["asked"]["failed"] == 1 and report["made"] == 0
    assert "timed out" in watch.report()["ask_errors"][watch.GNEWS]


def test_settings_and_the_example_agree():
    text = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), ".env.example")).read()
    s = config.Settings()
    for name in ("WATCH_GNEWS_DAILY", "WATCH_GNEWS_HOURS", "WATCH_TIINGO_DAILY",
                 "WATCH_TIINGO_HOURS", "WATCH_SEARCH_DAILY", "WATCH_SEARCH_HOURS"):
        value = getattr(s, name.lower())
        assert f"{name}={value}" in text, name
