"""iOS build 23 (PROBLEMS.md §873): the audit of Main since build 22
(#486-#501, §853-§872). Nothing the iPhone lacked was found; what these
pin is the build itself - its number, its contract, and the two changes
the phone carries that build 22 did not (the matchup page, the league
marks). The Swift is read as text: the iOS build on CI compiles it."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (IOS / name).read_text(encoding="utf-8")


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 23


def test_the_contract_holds_the_matchup_route_and_the_league_marks():
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    assert "/api/live/matchup" in contract["routes"]
    assert "league_marks" in contract["shapes"]["/api/explore/live"]


def test_the_registry_keeps_its_notes():
    """The cut wipes `notes`: every build's line must survive a recut."""
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 23
    for section in ("§537", "§850", "§852", "§867", "§873"):
        assert section in ios["notes"], section


def test_a_game_tile_sends_its_id_so_the_server_picks_the_phase():
    """§859: the window is read from the `game-` id and the question; the
    phone sends both as the tile carries them."""
    model = _swift("AppModel.swift")
    play = model[model.index("func play(_ tile: Tile"):][:900]
    assert "EpisodeKey(query: tile.query" in play and "topicID: tile.id" in play
    assert 'URLQueryItem(name: "topic_id", value: topicID)' in _swift("API.swift")
    assert "LeagueSquareMark" in _swift("Views/LiveCards.swift")
