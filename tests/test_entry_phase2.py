"""The first open in the app (beta-invite-onboarding-spec.md, phase 2).

After "Who are you?" and the topics, a welcome screen shows the inviter,
already a friend, and one play button: the inviter's latest listen, or the
day's top story when the inviter is in private mode (the owner, 12.16). An
account in line with no inviter is offered an invite code screen. The app's
first open and first listen are stamped per account (`invites.FirstRun`).
"""
from __future__ import annotations

import dataclasses
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod
import app as appmod
import invites as invites_mod
import messages as messages_mod
import preferences as prefs_mod
import saved as saved_mod
import social as social_mod
import viral_loops as vl_mod
import waitlist as waitlist_mod

PASSWORD = "correct horse battery"
IOS = {"X-FAM-Client": "ios/1.0.0+30"}


# --- the store -------------------------------------------------------------------

def test_first_run_stamps_each_step_once(tmp_path):
    store = invites_mod.FirstRun(accounts_mod.AccountStore(str(tmp_path / "a.db")))
    assert store.get("u1") is None
    assert store.stamp("u1", "opened", at=10)
    assert not store.stamp("u1", "opened", at=20)
    assert store.stamp("u1", "listen_started", at=30)
    # A fresh store on the same database still keeps the first time.
    again = invites_mod.FirstRun(store.accounts)
    assert not again.stamp("u1", "opened", at=40)
    # §963 added the two steps inside the app.
    assert again.get("u1") == {"opened_at": 10, "profile_saved_at": 0, "topics_saved_at": 0,
                               "listen_started_at": 30, "listen_completed_at": 0}
    assert not store.stamp("u1", "nonsense")
    assert not store.stamp("", "opened")
    assert again.counts() == {"opened": 1, "profile_saved": 0, "topics_saved": 0,
                              "listen_started": 1, "listen_completed": 0}
    assert again.forget("u1") == 1
    assert again.get("u1") is None


# --- the app ---------------------------------------------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    acc = accounts_mod.AccountStore(str(tmp_path / "accounts.db"))
    acc.new_account_status = "waitlisted"
    wl = waitlist_mod.Waitlist(acc)
    monkeypatch.setattr(appmod, "ACCOUNTS", acc)
    monkeypatch.setattr(appmod, "WAITLIST", wl)
    monkeypatch.setattr(appmod, "INVITES", invites_mod.InviteVisits(acc))
    monkeypatch.setattr(appmod, "FIRST_RUN", invites_mod.FirstRun(acc))
    monkeypatch.setattr(appmod, "SOCIAL", social_mod.SocialStore(str(tmp_path / "social.db")))
    monkeypatch.setattr(appmod, "PREFS", prefs_mod.PreferenceStore(str(tmp_path / "prefs.db")))
    monkeypatch.setattr(appmod, "SAVED", saved_mod.SavedStore(str(tmp_path / "saved.db")))
    monkeypatch.setattr(appmod, "MESSAGES", messages_mod.MessageStore(str(tmp_path / "msgs.db")))
    monkeypatch.setattr(appmod, "VIRAL_LOOPS", vl_mod.ViralLoops())
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", None)
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, waitlist=True))
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_kick_notices", lambda: None)
    monkeypatch.setattr(appmod, "_picture_url", lambda *a, **k: "")
    # Every question asked here holds a kept episode named after it.
    monkeypatch.setattr(appmod, "_kept_under_question",
                        lambda item: "ep:" + item["query"])
    monkeypatch.setattr(appmod, "_welcome_episodes",
                        lambda: [{"query": "top story today", "minutes": 1.5,
                                  "title": "The top story"}])
    return appmod


def _member(world, email, name, handle, status="active"):
    acc = world.ACCOUNTS
    acc.new_account_status = status
    listener = acc.sign_up(handle, email, PASSWORD)
    acc.new_account_status = "waitlisted"
    world.SOCIAL.set_person(listener.user_id, name, handle)
    return listener.user_id


def _signed_in(email, headers=None):
    c = TestClient(appmod.app, headers=headers or {})
    r = c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


def _invited(world):
    """Sarah invited Tom by her link; Tom has since been let in."""
    sarah = _member(world, "sarah@fam.test", "Sarah Lee", "sarah")
    code = world.WAITLIST.ensure_code(sarah)
    tom = _member(world, "tom@fam.test", "Tom", "tom", status="waitlisted")
    world._waitlist_after_signup(tom, code)
    world.WAITLIST.grant([tom], notify=False)
    return sarah, tom


def test_app_first_open_is_stamped_from_the_iphone_app_only(world):
    _member(world, "a@fam.test", "A", "aaa")
    web = _signed_in("a@fam.test")
    user = web.get("/api/auth/me").json()["user_id"]
    assert world.FIRST_RUN.get(user) is None
    app = _signed_in("a@fam.test", headers=IOS)
    app.get("/api/auth/me")
    first = world.FIRST_RUN.get(user)["opened_at"]
    assert first > 0
    app.get("/api/auth/me")
    assert world.FIRST_RUN.get(user)["opened_at"] == first


def test_deleting_an_account_takes_its_first_run(world):
    _member(world, "a@fam.test", "A", "aaa")
    user = _signed_in("a@fam.test", headers=IOS).get("/api/auth/me").json()["user_id"]
    assert world.FIRST_RUN.get(user) is not None
    removed = world.erase_listener(user)
    assert removed["first_run"] == 1
    assert world.FIRST_RUN.get(user) is None


def test_a_complete_event_stamps_the_first_listen_completed(world):
    _member(world, "a@fam.test", "A", "aaa")
    c = _signed_in("a@fam.test", headers=IOS)
    user = c.get("/api/auth/me").json()["user_id"]
    assert c.post("/api/event", json={"kind": "skip", "text": "x"}).status_code == 200
    assert world.FIRST_RUN.get(user)["listen_completed_at"] == 0
    assert c.post("/api/event", json={"kind": "complete", "text": "x"}).status_code == 200
    assert world.FIRST_RUN.get(user)["listen_completed_at"] > 0


def test_welcome_offers_the_inviters_latest_listen(world):
    sarah, tom = _invited(world)
    world.SAVED.note_listen(sarah, "older listen", 1.5, "myfam", title="Older")
    world.SAVED.note_listen(sarah, "her own search", 2, "search", title="Search")
    world.SAVED.note_listen(sarah, "latest tile", 1.5, "dailyfam", title="Latest")
    body = _signed_in("tom@fam.test", headers=IOS).post("/api/entry/welcome").json()
    assert body["inviter"] == {"name": "Sarah Lee", "handle": "sarah", "avatar": ""}
    assert body["friends"] is True
    assert body["brief"]["source"] == "inviter"
    assert body["brief"]["query"] == "latest tile"
    assert body["brief"]["title"] == "Latest"
    assert body["brief"]["episode"] == "ep:latest tile"


def test_welcome_skips_the_inviters_own_search_unless_public(world):
    sarah, tom = _invited(world)
    world.SAVED.note_listen(sarah, "a tile", 1.5, "myfam", title="Tile")
    world.SAVED.note_listen(sarah, "her own search", 2, "search", title="Search")
    c = _signed_in("tom@fam.test", headers=IOS)
    assert c.post("/api/entry/welcome").json()["brief"]["query"] == "a tile"
    world.PREFS.save(sarah, searches_public=True)
    assert c.post("/api/entry/welcome").json()["brief"]["query"] == "her own search"


def test_a_private_inviter_gives_the_top_story(world):
    sarah, tom = _invited(world)
    world.SAVED.note_listen(sarah, "latest tile", 1.5, "dailyfam", title="Latest")
    world.PREFS.save(sarah, private_mode=True)
    body = _signed_in("tom@fam.test", headers=IOS).post("/api/entry/welcome").json()
    assert body["inviter"]["name"] == "Sarah Lee"
    assert body["brief"]["source"] == "top"
    assert body["brief"]["query"] == "top story today"


def test_no_inviter_gets_the_top_story_alone(world):
    _member(world, "solo@fam.test", "Solo", "solo")
    body = _signed_in("solo@fam.test", headers=IOS).post("/api/entry/welcome").json()
    assert body["inviter"] is None and body["friends"] is False
    assert body["brief"]["source"] == "top"


def test_welcome_connects_an_inviter_the_claim_left_unconnected(world):
    sarah = _member(world, "sarah@fam.test", "Sarah Lee", "sarah")
    code = world.WAITLIST.ensure_code(sarah)
    tom = _member(world, "tom@fam.test", "Tom", "tom", status="waitlisted")
    world.WAITLIST.join(tom, code)  # the inviter set, the friendship not made
    world.WAITLIST.grant([tom], notify=False)
    assert not world.SOCIAL.is_following(tom, sarah)
    body = _signed_in("tom@fam.test", headers=IOS).post("/api/entry/welcome").json()
    assert body["friends"] is True
    assert world.SOCIAL.is_following(tom, sarah) and world.SOCIAL.is_following(sarah, tom)


def test_welcome_never_refollows_somebody_unfollowed(world):
    sarah, tom = _invited(world)
    world.SOCIAL.unfollow(tom, sarah)
    body = _signed_in("tom@fam.test", headers=IOS).post("/api/entry/welcome").json()
    assert body["friends"] is False
    assert not world.SOCIAL.is_following(tom, sarah)


def test_welcome_is_closed_to_an_account_in_line(world):
    _member(world, "wait@fam.test", "W", "wait", status="waitlisted")
    c = _signed_in("wait@fam.test", headers=IOS)
    assert c.post("/api/entry/welcome").status_code == 403


def test_an_account_in_line_adds_its_invite_code(world):
    sarah = _member(world, "sarah@fam.test", "Sarah Lee", "sarah")
    code = world.WAITLIST.ensure_code(sarah)
    _member(world, "tom@fam.test", "Tom", "tom", status="waitlisted")
    c = _signed_in("tom@fam.test", headers=IOS)
    tom = c.get("/api/auth/me").json()["user_id"]
    world.WAITLIST.join(tom)
    assert c.get("/api/waitlist/me").json()["invited"] is False
    assert c.post("/api/waitlist/invite", json={"code": "nosuchcode"}).status_code == 404
    r = c.post("/api/waitlist/invite",
               json={"code": f"https://fam.test/invite/{code.upper()}"})
    assert r.status_code == 200, r.text
    assert r.json()["inviter"]["name"] == "Sarah Lee"
    assert world.WAITLIST.inviter_of(tom) == sarah
    # Still in line: a friend's invite never lets anybody in (the owner 12.16).
    assert world.WAITLIST.status_of(tom) == waitlist_mod.WAITLISTED
    assert world.SOCIAL.is_following(tom, sarah) and world.SOCIAL.is_following(sarah, tom)
    assert c.get("/api/waitlist/me").json()["invited"] is True
    # Set once.
    assert c.post("/api/waitlist/invite", json={"code": code}).status_code == 409


def test_an_account_already_in_has_no_invite_code_screen(world):
    sarah = _member(world, "sarah@fam.test", "Sarah Lee", "sarah")
    code = world.WAITLIST.ensure_code(sarah)
    _member(world, "in@fam.test", "In", "inn")
    c = _signed_in("in@fam.test", headers=IOS)
    assert c.post("/api/waitlist/invite", json={"code": code}).status_code == 409


# --- the iPhone app (read as source: tests need no Xcode) ------------------------

import pathlib

IOS_DIR = pathlib.Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM"


def _swift(name):
    return (IOS_DIR / name).read_text()


def test_apple_is_offered_the_moment_the_app_opens():
    door = _swift("Views/Door.swift")
    promise = door[door.index("struct PromisePage: View {"):door.index("struct InviterPage: View {")]
    assert "ProviderButtons(making: false, problem: $problem, working: $working," in promise
    assert "showGoogle: false, continues: true)" in promise
    assert 'Button("Log in with email", action: logIn)' in promise
    # Get Started is no longer the biggest button (§744's second account).
    assert 'Button("Get Started", action: getStarted).buttonStyle(EntryButtonStyle(primary: true))' not in promise
    assert "linking || continues ? .continue" in _swift("Views/ProviderSignIn.swift")


def test_the_run_ends_on_the_welcome_screen_and_its_one_button():
    assert "case welcome" in _swift("YourFAM.swift")
    assert "case .welcome:\n                    // The inviter and the first brief, one tap away (phase 2).\n                    FirstBriefView()" in _swift("FAMApp.swift")
    first = _swift("Views/FirstListen.swift")
    view = first[first.index("struct FirstBriefView: View {"):first.index("struct FreeEarsSheet: View {")]
    # One button, waiting for the tap: nothing plays by itself (§686).
    assert view.count("Button(") == 1
    assert "model.playFirstBrief(brief)" in view
    assert '"api/v1/entry/welcome"' in _swift("API.swift")
    play = first[first.index("func playFirstBrief("):][:900]
    assert "ep.episodeID = brief.episode" in play and "play(ep)" in play


def test_owed_cards_still_come_before_the_first_brief():
    model = _swift("AppModel.swift")
    # §958: the guard is `!inFirstRun`, which leaves `.welcome` outside the
    # first run, so the card is still the backstop before the first brief.
    assert "activationOwed && stage == .ready && !inFirstRun && owedActivation == nil" in model
    assert "case .welcome, nil: return false" in model
    assert "(entry == nil || entry == .welcome) && oldValue != entry && activationOwed" in model


def test_the_free_ears_follow_the_first_listen():
    first = _swift("Views/FirstListen.swift")
    assert 'UserDefaults.standard.set("owed", forKey: Self.freeEarsKey)' in first
    heard = first[first.index("func firstListenHeard()"):][:400]
    assert '"due"' in heard and "offerFreeEars()" in heard
    offer = first[first.index("func offerFreeEars()"):][:400]
    assert "!showPlayer" in offer and "entry == nil" in offer
    assert "onHeard?()" in _swift("NowPlaying.swift")
    assert "nowPlaying.onHeard = { [weak self] in self?.firstListenHeard() }" in _swift("AppModel.swift")
    assert "if app.freeEarsDue || app.askFreeEars { return true }" in _swift("Tour.swift")
    assert "FreeEarsSheet()" in _swift("FAMApp.swift")


def test_an_account_in_line_without_an_inviter_is_offered_the_code_once():
    auth = _swift("Views/AuthView.swift")
    waiting = auth[auth.index("struct WaitingView: View {"):][:1500]
    assert "InviteCodeScreen(done: answered)" in waiting
    assert 'page.status == "waitlisted", page.invited == false' in waiting
    assert '"fam.inviteAsked."' in waiting
    screen = _swift("Views/FirstListen.swift")
    assert 'Button("Join the waitlist without one", action: done)' in screen
    assert '"api/v1/waitlist/invite"' in _swift("API.swift")
