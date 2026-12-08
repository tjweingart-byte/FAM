"""Held agents, released by the owner; the vendor's bad hour never holds one;
and an alert when the agents stop working (§810).

The owner, 12.8, looking at /admin: "What happened to drop these agent costs
down so low. It feels to me like they are not working." C3P0 and
Shakespeare had been held for over a week - three failures running - and
nothing could release them: `TaskStore.release` existed and nothing called
it. Pinned here: a 429, a 5xx or a lost connection is `unavailable` and never
counts towards a hold, while a 400 still does; a hold carries what broke it;
the owner's Release ends it in the store, this process's copy and the count,
and another process forgets its count on its next read; a held agent that is
switched on is an urgent incident; and the agents' cost far below their plan
is one too.
"""
from __future__ import annotations

import asyncio
import dataclasses
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import anthropic
import metering
from agents import contextualizer, models, netenyahu, rulebooks, tasks
from agents.adapters.anthropic_adapter import AnthropicAdapter
from tests.test_agents_off import ALL_ON, use

NOW = time.time()
REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls, code):
    return cls(f"{code}", response=httpx.Response(code, request=REQ), body=None)


@pytest.fixture
def signed(monkeypatch):
    monkeypatch.setattr(rulebooks, "check", lambda book: rulebooks.Lock(ok=True, version="1"))
    use(monkeypatch, **ALL_ON)
    netenyahu.reset()
    yield
    netenyahu.reset()


# ------------------------------------------------------------------ the vendor's bad hour
@pytest.mark.parametrize("exc,transient", [
    (status_error(anthropic.RateLimitError, 429), True),
    (status_error(anthropic.InternalServerError, 500), True),
    (status_error(anthropic.InternalServerError, 529), True),        # overloaded
    (anthropic.APIConnectionError(request=REQ), True),
    (anthropic.APITimeoutError(request=REQ), True),
    (status_error(anthropic.BadRequestError, 400), False),           # the request will not do
    (status_error(anthropic.AuthenticationError, 401), False),       # nor the key
    (status_error(anthropic.NotFoundError, 404), False),             # nor the model
    (RuntimeError("our own bug"), False),
])
def test_only_the_vendors_passing_state_is_transient(exc, transient):
    assert AnthropicAdapter.transient(exc) is transient


def ask_raising(monkeypatch, exc):
    spec, _why = models.parse_model("anthropic:claude-haiku-5-5")

    class Adapter(AnthropicAdapter):
        async def send(self, **_kw):
            raise exc

    monkeypatch.setattr(models, "_ready", lambda request, started: (
        spec, Adapter(), "system", {}, {"vendor": "anthropic", "model": spec.model}))
    req = models.AgentRequest(agent="contextualizer", task="t", switch_setting="contextualizer",
                              model_setting="contextualizer_model", rule_book="c3p0.md",
                              schema=contextualizer.SearchPlan, instructions="", timeout=5,
                              max_tokens=10)
    return asyncio.run(models.ask(req))


def test_a_rate_limit_is_unavailable_and_a_bad_request_is_failed(monkeypatch):
    limited = ask_raising(monkeypatch, status_error(anthropic.RateLimitError, 429))
    assert limited.status == models.UNAVAILABLE and limited.sent is True
    assert "could not answer: RateLimitError" in limited.reason
    bad = ask_raising(monkeypatch, status_error(anthropic.BadRequestError, 400))
    assert bad.status == models.FAILED and "BadRequestError" in bad.reason
    assert models.UNAVAILABLE in models.STATUSES


def test_unavailable_never_counts_towards_a_hold_nor_clears_one(signed):
    netenyahu.prime()
    for _ in range(netenyahu.HOLD_AFTER * 3):
        assert netenyahu.report("contextualizer", models.UNAVAILABLE, "429") is None
    assert "contextualizer" not in tasks.store().held()
    # Two real failures, a burst of 429s, then a third: still three running.
    netenyahu.report("contextualizer", "failed")
    netenyahu.report("contextualizer", "failed")
    netenyahu.report("contextualizer", models.UNAVAILABLE)
    assert netenyahu.report("contextualizer", "failed", "BadRequestError: no") is not None


# ------------------------------------------------------------------ what a hold says
def test_a_hold_says_what_broke_it(signed):
    netenyahu.prime()
    for _ in range(netenyahu.HOLD_AFTER):
        reason = netenyahu.report("editor", "timeout", "no answer within 8s")
    assert reason == "3 failures in a row (last: timeout): no answer within 8s"
    assert tasks.store().held()["editor"][0] == reason


# ------------------------------------------------------------------ the owner's release
def hold_it(role="editor"):
    for _ in range(netenyahu.HOLD_AFTER):
        netenyahu.report(role, "failed", "boom")


def test_release_ends_the_hold_everywhere_and_forgets_the_count(signed):
    netenyahu.prime()
    hold_it()
    assert "editor" not in netenyahu.for_episode("search").agents
    assert netenyahu.release("editor") == {"agent": "editor", "released": 1}
    assert tasks.store().held() == {}
    assert "editor" in netenyahu.for_episode("search").agents
    # A fresh count: one failure after the release does not hold it again.
    assert netenyahu.report("editor", "failed") is None
    assert netenyahu.refresh_held() == {}


def test_another_process_forgets_its_count_when_it_sees_the_release(signed):
    netenyahu.prime()
    hold_it()
    netenyahu.refresh_held()                                 # the hold, long since in the store
    netenyahu._FAILURES["editor"] = netenyahu.HOLD_AFTER     # the worker's count
    tasks.store().release("editor")                          # released from the web
    netenyahu.refresh_held()
    assert "editor" not in netenyahu._FAILURES
    assert netenyahu.report("editor", "failed") is None


def test_release_refuses_an_agent_nobody_has():
    with pytest.raises(KeyError):
        netenyahu.release("hal9000")


@pytest.fixture
def admin(monkeypatch, tmp_path, signed):
    import app as appmod

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "sekrit")
    monkeypatch.setattr(appmod, "METER", metering.MeterStore(str(tmp_path / "metering.db")))
    netenyahu.prime()
    return appmod, TestClient(appmod.app)


def test_the_release_route_is_admin_only_and_redraws_the_panel(admin):
    appmod, client = admin
    hold_it("contextualizer")
    path = "/api/admin/agents/contextualizer/release"
    assert client.post(path).status_code == 404
    body = client.get("/api/admin/agents", headers={"X-Admin-Token": "sekrit"}).json()
    row = {r["role"]: r for r in body["agents"]}["contextualizer"]
    assert row["held"].startswith("3 failures in a row (last: failed): boom")
    assert row["held_since"] and row["held_since"] <= time.time()
    done = client.post(path, headers={"X-Admin-Token": "sekrit"}).json()
    assert done["released"] == 1
    row = {r["role"]: r for r in done["agents"]["agents"]}["contextualizer"]
    assert row["held"] == "" and row["held_since"] is None
    assert client.post("/api/admin/agents/hal9000/release",
                       headers={"X-Admin-Token": "sekrit"}).status_code == 404


def test_the_panel_says_why_each_fell_back_and_what_last_broke_it(admin):
    appmod, client = admin
    old = time.time() - 20 * 86400                       # held long ago: not in the week
    appmod.METER.record_agent_call(agent="editor", task="outline", status="timeout",
                                   surface="search", reason="no answer within 8s", at=old)
    for status in ("unavailable", "unavailable", "invalid"):
        appmod.METER.record_agent_call(agent="categorizer", task="t", status=status,
                                       reason=status)
    body = client.get("/api/admin/agents", headers={"X-Admin-Token": "sekrit"}).json()
    rows = {r["role"]: r for r in body["agents"]}
    assert rows["categorizer"]["fallback_kinds"] == {"unavailable": 2, "invalid": 1}
    assert rows["editor"]["week"]["requests"] == 0
    assert rows["editor"]["last_failure"]["reason"] == "no answer within 8s"
    assert rows["editor"]["last_failure"]["surface"] == "search"
    # `unavailable` never holds, so it is never "what broke it".
    assert rows["categorizer"]["last_failure"]["status"] == "invalid"


# ------------------------------------------------------------------ a hold is never silent
def test_a_held_agent_that_is_switched_on_is_an_urgent_incident(signed, monkeypatch):
    import agent_checks
    from agents import roster

    monkeypatch.setattr(agent_checks, "_settings", lambda: roster.settings)
    netenyahu.prime()
    hold_it("editor")
    [found] = agent_checks.held_agents(NOW)
    assert found["cause"] == "held:editor" and found["severity"] == "urgent"
    assert "Shakespeare has been held since" in found["title"]
    assert "Release" in found["plan"]["needs_from_owner"]
    # Switched off, a hold is not a missing agent.
    use(monkeypatch, **dict(ALL_ON, editor_agent=False))
    assert agent_checks.held_agents(NOW) == []


# ------------------------------------------------------------------ far below the plan
@pytest.fixture
def world(tmp_path, monkeypatch):
    import cost_watch as CW
    import episode_quality
    import incidents as INC
    import pipeline_errors as PE
    import provider_usage

    PE.reset(PE.ErrorStore(str(tmp_path / "e.db")))
    INC.reset(INC.IncidentStore(str(tmp_path / "e.db")))
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "u.db")))
    ledger = metering.MeterStore(str(tmp_path / "m.db"))
    CW.LEDGER[0] = ledger
    monkeypatch.setattr(episode_quality, "exists", lambda: True)
    monkeypatch.setattr(episode_quality, "store", lambda: type(
        "Q", (), {"episodes_since": lambda self, at: [{"key": str(i)} for i in range(100)]})())
    yield CW, INC, ledger
    CW.LEDGER[0] = None
    INC.reset()


def spend(ledger, usd):
    ledger.record_agent_call(agent="categorizer", task="t", surface="search", status="ok",
                             vendor="anthropic", model="claude-haiku-5-5",
                             served_model="claude-haiku-5-5", usage={}, cost_usd=usd,
                             priced=True, sent=True, seconds=1.0, reason="")


def agents_on(monkeypatch, on=True, below=0.25):
    import config

    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, agents=on, it_cost_well_below=below))


def test_the_agents_far_below_their_plan_is_an_urgent_incident(world, monkeypatch):
    CW, INC, ledger = world
    agents_on(monkeypatch)
    spend(ledger, 0.02)                                     # 0.02¢ an episode: 0.04x
    r = CW.report(NOW)
    assert r["agents"]["well_below"] is True and r["well_below_at"] == 0.25
    assert r["claude"].get("well_below") is None            # the agents' figure only
    INC.watch(NOW)
    [row] = [o for o in INC.report(NOW)["open"] if o["cause"] == "cost:agents_below"]
    assert row["severity"] == "urgent" and "are they working?" in row["title"]
    assert "Agents table" in row["plan"]["recommended"]


@pytest.mark.parametrize("on,below,usd", [
    (False, 0.25, 0.02),     # AGENTS off: spending nothing is expected
    (True, 0.0, 0.02),       # the alert switched off
    (True, 0.25, 0.30),      # 0.3¢: on plan, near enough
])
def test_no_below_plan_alert_when_it_means_nothing(world, monkeypatch, on, below, usd):
    CW, _INC, ledger = world
    agents_on(monkeypatch, on, below)
    spend(ledger, usd)
    assert CW.report(NOW)["agents"]["well_below"] is False
    assert all(f["cause"] != "cost:agents_below" for f in CW.findings(NOW))
