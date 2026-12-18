"""§918: DailyFAM's teams-and-stocks strip draws games and prices at one
height (the owner 12.16.26: "made the games thinner and the stocks taller
so they match on dailyFAM") - 58, a floor, on both clients."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "static" / "index.html").read_text()
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text()


def test_one_floor_for_games_and_prices_on_the_web():
    assert ".team-game{ flex:0 0 auto; width:188px; min-height:58px; padding:6px 10px 6px 12px;" in HTML
    # A game thinner: its row 48 -> 44, so 64 -> 58.
    assert "min-height:44px; }" in HTML.split(".sc-row{", 1)[1][:200]
    # A price taller: larger figures, its rows spread over the card.
    assert ".team-game.is-quote{ width:172px; gap:4px; justify-content:space-between; }" in HTML
    assert ".team-game .qt-price b{ font-size:18px; }" in HTML
    # A floor, never a fixed height (`large-text`).
    strip = HTML.split(".team-game{ flex:0 0 auto;", 1)[1].split(".sc-badge.has-logo{", 1)[0]
    assert " height:58px" not in strip and ";height:58px" not in strip


def test_one_floor_for_games_and_prices_on_the_phone():
    assert ".frame(minHeight: 58, alignment: .leading)" in SWIFT
    assert ".frame(height: 58" not in SWIFT
    face = SWIFT.split("struct ScoreCardFace", 1)[1].split("struct QuoteCardFace", 1)[0]
    assert ".frame(minHeight: 44)" in face and "size: big ? 28 : 20" in face
    quote = SWIFT.split("struct QuoteCardFace", 1)[1].split("enum LiveCardKind", 1)[0]
    assert "FAMFont.mono(18, bold: true)" in quote and "Spacer(minLength: 0)" in quote
    assert ".frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)" in quote
