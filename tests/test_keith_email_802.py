"""Keith's email guardrails (§802). The owner, 2026-12-07: "Keith shouldn't
be so reactive, emails are flooding the inbox of admin@familiarize.net from
keith. Put up guardrails so that when an email comes from keith it is
necessary."

Pinned: an urgent incident is emailed only once it has lasted
`EMAIL_AFTER_OPEN_SECONDS` and was found in the latest round, so a blip that
clears sends nothing; a cause that flaps is emailed once a day at most, and
the clock for that survives the reopening that rewrites its row; whatever is
due in one round is one email; Keith sends at most `EMAILS_PER_DAY` a day,
and what that holds back goes in the first email the window allows; a
warning is never emailed; and every held alert stays open on the pop-up,
with the reason it was not emailed.
"""
from __future__ import annotations

import dataclasses

import pytest

import incidents as INC
import mail
import pipeline_errors as PE
import provider_usage
import usage_monitors as UM

T0 = 1_790_000_000.0
LATER = INC.EMAIL_AFTER_OPEN_SECONDS


@pytest.fixture
def stores(tmp_path):
    PE.reset(PE.ErrorStore(str(tmp_path / "e.db")))
    INC.reset(INC.IncidentStore(str(tmp_path / "e.db")))
    provider_usage.reset(provider_usage.UsageStore(str(tmp_path / "u.db")))
    yield
    INC.reset()


@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setattr(INC, "_settings", lambda: dataclasses.replace(
        __import__("config").settings, it_alert_email="admin@familiarize.net"))
    monkeypatch.setattr(mail, "status", lambda: {"available": True, "reason": ""})
    box = []
    monkeypatch.setattr(mail, "send", lambda to, subject, body: box.append(
        (to, subject, body)) or True)
    return box


def levels(monkeypatch, **figures):
    """Render figures by name at a level each ("ok" leaves it out)."""
    monkeypatch.setattr(UM, "report", lambda *a, **k: {"services": [{
        "service": "render", "ok": True, "figures": [{
            "name": name, "value": 0.97, "unit": "GB", "limit": 1.0,
            "share": 0.97, "projected": None, "level": level,
            "limit_source": "its disk", "next": "grow the disk"}
            for name, level in figures.items() if level != "ok"]}]})


def test_a_blip_that_clears_is_never_emailed_but_is_on_the_pop_up(stores, sent, monkeypatch):
    levels(monkeypatch, disk="urgent")
    INC.watch(T0)
    assert [r["cause"] for r in INC.report(T0)["open"]] == ["usage:render:disk"]
    levels(monkeypatch, disk="ok")
    INC.watch(T0 + 300)
    INC.watch(T0 + LATER)
    INC.watch(T0 + 3 * LATER)
    assert sent == []


def test_an_urgent_incident_that_lasts_is_emailed_once(stores, sent, monkeypatch):
    levels(monkeypatch, disk="urgent")
    INC.watch(T0)
    held = INC.email_report(T0 + 1)["held"]
    assert "emailed if it lasts" in held["usage:render:disk"]
    INC.watch(T0 + LATER)
    for k in range(1, 12):
        INC.watch(T0 + LATER + 300 * k)
    assert len(sent) == 1 and "lasted 10 minutes" in sent[0][2]


def test_a_flapping_cause_is_emailed_once_a_day(stores, sent, monkeypatch):
    # The flood: urgent, clear, urgent again, every few rounds all day.
    t = T0
    for _ in range(40):
        levels(monkeypatch, disk="urgent")
        INC.watch(t)
        INC.watch(t + LATER)
        levels(monkeypatch, disk="ok")
        INC.watch(t + LATER + 300)
        t += 1800
    assert len(sent) == 1
    reopened = INC.store().get("usage:render:disk")
    assert reopened["reopened"] >= 39                          # the pop-up still says so
    levels(monkeypatch, disk="urgent")
    INC.watch(T0 + LATER + INC.EMAIL_SAME_CAUSE_SECONDS)
    INC.watch(T0 + 2 * LATER + INC.EMAIL_SAME_CAUSE_SECONDS)
    assert len(sent) == 2


def test_everything_due_in_a_round_is_one_email(stores, sent, monkeypatch):
    levels(monkeypatch, disk="urgent", memory="urgent", bandwidth="urgent")
    INC.watch(T0)
    assert sorted(INC.watch(T0 + LATER)["emailed"]) == [
        "usage:render:bandwidth", "usage:render:disk", "usage:render:memory"]
    assert len(sent) == 1
    subject, body = sent[0][1], sent[0][2]
    assert subject.startswith("[FAM urgent] 3 problems:")
    assert body.count("Needed from you:") == 3


def test_keith_sends_at_most_four_a_day_and_the_rest_wait(stores, sent, monkeypatch):
    names = [f"disk{i}" for i in range(INC.EMAILS_PER_DAY + 2)]
    t = T0
    for name in names:                       # a new urgent cause every hour
        levels(monkeypatch, **{n: "urgent" for n in names[:names.index(name) + 1]})
        INC.watch(t)
        INC.watch(t + LATER)
        t += 3600
    assert len(sent) == INC.EMAILS_PER_DAY
    last = f"usage:render:{names[-1]}"
    assert "emails for the last 24 hours are used" in INC.email_report(t)["held"][last]
    assert INC.store().get(last)["closed_at"] is None          # still on the pop-up
    INC.watch(T0 + LATER + 86400 + 1)        # the first email leaves the window
    assert len(sent) == INC.EMAILS_PER_DAY + 1
    assert names[-1] in sent[-1][2] and names[-2] in sent[-1][2]
    assert "2 problems" in sent[-1][1]


def test_a_warning_is_never_emailed(stores, sent, monkeypatch):
    levels(monkeypatch, disk="warn")
    for k in range(10):
        INC.watch(T0 + 300 * k)
    assert sent == []


def test_a_reopening_cannot_forget_the_send_log(stores, sent, monkeypatch):
    levels(monkeypatch, disk="urgent")
    INC.watch(T0)
    INC.watch(T0 + LATER)
    INC.store().clear()                      # the rows go; the log does not
    INC.watch(T0 + 2 * LATER)
    INC.watch(T0 + 3 * LATER)
    assert len(sent) == 1
    assert [e["causes"] for e in INC.store().emails_since(0)] == [["usage:render:disk"]]


def test_the_admin_route_says_what_was_held(stores, monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "sekrit")
    levels(monkeypatch, disk="urgent")
    INC.watch()
    body = TestClient(appmod.app).get("/api/admin/incidents",
                                      headers={"X-Admin-Token": "sekrit"}).json()
    assert body["email"]["per_day"] == INC.EMAILS_PER_DAY
    assert "usage:render:disk" in body["email"]["held"]
