"""§784: the hybrid - a pod as the always-on card, the RunPod endpoint for a
listener's chunk the pod cannot take in time. No network, no GPU."""
from __future__ import annotations

import asyncio
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gpu_busy  # noqa: E402
import remote_voice  # noqa: E402
import voice_control  # noqa: E402
import voice_lanes  # noqa: E402
import voice_schedule  # noqa: E402
from remote_voice import RemoteChatterboxEngine, RemoteVoiceError  # noqa: E402
from tests.test_remote_voice import (  # noqa: E402
    PCM, FakeResponse, _verify_ok, audio_reply, completed, configure, install)

POD = "http://pod.example:8002"


@pytest.fixture(autouse=True)
def clean():
    voice_control.reset()
    voice_lanes.reset()
    voice_schedule.reset()
    yield
    voice_control.reset()
    voice_lanes.reset()
    voice_schedule.reset()


def hybrid(monkeypatch, on=True, **more):
    """The deployment the plan describes: the endpoint configured as the
    transport, the pod pinned on the ladder."""
    configure(monkeypatch, remote_voice_url=POD, remote_voice_token="shh",
              remote_voice_hybrid=on, voice_allow_plain_http=True, **more)
    monkeypatch.setattr(voice_control, "verify", _verify_ok)


def listener(deadline_in=5.0):
    return voice_schedule.VoiceTurn(deadline=time.monotonic() + deadline_in)


def as_turn(turn, coro):
    async def main():
        token = voice_schedule.CURRENT.set(turn)
        try:
            return await coro()
        finally:
            voice_schedule.CURRENT.reset(token)
    return asyncio.run(main())


def busy_pod():
    voice_lanes.gate("pod")._busy = 1


def idle(n):
    async def ask(endpoint):
        return {"workers": {"idle": n}}
    return ask


def choose(ask):
    pod = voice_control._pinned()
    return voice_lanes.choose(pod, ask=ask)


# ---- the decision --------------------------------------------------------

def test_a_free_pod_takes_a_listeners_chunk(monkeypatch):
    hybrid(monkeypatch)
    _, lane, _ = as_turn(listener(), lambda: choose(idle(1)))
    assert lane == "pod"


def test_a_busy_pod_overflows_to_an_idle_endpoint_worker(monkeypatch):
    hybrid(monkeypatch)
    busy_pod()
    endpoint, lane, why = as_turn(listener(), lambda: choose(idle(1)))
    assert lane == "endpoint" and endpoint.transport == "runpod"
    assert "idle" in why


def test_a_short_queue_waits_for_the_pod_rather_than_a_cold_start(monkeypatch):
    hybrid(monkeypatch)
    busy_pod()
    _, lane, why = as_turn(listener(), lambda: choose(idle(0)))
    assert lane == "pod" and "cold start" in why


def test_a_queue_longer_than_a_cold_start_overflows_even_cold(monkeypatch):
    hybrid(monkeypatch, hybrid_cold_start_seconds=10.0)
    busy_pod()
    voice_lanes.note_chunk(30.0)
    _, lane, why = as_turn(listener(), lambda: choose(idle(0)))
    assert lane == "endpoint" and "longer than a cold start" in why


def test_a_wait_under_the_threshold_stays_on_the_pod(monkeypatch):
    hybrid(monkeypatch, hybrid_overflow_seconds=10.0)
    busy_pod()
    _, lane, _ = as_turn(listener(), lambda: choose(idle(1)))
    assert lane == "pod"


@pytest.mark.parametrize("turn", [
    None,
    voice_schedule.VoiceTurn(deadline=voice_schedule.NO_DEADLINE),
    voice_schedule.VoiceTurn(deadline=time.monotonic() + 5, ahead=True),
])
def test_background_work_never_overflows(monkeypatch, turn):
    hybrid(monkeypatch)
    busy_pod()
    voice_lanes.note_chunk(500.0)
    _, lane, _ = as_turn(turn, lambda: choose(idle(3)))
    assert lane == "pod"


def test_an_unreadable_endpoint_health_means_the_pod(monkeypatch):
    hybrid(monkeypatch)
    busy_pod()

    async def broken(endpoint):
        raise OSError("down")
    _, lane, _ = as_turn(listener(), lambda: choose(broken))
    assert lane == "pod"


def test_the_cold_start_is_measured_once_there_are_slow_starts(monkeypatch):
    hybrid(monkeypatch, hybrid_cold_start_seconds=73.0)
    for seconds in (5.0, 20.0, 30.0, 40.0):
        voice_lanes.note_start(seconds * 1000)
    assert voice_lanes.cold_start_seconds() == 30.0


# ---- the engine ----------------------------------------------------------

def test_the_hybrid_finds_the_pod_before_the_configured_endpoint(monkeypatch):
    hybrid(monkeypatch)
    client = install(monkeypatch, audio_reply())
    pcm = as_turn(listener(), lambda: RemoteChatterboxEngine().synth("Hi.", 150))
    assert pcm == PCM
    assert [p["url"] for p in client.posts] == [f"{POD}/synth"]


def test_off_is_the_old_behaviour_exactly(monkeypatch):
    """With the switch off the configured endpoint is spoken to with no
    lookup and the lanes are never asked."""
    hybrid(monkeypatch, on=False)

    async def refuse(*a, **k):
        raise AssertionError("the lanes were asked with the hybrid off")
    monkeypatch.setattr(voice_lanes, "choose", refuse)
    client = install(monkeypatch, completed())
    assert as_turn(listener(), lambda: RemoteChatterboxEngine().synth("Hi.", 150)) == PCM
    assert "/runsync" in client.posts[0]["url"]


def test_a_failed_pod_fails_a_listener_over_to_the_endpoint(monkeypatch):
    hybrid(monkeypatch)
    client = install(monkeypatch, FakeResponse({}, status_code=500, text="boom"),
                     completed())
    pcm = as_turn(listener(), lambda: RemoteChatterboxEngine().synth("Hi.", 150))
    assert pcm == PCM
    assert client.posts[0]["url"] == f"{POD}/synth"
    assert "/runsync" in client.posts[1]["url"]


def test_a_failed_pod_never_sends_background_work_to_the_endpoint(monkeypatch):
    hybrid(monkeypatch)
    client = install(monkeypatch, FakeResponse({}, status_code=500, text="boom"),
                     completed())
    with pytest.raises(RemoteVoiceError):
        asyncio.run(RemoteChatterboxEngine().synth("Hi.", 150))
    assert [p["url"] for p in client.posts] == [f"{POD}/synth"]


def test_no_wake_while_the_pod_is_up(monkeypatch):
    hybrid(monkeypatch)
    asyncio.run(voice_control.current())
    client = install(monkeypatch)
    asyncio.run(RemoteChatterboxEngine.wake(force=True))
    assert client.posts == []


def test_a_wake_goes_out_while_the_pod_is_down(monkeypatch):
    hybrid(monkeypatch)
    client = install(monkeypatch, FakeResponse({"id": "w"}))
    asyncio.run(RemoteChatterboxEngine.wake(force=True))
    assert client.posts and "/run" in client.posts[0]["url"]


def test_health_names_both_lanes(monkeypatch):
    hybrid(monkeypatch)
    asyncio.run(voice_control.current())
    lanes = remote_voice.report()["lanes"]
    assert lanes["hybrid"] and lanes["held"] == "pod" and lanes["base_healthy"]
    assert lanes["overflow"]["transport"] == "runpod"
    assert "shh" not in str(lanes) and "rp-key" not in str(lanes)


def test_health_says_when_the_hybrid_is_off(monkeypatch):
    hybrid(monkeypatch, on=False)
    assert remote_voice.report()["lanes"] == {"hybrid": False}


# ---- voicing ahead -------------------------------------------------------

def test_voicing_ahead_runs_on_the_pod_and_never_asks_the_endpoint(monkeypatch):
    import voice_ahead

    hybrid(monkeypatch)
    monkeypatch.setattr(voice_ahead, "settings", remote_voice.settings)

    class Engine:
        keeps_audio = True
        name = RemoteChatterboxEngine.name

    assert voice_ahead.always_on(Engine())[0]
    assert asyncio.run(voice_ahead.active_worker_free(Engine()))[0] is False
    asyncio.run(voice_control.current())

    async def refuse(*a, **k):
        raise AssertionError("RunPod was asked about the endpoint")
    monkeypatch.setattr(voice_ahead, "_ask", refuse)
    ok, why = asyncio.run(voice_ahead.active_worker_free(Engine()))
    assert ok and "pod" in why


# ---- /admin --------------------------------------------------------------

def test_admin_counts_each_lane_and_the_overflows(monkeypatch):
    hybrid(monkeypatch)
    monkeypatch.setattr(voice_lanes, "settings", remote_voice.settings)
    gpu_busy.record(1800, kind="listener", lane="pod")
    gpu_busy.from_runpod({"status": "COMPLETED", "executionTime": 3_600_000,
                          "delayTime": 100})
    gpu_busy.overflow("an endpoint worker is idle")
    out = gpu_busy.report()
    today = out["days"][0]
    assert today["pod_hours"] == 0.5 and today["endpoint_hours"] == 1.0
    assert today["overflows"] == 1
    assert out["hybrid"] and out["active_workers"] == 1


def test_advice_says_when_a_second_pod_is_cheaper():
    days = [{"day": f"d{i}", "busy_hours": 30, "listener_hours": 30,
             "slow_starts": 0, "pod_hours": 20, "endpoint_hours": 13,
             "overflows": 400} for i in range(3)]
    assert "a second pod" in gpu_busy.advice(days, 1, hybrid=True)
    for d in days:
        d["endpoint_hours"] = 2
    assert "One pod carries" in gpu_busy.advice(days, 1, hybrid=True)


def test_the_switch_is_off_by_default():
    import config

    assert config.Settings().remote_voice_hybrid is False
    example = open(os.path.join(os.path.dirname(__file__), "..",
                                ".env.example")).read()
    assert "REMOTE_VOICE_HYBRID=0" in example


# ---- what the review found (§784) ---------------------------------------

def test_an_overflow_uses_up_the_idle_worker_it_was_sent_to(monkeypatch):
    hybrid(monkeypatch)
    busy_pod()
    _, lane, why = as_turn(listener(), lambda: choose(idle(1)))
    assert lane == "endpoint"
    voice_lanes.note_overflow(why)
    # Inside IDLE_SECONDS the count is not asked again: no worker is idle now.
    _, lane, _ = as_turn(listener(), lambda: choose(idle(1)))
    assert lane == "pod"


def test_an_endpoint_that_just_failed_is_not_overflowed_to(monkeypatch):
    hybrid(monkeypatch)
    busy_pod()
    voice_control.demote(voice_control._serverless(), "boom")
    _, lane, why = as_turn(listener(), lambda: choose(idle(1)))
    assert lane == "pod" and "no endpoint" in why


def test_a_failed_overflow_goes_back_to_the_pod(monkeypatch):
    hybrid(monkeypatch)

    async def overflow(pod, ask=None):
        return voice_control._serverless(), "endpoint", "a test"
    monkeypatch.setattr(voice_lanes, "choose", overflow)
    client = install(monkeypatch, FakeResponse({}, status_code=500, text="boom"),
                     audio_reply())
    pcm = as_turn(listener(), lambda: RemoteChatterboxEngine().synth("Hi.", 150))
    assert pcm == PCM
    assert "/runsync" in client.posts[0]["url"]
    assert client.posts[1]["url"] == f"{POD}/synth"
    assert voice_lanes.gate("pod")._busy == 0  # the pod's slot was given back


def test_background_work_waits_while_the_pod_is_down(monkeypatch):
    hybrid(monkeypatch)
    voice_control.demote(voice_control._pinned(), "gone")
    monkeypatch.setattr(voice_control, "recently_failed",
                        lambda key: key.startswith("http:"))
    client = install(monkeypatch, completed())
    with pytest.raises(RemoteVoiceError, match="pod is down"):
        asyncio.run(RemoteChatterboxEngine().synth("Hi.", 150))
    assert client.posts == []


def test_admin_shows_the_endpoints_size_in_the_hybrid(monkeypatch):
    hybrid(monkeypatch, remote_voice_flex_workers=2)
    monkeypatch.setattr(voice_lanes, "settings", remote_voice.settings)
    assert gpu_busy.report()["flex_workers"] == 2


def test_a_strange_delay_time_never_fails_a_chunk():
    voice_lanes.note_start("soon")
    voice_lanes.note_start(None)
    voice_lanes.note_start(90_000)
    assert list(voice_lanes._COLD) == [90.0]
