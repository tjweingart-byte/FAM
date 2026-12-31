"""The invite page (beta-invite-onboarding-spec.md, phase 1).

An invite link opens `/invite/<code>`: who invited you, a sample, and Claim
my spot. A friend's invite puts somebody in line, never lets them in (the
owner, 12.16); the page shows the App Store button only once let in. Every
visit is a row (`invites.py`): opened by the page's own script, claimed by
the join or sign-in that carried it, and the install tap.
"""
from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import re
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod
import app as appmod
import invites as invites_mod
import messages as messages_mod
import oauth
import preferences as prefs_mod
import social as social_mod
import viral_loops as vl_mod
import waitlist as waitlist_mod
import waitlist_notify

ROOT = pathlib.Path(__file__).resolve().parent.parent
PASSWORD = "correct horse battery"
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
          " (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1")
INSTAGRAM = IPHONE.replace("Safari/604.1", "Instagram 350.0.0.0 (iPhone15,2)")
DESKTOP = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
           " (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
ANDROID = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36"
           " (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")


# --- the store and the device guess ------------------------------------------

def test_classify_names_device_browser_and_in_app():
    assert invites_mod.classify(IPHONE) == {"device": "iphone", "browser": "safari",
                                            "in_app": ""}
    assert invites_mod.classify(INSTAGRAM)["in_app"] == "Instagram"
    assert invites_mod.classify(DESKTOP)["device"] == "desktop"
    assert invites_mod.classify(DESKTOP)["browser"] == "chrome"
    assert invites_mod.classify(ANDROID)["device"] == "android"
    assert invites_mod.classify("")["device"] == "desktop"


def test_a_visit_records_each_step_once(tmp_path):
    acc = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    store = invites_mod.InviteVisits(acc)
    visit = store.opened("CODE1", "inviter", "iphone", "safari", at=10)
    assert store.get(visit)["furthest"] == "opened"
    assert store.claimed(visit, "u1", at=20)
    assert not store.claimed(visit, "u2", at=30)  # once
    assert store.get(visit)["user_id"] == "u1"
    assert store.install_tapped(visit, at=40)
    assert not store.install_tapped(visit, at=50)
    row = store.get(visit)
    assert (row["claimed_at"], row["install_tapped_at"]) == (20, 40)
    assert row["furthest"] == "install_tapped"
    assert store.counts() == {"opened": 1, "claimed": 1, "install_tapped": 1}
    # Account deletion keeps the count, loses the people.
    store.forget("u1")
    store.forget("inviter")
    row = store.get(visit)
    assert row["user_id"] == "" and row["inviter"] == ""
    assert store.counts()["claimed"] == 1


def test_a_visit_id_that_is_not_one_is_ignored(tmp_path):
    store = invites_mod.InviteVisits(accounts_mod.AccountStore(str(tmp_path / "a.db")))
    assert not store.claimed("x' OR 1=1 --", "u")
    assert not store.install_tapped("")
    assert store.get("nope") is None


# --- the app -------------------------------------------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    acc = accounts_mod.AccountStore(str(tmp_path / "accounts.db"))
    acc.new_account_status = "waitlisted"
    wl = waitlist_mod.Waitlist(acc)
    monkeypatch.setattr(appmod, "ACCOUNTS", acc)
    monkeypatch.setattr(appmod, "WAITLIST", wl)
    monkeypatch.setattr(appmod, "INVITES", invites_mod.InviteVisits(acc))
    monkeypatch.setattr(appmod, "SOCIAL", social_mod.SocialStore(str(tmp_path / "social.db")))
    monkeypatch.setattr(appmod, "PREFS", prefs_mod.PreferenceStore(str(tmp_path / "prefs.db")))
    monkeypatch.setattr(appmod, "MESSAGES", messages_mod.MessageStore(str(tmp_path / "msgs.db")))
    monkeypatch.setattr(appmod, "VIRAL_LOOPS", vl_mod.ViralLoops())
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, waitlist=True,
                                            app_store_url="", apple_web_services_id=""))
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_kick_notices", lambda: None)
    return appmod


def _inviter(world, name="Sarah"):
    """An active member with a name and an invite code."""
    acc = world.ACCOUNTS
    acc.new_account_status = "active"
    listener = acc.sign_up("inviter", "sarah@fam.test", PASSWORD)
    acc.new_account_status = "waitlisted"
    world.SOCIAL.set_person(listener.user_id, name, "sarah")
    code = world.WAITLIST.ensure_code(listener.user_id)
    return listener.user_id, code


def _data(html_text: str) -> dict:
    m = re.search(r"window\.FAM_INVITE = (\{.*?\});</script>", html_text, re.S)
    assert m, "no FAM_INVITE on the page"
    return json.loads(m.group(1).replace("<\\/", "</"))


def test_an_invite_link_is_the_invite_page(world):
    _uid, code = _inviter(world)
    c = TestClient(appmod.app, base_url="https://fam.test")
    # Signed in, so `/api/invite` (an account's own link) answers.
    c.post("/api/auth/login", json={"email": "sarah@fam.test", "password": PASSWORD})
    link = c.get("/api/invite").json()["link"]
    assert link.endswith(f"/invite/{code}")


def test_a_guest_gets_the_page_and_its_endpoints_past_the_gate(world):
    _uid, code = _inviter(world)
    guest = TestClient(appmod.app, headers={"User-Agent": IPHONE})
    r = guest.get(f"/invite/{code}")
    assert r.status_code == 200
    data = _data(r.text)
    assert data["code"] == code and data["waitlist"] is True
    assert data["inviter"]["name"] == "Sarah"
    assert "<title>Sarah sent you an invitation</title>" in r.text  # §1008
    assert data["device"]["device"] == "iphone" and data["qr"] == ""
    assert data["state"] == ""
    # The head is server-rendered for link previews.
    assert "<title>" in r.text and "og:title" in r.text
    # The gate opens the page's own endpoints and nothing more.
    assert guest.post(f"/api/invite/{code}/open").status_code == 200
    assert guest.get(f"/api/invite/{code}").status_code == 200
    assert guest.get("/api/invite").status_code == 403
    assert guest.get("/api/friends").status_code == 403


def test_an_unknown_code_still_lands_on_a_page(world):
    r = TestClient(appmod.app).get("/invite/NOSUCH")
    assert r.status_code == 404
    data = _data(r.text)
    assert data["inviter"] is None and data["code"] == ""


def test_claiming_puts_the_person_in_line_with_the_inviter(world):
    inviter, code = _inviter(world)
    c = TestClient(appmod.app, headers={"User-Agent": IPHONE})
    visit = c.post(f"/api/invite/{code}/open").json()["visit"]
    r = c.post("/api/waitlist/join", json={"email": "new@fam.test",
                                            "referral_code": code,
                                            "invite_visit": visit})
    assert r.status_code == 200, r.text
    user = r.json()["user_id"]
    # In line, never let in (the owner 12.16).
    assert world.WAITLIST.status_of(user) == waitlist_mod.WAITLISTED
    assert world.WAITLIST.inviter_of(user) == inviter
    row = world.INVITES.get(visit)
    assert row["user_id"] == user and row["claimed_at"] > 0
    assert row["device"] == "iphone" and row["browser"] == "safari"
    state = c.get("/api/invite/state/me").json()
    assert state["state"] == "waiting" and state["place"] == 1
    # Back on the page, it says where they stand.
    assert _data(c.get(f"/invite/{code}").text)["state"] == "waiting"


def test_the_install_button_shows_only_once_let_in_and_counts_its_tap(world, monkeypatch):
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(
        appmod.settings, app_store_url="https://apps.apple.com/app/fam/id1"))
    _inviter_id, code = _inviter(world)
    c = TestClient(appmod.app, headers={"User-Agent": IPHONE})
    visit = c.post(f"/api/invite/{code}/open").json()["visit"]
    user = c.post("/api/waitlist/join", json={"email": "new@fam.test",
                                               "referral_code": code,
                                               "invite_visit": visit}).json()["user_id"]
    world.WAITLIST.grant([user], notify=False)
    data = _data(c.get(f"/invite/{code}").text)
    assert data["state"] == "in"
    assert data["app_store"] == "https://apps.apple.com/app/fam/id1"
    assert c.post(f"/api/invite/visit/{visit}/install").json() == {"ok": True}
    assert world.INVITES.get(visit)["furthest"] == "install_tapped"


def test_the_let_in_link_shows_the_install_state_and_signs_nobody_in(world):
    c = TestClient(appmod.app)
    user = c.post("/api/waitlist/join", json={"email": "w@fam.test"}).json()["user_id"]
    world.WAITLIST.grant([user], notify=False)
    claim = world.WAITLIST.ensure_claim_code(user)
    other = TestClient(appmod.app, headers={"User-Agent": IPHONE})
    r = other.get(f"/invite?c={claim}")
    assert r.status_code == 200
    assert _data(r.text)["state"] == "in"
    # A look, not a sign-in: the other browser is still nobody.
    assert other.get("/api/invite/state/me").json() == {"state": ""}
    assert _data(other.get("/invite?c=wrong").text)["state"] == ""


def test_a_computer_gets_a_qr_code_and_an_in_app_browser_is_named(world):
    _uid, code = _inviter(world)
    desk = _data(TestClient(appmod.app, headers={"User-Agent": DESKTOP})
                 .get(f"/invite/{code}").text)
    assert desk["device"]["device"] == "desktop" and desk["qr"].startswith("data:image/svg+xml")
    insta = _data(TestClient(appmod.app, headers={"User-Agent": INSTAGRAM})
                  .get(f"/invite/{code}").text)
    assert insta["device"]["in_app"] == "Instagram"


def test_apple_is_drawn_only_when_the_server_can_verify_it(world, monkeypatch):
    _uid, code = _inviter(world)
    page = lambda: _data(TestClient(appmod.app).get(f"/invite/{code}").text)
    assert page()["apple"] is None
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(
        appmod.settings, apple_web_services_id="net.fam.web",
        apple_client_ids="net.fam.app"))
    assert page()["apple"] is None  # not an audience the server accepts
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(
        appmod.settings, apple_client_ids="net.fam.app,net.fam.web"))
    monkeypatch.setattr(oauth, "audiences", lambda p: ("net.fam.app", "net.fam.web"))
    monkeypatch.setattr(appmod.oauth, "available", lambda p: (True, ""))
    apple = page()["apple"]
    assert apple["client_id"] == "net.fam.web"
    assert apple["redirect_uri"].endswith("/invite")


def _stub_apple(monkeypatch, subject="apple-1", email="ap@fam.test"):
    def fake(prov, token, nonce=""):
        return oauth.VerifiedIdentity(provider="apple", subject=subject,
                                      email=email, email_verified=True)
    monkeypatch.setattr(appmod.oauth, "verify", fake)


def test_apple_on_the_page_claims_and_stamps_the_visit(world, monkeypatch):
    inviter, code = _inviter(world)
    _stub_apple(monkeypatch)
    c = TestClient(appmod.app)
    visit = c.post(f"/api/invite/{code}/open").json()["visit"]
    r = c.post("/api/auth/provider", json={"provider": "apple", "id_token": "tok",
                                            "referral_code": code,
                                            "invite_visit": visit})
    assert r.status_code == 200, r.text
    user = r.json()["user_id"]
    assert world.WAITLIST.inviter_of(user) == inviter
    assert world.WAITLIST.status_of(user) == waitlist_mod.WAITLISTED
    assert world.INVITES.get(visit)["user_id"] == user


def test_apple_with_the_gate_off_keeps_the_inviter(world, monkeypatch):
    """The phase 0 audit's bug: `/api/auth/provider` called only the
    waitlist's half, so with the gate off the inviter was lost."""
    world.ACCOUNTS.new_account_status = "active"
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, waitlist=False))
    inviter, code = _inviter(world)
    world.ACCOUNTS.new_account_status = "active"
    _stub_apple(monkeypatch, subject="apple-2", email="ap2@fam.test")
    r = TestClient(appmod.app).post("/api/auth/provider", json={
        "provider": "apple", "id_token": "tok", "referral_code": code})
    user = r.json()["user_id"]
    assert world.WAITLIST.inviter_of(user) == inviter
    assert world.SOCIAL.is_following(user, inviter)
    assert world.SOCIAL.is_following(inviter, user)


def test_an_invite_follow_is_recorded_as_one():
    assert social_mod.follow_via("invite") == "invite"


# --- the let-in email ----------------------------------------------------------

def test_the_let_in_email_goes_to_the_invite_page_once_fam_is_on_the_app_store():
    install = waitlist_notify.install_link("https://fam.test", "CLAIM1")
    assert install == "https://fam.test/invite?c=CLAIM1"
    text = waitlist_notify.email_body("Ann", "https://fam.test/claim/CLAIM1",
                                      "https://fam.test/app", 0,
                                      testflight="https://testflight.apple.com/join/X",
                                      install=install)
    assert install in text and "testflight.apple.com" not in text
    html_text = waitlist_notify.email_html("Ann", "https://fam.test/claim/CLAIM1",
                                           "https://fam.test/app", 0,
                                           testflight="https://testflight.apple.com/join/X",
                                           install=install)
    assert install in html_text and "Get FAM" in html_text
    assert "testflight.apple.com" not in html_text
    # Without the App Store link the beta's steps are unchanged.
    beta = waitlist_notify.email_body("Ann", "https://fam.test/claim/C",
                                      "https://fam.test/app", 0,
                                      testflight="https://testflight.apple.com/join/X")
    assert "testflight.apple.com/join/X" in beta and "/invite?c=" not in beta


# --- the page ------------------------------------------------------------------

PAGE = (ROOT / "static" / "invite.html").read_text(encoding="utf-8")


def test_the_page_claims_through_the_existing_joins_and_names_itself():
    assert '"/api/waitlist/join"' in PAGE and '"/api/auth/signup"' in PAGE
    assert '"/api/auth/provider"' in PAGE
    assert "invite_visit: visit" in PAGE
    assert '"web/invite"' in PAGE
    # The sample is a replay of kept audio, never a write.
    assert "cachedOnly: true" in PAGE
    # Apple's script is loaded only when the server sent its config.
    assert "if (data.apple)" in PAGE
