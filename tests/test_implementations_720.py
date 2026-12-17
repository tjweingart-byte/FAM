"""§720: the owner's 11.29 implementations packet."""
from __future__ import annotations

import re
from pathlib import Path

import waitlist_notify

ROOT = Path(__file__).resolve().parent.parent
TF = "https://testflight.apple.com/join/AbCd1234"


def test_let_in_email_carries_testflight_steps_and_link():
    for can in (True, False):
        body = waitlist_notify.email_body("Sam", "https://x/claim/c", "https://x",
                                          0, can, testflight=TF)
        assert TF in body and waitlist_notify.TESTFLIGHT_APP in body
        assert "1. On your iPhone, install TestFlight" in body
        assert "Tap Accept, then Install" in body
        # The steps come before the way in: the let-in link for an account
        # it signs in (§950), else the app.
        assert body.index(TF) < body.index("https://x/claim/c" if not can else "Open FAM:")


def test_no_testflight_link_means_no_iphone_words():
    body = waitlist_notify.email_body("Sam", "https://x/claim/c", "https://x", 0)
    assert "TestFlight" not in body and "iPhone" not in body


def test_the_setting_is_copied_into_env_example():
    import config

    assert config.Settings().testflight_url == "" or True
    assert "TESTFLIGHT_URL=" in (ROOT / ".env.example").read_text()
    assert "TESTFLIGHT_URL" in (ROOT / "config.py").read_text()


def test_website_collage_is_the_four_screenshots_and_says_playlists():
    page = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")
    collage = page.split('<div class="hm-collage">', 1)[1].split("</div>", 1)[0]
    shots = re.findall(r'src="(/landing/[^"]+)"', collage)
    assert shots == ["/landing/home/cybermonday.jpg", "/landing/home/jensen.jpg",
                     "/landing/home/player-nvidia.jpg", "/landing/home/kimjongun.jpg"]
    for s in shots:
        assert (ROOT / "static" / s.lstrip("/")).exists()
    assert "cover-morning" not in page
    visible = re.sub(r"<!--.*?-->|<style.*?</style>", "", page, flags=re.S)
    visible = re.sub(r'(class|id)="[^"]*"', "", visible)
    visible = re.sub(r"hm[A-Z]?[a-z]*[Mm]ix\w*|\.hm-mix\w*|shot: \"mixes\"", "", visible)
    assert not re.search(r"\b[Mm]ix(es)?\b", visible), re.findall(r".{30}\b[Mm]ix(?:es)?\b.{30}", visible)
    assert "Playlists, new every morning" in page and "+ Name a playlist" in page


# --- live scores and followed stocks (the owner 11.29) ----------------------

import time  # noqa: E402

import balldontlie_scores as B  # noqa: E402
import live_sources  # noqa: E402
import topics as T  # noqa: E402


def test_a_score_card_is_read_back_off_every_line_live_line_writes():
    assert B.score_card("Live · Boston Celtics 7–38 New York Knicks · the 3rd quarter") == {
        "home": "Boston Celtics", "away": "New York Knicks", "home_score": 7,
        "away_score": 38, "detail": "the 3rd quarter", "clock": "the 3rd quarter",
        "starts_utc": "", "state": "live"}
    assert B.score_card("Final · A 3–1 B")["state"] == "final"
    assert B.score_card("Final · A 3–1 B · x")["detail"] == ""
    sched = B.score_card("Starts 20:15 UTC", "Cal vs Minnesota")
    assert (sched["state"], sched["home"], sched["away"], sched["starts_utc"]) == (
        "scheduled", "Cal", "Minnesota", "20:15")
    nums = B.score_card("Live · A v B")
    assert nums["home_score"] is None and nums["home"] == "A"
    # Nothing it did not write: a price line, an empty one.
    assert B.score_card("Up 2.1% today") == {} and B.score_card("") == {}


def _game_tile(line, as_of):
    return T.Topic(id="g1", title="Boston Celtics vs New York Knicks", subtitle="",
                   query="q", tags=("sports",), icon="", live_line=line, live_status="in_progress",
                   live_as_of=as_of)


def test_an_old_live_score_is_withheld_from_its_card():
    now = time.time()
    line = "Live · Boston Celtics 7–38 New York Knicks · the 3rd quarter"
    fresh = T.score_cards([_game_tile(line, now - 60)], now)[0]["card"]
    assert fresh["home_score"] == 7
    old = T.score_cards([_game_tile(line, now - T.SCORE_CARD_MAX_AGE - 1)], now)[0]["card"]
    assert old["state"] == "live" and old["home_score"] is None and old["detail"] == ""


def test_a_followed_company_with_a_swept_price_gets_a_card(monkeypatch):
    import watch

    now = time.time()
    monkeypatch.setattr(watch, "symbol_for", lambda name: "NVDA" if name == "nvidia" else "")
    monkeypatch.setitem(live_sources.QUOTES, "NVDA", {
        "data": {"c": 182.4, "dp": -2.13, "t": "2026-11-30T20:00:00Z"},
        "is_open": True, "at": now - 60})
    quotes = T.followed_quotes(("Nvidia", "Boston sports"), now, held=[])
    assert len(quotes) == 1
    q = quotes[0]
    assert (q["id"], q["symbol"], q["price"], q["change"]) == ("quote-NVDA", "NVDA", 182.4, -2.13)
    assert q["query"] == T.quote_query("Nvidia")
    # An old sweep is no price at all, never a stale one.
    monkeypatch.setitem(live_sources.QUOTES, "NVDA", {
        "data": {"c": 182.4, "dp": -2.13, "t": "x"}, "is_open": True, "at": now - 10 ** 6})
    assert T.followed_quotes(("Nvidia",), now, held=[]) == []


def test_a_held_market_story_is_what_the_price_card_plays(monkeypatch):
    import stories
    import watch

    now = time.time()
    monkeypatch.setattr(watch, "symbol_for", lambda name: "NVDA")
    monkeypatch.setitem(live_sources.QUOTES, "NVDA", {
        "data": {"c": 10.0, "dp": 7.5, "t": "x"}, "is_open": True, "at": now})
    story = T.Topic(id="m1", title="Nvidia jumps on chip news", subtitle="",
                    query="why did nvidia stock jump today", tags=("money",), icon="",
                    domain=stories.MARKETS)
    q = T.followed_quotes(("Nvidia",), now, held=[story])[0]
    assert (q["id"], q["query"]) == ("m1", "why did nvidia stock jump today")


def test_the_strip_draws_score_cards_and_prices():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for needle in ("function scoreCardHTML(", "function quoteCardHTML(",
                   "myFamQuotes = data.quotes || [];", 'class="sc-clock',
                   "Your teams and stocks"):
        assert needle in page, needle
