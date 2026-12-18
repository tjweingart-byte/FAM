"""§963 - Phase 6 of the sign-up streamlining: measure.

`invites.FirstRun` gains two stamps inside the app, "Who are you?" saved
(`/api/me`) and the topics saved (`/api/preferences` with a list), so the
waitlist admin's funnel shows where people stop between first open and first
listen; and the admin can mark when a release reached people, so the funnel
compares the let-in accounts before and after each.
"""
from __future__ import annotations

import os
import sys
import time

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import invites as invites_mod
from test_entry_phase2 import _member, _signed_in, world  # noqa: F401 - the fixture
from test_invite_phase3 import HOUR, _let_in

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_steps_are_in_order():
    assert invites_mod.FIRST_RUN_STEPS == ("opened", "profile_saved", "topics_saved",
                                           "listen_started", "listen_completed")


def test_who_are_you_and_the_topics_are_stamped_once(world):
    user = _member(world, "a@fam.test", "A", "adalove")
    c = _signed_in("a@fam.test")
    assert c.post("/api/me", json={"name": "Ada", "handle": "adalove"}).status_code == 200
    first = world.FIRST_RUN.get(user)["profile_saved_at"]
    assert first > 0
    # Edit profile later moves nothing.
    c.post("/api/me", json={"name": "Ada L", "handle": "adalove"})
    assert world.FIRST_RUN.get(user)["profile_saved_at"] == first
    # An empty list is not the topics step.
    assert c.post("/api/preferences", json={"topics": []}).status_code == 200
    assert world.FIRST_RUN.get(user)["topics_saved_at"] == 0
    assert c.post("/api/preferences", json={"topics": ["nfl"]}).status_code == 200
    saved = world.FIRST_RUN.get(user)["topics_saved_at"]
    assert saved > 0
    c.post("/api/preferences", json={"topics": ["nfl", "nba"]})
    assert world.FIRST_RUN.get(user)["topics_saved_at"] == saved


def test_a_guest_name_stamps_nothing(world):
    guest = TestClient(world.app)
    user = guest.get("/api/auth/me").json().get("user_id", "")
    guest.post("/api/me", json={"name": "Guest", "handle": "guestly"})
    assert not user or world.FIRST_RUN.get(user) is None


def test_an_older_table_is_widened(tmp_path):
    import accounts as accounts_mod
    acc = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    acc._conn().execute("CREATE TABLE first_run (user_id TEXT PRIMARY KEY,"
                        " opened_at REAL NOT NULL DEFAULT 0,"
                        " listen_started_at REAL NOT NULL DEFAULT 0,"
                        " listen_completed_at REAL NOT NULL DEFAULT 0)")
    acc._conn().execute("INSERT INTO first_run VALUES ('u', 100, 500, 900)")
    before = time.time()
    store = invites_mod.FirstRun(acc)
    assert store.get("u") == {"opened_at": 100, "profile_saved_at": 0, "topics_saved_at": 0,
                              "listen_started_at": 500, "listen_completed_at": 900}
    # When the two began is written once, at first boot of this code.
    begun = store.steps_since()
    assert begun >= before
    assert invites_mod.FirstRun(acc).steps_since() == begun
    store.stamp("u", "topics_saved", at=700)
    assert store.get("u")["topics_saved_at"] == 700
    assert store.counts()["topics_saved"] == 1


def test_releases_are_marked_moved_and_unmarked(world):
    fr = world.FIRST_RUN
    assert fr.mark_release("  Build 41:  phases 1-2 ", 2000) == "Build 41: phases 1-2"
    fr.mark_release("Build 40", 1000)
    assert [r["label"] for r in fr.releases()] == ["Build 40", "Build 41: phases 1-2"]
    fr.mark_release("Build 40", 3000)  # the same label moves
    assert [r["label"] for r in fr.releases()] == ["Build 41: phases 1-2", "Build 40"]
    assert fr.unmark_release("Build 40") == 1
    assert [r["label"] for r in fr.releases()] == ["Build 41: phases 1-2"]


def test_the_funnel_compares_before_and_after_each_release(world, monkeypatch):
    monkeypatch.setattr(world, "_require_admin", lambda request: None)
    now = time.time()
    monkeypatch.setattr(world.FIRST_RUN, "since", lambda: now - 100 * HOUR)
    monkeypatch.setattr(world.FIRST_RUN, "steps_since", lambda: now - 60 * HOUR)
    # Before the release: two let in, one listened 6 hours after opening.
    _let_in(world, "ann", at=now - 80 * HOUR)
    world.FIRST_RUN.stamp("ann", "opened", at=now - 79 * HOUR)
    world.FIRST_RUN.stamp("ann", "listen_started", at=now - 73 * HOUR)
    _let_in(world, "bob", at=now - 70 * HOUR)
    # After it: two let in, both saved who they are, one listened in 1 hour.
    _let_in(world, "cat", at=now - 20 * HOUR)
    for step, h in (("opened", 19), ("profile_saved", 19), ("topics_saved", 18.5),
                    ("listen_started", 18)):
        world.FIRST_RUN.stamp("cat", step, at=now - h * HOUR)
    _let_in(world, "dan", at=now - 10 * HOUR)
    world.FIRST_RUN.stamp("dan", "opened", at=now - 9 * HOUR)
    world.FIRST_RUN.stamp("dan", "profile_saved", at=now - 9 * HOUR)
    world.FIRST_RUN.mark_release("Build 41", now - 30 * HOUR)

    c = TestClient(world.app)
    body = c.get("/api/admin/waitlist/funnel").json()
    before, after = body["releases"]["windows"]
    assert before["label"] == "Before the first release marked"
    assert (before["let_in"], before["listen_started"], before["listen_pct"]) == (2, 1, 50)
    assert before["median_open_to_listen_hours"] == 6.0
    # Let in before the two steps began: not counted for them.
    assert before["inside_of"] == 0 and before["profile_pct"] is None
    assert after["label"] == "Build 41" and after["to"] is None
    assert (after["let_in"], after["profile_saved"], after["topics_saved"]) == (2, 2, 1)
    assert (after["profile_pct"], after["topics_pct"], after["listen_pct"]) == (100, 50, 50)
    assert after["median_open_to_listen_hours"] == 1.0
    rows = {r["name"]: r for r in body["rows"]}
    assert rows["Dan"]["furthest"] == "profile_saved"
    assert rows["Cat"]["furthest"] == "listen_started"
    assert rows["Ann"]["inside_untracked"] and not rows["Dan"]["inside_untracked"]
    head = body["headline"]
    assert (head["profile_saved"], head["topics_saved"], head["inside_of"]) == (2, 1, 2)


def test_marking_a_release_is_admin_only(world, monkeypatch):
    c = TestClient(world.app)
    assert c.post("/api/admin/waitlist/release", json={"label": "x"}).status_code == 404
    assert c.delete("/api/admin/waitlist/release", params={"label": "x"}).status_code == 404
    monkeypatch.setattr(world, "_require_admin", lambda request: None)
    r = c.post("/api/admin/waitlist/release", json={"label": "Build 41", "at": 1000})
    assert r.status_code == 200 and r.json()["releases"] == [{"label": "Build 41", "at": 1000.0}]
    assert c.delete("/api/admin/waitlist/release", params={"label": "Build 41"}).json() == {"releases": []}


def test_the_admin_page_draws_them():
    page = open(os.path.join(ROOT, "admin_ui", "waitlist.html")).read()
    assert "<th>Profile saved</th><th>Topics saved</th>" in page
    assert '"profile_saved", "topics_saved", "listen_started"' in page
    assert 'id="releases"' in page and "Mark release" in page
    assert "/api/admin/waitlist/release" in page
    assert "Median, first open to first listen" in page
    assert "hours(h.median_open_to_listen_hours)" in page


def test_a_run_ended_with_no_topics_passed_the_step(world):
    user = _member(world, "z@fam.test", "Z", "zedzed")
    c = _signed_in("z@fam.test")
    # Settings' editor emptying the list is not the step.
    c.post("/api/preferences", json={"topics": []})
    assert world.FIRST_RUN.get(user) is None or world.FIRST_RUN.get(user)["topics_saved_at"] == 0
    # The run's end with nothing picked is.
    assert c.post("/api/preferences", json={"topics": [], "intro_done": True}).status_code == 200
    assert world.FIRST_RUN.get(user)["topics_saved_at"] > 0
