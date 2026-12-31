"""§783: the voice GPU's hours worked a day, as the worker reports them, and
what they say about the always-on workers. No network, no GPU."""
from __future__ import annotations

import asyncio
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gpu_busy  # noqa: E402
import voice_schedule  # noqa: E402

DAY = 86400
NOON = 1_764_000_000 - (1_764_000_000 % DAY) + DAY * 10 + 12 * 3600


def day_of(at):
    return time.strftime("%Y-%m-%d", time.gmtime(at))


def test_runpod_jobs_are_counted_from_their_own_times():
    gpu_busy.from_runpod({"status": "COMPLETED", "executionTime": 2500,
                          "delayTime": 300})
    gpu_busy.from_runpod({"status": "COMPLETED", "executionTime": 1500,
                          "delayTime": 70_000})
    out = gpu_busy.report()
    today = out["days"][0]
    assert today["jobs"] == 2
    assert today["busy_hours"] == round(4.0 / 3600, 3)
    assert today["slow_starts"] == 1
    assert today["max_start_wait_seconds"] == 70.0


def test_a_body_without_times_is_not_a_zero():
    gpu_busy.from_runpod({"status": "COMPLETED"})
    assert gpu_busy.report()["days"] == []


def test_listener_and_background_are_split_by_the_deadline():
    async def main():
        token = voice_schedule.CURRENT.set(voice_schedule.VoiceTurn(deadline=time.monotonic() + 5))
        gpu_busy.record(3600)
        voice_schedule.CURRENT.reset(token)
        token = voice_schedule.CURRENT.set(voice_schedule.VoiceTurn(deadline=voice_schedule.NO_DEADLINE))
        gpu_busy.record(1800)
        voice_schedule.CURRENT.reset(token)
        gpu_busy.record(1800)  # no turn at all: background
    asyncio.run(main())
    d = gpu_busy.report()["days"][0]
    assert d["listener_hours"] == 1.0 and d["background_hours"] == 1.0


def test_peak_in_flight_is_the_most_at_once():
    with gpu_busy.in_flight():
        with gpu_busy.in_flight():
            with gpu_busy.in_flight():
                pass
    with gpu_busy.in_flight():
        pass
    gpu_busy.record(1, kind="listener")
    assert gpu_busy.report()["days"][0]["peak_in_flight"] == 3


def test_counts_survive_a_flush_and_add_up():
    gpu_busy.record(1800, kind="listener", now=NOON)
    gpu_busy.flush()
    gpu_busy.record(1800, kind="listener", now=NOON)
    gpu_busy.flush()
    out = gpu_busy.report(now=NOON + 3600)
    assert out["days"][0]["listener_hours"] == 1.0


def whole_days(monkeypatch, listener_hours, active, days=7):
    import remote_voice

    monkeypatch.setattr(remote_voice, "active_workers", lambda: active)
    for i in range(1, days + 1):
        gpu_busy.record(listener_hours * 3600, kind="listener", now=NOON - i * DAY)
    return gpu_busy.report(now=NOON)


def test_advice_waits_for_a_whole_day():
    gpu_busy.record(60, kind="listener", now=NOON)
    assert "Not enough whole days" in gpu_busy.report(now=NOON)["advice"]


def test_advice_adds_a_worker_past_the_break_even(monkeypatch):
    out = whole_days(monkeypatch, listener_hours=24 + 17, active=1)
    assert "one more always-on worker" in out["advice"]


def test_advice_keeps_a_worker_short_of_the_break_even(monkeypatch):
    out = whole_days(monkeypatch, listener_hours=24 + 10, active=1)
    assert "one more" not in out["advice"]


def test_background_work_never_justifies_a_worker(monkeypatch):
    import remote_voice

    monkeypatch.setattr(remote_voice, "active_workers", lambda: 1)
    for i in range(1, 8):
        gpu_busy.record(4 * 3600, kind="listener", now=NOON - i * DAY)
        gpu_busy.record(40 * 3600, kind="background", now=NOON - i * DAY)
    assert "one more" not in gpu_busy.report(now=NOON)["advice"]


def test_advice_can_say_one_fewer(monkeypatch):
    out = whole_days(monkeypatch, listener_hours=10, active=2)
    assert "One always-on worker fewer" in out["advice"]


def test_cards_busy_is_hours_over_the_day(monkeypatch):
    out = whole_days(monkeypatch, listener_hours=12, active=1, days=1)
    assert out["days"][0]["average_cards_busy"] == 0.5


def test_admin_carries_it(monkeypatch):
    import admin_tracker

    gpu_busy.record(60, kind="listener")
    out = admin_tracker._gpu_busy(time.time())
    assert out["days"] and "advice" in out


def test_the_admin_page_draws_it():
    page = open(os.path.join(os.path.dirname(__file__), "..", "admin_ui",
                             "tracker.html")).read()
    assert 'id="gpuBusy"' in page and "drawGpu(s.gpu_busy)" in page
    assert "RunPod" not in page                                # §1035


@pytest.mark.parametrize("backend, own", (("none", False), ("remote", True)))
def test_the_gpus_hours_go_with_fams_own_voice(monkeypatch, backend, own):
    """§1035: with `VOICE_BACKEND=none` there is no card to count hours of.
    How each tap was voiced is still counted."""
    import config

    monkeypatch.setitem(config.settings.__dict__, "voice_backend", backend)
    gpu_busy.tap("myfam", "kept")
    out = gpu_busy.report()
    assert out["own_voice"] is own and out["taps"][0]["kept"] == 1


def test_remote_voice_counts_an_http_pod_call(monkeypatch):
    import remote_voice

    async def fake_http(self, payload, config, url="", token=""):
        return {"audio": ""}

    monkeypatch.setattr(remote_voice.RemoteChatterboxEngine, "_call_http", fake_http)

    class Endpoint:
        transport, url, token = "http", "http://x", ""
    asyncio.run(remote_voice.RemoteChatterboxEngine()._speak({}, None, Endpoint()))
    assert gpu_busy.report()["days"][0]["jobs"] == 1


# ---- step 4: how each tap was voiced, and prefetch voiced ahead last ----

def test_taps_are_counted_by_surface_and_outcome():
    for how in ("kept", "kept", "script", "written", "nonsense"):
        gpu_busy.tap("myfam", how)
    gpu_busy.tap("search", "written")
    taps = {t["surface"]: t for t in gpu_busy.report()["taps"]}
    assert taps["myfam"] == {"surface": "myfam", "taps": 4, "kept": 2,
                             "script": 1, "written": 1, "kept_share": 0.5}
    assert taps["search"]["written"] == 1


def test_the_pipeline_counts_a_tap_and_never_voicing_ahead():
    from pipeline import PodcastPipeline

    class Engine:
        keeps_audio = False
    p = PodcastPipeline.__new__(PodcastPipeline)
    p.ahead, p.origin = False, "dailyfam"
    p._note_tap("script")
    p.ahead = True
    p._note_tap("script")
    taps = gpu_busy.report()["taps"]
    assert taps == [{"surface": "dailyfam", "taps": 1, "kept": 0, "script": 1,
                     "written": 0, "kept_share": 0.0}]


def test_prefetched_scripts_are_voiced_ahead_after_every_edition(monkeypatch):
    import dataclasses
    import voice_ahead

    monkeypatch.setattr(voice_ahead, "settings", dataclasses.replace(
        voice_ahead.settings, voice_ahead_origins="myfam,prefetch",
        voice_ahead_scan=10))

    class Cache:
        def recent(self, limit, origin=""):
            if origin == "prefetch":
                return [{"key": "p", "origin": "prefetch", "created": 300, "current": True}]
            return [{"key": "old", "origin": "myfam", "created": 100, "current": True},
                    {"key": "new", "origin": "myfam", "created": 200, "current": True}]
    keys = [r["key"] for r in voice_ahead.candidates(Cache())]
    assert keys == ["new", "old", "p"]


def test_prefetch_is_voiced_ahead_by_default():
    import config

    assert "prefetch" in config.Settings().voice_ahead_origins.split(",")
