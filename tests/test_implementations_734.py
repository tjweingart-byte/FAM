"""The 12.1.26 implementations packet (§734): Friends search on every letter,
game cards with the league top right and no "Later today", Pick up that
carries on the same episode, Start here cards named at any length, a heard
tile off the rails, captions never doubled, the Sports rail's major leagues
and power-conference college teams, followed stocks first and shown at all
times, the double chevron, "Listen as a private search", "What Is FAM", and
no new rails."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import cache as cache_mod
import house_episodes
import live_captions
import live_sources
import power_conferences
import saved
import stories
import topics as T
import website_episodes

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"


def _swift(rel: str) -> str:
    return (IOS / rel).read_text(encoding="utf-8")


# --- 1. Friends: every letter, no tabs ------------------------------------

def test_friends_search_draws_on_every_letter_without_the_tabs():
    start = HTML.index("function searchPeople(){")
    body = HTML[start:start + 1200]
    # One letter draws the held matches at once; the server from two.
    assert "drawPeopleSearch(term);" in body
    assert "if(term.replace(/^@/, \"\").length < 2) return;" in body
    start = HTML.index("function drawPeopleSearch(term){")
    draw = HTML[start:HTML.index("function searchPeople(){")]
    assert "pf-tabs" not in draw and "renderFriends" not in draw
    friends = _swift("Views/FriendsView.swift")
    assert "heldMatches(q)" in friends and "guard !q.isEmpty" in friends
    assert "260_000_000" not in friends


# --- 2. Game cards ---------------------------------------------------------

def _scheduled(id_, home, away, starts, tags=("sports", "nba")):
    return T.Topic(id=id_, title=f"{home} vs {away}", subtitle="", query=f"q {id_}",
                   tags=tags, icon="", domain=stories.SPORTS,
                   live_line=f"Starts {starts} UTC", live_status="scheduled", live_as_of=0.0)


def _live(id_, home, away, tags):
    return T.Topic(id=id_, title=f"{home} vs {away}", subtitle="", query=f"q {id_}",
                   tags=tags, icon="", domain=stories.SPORTS,
                   live_line=f"Live · {home} 30–27 {away} · 2nd half",
                   live_status="in_progress", live_as_of=time.time())


def _hhmm(at):
    return datetime.fromtimestamp(at, tz=timezone.utc).strftime("%H:%M")


def test_a_game_to_come_says_its_league_and_not_later_today():
    now = time.time()
    held = [_scheduled("tonight", "Boston Celtics", "Utah Jazz", _hhmm(now + 7200))]
    sports = T.score_rails((), now, held=held, quotes={})["sports"]
    game = next(d for d in sports if d["id"] == "tonight")
    assert game["why"] == "" and game["league"] == "NBA"
    assert "Later today" not in HTML.split("function scoreCardHTML")[1][:2000]
    # The league left the card's face with option 4 (§913); the rail's
    # filter still says it.


def test_game_cards_are_thinner_on_both_clients():
    # 68 since §734; 52 since §767, with nothing taken off the card; 58
    # since §918, one height for games and prices.
    assert "min-height:58px; padding:6px 10px 6px 12px" in HTML
    assert ".frame(minHeight: 58, alignment: .leading)" in _swift("Views/LiveCards.swift")


# --- 7. Major leagues only, unless followed --------------------------------

def test_power_conferences_are_matched_by_whole_name():
    assert power_conferences.conference_of("Duke Blue Devils") == "ACC"
    assert power_conferences.conference_of("Texas A&M Aggies") == "SEC"
    assert power_conferences.conference_of("texas a m aggies") == "SEC"
    assert power_conferences.conference_of("UCLA Bruins") == "Big Ten"
    assert power_conferences.conference_of("Bruins") == ""
    assert power_conferences.conference_of("Vassar Brewers") == ""
    assert power_conferences.conference_of("St. John's Red Storm") == ""


def test_random_college_games_are_not_popular():
    held = [_live("small", "Vassar Brewers", "Bryant Bulldogs", ("sports", "college basketball")),
            _live("big", "Duke Blue Devils", "Kansas Jayhawks", ("sports", "college basketball")),
            _live("pro", "Boston Celtics", "Utah Jazz", ("sports", "nba")),
            _live("wnba", "Las Vegas Aces", "New York Liberty", ("sports", "wnba"))]
    ids = {d["id"] for d in T.score_rails((), time.time(), held=held, quotes={})["sports"]}
    assert "big" in ids and "pro" in ids
    assert "small" not in ids and "wnba" not in ids


def test_soccer_leagues_now_reach_the_rail():
    now = time.time()
    held = [_scheduled("epl", "Arsenal FC", "Chelsea FC", _hhmm(now + 7200),
                       tags=("sports", "premier league")),
            _scheduled("ipl", "Mumbai Indians", "Chennai Super Kings", _hhmm(now + 7200),
                       tags=("sports", "indian premier league"))]
    sports = T.score_rails((), now, held=held, quotes={})["sports"]
    ids = {d["id"]: d for d in sports}
    assert "epl" in ids and ids["epl"]["league"] == "EPL"
    assert "ipl" not in ids


def test_a_followed_college_team_is_theirs():
    assert T.followed_teams(["duke blue devils"]) == ("duke blue devils",)
    card = {"home": "Duke Blue Devils", "away": "Vassar Brewers"}
    assert T._followable_teams(card, set()) == ["Duke Blue Devils"]  # noqa: SLF001


# --- 8 and 10. Stocks: theirs first, and at all times ----------------------

def test_followed_stocks_lead_the_markets_rail():
    now = time.time()
    quotes = {s: {"data": {"c": 100.0 + i, "dp": 0.1 * (i % 5) + 0.01, "t": int(now)},
                  "is_open": True, "at": now - 30}
              for i, s in enumerate(("AAPL", "MSFT", "AMZN", "GOOGL"))}
    rows = T.score_rails(["amazon"], now, held=[], quotes=quotes)["markets"]
    following = [i for i, r in enumerate(rows) if r.get("following")]
    assert following and following == list(range(len(following)))


def test_a_closed_markets_last_price_still_shows_as_a_close():
    now = time.time()
    friday = now - 2 * 86400
    held = {"data": {"c": 262.48, "dp": 1.4, "t": friday}, "is_open": False, "at": friday}
    assert not live_sources.usable_sweep(held, now)
    shown = live_sources.shown_quote(held, now)
    assert shown and shown["stale"] and shown["is_open"] is False
    old = dict(held, data=dict(held["data"], t=now - 9 * 86400))
    assert live_sources.shown_quote(old, now) is None
    assert '" close"' in HTML and "closedAt" in _swift("API.swift")


# --- 3. Pick up carries on the same episode -------------------------------

def test_a_part_heard_row_keeps_its_episode(tmp_path):
    store = saved.SavedStore(str(tmp_path / "saved.db"))
    assert store.note_progress("u", "why the sky is blue", 3, 60.0, title="Sky",
                               duration=180.0, episode="ep-123")
    rows = store.progress("u")
    assert rows[0]["episode"] == "ep-123"
    # A later write without one keeps it.
    store.note_progress("u", "why the sky is blue", 3, 70.0, duration=180.0)
    assert store.progress("u")[0]["episode"] == "ep-123"


def test_an_unfinished_episode_replays_by_id_on_both_clients():
    """Carried on from Recently listened since §982, by its id as before."""
    play = HTML[HTML.index("function playHistory(i){"):][:2400]
    assert 'episode: item.episode || ""' in play
    assert "pendingResumeSeek = item.seconds > 0" in play
    yours = _swift("YourFAM.swift")
    assert 'ep.episodeID = item.episode ?? ""' in yours
    assert "play(historyEpisode(item), resumeAt: item.seconds ?? 0)" in yours


# --- 4. Start here named at any length ------------------------------------

def test_a_start_here_card_borrows_the_written_title():
    import app as appmod

    src = Path(appmod.__file__).read_text(encoding="utf-8")
    assert "def _startup_written_at(tile: dict, probes: Optional[dict] = None) -> int:" in src
    # The page's cards share one read of the cache (§745).
    assert "_startup_written_at(tile, probes) if tid.startswith(startup.ID_PREFIX)" in src


# --- 5. Heard, off the rails ----------------------------------------------

def test_a_played_tile_leaves_the_rails():
    # Marked once half is heard, never on the tap (§837).
    assert "markTileHeard(episodeTopicId);" in HTML
    assert "heardNow[t.id]" in HTML
    # Per account, and under the server's REMAKE_AFTER (a day).
    assert "kept.who === who" in HTML and "HEARD_TILES_MS = 20 * 3600 * 1000" in HTML
    model = _swift("AppModel.swift")
    assert "func wentToBack()" in model
    # Build 15: per account, for 20 hours, kept across launches, cleared at
    # sign-out - as the web's `fam.heardTiles`.
    assert "heardTiles[id] = Date()" in model and "saveHeardTiles()" in model
    assert "static let heardTileLife: TimeInterval = 20 * 3600" in model
    assert 'kept["who"] as? String == who' in model
    forget = model[model.index("func forgetEverything()"):][:700]
    assert "heardTiles = [:]" in forget


# --- 6. Captions never doubled -------------------------------------------

def test_a_replaced_stream_adds_no_captions():
    live_captions.reset()
    first = live_captions.open_track("k")
    live_captions.publish("k", ["One."], [0.0], owner=first)
    second = live_captions.open_track("k")
    live_captions.publish("k", ["One."], [0.0], owner=second)
    live_captions.publish("k", ["Two."], [1.0], owner=first)   # the old stream
    live_captions.publish("k", ["Two."], [1.0], owner=second)
    live_captions.close("k", owner=first)
    sentences, done = live_captions.read("k")
    assert sentences == ["One.", "Two."] and not done
    live_captions.close("k", owner=second)
    assert live_captions.read("k")[1]
    live_captions.reset()


# --- 9. The double chevron ------------------------------------------------

def test_a_missing_picture_is_the_double_chevron():
    seed = HTML[HTML.index("function seedThumbSVG(type){"):][:500]
    assert 'M60 62 L80 42 L100 62' in seed and "circle" not in seed
    assert "Self.chevrons" in _swift("Views/Shared.swift")


# --- 11. Listen as a private search --------------------------------------

def test_a_friends_episode_can_be_heard_privately():
    assert "Listen as a private search" in HTML
    assert "private: !!privately" in HTML
    chat = _swift("Views/ChatView.swift")
    assert 'Label("Listen as a private search", systemImage: "lock")' in chat
    assert "ep.isPrivate = privately" in _swift("AppModel.swift")


# --- 12. What Is FAM ------------------------------------------------------

def test_the_website_opens_on_what_is_fam():
    assert website_episodes.entries(website_episodes.DEFAULT)[0] == "What Is FAM"
    assert "Thanksgiving" not in website_episodes.DEFAULT


def test_what_is_fam_is_put_once_and_kept():
    cache = cache_mod.MemoryScriptCache()
    first = asyncio.run(house_episodes.ensure(cache))
    assert first["what is FAM"] == "written" and set(first.values()) == {"written"}
    again = asyncio.run(house_episodes.ensure(cache))
    assert again["what is FAM"] == "kept" and set(again.values()) == {"kept"}
    # Every sentence says something; no line is a question.
    for line in house_episodes.WHAT_IS_FAM.sentences:
        assert line.strip() and not line.rstrip().endswith("?")


# --- 14. No new rails ------------------------------------------------------

def test_no_rail_per_topic_is_ever_added():
    assert T.SUBJECT_SHELVES is False
    assert "shelves=1" not in HTML
    assert 'name: "shelves"' not in _swift("API.swift")


# --- Sports cards are BALLDONTLIE's alone ---------------------------------

def test_a_news_story_about_a_team_is_not_a_card():
    news = T.Topic(id="news", title="Celtics sign a guard", subtitle="", query="q news",
                   tags=("sports", "nba"), icon="", domain=stories.SPORTS)
    assert T.game_card(news) == {}
    assert T.score_cards([news]) == []


def test_a_cards_sides_are_balldontlies_not_the_composers_title():
    game = T.Topic(id="g", title="Boston Hosts Utah in a Late Tip", subtitle="",
                   query="q g", tags=("sports", "nba"), icon="", domain=stories.SPORTS,
                   live_line="Starts 23:30 UTC", live_status="scheduled",
                   subject="Boston Celtics vs Utah Jazz")
    card = T.game_card(game)
    assert card["home"] == "Boston Celtics" and card["away"] == "Utah Jazz"
    assert card["starts_utc"] == "23:30"


def test_the_websites_games_are_balldontlies_or_none():
    shots = (ROOT / "tools" / "landing_shots.py").read_text(encoding="utf-8")
    assert '"sports": [],' in shots and "make_signals()().collect" in shots
    assert "Thunder" not in shots and "Eagles" not in shots
