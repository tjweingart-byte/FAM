"""The table demo (PROBLEMS.md §847, the owner 12.10).

An admin types three topics on /admin/demo and presses Enter; the device
becomes a dummy account with no login, following those topics, with a
private playlist of them, past every first-run screen. It is logged
nowhere, shown to nobody, and erased by its exit control, by the next demo
on the same device, and by a sweep of idle demos.
"""
from __future__ import annotations

import os
import pathlib
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod
import topics as T
from tests.test_waitlist import world  # noqa: F401 (fixture)

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADMIN = {"X-Admin-Token": "admin-secret"}
WEB = {"X-FAM-Client": "web/live"}
TOPICS = ["Golden State Warriors", "sourdough baking", "Nvidia"]


@pytest.fixture
def acc(tmp_path):
    return accounts_mod.AccountStore(str(tmp_path / "accounts.db"))


# --- the store -------------------------------------------------------------

def test_a_demo_account_has_no_credentials_and_is_let_in(acc):
    acc.new_account_status = "waitlisted"  # the gate is on; an admin made this
    token, user = acc.new_demo()
    me = acc.listener_for(token)
    assert me.demo and me.is_authenticated and me.status == "active"
    assert me.email == "" and me.phone == "" and me.tier == "unlimited"
    assert me.as_dict()["demo"] is True
    assert acc.identities_for(user) == []
    row = acc._conn().execute(
        "SELECT email, password, phone FROM accounts WHERE user_id = ?", (user,)).fetchone()
    assert tuple(row) == ("", "", "")
    assert acc.is_demo(user) and user in acc.demo_ids()


def test_an_ordinary_account_is_not_a_demo(acc):
    token, _ = acc.new_session("real")
    acc.sign_up("real", "real@fam.test", "correct horse battery")
    assert not acc.listener_for(token).demo
    assert not acc.is_demo("real") and acc.demo_ids() == frozenset()


def test_the_hand_off_code_is_spent_once_and_runs_out(acc):
    _token, user = acc.new_demo()
    code = acc.set_demo_secrets(user, "4321")
    token, claimed = acc.claim_demo(code)
    assert claimed == user and acc.listener_for(token).demo
    assert acc.claim_demo(code) == ("", "")
    assert acc.claim_demo("not-a-code") == ("", "")
    late = acc.set_demo_secrets(user, "4321", ttl=10, at=time.time() - 60)
    assert acc.claim_demo(late) == ("", "")
    # Stored as hashes, never the values.
    row = acc._conn().execute("SELECT pin_hash, claim_hash FROM demos").fetchone()
    assert "4321" not in row[0] and late not in row[1]


def test_the_pin_ends_only_its_own_demo(acc):
    _t, user = acc.new_demo()
    acc.set_demo_secrets(user, "4321")
    assert acc.demo_pin_ok(user, "4321")
    assert not acc.demo_pin_ok(user, "1234") and not acc.demo_pin_ok(user, "")
    _t, open_one = acc.new_demo()
    acc.set_demo_secrets(open_one, "")
    assert acc.demo_pin_ok(open_one, "")


def test_idle_demos_are_found_and_live_ones_kept(acc):
    now = time.time()
    _t, old = acc.new_demo(at=now - 3 * 3600)
    _t, fresh = acc.new_demo(at=now - 60)
    _t, used = acc.new_demo(at=now - 3 * 3600)
    acc._conn().execute("UPDATE sessions SET last_used = ? WHERE user_id = ?", (now, used))
    assert acc.idle_demos(2 * 3600, at=now) == [old]
    acc.delete_account(old)
    assert not acc.is_demo(old) and acc.idle_demos(2 * 3600, at=now) == []
    assert acc._conn().execute("SELECT COUNT(*) FROM demos").fetchone()[0] == 0
    assert fresh in acc.demo_ids()


# --- the rail --------------------------------------------------------------

def test_demo_tiles_fill_the_rail_with_every_topic_before_any_twice():
    tiles = T.demo_topics(TOPICS)
    assert len(tiles) == len(TOPICS) * len(T.DEMO_ANGLES)
    first = tiles[:len(TOPICS)]
    # The first of each is `interest_topics`' own tile, under its id.
    assert [t.id for t in first] == [t.id for t in T.interest_topics(TOPICS)]
    assert len({t.id for t in tiles}) == len(tiles)
    for tile in tiles:
        assert tile.id.startswith(T.INTEREST_TILE_PREFIX) and tile.query and tile.title
        # A tile claims no result and no figure (`card-hook-startup`).
        assert not any(ch.isdigit() for ch in tile.title)
    assert "Nvidia" in " ".join(t.title for t in tiles[len(TOPICS):])


def test_the_composed_tiles_stay_off_everyone_elses_rail():
    assert T.INTEREST_TILES_ON_RAIL is False


# --- the endpoints ---------------------------------------------------------

def _start(world, client=None, **body):
    client = client or TestClient(world.app)
    r = client.post("/api/admin/demo/start",
                    json={"topics": TOPICS, "pin": "4321", **body}, headers=ADMIN)
    assert r.status_code == 200, r.text
    if r.json()["here"]:
        # The demo runs on `/demo`, whose requests say so (§851).
        client.headers["X-FAM-Demo"] = "1"
    return client, r.json()


def test_only_an_admin_starts_a_demo(world):
    guest = TestClient(world.app)
    assert guest.post("/api/admin/demo/start", json={"topics": TOPICS}).status_code == 404
    assert guest.get("/api/admin/demo").status_code == 404
    assert world.ACCOUNTS.demo_ids() == frozenset()


def test_start_makes_this_browser_a_demo_past_every_first_run_screen(world):
    client, made = _start(world)
    assert made["here"] and made["playlist"] and len(made["topics"]) == 3
    me = client.get("/api/auth/me", headers=WEB).json()
    assert me["demo"] and me["authenticated"] and me["status"] == "active"
    assert me["activation_needed"] is False and me["password_needed"] is False
    user = me["user_id"]
    prefs = world.PREFS.get(user)
    assert list(prefs.topics) == TOPICS and prefs.tour_done and prefs.intro_done
    assert world.CONSENT.given(user)  # a search may reach the model
    assert world.CONSENT.get(user, world.consent_mod.DEMOGRAPHICS) is None
    mixes = world.MIXES.list_for_user(user)
    assert len(mixes) == 1 and not mixes[0].public and len(mixes[0].items) == 3
    # The waitlist gate is on in this world, and the demo is inside it.
    assert client.get("/api/mixes", headers=WEB).status_code == 200


def test_a_demo_is_logged_nowhere_and_told_nothing(world):
    client, _ = _start(world)
    user = client.get("/api/auth/me").json()["user_id"]
    assert world._may_be_notified(user) is False
    assert world.EVENTS.for_user(user) == []
    people = [{"user_id": user}, {"user_id": "someone"}]
    assert [p["user_id"] for p in world._discoverable("viewer", people)] == ["someone"]
    assert all(row[0] != user for row in world.ACCOUNTS.demographic_rows())


def test_the_demo_rail_is_about_the_typed_topics(world):
    client, _ = _start(world)
    feed = client.get("/api/myfam", headers=WEB).json()
    rail = next(s for s in feed["sections"] if s["key"] == "from_history")
    titles = " | ".join(t["title"] for t in rail["topics"])
    for name in ("Warriors", "Sourdough", "Nvidia"):
        assert name.lower() in titles.lower(), titles
    # And each tile is one the server will play for this listener.
    user = client.get("/api/auth/me").json()["user_id"]
    for tile in rail["topics"]:
        if tile["id"].startswith(T.INTEREST_TILE_PREFIX):
            assert world._served_tile_query(tile["id"], user) == tile["query"]


def test_exit_needs_the_pin_and_erases_everything(world):
    client, _ = _start(world)
    user = client.get("/api/auth/me").json()["user_id"]
    assert client.post("/api/demo/exit", json={"pin": "0000"}).status_code == 403
    assert world.ACCOUNTS.is_demo(user)
    r = client.post("/api/demo/exit", json={"pin": "4321"})
    assert r.status_code == 200 and r.json()["next"] == "/admin/demo"
    assert world.ACCOUNTS.account(user) is None
    assert world.MIXES.list_for_user(user) == []
    assert list(world.PREFS.get(user).topics) == []
    assert world.CONSENT.get(user) is None
    after = client.get("/api/auth/me").json()
    assert not after.get("demo") and after["user_id"] != user


def test_only_a_demo_session_can_exit(world):
    guest = TestClient(world.app)
    # The waitlist gate answers a guest first (403); without it, a 404.
    assert guest.post("/api/demo/exit", json={"pin": ""}).status_code in (403, 404)
    member = TestClient(world.app)
    member.post("/api/waitlist/join", json={"email": "m@fam.test", "password": "correct horse battery"})
    world.WAITLIST.grant([member.get("/api/auth/me").json()["user_id"]])
    assert member.post("/api/demo/exit", json={"pin": ""}).status_code == 404


def test_the_next_demo_on_the_device_erases_the_last(world):
    client, _ = _start(world)
    first = client.get("/api/auth/me").json()["user_id"]
    _start(world, client)
    second = client.get("/api/auth/me").json()["user_id"]
    assert second != first and world.ACCOUNTS.account(first) is None
    assert world.ACCOUNTS.demo_ids() == world.ACCOUNTS.demo_family(second)


def test_another_device_takes_the_demo_by_code_once(world):
    admin, made = _start(world, here=False)
    assert not admin.get("/api/auth/me").json().get("demo")
    assert made["ios_url"].startswith("fam://demo?code=")
    phone = TestClient(world.app)
    r = phone.post("/api/demo/claim", json={"code": made["code"], "want_token": True},
                   headers={"X-FAM-Client": "ios/1.0"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["demo"] and body["session_token"]
    again = TestClient(world.app).post("/api/demo/claim", json={"code": made["code"]})
    assert again.status_code == 404
    # A browser takes one by link and lands in the app.
    _admin, other = _start(world, here=False)
    tablet = TestClient(world.app)
    # The link's page claims nothing by being fetched (§849: a message app's
    # preview would spend the code); its button does.
    page = tablet.get(f"/demo/claim?code={other['code']}", follow_redirects=False)
    assert page.status_code == 200 and "/api/demo/claim" in page.text
    assert not tablet.get("/api/auth/me").json().get("demo")
    assert tablet.post("/api/demo/claim", json={"code": other["code"]}).status_code == 200
    tablet.headers["X-FAM-Demo"] = "1"
    assert tablet.get("/api/auth/me").json()["demo"]


def test_the_sweep_erases_idle_demos(world):
    client, _ = _start(world)
    user = client.get("/api/auth/me").json()["user_id"]
    assert world._sweep_demos() == 0
    assert world._sweep_demos(now=time.time() + 3 * 3600) == 1
    assert world.ACCOUNTS.account(user) is None
    assert world._demo_report()["sessions"] == 0


def test_a_slur_is_not_followed(world):
    import content_filter

    word = next(w for w in sorted(content_filter.SLURS)
                if content_filter.scrub(w) != w)
    r = TestClient(world.app).post("/api/admin/demo/start",
                                   json={"topics": [word]}, headers=ADMIN)
    assert r.status_code == 400 and world.ACCOUNTS.demo_ids() == frozenset()


def test_the_admin_page_is_served_and_linked(world):
    page = (ROOT / "admin_ui" / "demo.html").read_text(encoding="utf-8")
    assert "FAM Demo" in page and "/api/admin/demo/start" in page
    assert 'href="/admin/demo"' in (ROOT / "admin_ui" / "tracker.html").read_text()
