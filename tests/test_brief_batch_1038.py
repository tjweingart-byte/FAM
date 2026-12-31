"""§1038: an edition's briefs at half price.

The requests are the ones asked live, so nothing an episode is written from
changes. What is pinned is that, that the wait has one cap for the whole
edition, and that a batch which fails costs a live call and never a brief.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cache as cache_mod  # noqa: E402
import claude_batch as cb  # noqa: E402
import config  # noqa: E402
import daily_edition  # noqa: E402
import episode_intelligence as ei  # noqa: E402
import go_deeper  # noqa: E402
import metering  # noqa: E402
import script_generator as sg  # noqa: E402
import trending_bank as tb  # noqa: E402
from tests.test_agents_model_layer import (  # noqa: E402,F401
    FakeClient, ledger, on, request, use)
from tests.test_edition_batch_179 import Results  # noqa: E402
from tests.test_ei_split_268 import UNDERSTOOD, _part_of, _reply, model  # noqa: E402,F401

EXPLAINS = {**UNDERSTOOD, "intent": "explainer", "structure": "general",
            "live_domain": "", "live_entity": "", "outcome_dependent": False,
            "recency_days": 0}


class Batches:
    """The Batches API, answering each request as `state` answers it live."""

    def __init__(self, state, fail=False, never=False):
        self.state, self.fail, self.never = state, fail, never
        self.sent, self.cancelled = [], []

    async def create(self, requests):
        if self.fail:
            raise RuntimeError("503 overloaded")
        self.sent.append(requests)
        return SimpleNamespace(id=str(len(self.sent) - 1), processing_status="in_progress")

    async def retrieve(self, batch_id):
        done = not self.never or batch_id in self.cancelled
        return SimpleNamespace(id=batch_id,
                               processing_status="ended" if done else "in_progress")

    async def cancel(self, batch_id):
        self.cancelled.append(batch_id)

    async def results(self, batch_id):
        return Results([SimpleNamespace(custom_id=r["custom_id"], result=(
            SimpleNamespace(type="canceled") if batch_id in self.cancelled else
            SimpleNamespace(type="succeeded", message=self.state[_part_of(r["params"])])))
            for r in self.sent[int(batch_id)]])

    def requests(self):
        return [r["params"] for batch in self.sent for r in batch]


class Clock:
    """Time that passes only while the batch is waited on."""

    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def quick(monkeypatch):
    clock = Clock()
    real = asyncio.sleep

    async def sleep(seconds):
        clock.now += seconds
        await real(0)
    monkeypatch.setattr(cb, "asyncio", SimpleNamespace(
        **{**{n: getattr(asyncio, n) for n in dir(asyncio) if not n.startswith("_")},
           "sleep": sleep}))
    monkeypatch.setattr(cb.run, "__kwdefaults__",
                        {**cb.run.__kwdefaults__, "sleep": sleep, "clock": clock})
    monkeypatch.setattr(cb, "LANE_SETTLE_SECONDS", 0.25)
    # Kept without a way down, so nothing is asked of Claude after the store.
    monkeypatch.setattr(go_deeper, "fill_after_store", lambda *a, **k: None)
    return clock


def lane_of(batches, clock, **kw):
    client = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    return cb.Lane(client, **{"wait_seconds": 900.0, "clock": clock, **kw})


def briefs(lane, queries, **kw):
    async def go():
        got = []
        for q in queries:
            notes = sg.ScriptNotes()
            notes.ahead, notes.brief_lane = True, lane
            got.append((notes, ei.understand(q, 2, notes=notes, ahead=True,
                                             now="Thursday 31 December 2026", **kw)))
        answers = await asyncio.gather(*(c for _, c in got))
        return answers, [n for n, _ in got]
    return asyncio.run(go())


def key(params):
    return json.dumps(params, sort_keys=True)


# ------------------------------------------------------------------ the same brief
def test_the_requests_and_the_briefs_are_the_ones_asked_live(model, quick):
    model["understand"] = _reply(EXPLAINS)
    asked = ["why do heat pumps work", "how do tides work", "why is the sky blue"]
    live, _ = briefs(None, asked)
    wanted = sorted(key(kwargs) for _, kwargs in model["calls"])
    model["calls"].clear()

    batches = Batches(model)
    lane = lane_of(batches, quick)
    got, _ = briefs(lane, asked)
    sent = [kwargs for _, kwargs in model["calls"]] + batches.requests()
    assert sorted(map(key, sent)) == wanted
    assert [dataclasses.asdict(b) for b in got] == [dataclasses.asdict(b) for b in live]
    # The first of each of the four kinds goes live, to warm the cache.
    assert sorted(p for p, _ in model["calls"]) == ["frame", "outline", "search",
                                                   "understand"]
    assert len(batches.requests()) == 8 and len(batches.sent) == 1
    assert lane.report() == {"batches": 1, "sent": 8, "answered": 8, "live": 4,
                             "read_cached": 0}


def test_a_batched_call_is_counted_at_half_price(model, quick):
    batches = Batches(model)
    _, notes = briefs(lane_of(batches, quick), ["how do tides work", "why is it dark"])
    whole, half = sorted((metering.price_of(n.usage).claude for n in notes), reverse=True)
    assert half == pytest.approx(whole / 2)


def test_a_story_that_is_a_result_still_stops_after_one_call(model, quick):
    batches = Batches(model)
    got, _ = briefs(lane_of(batches, quick), ["did the eagles win", "did the mets win"],
                    stop_on_result=True)
    assert all(b.stopped for b in got)
    assert len(model["calls"]) == 1 and len(batches.requests()) == 1


# ------------------------------------------------------------------ never a brief lost
def test_a_batch_that_cannot_be_made_is_asked_live(model, quick):
    got, _ = briefs(lane_of(Batches(model, fail=True), quick), ["one thing", "another"])
    assert not any(b.degraded for b in got) and len(model["calls"]) == 8


def test_the_wait_is_capped_at_fifteen_minutes_cancelling_included(model, quick):
    batches = Batches(model, never=True)
    got, _ = briefs(lane_of(batches, quick), ["one thing", "another"])
    assert not any(b.degraded for b in got) and len(model["calls"]) == 8
    assert batches.cancelled == ["0"]
    assert 700 < quick.now <= 900


def test_the_cap_is_one_for_the_edition_not_one_a_round(model, quick):
    """Trending asks twice: which stories, then the rest of each brief."""
    model["understand"] = _reply(EXPLAINS)
    batches = Batches(model, never=True)
    got, _ = briefs(lane_of(batches, quick), ["one thing", "another"],
                    stop_on_result=True)
    assert not any(b.degraded for b in got)
    assert len(batches.sent) == 1, "the second round has no wait left"
    assert quick.now <= 900


def test_a_service_that_hangs_does_not_hold_the_edition(model, quick):
    class Hangs(Batches):
        async def create(self, requests):
            await asyncio.Event().wait()

    lane = lane_of(Hangs(model), quick, wait_seconds=1.2, poll_seconds=0)
    lane._left = lambda: 1.0
    got, _ = briefs(lane, ["one thing", "another"])
    assert not any(b.degraded for b in got) and len(model["calls"]) == 8


def test_a_closed_lane_lets_go_of_whoever_is_waiting(model, quick, monkeypatch):
    monkeypatch.setattr(cb, "LANE_SETTLE_SECONDS", 60.0)
    batches = Batches(model)

    async def go():
        lane = lane_of(batches, quick)
        params = {"model": "m", "system": "s"}

        async def live():
            return "live"
        assert await lane.ask(params, live) == ("live", False)
        waiting = asyncio.ensure_future(lane.ask(params, live))
        await asyncio.sleep(0.01)
        assert not waiting.done()
        lane.close()
        return await asyncio.wait_for(waiting, 1)
    assert asyncio.run(go()) == ("live", False)
    assert not batches.sent


# ------------------------------------------------------------------ who may use it
def test_a_listener_never_waits_for_a_batch(model, quick):
    batches = Batches(model)
    notes = sg.ScriptNotes()
    notes.brief_lane = lane_of(batches, quick)
    asyncio.run(ei.understand("one thing", 2, notes=notes))
    assert not batches.sent and notes.brief_lane.report()["live"] == 0


@pytest.mark.parametrize("changes", [
    {"edition_batch_briefs": False}, {"edition_batch": False},
    {"ei_ahead_timeout_seconds": 20.0}])
def test_the_switches_ask_live(monkeypatch, changes):
    monkeypatch.setattr(config, "settings", config.settings)
    assert isinstance(cb.brief_lane(object()), cb.Lane)
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **changes))
    assert cb.brief_lane(object()) is None


def test_the_agents_door_sends_the_same_request_at_half_price(on, quick):
    """C3P0's half of the brief: every check first, then the same params."""
    from agents import models

    client = FakeClient()
    batches = Batches({})
    ready = asyncio.run(client.messages.create())
    batches.results = lambda _id: _all(batches, ready)
    client.calls.clear()
    lane = lane_of(batches, quick)
    asked = [request(material=(("request", q),)) for q in ("one", "two")]
    for r in asked:
        asyncio.run(models.ask(r, client=client))
    live = [client.calls.pop() for _ in asked][::-1]

    async def go():
        return await asyncio.gather(*(models.ask(r, client=client, lane=lane)
                                      for r in asked))
    first, second = asyncio.run(go())
    assert first.ok and second.ok and second.value == first.value
    assert client.calls + batches.requests() == live
    assert second.cost_usd == pytest.approx(first.cost_usd / 2)


async def _all(batches, message):
    return Results([SimpleNamespace(custom_id=r["custom_id"], result=SimpleNamespace(
        type="succeeded", message=message)) for r in batches.sent[-1]])


def test_a_refused_agent_request_never_reaches_the_lane(on, quick, monkeypatch):
    from agents import models

    use(monkeypatch, contextualizer=False)
    lane = lane_of(Batches({}), quick)
    result = asyncio.run(models.ask(request(), client=FakeClient(), lane=lane))
    assert result.status == models.OFF and lane.report()["live"] == 0


@pytest.mark.parametrize("ahead", [True, False])
def test_c3p0_uses_the_edition_s_lane_and_a_search_never_does(monkeypatch, ahead):
    from agents import contextualizer, models

    seen = {}

    async def ask(request, notes=None, client=None, **kw):
        seen.update(kw)
        return models.AgentResult(models.FAILED, "contextualizer", "t", "x", sent=True)
    monkeypatch.setattr(models, "ask", ask)
    notes = sg.ScriptNotes()
    notes.brief_lane = lane = object()

    async def fallback():
        return "failed", None, ""
    asyncio.run(contextualizer.search_half("q", 2, "", "now", (), ahead, notes, (),
                                           fallback))
    assert seen == ({"lane": lane} if ahead else {})


# ------------------------------------------------------------------ the editions
class Generator:
    """Real briefs; the writer's half stubbed, counting who is in the room."""

    def __init__(self, client):
        self.client = client
        self.inside = self.most = 0
        real = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
        real.client = client
        self.understand = real.understand

    async def batch_request(self, plan, notes):
        self.inside += 1
        self.most = max(self.most, self.inside)
        await asyncio.sleep(0)
        self.inside -= 1
        assert plan.brief is not None and not plan.brief.degraded
        return plan, {"writer": plan.query}

    def sentences_from_message(self, plan, notes, message):
        return ["One.", "Two."]

    async def stream_prepared(self, plan, notes):
        yield "One."
        yield "Two."


def test_trending_buys_its_briefs_together(model, quick, monkeypatch):
    model["understand"] = _reply(EXPLAINS)
    batches = Batches(model)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, batches))
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=batches)))
    stories = [tb._Question(f"why does thing {n} work", f"s{n}") for n in range(4)]
    got = asyncio.run(tb.write_batched(stories, generator, cache_mod.MemoryScriptCache(),
                                       2, 4e9))
    assert {r["status"] for r in got.values()} == {"written"}
    assert len(got) == 4 and generator.most == 1
    # First the one call that says whether it is written, then the rest.
    parts = [sorted({_part_of(r["params"]) for r in batch}) for batch in batches.sent]
    assert parts == [["understand"], ["frame", "outline", "search"]]
    assert len(batches.requests()) == 12


def _writers_apart(real, batches):
    """The writers' own batch is not what these tests are about."""
    async def run(client, requests, **kw):
        if any("writer" in params for params in requests.values()):
            return {cid: None for cid in requests}
        return await real(client, requests, **kw)
    return run


@pytest.fixture
def mixes(tmp_path):
    daily_edition.reset(daily_edition.EditionStore(str(tmp_path / "ed.db")))
    yield
    daily_edition.reset()


def build(generator, count, **kw):
    from datetime import datetime, timezone

    return asyncio.run(daily_edition.run_slot(
        "slot", datetime.now(timezone.utc), 1e9,
        lambda: [{"query": f"why does thing {n} work"} for n in range(count)],
        generator, cache_mod.MemoryScriptCache(), 4e9, 2, "dailyfam", **kw))


def test_the_mixes_edition_puts_more_briefs_in_a_batch_than_it_writes_at_once(
        model, quick, mixes, monkeypatch):
    model["understand"] = _reply(EXPLAINS)
    monkeypatch.setattr(daily_edition, "concurrency", lambda: 2)
    batches = Batches(model)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, batches))
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=batches)))
    report = build(generator, 7, batch_briefs=True)
    assert report["written"] == 7, report
    assert report["briefs"]["answered"] == 24 and report["briefs"]["live"] == 4
    assert len(batches.sent) == 1
    assert generator.most <= 2, "everything after the brief keeps its places"


def test_a_push_story_never_waits_for_a_batch(model, quick, mixes, monkeypatch):
    model["understand"] = _reply(EXPLAINS)
    batches = Batches(model)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, batches))
    report = build(Generator(SimpleNamespace(messages=SimpleNamespace(batches=batches))), 3)
    assert report["written"] == 3 and "briefs" not in report and not batches.sent


def test_the_dollar_ceiling_sees_the_briefs_that_are_out(model, quick, mixes, monkeypatch):
    model["understand"] = _reply(EXPLAINS)
    monkeypatch.setattr(daily_edition, "concurrency", lambda: 1)
    batches = Batches(model)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, batches))
    report = build(Generator(SimpleNamespace(messages=SimpleNamespace(batches=batches))),
                   20, batch_briefs=True, max_dollars=0.02)
    assert report["skipped_for_ceiling"] >= 14, report
