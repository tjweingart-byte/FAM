"""The 12.9.26 implementations packet (§833).

1. DailyFAM: the strip's heading is "Your teams and stocks" whatever it
   holds, with room between it and "Pick up where you left off", and Pick
   up is one row that scrolls sideways.
2. A game or a price asks "Hear an episode about ..." before it makes
   anything, and every card on Explore's rails can make one
   (tests/test_explore_731.py, test_explore_live_726.py,
   test_followed_games_739.py pin the server's half).
3. Copy link copies the link alone (tests/test_sharing.py).
4. No picture twice in a playlist, and a row with today's episode written
   wears that episode's picture.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import thumbnails as th  # noqa: E402
import topics as T  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM" / "Views"


def _func(src: str, head: str, n: int = 1500) -> str:
    i = src.index(head)
    return src[i:i + n]


# --- 1. DailyFAM's top ---------------------------------------------------------

def test_the_strip_says_teams_and_stocks_whatever_it_holds():
    strip = _func(HTML, "function teamStripHTML(")
    assert 'var head = "Your teams and stocks";' in strip
    assert '"Your stocks"' not in strip and '"Your teams"' not in strip
    swift = (IOS / "FollowParts.swift").read_text(encoding="utf-8")
    assert 'private var heading: String { "Your teams and stocks" }' in swift


def test_room_between_the_playlists_and_the_strip():
    """Pick up's room (§833), kept by Your playlists in its place (§998);
    16 rather than 22 since dailyFAM's spacing was set in one place (§1044)."""
    assert "#screen-myfam .team-strip{ margin:16px 0 0; }" in HTML
    assert "#homeMixes + #myfamFeed > .team-strip" not in HTML  # it would win
    strip = (IOS / "FollowParts.swift").read_text(encoding="utf-8").split("struct TeamStrip", 1)[1]
    assert ".padding(.top, 16)\n            .modifier(AskBeforePlaying" in strip


def test_dailyfam_spacing_and_faces_are_the_landing_plans():
    """docs/dailyfam-landing-plan.md, section 6 (§1044): 20 above a rail's
    heading and 10 under it, on dailyFAM only; faces 52 across."""
    for rule in ("#screen-myfam .feed-section{ margin:0; }",
                 "#screen-myfam .feed-title{ margin:20px 0 10px; font-size:17px; }",
                 "#screen-myfam .feed-playall{ margin-bottom:10px; }",
                 ".myfam-circle .yf-friend{ font-size:11px; width:max(52px, 5.8em - 12px);",
                 ".myfam-circle .yf-ring{ width:52px; height:52px;"):
        assert rule in HTML, rule




# --- 2. a game or a price asks first ---------------------------------------------

def test_a_card_tap_asks_before_it_plays():
    # Both the DailyFAM strip and Explore's rails: never straight to a play.
    assert HTML.count('onclick="askLiveCard(this.dataset.topic)"') == 2
    assert 'onclick="startBankTopic(this.dataset.topic)">\' + inner' not in HTML
    ask = _func(HTML, "function askLiveCard(", 600)
    assert '"Hear an episode about " + escapeHtml(liveCardSubject(t))' in ask
    assert "startBankTopic(topicId)" in ask
    subject = _func(HTML, "function liveCardSubject(", 400)
    # By nickname, as the owner wrote it: "spurs vs grizzlies".
    assert "shortTeam(c.away)" in subject and "t.name || t.symbol" in subject


def test_the_app_asks_too():
    cards = (IOS / "LiveCards.swift").read_text(encoding="utf-8")
    assert 'Button("Hear an episode about \\(ask.subject)") { play(ask.tile) }' in cards
    assert "struct AskBeforePlaying: ViewModifier" in cards
    assert "play: { asking = LiveAsk(" in cards and "model.play(item.body) })" not in cards
    strip = (IOS / "FollowParts.swift").read_text(encoding="utf-8")
    # A price carries its quote, so it opens its stock page (§887).
    assert "Button { asking = LiveAsk(tile: tile, subject: subject, quote: quote) }" in strip
    assert ".modifier(AskBeforePlaying(asking: $asking) { model.play($0) })" in strip


def test_a_game_is_named_by_nickname():
    assert T.game_query({"away": "San Antonio Spurs", "home": "Memphis Grizzlies"}, "NBA") \
        == "the NBA game between the San Antonio Spurs and the Memphis Grizzlies"


# --- 4. a playlist's pictures ------------------------------------------------------

@pytest.fixture
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    t.reload()
    th._MEMO.clear()
    th._bump_generation()
    return t


def _put(row_id, facet="sports"):
    th.store().put(th.Thumb(row_id, th.STATUS_APPROVED, facet=facet,
                            mime="image/png", scene=""),
                   b"img-" + row_id.encode())
    th._bump_generation()


def _mix(*queries):
    items = [SimpleNamespace(id=f"i{n}", title=q, query=q) for n, q in enumerate(queries)]
    body = {"items": [{"id": i.id, "prompt": i.query, "minutes": 1.5} for i in items]}
    return SimpleNamespace(items=items), body


def test_a_playlist_never_wears_one_picture_twice(tree, monkeypatch):
    import app as appmod

    _put("sports")
    _put("nfl")
    # The screenshot's shape: every row's words resolve to one picture.
    monkeypatch.setattr(appmod, "_picture_url", lambda q, t="", m=0: th.url_for("nfl"))
    mix, body = _mix("today's trending sports story", "today's trending stock story",
                     "today's trending political story")
    appmod._mix_pictures(mix, body)  # noqa: SLF001
    shown = [out["picture"] for out in body["items"] if out["picture"]]
    assert shown[0] == th.url_for("nfl")
    assert len(shown) == len(set(shown))


def test_a_row_with_todays_episode_wears_its_picture(monkeypatch):
    import app as appmod

    asked = []

    def picture(q, t="", m=0):
        asked.append((q, t, m))
        return "/api/thumb/" + ("music" if t == "Billboard's 2026 tour gross" else "trending")

    monkeypatch.setattr(appmod, "_picture_url", picture)
    mix, body = _mix("today's trending pop culture story", "today's trending political story")
    body["items"][0]["episode_title"] = "Billboard's 2026 tour gross"
    appmod._mix_pictures(mix, body)  # noqa: SLF001
    assert body["items"][0]["picture"] == "/api/thumb/music"
    assert asked[0][:2] == ("today's trending pop culture story", "Billboard's 2026 tour gross")
    # Titles are read before pictures on every route that answers a mix.
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    out = _func(src, "def _mix_out(", 1200)
    assert out.index("_mix_episode_titles(body)") < out.index("_mix_pictures(mix, body)")
