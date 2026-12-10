"""The demo is the whole app, with dummy friends (PROBLEMS.md §852, the
owner 12.10: "all of the features of the whole app, with dummy accounts on
top of the dailyFAM page where the friends are shown ... dummy friends and
go deeper. Also, have it be in dark mode").

Each demo gets dummy friend accounts of its own: they are its friends, have
stories and a message for it, are seen by nobody else and are erased with
it. A demo account reaches nobody real. Its Pick up row holds dummy threads.
"""
from __future__ import annotations

import os
import pathlib
import sys
import time

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_waitlist import world  # noqa: F401 (fixture)
from tests.test_table_demo_847 import ADMIN, WEB, TOPICS, _start

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def _demo_user(world):
    return next(u for u in world.ACCOUNTS.demo_ids()
                if world.ACCOUNTS.demo_family(u) and not world.ACCOUNTS._conn().execute(
                    "SELECT parent FROM demos WHERE user_id = ?", (u,)).fetchone()[0])


def _real(world, handle="realone"):
    token, user = world.ACCOUNTS.new_session()
    world.ACCOUNTS.sign_up(user, f"{handle}@fam.test", "correct horse battery")
    world.ACCOUNTS._conn().execute(
        "UPDATE accounts SET status = 'active' WHERE user_id = ?", (user,))
    world.SOCIAL.set_person(user, "Real One", handle)
    client = TestClient(world.app)
    client.cookies.set("fam_session", token)
    return client, user


def test_a_demo_has_friends_with_stories_on_its_friends_row(world):
    client, _ = _start(world)
    rows = client.get("/api/circle?notes=1", headers=WEB).json()["circle"]
    assert len(rows) == len(world.DEMO_FRIENDS)
    names = {p["name"] for p in rows}
    assert "Maya Chen" in names
    assert all(p["friend"] and p["stories"] for p in rows)


def test_the_friends_are_demo_accounts_nobody_can_be(world):
    _start(world)
    user = _demo_user(world)
    friends = world.ACCOUNTS.demo_friends(user)
    assert len(friends) == len(world.DEMO_FRIENDS)
    for friend in friends:
        assert world.ACCOUNTS.is_demo(friend)
        assert world.ACCOUNTS._conn().execute(
            "SELECT COUNT(*) FROM sessions WHERE user_id = ?", (friend,)).fetchone()[0] == 0
        assert world.ACCOUNTS.demo_family(friend) == world.ACCOUNTS.demo_family(user)


def test_a_friend_wrote_to_the_demo(world):
    client, _ = _start(world)
    threads = client.get("/api/messages", headers=WEB)
    assert threads.status_code == 200, threads.text
    assert "Golden State Warriors" in threads.text or "sourdough" in threads.text


def test_nobody_real_finds_a_demo_or_its_friends(world):
    _start(world)
    real, real_id = _real(world)
    user = _demo_user(world)
    friend = world.ACCOUNTS.demo_friends(user)[0]
    found = real.get("/api/people?q=maya", headers=WEB).json()["people"]
    assert found == []
    assert not world._reachable(real_id, friend)
    assert not world._reachable(real_id, user)
    r = real.post("/api/friends/follow", json={"user_id": friend}, headers=WEB)
    assert r.status_code == 404


def test_a_demo_reaches_nobody_real(world):
    _real_client, real_id = _real(world)
    client, _ = _start(world)
    assert client.get("/api/people?q=real", headers=WEB).json()["people"] == []
    r = client.post("/api/friends/follow", json={"handle": "realone"}, headers=WEB)
    assert r.status_code == 404
    r = client.post("/api/friends/follow", json={"user_id": real_id}, headers=WEB)
    assert r.status_code == 404
    assert not world.SOCIAL.is_following(_demo_user(world), real_id)


def test_two_tables_do_not_see_each_others_friends(world):
    a, _ = _start(world)
    b, _ = _start(world, client=TestClient(world.app))
    mine = {p["handle"] for p in a.get("/api/circle?notes=1", headers=WEB).json()["circle"]}
    theirs = {p["handle"] for p in b.get("/api/circle?notes=1", headers=WEB).json()["circle"]}
    assert mine and theirs and not (mine & theirs)
    assert a.get("/api/people?q=maya", headers=WEB).json()["people"][0]["handle"] in mine


def test_exit_erases_the_friends_too(world):
    client, _ = _start(world)
    user = _demo_user(world)
    friends = world.ACCOUNTS.demo_friends(user)
    assert client.post("/api/demo/exit", json={"pin": "4321"}, headers=WEB).status_code == 200
    world.ACCOUNTS.forget_demo_ids()
    assert world.ACCOUNTS.demo_ids() == frozenset()
    for friend in friends:
        assert world.ACCOUNTS.account(friend) is None
        assert world.SOCIAL.person(friend)["handle"] == ""


def test_the_sweep_takes_friends_with_their_demo_never_before(world):
    _start(world)
    user = _demo_user(world)
    acc = world.ACCOUNTS
    hours = world.settings.demo_idle_hours
    # Friends have no session, so alone they would always read as idle.
    assert acc.idle_demos(1.0, at=time.time() + 30) == [user]
    assert world._sweep_demos(time.time() + hours * 3600 + 7200) == 1
    acc.forget_demo_ids()
    assert acc.demo_ids() == frozenset()


def test_pick_up_holds_dummy_threads_on_the_topics(world):
    client, _ = _start(world)
    body = client.get("/api/godeeper", headers=WEB).json()
    assert len(body["threads"]) == 3 and body["resume"] == []
    assert all(t["thread"] and t["title"] and t["summary"] for t in body["threads"])
    assert "Golden State Warriors" in body["threads"][0]["thread"]


def test_a_dummy_thread_makes_no_audio_before_a_search(world):
    client, _ = _start(world)
    thread = client.get("/api/godeeper", headers=WEB).json()["threads"][0]["thread"]
    r = client.get("/api/audio", params={"q": thread, "minutes": 2, "fmt": "pcm"},
                   headers=WEB)
    assert r.status_code == 403 and r.headers.get("X-FAM-Refused-By") == "demo"


def test_the_web_demo_is_the_whole_app_in_dark(world):
    # Only the free-month card is hidden for a demo; nothing else is.
    hidden = [l for l in PAGE.splitlines()
              if "body.table-demo" in l and "display:none" in l]
    assert hidden == ["  body.table-demo #freeMonthCard { display:none !important; }",
                      "  body.table-demo:has(#screen-player.active) .demo-exit { display:none; }"]
    assert 'if(isDemoSession()) which = "mixes"' not in PAGE
    # `/demo` never takes the light theme, and its choice is not kept.
    head = PAGE[PAGE.index("The theme before anything is drawn"):][:900]
    assert "/^\\/demo\\/?$/.test(location.pathname)" in head
    theme = PAGE[PAGE.index("function setTheme(theme){"):][:1400]
    assert "/^\\/demo\\/?$/.test(location.pathname)" in theme


def test_the_iphone_demo_is_the_whole_app():
    ios = ROOT / "ios" / "FAM" / "FAM"
    tabs = (ios / "FAMApp.swift").read_text(encoding="utf-8")
    assert "wanted == .messages || wanted == .you" not in tabs
    assert "demo: model.isDemo" not in tabs and "DemoPill" in tabs
    for view in ("Views/MyFAMView.swift", "Views/PlayerView.swift",
                 "Views/PlayerSheets.swift", "Views/SearchView.swift"):
        assert "isDemo" not in (ios / view).read_text(encoding="utf-8"), view


def test_the_demo_profile_is_an_accounts_not_a_sign_up_door(world):
    client, _ = _start(world)
    body = client.get("/api/profile/stats", headers=WEB).json()
    assert body["account"] is True
