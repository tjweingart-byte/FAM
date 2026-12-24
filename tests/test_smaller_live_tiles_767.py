"""§767: the score and stock tiles are smaller with nothing taken off them.

The owner picked two of five drawn ways (12.4.26): where a game stands
moves to a column on the right of the two teams, a company's name joins its
symbol's row, and on Explore the footer goes - the reason on the card's top
border, the star a column on its right.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
SWIFT = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "LiveCards.swift").read_text(encoding="utf-8")


def _fn(name: str, size: int = 2600) -> str:
    return HTML.split("function " + name, 1)[1][:size]


def test_a_game_is_logos_with_a_centre_clock():
    # Google's card (12.8.26) gave way to option 4 of six (§913, the owner
    # 12.14.26: "much thinner"): a logo and short name either side, the
    # start time or score between them over the day, clock or Final.
    card = _fn("scoreCardHTML", 4000)
    assert card.index("side(c.away") < card.index('class="sc-mid"') < card.index("side(c.home, c.home_abbr")
    assert "sc-top" not in card and "lg + pill" not in card
    assert "LiveCardTop" not in SWIFT


def test_what_a_game_card_still_says():
    card = _fn("scoreCardHTML", 4000)
    for piece in ("cardClock(t, c)", '"Final"', "scoreStart(c.starts_utc, c.starts_at)",
                  "teamLogoHTML(name, logo)", "teamShort(name, abbr)", 'class="sc-nums"', 'class="sc-clock'):
        assert piece in card, piece
    face = SWIFT.split("struct ScoreCardFace", 1)[1].split("struct QuoteCardFace", 1)[0]
    for piece in ('"Live"', "card.clock", "card.detail", '"Final"',
                  "LiveCardText.start(card.startsUtc, at: card.startsAt)",
                  "LiveCardText.badge(name)", "side(card.away", "card.awayScore", "LiveCardText.teamShort(name, abbr)"):
        assert piece in face, piece


def test_a_price_keeps_symbol_name_time_price_and_move():
    card = _fn("quoteCardHTML", 1400)
    top = card.split('class="qt-top"', 1)[1]
    assert top.index("q.symbol") < top.index("q.name") < top.index("qt-at")
    # The time or close line is its own function since §887 (the stock
    # page says it too).
    assert "qt-price" in card and "qt-move" in card and "quoteAtText(q)" in card
    assert "closed" in _fn("quoteAtText", 800)
    face = SWIFT.split("struct QuoteCardFace", 1)[1].split("struct LiveCardBox", 1)[0]
    assert face.index("quote.symbol") < face.index("quote.name") < face.index("LiveCardText.asOf(quote)")


def test_widths_are_per_kind_and_heights_are_floors():
    # A game is option 4's card from 240 (§913).
    assert ".team-game.is-game{ width:auto; min-width:240px; max-width:max(320px, 24em);" in HTML
    assert ".team-game.is-quote{ width:172px; gap:4px; justify-content:space-between; }" in HTML
    assert "self == .game ? 240 : 172" in SWIFT
    # `large-text`: a height is a floor, on both clients.
    assert "min-height:58px" in HTML and ".frame(minHeight: 58" in SWIFT
    assert '"is-game"' in _fn("teamStripHTML", 1200) and '"is-quote"' in _fn("teamStripHTML", 1200)


def test_explore_cards_have_no_footer_but_keep_the_reason_and_the_star():
    assert ".lr-why{ position:absolute; top:-7px;" in HTML
    assert ".lr-card.has-star .lr-foot{ padding:0 8px; border-left:1px solid var(--border); }" in HTML
    card = _fn("liveCardHTML", 1400)
    assert "' has-star'" in card and "liveFootHTML(key)" in card
    foot = _fn("liveFootHTML", 1300)
    assert 'class="lr-why"' in foot and "liveStarHTML(" in foot
    # A sideways row clips what is above it: the row leaves room.
    assert ".lr-row{ align-items:stretch; padding-top:7px; }" in HTML
    assert ".padding(.top, 7)" in SWIFT and ".offset(y: -6)" in SWIFT


def test_asking_which_team_opens_a_row_under_the_card():
    redraw = _fn("redrawLiveFeet", 700)
    assert 'card.classList.toggle("lr-picking"' in redraw
    assert ".lr-card.lr-picking .lr-foot{ flex:1 1 100%;" in HTML
    assert "if asking { which(follow) }" in SWIFT
    assert "LiveCardText.shortTeam(name)" in SWIFT.split("private func which", 1)[1][:900]
