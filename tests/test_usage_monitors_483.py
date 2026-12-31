"""Keith's usage monitors, piece 2a: the common part (§483).

keith.md "always" 6: watch each service's usage against its limits and warn
at 80%, urgently at 95% or when a limit will run out before it resets.
Pinned: a budget only when the owner sets one (no share of nothing), the
levels, a failed read said and never a zero, and the hourly task only while
Keith is on. RunPod's own monitor was taken out with RunPod (§1035): nothing
asks it, and the notice it left open closes.
"""
from __future__ import annotations

import asyncio
import dataclasses
import datetime
import json

import pytest

import provider_usage
import usage_monitors as UM
from agents import netenyahu, tasks
from config import settings

NOV_10 = datetime.datetime(2026, 11, 10, 15, 0, tzinfo=datetime.timezone.utc)


def use(monkeypatch, **changes):
    monkeypatch.setattr(UM, "settings", dataclasses.replace(UM.settings, **changes))


def by_name(got):
    return {f["name"]: f for f in got["figures"]}


def spend(value, now=NOV_10, limit=300.0):
    return UM.figure("spend this month", value, "USD", "month", limit=limit, now=now)


def fake(monkeypatch, *values):
    """One monitor, `render`, that answers each of `values` in turn."""
    left = list(values)

    async def answer(now, client):
        return UM.reading("render", [UM.figure("spend today", left.pop(0), "USD", "day")],
                          at=now.timestamp())

    monkeypatch.setattr(UM, "MONITORS", {"render": answer})


def test_without_a_budget_the_spend_is_shown_and_measured_against_nothing():
    month = spend(500.0, limit=None)
    assert month["value"] == 500.0 and month["limit"] is None and month["share"] is None
    assert month["level"] == "ok" and UM.reading("r2", [month])["level"] == "ok"


def test_a_budget_gives_a_share_a_projection_and_a_level(monkeypatch):
    use(monkeypatch, it_budgets="r2=300, anthropic=200")
    assert UM.budgets() == {"r2": 300.0, "anthropic": 200.0}
    # 9.625 days into November, $80 spent: 27%, on pace for ~$249.
    month = spend(80.0)
    assert month["share"] == round(80 / 300, 4) and month["level"] == "ok"
    assert month["projected"] == pytest.approx(80 / 9.625 * 30, abs=0.01)
    # $245 on the 28th: 82%, on pace for $266 - a warning. (The same $245 on
    # the 10th is on pace to pass the budget, so it is urgent.)
    late = datetime.datetime(2026, 11, 28, 15, 0, tzinfo=datetime.timezone.utc)
    warned = spend(245.0, late)
    assert warned["projected"] < 300 and warned["level"] == "warn"
    assert spend(245.0)["level"] == "urgent"
    # $290: 97% - urgent, and so is its reading.
    assert UM.reading("r2", [warned, spend(290.0, late)])["level"] == "urgent"


def test_a_pace_that_passes_the_budget_is_urgent_before_it_does():
    # $150 by the 10th: half the budget, but $468 by the month's end.
    month = spend(150.0)
    assert month["share"] == 0.5 and month["projected"] > 300
    assert month["level"] == "urgent"


def test_the_first_days_are_not_projected():
    early = datetime.datetime(2026, 11, 1, 9, 0, tzinfo=datetime.timezone.utc)
    month = spend(40.0, early)
    assert month["projected"] is None and month["level"] == "ok"


@pytest.mark.parametrize("budget", ["r2", "r2=", "r2=abc", "r2=-5", "=300"])
def test_a_budget_that_does_not_read_is_ignored_not_guessed(monkeypatch, budget):
    use(monkeypatch, it_budgets=budget)
    assert UM.budgets() == {}


def test_a_figure_not_known_yet_is_unknown_not_zero():
    """The review (§487): no row for today read as $0.00."""
    today = UM.figure("spend today", None, "USD", "day", limit=10.0)
    assert today["value"] is None and today["share"] is None and today["level"] == "ok"


def test_a_poll_keeps_each_reading_and_the_report_reads_the_latest(tmp_path, monkeypatch):
    fake(monkeypatch, 2.0, 3.0)
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "u.db")))
    assert UM.report()["services"] == [{"service": "render", "never_read": True}]
    asyncio.run(UM.poll(NOV_10))
    asyncio.run(UM.poll(NOV_10 + datetime.timedelta(hours=1)))
    report = UM.report(NOV_10.timestamp() + 7200)
    assert report["readings"] == 2
    assert by_name(report["services"][0])["spend today"]["value"] == 3.0
    assert UM.health()["last"]["render"]["ok"] is True


def test_runpod_is_gone_and_the_notice_it_left_closes(tmp_path, monkeypatch):
    """§1035: "Keith cannot read runpod's usage" stayed open on /admin after
    the owner deleted RunPod. Its last reading, still stored, opens nothing."""
    import incidents as INC

    assert "runpod" not in UM.MONITORS
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "u.db")))
    INC.reset(INC.IncidentStore(str(tmp_path / "e.db")))
    try:
        at = NOV_10.timestamp()
        bad = UM.reading("runpod", [], ok=False, why="HTTP 401 from RunPod's billing", at=at)
        provider_usage.store().add_reading("runpod", "ok", json.dumps(bad), at)
        INC.store().seen(INC.finding("usage:runpod:unread", "usage", "notice",
                                     "Keith cannot read runpod's usage"), at)
        assert "runpod" not in json.dumps(UM.report(at + 60))
        assert "usage:runpod:unread" in INC.watch(at + 60)["closed"]
        assert INC.store().open_incidents() == []
    finally:
        INC.reset()


def test_a_monitor_that_raises_is_a_reading_not_a_stopped_poll(monkeypatch, tmp_path):
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "u.db")))

    async def broken(now, client):
        raise RuntimeError("surprise")

    monkeypatch.setattr(UM, "MONITORS", {"render": broken})
    got = asyncio.run(UM.poll(NOV_10))
    assert got[0]["ok"] is False and "RuntimeError" in got[0]["why"]


def test_keith_reads_hourly_only_while_he_is_on(monkeypatch):
    handlers = {("it", "usage"): lambda _t: None}
    at = datetime.datetime(2026, 11, 10, 14, 20, tzinfo=datetime.timezone.utc)
    monkeypatch.setattr(netenyahu, "settings", dataclasses.replace(settings, it_agent=False))
    assert netenyahu.schedule(at, handlers) == 0
    monkeypatch.setattr(netenyahu, "settings", dataclasses.replace(settings, it_agent=True))
    assert netenyahu.schedule(at, handlers) == 1
    assert netenyahu.schedule(at.replace(minute=50), handlers) == 0   # same hour
    assert netenyahu.schedule(at.replace(hour=15), handlers) == 1     # the next
    assert sorted(tasks.store().due(10)) == ["it:usage:2026-11-10T14",
                                             "it:usage:2026-11-10T15"]
    assert netenyahu.schedule(at.replace(hour=16), {}) == 0           # no handler


def test_the_handler_does_nothing_unless_keith_may_run(monkeypatch):
    from agents import roster

    called = []
    monkeypatch.setattr(roster, "status", lambda agent: {"may_run": False,
                                                          "why_not": "IT_AGENT=0"})
    monkeypatch.setattr(UM, "poll", lambda *a, **k: called.append(1))
    asyncio.run(UM.handler("it:usage:2026-11-10T14"))
    assert called == []


def test_health_says_the_budgets_and_the_shares():
    from fastapi.testclient import TestClient

    import app

    body = TestClient(app.app).get("/api/health").json()["usage_monitors"]
    assert body["budgets"] == {} and body["warn_share"] == 0.8
    assert body["urgent_share"] == 0.95


def test_claude_is_measured_from_fam_s_own_count_against_its_budget(monkeypatch, tmp_path):
    """The review (§487): `anthropic=` in IT_BUDGETS was read and never used."""
    import metering

    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "u.db")))
    use(monkeypatch, it_budgets="anthropic=200")
    now = datetime.datetime.now(datetime.timezone.utc)

    class U:
        input_tokens, output_tokens = 0, 20_000_000            # $10 on Haiku
        cache_read_input_tokens = cache_creation_input_tokens = 0

    metering.Usage().add_model_call("claude-haiku-5-5", U())
    metering.Usage().add_research(1, 0.5)                      # not Claude's
    got = asyncio.run(UM.read_anthropic(now))
    month = by_name(got)["Claude spend this month"]
    assert got["ok"] and month["value"] == pytest.approx(10.0)
    assert month["limit"] == 200.0 and month["share"] == 0.05
    assert UM.MONITORS["anthropic"] is UM.read_anthropic
