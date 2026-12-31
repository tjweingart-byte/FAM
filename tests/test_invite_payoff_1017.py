"""What the sender gets back (PROBLEMS.md §1017, sealed-invitation-plan.md
phase 4): who joined by their invite, the envelope that opens beside them
once, and the code that carries an invite past the App Store. The motion is
`tools/smoke_invite.py`; the whole loop on two phones is
`ios/FAM/Demo/film_loop.py`.
"""
from __future__ import annotations

import dataclasses
import os
import pathlib
import re
import sqlite3
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod
import invites as invites_mod

from test_invite_page_phase1 import DESKTOP, IPHONE, PASSWORD, world  # noqa: F401 - a fixture

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
WAITING = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
PAGE = (ROOT / "static" / "invite.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"
STORE = "https://apps.apple.com/app/fam/id1"


def _live(world, monkeypatch):
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(
        appmod.settings, waitlist=False, app_store_url=STORE))
    world.ACCOUNTS.new_account_status = "active"


def _member(world, email="brady@fam.test", name="Brady Fam", handle="brady", **more):
    client = TestClient(world.app)
    joined = client.post("/api/auth/signup", json={
        "email": email, "password": PASSWORD, "accept_terms": True, **more})
    assert joined.status_code == 200, joined.text
    if name:
        assert client.post("/api/me", json={"name": name, "handle": handle}).status_code == 200
    return client


def _invite(client, name="TJ"):
    made = client.post("/api/invite/named", json={"first_name": name})
    assert made.status_code == 200, made.text
    return made.json()["token"]


def _code(world, token):
    page = TestClient(world.app).get(f"/i/{token}", headers={"User-Agent": IPHONE}).text
    return re.search(r'<b class="code">(\w+)</b>', page).group(1)


# --- on the waitlist ---------------------------------------------------------------

def test_the_waitlists_page_says_who_came_until_it_has_been_seen(world):
    brady = _member(world)
    token = _invite(brady)
    # What the claim on the invite's own page sends.
    tj = TestClient(world.app)
    assert tj.post("/api/waitlist/join", json={
        "email": "tj@fam.test", "referral_code": token}).status_code == 200
    friend, = brady.get("/api/waitlist/me").json()["fam"]
    assert friend["name"] == "TJ"                     # they gave an email alone
    assert friend["invitation"] == {
        "token": token, "line": "TJ opened your invitation and joined the list."}

    # Opening the envelope is the sender's, and once.
    assert tj.post(f"/api/invite/named/{token}/step", json={"step": "seen"}).status_code != 200
    assert brady.post(f"/api/invite/named/{token}/step", json={"step": "seen"}).status_code == 200
    friend, = brady.get("/api/waitlist/me").json()["fam"]
    assert friend["name"] == "TJ" and not friend["invitation"]


def test_an_unused_invite_cannot_be_seen(world):
    brady = _member(world)
    token = _invite(brady)
    brady.post(f"/api/invite/named/{token}/step", json={"step": "seen"})
    assert not world.INVITES.named.get(token)["seen_at"]


def test_the_name_typed_is_the_inviters_alone(world):
    brady = _member(world)
    token = _invite(brady, "Teejay")
    tj = TestClient(world.app)
    tj.post("/api/waitlist/join", json={"email": "tj@fam.test", "referral_code": token})
    # Nobody else's lists, and not the friend's own page, learn it.
    assert "Teejay" not in tj.get("/api/waitlist/me").text
    other = _member(world, "sam@fam.test", "Sam", "sam")
    assert "Teejay" not in other.get("/api/friends").text


# --- in the app ----------------------------------------------------------------------

def test_the_code_on_the_card_is_the_invite(world, monkeypatch):
    _live(world, monkeypatch)
    brady = _member(world)
    token = _invite(brady)
    code = _code(world, token)
    assert len(code) == invites_mod.SHORT_CODE_LENGTH and code == code.upper()
    assert _code(world, token) == code                # the same every time
    # Typed into "I Have an Invite", whatever its case, or the link pasted.
    phone = TestClient(world.app)
    for typed in (code, code.lower(), token):
        who = phone.get(f"/api/invite/{typed}").json()
        assert who["name"] == "Brady Fam" and who["code"] == token

    tj = _member(world, "tj@fam.test", name="", referral_code=token)
    assert tj.get("/api/auth/me").status_code == 200
    page = brady.get("/api/friends").json()
    line = "TJ opened your invitation and joined FAM."
    assert page["friends"][0]["invitation"]["line"] == line
    assert page["friends"][0]["name"] == "TJ"
    told = brady.get("/api/notifications?since=0").json()["follows"]
    assert [p["invitation"]["line"] for p in told] == [line]


def test_the_code_is_only_where_the_page_leaves_for_the_app_store(world, monkeypatch):
    brady = _member(world)
    token = _invite(brady)
    html = TestClient(world.app).get(f"/i/{token}", headers={"User-Agent": IPHONE}).text
    assert 'class="code"' not in html and "I Have an Invite" not in html.split("<main")[1]
    _live(world, monkeypatch)
    html = TestClient(world.app).get(f"/i/{token}", headers={"User-Agent": DESKTOP}).text
    assert 'class="code"' not in html


def test_an_invite_used_twice_is_told_once(world, monkeypatch):
    _live(world, monkeypatch)
    brady = _member(world)
    token = _invite(brady)
    _member(world, "tj@fam.test", name="", referral_code=token)
    _member(world, "al@fam.test", "Al", "alfam", referral_code=token)
    came = [p.get("invitation") for p in brady.get("/api/friends").json()["friends"]]
    assert len([c for c in came if c]) == 1


@pytest.mark.parametrize("raw", ["", "abc", "ZZZZZZ", "../../x", "https://evil.test/i/", "a" * 500])
def test_a_code_that_is_nobodys_names_nobody(world, raw):
    own, named = appmod._invite_used(raw)
    assert named is None and len(own) <= 300


def test_a_short_code_is_never_a_members_own():
    from waitlist import CODE_LENGTH
    assert invites_mod.SHORT_CODE_LENGTH != CODE_LENGTH
    assert not set("01ilo") & set(invites_mod._SHORT_ALPHABET)


def test_a_table_from_before_is_widened(world, tmp_path):
    conn = world.INVITES.named._conn()
    conn.execute("DROP TABLE named_invites")
    old = [c for c in invites_mod.NamedInvites.COLUMNS if c not in ("seen_at", "code")]
    conn.execute("CREATE TABLE named_invites (" + ", ".join(
        f"{c} TEXT NOT NULL DEFAULT ''" for c in old) + ")")
    again = invites_mod.InviteVisits(world.ACCOUNTS).named
    have = {r[1] for r in again._conn().execute("PRAGMA table_info(named_invites)")}
    assert {"seen_at", "code"} <= have


# --- the envelope, on each screen -------------------------------------------------------

def _between(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


def test_the_two_web_pages_open_the_same_envelope():
    style = _between(APP, "  /* A friend who came by an invitation", "  .fr-row .env-mini")
    assert style in WAITING
    app = _between(APP, "  function envelopeMini(){", "    shut.forEach(function(el){ io.observe(el); });")
    assert app in WAITING
    # The wordmark on its seal is the invite page's, stroke for stroke.
    for stroke in re.findall(r'<path d="([^"]+)"/>', _between(app, 'g(116.96', "'</g></svg>'")):
        assert stroke in _between(PAGE, 'class="seal mark"', "</main>")


def test_motion_off_shows_the_sentence_and_no_envelope():
    for page in (APP, WAITING):
        assert ("@media (prefers-reduced-motion: reduce){ .env-mini{ display:none; }"
                " .em-face{ animation:none; } }") in page
    swift = (IOS / "Views" / "InviteArrival.swift").read_text()
    assert "running = !reduceMotion" in swift and "(!reduceMotion && invite" in swift


def test_the_app_says_who_came_wherever_it_said_accepted():
    # Joining by an invite is no "accepted your friend request".
    for name in ("Social.swift", "Views/SocialParts.swift"):
        text = (IOS / name).read_text()
        assert text.count("accepted your friend request\"") == text.count("invitation?.line")
    assert APP.count("person.invitation.line") >= 2
    for name in ("Views/FriendsView.swift", "Views/FrontDoor.swift"):
        text = (IOS / name).read_text()
        assert "InviteArrival(" in text and 'stampInvite(token, "seen")' in text


def test_the_apps_read_an_invite_out_of_any_link():
    door = (IOS / "Views" / "Door.swift").read_text()
    swift = re.search(r'raw\.range\(of: "([^"]+)"', door).group(1)
    for part in ("/i/", "/invite/", "invite=", "referralCode="):
        assert part in swift
    pattern = re.search(r"raw\.match\(/(\(\?:.*?)/\);", APP).group(1).replace("\\/", "/")
    for link in ("https://familiarize.net/i/tok_1-a", "https://familiarize.net/invite/tok_1-a",
                 "https://familiarize.net/waitlist?referralCode=tok_1-a", "https://x.test/app?a=1&invite=tok_1-a"):
        assert re.search(pattern, link).group(1) == "tok_1-a"
        assert appmod._INVITE_IN_LINK.search(link).group(1) == "tok_1-a"
