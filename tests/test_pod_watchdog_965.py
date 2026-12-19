"""§965: the pod watchdog replaces a dead voice pod, and the worker fetches its
voice from the app. No network, no GPU, no RunPod: RunPod is a fake."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import pathlib
import sys

import dataclasses

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pod_watchdog as wd  # noqa: E402
import worker_reference  # noqa: E402
import config  # noqa: E402

T0 = 1_800_000_000.0
MIN = 60.0


class FakeRunPod:
    """RunPod's v2 pods and serverless API, as far as the watchdog uses it."""

    def __init__(self, pods=None, create_status=None):
        self.pods = {p["id"]: dict(p) for p in (pods or [])}
        self.calls: list[tuple] = []
        self.create_status = create_status or {}  # gpu -> (status, body)
        self.min_workers = 0
        self.made = 0

    async def __call__(self, method, url, key, body):
        self.calls.append((method, url.split("/v2", 1)[-1], body))
        path = url.split("/v2", 1)[-1]
        if method == "GET" and path.startswith("/pods/"):
            pod = self.pods.get(path.split("/")[2])
            return (200, pod) if pod else (404, {"detail": "not found"})
        if method == "GET" and path.startswith("/pods"):
            return 200, {"pods": list(self.pods.values()),
                         "pagination": {"hasNextPage": False}}
        if method == "POST" and path == "/pods":
            gpu = body["gpu"]["id"]
            if gpu in self.create_status:
                return self.create_status[gpu]
            self.made += 1
            pod = {"id": f"new{self.made}", "name": body["name"],
                   "status": "PROVISIONING", "gpu": {"id": gpu}}
            self.pods[pod["id"]] = pod
            return 201, pod
        if method == "DELETE" and path.startswith("/pods/"):
            self.pods.pop(path.split("/")[2], None)
            return 204, None
        if method == "PATCH" and path.startswith("/serverless/"):
            self.min_workers = body["workers"]["min"]
            return 200, {"workers": {"min": self.min_workers}}
        return 500, None

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]


def set_settings(monkeypatch, **changes):
    """`Settings` is frozen: replace it where the watchdog reads it."""
    new = dataclasses.replace(wd.settings, **changes)
    monkeypatch.setattr(wd, "settings", new)
    monkeypatch.setattr(config, "settings", new)


@pytest.fixture
def armed(monkeypatch, tmp_path):
    wd._reset_for_tests(str(tmp_path / "usage.db"))
    set_settings(monkeypatch, pod_watchdog=True, remote_voice_hybrid=True,
                 pod_template_id="tmpl1", pod_name_prefix="fam-voice",
                 pod_gpu_types="RTX 3090,RTX 4090",
                 pod_watchdog_minutes=10.0, pod_watchdog_cooldown_hours=6.0,
                 pod_bridge_hours=12.0, runpod_endpoint_id="ep1",
                 runpod_api_url="https://api.runpod.io/v2")
    monkeypatch.delenv("FAM_ENV", raising=False)
    monkeypatch.delenv("ZERO_SPEND", raising=False)
    world = {"pod_ok": False, "endpoint_ok": True, "registered": set(),
             "endpoint_min": 0, "said": []}
    monkeypatch.setattr(wd, "_api_key", lambda: "key")
    monkeypatch.setattr(wd, "pod_healthy", lambda: world["pod_ok"])
    monkeypatch.setattr(wd, "endpoint_answering", lambda: world["endpoint_ok"])
    monkeypatch.setattr(wd, "ready_registrations", lambda: world["registered"])
    monkeypatch.setattr(wd, "_endpoint_min", lambda: world["endpoint_min"])
    monkeypatch.setattr(wd, "_say", lambda kind, detail, *a, **k:
                        world["said"].append(kind))
    yield world
    wd._reset_for_tests()


def beat(fake, at):
    return asyncio.run(wd.beat(ask=fake, now=at))


def dead_old_pod():
    return {"id": "old", "name": "fam-voice", "status": "EXITED"}


def running(pod_id, ip="1.2.3.4", port=30248):
    return {"id": pod_id, "name": "fam-voice-x", "status": "RUNNING",
            "runtime": {"ports": [{"private": 8002, "public": port,
                                   "type": "tcp", "ip": ip}]}}


# ---- off means nothing ---------------------------------------------------

def test_off_writes_nothing(armed, monkeypatch):
    set_settings(monkeypatch, pod_watchdog=False)
    fake = FakeRunPod([dead_old_pod()])
    for i in range(30):
        beat(fake, T0 + i * MIN)
    assert fake.calls == []


def test_hybrid_off_means_no_pod_to_keep(armed, monkeypatch):
    set_settings(monkeypatch, remote_voice_hybrid=False)
    fake = FakeRunPod([dead_old_pod()])
    assert "hybrid is off" in beat(fake, T0)
    assert fake.calls == []


def test_staging_never_spends(armed, monkeypatch):
    monkeypatch.setenv("FAM_ENV", "staging")
    fake = FakeRunPod([dead_old_pod()])
    for i in range(30):
        beat(fake, T0 + i * MIN)
    assert fake.calls == []


def test_no_template_does_nothing(armed, monkeypatch):
    set_settings(monkeypatch, pod_template_id="")
    fake = FakeRunPod([dead_old_pod()])
    assert "POD_TEMPLATE_ID" in beat(fake, T0)
    assert fake.calls == []


# ---- the two witnesses ---------------------------------------------------

def test_a_healthy_pod_is_left_alone(armed):
    armed["pod_ok"] = True
    fake = FakeRunPod([running("old")])
    for i in range(30):
        beat(fake, T0 + i * MIN)
    assert fake.writes() == []


def test_gone_less_than_the_window_does_nothing(armed):
    fake = FakeRunPod([dead_old_pod()])
    for i in range(10):  # minutes 0..9
        beat(fake, T0 + i * MIN)
    assert fake.writes() == []


def test_this_servers_network_is_not_the_pod(armed):
    # RunPod says the pod runs; neither it nor the endpoint answers from here.
    armed["endpoint_ok"] = False
    fake = FakeRunPod([running("old")])
    for i in range(30):
        said = beat(fake, T0 + i * MIN)
    assert "network" in said
    assert fake.writes() == []


def test_a_pod_still_starting_is_given_time(armed):
    starting = {"id": "fresh", "name": "fam-voice", "status": "STARTING",
                "createdAt": "2027-01-15T08:00:00Z"}
    fake = FakeRunPod([starting])
    for i in range(15):
        beat(fake, wd._started(starting) + i * MIN)
    assert fake.writes() == []


def test_runpod_unreadable_does_nothing(armed):
    async def broken(method, url, key, body):
        return 503, None
    for i in range(30):
        said = asyncio.run(wd.beat(ask=broken, now=T0 + i * MIN))
    assert "could not be read" in said


# ---- the replacement -----------------------------------------------------

def test_a_dead_pod_is_replaced_and_retired_only_after_the_new_one_answers(armed):
    fake = FakeRunPod([dead_old_pod()])
    for i in range(11):
        beat(fake, T0 + i * MIN)
    # Bridged and created, the old pod untouched.
    assert fake.min_workers == 1
    assert "new1" in fake.pods and "old" in fake.pods
    create = [c for c in fake.calls if c[0] == "POST"][0][2]
    assert create["templateId"] == "tmpl1"
    assert create["gpu"] == {"id": "RTX 3090", "count": 1}
    assert create["cloud"] == "SECURE"
    assert create["name"].startswith("fam-voice")
    # Running but not yet registered: the old pod stays.
    fake.pods["new1"] = running("new1")
    beat(fake, T0 + 15 * MIN)
    assert "old" in fake.pods
    # Registered ready at the address RunPod lists: retire, lower the bridge.
    armed["registered"] = {("1.2.3.4", 30248)}
    said = beat(fake, T0 + 16 * MIN)
    assert said == "replaced by new1"
    assert "old" not in fake.pods and "new1" in fake.pods
    assert fake.min_workers == 0
    assert "pod replaced" in armed["said"]


def test_the_next_gpu_is_tried_when_one_has_no_capacity(armed):
    fake = FakeRunPod([dead_old_pod()],
                      create_status={"RTX 3090": (400, {"detail": "no capacity"})})
    for i in range(11):
        beat(fake, T0 + i * MIN)
    assert fake.pods["new1"]["gpu"]["id"] == "RTX 4090"


def test_no_capacity_anywhere_creates_nothing_and_retries_later(armed):
    full = (400, {"detail": "no capacity"})
    fake = FakeRunPod([dead_old_pod()],
                      create_status={"RTX 3090": full, "RTX 4090": full})
    for i in range(11):
        beat(fake, T0 + i * MIN)
    assert "could not replace the pod" in armed["said"]
    posts = lambda: len([c for c in fake.calls if c[0] == "POST"])  # noqa: E731
    assert posts() == 2
    for i in range(11, 40):  # inside RETRY_MINUTES: no new attempts
        beat(fake, T0 + i * MIN)
    assert posts() == 2
    beat(fake, T0 + 41 * MIN)
    assert posts() == 4


def test_a_refused_key_does_not_try_every_gpu(armed):
    fake = FakeRunPod([dead_old_pod()],
                      create_status={"RTX 3090": (403, {"detail": "scope"})})
    for i in range(11):
        beat(fake, T0 + i * MIN)
    assert len([c for c in fake.calls if c[0] == "POST"]) == 1


def test_never_a_third_pod(armed):
    fake = FakeRunPod([dead_old_pod(),
                       {"id": "other", "name": "fam-voice-2", "status": "EXITED"}])
    for i in range(30):
        beat(fake, T0 + i * MIN)
    assert not [c for c in fake.calls if c[0] == "POST"]
    assert "not replacing (two pods exist)" in armed["said"]


def test_pods_without_the_prefix_are_never_touched(armed):
    fake = FakeRunPod([dead_old_pod(),
                       {"id": "jupyter", "name": "my-notebook", "status": "RUNNING"}])
    for i in range(11):
        beat(fake, T0 + i * MIN)
    fake.pods["new1"] = running("new1")
    armed["registered"] = {("1.2.3.4", 30248)}
    beat(fake, T0 + 12 * MIN)
    assert "jupyter" in fake.pods
    assert not any(c[0] == "DELETE" and "jupyter" in c[1] for c in fake.calls)


def test_one_replacement_per_cooldown_and_it_survives_a_restart(armed):
    fake = FakeRunPod([dead_old_pod()])
    for i in range(11):
        beat(fake, T0 + i * MIN)
    fake.pods["new1"] = running("new1")
    armed["registered"] = {("1.2.3.4", 30248)}
    beat(fake, T0 + 12 * MIN)
    # The new pod dies an hour later; this server restarted in between.
    wd._LAST.update(at=0.0, said="", state={})
    fake.pods["new1"]["status"] = "EXITED"
    armed["registered"] = set()
    for i in range(60, 100):
        beat(fake, T0 + i * MIN)
    assert len([c for c in fake.calls if c[0] == "POST"]) == 1
    assert "not replacing (cooldown)" in armed["said"]


def test_a_new_pod_that_never_answers_is_terminated(armed):
    fake = FakeRunPod([dead_old_pod()])
    for i in range(11):
        beat(fake, T0 + i * MIN)
    fake.pods["new1"] = running("new1")  # running, never registers
    for i in range(11, 45):
        beat(fake, T0 + i * MIN)
    assert "new1" not in fake.pods
    assert "old" in fake.pods  # the owner's pod is never ended by a failure
    assert "replacement failed" in armed["said"]


def test_a_new_pod_in_error_is_abandoned(armed):
    fake = FakeRunPod([dead_old_pod()])
    for i in range(11):
        beat(fake, T0 + i * MIN)
    fake.pods["new1"]["status"] = "ERROR"
    assert beat(fake, T0 + 12 * MIN) == "abandoned new1"


def test_the_bridge_is_lowered_when_the_old_pod_comes_back(armed):
    full = (400, {"detail": "no capacity"})
    fake = FakeRunPod([dead_old_pod()],
                      create_status={"RTX 3090": full, "RTX 4090": full})
    for i in range(11):
        beat(fake, T0 + i * MIN)
    assert fake.min_workers == 1
    armed["pod_ok"] = True
    beat(fake, T0 + 12 * MIN)
    assert fake.min_workers == 0


def test_the_bridge_never_outlives_its_hours(armed):
    full = (400, {"detail": "no capacity"})
    fake = FakeRunPod([dead_old_pod()],
                      create_status={"RTX 3090": full, "RTX 4090": full})
    for i in range(11):
        beat(fake, T0 + i * MIN)
    assert fake.min_workers == 1
    beat(fake, T0 + 13 * 3600)
    assert fake.min_workers == 0
    assert "gave up keeping the endpoint warm" in armed["said"]
    for i in range(1, 10):  # later retries never warm it again
        beat(fake, T0 + 13 * 3600 + i * 31 * MIN)
    assert fake.min_workers == 0


def test_a_refused_lowering_is_said_once_not_every_beat(armed):
    full = (400, {"detail": "no capacity"})
    fake = FakeRunPod([dead_old_pod()],
                      create_status={"RTX 3090": full, "RTX 4090": full})
    for i in range(11):
        beat(fake, T0 + i * MIN)
    assert fake.min_workers == 1
    real = fake.__call__

    async def refuse_patch(method, url, key, body):
        if method == "PATCH":
            fake.calls.append((method, url, body))
            return 403, {"detail": "forbidden"}
        return await real(method, url, key, body)

    for i in range(10):  # the bridge expired; every beat tries to lower it
        asyncio.run(wd.beat(ask=refuse_patch, now=T0 + 13 * 3600 + i * MIN))
    assert armed["said"].count("could not lower the endpoint") == 1
    assert armed["said"].count("gave up keeping the endpoint warm") == 1
    assert wd.load().get("bridge_raised_at")  # still owed: tried again later
    beat(fake, T0 + 14 * 3600)  # RunPod takes it now
    assert fake.min_workers == 0
    assert not wd.load().get("bridge_raised_at")


def test_an_owner_set_active_worker_is_never_lowered(armed):
    armed["endpoint_min"] = 1  # the owner raised it in the console
    fake = FakeRunPod([dead_old_pod()])
    for i in range(11):
        beat(fake, T0 + i * MIN)
    fake.pods["new1"] = running("new1")
    armed["registered"] = {("1.2.3.4", 30248)}
    beat(fake, T0 + 12 * MIN)
    assert not [c for c in fake.calls if c[0] == "PATCH"]


def test_an_unknown_address_ends_nothing_and_asks_the_owner(armed):
    fake = FakeRunPod([dead_old_pod()])
    for i in range(11):
        beat(fake, T0 + i * MIN)
    fake.pods["new1"] = {"id": "new1", "name": "fam-voice-x", "status": "RUNNING"}
    armed["pod_ok"] = True
    for i in range(11, 30):
        beat(fake, T0 + i * MIN)
    assert "old" in fake.pods
    assert "check the old pod" in armed["said"]


def test_the_report_has_no_secret(armed):
    fake = FakeRunPod([dead_old_pod()])
    beat(fake, T0)
    text = json.dumps(wd.report())
    assert "key" not in text.lower().replace("keep", "")


def test_this_is_the_only_module_that_writes_to_runpod():
    root = pathlib.Path(__file__).resolve().parent.parent
    for name in ("runpod_endpoint.py", "voice_control.py", "voice_lanes.py",
                 "remote_voice.py"):
        source = (root / name).read_text(encoding="utf-8")
        assert '"PATCH"' not in source and '"DELETE"' not in source, name


# ---- the voice for a new pod ---------------------------------------------

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64
CLEARED = {"consent": "yes", "commercial_use": "yes",
           "synthetic_voice_cleared": "yes"}


@pytest.fixture
def ref_store(tmp_path):
    worker_reference._reset_for_tests(str(tmp_path / "bank.db"))
    yield
    worker_reference._reset_for_tests()


def test_the_app_keeps_only_the_three_answers(ref_store):
    rights = dict(CLEARED, speaker="Someone Real", email="x@example.com")
    worker_reference.store("reference_3.wav", WAV, rights)
    ref = worker_reference.get()
    assert ref.recording == WAV
    assert ref.sha256 == hashlib.sha256(WAV).hexdigest()
    assert set(ref.rights) == {"consent", "commercial_use",
                               "synthetic_voice_cleared", "reference", "note"}
    assert "Someone" not in json.dumps(ref.rights)


@pytest.mark.parametrize("name, data, rights, pinned, says", [
    ("reference_3.wav", WAV, dict(CLEARED, consent="no"), "", "consent"),
    ("reference_3.wav", b"not a wav file at all", CLEARED, "", "not a WAV"),
    ("../etc/x.sh", WAV, CLEARED, "", "plain .wav"),
    ("reference_3.wav", WAV, CLEARED, "0" * 64, "FINGERPRINT"),
])
def test_the_app_refuses(ref_store, name, data, rights, pinned, says):
    with pytest.raises(worker_reference.ReferenceError_, match=says):
        worker_reference.store(name, data, rights, pinned)
    assert worker_reference.get() is None


def _answer(data=WAV, sha=None):
    return 200, {"name": "reference_3.wav",
                 "sha256": sha or hashlib.sha256(data).hexdigest(),
                 "recording": base64.b64encode(data).decode(),
                 "rights": dict(CLEARED, reference="reference_3.wav")}


@pytest.fixture
def worker_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FAM_APP_URL", "https://app.example")
    monkeypatch.setenv("VOICE_REGISTRY_TOKEN", "shh")
    monkeypatch.delenv("VOICE_REFERENCE_FINGERPRINT", raising=False)
    return tmp_path / "voices" / "reference_3.wav"


def test_a_worker_with_no_voice_fetches_it(worker_env):
    from voice_worker import reference

    seen = {}

    def get(url, headers):
        seen.update(url=url, auth=headers["Authorization"])
        return _answer()
    said = reference.fetch_if_missing(get=get, target=worker_env)
    assert said.startswith("fetched")
    assert worker_env.read_bytes() == WAV
    rights = json.loads(worker_env.with_suffix(".rights.json").read_text())
    assert rights["synthetic_voice_cleared"] == "yes"
    assert seen == {"url": "https://app.example/api/voice/reference",
                    "auth": "Bearer shh"}


def test_a_worker_with_a_voice_asks_nothing(worker_env):
    from voice_worker import reference

    worker_env.parent.mkdir(parents=True)
    worker_env.write_bytes(b"mine")
    said = reference.fetch_if_missing(get=lambda *a: pytest.fail("asked"),
                                      target=worker_env)
    assert said.startswith("skipped")
    assert worker_env.read_bytes() == b"mine"


@pytest.mark.parametrize("answer, fingerprint, says", [
    (_answer(sha="0" * 64), "", "does not match"),
    (_answer(), "f" * 64, "FINGERPRINT"),
    ((404, {"detail": "No reference"}), "", "404"),
])
def test_a_worker_refuses_a_wrong_answer(worker_env, monkeypatch, answer,
                                         fingerprint, says):
    from voice_worker import reference

    if fingerprint:
        monkeypatch.setenv("VOICE_REFERENCE_FINGERPRINT", fingerprint)
    said = reference.fetch_if_missing(get=lambda *a: answer, target=worker_env)
    assert said.startswith("not fetched") and says in said
    assert not worker_env.exists()


def test_a_worker_with_no_app_starts_as_before(worker_env, monkeypatch):
    from voice_worker import reference

    monkeypatch.delenv("FAM_APP_URL")
    said = reference.fetch_if_missing(get=lambda *a: pytest.fail("asked"),
                                      target=worker_env)
    assert said.startswith("skipped")
