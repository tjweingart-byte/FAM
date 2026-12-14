"""Every DailyFAM tile is one height (§896).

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


def test_the_page_holds_four_lines_of_words():
    title = re.search(r"(?m)^\s*\.feed-rail \.seed-card-title, \.sec-grid \.seed-card-title\{ display:-webkit-box;([^}]*)\}", INDEX)
    assert title and "-webkit-line-clamp:2" in title.group(1)
    fit = INDEX.split("function fitSeedCard(card){", 1)[1].split("\n  }\n", 1)[0]
    assert "SEED_WORD_LINES" in fit and "webkitLineClamp" in fit
    # Exactly the height left, so a share that is not whole lines changes
    # no tile's height; a score or filler line takes its share.
    assert "why.style.height" in fit and ".seed-live, .seed-because" in fit
    assert "var SEED_WORD_LINES = 4" in INDEX
    # Fitted when on screen, and again when the fonts or the window change.
    assert "IntersectionObserver" in INDEX.split("var SEED_WORD_LINES = 4", 1)[1][:4000]


def test_the_iphone_tile_holds_the_same_four_lines():
    swift = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "DailyView.swift").read_text()
    assert ".overlay(alignment: .topLeading) { words }" in swift and ".clipped()" in swift
    assert "tile.cardHeading.count <= 18 ? 3 : 2" in swift
    assert ".lineLimit(2)" in swift and "hook.lineLimit(hookLines)" in swift
    api = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text()
    assert 'line.hasSuffix("\\u{2026}")' not in api
