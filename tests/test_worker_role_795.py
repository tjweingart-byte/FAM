"""§795: the background jobs on a worker of their own (`worker_role.py`).

Production's one processor served listeners and every loop FAM runs; at 100%
it answered nobody. `FAM_ROLE=web` leaves `WORKER_LOOPS` to a `fam-worker`
service started with `FAM_ROLE=worker`; unset, one process does everything.
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import worker_role as WR  # noqa: E402
from config import settings  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _role(monkeypatch, value):
    import dataclasses
    monkeypatch.setattr(WR, "settings", dataclasses.replace(settings, fam_role=value))


def test_all_runs_everything(monkeypatch):
    _role(monkeypatch, "all")
    assert WR.runs_here("agents") and WR.runs_here("gdelt") and WR.serves_listeners()


def test_web_and_worker_split_the_loops(monkeypatch):
    _role(monkeypatch, "web")
    assert not any(WR.runs_here(n) for n in WR.WORKER_LOOPS)
    for stays in ("gdelt", "stories", "daily_edition", "rails_edition", "watch",
                  "push", "voice_ahead", "voice_supervise"):
        assert WR.runs_here(stays)
    assert WR.serves_listeners()
    _role(monkeypatch, "worker")
    assert all(WR.runs_here(n) for n in WR.WORKER_LOOPS)
    assert not WR.runs_here("gdelt") and not WR.runs_here("stories")
    assert not WR.serves_listeners()


def test_an_unknown_role_is_all(monkeypatch):
    _role(monkeypatch, "banana")
    assert WR.role() == "all"


def test_every_worker_loop_is_asked_about_in_the_lifespan():
    src = open(os.path.join(ROOT, "app.py")).read()
    asked = set(re.findall(r'worker_role\.runs_here\("([a-z_]+)"\)', src))
    assert WR.WORKER_LOOPS <= asked


def test_heartbeat_round_trip_and_staleness(monkeypatch, tmp_path):
    WR.reset(WR.BeatStore(str(tmp_path / "worker.db")))
    try:
        _role(monkeypatch, "web")
        assert WR.report(now=1000.0)["worker"]["alive"] is False
        WR.store().beat("worker", 1000.0, "abc123", {"weather": "boom"})
        alive = WR.report(now=1030.0)["worker"]
        assert alive["alive"] and alive["build"] == "abc123"
        assert alive["stopped_loops"] == {"weather": "boom"}
        stale = WR.report(now=1000.0 + WR.STALE_SECONDS + 1)["worker"]
        assert stale["alive"] is False and "not running" in stale["why"]
        _role(monkeypatch, "all")
        assert "worker" not in WR.report()
    finally:
        WR.reset(None)


def test_render_runs_a_worker_with_fams_keys():
    import yaml
    fam = {s["name"]: s for s in yaml.safe_load(open(os.path.join(ROOT, "render.yaml")))["services"]}["fam"]
    # Its own Blueprint: fam was made by hand, so render.yaml is no instance.
    services = yaml.safe_load(open(os.path.join(ROOT, "render-worker.yaml")))["services"]
    assert [s["name"] for s in services] == ["fam-worker"]
    worker = services[0]
    assert worker["type"] == "worker" and worker["branch"] == fam["branch"]
    assert worker["autoDeploy"] is False
    env = {e["key"]: e for e in worker["envVars"]}
    assert env["FAM_ROLE"]["value"] == "worker"
    assert {e["key"]: e.get("value") for e in fam["envVars"]}["FAM_ROLE"] == "web"
    # Every other value is read from fam - and only keys fam has, or the
    # Blueprint does not sync.
    assert all(e["fromService"] == {"type": "web", "name": "FAM", "envVarKey": k}
               for k, e in env.items() if k != "FAM_ROLE")
    for needed in ("DATABASE_URL", "ANTHROPIC_API_KEY", "AGENTS", "FAM_ENV",
                   "R2_SECRET_ACCESS_KEY", "SMTP_PASSWORD", "TWILIO_FROM"):
        assert needed in env, needed


# ---------------------------------------------- §844: the worker follows fam
import asyncio  # noqa: E402

import spend_guard  # noqa: E402

SHA = "9c2aff7d570d59eed23061fb25c5bfc6713bfd00"
HOOK = "https://api.render.com/deploy/srv-abc?key=secret123"


def _follow_setup(monkeypatch, tmp_path, hook=HOOK, zero_spend=False):
    _role(monkeypatch, "web")
    WR.reset(WR.BeatStore(str(tmp_path / "worker.db")))
    monkeypatch.setattr(WR, "_hook", lambda: hook)
    monkeypatch.setattr(spend_guard, "enabled", lambda: zero_spend)
    asked = []

    async def post(url):
        asked.append(url)
        return 200
    return asked, post


def _run(post, commit=SHA):
    return asyncio.run(WR.follow_web(commit, delay=0, post=post, clock=lambda: 5.0))


def test_a_new_build_asks_render_for_the_worker_at_its_own_commit(monkeypatch, tmp_path):
    asked, post = _follow_setup(monkeypatch, tmp_path)
    try:
        WR.store().beat("worker", 1.0, "bab9118", {})
        out = _run(post)
        assert asked == [HOOK + "&ref=" + SHA]
        assert out["state"] == "asked Render to deploy fam-worker at 9c2aff7"
        assert out["was"] == "bab9118"
        assert WR.report(now=2.0)["follow"]["state"] == out["state"]
        assert WR.report(now=2.0)["worker"]["in_step"] is False
    finally:
        WR.reset(None)


def test_once_per_commit_whatever_the_answer(monkeypatch, tmp_path):
    asked, _ = _follow_setup(monkeypatch, tmp_path)

    async def refused(url):
        asked.append(url)
        return 500
    try:
        WR.store().beat("worker", 1.0, "bab9118", {})
        assert "HTTP 500" in _run(refused)["state"]
        again = _run(refused)
        assert len(asked) == 1, "a failed deploy is never retried in a loop"
        assert again["state"].startswith("already asked for 9c2aff7")
        assert "HTTP 500" in again["state"]
    finally:
        WR.reset(None)


def test_a_worker_already_in_step_is_left_alone(monkeypatch, tmp_path):
    asked, post = _follow_setup(monkeypatch, tmp_path)
    try:
        WR.store().beat("worker", 1.0, SHA[:7], {})
        assert _run(post)["state"].startswith("in step")
        assert asked == []
        assert WR.report(now=2.0)["worker"]["in_step"] is True
    finally:
        WR.reset(None)


def test_no_heartbeat_still_moves_the_worker(monkeypatch, tmp_path):
    asked, post = _follow_setup(monkeypatch, tmp_path)
    try:
        assert _run(post)["state"].startswith("asked")
        assert len(asked) == 1
    finally:
        WR.reset(None)


def test_what_never_asks(monkeypatch, tmp_path):
    asked, post = _follow_setup(monkeypatch, tmp_path, hook="")
    try:
        assert _run(post)["state"] == "off: WORKER_DEPLOY_HOOK is not set"
        monkeypatch.setattr(WR, "_hook", lambda: "https://evil.example/deploy/x?key=k")
        out = _run(post)
        assert out["state"].startswith("off:") and "key=k" not in out["state"]
        monkeypatch.setattr(WR, "_hook", lambda: "https://api.render.com/v1/services")
        assert "not a deploy hook" in _run(post)["state"]
        monkeypatch.setattr(WR, "_hook", lambda: HOOK)
        assert _run(post, commit="unknown")["state"] == "off: this build's commit is unknown"
        monkeypatch.setattr(spend_guard, "enabled", lambda: True)
        assert "zero-spend" in _run(post)["state"]
        monkeypatch.setattr(spend_guard, "enabled", lambda: False)
        _role(monkeypatch, "worker")
        assert _run(post)["state"].startswith("off: only fam")
        assert asked == []
    finally:
        WR.reset(None)


def test_an_unreachable_render_is_reported_and_never_raises(monkeypatch, tmp_path):
    _, _ = _follow_setup(monkeypatch, tmp_path)

    async def down(url):
        raise OSError("no route")
    try:
        assert _run(down)["state"] == "could not reach Render: OSError"
    finally:
        WR.reset(None)


def test_fam_follows_and_staging_never_holds_the_hook():
    import yaml
    fam = {s["name"]: s for s in yaml.safe_load(open(os.path.join(ROOT, "render.yaml")))["services"]}["fam"]
    assert {"key": "WORKER_DEPLOY_HOOK", "sync": False} in fam["envVars"]
    assert fam["autoDeploy"] is False, "fam itself still deploys by hand (§762)"
    assert "WORKER_DEPLOY_HOOK" in spend_guard.PAID_CREDENTIALS
    src = open(os.path.join(ROOT, "app.py")).read()
    assert "worker_role.follow_web(" in src
