"""iOS build 15 (PROBLEMS.md §736): the two doors (§735) on the iPhone, and
the audit of Main since build 14 (#369-#376). The Swift is read as text:
nothing here compiles it - the iOS build on CI does."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (IOS / name).read_text()


DOOR = _swift("Views/Door.swift")


def test_the_build_number():
    # Build 15 or a later one (build 16, §755).
    build = re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"',
                      (ROOT / "ios" / "FAM" / "project.yml").read_text()).group(1)
    assert int(build) >= 15


def test_the_door_is_the_front_door():
    front = _swift("Views/FrontDoor.swift")
    assert "DoorFront(door: model.door, signUp: { go(.signUp) }, logIn: { go(.logIn) })" in front
    assert "WelcomeView(signUp:" not in front.split("struct FrontDoorView")[1].split("struct WelcomeView")[0]
    app = _swift("FAMApp.swift")
    assert "DoorSignedIn(door: model.door)" in app


def test_the_flows_are_the_webs_without_alerts():
    # The iPhone has no notifications yet: no alerts step (no-dead-controls).
    assert "case topics, moments, account, profile" in DOOR
    assert "alerts" not in DOOR.split("enum Step")[1].split("\n")[0]
    # The free ears left every flow's steps in the beta invite spec's phase
    # 2 (the owner 12.16: topics before the first listen, the free ears
    # after it): `FreeEarsSheet` asks them once an episode is heard.
    for steps in ("[.topics, .account, .profile]",
                  "[.account, .profile, .topics]",
                  "[.profile, .topics]"):
        assert steps in DOOR, steps


def test_while_the_waitlist_runs_joining_is_the_waitlists():
    # The door waits for the server's answer before it routes (§736 review).
    start = DOOR[DOOR.index("private func start(_ flow: DoorModel.Flow)"):][:700]
    assert "if await model.knowWaitlist() {" in start and "signUp()" in start
    assert "model.keepReferral(door.inviter?.code ?? model.inviteCode)" in start
    assert "model.keepReferral(code)" in DOOR
    assert "func knowWaitlist() async -> Bool" in _swift("AppModel.swift")


def test_the_reviews_fixes():
    # A member's saved topics are replaced only when they were read.
    # §958: any run whose saved topics were read (a member's, or one come
    # back from the welcome screen) - still never one that was not read.
    assert "if memberRead {" in DOOR
    # An unknown code is forgotten; an offline one is kept.
    assert "catch FAMError.refused(let status, _) where status == 404" in DOOR
    assert '"Could not open the invite just now."' in DOOR
    # No button inside a button: the free-ear row toggles by a tap.
    row = DOOR[DOOR.index("private func momentRow"):][:2600]
    assert "return Button {" not in row and ".onTapGesture(perform: toggle)" in row
    # Heard tiles survive an offline cold start.
    assert "loadHeardTiles(trustingStored: true)" in _swift("AppModel.swift")


def test_the_account_is_email_password_phone_and_the_terms():
    for words in ("Create Account", "Already have an account? Log in",
                  "Tick the box to agree to the Terms and conditions.",
                  "Use at least 8 characters for your password.",
                  "and I\\u{2019}m 13 or older."):
        assert words in DOOR, words
    assert "model.doorSignUp(" in DOOR
    api = _swift("API.swift")
    assert 'body["referral_code"] = String(referral.prefix(64))' in api
    assert 'if !phone.isEmpty { body["phone"] = phone }' in api
    # Nothing the iPhone's door cannot do (§735): no texted code, no fabricated count.
    assert "Text Me a Code" not in DOOR and "friends listening" not in DOOR


def test_who_are_you_has_no_skip_once_let_in():
    edit = _swift("Views/ProfileEdit.swift")
    assert "if !editing && model.stage != .ready {" in edit


def test_the_arrival_keeps_an_accounts_topics_and_sets_the_reminder():
    arrive = DOOR[DOOR.index("func arrive(_ model: AppModel"):][:1800]
    assert 'body["topics"] = existing + labels.filter' in arrive
    # The free ears are saved by `saveMoments`, which the sheet after the
    # first listen calls too (phase 2); the run ends on the welcome screen.
    assert "saveMoments(api)" in arrive
    assert 'push["moments"] = picked' in DOOR[DOOR.index("func saveMoments("):][:600]
    assert "model.toWelcome()" in arrive and "model.finishEntry()" in arrive
    assert "reset(.fresh)" in arrive


def test_a_run_never_carries_to_the_next_person():
    model = _swift("AppModel.swift")
    forget = model[model.index("func forgetEverything()"):][:900]
    assert "door.reset(.fresh)" in forget and "forgetInvite()" in forget


def test_invite_links_open_the_app():
    import app as appmod
    body = appmod.apple_app_site_association("TEAM", "net.familiarize.fam")
    comps = body["applinks"]["details"][0]["components"]
    assert {"/": "/app", "?": {"invite": "?*"}} in comps
    model = _swift("AppModel.swift")
    assert '$0.name == "invite"' in model
    assert "api/v1/invite/" in _swift("API.swift")


def test_the_audits_gaps():
    live = _swift("Views/LiveCards.swift")
    sheet = live[live.index("LiveSearchSheet(kind: kind)"):][:600]
    assert "ToastView()" in sheet
    assert '"Could not search right now."' in live
    assert ".frame(width: 26, height: 26)" in live
    model = _swift("AppModel.swift")
    assert "liveTurnedOff.contains($0)" in model
    assert 'if let link = try? await api.myInvite(), !link.isEmpty' in model
    chat = _swift("Views/ChatView.swift")
    # The swipe never starts while the message box has the keyboard (§777 moved the line).
    assert "return !typing && value.startLocation.x" in chat


def test_the_contract_names_the_new_routes():
    contract = json.loads((ROOT / "releases" / "contracts" / "ios-1.0.0.json").read_text())
    routes = set(contract["routes"])
    for route in ("/api/follow/popular", "/api/invite", "/api/invite/",
                  "/api/teams/search", "/api/markets/search", "/api/follow/remove"):
        assert route in routes, route
    registry = json.loads((ROOT / "releases" / "registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 15  # build 16 replaced it (§755)
    assert re.search(r"Recut for build 15 \(§736", ios["notes"])
