"""iOS build 26 (PROBLEMS.md §889): the audit of Main since build 25
(#503-#513, §876-§888). Nothing the iPhone lacked was found; what these
pin is the build itself - its number, its contract, its icon - and the
changes the phone carries that build 25 did not. The Swift is read as
text: the iOS build on CI compiles it."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
ICONSETS = sorted(ROOT.glob("ios/*/*/Assets.xcassets/AppIcon.appiconset"))


def _swift(name: str) -> str:
    return (IOS / name).read_text(encoding="utf-8")


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 26


def test_the_contract_holds_the_stock_page():
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    assert "/api/live/stock" in contract["routes"]


def test_the_registry_keeps_its_notes():
    """The cut wipes `notes`: every build's line must survive a recut."""
    registry = json.loads((ROOT / "releases/registry.json").read_text())
    ios = [r for r in registry["releases"] if r["platform"] == "ios"][0]
    assert int(ios["build"]) >= 26
    for section in ("§537", "§850", "§873", "§875", "§889"):
        assert section in ios["notes"], section


def test_the_app_store_icon_is_one_opaque_1024_square():
    """§888: both apps carry the same rendered icon, and App Store Connect
    refuses artwork with an alpha channel (PNG colour type 2 is RGB)."""
    images = [(d / "icon-1024.png").read_bytes() for d in ICONSETS]
    assert len(images) == 2 and images[0] == images[1]
    png = images[0]
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    assert (width, height) == (1024, 1024)
    assert png[25] == 2, "the App Store icon must have no alpha channel"


def test_the_phone_draws_the_12_13_packet():
    """§884, §886: no "Follow X?" card or "Because you follow" line; an
    ended episode opens Go Deeper, whose lead tile wears the pill; the
    loader adopts the player's picture."""
    swift = "\n".join(p.read_text(encoding="utf-8") for p in IOS.rglob("*.swift"))
    assert "FollowAskCard(" not in swift and "NextUpOverlay(" not in swift
    assert "endedIntoGoDeeper += 1" in _swift("NowPlaying.swift")
    assert "lead ? FAMColor.deeper" in _swift("Views/PlayerSheets.swift")
    assert "loading.adoptPicture(" in _swift("AppModel.swift")


def test_both_price_cards_open_the_stock_page():
    """§887: the strip and Explore's Markets rail hand their quote over."""
    assert "quote: quote)" in _swift("Views/FollowParts.swift")
    assert "quote: item.body)" in _swift("Views/LiveCards.swift")
    assert "StockView(quote: quote, play: play)" in _swift("Views/LiveCards.swift")
