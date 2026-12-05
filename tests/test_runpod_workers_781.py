"""§781: the RunPod endpoint's Active and Max workers are read from RunPod,
so the chunks in flight follow the console rather than two settings copied
by hand. No network: RunPod's answers are given."""
from __future__ import annotations

import asyncio
import dataclasses
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import remote_voice  # noqa: E402
import runpod_endpoint  # noqa: E402


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    configure(monkeypatch)
    runpod_endpoint.reset()
    yield
    runpod_endpoint.reset()


def configure(monkeypatch, **changes):
    base = dict(remote_voice_transport="runpod", runpod_endpoint_id="ep1",
                remote_voice_active_workers=1, remote_voice_flex_workers=1,
                remote_voice_concurrency=4,
                remote_voice_workers_from_runpod=True)
    base.update(changes)
    for module in (remote_voice, runpod_endpoint):
        monkeypatch.setattr(module, "settings", dataclasses.replace(
            module.settings, **base))


def answering(body):
    asked = []

    async def ask(method, url, key, json=None):
        asked.append((method, url))
        return body(url) if callable(body) else body
    return ask, asked


def read(body, force=True):
    ask, asked = answering(body)
    out = asyncio.run(runpod_endpoint.refresh("k", ask=ask, force=force))
    return out, asked


def test_the_console_replaces_both_settings():
    (low, high, why), _ = read({"id": "ep1", "workersMin": 2, "workersMax": 5})
    assert (low, high) == (2, 5) and "workersMax=5" in why
    assert remote_voice.active_workers() == 2
    assert remote_voice.flex_workers() == 3
    assert runpod_endpoint.report()["from"] == "runpod"


def test_chunks_in_flight_follow_the_console_and_stay_under_the_cap(monkeypatch):
    read({"workersMin": 1, "workersMax": 2})
    assert remote_voice._concurrency("runpod") == 2
    read({"workersMin": 1, "workersMax": 10})
    # REMOTE_VOICE_CONCURRENCY still caps a Max workers left high.
    assert remote_voice._concurrency("runpod") == 4


def test_no_always_on_worker_in_the_console_means_none(monkeypatch):
    read({"workersMin": 0, "workersMax": 3})
    assert remote_voice.active_workers() == 0
    assert remote_voice.flex_workers() == 0


def test_unreadable_runpod_falls_back_to_the_settings():
    (low, _high, why), asked = read(None)
    assert low is None and "did not say" in why
    assert len(asked) == 3  # REST v2, REST v1, GraphQL
    assert remote_voice.active_workers() == 1
    assert remote_voice.flex_workers() == 1
    assert runpod_endpoint.report()["from"] == "settings"


def test_a_failed_read_keeps_the_last_good_answer_until_it_is_stale(monkeypatch):
    read({"workersMin": 2, "workersMax": 4})
    (low, _h, _w), _ = read(None)
    assert low is None, "a failed read is not reported as a fresh answer"
    assert remote_voice.active_workers() == 2, "the last good read still stands"
    runpod_endpoint._STATE["good_at"] -= runpod_endpoint.STALE_SECONDS + 1
    assert remote_voice.active_workers() == 1, "stale: back to the setting"


def test_graphql_shape_is_read():
    def body(url):
        if "graphql" in url:
            return {"data": {"myself": {"endpoints": [
                {"id": "other", "workersMin": 9, "workersMax": 9},
                {"id": "ep1", "workersMin": 1, "workersMax": 3}]}}}
        return None
    (low, high, _), _ = read(body)
    assert (low, high) == (1, 3)


def test_min_without_max_keeps_the_flex_setting():
    read({"workersMin": 1})
    assert remote_voice.active_workers() == 1
    assert remote_voice.flex_workers() == 1  # REMOTE_VOICE_FLEX_WORKERS


def test_switched_off_uses_the_settings(monkeypatch):
    configure(monkeypatch, remote_voice_workers_from_runpod=False)
    read({"workersMin": 3, "workersMax": 6})
    assert remote_voice.active_workers() == 1
    assert remote_voice.flex_workers() == 1


def test_an_http_pod_is_not_read(monkeypatch):
    configure(monkeypatch, remote_voice_transport="http")
    assert not runpod_endpoint.enabled()
    assert remote_voice.active_workers() == 0


def test_an_answer_is_reused_for_a_minute():
    read({"workersMin": 1, "workersMax": 2})
    _, asked = read({"workersMin": 5, "workersMax": 6}, force=False)
    assert asked == [], "a believed answer is not asked again"
    assert remote_voice.active_workers() == 1


def test_disagreement_is_reported_not_hidden():
    read({"workersMin": 2, "workersMax": 2})
    note = runpod_endpoint.report()["disagrees_with_settings"]
    assert "REMOTE_VOICE_ACTIVE_WORKERS=1" in note and "is 2" in note


def test_nothing_is_ever_written_to_runpod():
    """It reads; it never starts, stops or resizes (§118)."""
    def body(url):
        return {"workersMin": 1, "workersMax": 2}
    _, asked = read(body)
    methods = {m for m, u in asked if "graphql" not in u}
    assert methods <= {"GET"}
    source = open(runpod_endpoint.__file__).read()
    assert "mutation" not in source and "saveEndpoint" not in source
