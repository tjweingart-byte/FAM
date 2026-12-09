"""A played tile files itself to yourFAM (§831): the owner's pick of six
(12.9, option 2), without a count on the tab. Coming back to dailyFAM, a
played tile still drawn leaves - its picture arcs into the yourFAM tab, the
card recedes, the rail closes up - on the web and on the iPhone."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"


def _body(src: str, start: str) -> str:
    i = src.index(start)
    return src[i:i + 4000]


def test_web_leaves_on_coming_back_to_dailyfam():
    # Coming back to the screen is the moment, after the screen's own move.
    assert re.search(r'if\(id === "myfam"\) setTimeout\(leaveHeardTiles,', HTML)
    body = _body(HTML, "function leaveHeardTiles(){")
    # Only what this device marked played, only on the rails, and out of
    # the rails' memory too.
    assert "heardTiles()" in body and ".feed-rail > [data-topic]" in body
    assert "railTiles[k] = (railTiles[k] || []).filter" in body
    # The picture flies, the card is taken out, the rail closes up.
    assert "Motion.toYourFam(pic)" in body and "el.remove()" in body
    assert "Motion.relist(before, list" in body


def test_web_flight_goes_to_the_yourfam_tab_with_no_count():
    fly = _body(HTML, "function toYourFam(from){")
    fly = fly[:fly.index("    // ---- round two")]
    assert 'data-tab="profile"' in fly
    assert "DUR.flight" in fly and "if(!on()" in fly
    # "without the numbering next to yourFAM": nothing counts or rolls.
    assert "roll(" not in fly and "badge" not in fly.lower()
    assert "toYourFam: toYourFam" in HTML


def test_ios_leaves_after_the_player_closes_over_daily():
    app = (IOS / "FAMApp.swift").read_text(encoding="utf-8")
    assert "if tab == .daily && !sectionOpen { model.leaveHeardTiles() }" in app
    assert ".overlay { HeardFlightLayer() }" in app
    model = (IOS / "AppModel.swift").read_text(encoding="utf-8")
    body = _body(model, "func leaveHeardTiles() {")
    assert "heardTileIDs" in body and "PlayerMotion.shared.tiles" in body
    assert "withAnimation(Animation.tileGap)" in body and "!Motion.reduced" in body
    daily = (IOS / "Views" / "DailyView.swift").read_text(encoding="utf-8")
    assert ".transition(model.leavingHeard.contains(tile.id) ? .heardAway : .foldAway)" in daily
    flight = (IOS / "Views" / "HeardFlight.swift").read_text(encoding="utf-8")
    assert "TourFrames.shared.frame(.youTab)" in flight
    assert "Motion.Dur.flight" in flight
    assert "badge" not in flight.lower().replace("no count", "")
