"""iOS build 30 (PROBLEMS.md §964): the audit of Main since build 29
(#559-#566, §951-§963). These pin the build - its number, its contract, its
notes - the iPhone work build 29 did not carry, and the privacy manifest's
three types found unmerged and brought in. The Swift is read as text: the
iOS build on CI compiles it."""
from __future__ import annotations

import json
import plistlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(name: str) -> str:
    return (IOS / name).read_text(encoding="utf-8")


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 30


def test_the_contract_names_phase_4s_route_and_mes_new_fields():
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    assert "/api/auth/find-account" in contract["routes"]
    me = contract["shapes"]["/api/auth/me"]
    assert "email_private_relay" in me and "joined_with_provider" in me


def test_the_registry_keeps_its_notes():
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 30
    for section in ("§537", "§949", "§950", "§964"):
        assert section in ios["notes"], section


def test_the_phone_carries_what_build_29_lacked():
    assert "allTile" in _swift("Views/LiveCards.swift")                      # §951
    assert (IOS / "Views/QueueGestures.swift").exists()                      # §954
    assert "MPMediaItemArtwork" in _swift("Player.swift")                    # §955
    assert (IOS / "Views/FirstRun.swift").exists()                           # §959
    assert "FirstRunHeader" in _swift("Views/FirstRun.swift")                # §959
    assert "api/v1/auth/find-account" in _swift("API.swift")                 # §961
    profile = _swift("Views/ProfileEdit.swift")
    assert "termsTick" in profile and "BirthWheelSheet" in profile          # §962
    assert "!model.inFirstRun" in _swift("Views/FrontDoor.swift")            # §962


def test_the_privacy_manifest_declares_phone_purchases_and_performance():
    with open(IOS / "PrivacyInfo.xcprivacy", "rb") as f:
        manifest = plistlib.load(f)
    kinds = {d["NSPrivacyCollectedDataType"] for d in manifest["NSPrivacyCollectedDataTypes"]}
    for kind in ("PhoneNumber", "PurchaseHistory", "PerformanceData"):
        assert f"NSPrivacyCollectedDataType{kind}" in kinds, kind
    assert len(kinds) == 15
    for d in manifest["NSPrivacyCollectedDataTypes"]:
        assert d["NSPrivacyCollectedDataTypeTracking"] is False
