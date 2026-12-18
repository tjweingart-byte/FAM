"""§960 (signup-streamlining-spec.md, phase 4): no second accounts.

D12: Continue with Apple, with an address Apple verified that is not a relay
and belongs to an account whose only way in is the emailed one-tap link,
signs in to that account - and every near-miss makes a new account as before.
D13: a new, empty account made by Apple or Google asks "Find my account";
FAM mails the address's existing link, the same sentence whether or not the
address is known; opening the link on that phone moves the sign-in (its
Apple token with it) onto the older account and deletes the empty one. An
account that is not empty is refused, and nothing is merged. The admin gets
a read-only list of likely second accounts."""
from __future__ import annotations

import dataclasses
import os
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod
import app as appmod
import mail
import messages as messages_mod
import oauth
import preferences as prefs_mod
import social as social_mod
import viral_loops as vl_mod
import waitlist as waitlist_mod

ROOT = pathlib.Path(__file__).resolve().parent.parent
SWIFT = ROOT / "ios" / "FAM" / "FAM"
EMAIL = "joined@fam.test"
RELAY = "x7k2q9@privaterelay.appleid.com"
ADMIN = {"X-Admin-Token": "admin-secret"}


def _world(tmp_path, monkeypatch, gate: bool):
    acc = accounts_mod.AccountStore(str(tmp_path / "accounts.db"))
    acc.new_account_status = "waitlisted" if gate else "active"
    wl = waitlist_mod.Waitlist(acc)
    monkeypatch.setattr(appmod, "ACCOUNTS", acc)
    monkeypatch.setattr(appmod, "WAITLIST", wl)
    monkeypatch.setattr(appmod, "SOCIAL", social_mod.SocialStore(str(tmp_path / "social.db")))
    monkeypatch.setattr(appmod, "PREFS", prefs_mod.PreferenceStore(str(tmp_path / "prefs.db")))
    monkeypatch.setattr(appmod, "MESSAGES", messages_mod.MessageStore(str(tmp_path / "msgs.db")))
    monkeypatch.setattr(appmod, "VIRAL_LOOPS", vl_mod.ViralLoops())
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(
        appmod.settings, waitlist=gate, support_email="help@fam.test"))
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "admin-secret")
    appmod._find_account_asked.clear()
    return acc, wl


@pytest.fixture
def world(tmp_path, monkeypatch):
    return _world(tmp_path, monkeypatch, gate=False)


@pytest.fixture
def gated(tmp_path, monkeypatch):
    return _world(tmp_path, monkeypatch, gate=True)


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(mail, "status", lambda: {"available": True, "reason": ""})
    monkeypatch.setattr(mail, "send",
                        lambda to, subject, body, html="": out.append((to, subject, body)) or True)
    monkeypatch.setattr(mail, "send_later", lambda to, subject, body: None)
    appmod._sign_in_link_sent.clear()
    return out


def _provider(monkeypatch, *, provider="apple", subject="apple-1", email="",
              verified=True, private=False):
    def fake(prov, token, nonce=""):
        return oauth.VerifiedIdentity(provider=provider, subject=subject, email=email,
                                      email_verified=verified, private_email=private)
    monkeypatch.setattr(appmod.oauth, "verify", fake)


def _sign_in(c, provider="apple", **extra):
    r = c.post("/api/auth/provider", json={"provider": provider, "id_token": "t",
                                           "accept_terms": True, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _email_join(email=EMAIL):
    """An email-only join: no password, no Apple or Google - link-only."""
    c = TestClient(appmod.app)
    r = c.post("/api/waitlist/join", json={"email": email})
    assert r.status_code == 200, r.text
    return c, r.json()["user_id"]


# --- D12: the narrow match ---------------------------------------------------

def test_apple_with_the_same_verified_address_signs_in_to_the_link_only_account(
        world, monkeypatch):
    acc, _ = world
    _member, old = _email_join()
    assert acc.link_only(old)
    _provider(monkeypatch, email=EMAIL.upper())
    phone = TestClient(appmod.app)
    body = _sign_in(phone)
    assert body["user_id"] == old and body["is_new"] is False
    assert phone.get("/api/auth/me").json()["user_id"] == old
    assert [i["provider"] for i in acc.identities_for(old)] == ["email", "apple"]
    assert not acc.link_only(old)  # Apple is now a second way in


def test_a_waitlisted_link_only_account_is_matched_too(gated, monkeypatch):
    """Status is not asked: the person is as waitlisted as before, once."""
    acc, _ = gated
    _member, old = _email_join()
    assert acc.account(old)["status"] == "waitlisted"
    _provider(monkeypatch, email=EMAIL)
    assert _sign_in(TestClient(appmod.app))["user_id"] == old


@pytest.mark.parametrize("near_miss", [
    "password", "google_linked", "apple_linked", "relay_claim", "relay_suffix",
    "unverified", "google"])
def test_every_near_miss_makes_a_new_account(world, monkeypatch, near_miss):
    acc, _ = world
    email = RELAY if near_miss == "relay_suffix" else EMAIL
    _member, old = _email_join(email)
    if near_miss == "password":
        acc.set_password(old, "correct horse battery")
    if near_miss in ("google_linked", "apple_linked"):
        provider = "google" if near_miss == "google_linked" else "apple"
        acc._link(old, provider, f"{provider}-other", email, 1.0)
    _provider(monkeypatch,
              provider="google" if near_miss == "google" else "apple",
              subject="new-subject", email=email,
              verified=near_miss != "unverified",
              private=near_miss == "relay_claim")
    body = _sign_in(TestClient(appmod.app),
                    provider="google" if near_miss == "google" else "apple")
    assert body["user_id"] != old and body["is_new"] is True
    # The address stays the older account's; the new one has none.
    assert acc.account(body["user_id"])["email"] == ""


def test_a_demo_is_never_matched(world, monkeypatch):
    acc, _ = world
    demo, _token = acc.new_demo()
    acc._conn().execute("UPDATE accounts SET email = ? WHERE user_id = ?", (EMAIL, demo))
    assert not acc.link_only(demo)


def test_the_rule_and_its_exception_are_written_down():
    doc = accounts_mod.AccountStore.sign_in_with.__doc__
    assert "never a key" in doc and "One exception" in doc and "link_only" in doc
    assert "§960" in (ROOT / "ACCOUNTS.md").read_text(encoding="utf-8")


# --- D13: find my account ----------------------------------------------------

def _new_apple(monkeypatch, subject="apple-new"):
    _provider(monkeypatch, subject=subject, email=RELAY, private=True)
    phone = TestClient(appmod.app)
    body = _sign_in(phone, want_token=False)
    return phone, body["user_id"]


def test_find_my_account_says_the_same_for_known_and_unknown_addresses(
        world, monkeypatch, sent):
    _member, old = _email_join()
    phone, new = _new_apple(monkeypatch)
    assert phone.get("/api/auth/me").json()["joined_with_provider"] is True
    known = phone.post("/api/auth/find-account", json={"email": EMAIL})
    unknown = phone.post("/api/auth/find-account", json={"email": "nobody@fam.test"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert known.json()["detail"] == appmod.FIND_ACCOUNT_WORDS
    _wait_for(sent)
    assert [to for to, _s, _b in sent] == [EMAIL]
    assert "/claim/" in sent[0][2]


def _wait_for(sent, n=1):
    """The mail goes off the request (§960), so a moment may pass."""
    import time
    for _ in range(200):
        if len(sent) >= n:
            return
        time.sleep(0.01)


def test_find_my_account_mails_nothing_for_an_account_with_a_password(
        world, monkeypatch, sent):
    acc, _ = world
    _member, old = _email_join()
    acc.set_password(old, "correct horse battery")
    phone, _new = _new_apple(monkeypatch)
    r = phone.post("/api/auth/find-account", json={"email": EMAIL})
    assert r.status_code == 200 and r.json()["detail"] == appmod.FIND_ACCOUNT_WORDS
    assert not sent


def test_find_my_account_is_only_for_a_provider_made_account(world, sent):
    member, _old = _email_join()
    r = member.post("/api/auth/find-account", json={"email": "a@fam.test"})
    assert r.status_code in (401, 409)
    assert TestClient(appmod.app).get("/api/auth/me").json().get(
        "joined_with_provider") is False


def test_find_my_account_is_limited_per_account(world, monkeypatch, sent):
    phone, _new = _new_apple(monkeypatch)
    for _ in range(appmod.FIND_ACCOUNT_PER_HOUR):
        assert phone.post("/api/auth/find-account",
                          json={"email": "x@fam.test"}).status_code == 200
    r = phone.post("/api/auth/find-account", json={"email": "x@fam.test"})
    assert r.status_code == 429 and "help@fam.test" in r.json()["error"]


def _code(old):
    return appmod.WAITLIST.ensure_claim_code(old)


def test_the_link_moves_an_empty_apple_account_onto_the_older_one(
        world, monkeypatch, sent):
    acc, _ = world
    _member, old = _email_join()
    phone, new = _new_apple(monkeypatch)
    acc.keep_provider_token("apple", "apple-new", "refresh-1", "fam.app")
    old_session = phone.cookies.get("fam_session") or ""
    r = phone.post("/api/auth/link", json={"code": _code(old), "want_token": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["moved"] is True and body["user_id"] == old and body["session_token"]
    assert phone.get("/api/auth/me").json()["user_id"] == old
    # The Apple identity and its token moved; the empty account is gone.
    assert acc.user_for_identity("apple", "apple-new") == old
    assert acc.provider_tokens(old, "apple") == [("refresh-1", "fam.app")]
    assert acc.account(new) is None and acc.identities_for(new) == []
    assert acc.sessions_for(new) == []
    if old_session:
        assert acc.listener_for(old_session) is None or \
            acc.listener_for(old_session).user_id != new
    # Apple now signs in to the older account.
    assert _sign_in(TestClient(appmod.app))["user_id"] == old


def test_deleting_the_moved_account_still_revokes_apple(world, monkeypatch, sent):
    acc, _ = world
    _member, old = _email_join()
    phone, _new = _new_apple(monkeypatch)
    acc.keep_provider_token("apple", "apple-new", "refresh-1", "fam.app")
    assert phone.post("/api/auth/link", json={"code": _code(old)}).status_code == 200
    revoked = []
    monkeypatch.setattr(appmod.apple_tokens, "revoke_later",
                        lambda tokens: revoked.extend(tokens) or len(list(tokens)))
    appmod.erase_listener(old)
    assert revoked == [("refresh-1", "fam.app")]


@pytest.mark.parametrize("filled", ["topics", "friends", "messages", "handle",
                                    "ambassador", "invited"])
def test_an_account_that_is_not_empty_is_refused_and_nothing_moves(
        world, monkeypatch, sent, filled):
    acc, _ = world
    _member, old = _email_join()
    phone, new = _new_apple(monkeypatch)
    _member2, stranger = _email_join("stranger@fam.test")
    if filled == "topics":
        appmod.PREFS.save(new, topics=["f:nfl"])
    elif filled == "friends":
        appmod.SOCIAL.follow(new, stranger)
    elif filled == "messages":
        appmod.MESSAGES.send(stranger, new, text="hello")
    elif filled == "handle":
        appmod.SOCIAL.set_person(new, "Ada", "chosenname")
    elif filled == "ambassador":
        acc._conn().execute("UPDATE accounts SET ambassador_at = 1 WHERE user_id = ?", (new,))
    else:
        acc._conn().execute("UPDATE accounts SET referred_by = ? WHERE user_id = ?",
                            (new, stranger))
    assert appmod._account_empty_reason(new)
    r = phone.post("/api/auth/find-account", json={"email": EMAIL})
    assert r.status_code == 409 and "help@fam.test" in r.json()["error"]
    # The link is still the older account's way in (§950): it signs in
    # there, and moves and merges nothing.
    r = phone.post("/api/auth/link", json={"code": _code(old)})
    assert r.status_code == 200 and r.json()["user_id"] == old
    assert "moved" not in r.json()
    assert acc.account(new) is not None
    assert acc.user_for_identity("apple", "apple-new") == new


def test_the_inviter_alone_does_not_make_an_account_not_empty(world, monkeypatch):
    acc, wl = world
    _m, inviter = _email_join("inviter@fam.test")
    _phone, new = _new_apple(monkeypatch)
    acc._conn().execute("UPDATE accounts SET referred_by = ? WHERE user_id = ?",
                        (inviter, new))
    appmod.SOCIAL.follow(new, inviter)
    appmod.SOCIAL.follow(inviter, new)
    assert appmod._account_empty_reason(new) == ""


def test_the_link_still_signs_in_a_phone_that_is_not_a_provider_account(world):
    """Nothing changes for the §950 link opened anywhere else."""
    acc, wl = world
    _member, old = _email_join()
    r = TestClient(appmod.app).post("/api/auth/link", json={"code": _code(old)})
    assert r.status_code == 200 and r.json()["user_id"] == old
    assert "moved" not in r.json()


def test_the_link_in_a_browser_moves_too(world, monkeypatch, sent):
    acc, _ = world
    _member, old = _email_join()
    browser, new = _new_apple(monkeypatch)
    r = browser.get(f"/claim/{_code(old)}", follow_redirects=False)
    assert r.status_code == 303
    assert browser.get("/api/auth/me").json()["user_id"] == old
    assert acc.account(new) is None


# --- the admin's list --------------------------------------------------------

def test_the_admin_lists_likely_second_accounts(world, monkeypatch):
    acc, _ = world
    _m, older = _email_join()
    acc._conn().execute("UPDATE accounts SET created = created - 100 WHERE user_id = ?",
                        (older,))
    # A password keeps D12 from joining them, so the pair stays two accounts.
    acc.set_password(older, "correct horse battery")
    _provider(monkeypatch, subject="apple-2", email=EMAIL)
    apple = _sign_in(TestClient(appmod.app))["user_id"]
    assert apple != older
    assert TestClient(appmod.app).get("/api/admin/second-accounts").status_code == 404
    rows = TestClient(appmod.app).get("/api/admin/second-accounts",
                                      headers=ADMIN).json()["rows"]
    assert [(r["apple_account"], r["older_account"], r["why"]) for r in rows] == [
        (apple, older, "same address Apple asserted")]


def test_the_admin_page_shows_the_list():
    page = (ROOT / "admin_ui" / "waitlist.html").read_text(encoding="utf-8")
    assert "/api/admin/second-accounts" in page and "Likely second accounts" in page


# --- the clients -------------------------------------------------------------

def test_the_iphone_offers_find_my_account_and_handles_the_move():
    api = (SWIFT / "API.swift").read_text(encoding="utf-8")
    model = (SWIFT / "AppModel.swift").read_text(encoding="utf-8")
    assert '"api/v1/auth/find-account"' in api and "joinedWithProvider" in api
    assert "Already joined with an email?" in "".join(
        p.read_text(encoding="utf-8") for p in (SWIFT / "Views").glob("*.swift"))
    link = model.split("func signInWithLink(code: String) async {", 1)[1].split("\n    func ", 1)[0]
    assert "forgetEverything()" in link


def test_the_iphone_door_points_email_joiners_to_log_in_d14():
    door = (SWIFT / "Views" / "Door.swift").read_text(encoding="utf-8")
    assert "Joined with your email?" in door and "Log in with email" in door


def test_the_web_offers_find_my_account():
    site = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    app_page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for page in (site, app_page):
        assert "Already joined with an email?" in page
        assert "/api/auth/find-account" in page and "joined_with_provider" in page


def test_the_move_works_while_both_accounts_wait_on_the_list(gated, monkeypatch, sent):
    """The likeliest case: joined the waitlist by email, then Continue with
    Apple hiding the address - both waitlisted. The move needs no let-in."""
    acc, _ = gated
    _member, old = _email_join()
    phone, new = _new_apple(monkeypatch)
    assert acc.account(old)["status"] == acc.account(new)["status"] == "waitlisted"
    assert phone.post("/api/auth/find-account", json={"email": EMAIL}).status_code == 200
    r = phone.post("/api/auth/link", json={"code": _code(old), "want_token": True})
    assert r.status_code == 200 and r.json()["moved"] is True
    assert phone.get("/api/auth/me").json()["user_id"] == old
    assert acc.account(new) is None
