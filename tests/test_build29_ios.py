"""iOS build 29 (PROBLEMS.md §949): the audit of Main since build 28
(#539-#558, §916-§948). These pin the build - its number, its contract, its
notes - and the iPhone work build 28 did not carry: §916's share to several
people, §918's one strip height, §920's College Sports, §922's first open,
§926's drawings, §947's league tag, and §950's one-tap let-in link
(found unmerged and brought in). The Swift is read as text: the iOS
build on CI compiles it."""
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
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 29


def test_the_contract_names_phase_2s_routes():
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    for route in ("/api/entry/welcome", "/api/waitlist/invite", "/api/auth/link",
                  "/api/live/stock", "/api/live/now", "/api/follow/tree"):
        assert route in contract["routes"], route


def test_the_registry_keeps_its_notes():
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 29
    for section in ("§537", "§889", "§908", "§915", "§949", "§950"):
        assert section in ios["notes"], section


def test_the_phone_carries_what_build_28_lacked():
    assert "struct SharePick" in _swift("Views/SocialShare.swift")          # §916
    assert "minHeight: 58" in _swift("Views/LiveCards.swift")               # §918
    assert "replacesLabels" in _swift("Views/Door.swift")                   # §920
    assert "final class LogoStore" in _swift("Views/TeamLogos.swift")       # §920
    assert "api/v1/entry/welcome" in _swift("API.swift")                    # §922
    assert "api/v1/waitlist/invite" in _swift("API.swift")                  # §922
    assert "freeEars" in _swift("Views/FirstListen.swift")                  # §922
    assert "catalogueIcons" in _swift("Views/Door.swift")                   # §926
    cards = _swift("Views/LiveCards.swift")
    assert "enum LeagueTag" in cards and "struct LeagueTagLabel" in cards    # §947


def test_the_phone_carries_950s_let_in_link_and_one_free_ears_ask():
    links = _swift("AppLinks.swift")
    assert 'case "claim": return .signIn(value)' in links
    assert "api/v1/auth/link" in _swift("API.swift")
    assert "!dateOwed" in _swift("YourFAM.swift")                            # §958
    assert "birthBlock" in _swift("Views/ProfileEdit.swift")
    # §922's sheet is the iPhone's one free-ears ask: no times card as well.
    for name in ("AppModel.swift", "Views/Door.swift", "Views/DailyView.swift"):
        assert "TimesCard" not in _swift(name) and "timesCard" not in _swift(name)
    assert "FreeEarsSheet" in _swift("Views/FirstListen.swift")
