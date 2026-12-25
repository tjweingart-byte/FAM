"""§913: option 4 of six thinner game cards - logos with a centre clock.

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


def test_every_card_is_the_priced_card_s_height_with_no_empty_line():
    # The owner, 12.14.26: "remove the empty space on live and final cards,
    # make all of them the size of the pregame card. Take away the 'Today'".
    card = HTML.split("  function scoreCardHTML(t){", 1)[1][:4000]
    # No line drawn empty: the clock only when there is one, the prices'
    # lines only on a priced card, which a card without them makes up for
    # with larger logos and score in the same height.
    assert "(small ? '<span class=\"sc-clock" in card
    assert "(priced ? '<span class=\"sc-ml\">'" in card
    assert "(priced ? ' is-priced' : ' is-big')" in card
    assert ".sc-row{ display:flex; align-items:center; justify-content:space-between; gap:10px; min-height:44px; }" in HTML
    assert ".sc-row.is-big .sc-nums{ font-size:22px; line-height:1.1818; }" in HTML  # 26px, and it grows with the text (§1001)
    # "Today" is never said; another day is, beside the time.
    assert 'start.slice(0, cut) === "Today"' in card
    assert ': c.state === "final" ? "Final" : "";' in card
    # The live clock in coral.
    assert 'c.state === "live" ? escapeHtml(cardClock(t, c))' in card
    assert 'String(c.clock || c.detail || "")' in HTML
    assert ".sc-clock.is-live{ color:var(--coral); }" in HTML
    assert ".team-game.is-game{ width:auto; min-width:240px; max-width:max(320px, 24em); gap:0; padding:6px 12px; }" in HTML
    face = SWIFT.split("struct ScoreCardFace", 1)[1].split("struct QuoteCardFace", 1)[0]
    assert "Text(bigLine(card))" in face and "Text(smallLine(card))" in face
    assert 'card.state == "live" ? FAMColor.coral : FAMColor.textMuted' in face
    assert "let big = !priced(card)" in face and ".frame(minHeight: 44)" in face
    assert 'start[..<space] == "Today"' in face
    assert 'return card.state == "final" ? "Final" : ""' in face


def test_the_phone_reads_the_clock_and_an_older_server_still_works():
    assert "let clock: String" in API
    assert 'clock = (try? c.decodeIfPresent(String.self, forKey: .clock)) ?? ""' in API
    assert "!card.clock.isEmpty ? card.clock : card.detail" in SWIFT


def test_a_clock_past_fifteen_minutes_keeps_only_its_period():
    # The owner, 12.14.26: "show the period only when the clock is past 15
    # minutes" - the sweep's clock, so a time older than that is not where
    # the game stands.
    import re

    js = HTML.split("function cardClock(t, c){", 1)[1][:400]
    assert "var CLOCK_FRESH_S = 15 * 60;" in HTML
    assert "if(clockStale(t))" in js
    drop = re.compile(r"\s*\d{1,2}(?::\d{2}(?:\.\d)?|\.\d)$")
    assert drop.sub("", "Q2 10:53") == "Q2" and drop.sub("", "OT 0.4") == "OT"
    assert drop.sub("", "End Q3") == "End Q3" and drop.sub("", "10:53") == ""
    assert "static let clockFresh: TimeInterval = 15 * 60" in SWIFT
    assert "LiveCardText.clockStale(game.liveAsOf)" in SWIFT
    assert "TimelineView(.periodic(from: .now, by: 60))" in SWIFT
    # A stale reading redraws the strip and the rail with nothing new.
    assert "JSON.stringify([myFamTeams, myFamQuotes]) + stale() !== before" in HTML
    assert "staleNow === liveRailsStale" in HTML


def test_a_score_too_old_to_stand_takes_its_clock_with_it():
    src = (ROOT / "topics.py").read_text(encoding="utf-8")
    assert src.count('card.update(home_score=None, away_score=None, detail="", clock="")') == 2


def test_moneylines_under_the_logos_spread_and_total_in_the_middle():
    # The owner, 12.14.26: "put the Polymarket line back on the card", then
    # "The moneyline for each team should be under the logo, and in the
    # middle it should show the over/under for the game and the spread".
    import game_odds

    assert [game_odds.moneyline(p) for p in (0.71, 0.29, 0.5)] == ["-245", "+245", "+100"]
    card = HTML.split("  function scoreCardHTML(t){", 1)[1][:3600]
    assert 'side(c.away, c.away_abbr, c.away_logo, moneyline("away_moneyline"))' in card
    assert 'side(c.home, c.home_abbr, c.home_logo, moneyline("home_moneyline"))' in card
    assert '<span class="sc-line">' in card and ">Polymarket" in card
    text = HTML.split("  function scoreOddsText(o, c){", 1)[1][:900]
    assert 'o.spread_side === "home"' in text and '"O/U " + escapeHtml(o.total_points)' in text
    face = SWIFT.split("struct ScoreCardFace", 1)[1].split("struct QuoteCardFace", 1)[0]
    assert "line: moneyline(card, home: false)" in face and "line: moneyline(card, home: true)" in face
    assert "Text(oddsLine(card).isEmpty" in face and '"POLYMARKET"' in face
    assert "let homeMoneyline: String?" in API and "let spreadSide: String?" in API
