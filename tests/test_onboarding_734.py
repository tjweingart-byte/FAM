"""The two doors (PROBLEMS.md §734): the owner's Round 2 onboarding - flow 01
for a fresh download, flow 06 for an invite - and what the server under them
had to learn: a texted code that is the account, the moments that set the
daily reminder, and an invite link that opens on the inviter."""
from __future__ import annotations

import os
import re
import sys
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod  # noqa: E402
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


@pytest.fixture
def texts(monkeypatch):
    """Twilio, answered here: every text sent, by number."""
    sent: list = []
    monkeypatch.setattr(appmod.sms_mod, "status",
                        lambda: {"available": True, "reason": ""})

    def send(to, body):
        sent.append((to, body))
        return appmod.sms_mod.SENT
    monkeypatch.setattr(appmod.sms_mod, "send", send)
    return sent


_n = [0]


def number() -> str:
    """A number nobody else in this run has."""
    _n[0] += 1
    return "+1555%07d" % (secrets.randbelow(10 ** 6) * 10 + _n[0] % 10)


def code_in(texts, phone) -> str:
    body = [b for to, b in texts if to == phone][-1]
    return re.match(r"(\d{6}) is your FAM code", body).group(1)


def join_by_text(c: TestClient, texts, phone: str, **extra):
    assert c.post("/api/auth/phone/start", json={"phone": phone}).status_code == 200
    return c.post("/api/auth/phone/finish",
                  json={"phone": phone, "code": code_in(texts, phone),
                        "accept_terms": True, **extra})


# --- the texted code ---------------------------------------------------------

def test_no_texting_says_why_and_sends_nothing(monkeypatch):
    monkeypatch.setattr(appmod.sms_mod, "status",
                        lambda: {"available": False, "reason": "Texting is not set up."})
    c = TestClient(appmod.app)
    assert c.get("/api/auth/phone").json() == {"available": False,
                                               "reason": "Texting is not set up."}
    r = c.post("/api/auth/phone/start", json={"phone": "+15550001111"})
    assert r.status_code == 503 and "not set up" in r.json()["error"]


def test_a_code_makes_an_account_with_no_password(texts):
    c = TestClient(appmod.app)
    me = c.get("/api/auth/me").json()["user_id"]
    phone = number()
    r = join_by_text(c, texts, phone)
    assert r.status_code == 200, r.text
    body = r.json()
    # On the listener id this device already had, as a sign-up is.
    assert body["is_new"] and body["user_id"] == me and body["phone"] == phone
    assert body["password_needed"] is False
    now = c.get("/api/auth/me").json()
    assert now["authenticated"] and now["phone"] == phone
    # The number is its way in: never asked to set a password (§606).
    assert now.get("password_needed") in (False, None)
    assert appmod._password_needed(me) is False


def test_the_same_number_signs_back_in_on_another_device(texts, monkeypatch):
    # A second code at once would wait out the resend window.
    monkeypatch.setattr(accounts_mod, "PHONE_RESEND_SECONDS", 0)
    first = TestClient(appmod.app)
    phone = number()
    owner = join_by_text(first, texts, phone).json()["user_id"]
    other = TestClient(appmod.app)
    r = join_by_text(other, texts, phone)
    assert r.status_code == 200 and r.json()["is_new"] is False
    assert other.get("/api/auth/me").json()["user_id"] == owner


def test_a_wrong_code_is_refused_and_five_spend_it(texts):
    c = TestClient(appmod.app)
    phone = number()
    c.post("/api/auth/phone/start", json={"phone": phone})
    right = code_in(texts, phone)
    wrong = "000000" if right != "000000" else "111111"
    for _ in range(accounts_mod.PHONE_MAX_ATTEMPTS):
        r = c.post("/api/auth/phone/finish", json={"phone": phone, "code": wrong,
                                                   "accept_terms": True})
        assert r.status_code in (400, 429)
    r = c.post("/api/auth/phone/finish", json={"phone": phone, "code": right,
                                               "accept_terms": True})
    assert r.status_code in (400, 429)
    assert not c.get("/api/auth/me").json()["authenticated"]


def test_a_new_account_needs_the_terms(texts, monkeypatch):
    monkeypatch.setattr(appmod, "_client_draws_terms", lambda request: True)
    c = TestClient(appmod.app)
    phone = number()
    c.post("/api/auth/phone/start", json={"phone": phone})
    code = code_in(texts, phone)
    r = c.post("/api/auth/phone/finish", json={"phone": phone, "code": code})
    assert r.status_code == 400 and "terms" in r.json()["error"].lower()
    # The missing tick did not spend the code.
    r = c.post("/api/auth/phone/finish", json={"phone": phone, "code": code,
                                               "accept_terms": True})
    assert r.status_code == 200, r.text


def test_a_number_typed_at_a_sign_up_is_never_opened_by_a_code(texts):
    """Somebody could have typed my number on their account; my holding the
    number must not open theirs."""
    phone = number()
    theirs = TestClient(appmod.app)
    assert theirs.post("/api/auth/signup", json={
        "email": f"typed{secrets.token_hex(4)}@example.com", "password": "password12",
        "phone": phone, "accept_terms": True}).status_code == 200
    mine = TestClient(appmod.app)
    r = join_by_text(mine, texts, phone)
    assert r.status_code == 409
    assert not mine.get("/api/auth/me").json()["authenticated"]


def test_a_code_is_asked_for_at_most_once_in_thirty_seconds(texts):
    c = TestClient(appmod.app)
    phone = number()
    assert c.post("/api/auth/phone/start", json={"phone": phone}).status_code == 200
    for _ in range(2):
        r = c.post("/api/auth/phone/start", json={"phone": phone})
        # Said plainly: nobody waits for a text that is not coming.
        assert r.status_code == 429 and "a moment ago" in r.json()["error"]
    assert len([1 for to, _b in texts if to == phone]) == 1
    assert accounts_mod.PHONE_RESEND_SECONDS == 30


def test_a_number_with_no_country_code_says_what_to_fix(texts):
    r = TestClient(appmod.app).post("/api/auth/phone/start", json={"phone": "5551234567"})
    assert r.status_code == 400 and "country code" in r.json()["error"]


def test_the_text_reads_as_a_code():
    text = appmod._phone_code_text("419273")
    assert text.startswith("419273 is your FAM code.")


# --- the moments --------------------------------------------------------------

def test_moments_are_cleaned_and_the_first_sets_the_daily_reminder(texts):
    c = TestClient(appmod.app)
    join_by_text(c, texts, number())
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

def _sarah(texts):
    c = TestClient(appmod.app)
    join_by_text(c, texts, number())
    assert c.post("/api/me", json={"name": "Sarah", "handle": f"sarah{secrets.token_hex(3)}"}).status_code == 200
    assert c.post("/api/preferences", json={"topics": ["Wine country", "Padres"]}).status_code == 200
    return c


def test_an_invite_opens_on_the_inviter_and_her_topics(texts):
    sarah = _sarah(texts)
    mine = sarah.get("/api/invite").json()
    assert mine["link"].endswith("/app?invite=" + mine["code"])
    door = TestClient(appmod.app).get("/api/invite/" + mine["code"]).json()
    assert door["name"] == "Sarah"
    assert "Padres" in door["topics"] and "Wine country" in door["topics"]
    assert "user_id" not in door


def test_private_mode_keeps_her_topics_off_the_door(texts):
    sarah = _sarah(texts)
    sarah.post("/api/preferences", json={"private_mode": True})
    code = sarah.get("/api/invite").json()["code"]
    door = TestClient(appmod.app).get("/api/invite/" + code).json()
    assert door["name"] == "Sarah" and door["topics"] == []


def test_an_unknown_invite_is_a_404():
    assert TestClient(appmod.app).get("/api/invite/NOPE1234").status_code == 404


def test_joining_by_an_invite_makes_you_friends(texts):
    sarah = _sarah(texts)
    code = sarah.get("/api/invite").json()["code"]
    me = TestClient(appmod.app)
    r = join_by_text(me, texts, number(), referral_code=code)
    assert r.status_code == 200
    mine, hers = r.json()["user_id"], sarah.get("/api/auth/me").json()["user_id"]
    assert hers in {p["user_id"] for p in appmod.SOCIAL.following(mine)}
    assert mine in {p["user_id"] for p in appmod.SOCIAL.following(hers)}


# --- the app ------------------------------------------------------------------

def test_the_shell_is_in_the_app():
    for piece in ('id="screen-ob"', "class=\"ob-head\"", "class=\"ob-stage\"",
                  "class=\"ob-dock\"", "--dur-line:300ms", "--dur-line-stagger:80ms",
                  "--dur-notif-cycle:2600ms"):
        assert piece in INDEX, piece


def test_popular_is_only_what_three_accounts_follow(texts):
    for _ in range(3):
        c = TestClient(appmod.app)
        join_by_text(c, texts, number())
        c.post("/api/preferences", json={"topics": ["Padres"]})
    for _ in range(2):
        c = TestClient(appmod.app)
        join_by_text(c, texts, number())
        c.post("/api/preferences", json={"topics": ["Golf"]})
    popular = TestClient(appmod.app).get("/api/follow/popular").json()["topics"]
    assert "Padres" in popular and "Golf" not in popular


def _onboarding_js() -> str:
    start = INDEX.index("  var Onboarding = (function(){")
    return INDEX[start:INDEX.index("  })();", start)]


def test_the_web_door_draws_nothing_it_cannot_do():
    js = _onboarding_js()
    # Apple and Google are the iPhone app's: the web cannot complete them.
    assert "Apple" not in js.replace("Apple and Google pills", "")
    assert ">Google<" not in js
    # No count of friends nobody has (rule no-dead-controls).
    assert "friends listening" not in js
    # A lock-screen notification only of a kind FAM sends: no friend's vibe.
    assert "vibed" not in js


def test_the_number_step_has_the_terms_box_and_no_skip():
    js = _onboarding_js()
    assert 'id="obTerms"' in js and 'type="checkbox"' in js
    assert 'hideSkip = name === "account"' in js


def test_while_the_waitlist_runs_joining_is_still_the_websites():
    js = _onboarding_js()
    assert 'if(waitlistDoor()){ location.href = "/waitlist"; return; }' in js
    assert 'location.href = "/waitlist?referralCode=" + encodeURIComponent(code)' in js


def test_reduced_motion_is_a_150ms_crossfade():
    js = _onboarding_js()
    assert "var FADE = 150;" in js
    assert "if(list.length < 3 || reduced()) return;" in js   # the loop never starts


def test_signed_out_boot_opens_the_door():
    boot = INDEX.split("function bootToFirstScreen(){", 1)[1].split("\n  }\n", 1)[0]
    assert "Onboarding.boot()" in boot
    route = INDEX.split("function routeFirstScreen(){", 1)[1].split("\n  }\n", 1)[0]
    assert "Onboarding.door({ quiet: true })" in route
    assert 'showScreen("welcome")' not in route


def test_a_follow_card_waits_until_they_are_through_the_door():
    popup = INDEX.split("function showFollowerPopup(person){", 1)[1].split("\n  }\n", 1)[0]
    assert 'getElementById("screen-ob")' in popup and "onDoor" in popup
