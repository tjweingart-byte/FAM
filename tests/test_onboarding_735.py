"""The two doors (PROBLEMS.md §735): the owner's Round 2 onboarding - flow 01
for a fresh download, flow 06 for an invite - and what the server under them
had to learn: the moments that set the daily reminder, an invite link that
opens on the inviter, and a "popular" list that is only what people follow.

The account is the app's own sign-up (email, password, phone if they like,
the Terms) and "Who are you?" follows it, at the owner's word (12.2): "that
step is important to have a full profile for a user"."""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import push as push_mod  # noqa: E402
import waitlist as waitlist_mod  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    # The invite code lives on the account row: the waitlist reads this
    # test's own accounts store, as tests/test_waitlist.py does.
    monkeypatch.setattr(appmod, "WAITLIST", waitlist_mod.Waitlist(appmod.ACCOUNTS))


def join(c: TestClient, **extra):
    """The door's account step: the ordinary sign-up."""
    return c.post("/api/auth/signup", json={
        "email": f"door{secrets.token_hex(5)}@example.com", "password": "password12",
        "accept_terms": True, **extra})


# --- no texted code ----------------------------------------------------------

def test_there_is_no_texted_code_sign_in():
    """The owner (12.2) chose email and account information over the deck's
    texted code: no route stays behind that could send paid texts."""
    c = TestClient(appmod.app)
    for path in ("/api/auth/phone/start", "/api/auth/phone/finish"):
        assert c.post(path, json={"phone": "+15550001111", "code": "123456"}).status_code in (404, 405)
    assert "/api/auth/phone" not in INDEX


# --- the moments --------------------------------------------------------------

def test_moments_are_cleaned_and_the_first_sets_the_daily_reminder():
    c = TestClient(appmod.app)
    assert join(c).status_code == 200
    r = c.post("/api/push/prefs", json={"moments": [
        {"id": "winding", "at": "21:15"}, {"id": "coffee", "at": "6:30"},
        {"id": "coffee", "at": "09:00"}, {"id": "space"}, {"id": "drive"}]})
    assert r.status_code == 200, r.text
    prefs = r.json()["prefs"]
    assert prefs["moments"] == [{"id": "coffee", "at": "06:30"},
                                {"id": "drive", "at": "07:45"},
                                {"id": "winding", "at": "21:15"}]
    # One reminder a day, at the first moment (rule mix-listen-time).
    assert prefs["daily_at"] == "06:30" and prefs["daily_source"] == "chosen"


def test_first_moment_is_the_earliest():
    assert push_mod.first_moment([{"id": "dinner"}, {"id": "drive", "at": "05:10"}]) == "05:10"
    assert push_mod.first_moment([]) == ""


# --- the invite door ---------------------------------------------------------

def _sarah():
    c = TestClient(appmod.app)
    assert join(c).status_code == 200
    assert c.post("/api/me", json={"name": "Sarah", "handle": f"sarah{secrets.token_hex(3)}"}).status_code == 200
    assert c.post("/api/preferences", json={"topics": ["soccer", "stocks", "My ex's band"]}).status_code == 200
    return c


def test_an_invite_opens_on_the_inviter_and_her_topics():
    sarah = _sarah()
    mine = sarah.get("/api/invite").json()
    # The invite page since §919 (beta-invite-onboarding-spec.md, phase 1).
    assert mine["link"].endswith("/invite/" + mine["code"])
    door = TestClient(appmod.app).get("/api/invite/" + mine["code"]).json()
    assert door["name"] == "Sarah"
    assert "Soccer" in door["topics"] and "Stocks & Economy" in door["topics"]
    # Something typed is never shown to whoever holds the link.
    assert "My ex's band" not in door["topics"]
    assert "user_id" not in door


def test_while_the_waitlist_runs_an_invite_is_the_same_page(monkeypatch):
    """§919: one invite page, gate on or off; claiming there while the
    waitlist runs puts the person in line (the owner 12.16)."""
    sarah = _sarah()
    import dataclasses
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(appmod.settings, waitlist=True))
    mine = sarah.get("/api/invite").json()
    assert mine["link"].endswith("/invite/" + mine["code"])


def test_private_mode_keeps_her_topics_off_the_door():
    sarah = _sarah()
    sarah.post("/api/preferences", json={"private_mode": True})
    code = sarah.get("/api/invite").json()["code"]
    door = TestClient(appmod.app).get("/api/invite/" + code).json()
    assert door["name"] == "Sarah" and door["topics"] == []


def test_an_unknown_invite_is_a_404():
    assert TestClient(appmod.app).get("/api/invite/NOPE1234").status_code == 404


def test_signing_up_by_an_invite_makes_you_friends():
    sarah = _sarah()
    code = sarah.get("/api/invite").json()["code"]
    me = TestClient(appmod.app)
    r = join(me, referral_code=code)
    assert r.status_code == 200, r.text
    mine, hers = r.json()["user_id"], sarah.get("/api/auth/me").json()["user_id"]
    assert hers in {p["user_id"] for p in appmod.SOCIAL.following(mine)}
    assert mine in {p["user_id"] for p in appmod.SOCIAL.following(hers)}


def test_popular_is_only_what_three_accounts_follow():
    for topic, n in (("soccer", 3), ("politics", 2), ("Our street's club", 3)):
        for _ in range(n):
            c = TestClient(appmod.app)
            join(c)
            c.post("/api/preferences", json={"topics": [topic]})
    appmod._POPULAR_MEMO.update(at=0.0)
    popular = TestClient(appmod.app).get("/api/follow/popular").json()["topics"]
    # By its name, never its id; under three, or typed, is not drawn.
    assert "Soccer" in popular and "soccer" not in popular
    assert "Politics" not in popular and "Our street's club" not in popular


def test_popular_leaves_private_mode_out():
    for _ in range(3):
        c = TestClient(appmod.app)
        join(c)
        c.post("/api/preferences", json={"topics": ["technology"], "private_mode": True})
    appmod._POPULAR_MEMO.update(at=0.0)
    assert "Technology" not in TestClient(appmod.app).get("/api/follow/popular").json()["topics"]


# --- the app ------------------------------------------------------------------

def _onboarding_js() -> str:
    start = INDEX.index("  var Onboarding = (function(){")
    return INDEX[start:INDEX.index("  })();", start)]


def test_the_shell_is_in_the_app():
    for piece in ('id="screen-ob"', "class=\"ob-head\"", "class=\"ob-stage\"",
                  "class=\"ob-dock\"", "--dur-line:300ms", "--dur-line-stagger:80ms",
                  "--dur-notif-cycle:2600ms"):
        assert piece in INDEX, piece


def test_the_account_is_email_and_a_password_and_the_terms():
    js = _onboarding_js()
    for piece in ('id="obEmail"', 'id="obPassword"', 'id="obPhone"', 'id="obTerms"',
                  '"/api/auth/signup"', '"/api/auth/login"'):
        assert piece in js, piece
    assert "Text Me a Code" not in js


def test_who_are_you_follows_the_account_on_both_doors():
    js = _onboarding_js()
    assert '["account", "profile", "topics", "moments", "alerts"]' in js     # 06
    assert '["topics", "moments", "alerts", "account", "profile"]' in js     # 01
    # The same form as Edit profile, hosted, never a second copy of it.
    assert 'document.querySelector("#screen-identity .entry-wrap")' in js
    assert 'id="identityName"' not in js
    assert "saveIdentity();" in js
    after = INDEX.split("function afterIdentity(){", 1)[1].split("\n  }\n", 1)[0]
    assert "Onboarding.hostingProfile()" in after
    # And neither has a Skip.
    assert 'hideSkip = name === "account" || name === "profile"' in js


def test_the_web_door_draws_nothing_it_cannot_do():
    js = _onboarding_js()
    assert "Apple" not in js.replace("Apple and Google pills", "")
    assert ">Google<" not in js
    assert "friends listening" not in js
    assert "vibed" not in js


def test_while_the_waitlist_runs_joining_stays_in_the_app():
    """§743 (the owner 12.3: "it should stay within the app"), reversing
    this test's old "joining is the website's": the door is the account step
    alone, an invite's code is carried as the referral, and a waitlisted
    account sees its place in the app."""
    js = _onboarding_js()
    assert "location.href =" not in js
    assert 'if(kind !== "member" && waitlistDoor()) return ["account"];' in js
    assert "referral = code;" in js
    assert "if(onWaitlist()){ referral = \"\"; openWaitlistScreen(); return; }" in js


def test_reduced_motion_is_a_150ms_crossfade():
    js = _onboarding_js()
    assert "var FADE = 150;" in js
    assert "if(list.length < 3 || reduced()) return;" in js


def test_signed_out_boot_opens_the_door():
    boot = INDEX.split("function bootToFirstScreen(){", 1)[1].split("\n  }\n", 1)[0]
    assert "Onboarding.boot()" in boot
    route = INDEX.split("function routeFirstScreen(){", 1)[1].split("\n  }\n", 1)[0]
    assert "Onboarding.door({ quiet: true })" in route
    assert 'showScreen("welcome")' not in route


def test_a_follow_card_waits_until_they_are_through_the_door():
    popup = INDEX.split("function showFollowerPopup(person){", 1)[1].split("\n  }\n", 1)[0]
    assert 'getElementById("screen-ob")' in popup and "onDoor" in popup
