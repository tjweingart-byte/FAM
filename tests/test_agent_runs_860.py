"""An agent's background work counts as a run, and Hermione reads nightly (§860).

Keith's work is code - no model call - so /admin's agents panel, which
counted only model requests, said "never" for an agent that was on and
working. The task store now reports each agent's background runs and the
panel shows them. Hermione's read, until now only on the Ask Hermione
button, is also Netenyahu's nightly `pronunciation:read`: the same run over
the names she has not read, so a night with nothing new calls nothing.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import metering  # noqa: E402
import pronounce_flags as F  # noqa: E402
import voice_bank  # noqa: E402
from agents import netenyahu, tasks  # noqa: E402


# ------------------------------------------------------------ the task store
@pytest.fixture
def store(tmp_path):
    s = tasks.TaskStore(str(tmp_path / "agents.db"))
    tasks.reset(s)
    yield s
    tasks.reset(None)


def _run(s, agent, kind, key, ok=True, at=1000.0):
    s.add(agent, kind, key, {"k": key}, now=at)
    token = s.claim(f"{agent}:{kind}:{key}", now=at)
    assert token
    if ok:
        assert s.finish(f"{agent}:{kind}:{key}", now=at + 1, token=token)
    else:
        s.fail(f"{agent}:{kind}:{key}", "Boom: it broke", now=at + 1, token=token)


def test_last_runs_counts_each_agents_finished_work_and_names_the_latest(store):
    _run(store, "it", "usage", "h1", at=1000)
    _run(store, "it", "watch", "p1", at=2000)
    _run(store, "it", "tag_sync", "d1", ok=False, at=3000)
    _run(store, "housekeeper", "totals", "d1", at=500)
    store.add("it", "usage", "h2", {"k": "queued"}, now=4000)   # not run yet

    runs = store.last_runs(since=0)
    it = runs["it"]
    assert (it["runs"], it["failed"]) == (3, 1)
    assert (it["kind"], it["status"], it["at"]) == ("tag_sync", tasks.FAILED, 3001)
    assert "Boom" in it["detail"]
    assert runs["housekeeper"]["status"] == tasks.DONE
    # The week's window: older work is not this week's.
    assert set(store.last_runs(since=1500)) == {"it"}
    assert store.last_runs(since=1500)["it"]["runs"] == 2


# ------------------------------------------------------------ the panel
@pytest.fixture
def admin(monkeypatch, tmp_path, store):
    import app as appmod

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "sekrit")
    monkeypatch.setattr(appmod, "METER", metering.MeterStore(str(tmp_path / "metering.db")))
    return TestClient(appmod.app)


def test_the_panel_shows_background_work_beside_model_requests(admin, store):
    import time

    _run(store, "it", "watch", "p1", at=time.time() - 60)
    body = admin.get("/api/admin/agents", headers={"X-Admin-Token": "sekrit"}).json()
    rows = {r["role"]: r for r in body["agents"]}
    assert rows["it"]["week"]["requests"] == 0              # still no model call
    assert rows["it"]["background"]["kind"] == "watch"
    assert rows["it"]["background"]["runs"] == 1
    assert rows["pronunciation"]["background"] is None


def test_the_page_says_background_work_and_never_only_when_there_is_none():
    page = (ROOT / "admin_ui" / "tracker.html").read_text(encoding="utf-8")
    assert "r.background" in page and "'>background '" in page
    # "never" is drawn only when there is neither a model run nor background work.
    assert """(bg ? '' : '<small style="color:var(--muted)">never</small>')""" in page


# ------------------------------------------------------------ Hermione's night
@pytest.fixture
def bank(tmp_path):
    b = voice_bank.VoiceBank(str(tmp_path / "voices.db"))
    for name, say, source in (("Gemini", "JEM-ih-nye", "writer"),
                              ("Fuad", "foo-AHD", "writer"),
                              ("Emery", "EM-uh-ree", "brief")):
        assert b.learn_pronunciation(name, say, source)
    F.STATE["agent"].update(running=False, error="", done=0, total=0, flagged=0)
    return b


def _fine_for_every_name(status="ok"):
    seen = []

    async def ask(request):
        seen.append(request)
        evidence = dict(request.material)["evidence"]
        names_ = re.findall(r"^name: (.+?) \|", evidence, flags=re.M)
        value = F.Review(findings=[F.Finding(name=n, flag=False, reason="fine", why="ok")
                                   for n in names_])
        return SimpleNamespace(ok=status == "ok", status=status, reason="held by the test",
                               value=value, cost_usd=0.001)
    return ask, seen


def _may_run(monkeypatch, yes=True):
    monkeypatch.setattr(F, "agent_status", lambda: {
        "name": "Hermione", "may_run": yes, "why_not": "" if yes else "AGENTS=0"})


def test_her_read_is_on_the_nightly_schedule_after_the_morning_edition():
    assert ("pronunciation", "read", 6, "pronunciation_agent") in netenyahu.SCHEDULE
    assert F.NIGHTLY == ("pronunciation", "read")
    assert 6 not in netenyahu.EDITION_HOURS


def test_register_gives_netenyahu_her_task(monkeypatch):
    monkeypatch.setattr(netenyahu, "HANDLERS", {})
    F.register("the cache")
    assert netenyahu.HANDLERS[F.NIGHTLY] is F.nightly and F.SCRIPT_CACHE[0] == "the cache"
    src = (ROOT / "app.py").read_text()
    assert "pronounce_flags.register(SCRIPT_CACHE)" in src


def test_off_she_reads_nothing_and_calls_nothing(bank, monkeypatch):
    _may_run(monkeypatch, False)
    ask, seen = _fine_for_every_name()
    out = asyncio.run(F.nightly("t", bank=bank, ask=ask))
    assert out["read"] == 0 and out["why"] == "AGENTS=0" and seen == []
    assert bank.pronunciation_flags() == []


def test_a_night_reads_the_unread_once_and_the_next_night_calls_nothing(bank, monkeypatch):
    _may_run(monkeypatch)
    ask, seen = _fine_for_every_name()
    out = asyncio.run(F.nightly("t", bank=bank, ask=ask))
    assert out["read"] == 3 and out["flagged"] == 0 and len(seen) == 1
    assert F.STATE["agent"]["running"] is False
    again = asyncio.run(F.nightly("t", bank=bank, ask=ask))
    assert again == {"read": 0, "why": "nothing new to read"} and len(seen) == 1


def test_a_run_already_going_is_left_alone(bank, monkeypatch):
    _may_run(monkeypatch)
    F.STATE["agent"]["running"] = True
    try:
        ask, seen = _fine_for_every_name()
        out = asyncio.run(F.nightly("t", bank=bank, ask=ask))
        assert out == {"read": 0, "why": "a run is going"} and seen == []
    finally:
        F.STATE["agent"]["running"] = False


def test_a_night_she_cannot_answer_fails_the_task_and_keeps_nothing(bank, monkeypatch):
    _may_run(monkeypatch)
    ask, _seen = _fine_for_every_name(status="held")
    with pytest.raises(RuntimeError, match="Hermione stopped after 0 of 3"):
        asyncio.run(F.nightly("t", bank=bank, ask=ask))
    assert bank.pronunciation_flags() == [] and F.STATE["agent"]["running"] is False


def test_the_button_and_the_night_are_one_run(bank, monkeypatch):
    """Ask Hermione still starts the same run in the background."""
    _may_run(monkeypatch)
    ask, seen = _fine_for_every_name()

    async def press():
        queued = F.read_in_background(bank, None, ask)
        assert F.read_in_background(bank, None, ask) == 0    # one run at a time
        await asyncio.gather(*list(F._TASKS))
        return queued

    assert asyncio.run(press()) == 3 and len(seen) == 1
    assert asyncio.run(F.nightly("t", bank=bank, ask=ask))["read"] == 0
