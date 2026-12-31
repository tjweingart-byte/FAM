"""§1040: an edition's briefs at half price.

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
            notes.ahead, notes.brief_lane = True, lane and lane.seat()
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
        assert await lane.seat().ask(params, live) == ("live", False)
        waiting = asyncio.ensure_future(lane.seat().ask(params, live))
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
    lane = lane_of(batches, quick)
    notes.brief_lane = lane.seat()
    asyncio.run(ei.understand("one thing", 2, notes=notes))
    assert not batches.sent and lane.report()["live"] == 0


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
        return await asyncio.gather(*(models.ask(r, client=client, lane=lane.seat())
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
    result = asyncio.run(models.ask(request(), client=FakeClient(), lane=lane.seat()))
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


def edition(batches, count, *, evidence=0.0, **kw):
    """A mixes edition over `batches`, each episode's research costing `evidence`."""
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=batches)))
    prepare = generator.batch_request

    async def batch_request(plan, notes):
        notes.usage.add_research(1, evidence)
        return await prepare(plan, notes)
    generator.batch_request = batch_request
    return build(generator, count, **kw)


@pytest.mark.parametrize("batched", [False, True])
def test_the_dollar_ceiling_holds_with_every_brief_out_at_once(
        model, quick, mixes, monkeypatch, batched):
    """Found by an outside review: 200 briefs passed a ceiling of 36."""
    model["understand"] = _reply(EXPLAINS)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, None))
    report = edition(Batches(model), 60, evidence=0.008, batch_briefs=batched,
                     max_dollars=0.5)
    wrote = report["written"]
    assert 14 <= wrote <= 26 and report["skipped_for_ceiling"] == 60 - wrote, report
    assert report["stopped"]


def test_the_day_s_shared_budget_asks_again_too(model, quick, mixes, monkeypatch):
    """The path production is on: `AHEAD_DAILY_DOLLARS`."""
    import ahead_budget

    model["understand"] = _reply(EXPLAINS)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, None))
    asked = []

    def allows(writer):
        asked.append(writer)
        return (False, "shared_dollars") if len(asked) == 3 else (True, "")
    monkeypatch.setattr(ahead_budget, "allows", allows)
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=Batches(model))))
    report = build(generator, 5, batch_briefs=True, writer="dailyfam")
    assert report["written"] == 5 and not report["skipped_for_shared_budget"], report


def test_a_place_an_episode_gives_back_is_used(model, quick, mixes, monkeypatch):
    model["understand"] = _reply(EXPLAINS)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, None))
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=Batches(model))))
    prepare = generator.batch_request

    async def batch_request(plan, notes):
        if plan.query[-6] in "0123":
            raise RuntimeError("no evidence")
        return await prepare(plan, notes)
    generator.batch_request = batch_request
    report = build(generator, 10, batch_briefs=True, max_episodes=5)
    assert report["written"] == 5 and report["failed"] == 4, report


# ------------------------------------------------------------------ an outage
class Down:
    """A service that answers nobody until `until` on the test's clock."""

    def __init__(self, model, clock, until):
        import anthropic
        import httpx

        self.most = self.out = 0

        class Messages:
            async def create(_self, **kwargs):
                self.out += 1
                self.most = max(self.most, self.out)
                try:
                    await clock.sleep(1)
                    if clock.now < until:
                        raise anthropic.APIConnectionError(
                            request=httpx.Request("POST", "https://x.invalid"))
                    return model[_part_of(kwargs)]
                finally:
                    self.out -= 1

        class Batch(Batches):
            async def create(_self, requests):
                if clock.now < until:
                    raise RuntimeError("connection")
                return await super().create(requests)
        self.messages, self.batches = Messages(), Batch(model)


class Virtual:
    """A clock that moves only when everybody is asleep, to the next to wake."""

    def __init__(self):
        self.now, self.sleepers = 0.0, []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        import heapq

        waiting = asyncio.get_running_loop().create_future()
        heapq.heappush(self.sleepers, (self.now + seconds, id(waiting), waiting))
        await waiting

    async def run(self, work):
        import heapq

        task = asyncio.ensure_future(work)
        while not task.done():
            for _ in range(60):
                await asyncio.sleep(0)
            if self.sleepers and not task.done():
                at, _, waiting = heapq.heappop(self.sleepers)
                self.now = max(self.now, at)
                if not waiting.done():
                    waiting.set_result(None)
            else:
                await asyncio.sleep(0.001)
        return task.result()


def through_an_outage(model, monkeypatch, lane, at_once, count=24, until=280.0):
    clock = Virtual()
    down = Down(model, clock, until)
    monkeypatch.setattr(ei, "build_async_client",
                        lambda key=None: SimpleNamespace(messages=down.messages))
    monkeypatch.setattr(ei, "_wait", clock.sleep)
    monkeypatch.setattr(cb, "LANE_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(cb.run, "__kwdefaults__", {
        **cb.run.__kwdefaults__, "sleep": clock.sleep, "clock": clock})

    async def go():
        gate = asyncio.Semaphore(at_once)
        shared = cb.Lane(SimpleNamespace(messages=SimpleNamespace(batches=down.batches)),
                         wait_seconds=900.0, gate=gate, clock=clock) if lane else None

        async def one(n):
            async with gate:
                notes = sg.ScriptNotes()
                notes.ahead = True
                notes.brief_lane = shared.seat() if shared else None
                import contextlib
                async with (notes.brief_lane.away() if shared
                            else contextlib.nullcontext()):
                    return await ei.understand(f"question {n}", 2, notes=notes,
                                               ahead=True)
        got = await clock.run(asyncio.gather(*(one(n) for n in range(count))))
        assert gate._value == at_once, "every place given back"
        return sum(b.degraded for b in got)
    return asyncio.run(go()), down.most


@pytest.mark.parametrize("at_once", [1, 6])
def test_a_short_outage_costs_no_more_briefs_than_it_does_live(
        model, quick, monkeypatch, at_once):
    """Found by an outside review: every brief failed together, so all of an
    edition was written from the raw question."""
    live, most_live = through_an_outage(model, monkeypatch, False, at_once)
    batched, most = through_an_outage(model, monkeypatch, True, at_once)
    assert live == at_once and batched <= live
    assert most <= most_live


# ------------------------------------------------------------------ the claim, the cap
def test_the_claim_is_kept_alive_while_the_episodes_are_researched(
        model, quick, mixes, monkeypatch):
    model["understand"] = _reply(EXPLAINS)
    monkeypatch.setattr(daily_edition, "concurrency", lambda: 1)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, None))
    seen = []
    touch = daily_edition.EditionStore.touch
    monkeypatch.setattr(daily_edition.EditionStore, "touch",
                        lambda self, *a: (seen.append("beat"), touch(self, *a)) and None)
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=Batches(model))))
    prepare = generator.batch_request

    async def batch_request(plan, notes):
        seen.append("research")
        return await prepare(plan, notes)
    generator.batch_request = batch_request
    build(generator, 6, batch_briefs=True)
    assert "research research" not in " ".join(seen)


def test_the_batch_itself_keeps_the_claim_alive(model, quick):
    beats = []
    batches = Batches(model, never=True)
    briefs(lane_of(batches, quick, alive=lambda: beats.append(quick.now)),
           ["one thing", "another"])
    assert len(beats) > 20


def test_a_first_call_that_hangs_holds_nobody_past_a_minute(model, quick, monkeypatch):
    monkeypatch.setattr(cb, "LANE_PRIME_SECONDS", 0.05)
    batches = Batches({"understand": _reply(EXPLAINS)})
    params = {"model": "m", "system": "s", "output_config": {
        "format": {"schema": {"properties": {"intent": 1}}}}}

    async def go():
        lane = lane_of(batches, quick)

        async def hangs():
            await asyncio.Event().wait()

        async def live():
            return "live"
        first = asyncio.ensure_future(lane.seat().ask(params, hangs))
        await asyncio.sleep(0)
        message, batched = await asyncio.wait_for(lane.seat().ask(params, live), 5)
        first.cancel()
        return batched
    assert asyncio.run(go()) is True


PARAMS = {"model": "m", "system": "s", "output_config": {
    "format": {"schema": {"properties": {"intent": 1}}}}}


def test_the_fifteen_minutes_start_at_the_first_call(model, quick):
    batches = Batches(model)

    async def go():
        lane = lane_of(batches, quick)

        async def slow():
            quick.now += 850
            return "live"
        await lane.seat().ask(PARAMS, slow)
        return await lane.seat().ask(PARAMS, slow)
    assert asyncio.run(go()) == ("live", False) and not batches.sent


def test_when_the_first_call_fails_another_warms_the_cache(model, quick):
    """Else the whole batch reads its instructions cold, at full weight."""
    batches = Batches(model)
    lives = []

    async def go():
        lane = lane_of(batches, quick)

        async def live():
            lives.append(1)
            await asyncio.sleep(0.01)
            if len(lives) == 1:
                raise RuntimeError("dropped")
            return "live"
        return await asyncio.gather(*(lane.seat().ask(PARAMS, live) for _ in range(4)),
                                    return_exceptions=True)
    first, second, *rest = asyncio.run(go())
    assert isinstance(first, RuntimeError) and second == ("live", False)
    assert [batched for _, batched in rest] == [True, True] and len(lives) == 2


def test_a_place_is_never_given_back_twice(quick):
    async def go():
        gate = asyncio.Semaphore(1)
        lane = lane_of(Batches({}), quick, gate=gate)

        async def one():
            async with gate:
                async with lane.seat().away():
                    await asyncio.Event().wait()
        task = asyncio.ensure_future(one())
        await asyncio.sleep(0.01)
        await gate.acquire()        # somebody else has the place
        for _ in range(3):
            task.cancel()
            await asyncio.sleep(0.01)
        assert not task.done()
        gate.release()
        with pytest.raises(asyncio.CancelledError):
            await task
        return gate._value
    assert asyncio.run(go()) == 1


def test_an_answer_nobody_is_left_to_read_is_still_counted(model, quick, monkeypatch):
    counted = []
    monkeypatch.setattr(metering, "fold_call",
                        lambda notes, m, usage, batched=False: counted.append((notes, batched)))
    params = {"model": "m", "system": "s", "output_config": {
        "format": {"schema": {"properties": {"intent": 1}}}}}

    async def go():
        lane = lane_of(Batches(model), quick)

        async def live():
            return "live"
        await lane.seat().ask(params, live)
        waiting = asyncio.ensure_future(lane.seat().ask(params, live))
        await asyncio.sleep(0.01)
        batch = asyncio.ensure_future(lane._send(lane._waiting[:]))
        lane._waiting.clear()
        await asyncio.sleep(0)
        waiting.cancel()
        await batch
    asyncio.run(go())
    assert counted == [(None, True)]


# ------------------------------------------------------------------ switched on, tidied up
def test_the_mixes_build_asks_for_it(monkeypatch):
    asked = {}

    async def run_slot(*a, **kw):
        asked.update(kw)
    monkeypatch.setattr(daily_edition, "run_slot", run_slot)
    monkeypatch.setattr(daily_edition, "_settings", lambda: dataclasses.replace(
        config.settings, daily_edition=True))
    asyncio.run(daily_edition.build(SimpleNamespace(all_mixes=lambda: []),
                                    object(), object()))
    assert asked["batch_briefs"] is True


@pytest.mark.parametrize("which", ["mixes", "trending"])
def test_the_lane_is_closed_when_the_edition_is_done(model, quick, mixes, monkeypatch, which):
    model["understand"] = _reply(EXPLAINS)
    closed = []
    close = cb.Lane.close
    monkeypatch.setattr(cb.Lane, "close", lambda self: (closed.append(1), close(self))[1])
    batches = Batches(model)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, batches))
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=batches)))
    if which == "mixes":
        build(generator, 2, batch_briefs=True)
    else:
        asyncio.run(tb.write_batched([tb._Question(f"why {n}", f"s{n}") for n in range(2)],
                                     generator, cache_mod.MemoryScriptCache(), 2, 4e9))
    assert closed == [1]


def test_a_trending_story_that_cannot_start_is_said_to_have_failed(model, quick, monkeypatch):
    model["understand"] = _reply(EXPLAINS)
    batches = Batches(model)
    monkeypatch.setattr(cb, "run", _writers_apart(cb.run, batches))
    generator = Generator(SimpleNamespace(messages=SimpleNamespace(batches=batches)))
    understand = generator.understand

    async def fails(plan, notes):
        if plan.query.endswith("1"):
            raise RuntimeError("broken")
        return await understand(plan, notes)
    generator.understand = fails
    got = asyncio.run(tb.write_batched([tb._Question(f"why {n}", f"s{n}") for n in range(3)],
                                       generator, cache_mod.MemoryScriptCache(), 2, 4e9))
    assert [got[f"s{n}"]["status"] for n in range(3)] == ["written", "failed", "written"]
