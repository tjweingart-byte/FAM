"""§796: a brief written ahead of the tap is asked again when the connection
fails it, and a failed call says which failure it was.

/admin, 2026-12-07: four briefs ahead of the tap failed in three minutes with
the SDK's "Request timed out or interrupted" - a sentence it uses for a
connection never made, a read that hung and a full pool alike - and each was
written as a plainer episode, with nobody waiting for it.
"""
from __future__ import annotations

import asyncio
import os
import sys

import anthropic
import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import episode_intelligence as ei  # noqa: E402
import pipeline_errors  # noqa: E402
from tests.test_ei_split_268 import _with, model  # noqa: E402,F401

REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def _timed_out(cause=httpx.ConnectTimeout):
    """The SDK's timeout, raised from the transport's own as it raises it."""
    try:
        try:
            raise cause("")
        except httpx.TimeoutException as under:
            raise anthropic.APITimeoutError(request=REQUEST) from under
    except anthropic.APITimeoutError as exc:
        return exc


@pytest.fixture
def pauses(monkeypatch):
    waited = []

    async def wait(seconds):
        waited.append(seconds)

    monkeypatch.setattr(ei, "_wait", wait)
    ei._RETRIES.clear()
    return waited


def _failing_then_ok(model, times, exc):
    """The understanding half fails `times` times, then answers."""
    answer = model["understand"]
    left = {"n": times}
    inner = ei.build_async_client("k").messages.create

    class _Messages:
        async def create(self, **kwargs):
            if "intent" in kwargs["output_config"]["format"]["schema"]["properties"] \
                    and left["n"] > 0:
                left["n"] -= 1
                raise exc
            return await inner(**kwargs)

    model["understand"] = answer
    return type("C", (), {"messages": _Messages()})()


def test_ahead_a_dropped_call_is_asked_again_and_the_brief_is_whole(
        model, monkeypatch, pauses):
    client = _failing_then_ok(model, 2, _timed_out())
    monkeypatch.setattr(ei, "build_async_client", lambda *a, **k: client)
    brief = asyncio.run(ei.understand("did the eagles win", 2, ahead=True))
    assert not brief.degraded
    assert pauses == list(ei.AHEAD_RETRY_PAUSES[:2])
    assert ei.report()["retries"]["understand"] == {"asked_again": 2,
                                                   "answered_after": 1}


def test_ahead_gives_up_after_the_setting_and_says_so(model, monkeypatch, pauses):
    _with(monkeypatch, ei_ahead_retries=2)
    model["understand"] = _timed_out()
    brief = asyncio.run(ei.understand("did the eagles win", 2, ahead=True))
    assert brief.degraded and len(pauses) == 2
    assert "ConnectTimeout" in brief.notes[0] and "asked 3 times" in brief.notes[0]


def test_a_listener_is_never_held_for_a_pause(model, monkeypatch, pauses):
    _with(monkeypatch, ei_hedge_seconds=0.0)
    model["understand"] = _timed_out()
    brief = asyncio.run(ei.understand("did the eagles win", 2))
    assert brief.degraded and pauses == []


def test_what_is_not_the_connection_is_not_asked_again(model, pauses):
    model["understand"] = RuntimeError("boom")
    brief = asyncio.run(ei.understand("did the eagles win", 2, ahead=True))
    assert brief.degraded and pauses == []
    response = httpx.Response(401, request=REQUEST)
    bad_key = anthropic.AuthenticationError("no", response=response, body=None)
    busy = anthropic.InternalServerError(
        "busy", response=httpx.Response(529, request=REQUEST), body=None)
    assert not ei._transient(bad_key) and ei._transient(busy)


def test_a_ceiling_set_by_hand_is_not_paused_past(model, monkeypatch, pauses):
    _with(monkeypatch, ei_ahead_timeout_seconds=10.0)
    model["understand"] = _timed_out()
    brief = asyncio.run(ei.understand("did the eagles win", 2, ahead=True))
    assert brief.degraded and pauses == [], "15 s of pause is past a 10 s ceiling"


def test_a_pause_is_not_counted_as_the_calls_speed(model, monkeypatch):
    async def wait(seconds):
        await asyncio.sleep(0.3)

    monkeypatch.setattr(ei, "_wait", wait)
    ei._PART_USAGE.clear()
    client = _failing_then_ok(model, 1, _timed_out())
    monkeypatch.setattr(ei, "build_async_client", lambda *a, **k: client)
    asyncio.run(ei.understand("did the eagles win", 2, ahead=True))
    assert ei._PART_USAGE["understand"][-1]["seconds"] < 0.25


def test_zero_gives_up_at_once(model, monkeypatch, pauses):
    _with(monkeypatch, ei_ahead_retries=0)
    model["understand"] = _timed_out()
    assert asyncio.run(ei.understand("q about x", 2, ahead=True)).degraded
    assert pauses == []


def test_the_detail_names_the_timeout_and_how_long_it_ran():
    said = ei._failure_words(_timed_out(httpx.ReadTimeout), 600.4)
    assert said.startswith("EI call failed: ReadTimeout after 600s: ")
    assert ei._failure_words(RuntimeError("boom"), 0.2) == \
        "EI call failed: RuntimeError after 0s: boom"


def test_the_admin_hint_tells_a_connection_from_a_slow_answer():
    hint = lambda d: pipeline_errors.explain("brief", "failed (ahead)", d)["hint"]
    assert "could not reach" in hint(ei._failure_words(_timed_out(), 15))
    assert hint(ei._failure_words(_timed_out(httpx.ReadTimeout), 600)) \
        == "It ran out of time."


def test_the_setting_and_its_default():
    assert config.Settings().ei_ahead_retries == 3
