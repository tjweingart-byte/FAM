"""The sealed invitation, phase 1 (PROBLEMS.md §1008, sealed-invitation-plan.md).

An invite made for one person by first name: `/i/<token>`, a card with both
names written by the server, the envelope drawn for a message preview, and a
button that moves the reader on once. The page in a real browser is
`tools/smoke_invite.py`.
"""
from __future__ import annotations

import dataclasses
import io
import json
import os
import pathlib
import re
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod
import app as appmod
import invites as invites_mod
import link_preview
import waitlist as waitlist_mod

from test_invite_page_phase1 import (  # noqa: F401 - `world` is a fixture
    DESKTOP, IPHONE, PASSWORD, _data, _inviter, world)

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "invite.html").read_text(encoding="utf-8")
STORE = "https://apps.apple.com/app/fam/id1"


# --- the friend's name ---------------------------------------------------------

@pytest.mark.parametrize("typed, kept", [
    ("TJ", "TJ"), ("  mary-ann ", "mary-ann"), ("O\u2019Brien", "O'Brien"),
    ("José", "José"), ("李雷", "李雷"), ("T.J.", "TJ"),
    ("<b>Al</b>", "bAlb"), ("Tom 🎉", "Tom"),
    ("evil.com", ""), ("https://evil.com/x", ""), ("Sam www.evil.co", "Sam"),
    ("123", ""), ("--'", ""), ("", ""), (None, ""),
    ("Christopher Jonathan Smith", "Christopher Jonathan"),
    ("Abcdefghijklmnopqrstuvwxyz", "Abcdefghijklmnopqrst"),
])
def test_a_first_name_is_letters_and_nothing_a_stranger_could_abuse(typed, kept):
    assert invites_mod.clean_first_name(typed) == kept
    assert len(kept) <= invites_mod.NAME_LENGTH


def test_a_name_holding_a_slur_is_no_name(monkeypatch):
    monkeypatch.setattr(invites_mod.content_filter, "has_slur", lambda texts: True)
    assert invites_mod.clean_first_name("Anything") == ""


def test_the_sender_signs_with_a_first_name():
    assert invites_mod.first_name("Brady Weingart") == "Brady"
    assert invites_mod.first_name("") == ""


# --- the store -----------------------------------------------------------------

def test_an_invite_records_each_step_once_and_forgets_its_people(tmp_path):
    store = invites_mod.InviteVisits(accounts_mod.AccountStore(str(tmp_path / "a.db")))
    made = store.named.create("sender", "TJ", "waitlist", at=10)
    token = made["token"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{22}", token) and made["mode"] == "waitlist"
    assert store.named.stamp(token, "share_opened", 11)
    assert not store.named.stamp(token, "share_opened", 99)
    assert not store.named.stamp(token, "joined_user", 1)  # not a step
    visit = store.opened("code", "sender", at=20, token=token)
    assert store.page_step(visit, "finished", 21)
    assert store.page_step(visit, "forwarded", 22)
    assert not store.page_step(visit, "forwarded", 23)
    assert not store.page_step(visit, "claimed", 23)
    assert store.claimed(visit, "friend", 30)
    row = store.named.get(token)
    assert (row["opened_at"], row["forwarded_at"], row["joined_at"]) == (20, 22, 30)
    assert row["joined_user"] == "friend"
    assert store.page_counts() == {"finished": 1, "forwarded": 1, "fallback": 0}
    counts = store.named.counts()
    assert counts["made"] == counts["opened"] == counts["joined"] == 1
    store.forget("friend")
    store.forget("sender")
    row = store.named.get(token)
    assert (row["first_name"], row["inviter"], row["joined_user"]) == ("", "", "")
    assert store.named.counts() == counts


def test_a_table_from_before_is_widened(tmp_path):
    acc = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    with acc._conn() as conn:
        conn.execute("CREATE TABLE invite_visits (visit TEXT PRIMARY KEY, code TEXT NOT NULL"
                     " DEFAULT '', inviter TEXT NOT NULL DEFAULT '', user_id TEXT NOT NULL"
                     " DEFAULT '', device TEXT NOT NULL DEFAULT '', browser TEXT NOT NULL"
                     " DEFAULT '', opened_at REAL NOT NULL, claimed_at REAL NOT NULL DEFAULT 0,"
                     " install_tapped_at REAL NOT NULL DEFAULT 0)")
    for _ in range(2):  # and again at the next boot
        store = invites_mod.InviteVisits(acc)
    visit = store.opened("c", "i")
    assert store.page_step(visit, "fallback")


def test_an_hour_holds_only_so_many(tmp_path):
    store = invites_mod.NamedInvites(accounts_mod.AccountStore(str(tmp_path / "a.db")))
    now = time.time()
    for _ in range(3):
        store.create("s", "TJ", "live", per_hour=3, at=now)
    with pytest.raises(invites_mod.TooManyInvites):
        store.create("s", "TJ", "live", per_hour=3, at=now)
    store.create("other", "TJ", "live", per_hour=3, at=now)
    store.create("s", "TJ", "live", per_hour=3, at=now + 3601)


# --- the API and the page --------------------------------------------------------

def _signed_in():
    c = TestClient(appmod.app, base_url="https://fam.test")
    assert c.post("/api/auth/login", json={"email": "sarah@fam.test",
                                            "password": PASSWORD}).status_code == 200
    return c


def _make(c, name="TJ"):
    r = c.post("/api/invite/named", json={"first_name": name})
    assert r.status_code == 200, r.text
    return r.json()


def _words(page):
    """The page without its drawn handwriting: a picture's letters spell
    anything sooner or later."""
    return re.sub(r"data:image/png;base64,[A-Za-z0-9+/=]+", "", page)


def _friend(agent=IPHONE):
    return TestClient(appmod.app, base_url="https://fam.test", headers={"User-Agent": agent})


def _live(monkeypatch, **more):
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(
        appmod.settings, waitlist=False, app_store_url=STORE, **more))


def test_an_invite_by_name_is_a_link_with_no_name_in_it(world):
    _uid, code = _inviter(world, "Sarah Lin")
    c = _signed_in()
    began = time.monotonic()
    made = _make(c)
    assert time.monotonic() - began < 1
    assert made["link"] == f"https://fam.test/i/{made['token']}"
    assert code not in made["link"] and "tj" not in made["link"].lower().replace(
        made["token"].lower(), "")
    r = _friend().get(f"/i/{made['token']}")
    assert r.status_code == 200 and r.headers["x-robots-tag"] == "noindex"
    # The first painted frame is theirs, scripts or not.
    assert 'aria-label="Invitation for TJ from Sarah. Your spot is saved."' in r.text
    assert "TJ,</span>" in r.text and "Saved for you by Sarah</span>" in r.text
    assert "<b>Sarah</b> sent this to you" in r.text
    assert f'href="/waitlist?referralCode={code}"' in r.text and "Claim your spot" in r.text
    data = _data(r.text)
    assert data["token"] == made["token"] and data["code"] == code
    assert data["destination"] == "" and data["url"] == made["link"]


def test_the_preview_tags_are_the_same_for_everybody(world):
    _inviter(world)
    link = _make(_signed_in())["link"]

    def tags(agent):
        return re.findall(r"<meta [^>]*(?:og:|robots)[^>]*>", _friend(agent).get(link).text)

    heads = [tags(a) for a in (IPHONE, DESKTOP, "facebookexternalhit/1.1", "")]
    assert all(h == heads[0] for h in heads)
    head = "".join(heads[0])
    assert 'content="Sarah sent you an invitation"' in head
    assert 'property="og:site_name" content="FAM"' in head and "noindex" in head
    assert f'content="{link}/square.jpg"' in head
    assert head.count('content="1200"') == 2
    tall = _friend().get(link + "?shape=tall").text
    assert f'content="{link}/tall.jpg"' in tall and 'content="1500"' in tall


def test_the_picture_is_public_small_and_never_an_error(world):
    from PIL import Image

    _inviter(world)
    link = _make(_signed_in())["link"]
    seen = {}
    for shape, size in link_preview.INVITE_SHAPES.items():
        r = _friend("facebookexternalhit/1.1").get(f"{link}/{shape}.jpg")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert len(r.content) < 300_000 and "public" in r.headers["cache-control"]
        assert Image.open(io.BytesIO(r.content)).size == size
        seen[shape] = r.content
    plain = _friend().get("/invite/preview/square.jpg")
    assert plain.status_code == 200 and plain.content != seen["square"]
    # An unknown token draws the nameless envelope, as its page does.
    assert _friend().get("/i/" + "x" * 22 + "/square.jpg").content == plain.content
    assert _friend().get(f"{link}/huge.jpg").status_code == 404


def test_a_bad_token_is_the_nameless_card(world):
    r = _friend().get("/i/nosuchtokenatall1234")
    assert r.status_code == 404
    assert "Your spot is saved." in r.text and "window.FAM_INVITE" in r.text
    assert "You&#x27;ve been sent an invitation" in r.text
    assert "/invite/preview/square.jpg" in r.text
    assert "Saved for you by" not in r.text and "sent this to you" not in r.text


def test_a_joined_invite_is_nameless_to_the_next_reader(world):
    _uid, code = _inviter(world)
    made = _make(_signed_in())
    c = _friend()
    visit = c.post(f"/api/invite/{code}/open", json={"token": made["token"]}).json()["visit"]
    assert c.post(f"/api/invite/visit/{visit}/step", json={"step": "finished"}).json()["ok"]
    assert c.post(f"/api/invite/visit/{visit}/step", json={"step": "forwarded"}).json()["ok"]
    user = c.post("/api/waitlist/join", json={
        "email": "tj@fam.test", "referral_code": code, "invite_visit": visit}).json()["user_id"]
    row = world.INVITES.named.get(made["token"])
    assert row["joined_user"] == user
    assert row["opened_at"] <= row["forwarded_at"] <= row["joined_at"]
    assert "Invitation for TJ" in c.get(made["link"]).text          # still theirs
    other = _friend().get(made["link"])
    assert other.status_code == 200 and "TJ" not in _words(other.text).replace(made["token"], "")
    assert "from Sarah" in other.text


def test_the_sender_looking_at_their_own_invite_is_not_an_open(world):
    _uid, code = _inviter(world)
    c = _signed_in()
    made = _make(c)
    assert "Invitation for TJ from Sarah" in c.get(made["link"]).text
    assert c.post(f"/api/invite/{code}/open", json={"token": made["token"]}).json() == {"visit": ""}
    assert world.INVITES.named.get(made["token"])["opened_at"] == 0


def test_the_card_is_shown_to_a_member_until_somebody_joins_by_it(world):
    """Its sender, or a member it was sent to, is not walked past the card:
    the page goes straight to "You're in" only once an invite is used."""
    _uid, code = _inviter(world)
    c = _signed_in()
    made = _make(c)
    seen = _data(c.get(made["link"]).text)
    assert seen["state"] and seen["unopened"] is True
    assert _data(c.get(f"/invite/{code}").text)["unopened"] is False
    world.INVITES.named.joined(made["token"], "somebody")
    assert _data(c.get(made["link"]).text)["unopened"] is False


def test_signing_in_to_an_account_uses_nobodys_invite(world):
    """Only a new account is a join. Somebody who already had one and signs
    in from the page leaves the invite addressed and the count true."""
    uid, code = _inviter(world)
    made = _make(_signed_in())
    visit = world.INVITES.opened(code, uid, token=made["token"])
    world._invite_claimed(visit, "a-member", joined=False)
    assert world.INVITES.get(visit)["user_id"] == "a-member"
    assert world.INVITES.named.get(made["token"])["joined_at"] == 0
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "_invite_claimed(req.invite_visit, listener.user_id, joined=is_new)" in source


def test_somebody_elses_token_is_not_credited_to_an_inviter(world):
    _uid, code = _inviter(world)
    stray = world.INVITES.named.create("somebody", "Al", "waitlist")
    c = _friend()
    c.post(f"/api/invite/{code}/open", json={"token": stray["token"]})
    assert world.INVITES.named.get(stray["token"])["opened_at"] == 0
    # The old page sends no body at all, and still works.
    assert c.post(f"/api/invite/{code}/open").json()["visit"]


def test_who_may_make_one_and_what_a_name_must_be(world, monkeypatch):
    _inviter(world)
    guest = _friend()
    assert guest.post("/api/invite/named", json={"first_name": "TJ"}).status_code == 401
    c = _signed_in()
    r = c.post("/api/invite/named", json={"first_name": "www.evil.com"})
    assert r.status_code == 400 and "letters" in r.json()["error"]
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, invites_per_hour=1))
    made = _make(c)
    assert c.post("/api/invite/named", json={"first_name": "Al"}).status_code == 429
    # The share sheet's two events are the sender's alone.
    path = f"/api/invite/named/{made['token']}/step"
    assert c.post(path, json={"step": "share_opened"}).json() == {"ok": True}
    assert c.post(path, json={"step": "shared"}).json() == {"ok": True}
    assert c.post(path, json={"step": "joined"}).status_code == 404
    assert guest.post(path, json={"step": "shared"}).status_code == 401


def test_a_waitlisted_member_may_invite_and_may_have_no_name(world):
    c = TestClient(appmod.app, base_url="https://fam.test")
    user = c.post("/api/waitlist/join", json={"email": "w@fam.test"}).json()["user_id"]
    assert world.WAITLIST.status_of(user) == waitlist_mod.WAITLISTED
    text = _friend().get(_make(c)["link"]).text
    assert "Invitation for TJ. Your spot is saved." in text
    assert "<title>You&#x27;ve been sent an invitation</title>" in text
    assert "Saved for you by" not in text


def test_live_mode_forwards_an_iphone_to_the_invites_own_store_page(world, monkeypatch):
    _live(monkeypatch)
    _inviter(world)
    link = _make(_signed_in())["link"]
    text = _friend().get(link).text
    assert _data(text)["destination"] == STORE
    assert f'href="{STORE}"' in text and "Open in the App Store" in text
    _live(monkeypatch, app_store_invite_url=STORE + "?ppid=1")
    assert _data(_friend().get(link).text)["destination"] == STORE + "?ppid=1"
    # A computer is shown the code to scan, never sent on.
    desk = _friend(DESKTOP).get(link).text
    assert _data(desk)["destination"] == "" and _data(desk)["qr"]
    assert 'class="cta desk"' in desk


def test_a_typed_name_cannot_write_markup(world):
    _uid, _code = _inviter(world, '"><script>x</script>')
    r = _friend().get(_make(_signed_in(), "O'Neil")["link"])
    assert "<script>x" not in r.text
    assert "O&#x27;Neil," in r.text


def test_deleting_the_account_takes_the_names_off_the_page(world):
    uid, _code = _inviter(world)
    link = _make(_signed_in())["link"]
    world.INVITES.forget(uid)
    r = _friend().get(link)
    assert r.status_code == 404 and "TJ" not in _words(r.text).replace(link.rsplit("/", 1)[1], "")


def test_the_admin_funnel_counts_them(world, monkeypatch):
    monkeypatch.setattr(appmod, "FIRST_RUN", invites_mod.FirstRun(world.ACCOUNTS))
    _inviter(world)
    _make(_signed_in())
    funnel = appmod._admin_funnel()
    assert funnel["named_invites"]["made"] == 1
    assert set(funnel["invite_page"]) == set(invites_mod.PAGE_STEPS)
    admin = (ROOT / "admin_ui" / "waitlist.html").read_text(encoding="utf-8")
    for key in ("made", "share_opened", "shared", "opened", "forwarded", "joined"):
        assert f"named_invites.{key}" in admin


# --- the drawing -----------------------------------------------------------------

def test_the_card_sets_a_name_as_large_as_it_fits():
    assert link_preview.card_name_size("TJ") == 44
    assert 24 <= link_preview.card_name_size("Bartholomew") < 44
    assert link_preview.card_name_size("Wwwwwwwwwwwwwwwwwwww") == 0


def test_a_name_the_handwriting_cannot_spell_is_for_you():
    assert link_preview.invitation("李雷") == link_preview.invitation("")
    assert link_preview.invitation("José") != link_preview.invitation("")


def test_the_faces_it_draws_with_ship_with_their_licence():
    fonts = ROOT / "ios" / "FAM" / "FAM" / "Fonts"
    assert (fonts / link_preview.WRITING_FACE).exists()
    assert "SIL Open Font License" in (fonts / "OFL-Caveat.txt").read_text(encoding="utf-8")


# --- the sender's box ------------------------------------------------------------

def test_both_web_pages_ask_who_it_is_for_and_share_the_link_alone():
    for name in ("index.html", "waitlist.html"):
        text = (ROOT / "static" / name).read_text(encoding="utf-8")
        assert re.search(r"Who(?:'|&rsquo;)s it for\?", text), name
        assert '"/api/invite/named"' in text
        # Words beside the link split the picture off it (plan 4.1).
        assert "navigator.share({ url: invite.link })" in text
        # Safari may refuse a sheet that opens after a network wait.
        assert '"NotAllowedError"' in text


def test_the_settings_agree_with_the_example():
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    from config import Settings
    assert f"INVITES_PER_HOUR={Settings().invites_per_hour}" in env
    assert "APP_STORE_INVITE_URL" in env
