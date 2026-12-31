"""Every DailyFAM tile is one height (§899).

The owner, 12.14, over tiles whose bottoms did not line up: "go with option
A, and build the levels of option E as well, character caps". A title is at
most 38 characters and its line 52, or 80 under a title short enough to be
one line; the page measures the title as drawn and gives the line the
lines it leaves of four.
"""
from __future__ import annotations

import re
from pathlib import Path

import startup

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()


def test_a_title_is_cut_at_a_clause_to_its_characters():
    long = "Nvidia Earnings Beat Expectations: What the Data Center Boom Means"
    assert startup.short_title(long) == "Nvidia Earnings Beat Expectations"
    assert len(startup.short_title(long)) <= startup.MAX_CARD_TITLE_CHARS
    # Under the cap, whole.
    assert startup.short_title("Dodgers sign a pitcher") == "Dodgers sign a pitcher"
    # Over the cap with no clause: never ended mid-thought (the clamp is the net).
    whole = "Lawmakers grill Nvidia CEO Huang over closed-door hearing"
    assert startup.short_title(whole) == whole


def test_the_line_gets_what_the_title_leaves():
    assert startup.card_line_limit("Dodgers sign") == startup.MAX_CARD_LINE_LONG
    assert startup.card_line_limit("x" * startup.TITLE_ONE_LINE_CHARS) == startup.MAX_CARD_LINE_LONG
    assert startup.card_line_limit("x" * (startup.TITLE_ONE_LINE_CHARS + 1)) == startup.MAX_CARD_LINE
    # Under the measured fits: one title line 18-23, two 42-48; two lines
    # of the line 55-61, three 86-93.
    assert startup.TITLE_ONE_LINE_CHARS <= 18
    assert startup.MAX_CARD_TITLE_CHARS < 42
    assert startup.MAX_CARD_LINE < 55 and startup.MAX_CARD_LINE_LONG < 86


def test_cards_are_cut_to_the_shared_budget():
    import app

    angle = ("Why lawmakers pressed Jensen Huang and what the hearing "
             "revealed about export controls")
    short = {"title": "Huang testifies", "angle": angle}
    long = {"title": "Lawmakers grill Nvidia CEO Huang", "angle": angle}
    app._short_cards([short, long])
    assert len(short["card_angle"]) <= startup.MAX_CARD_LINE_LONG
    assert len(long["card_angle"]) <= startup.MAX_CARD_LINE
    assert short["angle"] == angle and long["title"] == "Lawmakers grill Nvidia CEO Huang"


def test_the_writers_are_asked_in_characters():
    writer = (ROOT / "script_generator.py").read_text()
    assert writer.count("<<TITLE: at most 38 characters>>") == 2
    assert writer.count("at most 52 characters>>") == 2
    assert "38 characters at most" in (ROOT / "stories.py").read_text()
    assert "52 characters at most" in (ROOT / "watch.py").read_text()


def test_the_page_holds_a_title_to_two_lines():
    title = re.search(r"(?m)^\s*\.feed-rail \.seed-card-title, \.sec-grid \.seed-card-title\{ display:-webkit-box;([^}]*)\}", INDEX)
    assert title and "-webkit-line-clamp:2" in title.group(1)
    # One height without measuring (§1027): the row stretches every card to
    # its tallest, now that a title and a game's line are all a card holds.
    assert re.search(r"\.feed-rail:has\(\.seed-card\), \.sec-grid\{ align-items:stretch; \}", INDEX)
    assert "fitSeed" not in INDEX


def test_the_iphone_tile_is_one_height_too():
    swift = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "DailyView.swift").read_text()
    card = swift.split("private func card(faded: Bool)", 1)[1].split("private var thumbControls", 1)[0]
    assert "maxHeight: .infinity, alignment: .topLeading)" in card
    # Stretched before the ink goes on, so the ink fills the card.
    assert card.index("maxHeight: .infinity") < card.index(".background(Self.cardInk)")
    rail = swift.split("private var railCards", 1)[1][:2200]
    assert ".fixedSize(horizontal: false, vertical: true)" in rail
    assert ".lineLimit(2)" in swift
    api = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text()
    assert 'line.hasSuffix("\\u{2026}")' not in api
