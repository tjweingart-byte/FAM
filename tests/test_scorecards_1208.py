"""The 12.8.26 packet: score cards keep their teams' whole names and stack
the clock over the period, and /admin/thumbnails has a search.

The owner: "The team names should not be cutoff. And the 3:10 - 4th quarter
can be stacked rather than taking up so much space horizontally." and "Add a
search bar to familiarize.net/admin/thumbnails". The Lakers half of the
packet is in `tests/test_followed_games_739.py`.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text(encoding="utf-8")
ADMIN = (ROOT / "admin_ui" / "thumbnails.html").read_text(encoding="utf-8")


# The second 12.8.26 packet put Google's card in: "DAL vs SEA" on top, so
# the names are the provider's short ones - still never cut off.

def test_a_team_name_is_never_cut_off_on_the_web():
    # Option 4 (§913) prints each side's short name under its logo; the
    # card grows for it rather than cutting it.
    names = HTML.split(".sc-ab{", 1)[1].split("}", 1)[0]
    assert "ellipsis" not in names and "overflow" not in names
    assert ".lr-card.is-game{ width:auto; min-width:240px; max-width:max(320px, 20em); }" in HTML


def test_a_team_name_is_never_cut_off_on_the_phone():
    face = SWIFT.split("struct ScoreCardFace", 1)[1].split("struct QuoteCardFace", 1)[0]
    side = face.split("private func side(", 1)[1][:600]
    assert ".truncationMode(.tail)" not in side and ".fixedSize()" in side
    assert "var grows: CGFloat { self == .game ? 80 : 0 }" in SWIFT
    assert "content.frame(minWidth: least," in SWIFT


def test_the_clock_is_one_short_line_on_both_clients():
    # 12.8.26 stacked the clock over the period; §913 makes it one line,
    # "Q2 10:53", shortened once on the server for both clients.
    card = HTML.split("function scoreCardHTML", 1)[1][:2600]
    assert "cardClock(t, c)" in card and "c.clock || c.detail" in HTML
    assert "scoreDetailHTML" not in HTML and "detailLines" not in SWIFT
    assert "card.clock" in SWIFT


def test_admin_thumbnails_has_a_search_over_subject_scene_and_facet():
    assert 'id="find" type="search"' in ADMIN
    assert "[t.node, t.scene, t.facet]" in ADMIN
    assert '$("find").addEventListener("input"' in ADMIN
    # It narrows every tab, and each tab counts what it would show.
    assert "found.filter(function (r) { return inTab(r, t[0]); }).length" in ADMIN
