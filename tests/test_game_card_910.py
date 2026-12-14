"""§910: option 4 of six thinner game cards - logos with a centre clock.

The owner, 12.14.26, over Explore's Sports rail: "The sports tiles are far
too big. They should be much thinner, and when the game is live it should
replace the start Time with just 'Q2: 10:53' ... the score shouldn't change
the size of the tiles", then "Build option 4".
"""
from __future__ import annotations

from pathlib import Path

import pytest

import balldontlie_scores as bs

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text(encoding="utf-8")
API = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text(encoding="utf-8")


@pytest.mark.parametrize("detail,short", [
    ("10:53 - 2nd Quarter", "Q2 10:53"),
    ("2nd Quarter", "Q2"),
    ("14:58 - 1st Half", "H1 14:58"),
    ("8:14 · 2nd Period", "P2 8:14"),
    ("End of 3rd Quarter", "End Q3"),
    ("Halftime", "Half"),
    ("3:12 - OT", "OT 3:12"),
    ("0.4 - 4th Quarter", "Q4 0.4"),
    ("Q3 0:12", "Q3 0:12"),
    ("Top 5th", "Top 5th"),
    ("", ""),
])
def test_the_clock_is_short_with_the_part_of_the_game_first(detail, short):
    assert bs.short_clock(detail) == short


def test_a_card_carries_its_short_clock_and_keeps_detail():
    live = bs.score_card("Live · Jaguars 10–14 Steelers · 10:53 - 2nd Quarter",
                         "Jaguars vs Steelers")
    assert live["clock"] == "Q2 10:53" and live["detail"] == "10:53 - 2nd Quarter"
    final = bs.score_card("Final · Jaguars 24–27 Steelers", "Jaguars vs Steelers")
    assert final["clock"] == "" and final["detail"] == ""
    assert bs.score_card("Starts 20:15 UTC", "A vs B")["clock"] == ""


def test_every_state_draws_the_same_two_lines():
    card = HTML.split("function scoreCardHTML", 1)[1][:2600]
    # Both lines always drawn, an empty one held by a space.
    assert "(big || \"&#160;\")" in card and "(small || \"&#160;\")" in card
    # The live clock replaces the start time's day line, in coral.
    assert 'c.state === "live" ? escapeHtml(c.clock || c.detail || "Live")' in card
    assert ".sc-clock.is-live{ color:var(--coral); }" in HTML
    assert ".team-game.is-game{ width:auto; min-width:176px; max-width:300px; gap:0; padding:7px 12px; }" in HTML
    face = SWIFT.split("struct ScoreCardFace", 1)[1].split("struct QuoteCardFace", 1)[0]
    assert "Text(bigLine(card))" in face and "Text(smallLine(card))" in face
    assert 'card.state == "live" ? FAMColor.coral : FAMColor.textMuted' in face


def test_the_phone_reads_the_clock_and_an_older_server_still_works():
    assert "let clock: String" in API
    assert 'clock = (try? c.decodeIfPresent(String.self, forKey: .clock)) ?? ""' in API
    assert "!card.clock.isEmpty ? card.clock : !card.detail.isEmpty ? card.detail" in SWIFT
