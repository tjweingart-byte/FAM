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
