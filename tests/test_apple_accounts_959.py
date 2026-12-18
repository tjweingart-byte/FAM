"""§960 (signup-streamlining-spec.md, phase 3): Apple accounts are whole.

Apple hands its name to the app once, never in the token (F5): the app sends
it as `full_name`, and it names a new account, or one with no name yet, and
nothing else (D9). A Hide My Email address reaches the account but is
nobody's own (F4): it is flagged on `/api/auth/me`, `/api/account` and the
admin's rows, and drawn as "Apple · private email" (D10); the admin counts
the relay accounts and their let-in mail (F6)."""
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
import messages as messages_mod
import oauth
import preferences as prefs_mod
import social as social_mod
import viral_loops as vl_mod
import waitlist as waitlist_mod

ROOT = pathlib.Path(__file__).resolve().parent.parent
SWIFT = ROOT / "ios" / "FAM" / "FAM"
RELAY = "x7k2q9@privaterelay.appleid.com"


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
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(appmod.settings, waitlist=gate))
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "admin-secret")
    return acc, wl


@pytest.fixture
def open_world(tmp_path, monkeypatch):
    return _world(tmp_path, monkeypatch, gate=False)


@pytest.fixture
def gated_world(tmp_path, monkeypatch):
    return _world(tmp_path, monkeypatch, gate=True)


def _apple(monkeypatch, *, subject="apple-1", email="", name="", private=False):
    def fake(prov, token, nonce=""):
        return oauth.VerifiedIdentity(provider="apple", subject=subject, email=email,
                                      email_verified=bool(email), name=name,
                                      private_email=private)
    monkeypatch.setattr(appmod.oauth, "verify", fake)


def _sign_in(c, **extra):
    r = c.post("/api/auth/provider", json={"provider": "apple", "id_token": "t",
                                           "accept_terms": True, **extra})
    assert r.status_code == 200, r.text
    return r.json()


# --- the token's claim -------------------------------------------------------

def test_the_private_email_claim_is_read_as_apple_sends_it():
    """Apple sends `is_private_email` as the string "true"; "false" must not
    read as True (`bool("false")` is)."""
    assert oauth._claim_true("true") and oauth._claim_true(True)
    assert not oauth._claim_true("false") and not oauth._claim_true(None)
    claimed = oauth.VerifiedIdentity("apple", "s", email="me@example.com", private_email=True)
    assert claimed.is_private_relay
    assert oauth.VerifiedIdentity("apple", "s", email=RELAY).is_private_relay
    assert not oauth.VerifiedIdentity("apple", "s", email="me@example.com").is_private_relay


# --- the name (D9) -----------------------------------------------------------

def test_apples_name_names_a_new_account_cleaned_as_a_typed_name(open_world, monkeypatch):
    acc, _ = open_world
    _apple(monkeypatch, email=RELAY, private=True)
    c = TestClient(appmod.app)
    body = _sign_in(c, full_name="  Ada   Lovelace ")
    assert body["is_new"] is True and body["display_name"] == "Ada Lovelace"
    assert acc.account(body["user_id"])["display_name"] == "Ada Lovelace"


def test_the_tokens_own_name_comes_first(open_world, monkeypatch):
    _apple(monkeypatch, name="Token Name")
    body = _sign_in(TestClient(appmod.app), full_name="Sent Name")
    assert body["display_name"] == "Token Name"


def test_a_name_never_replaces_one_the_account_has(open_world, monkeypatch):
    acc, _ = open_world
    _apple(monkeypatch)
    c = TestClient(appmod.app)
    user = _sign_in(c, full_name="First Name")["user_id"]
    acc._conn().execute("UPDATE accounts SET display_name = 'Chosen' WHERE user_id = ?", (user,))
    _sign_in(c, full_name="Apple Again")
    assert acc.account(user)["display_name"] == "Chosen"


def test_a_name_fills_an_account_that_has_none(open_world, monkeypatch):
    """Made by a client that sent no name (or before this): the next sign-in
    that carries one names it."""
    acc, _ = open_world
    _apple(monkeypatch)
    c = TestClient(appmod.app)
    user = _sign_in(c)["user_id"]
    assert acc.account(user)["display_name"] == ""
    _sign_in(c, full_name="Grace Hopper")
    assert acc.account(user)["display_name"] == "Grace Hopper"


def test_linking_apple_names_an_unnamed_account_only(open_world, monkeypatch):
    """Case 2, Apple linked from Settings: an email account with no name
    takes Apple's; one with a name keeps it."""
    acc, _ = open_world
    c = TestClient(appmod.app)
    r = c.post("/api/auth/signup", json={"email": "link@example.com", "password": "password12",
                                         "accept_terms": True})
    user = r.json()["user_id"]
    _apple(monkeypatch, subject="apple-link")
    _sign_in(c, full_name="Linked Name")
    assert acc.account(user)["display_name"] == "Linked Name"
    _apple(monkeypatch, subject="apple-link-2")
    _sign_in(c, full_name="Other Name")
    assert acc.account(user)["display_name"] == "Linked Name"


def test_an_installed_client_that_sends_no_name_signs_in_as_before(open_world, monkeypatch):
    _apple(monkeypatch)
    body = _sign_in(TestClient(appmod.app))
    assert body["display_name"] == "" and body["is_new"] is True
    assert "full_name" in appmod.ProviderRequest.model_fields
    assert appmod.ProviderRequest.model_fields["full_name"].default == ""


# --- the relay flag (D10) ----------------------------------------------------

def test_a_relay_address_is_flagged_on_me_account_and_the_sign_in(open_world, monkeypatch):
    _apple(monkeypatch, email=RELAY, private=True)
    c = TestClient(appmod.app)
    assert _sign_in(c)["email_private_relay"] is True
    assert c.get("/api/auth/me").json()["email_private_relay"] is True
    page = c.get("/api/account").json()
    assert page["email_private_relay"] is True and page["email"] == RELAY


def test_an_own_address_is_not_flagged(open_world, monkeypatch):
    _apple(monkeypatch, email="me@example.com")
    c = TestClient(appmod.app)
    _sign_in(c)
    assert c.get("/api/auth/me").json()["email_private_relay"] is False
    assert c.get("/api/account").json()["email_private_relay"] is False
    assert TestClient(appmod.app).get("/api/auth/me").json().get("email_private_relay") in (False, None)


def test_apples_claim_is_kept_and_preferred_and_the_suffix_answers_for_old_accounts(open_world):
    acc, _ = open_world
    acc._conn().execute("INSERT INTO accounts (user_id, email, password, created) VALUES"
                        " ('u_claim', 'odd@example.com', '', 1), ('u_old', ?, '', 1),"
                        " ('u_own', 'own@example.com', '', 1)", (RELAY,))
    acc._link("u_claim", "apple", "s-claim", "odd@example.com", 1, private_email=True)
    acc._link("u_old", "apple", "s-old", RELAY, 1)
    assert acc.email_private_relay("u_claim") and acc.email_private_relay("u_old")
    assert not acc.email_private_relay("u_own")
    assert acc.relay_user_ids() == {"u_claim", "u_old"}
    # A later sign-in that carries no address keeps the flag with the address.
    acc._link("u_claim", "apple", "s-claim", "", 2)
    assert acc.email_private_relay("u_claim")


# --- the admin (D10, F6) -----------------------------------------------------

def test_the_admin_tags_relay_accounts_and_counts_their_mail(gated_world, monkeypatch):
    acc, wl = gated_world
    _apple(monkeypatch, email=RELAY, private=True)
    relay_user = _sign_in(TestClient(appmod.app), full_name="Hidden Person")["user_id"]
    c = TestClient(appmod.app)
    own = c.post("/api/waitlist/join", json={"email": "own@example.com",
                                             "accept_terms": True}).json()["user_id"]
    wl.enqueue(relay_user, waitlist_mod.NOTIFY_EMAIL)
    body = TestClient(appmod.app).get("/api/admin/waitlist",
                                      headers={"X-Admin-Token": "admin-secret"}).json()
    rows = {r["user_id"]: r for r in body["rows"]}
    assert rows[relay_user]["relay"] is True and rows[relay_user]["name"] == "Hidden Person"
    assert rows[own]["relay"] is False
    assert body["notices"]["relay"] == {"accounts": 1, "pending": 1, "sent": 0}
    page = (ROOT / "admin_ui" / "waitlist.html").read_text(encoding="utf-8")
    assert "function relayTag(r)" in page and "relayTag(r)" in page.split("function relayTag", 1)[1]
    assert "APP_STORE.md, Part A, step 8" in page


# --- the clients -------------------------------------------------------------

def test_the_iphone_sends_apples_name_and_never_draws_a_relay_address():
    api = (SWIFT / "API.swift").read_text(encoding="utf-8")
    assert 'body["full_name"] = String(fullName.prefix(200))' in api
    assert "let emailPrivateRelay: Bool?" in api and "var shownEmail: String" in api
    sign = (SWIFT / "Views" / "ProviderSignIn.swift").read_text(encoding="utf-8")
    assert "name: Self.fullName(credential.fullName)" in sign
    assert "parts?.givenName, parts?.familyName" in sign
    for name in ("SettingsView.swift", "ProfileEdit.swift"):
        swift = (SWIFT / "Views" / name).read_text(encoding="utf-8")
        assert 'SetRow(label: "Signed in as", value: model.listener?.shownEmail ?? "")' in swift, name
        assert 'value: model.listener?.email ?? ""' not in swift, name
    first = (SWIFT / "Views" / "FirstRun.swift").read_text(encoding="utf-8")
    assert "listener.shownEmail" in first
    # D19: the keyboard only for an empty name.
    edit = (SWIFT / "Views" / "ProfileEdit.swift").read_text(encoding="utf-8")
    assert "if !editing && name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {" in edit


def test_the_web_sends_apples_name_and_never_draws_a_relay_address():
    invite = (ROOT / "static" / "invite.html").read_text(encoding="utf-8")
    assert "invite_visit: visit, full_name: fullName" in invite
    assert "nm.firstName, nm.lastName" in invite
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "function shownEmail(){" in page
    assert 'settingsRow("Signed in as", escapeHtml(AUTH.email)' not in page
    assert "Signed in as <b>' + escapeHtml(AUTH.email)" not in page
