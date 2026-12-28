"""iOS build 31 (PROBLEMS.md §1004): the audit of Main since build 30
(#570-#583). These pin the build - its number, its contract, its notes - what
the phone gained, and that a recut keeps what earlier builds still call. The
Swift is read as text: the iOS build on CI compiles it."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
sys.path.insert(0, str(ROOT / "tools"))

import cut_release  # noqa: E402

#: Called by build 30 and earlier, by nothing in build 31.
EARLIER = ("/api/categories/episodes", "/api/godeeper", "/api/godeeper/dismiss")


def _swift(name: str) -> str:
    return (IOS / name).read_text(encoding="utf-8")


def _contract() -> dict:
    return json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())


def _patterns(*paths: str) -> list:
    return [(p, re.compile("^" + re.escape(p) + "$")) for p in paths]


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 31


def test_the_contract_names_explores_lists():
    contract = _contract()
    assert "/api/explore/ranked" in contract["routes"]
    assert {"episodes", "more", "empty"} <= set(contract["shapes"]["/api/explore/ranked"])


def test_the_contract_still_promises_what_build_30_calls():
    routes = _contract()["routes"]
    for path in EARLIER:
        assert path in routes, path


def test_a_recut_keeps_an_earlier_builds_routes_and_shapes():
    shapes = {"/api/new": {"a": 1}}
    before = {"routes": ["/api/new", "/api/old"], "shapes": {"/api/old": {"b": 2}}}
    routes, earlier = cut_release._with_earlier(
        before, ["/api/new"], shapes, _patterns("/api/new", "/api/old"))
    assert routes == ["/api/new", "/api/old"] and earlier == ["/api/old"]
    assert shapes == {"/api/new": {"a": 1}, "/api/old": {"b": 2}}


def test_a_recut_stops_when_an_earlier_builds_route_is_gone():
    before = {"routes": ["/api/old"], "shapes": {}}
    with pytest.raises(SystemExit, match="/api/old"):
        cut_release._with_earlier(before, [], {}, _patterns("/api/new"))


def test_the_registry_keeps_its_notes():
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 31
    for section in ("§537", "§949", "§950", "§972", "§1004"):
        assert section in ios["notes"], section


def test_the_phone_carries_what_build_30_lacked():
    api = _swift("API.swift")
    assert "api/v1/explore/ranked" in api                                    # §999
    assert "openHomeMix" in _swift("Views/DailyView.swift")                  # §998
    assert "Explore & more" in _swift("Views/Shelves.swift")                 # §1003
    assert 'item.surface == "explore"' in _swift("YourFAM.swift")            # §1003


def test_the_store_listing_describes_the_screens_there_are():
    listing = (ROOT / "APP_STORE.md").read_text()
    said = listing[listing.index("> DAILYFAM"):listing.index("> WITH FRIENDS")]
    assert "most\n  > played episodes today" not in said
    assert "playlists you play most" in said


def _body(source: str, start: str, end: str = "\n    }\n") -> str:
    at = source.index(start)
    return source[at:source.index(end, at)]


def test_a_playlist_made_from_dailyfam_goes_back_to_dailyfam():
    assert "mixFromDaily = true" in _body(_swift("AppModel.swift"), "func newPlaylist()")
    cancel = _body(_swift("Views/MixScreens.swift"), "private func cancel()")
    assert "if !model.mixFromDaily { mixes.arrived() }" in cancel
    # Read before the path empties: emptying it is what clears the flag.
    assert cancel.index("mixFromDaily") < cancel.index("path.removeAll()")


def test_one_accounts_playlists_never_answer_for_the_next():
    mixes = _swift("Mixes.swift")
    read = _body(mixes, "private func read() async throws")
    assert read.index("asker == resets") < read.index("mixes = found")
    assert "guard asker == resets" in _body(mixes, "func load() async {")
    assert "explorePage = nil" in _body(mixes, "func reset()")
    assert "explorePage = nil" in _body(mixes, "func forgetMostPlayed()")


def test_a_game_cards_cap_grows_with_the_odds_lettering():
    cards = _swift("Views/LiveCards.swift")
    width = cards[cards.index("struct LiveCardWidth"):]
    assert "relativeTo: .caption" in width and "max(LiveCardText.mostGame, odds)" in width


def test_explore_keeps_its_list_over_a_turn_to_playlists():
    panel = _swift("Views/CategoryViews.swift")
    assert "mixes.heldExplore(wanted)" in panel and "mixes.holdExplore(answer, as: wanted)" in panel
