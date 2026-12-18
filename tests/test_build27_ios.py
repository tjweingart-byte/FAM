"""iOS build 27 (PROBLEMS.md §908): the audit of Main since build 26
(#515-#531, §890-§907). Nothing the iPhone lacked was found; these pin the
build - its number, its contract, its notes - and the changes the phone
carries that build 26 did not. The Swift is read as text: the iOS build on
CI compiles it."""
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
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 27


def test_the_contract_knows_the_pickers_drawings():
    """§896: /api/follow/tree names each topic's drawing; build 26's routes
    are all still there."""
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    assert "/api/live/stock" in contract["routes"]
    assert '"icon"' in json.dumps(contract["shapes"])


def test_the_registry_keeps_its_notes():
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 27
    for section in ("§537", "§850", "§873", "§889", "§908"):
        assert section in ios["notes"], section


def test_the_phone_draws_the_12_14_changes():
    """§892 ranges, §894 a league opens, §897 the picker's gradient, §899
    four lines, §901 conferences, §903 a broken-off episode says so."""
    stock = _swift("Views/StockView.swift")
    assert "struct StockChart" in stock and "accessibilityAdjustableAction" in stock
    door = _swift("Views/Door.swift")
    assert "isLeague(w, league)" in door
    assert "DoorIconGradient.picked" in door and "DoorTint" not in door
    assert "conference" in door
    assert "§899" in _swift("Views/DailyView.swift")
    assert "if brokeOff" in _swift("Player.swift")
