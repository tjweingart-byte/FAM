"""iOS build 28 (PROBLEMS.md §915): the audit of Main since build 27
(#532-#538, §909-§914). Only §913's game cards changed the iPhone; these pin
the build - its number, its contract, its notes - and the cards the phone
carries that build 27 did not. The Swift is read as text: the iOS build on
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
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 28


def test_the_contract_keeps_build_27s_routes():
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    for route in ("/api/live/stock", "/api/live/now", "/api/explore/live"):
        assert route in contract["routes"], route


def test_the_registry_keeps_its_notes():
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 28
    for section in ("§537", "§850", "§889", "§908", "§915"):
        assert section in ios["notes"], section


def test_the_phone_draws_913s_game_cards():
    """Two logos and a centre clock, the stale clock's period only, a
    moneyline under each logo, one width in every state."""
    cards = _swift("Views/LiveCards.swift")
    assert "clockStale" in cards and "moneyline(card, home:" in cards
    assert "self == .game ? 240" in cards
    api = _swift("API.swift")
    assert "homeMoneyline" in api and "let clock: String" in api
