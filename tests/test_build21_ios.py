"""iOS build 21 (PROBLEMS.md §850): the audit of Main since build 20
(#465-#483, §829-§849). What the iPhone lacked: Explore's sport filter
(§839), the mini player's real length (§836), and the table demo's last
hidden controls (§849). The Swift is read as text: nothing here compiles it
- the iOS build on CI does."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios" / "FAM" / "FAM"
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def _swift(name: str) -> str:
    return (IOS / name).read_text(encoding="utf-8")


def test_the_build_number():
    project = (ROOT / "ios" / "FAM" / "project.yml").read_text()
    assert int(re.search(r'CURRENT_PROJECT_VERSION: "(\d+)"', project).group(1)) >= 21


def test_the_contract_holds_the_demos_two_routes():
    contract = json.loads((ROOT / "releases/contracts/ios-1.0.0.json").read_text())
    held = json.dumps(contract)
    assert "/api/demo/claim" in held and "/api/demo/exit" in held


def test_the_sport_filter_is_the_webs_list():
    """§839, §853: the same leagues, keys, marks and colours, in the web's
    order (most popular first), with no sport step on either."""
    live = _swift("Views/LiveCards.swift")
    block = INDEX[INDEX.index("var SPORT_LEAGUES = ["):]
    block = block[:block.index("];")]
    rows = re.findall(r'\["([a-z0-9]+)", "[^"]*", "([^"]*)", "([^"]*)", "#([0-9A-F]{6})"\]', block)
    assert len(rows) == 12, "the web's SPORT_LEAGUES moved"
    swift = re.findall(r'League\(key: "([a-z0-9]+)", name: "[^"]*", short: "([^"]*)", '
                       r'mark: "([^"]*)", colour: 0x([0-9A-F]{6})\)', live)
    assert swift == rows
    assert "Sport(name:" not in live and "openSportLeagues" not in INDEX


def test_the_filter_is_sent_as_the_web_sends_it():
    api = _swift("API.swift")
    assert 'URLQueryItem(name: "leagues", value: leagues.joined(separator: ","))' in api
    # No pick sends no parameter: the page is byte for byte build 20's.
    assert "leagues.isEmpty ? []" in api
    assert '"?leagues=" + encodeURIComponent(sportsFilter.keys.join(","))' in INDEX
    live = _swift("Views/LiveCards.swift")
    assert "exploreLive(leagues:" in live
    assert "games this week." in live  # "No <pick> games this week." (§853)


def test_the_mini_player_counts_against_the_real_length():
    """§836: a browse episode runs as long as its content."""
    mini = _swift("Views/PlayerView.swift")
    asked = mini[mini.index("private var asked: Double {"):][:120]
    assert "max(player.total, 0.1)" in asked and "minutes * 60" not in asked


def test_a_demo_hides_what_the_web_hides():
    # §852: the demo is the whole app; only the free-month card is put away.
    daily = _swift("Views/DailyView.swift")
    # §916: the free-month card is gone, so DailyFAM hides nothing.
    assert "FreeMonthCard" not in daily
    assert daily.count("isDemo") == 0
    assert "isDemo" not in _swift("Views/SearchView.swift")
    block = INDEX[INDEX.index("body.table-demo"):][:400]
    assert "#freeMonthCard" in block and "#followAsk" not in block
    model = _swift("AppModel.swift")
    queue = model[model.index("func addToQueue(_ tile: Tile) {"):][:260]
    assert "isDemo && tile.playable != true" in queue and "demoOnlySearch" in queue
