"""The pre-launch waitlist (WAITLIST.md).

One database, one account: a waitlist signup is a real account, waitlisted.
The gate is enforced by the server; Viral Loops is never waited on and never
loses a signup; waitlisted accounts are out of discovery except to friends;
profile setup cannot touch status, place or admin fields.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import pathlib
import re
import sqlite3
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod
import app as appmod
import mail
import messages as messages_mod
import preferences as prefs_mod
import social as social_mod
import viral_loops as vl_mod
import waitlist as waitlist_mod

PASSWORD = "correct horse battery"
ROOT = pathlib.Path(__file__).resolve().parent.parent


# --- the store --------------------------------------------------------------

@pytest.fixture
def acc(tmp_path):
    store = accounts_mod.AccountStore(str(tmp_path / "accounts.db"))
    store.new_account_status = "waitlisted"
    return store


@pytest.fixture
def wl(acc):
    return waitlist_mod.Waitlist(acc)


@pytest.mark.sqlite_file
def test_existing_accounts_are_backfilled_active(tmp_path):
    """Widening a file made before the waitlist leaves everybody in it active:
    they were let in before there was a line."""
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE accounts (user_id TEXT PRIMARY KEY, email TEXT NOT NULL,"
                 " password TEXT NOT NULL, created REAL NOT NULL,"
                 " last_login REAL NOT NULL DEFAULT 0)")
    conn.execute("INSERT INTO accounts VALUES ('old', 'old@fam.test', 'x', 1, 1)")
    conn.commit(); conn.close()
    store = accounts_mod.AccountStore(path)
    assert store.account("old")["status"] == "active"
    assert store.listener_of("old").status == "active"


def test_gate_off_new_accounts_start_active(tmp_path):
    store = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    assert store.sign_up("u1", "a@fam.test", PASSWORD).status == "active"


def test_gate_on_every_route_creates_a_waitlisted_account(acc):
    assert acc.sign_up("e", "e@fam.test", PASSWORD).status == "waitlisted"
    assert acc.sign_up_phone("p", "+14155550100", PASSWORD).status == "waitlisted"
    listener, _ = acc.sign_in_with("apple", "sub-1", email="ap@fam.test",
                                   current_user_id="ap")
    assert listener.status == "waitlisted"


def test_referral_sets_inviter_once_and_ignores_bad_codes(acc, wl):
    acc.sign_up("inviter", "i@fam.test", PASSWORD)
    code = wl.join("inviter")["code"]
    acc.sign_up("friend", "f@fam.test", PASSWORD)
    assert wl.join("friend", code.upper())["referrer"] == "inviter"
    # Set once: a second code later changes nothing.
    acc.sign_up("other", "o@fam.test", PASSWORD)
    other = wl.join("other")["code"]
    assert wl.join("friend", other)["referrer"] == "inviter"
    # Own code and unknown codes are ignored, never refused.
    acc.sign_up("solo", "s@fam.test", PASSWORD)
    solo_code = wl.ensure_code("solo")
    assert wl.join("solo", solo_code)["referrer"] == ""
    acc.sign_up("lost", "l@fam.test", PASSWORD)
    assert wl.join("lost", "nosuchcode")["referrer"] == ""


def test_place_orders_by_invites_then_join_time(acc, wl):
    for n, uid in enumerate(["a", "b", "c", "d"]):
        acc.sign_up(uid, f"{uid}@fam.test", PASSWORD, at=100 + n)
        wl.join(uid, at=100 + n)
    assert [r["user_id"] for r in wl.ordered()] == ["a", "b", "c", "d"]
    # d brings one person in and moves ahead of everybody with none.
    acc.sign_up("e", "e@fam.test", PASSWORD, at=200)
    wl.join("e", wl.ensure_code("d"), at=200)
    assert [r["user_id"] for r in wl.ordered()][:2] == ["d", "a"]
    assert wl.place_of("d") == 1


def test_grant_changes_status_and_queues_a_flag(acc, wl):
    for uid in "abc":
        acc.sign_up(uid, f"{uid}@fam.test", PASSWORD)
        wl.join(uid)
    assert wl.grant_top(2) == ["a", "b"]
    assert acc.account("a")["status"] == "active"
    assert wl.status_of("c") == "waitlisted"
    assert wl.grant(["a", "c", "nobody"]) == ["c"]      # granting twice is harmless
    assert [i["action"] for i in wl.due()].count("flag") == 3


def test_cutoff_and_unlocks(wl):
    assert wl.cutoff() == 0
    assert wl.set_cutoff(500) == 500 and wl.cutoff() == 500
    with pytest.raises(waitlist_mod.WaitlistError):
        wl.set_cutoff(-1)
    assert waitlist_mod.parse_unlocks("5, 1,3,x,0,3") == [1, 3, 5]
    assert waitlist_mod.next_unlock(2, [1, 3, 5])["remaining"] == 1
    assert waitlist_mod.next_unlock(9, [1, 3, 5])["remaining"] is None


# --- Viral Loops ------------------------------------------------------------

def _vendor(handler):
    return vl_mod.ViralLoops("secret", "camp-1", transport=httpx.MockTransport(handler))


def test_outbox_delivers_and_keeps_the_vendor_code(acc, wl):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers.get("apiToken"),
                     json.loads(request.content)))
        return httpx.Response(200, json={"referralCode": "VL123"})

    acc.sign_up("a", "a@fam.test", PASSWORD)
    wl.join("a")
    wl.enqueue("a", "register")
    result = asyncio.run(vl_mod.drain(wl, _vendor(handler)))
    assert result == {"sent": 1, "failed": 0, "refused": 0, "skipped": 0}
    path, token, body = seen[0]
    assert path.endswith("/campaign/participant") and token == "secret"
    assert body["user"]["email"] == "a@fam.test" and body["campaignId"] == "camp-1"
    assert wl.vendor_view("a")["vl_referral_code"] == "VL123"
    assert wl.due() == []


def test_a_vendor_outage_loses_nothing(acc, wl):
    """WAITLIST.md §3b: the signup still succeeds and the call is retried."""
    acc.sign_up("a", "a@fam.test", PASSWORD)
    wl.enqueue("a", "register")

    def down(request):
        return httpx.Response(503, text="down")

    result = asyncio.run(vl_mod.drain(wl, _vendor(down)))
    assert result["failed"] == 1
    assert wl.outbox_summary()["pending"] == 1
    assert wl.due() == []                        # backed off, not dropped
    assert wl.due(now=10**12)[0]["attempts"] == 1


def test_flag_sends_a_participants_list(acc, wl):
    """Viral Loops refused a bare `email` with "'participants' is required"."""
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={})

    acc.sign_up("a", "a@fam.test", PASSWORD)
    wl.enqueue("a", "flag")
    assert asyncio.run(vl_mod.drain(wl, _vendor(handler)))["sent"] == 1
    assert seen[0]["participants"] == [{"email": "a@fam.test"}]
    assert "email" not in seen[0]


def test_a_refusal_since_fixed_is_sent_again(acc, wl):
    acc.sign_up("a", "a@fam.test", PASSWORD)
    acc.sign_up("b", "b@fam.test", PASSWORD)
    old = wl.enqueue("a", "flag")
    other = wl.enqueue("b", "register")
    wl.mark_given_up(old, "/campaign/participant/flag answered 400: "
                          "(participants) 'participants' is required")
    wl.mark_given_up(other, "answered 400: something else")
    assert wl.outbox_summary()["refused"] == 2
    assert wl.reopen_refused("flag", "'participants' is required") == 1
    assert [i["id"] for i in wl.due()] == [old]
    assert wl.outbox_summary()["refused"] == 1
    assert wl.reopen_refused("flag", "'participants' is required") == 0


def test_unconfigured_sends_nothing(acc, wl):
    acc.sign_up("a", "a@fam.test", PASSWORD)
    wl.enqueue("a", "register")
    assert asyncio.run(vl_mod.drain(wl, vl_mod.ViralLoops())) == {
        "sent": 0, "failed": 0, "refused": 0, "skipped": 0}
    assert wl.outbox_summary()["pending"] == 1


# --- the app ------------------------------------------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    acc = accounts_mod.AccountStore(str(tmp_path / "accounts.db"))
    acc.new_account_status = "waitlisted"
    wl = waitlist_mod.Waitlist(acc)
    monkeypatch.setattr(appmod, "ACCOUNTS", acc)
    monkeypatch.setattr(appmod, "WAITLIST", wl)
    monkeypatch.setattr(appmod, "SOCIAL", social_mod.SocialStore(str(tmp_path / "social.db")))
    monkeypatch.setattr(appmod, "PREFS", prefs_mod.PreferenceStore(str(tmp_path / "prefs.db")))
    monkeypatch.setattr(appmod, "MESSAGES", messages_mod.MessageStore(str(tmp_path / "msgs.db")))
    monkeypatch.setattr(appmod, "VIRAL_LOOPS", vl_mod.ViralLoops())
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, waitlist=True))
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "admin-secret")
    return appmod


def _join(email, code="", password=PASSWORD):
    """A join. The page sends no password since §296; most tests here still
    pass one, which is the old join every installed client keeps."""
    c = TestClient(appmod.app)
    body = {"email": email, "referral_code": code}
    if password:
        body["password"] = password
    r = c.post("/api/waitlist/join", json=body)
    assert r.status_code == 200, r.text
    return c, r.json()


def test_guests_and_waitlisted_are_kept_out_of_the_app(world):
    guest = TestClient(appmod.app)
    # The bare address is the website, served in place, and `/app` the web
    # app (§701): a guest at either is never sent anywhere, and the app's
    # front door is its own sign-in and sign-up (§217, §231).
    website = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    shell = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for page_path in ("/", "//"):
        r = guest.get(page_path, follow_redirects=False)
        assert r.status_code == 200 and r.text == website, page_path
    for page_path in ("/app", "/app/", "/index.html", "/index.html/"):
        r = guest.get(page_path, follow_redirects=False)
        assert r.status_code == 200 and r.text == shell, page_path
    # A link into the app written while the app lived at the address.
    assert guest.get("/?person=a", follow_redirects=False).headers[
        "location"] == "/app?person=a"
    assert guest.get("/?utm_source=x", follow_redirects=False).status_code == 200
    # A click id a platform adds is not a link into the app (§774):
    # Instagram's bio link arrives as `/?fbclid=...` and is the website.
    for tagged in ("/?fbclid=PAZXh0", "/?igsh=abc&utm_source=ig", "/?gclid=x"):
        r = guest.get(tagged, follow_redirects=False)
        assert r.status_code == 200 and r.text == website, tagged
    assert guest.get("/?fbclid=x&person=a", follow_redirects=False).headers[
        "location"] == "/app?fbclid=x&person=a"
    # A referral link is the website's own, read where it lands (§719).
    r = guest.get("/?referralCode=abc", follow_redirects=False)
    assert r.status_code == 200 and r.text == website
    r = guest.get("/api/friends")
    assert r.status_code == 403 and r.headers["X-FAM-Waitlist"] == "/waitlist"
    assert guest.get("/api/v1/friends").status_code == 403
    assert guest.get("/api/health").status_code == 200
    assert guest.get("/waitlist").status_code == 200
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'd.status === "waitlisted"' in page
    # Refused as waitlisted, the app shows its own waitlist screen (§743).
    assert 'if(go === "/waitlist/me" && typeof openWaitlistScreen === "function") openWaitlistScreen();' in page
    assert 'location.replace("/waitlist");' not in page
    # Nothing in the app sends anybody to the website's join (§743).
    assert 'location.href = "/waitlist' not in page

    member, body = _join("w@fam.test")
    assert body["status"] == "waitlisted" and body["redirect"] == "/waitlist/me"
    # The app is served to them and shows their place itself (§743).
    r = member.get("/app", follow_redirects=False)
    assert r.status_code == 200 and "location" not in r.headers
    # The bare address is the website for them too, never a redirect (§719).
    r = member.get("/", follow_redirects=False)
    assert r.status_code == 200 and r.text == website
    assert member.get("/api/audio?q=x").status_code == 403
    # A playlist link is its own page for them (§741), never the app: one
    # kept episode and a door. An unknown one says so.
    r = member.get("/m/abc", follow_redirects=False)
    assert r.status_code == 404 and "location" not in r.headers
    assert "FAM_PLAYLIST" in r.text
    assert member.get("/api/waitlist/me").status_code == 200


def test_granted_accounts_get_in(world):
    member, _ = _join("w@fam.test")
    user = member.get("/api/auth/me").json()["user_id"]
    appmod.WAITLIST.grant([user])
    # Let in, the bare address is still the website, served in place (§719).
    r = member.get("/", follow_redirects=False)
    assert r.status_code == 200 and "location" not in r.headers
    assert member.get("/app", follow_redirects=False).status_code == 200
    assert member.get("/api/friends").status_code == 200


def test_the_apps_sign_in_sends_each_account_where_it_belongs(world):
    """§231: a guest on the app's front door (`/app`, §701) signs in with
    the app's own form. An account still in line stays in the app, on its
    own waitlist screen (§743); one let in is in."""
    waiting, _ = _join("wait@fam.test")
    let_in, _ = _join("in@fam.test")
    appmod.WAITLIST.grant([let_in.get("/api/auth/me").json()["user_id"]])

    door = TestClient(appmod.app)
    assert door.get("/app", follow_redirects=False).status_code == 200
    r = door.post("/api/auth/login", json={"email": "wait@fam.test",
                                           "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert door.get("/api/auth/me").json()["status"] == "waitlisted"
    assert door.get("/app", follow_redirects=False).status_code == 200
    assert door.get("/api/friends").status_code == 403

    door = TestClient(appmod.app)
    r = door.post("/api/auth/login", json={"email": "in@fam.test",
                                           "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert door.get("/app", follow_redirects=False).status_code == 200
    assert door.get("/", follow_redirects=False).status_code == 200
    assert door.get("/api/friends").status_code == 200


def test_an_admin_with_an_account_can_join_to_see_the_page(world, monkeypatch):
    """§233: an admin who already has an account types it into the join form
    and lands on the status page's admin preview, signed in, never in line.
    A wrong password, or anybody else's existing email, is still refused."""
    monkeypatch.setenv("FAM_ADMIN_ACCOUNTS", "boss@fam.test")
    _join("boss@fam.test")
    _join("member@fam.test")

    again, body = _join("Boss@fam.test")
    assert body["admin"] is True and body["status"] == "active"
    assert body["redirect"] == "/waitlist/me"
    me = again.get("/api/waitlist/me").json()
    assert me["admin"] is True and me["preview"] is not None
    user = again.get("/api/auth/me").json()["user_id"]
    assert user not in [r["user_id"] for r in appmod.WAITLIST.ordered()]

    c = TestClient(appmod.app)
    for email, password in (("boss@fam.test", "wrong-password"),
                            ("member@fam.test", PASSWORD)):
        r = c.post("/api/waitlist/join", json={"email": email, "password": password,
                                               "accept_terms": True})
        assert r.status_code == 400 and "already registered" in r.text, r.text


def test_admin_credentials_pass_the_gate_and_nobody_else_does(world):
    guest = TestClient(appmod.app)
    assert guest.get("/api/admin/waitlist").status_code == 404
    assert guest.post("/api/admin/waitlist/grant", json={"top": 1}).status_code == 404
    member, _ = _join("w@fam.test")
    assert member.get("/api/admin/waitlist").status_code == 404
    admin = {"X-Admin-Token": "admin-secret"}
    body = guest.get("/api/admin/waitlist", headers=admin).json()
    assert body["summary"]["waitlisted"] == 1 and body["rows"][0]["email"] == "w@fam.test"
    assert guest.get("/api/usage", headers=admin).status_code != 403


def test_an_admin_joining_the_waitlist_is_never_put_in_line(world, monkeypatch):
    """An admin email (FAM_ADMIN_ACCOUNTS) signing up at /waitlist gets an
    active account, passes the gate, and is sent to the status page to see
    it - with a preview of a new member's numbers - never into the line."""
    monkeypatch.setenv("FAM_ADMIN_ACCOUNTS", "boss@fam.test")
    _join("m1@fam.test")
    admin, body = _join("Boss@fam.test")
    assert body["status"] == "active" and body["admin"] is True
    assert body["redirect"] == "/waitlist/me"
    user = admin.get("/api/auth/me").json()["user_id"]
    assert appmod.WAITLIST.place_of(user) is None
    assert user not in [r["user_id"] for r in appmod.WAITLIST.ordered()]
    # Viral Loops was never told about them, so nothing is queued.
    assert not appmod.WAITLIST.has_action(user, "register")
    assert not appmod.WAITLIST.has_action(user, "flag")
    assert admin.get("/app", follow_redirects=False).status_code == 200
    me = admin.get("/api/waitlist/me").json()
    assert me["admin"] is True and me["place"] is None
    assert me["preview"]["place"] == 2  # where the next joiner would land
    # Nobody else is an admin, and nobody else gets a preview.
    other, body = _join("m2@fam.test")
    assert body["status"] == "waitlisted" and body["admin"] is False
    assert other.get("/api/waitlist/me").json()["preview"] is None


def test_an_admin_already_in_line_is_let_out_at_sign_in(world, monkeypatch):
    member, _ = _join("late@fam.test")
    user = member.get("/api/auth/me").json()["user_id"]
    assert appmod.WAITLIST.place_of(user) == 1
    monkeypatch.setenv("FAM_ADMIN_ACCOUNTS", "late@fam.test")
    c = TestClient(appmod.app)
    r = c.post("/api/auth/login", json={"email": "late@fam.test", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert r.json()["admin"] is True
    assert appmod.WAITLIST.place_of(user) is None
    # They were registered with Viral Loops, so they are flagged off it.
    assert appmod.WAITLIST.has_action(user, "flag")
    assert c.get("/api/friends").status_code == 200


def test_the_status_page_draws_an_admins_preview():
    page = (ROOT / "static" / "waitlist.html").read_text()
    assert 'id="adminNote"' in page and "d.preview" in page
    assert 'd.admin || d.status !== "active" ? "/waitlist/me" : "/app"' in page


def test_admin_lets_in_the_ticked_people_and_the_first_n_in_line(world):
    """The admin page's two ways in: the people ticked, and any number from
    the front of the line, in order."""
    admin = TestClient(appmod.app, headers={"X-Admin-Token": "admin-secret"})
    ids = []
    for i in range(5):
        member, _ = _join(f"p{i}@fam.test")
        ids.append(member.get("/api/auth/me").json()["user_id"])
    line = [r["user_id"] for r in admin.get("/api/admin/waitlist").json()["rows"]]
    assert sorted(line) == sorted(ids)
    picked = [line[1], line[3]]
    got = admin.post("/api/admin/waitlist/grant", json={"user_ids": picked}).json()
    assert got["granted"] == 2 and sorted(got["user_ids"]) == sorted(picked)
    left = [r["user_id"] for r in admin.get("/api/admin/waitlist").json()["rows"]]
    assert left == [line[0], line[2], line[4]]
    got = admin.post("/api/admin/waitlist/grant", json={"top": 2}).json()
    assert got["user_ids"] == [line[0], line[2]]
    assert [r["user_id"] for r in admin.get("/api/admin/waitlist").json()["rows"]] == [line[4]]
    # More than are waiting lets in whoever is left.
    assert admin.post("/api/admin/waitlist/grant", json={"top": 50}).json()["granted"] == 1
    assert admin.get("/api/admin/waitlist").json()["rows"] == []


def test_admin_page_has_the_checkboxes_and_the_first_n_control():
    page = (appmod.PROJECT_ROOT / "admin_ui" / "waitlist.html").read_text()
    for needle in ('id="pickAll"', 'data-pick=', 'id="grantPicked"', 'id="topN"',
                   '{ user_ids: ids }', '{ top: top }'):
        assert needle in page, needle


def test_referral_signup_makes_friends_and_counts_the_invite(world):
    inviter, _ = _join("i@fam.test")
    code = inviter.get("/api/waitlist/me").json()["referral_code"]
    friend, _ = _join("f@fam.test", code)
    me = inviter.get("/api/waitlist/me").json()
    assert me["invites"] == 1 and len(me["fam"]) == 1
    assert me["fam"][0]["invited"] and me["fam"][0]["waitlisted"]
    assert me["referral_link"].endswith("/waitlist?referralCode=" + code)
    friend_id = friend.get("/api/auth/me").json()["user_id"]
    inviter_id = inviter.get("/api/auth/me").json()["user_id"]
    assert appmod.SOCIAL.is_following(friend_id, inviter_id)
    assert appmod.SOCIAL.is_following(inviter_id, friend_id)
    # The inviter is now first in line.
    assert me["place"] == 1
    # Registration with the vendor is queued for both, not sent.
    assert appmod.WAITLIST.outbox_summary()["pending"] == 2


def test_status_page_numbers(world):
    members = [_join(f"m{i}@fam.test")[0] for i in range(4)]
    appmod.WAITLIST.set_cutoff(2)
    last = members[3].get("/api/waitlist/me").json()
    assert last["place"] == 4 and last["places_until"] == 2
    assert not last["in_next_batch"]
    first = members[0].get("/api/waitlist/me").json()
    assert first["in_next_batch"] and first["places_until"] == 0
    assert first["unlock"]["remaining"] == 1


def test_profile_setup_cannot_write_status_or_place(world):
    member, _ = _join("w@fam.test")
    user = member.get("/api/auth/me").json()["user_id"]
    # Extra fields are ignored by the schema; nothing reaches status.
    member.post("/api/me", json={"name": "Ian", "handle": "ian", "status": "active",
                                 "is_admin": True, "referred_by": "x"})
    member.post("/api/preferences", json={"interests": ["sports"], "status": "active"})
    assert appmod.WAITLIST.status_of(user) == "waitlisted"
    assert member.get("/api/friends").status_code == 403
    profile = member.get("/api/waitlist/me").json()["profile"]
    assert profile["name"] == "Ian" and profile["handle"] == "ian"


def test_waitlisted_are_out_of_discovery_but_friends_still_see_them(world, monkeypatch):
    waiting, _ = _join("w@fam.test")
    waiting.post("/api/me", json={"name": "Wes", "handle": "wes"})
    wes = waiting.get("/api/auth/me").json()["user_id"]

    def member(email):
        """An active account, made while the waitlist runs: joined, then let in."""
        c, _ = _join(email)
        appmod.WAITLIST.grant([c.get("/api/auth/me").json()["user_id"]])
        return c

    stranger = member("s@fam.test")
    assert stranger.get("/api/people?q=wes").json()["people"] == []
    assert stranger.get("/api/person?handle=wes").status_code == 404
    assert stranger.post("/api/friends/follow", json={"handle": "wes"}).status_code == 404
    assert stranger.post("/api/friends/follow", json={"user_id": wes}).status_code == 404
    # A friend made before still sees them, labelled.
    friend = member("f@fam.test")
    fid = friend.get("/api/auth/me").json()["user_id"]
    appmod.SOCIAL.follow(fid, wes); appmod.SOCIAL.follow(wes, fid)
    assert friend.get("/api/person?handle=wes").status_code == 200
    listed = friend.get("/api/friends").json()["friends"]
    assert listed[0]["waitlisted"] is True
    # And nobody messages across the waitlist.
    r = friend.post("/api/messages", json={"to": wes, "text": "hi"})
    assert r.status_code == 403


def test_account_deletion_clears_waitlist_rows(world):
    member, _ = _join("w@fam.test")
    user = member.get("/api/auth/me").json()["user_id"]
    removed = appmod.erase_listener(user)
    assert removed["waitlist"] == 1
    assert appmod.WAITLIST.outbox_summary()["pending"] == 0


def test_anyone_can_listen_to_a_shared_episode(world, monkeypatch):
    """The owner (01/10): a shared episode plays for anybody, waitlist or not
    - and the share page is not a way into the rest of the app."""
    import sharing
    store = sharing.ShareStore(os.path.join(os.path.dirname(
        appmod.WAITLIST.accounts.path), "shares.db"))
    monkeypatch.setattr(appmod, "SHARES", store)
    share = store.create("sharer", "why is the sky blue", 0)
    guest = TestClient(appmod.app)
    # The page itself is not redirected.
    assert guest.get(f"/s/{share['id']}", follow_redirects=False).status_code != 302
    assert guest.post(f"/api/share/{share['id']}/open").status_code != 403
    # Its audio passes the gate (whatever the endpoint then does with it)...
    ok = guest.get("/api/audio", params={"q": "why is the sky blue", "minutes": 1,
                                         "fmt": "pcm", "surface": "share"})
    assert "X-FAM-Waitlist" not in ok.headers
    # ...and nothing else does: another question, another length, another
    # surface, or an attachment riding along.
    for params in ({"q": "something else", "minutes": 1, "surface": "share"},
                   {"q": "why is the sky blue", "minutes": 5, "surface": "share"},
                   {"q": "why is the sky blue", "minutes": 1, "surface": "search"},
                   {"q": "why is the sky blue", "minutes": 1, "surface": "share",
                    "attach": "a1"}):
        r = guest.get("/api/audio", params=params)
        assert r.status_code == 403 and r.headers["X-FAM-Waitlist"] == "/waitlist"


def test_a_shared_link_previews_behind_the_waitlist_575(world, monkeypatch):
    """§575: Messages showed a shared link with FAM's icon and no picture,
    because the gate refused the `og:image` to the preview fetcher, which has
    no account. The page's two pictures pass; nothing else under
    /api/share/ does, and an unknown id is still a 404."""
    import sharing
    store = sharing.ShareStore(os.path.join(os.path.dirname(
        appmod.WAITLIST.accounts.path), "shares.db"))
    monkeypatch.setattr(appmod, "SHARES", store)
    share = store.create("sharer", "why is the sky blue", 1.5, "The Sky")
    fetcher = TestClient(appmod.app, headers={
        "User-Agent": "facebookexternalhit/1.1 Facebot Twitterbot/1.0"})
    r = fetcher.get(f"/api/share/{share['id']}/preview.jpg")
    assert "X-FAM-Waitlist" not in r.headers, r.status_code
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    r = fetcher.get("/api/share/card", params={"share": share["id"]})
    assert "X-FAM-Waitlist" not in r.headers and r.status_code == 200
    assert fetcher.get("/api/share/nope/preview.jpg").status_code == 404
    # Making a share is still the app's, not the page's.
    r = fetcher.post("/api/share", json={"query": "x", "minutes": 1})
    assert r.status_code == 403 and r.headers["X-FAM-Waitlist"] == "/waitlist"


def test_a_shared_episode_plays_at_one_and_a_half_minutes_575(world, monkeypatch):
    """§575: every DailyFAM and myFAM episode is 1.5 minutes, and `is_shared`
    floored it to 1, so the gate refused the shared episode's own audio. The
    app's requests (`/api/v1/`, Opus, `link=1`) and the web page's both pass,
    for a guest and for a waitlisted account, and the app may read the share."""
    import sharing
    store = sharing.ShareStore(os.path.join(os.path.dirname(
        appmod.WAITLIST.accounts.path), "shares.db"))
    monkeypatch.setattr(appmod, "SHARES", store)
    share = store.create("sharer", "why is the sky blue", 1.5, "The Sky")
    waiting, _ = _join("w@fam.test")
    for c in (TestClient(appmod.app), waiting):
        r = c.get(f"/api/v1/share/{share['id']}")
        assert r.status_code == 200 and r.json()["minutes"] == 1.5, r.text
        for path, params in (
                ("/api/v1/audio", {"q": "why is the sky blue", "minutes": "1.5",
                                   "fmt": "opus", "link": "1", "surface": "share"}),
                ("/api/audio", {"q": "why is the sky blue", "minutes": "1.5",
                                "fmt": "pcm", "surface": "share"})):
            r = c.get(path, params=params)
            assert "X-FAM-Waitlist" not in r.headers, (path, r.status_code)
        # Another length of the same question is still not the share.
        r = c.get("/api/audio", params={"q": "why is the sky blue", "minutes": "2",
                                        "surface": "share"})
        assert r.status_code == 403
    assert store.is_shared("why is the sky blue", "1.5")
    assert not store.is_shared("why is the sky blue", "1")


@pytest.mark.usefixtures("everyone_friends")
def test_launch_lifts_the_waitlist_rules(world, monkeypatch):
    """WAITLIST=0 is launch: anyone still marked waitlisted is findable and
    can message, rather than hidden for good by a row nobody updated."""
    waiting, _ = _join("w@fam.test")
    waiting.post("/api/me", json={"name": "Wes", "handle": "wes"})
    wes = waiting.get("/api/auth/me").json()["user_id"]
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, waitlist=False))
    appmod.ACCOUNTS.new_account_status = "active"
    other = TestClient(appmod.app)
    other.post("/api/auth/signup", json={"email": "o@fam.test", "password": PASSWORD})
    assert [p["handle"] for p in other.get("/api/people?q=wes").json()["people"]] == ["wes"]
    assert other.get("/api/person?handle=wes").status_code == 200
    assert other.post("/api/messages", json={"to": wes, "text": "hi"}).status_code == 200
    # And the app itself is open to them.
    assert waiting.get("/app", follow_redirects=False).status_code == 200


def test_waitlisted_can_delete_their_account(world):
    member, _ = _join("w@fam.test")
    user = member.get("/api/auth/me").json()["user_id"]
    assert member.get("/api/account").status_code == 200
    assert member.delete("/api/account").status_code == 200
    assert appmod.ACCOUNTS.account(user) is None


def test_the_shell_is_closed_under_every_spelling(world):
    # A guest is let onto the app's front door (§217), and since §743 a
    # waitlisted account onto its waitlist screen there, under any spelling
    # of it - but the app's API stays closed to it.
    member, _ = _join("s@fam.test")
    for path in ("/app", "/app/", "/index.html", "/index.html/"):
        r = member.get(path, follow_redirects=False)
        assert r.status_code == 200 and "location" not in r.headers, path
    for path in ("/api/friends", "/api/v1/friends"):
        assert member.get(path).status_code == 403, path
    # The bare address is the website, not the shell (§719).
    for path in ("/", "//"):
        assert member.get(path, follow_redirects=False).status_code == 200, path


def test_an_invite_code_credits_a_limited_number_an_hour(acc, wl):
    acc.sign_up("inviter", "i@fam.test", PASSWORD)
    code = wl.join("inviter")["code"]
    results = []
    for n in range(4):
        acc.sign_up(f"f{n}", f"f{n}@fam.test", PASSWORD)
        results.append(wl.join(f"f{n}", code, referrals_per_hour=3))
    assert [r["referrer"] for r in results] == ["inviter"] * 3 + [""]
    assert results[-1]["capped"] is True
    assert len(wl.invites_of("inviter")) == 3


def test_counted_place_matches_the_line(acc, wl):
    for n, uid in enumerate("abcdef"):
        acc.sign_up(uid, f"{uid}@fam.test", PASSWORD, at=100 + n)
        wl.join(uid, at=100 + n)
    acc.sign_up("g", "g@fam.test", PASSWORD, at=200)
    wl.join("g", wl.ensure_code("e"), at=200)
    acc.sign_up("h", "h@fam.test", PASSWORD, at=201)
    wl.join("h", wl.ensure_code("c"), at=201)
    for row in wl.ordered():
        assert wl.place_of(row["user_id"]) == row["place"]
    wl.grant(["a"])
    assert wl.place_of("a") is None


def test_a_refusal_is_not_retried_but_stays_visible(acc, wl):
    acc.sign_up("a", "a@fam.test", PASSWORD)
    wl.enqueue("a", "register")

    def refuse(request):
        return httpx.Response(422, text="email rejected")

    result = asyncio.run(vl_mod.drain(wl, _vendor(refuse)))
    assert result["refused"] == 1 and result["failed"] == 0
    summary = wl.outbox_summary()
    assert summary["pending"] == 0 and summary["refused"] == 1
    assert "email rejected" in summary["last_refused"]


def test_concurrent_drains_send_each_call_once(acc, wl):
    calls = []

    async def handler(request):
        calls.append(json.loads(request.content)["user"]["email"])
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"referralCode": "X"})

    acc.sign_up("a", "a@fam.test", PASSWORD)
    wl.enqueue("a", "register")
    vendor = _vendor(handler)

    async def both():
        return await asyncio.gather(vl_mod.drain(wl, vendor), vl_mod.drain(wl, vendor))

    asyncio.run(both())
    assert calls == ["a@fam.test"]


def test_a_second_account_can_be_made_from_the_same_browser(world):
    """§190: an account is its credentials, never the device. The owner joined
    once, then tried two fresh addresses from the same computer and was told
    "this listener already has an account" both times."""
    browser, first = _join("first@fam.test")
    r = browser.post("/api/waitlist/join", json={"email": "second@fam.test",
                                                 "password": PASSWORD})
    assert r.status_code == 200, r.text
    second = r.json()
    assert second["user_id"] != first["user_id"]
    assert second["email"] == "second@fam.test"
    # The browser is now the second account; the first still logs in.
    assert browser.get("/api/auth/me").json()["user_id"] == second["user_id"]
    other = TestClient(appmod.app)
    r = other.post("/api/auth/login", json={"email": "first@fam.test",
                                            "password": PASSWORD})
    assert r.status_code == 200 and r.json()["user_id"] == first["user_id"]
    # The app's own sign-up does the same.
    r = browser.post("/api/auth/signup", json={"email": "third@fam.test",
                                               "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["user_id"] not in (first["user_id"], second["user_id"])


def test_a_refused_second_signup_logs_nobody_out(world):
    browser, first = _join("first@fam.test")
    r = browser.post("/api/waitlist/join", json={"email": "first@fam.test",
                                                 "password": PASSWORD})
    assert r.status_code == 400 and "already registered" in r.json()["error"]
    assert browser.get("/api/auth/me").json()["user_id"] == first["user_id"]


def test_the_landing_page_plays_the_sign_up_samples_and_nothing_else(world, monkeypatch):
    """§190: the waitlist page rotates the app's three sign-up samples, so
    the gate lets their replays through - exactly those, as replays."""
    sample = {"query": "Why the Eagles lost", "minutes": appmod.BROWSE_MINUTES}
    monkeypatch.setattr(appmod, "_welcome_episodes", lambda: [sample])
    kept = {"yes": True}
    monkeypatch.setattr(appmod, "_audio_is_kept", lambda q, m: kept["yes"])
    guest = TestClient(appmod.app)
    assert guest.get("/api/welcome").status_code == 200
    base = {"q": sample["query"], "minutes": str(appmod.BROWSE_MINUTES),
            "fmt": "pcm", "cached_only": "true"}

    def gated(**extra):
        r = guest.get("/api/audio", params={**base, **extra})
        return r.status_code == 403 and "X-FAM-Waitlist" in r.headers

    assert not gated()
    assert gated(q="Something else entirely")
    assert gated(cached_only="")
    assert gated(minutes="5")
    assert gated(context="go deeper")
    assert gated(voice="ian")
    # Audio evicted since the samples were ranked: refused, never synthesised.
    kept["yes"] = False
    assert gated()
    assert "fam-audio.js" in guest.get("/waitlist").text


def test_the_status_page_plays_the_samples_too(world, monkeypatch):
    """§302: somebody already in line hears what they are waiting for. The
    status page moves the landing's sample section above the place card, and
    the gate lets a *waitlisted account's* replay of a sample through just as
    it does a guest's - exactly those, nothing else."""
    sample = {"query": "Why the Eagles lost", "minutes": appmod.BROWSE_MINUTES}
    monkeypatch.setattr(appmod, "_welcome_episodes", lambda: [sample])
    monkeypatch.setattr(appmod, "_audio_is_kept", lambda q, m: True)
    member, body = _join("waiting@fam.test")
    assert body["status"] == "waitlisted"
    base = {"q": sample["query"], "minutes": str(appmod.BROWSE_MINUTES),
            "fmt": "pcm", "cached_only": "true"}
    r = member.get("/api/audio", params=base)
    assert not (r.status_code == 403 and "X-FAM-Waitlist" in r.headers)
    r = member.get("/api/audio", params={**base, "q": "Something else entirely"})
    assert r.status_code == 403 and "X-FAM-Waitlist" in r.headers

    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    status = page[page.index("function showStatus(){"):]
    status = status[:status.index("\n  }\n")]
    assert 'insertBefore($("samples"), $("placeCard"))' in status
    assert "loadSamples();" in status


# --- 10.2 packet: joining always waitlists; the profile's details ------------

def test_joining_waitlists_even_with_the_gate_off(world, monkeypatch):
    """The owner joined on a server whose switch was not set: the join made
    an active account, skipped the line and dropped them in the app. A join
    is a join, gate or no gate."""
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, waitlist=False))
    appmod.ACCOUNTS.new_account_status = "active"
    member, body = _join("off@fam.test")
    assert body["status"] == "waitlisted" and body["redirect"] == "/waitlist/me"
    me = member.get("/api/waitlist/me").json()
    assert me["place"] == 1 and me["total"] == 1
    # The app's own sign-up is unchanged: the gate decides that one.
    other = TestClient(appmod.app)
    r = other.post("/api/auth/signup", json={"email": "o@fam.test", "password": PASSWORD})
    assert r.json()["status"] == "active"


def test_the_profile_keeps_birth_date_phone_and_location(world):
    member, _ = _join("p@fam.test")
    assert member.post("/api/account", json={"birth_date": "1994-05-17",
                                             "phone": "+14155550142"}).status_code == 200
    member.post("/api/preferences", json={"country": "United States", "region": "Ohio",
                                          "city": "Cincinnati", "interests": ["sports"]})
    details = member.get("/api/waitlist/me").json()["details"]
    assert details["birth_date"] == "1994-05-17"
    assert details["phone"] == "+14155550142"
    assert details["location"]["city"] == "Cincinnati"
    assert details["location"]["region"] == "Ohio"
    assert details["location"]["country"] == "United States"
    # A day that has not happened yet is refused; "" clears it.
    assert member.post("/api/account", json={"birth_date": "2999-01-01"}).status_code == 400
    assert member.post("/api/account", json={"birth_date": "not a date"}).status_code == 400
    member.post("/api/account", json={"birth_date": ""})
    assert member.get("/api/waitlist/me").json()["details"]["birth_date"] == ""


def test_the_waitlist_page_asks_for_the_email_and_says_the_place():
    """§749 (the owner 12.3: "They should only have to put their email in, not
    agree to the terms and conditions in, and not put any other information
    in"): the join form is the email - no password (§606), no Terms box - and
    the join sends neither. Since §791 it also has one optional box, the
    phone number (`test_the_join_form_has_an_optional_phone_number`)."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    form = page.split('<form id="joinForm"', 1)[1].split("</form>", 1)[0]
    assert 'id="email"' in form
    assert 'type="checkbox"' not in form and 'id="acceptTerms"' not in page
    assert 'type="password"' not in form and 'id="joinPassword"' not in page
    join = page.split('api("/api/waitlist/join", ', 1)[1].split(")", 1)[0]
    assert "password" not in join and "accept_terms" not in join
    submit = page.split('$("joinForm").addEventListener("submit"', 1)[1].split('api("/api/waitlist/join"', 1)[0]
    assert "password" not in submit.lower() and "terms" not in submit.lower()
    assert 'id="placeBig"' in page and '"#" + fmt(d.place)' in page
    assert 'id="shareLink"' in page


def test_joining_goes_straight_to_the_place_with_no_profile():
    """§749, reversing §215: nothing else is asked while waiting. The join
    lands on the status page, never a profile; the profile, the Terms and the
    password are the app's setup once let in."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    join = page.split('api("/api/waitlist/join"', 1)[1].split(".catch(", 1)[0]
    assert "setup=1" not in page
    assert 'location.replace(d.redirect || "/waitlist/me")' in join
    for gone in ('id="profile"', 'id="skipSetup"', "window.saveProfile", "openProfile",
                 'id="pName"', 'id="pBirth"', 'id="pPhone"', 'id="pCountry"', 'id="photoFile"',
                 'id="reqPop"', "setup-mode"):
        assert gone not in page, gone
    # The status page reads its place, never the preferences a profile wrote.
    load = page.split("function load(){", 1)[1].split("\n  }\n", 1)[0]
    assert '"/api/preferences"' not in load


def test_the_status_page_has_a_settings_gear_and_learn_more():
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    status = page.split('id="status"', 1)[1].split('id="aboutView"', 1)[0]
    # A gear, never a dot or a monogram.
    gear = status.split('id="meBtn"', 1)[1].split("</button>", 1)[0]
    assert 'aria-label="Settings"' in gear and "<svg" in gear and "·" not in gear
    assert '$("meBtn").textContent' not in page
    # "Learn more about FAM" at the top, in Go Deeper's yellow.
    assert status.index('id="learnMore"') < status.index('id="placeCard"')
    assert "Learn more about FAM" in status
    learn = page.split(".learn-btn{", 1)[1].split("}", 1)[0]
    app = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    deeper = re.search(r"--deeper:(#[0-9A-Fa-f]{6})", app).group(1)
    assert f"background:{deeper}" in learn
    # It opens the landing's own explainer, not a copy of it.
    assert page.count('id="about"') == 1
    opener = page.split("window.openAbout = function(){", 1)[1].split("\n  };", 1)[0]
    assert 'view.appendChild($("about"))' in opener and "showAbout(true)" in opener


def test_the_apps_sign_up_stays_in_the_app():
    """§743, the owner 12.3: pressing create an account "should stay within
    the app". Sign Up opens the app's own form, Get Started the door's
    account step, an invite's code rides along as the referral, and an
    account still in line sees its place on the app's own screen."""
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    body = page.split("function openAuth(mode){", 1)[1].split("authMode = mode;", 1)[0]
    assert "location" not in body
    assert "signupGoesToWaitlist" not in page
    # No way out to the website's join or status page from anywhere.
    assert 'location.href = "/waitlist' not in page
    assert 'location.replace("/waitlist' not in page
    # The door under the gate is the account step alone, with the referral.
    steps = page.split("function stepsFor(kind){", 1)[1].split("}", 1)[0]
    assert 'if(kind !== "member" && waitlistDoor()) return ["account"];' in steps
    assert "else if(referral) body.referral_code = referral;" in page
    # The in-app waitlist screen, drawn from endpoints open past the gate.
    assert 'id="screen-waitlist"' in page
    screen = page.split("// ================= The waitlist, in the app (§743)", 1)[1] \
                 .split("function openPasswordFirst(){", 1)[0]
    for path in ("/api/waitlist/me", "/api/ambassador", "/api/account"):
        assert path in screen
        assert path in appmod.WAITLIST_OPEN_PATHS or path.startswith(appmod.WAITLIST_OPEN_PREFIXES)
    made = page.split("function accountMade(d){", 1)[1].split("Promise.all", 1)[0]
    assert "openWaitlistScreen()" in made
    # Somebody let in who logs in at the gated door's one step owes the
    # member's run, never "done" with nothing picked (the §743 review).
    assert made.index("openWaitlistScreen()") < made.index(
        'if(waitlistDoor()){ referral = ""; afterAccount(); return; }')


def test_the_landing_page_says_what_fam_is_above_the_sign_up():
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    landing = page.split('id="landing"', 1)[1].split('id="status"', 1)[0]
    # In the landing's markup; the status page's "Learn more about FAM" moves
    # this same section into its own view (§215). Since §698 it stands above
    # the form: the homepage leads, and the sign-up is the foot of the page.
    assert landing.index('id="home"') < landing.index('id="about"') < landing.index('id="joinForm"')
    assert "Brady Weingart, Ian Solomon &amp; TJ Weingart" in landing
    # The founders' photo is optional: a missing file draws their initials.
    assert 'src="/founders.jpg"' in landing and "classList.add('empty')" in landing
    # The photo ships, small enough to load fast and with nothing in it but
    # the picture (no location from the phone that took it).
    from PIL import Image
    photo = ROOT / "static" / "founders.jpg"
    assert photo.stat().st_size < 400_000
    with Image.open(photo) as im:
        assert im.width <= 1600 and not im.getexif()
    # The reveal moves sections; it never hides them while they wait.
    reveal = page.split(".can-reveal .reveal{", 1)[1].split("}", 1)[0]
    assert "opacity" not in reveal
    assert 'classList.add("can-reveal")' in page


def test_the_homepage_pictures_are_real_screens_that_ship():
    """§698: the homepage shows the app in its own pictures. Every file in
    `static/landing/` is on the page, and everything the page names ships."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    landing = page.split('id="landing"', 1)[1].split('id="status"', 1)[0]
    named = set(re.findall(r'src="/landing/([\w/-]+\.jpg)"', landing))
    # The six screens are named by the script that turns the tabs.
    screens = re.findall(r'shot: "(\w+)", h: (\d+)', page.split("var HOME_SCREENS = [", 1)[1].split("];", 1)[0])
    assert [s for s, _ in screens] == ["dailyfam", "explore", "mixes", "search", "messages", "profile"]
    named |= {f"home/{s}.jpg" for s, _ in screens}
    shipped = {str(f.relative_to(ROOT / "static" / "landing")) for f in (ROOT / "static" / "landing").rglob("*.jpg")}
    # Nothing ships that the page no longer shows, and nothing it shows is missing.
    assert shipped == named
    from PIL import Image
    for name in named:
        assert (ROOT / "static" / "landing" / name).stat().st_size > 10_000, name
    # A screen's callouts are placed by its height, so the height is the file's.
    for shot, tall in screens:
        with Image.open(ROOT / "static" / "landing" / "home" / f"{shot}.jpg") as im:
            assert im.size == (780, int(tall)), shot
    # Five screens are retaken by one script, in the app's dark look -
    # Explore too since §734, with its Sports and Markets rails; the player
    # is cut from the owner's still, as before.
    tool = (ROOT / "tools" / "landing_shots.py").read_text(encoding="utf-8")
    shots = dict((n, th) for n, th in re.findall(r'\("([\w-]+)", .*?, "(light|dark)"\)', tool, re.S))
    assert set(shots) == {"dailyfam", "explore", "search", "messages", "profile"}
    assert set(shots.values()) == {"dark"}
    assert 'OUT = ROOT / "static" / "landing" / "home"' in tool
    assert (ROOT / "tools" / "landing" / "stills" / "player.jpg").stat().st_size > 10_000
    assert 'setTheme(t)", theme)' in tool
    # Only painted tiles; the friends are the four the owner chose, by first
    # name, each with a photo; a cover on the Morning mix.
    assert "if(!c.querySelector('.seed-img')) c.remove();" in tool
    assert '"Rachel Solomon": "Elizabeth"' in tool and '"Mike Solomon": "Ian"' in tool
    assert {f.stem for f in (ROOT / "tools" / "landing" / "home" / "people").glob("*.jpg")} \
        == {"beth", "brady", "elizabeth", "ian"}
    assert "await page.evaluate(DESIGNED_TILES_ONLY)" in tool
    assert "await page.evaluate(DRESS, dress)" in tool
    assert "await page.evaluate(RENAME, names)" in tool
    assert (ROOT / "tools" / "landing" / "morning-cover.jpg").stat().st_size > 10_000
    # The painted cards, one set per rail they were cut from; three are
    # left off the homepage.
    tiles = {p.stem.split("-")[0] for p in (ROOT / "tools" / "landing" / "tiles").glob("*.jpg")}
    assert tiles == {"foryou", "trending", "friends"}
    # foryou-4, "This Week's Biggest Storylines in Sports", left out in §734
    # (the owner: "Very very bad headline").
    assert 'SKIP_TILES = {"foryou-2", "foryou-4", "trending-1", "trending-3"}' in tool
    assert "await page.evaluate(PAINT_TILES, cards)" in tool
    # Every picture says what it shows.
    assert all('alt=""' not in tag for tag in re.findall(r"<img[^>]*>", landing))


def test_the_landing_page_tells_why_fam_exists():
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    landing = page.split('id="landing"', 1)[1].split('id="status"', 1)[0]
    # The sign-up names it; the meta description spells it out.
    assert '<p class="tagline label">The social information network</p>' in landing
    # Right under the wordmark, above the headline.
    form = landing.split('<div class="hero">', 1)[1]
    assert form.index('class="wordmark"') < form.index('class="tagline') < form.index('class="headline"')
    assert "SOCIAL INFORMATION" not in landing
    assert "social information, not social media" in page.split("</head>", 1)[0]
    foot = landing.split('class="ab-foot"', 1)[1]
    assert foot.index('class="wordmark"') < foot.index("The social information network")
    # The copyright is the last line on the page.
    # It names the company by its legal name, and the links to the pages
    # that say who runs FAM sit just above it: Twilio refused the business
    # profile (error 18601) because the home page said only "APALI".
    assert (foot.index("The social information network")
            < foot.index('href="/terms"') < foot.index('href="/privacy"')
            < foot.index('href="/support"')
            < foot.index("&copy; 2026 Apali LLC. All rights reserved.")
            < foot.index("</footer>"))
    # §698 (the owner, 11.26): the page shows the app first and says why
    # after, in a line each - the doctrine's long telling (§246) "is wordy
    # and doesn't pop enough". In order: the headline, the screens, the
    # player, the mixes, the idea and its three answers, the video, the
    # founders, the way in.
    order = ["Too much information and not enough time.</h1>",
             "Take a look around", "Tap any card and it plays", "Playlists, new every morning",
             "Social media connects people. Social information connects what they know.",
             "Hear what you care about.", "Built for your ears.", "See what your friends play.",
             'class="ab-wrap ab-video', "Brady Weingart, Ian Solomon &amp; TJ Weingart",
             "actually being part of the conversation", 'id="joinForm"']
    at = [landing.index(text) for text in order]
    assert at == sorted(at), "the page is told out of order"
    # Each answer stands under the problem it answers.
    cards = re.findall(r'<div class="hm-card"><p>(.*?)</p><h3>(.*?)</h3></div>', landing)
    assert cards == [("Your feed picks what you know, by what keeps you scrolling.", "Hear what you care about."),
                     ("Everything worth knowing is written to be read, and you never have time to sit and read it.", "Built for your ears."),
                     ("Your friends are learning things you never hear about.", "See what your friends play.")]
    # The older tellings are gone: each replaced the last, none joined it.
    for gone in ("full-time job", 'class="condense"', 'class="pass-card"', "ab-why", "ab-origin",
                 "Venn", "That’s why we built FAM.", 'class="ab-wrap ab-intro', 'class="ab-wrap ab-problem',
                 'class="ab-wrap ab-isolation', 'class="ab-wrap ab-cure', "The problem with how information reaches us"):
        assert gone not in page, gone


def test_two_sections_are_off_the_page_for_a_video():
    """§250 (the 10.10 packet): "Stay in the loop" and "Better together" are
    becoming a video, so the page no longer carries them - nor the styles
    that only they used. (The comment saying so is allowed to name them.)
    The features carousel came back under the video in §282, retitled."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    for gone in ("Stay in the loop", "Don’t be left out of the conversation",
                 "How to get the most out of FAM",
                 "Better together", 'class="ab-wrap ab-morning',
                 'class="ab-wrap ab-friends', ".convo{", ".fr-card{"):
        assert gone not in page, gone


def test_the_six_screens_stand_behind_six_tabs():
    """§698: the features carousel (§282) is replaced by the app's own
    screens - six tabs in the owner's order, each a real screen with its
    callouts, the arrows either side, and where the screen lives in the
    app's bottom bar."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    assert 'class="ab-wrap ab-how"' not in page and "Learn more. Go deeper." not in page
    screens = page.split("var HOME_SCREENS = [", 1)[1].split("];", 1)[0]
    assert re.findall(r'\{ name: "([\w ]+)", where:', screens) \
        == ["DailyFAM", "Explore", "Playlists", "searchFAM", "Messages", "Profile"]
    # Every callout is on its screen: a side, a name, a line, and the box of
    # the thing it names - centre, width and height - inside a
    # 390-point-wide picture (the owner's 12.2 notes: the phone's ring is
    # drawn round that box, so it fits what it names).
    points = re.findall(r'\["([LR])", "[^"]+", "[^"]+", (\d+), (\d+), (\d+), (\d+)\]', screens)
    assert len(points) == 36
    for _, x, y, w, h in points:
        x, y, w, h = int(x), int(y), int(w), int(h)
        assert w > 0 and h > 0
        assert 0 <= x - w / 2 and x + w / 2 <= 390 and 0 <= y - h / 2 and y + h / 2 <= 848
    stage = page.split('id="hmScreenStage"', 1)[1].split("</section>", 1)[0]
    assert 'id="hmMark"' in stage and 'id="hmWhere"' in stage
    assert page.count('aria-label="Previous screen"') == 2 and page.count('aria-label="Next screen"') == 2
    # The player has its own six.
    assert len(re.findall(r'\["[LR]", "[^"]+", "[^"]+", \d+, \d+, \d+, \d+\]',
                          page.split("var HOME_PLAYER = [", 1)[1].split("];", 1)[0])) == 6


def test_the_homepage_moves_only_where_the_owner_asked():
    """The page's carousels turned only by hand (§250: "a slide must not move
    while someone is reading it") and went with their sections in §698. What
    replaced them moves on a timer because the owner asked for exactly that
    (11.26: the callouts "changing every 2.5 seconds", the three cards on a
    phone to "rotate every 3 seconds"; 12.2, of the cards: "slow this down so
    it doesn't move to the next tile as fast", so six). It is bounded: a tap restarts the
    wait, a device that asks for less motion gets none, and the cards have
    dots and a swipe."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    assert " data-carousel" not in page and "function turnCarousel" not in page
    assert ".car-slide" not in page and "CAROUSEL_SECONDS" not in page
    assert "var HOME_STEP_MS = 2500, HOME_CARD_MS = 6000;" in page
    stage = page.split("function homeStage(stage){", 1)[1].split("\n  }\n", 1)[0]
    assert "if(homeStill() || points.length < 2) return;" in stage
    assert 'b.addEventListener("click", function(){ show(k); wait(); });' in stage
    cards = page.split("function homeCards(){", 1)[1].split("\n  }\n", 1)[0]
    assert "if(homeStill()) return;" in cards
    assert '"pointerdown"' in cards and '"pointerup"' in cards and 'setAttribute("role", "tab")' in cards
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in page
    # On a wide page the three stand side by side and nothing slides.
    assert "@media (min-width: 761px){ .hm-cards{ transform:none !important; }" in page
    assert "homeTour();" in page.split("function showAbout(member){", 1)[1].split("\n  }\n", 1)[0]


def test_the_10_7_packet_on_the_waitlist_page():
    """The foot of the landing page signs a member in. (Its profile's
    optional location and "View all topics" went with the profile, §749.)"""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    landing = page.split('id="landing"', 1)[1].split('id="status"', 1)[0]
    cta = landing.split('class="ab-wrap ab-cta', 1)[1].split("</section>", 1)[0]
    assert 'id="bottomLogin">Already off the waitlist? Sign in here</button>' in cta
    assert '$("bottomLogin").addEventListener("click"' in page


def test_the_waitlist_profile_saves_topics_off_the_long_list(world):
    member, _ = _join("t@fam.test")
    prefs = member.get("/api/preferences").json()
    assert len(prefs["catalogue"]) > 20
    first = prefs["catalogue"][0]["id"]
    assert member.post("/api/preferences", json={
        "interests": [], "topics": [first, "Formula E"],
        "country": "USA", "region": "CA", "city": "San Francisco"}).status_code == 200
    chosen = member.get("/api/preferences").json()["topics_chosen"]
    assert [t["id"] for t in chosen] == [first, "Formula E"]
    assert chosen[1]["typed"] is True


def test_the_video_follows_the_screens_and_loads_youtube_only_on_a_tap():
    # §284: the Short that replaced "Stay in the loop" and "Better together".
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    about = page.split('id="about"', 1)[1].split("</footer>", 1)[0]
    # Since §698 it follows the app's own pictures and leads into the founders.
    assert about.index('id="hmIdea"') < about.index('class="ab-wrap ab-video') < about.index('class="ab-wrap ab-founders')
    video = re.search(r'<div class="yt" data-yt="([\w-]+)">(.*?)</div>', about, re.S)
    vid, inner = video.group(1), video.group(2)
    # A picture of the video, never the player, until somebody taps.
    assert "<iframe" not in page
    assert f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" in inner
    assert 'class="yt-btn"' in inner and 'aria-label="Play the FAM video"' in inner
    assert '"https://www.youtube-nocookie.com/embed/"' in page
    assert "?autoplay=1&playsinline=1&rel=0" in page
    # A hidden player keeps playing: leaving the explainer puts it back.
    close = page.split("window.closeAbout = function", 1)[1].split("};", 1)[0]
    assert "box.stopVideo()" in close


def test_joining_with_the_email_alone_makes_an_account_with_no_password(world):
    """§296: the email is the whole join. The account is real - waitlisted,
    in line, signed in on this browser - and has no password, so nothing
    logs into it until one is set."""
    member, body = _join("only@fam.test", password="")
    assert body["status"] == "waitlisted" and body["redirect"] == "/waitlist/me"
    assert member.get("/api/auth/me").json()["email"] == "only@fam.test"
    me = member.get("/api/waitlist/me").json()
    assert me["place"] == 1 and me["details"]["has_password"] is False
    assert member.get("/api/account").json()["has_password"] is False
    door = TestClient(appmod.app)
    for guess in ("", "anything-at-all"):
        r = door.post("/api/auth/login", json={"email": "only@fam.test", "password": guess})
        assert r.status_code in (400, 401, 422), r.text
    # The first password is set, not changed, and then it signs in.
    r = member.post("/api/auth/password/set", json={"new": PASSWORD})
    assert r.status_code == 200, r.text
    assert member.get("/api/waitlist/me").json()["details"]["has_password"] is True
    r = door.post("/api/auth/login", json={"email": "only@fam.test", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["status"] == "waitlisted"


def test_an_email_only_account_gets_back_in_with_a_reset_code(world):
    """§296: another device reaches an email-only account through §244's
    reset, which sets its first password."""
    _join("away@fam.test", password="")
    start = appmod.ACCOUNTS.start_reset("away@fam.test")
    assert start is not None
    _user, _address, code = start
    listener = appmod.ACCOUNTS.finish_reset("away@fam.test", code, PASSWORD)
    assert listener.status == "waitlisted"
    assert appmod.ACCOUNTS.log_in("away@fam.test", PASSWORD).user_id == listener.user_id


def test_an_email_already_on_fam_is_refused_without_a_password(world, monkeypatch):
    """Joining again with an address that has an account never signs anybody
    in to it - the email alone proves nothing - and the page opens its
    sign-in. An admin already signed in on this browser still sees the
    preview (§233)."""
    member, first = _join("taken@fam.test", password="")
    stranger = TestClient(appmod.app)
    r = stranger.post("/api/waitlist/join", json={"email": "taken@fam.test",
                                                  "accept_terms": True})
    assert r.status_code == 400 and "already registered" in r.text
    assert stranger.get("/api/auth/me").json().get("user_id") != first["user_id"]

    monkeypatch.setenv("FAM_ADMIN_ACCOUNTS", "boss@fam.test")
    admin, _ = _join("boss@fam.test", password="")
    r = admin.post("/api/waitlist/join", json={"email": "Boss@fam.test", "accept_terms": True})
    assert r.status_code == 200 and r.json()["admin"] is True
    assert r.json()["redirect"] == "/waitlist/me"
    r = stranger.post("/api/waitlist/join", json={"email": "boss@fam.test", "accept_terms": True})
    assert r.status_code == 400 and "already registered" in r.text

    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    join = page.split('api("/api/waitlist/join"', 1)[1].split("\n    });", 1)[0]
    assert "already registered" in join and '$("toggleLogin").click()' in join


def test_signing_out_without_a_password_is_said_first():
    """§296: an email-only account's session is its only way in, so the
    status page's Sign out asks first; the app sets a first password
    rather than asking for a current one."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    out = page.split("window.signOut = function", 1)[1].split("\n  };", 1)[0]
    assert "has_password === false" in out and "window.confirm(" in out
    app_page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    change = app_page.split("function changePassword(){", 1)[1].split("\n  }\n", 1)[0]
    assert "has_password === false" in change and "setFirstPassword()" in change
    assert '"/api/auth/password/set"' in app_page


# ---------------------------------------------------------------- §571


def test_joining_with_a_password_sets_it_with_the_account(world):
    """§571: the join's password is on the account from the first moment -
    another device signs in with it, and nothing offers to set one."""
    member, body = _join("pw@fam.test", password=PASSWORD)
    assert body["status"] == "waitlisted"
    assert member.get("/api/waitlist/me").json()["details"]["has_password"] is True
    assert member.get("/api/account").json()["has_password"] is True
    assert member.get("/api/auth/me").json()["has_password"] is True
    door = TestClient(appmod.app)
    r = door.post("/api/auth/login", json={"email": "pw@fam.test", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["user_id"] == body["user_id"]
    # Setting a "first" password on it is refused: it has one.
    r = member.post("/api/auth/password/set", json={"new": "another-password"})
    assert r.status_code == 400


def test_a_join_with_a_short_password_makes_no_account(world):
    """The app's own rule and sentence (`accounts.check_password`), checked
    before the INSERT, so a refused join leaves nothing half made."""
    c = TestClient(appmod.app)
    r = c.post("/api/waitlist/join", json={"email": "short@fam.test", "password": "short",
                                           "accept_terms": True})
    assert r.status_code == 400
    assert f"Use at least {accounts_mod.MIN_PASSWORD} characters." in r.text
    assert c.get("/api/auth/me").json().get("authenticated") is not True
    # Nothing was made: the same address can then join properly.
    _join("short@fam.test", password=PASSWORD)


def test_a_join_without_a_password_still_works_for_installed_clients(world):
    """`old-clients`: an app from §296's weeks sends no password and is
    joined exactly as before - an account with none, offered the first."""
    c = TestClient(appmod.app)
    r = c.post("/api/v1/waitlist/join", headers={"X-FAM-Client": "ios/1.0.0+2"},
               json={"email": "oldapp@fam.test", "accept_terms": True,
                     "want_token": True})
    assert r.status_code == 200, r.text
    auth = {"Authorization": "Bearer " + r.json()["session_token"]}
    assert c.get("/api/v1/waitlist/me", headers=auth).json()["details"]["has_password"] is False
    assert c.get("/api/v1/auth/me", headers=auth).json()["has_password"] is False
    r = c.post("/api/v1/auth/password/set", headers=auth, json={"new": PASSWORD})
    assert r.status_code == 200
    assert c.get("/api/v1/auth/me", headers=auth).json()["has_password"] is True


def test_a_registered_email_with_a_password_is_still_refused(world):
    _join("again@fam.test", password=PASSWORD)
    stranger = TestClient(appmod.app)
    r = stranger.post("/api/waitlist/join", json={"email": "again@fam.test",
                                                  "password": PASSWORD,
                                                  "accept_terms": True})
    assert r.status_code == 400 and "already registered" in r.text
    # The page opens its sign-in, and says where a passwordless one gets in.
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    join = page.split('api("/api/waitlist/join"', 1)[1].split("\n    });", 1)[0]
    assert '$("toggleLogin").click()' in join
    assert "open the link we sent when you were let in" in join
    assert "loginPassword" not in join


def test_the_status_page_never_asks_for_a_password():
    """§606 (reversing §571's card): the waitlist needs no password, so the
    status page offers none; it is the app's first step once let in."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    assert 'id="passwordCard"' not in page and "drawPasswordCard" not in page
    assert 'id="firstPassword"' not in page


def test_settings_says_set_a_password_when_there_is_none():
    """§571: every password row in the app reads "Set a password" and opens
    the first-password flow directly when `/api/auth/me` says there is none."""
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    row = page.split("function passwordSettingsRow(){", 1)[1].split("\n  }", 1)[0]
    assert "AUTH.has_password === false" in row
    assert 'settingsRow("Set a password", "", "setFirstPassword()")' in row
    assert 'settingsRow("Change password", "", "changePassword()")' in row
    assert 'settingsRow("Change password"' not in page.replace(row, "")
    block = page.split("function accountBlock(){", 1)[1].split("\n  }", 1)[0]
    assert "setFirstPassword()" in block and "Set a password" in block


def test_the_tracker_says_whether_forgot_password_is_on(monkeypatch):
    """§571: /admin shows `mail.status()` - on, or off and why."""
    import admin_tracker
    import mail

    monkeypatch.setattr(mail, "status", lambda: {"available": False,
                                                 "reason": "no SMTP_HOST"})
    assert admin_tracker._password_reset() == {"available": False,
                                               "reason": "no SMTP_HOST"}

    def broken():
        raise RuntimeError("x")
    monkeypatch.setattr(mail, "status", broken)
    assert admin_tracker._password_reset()["available"] is False
    tracker = (ROOT / "admin_ui" / "tracker.html").read_text(encoding="utf-8")
    assert "Forgot password? is off: " in tracker
    assert "drawKpis(s.metrics || {}, s.password_reset)" in tracker
    source = (ROOT / "admin_tracker.py").read_text(encoding="utf-8")
    assert '"password_reset": _password_reset()' in source


def test_a_first_password_is_set_once_and_the_owner_is_told(world, monkeypatch):
    """§571: `set_password` is one conditional UPDATE - a second "first"
    password is refused, never written over the first - and setting one
    emails the address when mail can be sent."""
    import mail

    sent = []
    monkeypatch.setattr(mail, "status", lambda: {"available": True, "reason": ""})
    monkeypatch.setattr(mail, "send_later", lambda to, subject, body: sent.append((to, subject)))
    member, body = _join("first@fam.test", password="")
    assert member.post("/api/auth/password/set", json={"new": PASSWORD}).status_code == 200
    assert sent == [("first@fam.test", "A password was set on your FAM account")]
    with pytest.raises(accounts_mod.AuthError):
        appmod.ACCOUNTS.set_password(body["user_id"], "someone-elses-password")
    assert appmod.ACCOUNTS.log_in("first@fam.test", PASSWORD).user_id == body["user_id"]
    with pytest.raises(accounts_mod.AuthError):
        appmod.ACCOUNTS.set_password("nobody-at-all", PASSWORD)
    # No mail, no message.
    monkeypatch.setattr(mail, "status", lambda: {"available": False, "reason": "off"})
    other, _ = _join("quiet@fam.test", password="")
    assert other.post("/api/auth/password/set", json={"new": PASSWORD}).status_code == 200
    assert len(sent) == 1


def test_refusals_never_read_object_object():
    """§571: a 422's list-shaped `detail` is said as a sentence."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    assert "new Error(errorSentence(data))" in page
    assert "Array.isArray(said)" in page.split("function errorSentence(data){", 1)[1]
    for field in ("resetPassword",):
        tag = page.split(f'id="{field}"', 1)[1].split(">", 1)[0]
        assert f'maxlength="{accounts_mod.MAX_PASSWORD}"' in tag


def test_the_settings_note_follows_the_password_and_reset():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    note = page.split("function passwordSettingsNote(){", 1)[1].split("\n  }", 1)[0]
    assert "AUTH.has_password === false" in note and "RESET_READY" in note
    assert "passwordSettingsNote()" in page.split("function renderSettings(){", 1)[1]


# ---------------------------------------------------------------- §606


def _passwordless_let_in(email):
    """An email-only join, let in, its let-in link's code."""
    member, body = _join(email, password="")
    appmod.WAITLIST.grant([body["user_id"]])
    return member, body, appmod.WAITLIST.notice_view(body["user_id"])["claim_code"]


def test_an_email_only_join_is_asked_for_a_password_first_once_let_in(world):
    """§606: waiting, nothing asks for a password; let in, `/api/auth/me`
    says `password_needed` (the app's first screen), and setting one ends it."""
    member, body = _join("waiting@fam.test", password="")
    assert member.get("/api/auth/me").json()["password_needed"] is False
    appmod.WAITLIST.grant([body["user_id"]])
    me = member.get("/api/auth/me").json()
    assert me["password_needed"] is True and me["has_password"] is False
    assert member.get("/api/account").json()["password_needed"] is True
    assert member.post("/api/auth/password/set", json={"new": PASSWORD}).status_code == 200
    assert member.get("/api/auth/me").json()["password_needed"] is False
    door = TestClient(appmod.app)
    r = door.post("/api/auth/login", json={"email": "waiting@fam.test", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["user_id"] == body["user_id"]


def test_the_let_in_link_signs_a_passwordless_account_in_on_another_device(world):
    """§606: the account is recognised from its let-in link - a new browser
    is signed in and sent to the app, whose first step is the password. Once
    one is set, the link only claims the month: never a standing way in."""
    _member, body, code = _passwordless_let_in("link@fam.test")
    phone = TestClient(appmod.app)
    r = phone.get(f"/claim/{code}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    me = phone.get("/api/auth/me").json()
    assert me["user_id"] == body["user_id"] and me["password_needed"] is True
    assert phone.post("/api/auth/password/set", json={"new": PASSWORD}).status_code == 200
    stranger = TestClient(appmod.app)
    r = stranger.get(f"/claim/{code}", follow_redirects=False)
    assert r.status_code == 200 and "free month" in r.text.lower()
    assert stranger.get("/api/auth/me").json().get("authenticated") is not True


def test_the_let_in_link_never_signs_in_a_waitlisted_or_passworded_account(world):
    member, body = _join("haspw@fam.test", password=PASSWORD)
    appmod.WAITLIST.grant([body["user_id"]])
    code = appmod.WAITLIST.notice_view(body["user_id"])["claim_code"]
    other = TestClient(appmod.app)
    assert other.get(f"/claim/{code}", follow_redirects=False).status_code == 200
    assert other.get("/api/auth/me").json().get("authenticated") is not True
    assert member.get("/api/auth/me").json()["password_needed"] is False


def _mail_box(monkeypatch):
    """Mail that works, and what it was asked to send."""
    sent = []
    monkeypatch.setattr(mail, "status", lambda: {"available": True, "reason": ""})
    monkeypatch.setattr(mail, "send",
                        lambda to, subject, body, html="": sent.append((to, subject, body)) or True)
    monkeypatch.setattr(mail, "send_later", lambda to, subject, body: None)
    appmod._sign_in_link_sent.clear()
    return sent


def test_signing_in_to_a_passwordless_account_says_how_to_get_in(world, monkeypatch):
    """§606: recognised, not "do not match". §916 (reversing §619): let in,
    the email alone signs nobody in - it mails the let-in link again, which
    is the way in, and says so."""
    sent = _mail_box(monkeypatch)
    _member, body = _join("nopw@fam.test", password="")
    door = TestClient(appmod.app)
    r = door.post("/api/auth/login", json={"email": "nopw@fam.test", "password": ""})
    assert r.status_code == 401 and "on the waitlist" in r.json()["error"]
    assert "we'll email you a link" in r.json()["error"] and not sent
    assert door.get("/api/auth/me").json().get("authenticated") is not True
    appmod.WAITLIST.grant([body["user_id"]])
    code = appmod.WAITLIST.notice_view(body["user_id"])["claim_code"]
    r = door.post("/api/auth/login", json={"email": "nopw@fam.test", "password": ""})
    assert r.status_code == 401 and "We've emailed you a link" in r.json()["error"]
    assert door.get("/api/auth/me").json().get("authenticated") is not True
    assert len(sent) == 1 and sent[0][0] == "nopw@fam.test"
    assert f"/claim/{code}" in sent[0][2]
    # Asked again at once: no second message (`SIGN_IN_LINK_EVERY`).
    door.post("/api/auth/login", json={"email": "nopw@fam.test", "password": "x"})
    assert len(sent) == 1
    # The link is the way in; once a password is set, the email and it.
    assert door.get(f"/claim/{code}", follow_redirects=False).status_code == 303
    assert door.post("/api/auth/password/set", json={"new": PASSWORD}).status_code == 200
    stranger = TestClient(appmod.app)
    r = stranger.post("/api/auth/login", json={"email": "nopw@fam.test", "password": ""})
    assert r.status_code == 401 and "do not match" in r.json()["error"]
    r = stranger.post("/api/auth/login", json={"email": "nopw@fam.test", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["password_needed"] is False
    # A wrong password on an account that has one is still the one sentence.
    _join("withpw@fam.test", password=PASSWORD)
    r = door.post("/api/auth/login", json={"email": "withpw@fam.test", "password": "wrong-password"})
    assert r.status_code == 401 and "do not match" in r.json()["error"]


def test_without_mail_the_sign_in_points_at_the_let_in_email(world, monkeypatch):
    monkeypatch.setattr(mail, "status", lambda: {"available": False, "reason": "off"})
    appmod._sign_in_link_sent.clear()
    _member, _body, _code = _passwordless_let_in("nomail@fam.test")
    door = TestClient(appmod.app)
    r = door.post("/api/auth/login", json={"email": "nomail@fam.test", "password": ""})
    assert r.status_code == 401 and "Open FAM from the link" in r.json()["error"]


def test_the_app_no_longer_opens_on_set_your_password_916():
    """§916 (reversing §606's first screen): nothing routes to "Set your
    password" - the let-in link signs them in and the first run starts; a
    password is Settings' "Set a password"."""
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    route = page.split("function routeFirstScreen(){", 1)[1].split("\n  }\n", 1)[0]
    assert "openPasswordFirst()" not in route
    assert page.count("openPasswordFirst();") == 0
    assert 'settingsRow("Set a password", "", "setFirstPassword()")' in page


def test_an_admin_account_never_signs_in_by_email_alone(world, monkeypatch):
    """The email alone is never a way into /admin (§619), nor anywhere (§916)."""
    sent = _mail_box(monkeypatch)
    monkeypatch.setenv("FAM_ADMIN_ACCOUNTS", "boss@fam.test")
    _member, body = _join("boss@fam.test", password="")
    assert appmod.ACCOUNTS.account(body["user_id"])["status"] == "active"
    door = TestClient(appmod.app)
    r = door.post("/api/auth/login", json={"email": "boss@fam.test", "password": ""})
    assert r.status_code == 401
    assert door.get("/api/auth/me").json().get("authenticated") is not True
    assert [to for to, _s, _b in sent] == ["boss@fam.test"]


def test_log_in_never_opens_set_your_password_916():
    """Log in still takes an empty password (it mails the link, §916) and
    no answer routes to the first-password screen."""
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    form = page.split("function submitAuthForm(){", 1)[1].split("\n  function ", 1)[0]
    assert 'if(!password && authMode === "signup")' in form
    assert "AUTH.password_needed" not in form
    note = page.split('id="authLetInNote"', 1)[1].split("</p>", 1)[0]
    assert "Leave the password empty" not in note and "send it again" in note


def test_the_let_in_link_signs_the_iphone_app_in_916(world):
    """`/api/auth/link`: the app's side of the universal link - a session
    (and a token, asked for) for an email-only account, never for any other."""
    _member, body, code = _passwordless_let_in("tap@fam.test")
    phone = TestClient(appmod.app)
    r = phone.post("/api/auth/link", json={"code": code, "want_token": True})
    assert r.status_code == 200 and r.json()["user_id"] == body["user_id"]
    assert r.json()["session_token"] and r.json()["password_needed"] is False
    assert phone.get("/api/auth/me").json()["user_id"] == body["user_id"]
    assert TestClient(appmod.app).post(
        "/api/auth/link", json={"code": "not-a-real-code-at-all"}).status_code == 404
    assert phone.post("/api/auth/password/set", json={"new": PASSWORD}).status_code == 200
    again = TestClient(appmod.app)
    r = again.post("/api/auth/link", json={"code": code})
    assert r.status_code == 409 and "has a password" in r.json()["error"]
    assert again.get("/api/auth/me").json().get("authenticated") is not True


def test_the_let_in_link_is_a_universal_link_916():
    body = appmod.apple_app_site_association("TEAM123456", "net.familiarize.fam")
    assert {"/": "/claim/*"} in body["applinks"]["details"][0]["components"]


def test_launch_day_asks_a_waitlisted_account_for_its_password(world, monkeypatch):
    """§606: `WAITLIST=0` lets every waitlisted account in at once, so one
    with no password is asked for it first, as a let-in one is."""
    member, _body = _join("launch@fam.test", password="")
    on = appmod.settings
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(on, waitlist=False))
    assert member.get("/api/auth/me").json()["password_needed"] is True
    monkeypatch.setattr(appmod, "settings", on)
    assert member.get("/api/auth/me").json()["password_needed"] is False


def test_the_activation_card_waits_behind_set_your_password():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    first = page.split("function inFirstRun(){", 1)[1].split("\n  }\n", 1)[0]
    assert '"screen-password-first"' in first
    release = page.split("function releaseActivation(id){", 1)[1].split("\n  }\n", 1)[0]
    assert '"password-first"' in release
    model = (ROOT / "ios" / "FAM" / "FAM" / "AppModel.swift").read_text()
    check = model.split("func checkActivation() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "listener?.passwordNeeded != true" in check


def test_the_apps_sign_up_while_waiting_is_the_email_and_an_optional_phone():
    """§749, §791: the app's own sign-ups (the door's account step and Sign
    up) are the waitlist's join while the gate runs - the email, and a phone
    number if one is given (the owner 12.7): no password or Terms box, sent
    to `/api/waitlist/join`."""
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    joined = page.split("function joinWaitlistFromAuth(email, phone){", 1)[1].split("\n  }\n", 1)[0]
    assert "var body = { email: email };" in joined and "if(phone) body.phone = phone;" in joined
    assert 'postAuth("/api/waitlist/join", body' in joined
    auth = page.split("function openAuth(mode){", 1)[1].split("\n  }\n", 1)[0]
    assert 'var joining = mode !== "login" && waitlistJoining();' in auth
    for field in ("authPasswordField", "authTermsField"):
        assert f'document.getElementById("{field}").hidden' in auth and "joining" in auth
    # The phone box is hidden only for a log-in; joining, it carries the
    # carriers' consent line (§596), which no other sign-up shows.
    assert 'document.getElementById("authPhoneField").hidden = mode === "login";' in auth
    assert 'document.getElementById("authSmsConsent").hidden = !joining;' in auth
    consent = page.split('id="authSmsConsent"', 1)[1].split("</p>", 1)[0]
    assert "text you once" in consent and "Reply STOP" in consent and 'href="/privacy"' in consent
    submit = page.split("function submitAuthForm(){", 1)[1].split("\n  }\n", 1)[0]
    assert submit.index("joinWaitlistFromAuth(email, phone)") < submit.index("password.length < 8")
    door = page.split("function submitAccount(){", 1)[1].split("\n    }\n", 1)[0]
    assert "var body = joining ? { email: email }" in door
    assert 'var joinPhone = phoneValue("obCC", "obPhone");' in door
    assert "if(joinPhone) body.phone = joinPhone;" in door
    assert '"/api/waitlist/join"' in door
    assert "!login && !joining && !termsOK()" in door
    paint = page.split("function paintAccount(page){", 1)[1].split("\n    }\n", 1)[0]
    assert 'page.querySelector("#obTermsRow").hidden = login || joining;' in paint


def test_the_join_needs_no_terms_and_they_are_asked_once_let_in(world):
    """§749: a join with no Terms box is accepted from every client, and the
    Terms are owed (`/api/consent` says not accepted) - asked on the app's
    first screen once let in, never while waiting (the gate refuses it)."""
    c = TestClient(appmod.app)
    r = c.post("/api/waitlist/join", headers={"X-FAM-Client": "web/waitlist"},
               json={"email": "noterms@fam.test"})
    assert r.status_code == 200, r.text
    me = c.get("/api/waitlist/me").json()
    assert me["place"] >= 1


def test_the_join_form_has_an_optional_phone_number():
    """§791 (the owner 12.7: "Add a phone number to the waitlist signup. This
    should have an email and an optional phone number"): one more box on
    `/waitlist`'s join, never required, with the consent carriers check
    before the let-in text (§596) under it."""
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    form = page.split('<form id="joinForm"', 1)[1].split("</form>", 1)[0]
    box = form.split('id="joinPhone"', 1)[1].split(">", 1)[0]
    assert 'type="tel"' in box and "required" not in box and "(optional)" in box
    assert 'aria-describedby="smsConsent"' in box
    consent = form.split('id="smsConsent"', 1)[1].split("</p>", 1)[0]
    assert "text you once" in consent and "Reply STOP" in consent and 'href="/privacy"' in consent
    assert form.index('id="email"') < form.index('id="joinPhone"') < form.index('id="joinBtn"')
    join = page.split('api("/api/waitlist/join", ', 1)[1].split(")", 1)[0]
    assert "phone: phone" in join
    # A taken or refused number is said beside the form, and is not the
    # "that email is already on FAM" turn to the sign-in.
    caught = page.split('api("/api/waitlist/join"', 1)[1].split(".catch(", 1)[1].split("\n    });", 1)[0]
    assert caught.index("/phone|number|country code/i") < caught.index("/already registered/")
    privacy = (ROOT / "pages" / "privacy.html").read_text(encoding="utf-8")
    assert "give a phone number when you join the waitlist" in privacy


def test_a_join_keeps_an_optional_phone_number(world):
    """§791: the number is stored on the account the join makes - what the
    let-in text is sent to - and a join without one is exactly §749's."""
    c = TestClient(appmod.app)
    r = c.post("/api/waitlist/join", json={"email": "ring@fam.test", "phone": "+1 (415) 555-0134"})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == "+14155550134"
    assert r.json()["status"] == "waitlisted"
    assert c.get("/api/waitlist/me").json()["details"]["phone"] == "+14155550134"
    assert appmod.ACCOUNTS.account(r.json()["user_id"])["phone"] == "+14155550134"

    plain = TestClient(appmod.app)
    r = plain.post("/api/waitlist/join", json={"email": "quiet@fam.test"})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == ""


def test_a_number_that_will_not_do_refuses_the_join_and_makes_nothing(world):
    """§791: a bad number, or one another account holds, is said in a
    sentence about the number; no account is made, so correcting the box and
    pressing again joins."""
    first = TestClient(appmod.app)
    assert first.post("/api/waitlist/join", json={"email": "one@fam.test",
                                                  "phone": "+14155550134"}).status_code == 200
    c = TestClient(appmod.app)
    r = c.post("/api/waitlist/join", json={"email": "two@fam.test", "phone": "12"})
    assert r.status_code == 400 and "country code" in r.text
    r = c.post("/api/waitlist/join", json={"email": "two@fam.test", "phone": "+14155550134"})
    assert r.status_code == 400 and "phone number is already registered" in r.text
    r = c.post("/api/waitlist/join", json={"email": "two@fam.test", "phone": "+14155550135"})
    assert r.status_code == 200, r.text


def test_a_pasted_link_to_the_site_previews_as_fam_alone():
    """The owner, 12.4, on a texted familiarize.net: "Take away the 'get
    early access', just have it say FAM" (§768). Messages draws <title>."""
    import pathlib

    page = (pathlib.Path(__file__).resolve().parent.parent / "static"
            / "waitlist.html").read_text(encoding="utf-8")
    assert "<title>FAM</title>" in page
    assert "og:title" not in page
