"""iOS build 16 (PROBLEMS.md §755): the audit of Main since build 15
(#378-#392) and what it found missing on the iPhone. The Swift is read as
text: nothing here compiles it - the iOS build on CI does."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (IOS / name).read_text()


def _between(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def test_the_build_number_and_the_registry():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    build = int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1))
    assert build >= 16
    ios = [r for r in json.loads((ROOT / "releases" / "registry.json").read_text())["releases"]
           if r["platform"] == "ios"]
    assert ios and int(ios[0]["build"]) >= 16
    assert "Recut for build 16 (\u00a7755" in ios[0]["notes"] or "Recut for build 16 (§755" in ios[0]["notes"]
    # The notes of every earlier recut were kept (cut_release replaces them).
    assert "Recut for build 15 (§736" in ios[0]["notes"]
    contract = json.loads((ROOT / "releases" / "contracts" / "ios-1.0.0.json").read_text())
    routes = set(contract["routes"])
    for route in ("/api/live/now", "/api/friends/requests/accept",
                  "/api/friends/requests/decline", "/api/friends/remove"):
        assert route in routes, route
    # Only calls: nothing picked out of a doc comment.
    assert not any(r.startswith("/api/thumb/") and r != "/api/thumb/" for r in routes)


# --- §738: the door's password has its eye ---------------------------------

def test_the_doors_password_has_an_eye():
    step = _between(_swift("Views/Door.swift"), "struct DoorAccountStep", "struct DoorSignedIn")
    assert "@State private var showPassword = false" in step
    assert 'accessibilityLabel(showPassword ? "Hide password" : "Show password")' in step
    assert 'showPassword ? "eye.slash" : "eye"' in step


# --- §741: a shared playlist says who shared it; its sheet's head ----------

def test_a_playlist_a_link_opened_says_who_shared_it():
    page = _between(_swift("Views/MixScreens.swift"), "struct PublicMixView", "private func ownerButton")
    assert '"\\(sharer) shared this playlist"' in page
    assert "!mix.mine && model.linkedPublicMix == id" in page
    # The web's `o.name || "@" + o.handle`; nothing when neither.
    sharer = _between(page, "static func sharer", "\n    }\n")
    assert 'return "@" + handle' in sharer and "return nil" in sharer


def test_the_playlist_share_sheet_has_its_head():
    sheet = _between(_swift("Views/MixView.swift"), "struct MixShareSheet", "struct PersonFace")
    assert '"\\(MixesModel.briefings(mix.items.count)) · daily · public"' in sheet
    assert 'mode("Share", "They add their own copy", on: true)' in sheet
    assert 'mode("Invite to edit", "They add topics to yours", on: false)' in sheet
    # A joint playlist's member cannot make the collaborator link.
    assert 'mix.role != "member"' in sheet
    assert "MixShareSheet(id: id, mix: mix, onInvite:" in _swift("Views/MixView.swift")


# --- §752: a playlist goes outside FAM from an admin only ------------------

def test_a_playlist_share_follows_external_and_sends_the_message():
    api = _swift("API.swift")
    share = _between(api, "struct MixShare:", "struct PushStatus")
    assert "let external: Bool" in share and "let message: String?" in share
    # An older server sends no `external`: true, as the web's `!== false`.
    assert "forKey: .external)) ?? true" in share
    sheet = _between(_swift("Views/MixView.swift"), "struct MixShareSheet", "struct PersonFace")
    assert "if link?.external != false {" in sheet
    assert "?? link.message ?? link.url" in sheet
    # Never an empty message to a friend.
    assert "guard !words.isEmpty else {" in sheet


def test_the_server_says_external():
    src = (ROOT / "app.py").read_text()
    assert '"external": False, "message": message' in src
    assert '"external": True,' in src


# --- §751: the player keeps the tile's picture only on its branch ----------

def test_the_player_card_sends_shown_and_reads_keeps():
    api = _swift("API.swift")
    card = _between(api, "func card(_ ep: EpisodeKey", "\n    }\n")
    assert 'URLQueryItem(name: "shown", value: shown)' in card
    assert "let keeps: Bool?" in _between(api, "struct EpisodeCard", "struct NextUpPage")
    now = _swift("NowPlaying.swift")
    ask = _between(now, "private func askCard", "// MARK: - Sources")
    assert "shown: tileThumb" in ask
    assert "if fromTile && card.placed == true, let keeps = card.keeps {" in ask
    assert "keeps ? ep.picture" in ask
    # Only an /api/thumb/ path can be placed on a branch (`row_of_url`).
    assert 'path.hasPrefix("/api/thumb/")' in ask


def test_the_server_reads_shown_as_a_path():
    import thumbnails
    assert thumbnails.row_of_url("/api/thumb/abc") == "abc"
    assert thumbnails.row_of_url("https://x.test/api/thumb/abc") == ""


# --- §749: the waitlist is the email alone; no profile while waiting -------

def test_no_profile_while_waiting():
    app = _swift("FAMApp.swift")
    assert "IdentityView(mode: .firstRun)" not in _between(app, "case .waiting:\n", "case .ready:")
    model = _swift("AppModel.swift")
    join = _between(model, "func joinWaitlist(email: String, password: String, phone: String = \"\") async throws {",
                    "\n    }\n")  # §809: the optional phone
    assert "entry = .identity" not in join
    page = _between(_swift("Views/FrontDoor.swift"), "struct WaitlistStatusPage", "private var top")
    top = _between(_swift("Views/FrontDoor.swift"), "private var top: some View", "label: {")
    assert '"Edit profile"' not in top and "IdentityView(mode: .edit)" not in page
    assert "Your friends are already there. Set up your profile in the app." in _swift("Views/FrontDoor.swift")


def test_the_doors_account_step_joins_with_the_email_alone():
    step = _between(_swift("Views/Door.swift"), "struct DoorAccountStep", "struct DoorSignedIn")
    assert "private var joining: Bool { !logIn && model.waitlistRuns }" in step
    assert '"Join the Waitlist"' in step and '["Join the", "waitlist"]' in step
    # §809 (the owner 12.7, §791): the email, and a phone number if they like.
    assert "Your email, and a phone number if you like. You\\u{2019}ll join the waitlist and see your place." in step
    assert "if !logIn && !joining && !agreed {" in step
    assert 'try await model.joinWaitlist(email: mail, password: "",' in step


# --- §747: the dark door, the member's stored ids --------------------------

def test_the_whole_sign_up_is_on_the_doors_dark():
    auth = _swift("Views/AuthView.swift")
    assert "func doorDark(_ on: Bool = true) -> some View" in auth
    assert auth.count(".doorDark()") == 2  # Sign up / Log in, and the reset
    front = _swift("Views/FrontDoor.swift")
    assert _between(front, "struct PasswordFirstView", "struct FirstPasswordFields").count(".doorDark()") == 1
    # The first run's "Who are you?"; Edit profile keeps the theme.
    assert ".doorDark(!editing)" in _swift("Views/ProfileEdit.swift")
    # Fields drawn on the surface there, as `.auth-dark .modal-input`.
    assert "onDoor ? FAMColor.surface : FAMColor.background" in auth


def test_a_members_door_saves_stored_ids():
    door = _swift("Views/Door.swift")
    assert "var storedIDs: [String: String] = [:]" in door
    assert 'body["topics"] = labels.map { storedIDs[$0.lowercased()] ?? $0 }' in door
    assert '"Could not save your topics. Try again."' in door
