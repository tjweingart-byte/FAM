"""iOS builds 33 and 34 (PROBLEMS.md §1052, §1053): what Main gained since build 32 is in it.
The Swift is read as text: the iOS build on CI compiles it."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
DOOR = (IOS / "Views" / "Door.swift").read_text()
EDITOR = DOOR[DOOR.index("struct TopicsEditorView: View"):DOOR.index("struct DoorTopicsStep: View")]


def test_build_33_is_numbered_with_its_contract():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    number = int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1))
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    cut = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(cut["build"]) == number >= 33
    assert "Recut for build 33" in cut["notes"] and "Recut for build 34" in cut["notes"]


def test_the_contract_holds_the_teams_a_follow_may_be():
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    assert "topics_unclear" in json.dumps(contract["shapes"]["/api/preferences"])


def test_settings_asks_which_team_first_and_only_there():
    page = DOOR[DOOR.index("private var forYou: some View"):]
    ask = page.index('section("Which \\(u.topic) do you follow?")')
    assert page.index("if editing {") < ask < page.index('section("Popular on FAM")')
    # Only Settings' editor fills it; the first run never asks.
    assert DOOR.count("door.unclear = prefs.topicsUnclear ?? []") == 1
    assert "door.unclear = prefs.topicsUnclear ?? []" in EDITOR


def test_a_team_picked_takes_the_bare_names_place():
    toggle = DOOR[DOOR.index("func toggle(_ label: String, kicker"):]
    assert toggle.index("settleUnclear(label)") < toggle.index("picks.append(")


def test_it_is_asked_once_however_the_screen_is_left():
    assert "DoorTopicsStep(door: door, back: { dismiss() }, next: save, editing: true)\n" \
           "                    .onDisappear { markAsked() }" in EDITOR
    assert '["teams_asked": asked]' in EDITOR


def test_what_main_changed_is_in_the_swift():
    assert "refusal?.chosen" in (IOS / "AppModel.swift").read_text()                       # §1032
    assert "MainActor.run { [weak self] in" in (IOS / "Player.swift").read_text()          # §1034
    assert "func current(at now" in (IOS / "API.swift").read_text()                        # §1036
    assert (IOS / "FaceFlight.swift").exists()                                             # §1037


def test_a_follow_stays_until_a_list_read_since_says_it():
    """The read after a follow failed, the button went back to Follow, and
    the next follow's whole list, built from the old one, undid it."""
    mixes = (IOS / "Mixes.swift").read_text()
    follow = mixes[mixes.index("func toggleFollow(_ id: String)"):]
    follow = follow[:follow.index("/// The subject catalogue")]
    kept, refused = follow.split("} catch {")
    assert "followSaved.insert(id)" in kept and "followShown[id] = nil" not in kept
    assert "followShown[id] = nil" in refused
    # An answer asked for before the tap is never drawn over it.
    assert follow.index("categoryDrawn = categoryAsks") < follow.index("api.followCategories(ids)")
    load = mixes[mixes.index("func loadCategories() async -> Bool"):mixes.index("func follows(_ id: String)")]
    assert load.index("ask > categoryDrawn") < load.index("guard let read = answer") \
        < load.index("categories = read.0") < load.index("for id in saved { followShown[id] = nil }")


def test_a_320_wide_phone_keeps_two_columns():
    grid = (IOS / "Views" / "HomeGrid.swift").read_text()
    assert "width <= 304 ? em * 9.5 : max(em * 9.5, 72 + em * 5.75)" in grid
    page, em, gap = 320 - 36, 12, 8
    half = (page - gap) / 2
    assert half < 72 + em * 5.75 and half >= em * 9.5


def test_the_picture_in_flight_is_told_the_text_size():
    assert "drawing.environment(\\.dynamicTypeSize, text)" in (IOS / "FaceFlight.swift").read_text()
