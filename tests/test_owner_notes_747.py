"""The 12.2.26 packet (PROBLEMS.md §747): what the owner asked for, pinned.

Made for you leaves off what it showed on an earlier day and was never
played; the "Follow X?" card stops after two visits unanswered; the topic
picker is A to Z and groups sports by league; the team search filters by
league; a follow is a friend request.
"""
from __future__ import annotations

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import stories  # noqa: E402
import topics as T  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts: str) -> str:
    with open(os.path.join(HERE, *parts), encoding="utf-8") as fh:
        return fh.read()


def _fn(page: str, opener: str, size: int = 2500) -> str:
    start = page.index(opener)
    return page[start:start + size]


@pytest.fixture
def store(tmp_path):
    return T.EventStore(str(tmp_path / "events.db"))


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    """The seeded tree, as test_follow_696 builds it."""
    cats = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", cats)
    C.apply_seed(cats)
    T.reset_topic_tags()
    monkeypatch.setattr(T, "world_inventory", lambda *a, **k: ([], []))
    stories.seed([])
    yield cats
    stories.seed([])
    T.reset_topic_tags()


# --- 1. Made for you: passed over yesterday is not offered today ----------

def test_passed_over_reads_earlier_unplayed_made_for_you_tiles(store):
    now = time.time()
    yesterday = now - 86400
    store.record_impressions("u", [("from_history", "a"), ("from_history", "b"),
                                   ("trending", "c")], at=yesterday)
    store.record_impressions("u", [("from_history", "d")], at=now)
    store.record(T.Event("u", "play", "b", "", (), yesterday + 60))
    passed = store.passed_over("u", "from_history", before=now - 3600,
                               since=now - 7 * 86400)
    assert passed == {"a"}, (
        "played (b), another rail's (c) and today's (d) tiles are not passed over")
    assert store.passed_over("", "from_history", before=now, since=0) == set()


def _mfy(feed: dict) -> list:
    return [t["id"] for s in feed["sections"] if s["key"] == "from_history"
            for t in s["topics"]]


def test_made_for_you_leaves_off_what_was_passed_over(store):
    now = time.time()
    first = _mfy(T.build_feed(store, "u", now=now, interests=["tech", "sports"],
                              has_account=True))
    assert first, "precondition: Made for you has tiles"
    again = _mfy(T.build_feed(store, "u", now=now, interests=["tech", "sports"],
                              has_account=True, passed=set(first)))
    assert not set(first) & set(again), "a tile passed over yesterday came back"


def test_the_server_passes_yesterdays_impressions_to_the_feed():
    body = _fn(_read("app.py"), "def _draw_myfam(", 2600)
    assert 'EVENTS.passed_over(user, "from_history", before=today' in body
    assert "passed=passed" in body
    assert T.PASSED_OVER_DAYS >= 1


# --- 3. "Follow X?" stops after two visits unanswered ----------------------

def test_the_follow_question_is_never_drawn():
    # §886 supersedes the two-visit limit: the question is gone.
    page = _read("static", "index.html")
    assert "function paintFollowAsk(" not in page
    daily = _read("ios", "FAM", "FAM", "Views", "DailyView.swift")
    assert "FollowAskCard()" not in daily


# --- 6 and 7. A to Z, and sports by league ----------------------------------

def test_the_picker_is_alphabetical_and_teams_name_their_league(tree):
    tree = T.follow_tree()
    for world in tree["worlds"]:
        labels = [s["label"].lower() for s in world["subtopics"]]
        assert labels == sorted(labels), world["id"]
    sports = next(w for w in tree["worlds"] if w["id"] == "sports")
    football = next(s for s in sports["subtopics"] if s["label"] == "American Football")
    eagles = next(m for m in football["more"] if m["label"] == "Philadelphia Eagles")
    assert eagles["under"] == "NFL"
    nfl = next(m for m in football["more"] if m["label"] == "NFL")
    assert "under" not in nfl, "the subject's own child needs no league"


def test_every_team_on_the_team_search_has_a_league():
    import app as appmod
    import category_seed

    missing = [name for name, node in category_seed.all_teams().items()
               if not appmod._team_league(node, name)]
    assert missing == []


def test_the_team_search_and_picker_draw_league_chips():
    page = _read("static", "index.html")
    assert 'class="ls-leagues"' in page and "function pickLiveLeague(" in page
    assert 'class="ob-leagues"' in page and "league: setLeague" in page
    assert "League" in _read("ios", "FAM", "FAM", "Views", "LiveCards.swift")
    assert "leagueChips" in _read("ios", "FAM", "FAM", "Views", "Door.swift")


# --- 11. A follow is a friend request ---------------------------------------

def test_requests_are_follows_not_followed_back(tmp_path):
    import social

    graph = social.SocialStore(str(tmp_path / "social.db"))
    for uid, handle in (("a", "ann"), ("b", "bob"), ("c", "cat")):
        graph.set_person(uid, handle.title(), handle)
    graph.follow("b", "a")                      # Bob asks Ann
    assert graph.relation("a", "b") == "requested_you"
    assert graph.relation("b", "a") == "requested"
    assert [p["user_id"] for p in graph.requests_to("a")] == ["b"]
    assert [p["user_id"] for p in graph.requests_from("b")] == ["a"]
    assert graph.circle_of("a") == [] and graph.circle_of("b") == [], \
        "an unanswered request opened the circle"
    assert graph.accept_request("a", "b")
    assert graph.relation("a", "b") == "friends" == graph.relation("b", "a")
    assert graph.requests_to("a") == []
    assert not graph.accept_request("a", "c"), "accepted a request nobody sent"
    graph.follow("c", "a")
    assert graph.decline_request("a", "c")
    assert graph.relation("a", "c") == "" and graph.requests_to("a") == []
    assert graph.unfriend("a", "b") == 2
    assert graph.relation("a", "b") == "", "a removed friend came back as a request"


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod

    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    with TestClient(appmod.app) as c:
        yield c


def _signed_in(client, email, name, handle):
    client.post("/api/auth/signup", json={"email": email, "password": "password12"})
    client.post("/api/me", json={"name": name, "handle": handle})
    return client.get("/api/auth/me").json()["user_id"]


def test_the_requests_endpoints(client):
    from fastapi.testclient import TestClient

    import app as appmod

    stamp = str(time.time_ns())[-8:]
    me = _signed_in(client, f"me{stamp}@b.com", "Me", f"me{stamp}")
    other = TestClient(appmod.app)
    with other:
        them = _signed_in(other, f"th{stamp}@b.com", "Them", f"th{stamp}")
        sent = other.post("/api/friends/follow", json={"user_id": me}).json()
        assert sent["relation"] == "requested"
    page = client.get("/api/friends").json()
    assert [p["user_id"] for p in page["requests"]] == [them]
    assert page["friends"] == []
    person = client.get("/api/person", params={"handle": f"th{stamp}"}).json()
    assert person["relation"] == "requested_you"
    took = client.post("/api/friends/requests/accept", json={"user_id": them})
    assert took.status_code == 200 and took.json()["relation"] == "friends"
    # Confirming twice (two devices) is still friends, not an error.
    again = client.post("/api/friends/requests/accept", json={"user_id": them})
    assert again.status_code == 200 and again.json()["relation"] == "friends"
    assert [p["user_id"] for p in client.get("/api/friends").json()["friends"]] == [them]
    assert client.post("/api/friends/remove", json={"user_id": them}).json()["ok"]
    page = client.get("/api/friends").json()
    assert page["friends"] == [] and page["requests"] == [] and page["requested"] == []


# --- 4. Cards say less ------------------------------------------------------

def test_a_card_line_fits_its_budget_and_is_never_cut_mid_word():
    import startup

    long = ("The Philadelphia Eagles lost again on Sunday night to the Dallas "
            "Cowboys in overtime after a missed kick")
    line = startup.short_hook(long)
    assert len(line) <= startup.MAX_HOOK and line.endswith("…")
    assert long.startswith(line[:-1]), "a word was cut in half"
    clause = startup.short_hook("Why the Eagles defense collapsed against Dallas, "
                                "and what it means for the playoff race this January")
    assert clause == "Why the Eagles defense collapsed against Dallas."
    assert startup.short_hook("Short and plain.") == "Short and plain."


def test_a_card_title_is_cut_only_at_a_clause():
    import startup

    assert startup.short_title("Nvidia Earnings Beat Expectations: What the Data "
                               "Center Surge Means for Investors") == "Nvidia Earnings Beat Expectations"
    whole = "How the Cowboys Turned Their Season Around With a Rookie Quarterback"
    assert startup.short_title(whole) == whole, "a title was ended mid-thought"


def test_every_card_surface_is_budgeted_and_the_writers_are_asked_for_less():
    app_src = _read("app.py")
    assert "    _short_cards(tiles)" in _fn(app_src, "def _name_written_tiles(", 1800)
    writer = _read("script_generator.py")
    # In characters too, since §899: characters decide a tile's lines.
    assert writer.count("<<TITLE: at most 38 characters>>") == 2
    assert "<<SUMMARY: six to ten words, at most 52 characters>>" in writer
    assert "three to eight words" not in writer and "twelve to twenty" not in writer
    assert "up to eight \"\n    \"words on what the episode will explain, 52 characters" in _read("watch.py")
    assert "3-6 words, 38 characters at most. The tile's name." in _read("stories.py")


# --- 2. Settings opens the door's own picker -------------------------------

def test_settings_topics_open_the_new_picker():
    page = _read("static", "index.html")
    assert 'settingsRow("Topics you follow",' in page
    row = _fn(page, 'settingsRow("Topics you follow",', 200)
    assert "Onboarding.editTopics()" in row and "openInterestsFromSettings" not in row
    edit = _fn(page, "    function editTopics(){", 1400)
    assert 'steps = ["topics"]' in edit and "memberRead" in edit
    save = _fn(page, "    function saveEdit(){", 1100)
    # Each kept topic under the id it was stored as, never its display label
    # (review), and "Saved" only once the server has it.
    assert "storedIds(" in save and "savePreferences({ topics: ids })" in save
    assert "if(d) done();" in save and "Could not save your topics" in save
    assert "intro_done" not in save and "/api/follow/mix" not in save, \
        "editing topics from Settings is not a first run"
    assert 'flow === "edit"){ saveEdit(); return; }' in page
    swift = _read("ios", "FAM", "FAM", "Views", "SettingsView.swift")
    assert "TopicsEditorView()" in swift and "InterestsView(mode: .settings)" not in swift
    door = _read("ios", "FAM", "FAM", "Views", "Door.swift")
    assert "struct TopicsEditorView: View" in door
    assert 'you.savePreference(["topics": ids])' in door
    assert "storedID[$0.label.lowercased()] ?? $0.label" in door


# --- 8. Scores and prices keep themselves current --------------------------

def test_live_now_answers_from_memory_with_a_list_of_lines():
    body = T.live_now([], ["nothing-held"])
    assert set(body) == {"teams", "quotes", "lines"}
    assert body["lines"] == [] and isinstance(body["lines"], list)
    src = _fn(_read("topics.py"), "def live_now(", 2200)
    for outside in ("requests.", "httpx", "urlopen", "anthropic"):
        assert outside not in src, "a poll reached outside the server"


def test_the_endpoint_and_both_clients_poll_while_in_front():
    app_src = _read("app.py")
    assert '@app.get("/api/live/now")' in app_src
    page = _read("static", "index.html")
    assert "var LIVE_POLL_MS = 60000" in page
    tick = _fn(page, "  function livePollTick(){", 400)
    assert "document.hidden" in tick and "refreshLiveNow()" in tick and "loadLiveRails(true)" in tick
    assert "setInterval(livePollTick, LIVE_POLL_MS)" in page
    model = _read("ios", "FAM", "FAM", "AppModel.swift")
    assert "func refreshLiveNow() async" in model
    assert "await model.refreshLiveNow()" in _read("ios", "FAM", "FAM", "FAMApp.swift")
    assert "AppModel.livePollSeconds" in _read("ios", "FAM", "FAM", "Views", "LiveCards.swift")


# --- 5. Polymarket's prices on a game before kickoff ------------------------

EVENT = {
    "title": "Cowboys vs. Eagles", "closed": False, "slug": "nfl-dal-phi-2026-12-07",
    "markets": [
        # A half's line, listed first: never the game's (review).
        {"question": "1H Spread: Cowboys (+1.5)", "outcomes": '["Cowboys", "Eagles"]',
         "outcomePrices": '["0.55", "0.45"]'},
        {"question": "1H Moneyline", "outcomes": '["Cowboys", "Eagles"]',
         "outcomePrices": '["0.45", "0.55"]'},
        {"question": "Cowboys vs. Eagles", "outcomes": '["Cowboys", "Eagles"]',
         "outcomePrices": '["0.36", "0.64"]'},
        {"question": "Spread: Eagles (-3.5)", "outcomes": '["Eagles", "Cowboys"]',
         "outcomePrices": '["0.51", "0.49"]'},
        {"question": "Cowboys vs. Eagles: O/U 47.5", "outcomes": '["Over", "Under"]',
         "outcomePrices": '["0.5", "0.5"]'},
        {"question": "Will it snow?", "outcomes": '["Yes", "No"]',
         "outcomePrices": '["0.1", "0.9"]'},
    ],
}


def test_a_game_event_reads_as_favourite_spread_and_total():
    import game_odds

    odds = game_odds.parse_event(EVENT, "Philadelphia Eagles", "Dallas Cowboys")
    assert odds == {"favourite": "Eagles", "win_percent": 64,
                    "spread": "Eagles -3.5", "total": "O/U 47.5",
                    # §910: each side's moneyline, the spread's side.
                    "home_moneyline": "-178", "away_moneyline": "+178",
                    "spread_side": "home", "spread_points": "-3.5", "total_points": "47.5"}
    assert game_odds.parse_event({"markets": []}, "A B", "C D") == {}
    assert game_odds.nickname("Boston Red Sox") == "Red Sox"


def test_odds_are_asked_on_the_sweep_at_most_once_per_window(monkeypatch):
    import asyncio

    import game_odds
    import live_sources

    calls = []

    async def fake(url, headers, params, timeout):
        calls.append(params["q"])
        return {"events": [EVENT]}

    monkeypatch.setattr(live_sources, "_json", fake)
    monkeypatch.setattr(game_odds, "enabled", lambda: True)
    monkeypatch.setattr(game_odds, "ODDS", {})
    games = [("Philadelphia Eagles", "Dallas Cowboys", "nfl", "2026-12-08")]
    now = 1_000_000.0
    assert asyncio.run(game_odds.refresh(games, now=now)) == 1
    assert calls == ["Eagles Cowboys"]
    assert asyncio.run(game_odds.refresh(games, now=now + 60)) == 0, "asked again inside the window"
    held = game_odds.for_game("Philadelphia Eagles", "Dallas Cowboys", now=now + 60)
    assert held["spread"] == "Eagles -3.5" and held["source"] == "Polymarket"
    assert game_odds.for_game("Philadelphia Eagles", "Dallas Cowboys",
                              now=now + game_odds.ODDS_MAX_AGE + 1) == {}
    monkeypatch.setattr(game_odds, "enabled", lambda: False)
    monkeypatch.setattr(game_odds, "ODDS", {})
    assert asyncio.run(game_odds.refresh(games, now=now)) == 0


def test_the_event_is_this_games_by_league_and_day_never_by_names_alone():
    """Review: teams meet on consecutive days, and Panthers vs Jets is both an
    NFL and an NHL game. The nearest event of this league within a day is the
    game's; nothing else is taken."""
    import game_odds

    def ev(slug, title="Cowboys vs. Eagles", **more):
        return dict({"title": title, "slug": slug, "closed": False}, **more)

    today = ev("nfl-dal-phi-2026-12-07")
    tomorrow = ev("nfl-dal-phi-2026-12-08")
    pick = game_odds._best_event
    assert pick([tomorrow, today], "Philadelphia Eagles", "Dallas Cowboys", "nfl", "2026-12-07") is today
    # A night game's UTC day is the day after the slug's local one.
    assert pick([today], "Philadelphia Eagles", "Dallas Cowboys", "nfl", "2026-12-08") is today
    assert pick([ev("nfl-dal-phi-2026-12-14")], "Philadelphia Eagles", "Dallas Cowboys",
                "nfl", "2026-12-07") is None, "a game a week off was taken"
    hockey = ev("nhl-fla-wpg-2026-12-07", title="Panthers vs. Jets")
    assert pick([hockey], "Carolina Panthers", "New York Jets", "nfl", "2026-12-07") is None
    assert pick([hockey], "Florida Panthers", "Winnipeg Jets", "nhl", "2026-12-07") is hockey
    # An event that says no date, or a league never mapped, is not a guess.
    assert pick([ev("nfl-dal-phi")], "Philadelphia Eagles", "Dallas Cowboys", "nfl", "2026-12-07") is None
    assert pick([today], "Philadelphia Eagles", "Dallas Cowboys", "xfl", "2026-12-07") is None
    # A start time beats the slug.
    timed = ev("nfl-dal-phi", gameStartTime="2026-12-07T18:00:00Z")
    assert pick([timed], "Philadelphia Eagles", "Dallas Cowboys", "nfl", "2026-12-07") is timed


def test_odds_ride_only_on_a_card_not_yet_started_and_never_on_staging():
    import spend_guard

    assert spend_guard.FORCED["GAME_ODDS"] == "0"
    src = _fn(_read("topics.py"), "def score_cards(", 2400)
    assert 'card["state"] == "scheduled"' in src and "game_odds.for_game" in src
    page = _read("static", "index.html")
    # Before kickoff only; any other state keeps the line, empty, so a game
    # is one height whatever its state (§898; back on the card after §910,
    # the owner 12.14.26: "put the Polymarket line back on the card").
    # Since §910 the moneylines sit under the logos and the spread and
    # total in the middle, named as Polymarket's.
    card = _fn(page, "  function scoreCardHTML(t){", 3600)
    assert 'var o = c.state === "scheduled" ? c.odds : null;' in card
    assert ">Polymarket" in card
    card_swift = _read("ios", "FAM", "FAM", "Views", "LiveCards.swift")
    assert 'card.state == "scheduled" ? card.odds : nil' in card_swift
    # And the matchup page says them too.
    assert 'c.state === "scheduled" ? ((d && d.odds) || c.odds) : null' in page
    assert "Polymarket" in page.split("var matchupReq = 0;", 1)[1][:9000]
    swift = _read("ios", "FAM", "FAM", "Views", "MatchupView.swift")
    assert "page?.odds ?? card.odds" in swift
    assert "await _ask_odds(league.key, rows, catalogue)" in _read("balldontlie_scores.py")
    assert "GAME_ODDS=1" in _read(".env.example")


def test_a_saved_topic_keeps_its_stored_id_through_the_editor():
    """Review: `topics_chosen` gives a catalogue id's label for display. The
    editor (and a returning member's door) save the stored id back, so
    opening Settings and tapping Save changes nothing."""
    page = _read("static", "index.html")
    ids = _fn(page, "    function storedIds(labels){", 700)
    assert "PREF_CHOICES.topics_chosen" in ids and "(t && t.id) || l" in ids
    member = page[page.index("var replace = flow === \"member\" && memberRead;"):][:1600]
    assert "storedIds(existing.concat(" in member


def test_a_card_draws_its_short_title_and_the_player_keeps_the_whole_one():
    """Review: the short title rode in `title`, and a tap hands `title` to the
    player as one nothing replaces. The short forms are fields of their own."""
    import app as appmod

    tiles = [{"title": "Nvidia Earnings Beat Expectations: What the Data Center "
                       "Numbers Say About the Rest of the AI Trade",
              "angle": "Why the data center segment carried a quarter that the "
                       "rest of the business could not, and what comes next"}]
    whole = dict(tiles[0])
    appmod._short_cards(tiles)
    assert tiles[0]["title"] == whole["title"] and tiles[0]["angle"] == whole["angle"]
    assert tiles[0]["card_title"] == "Nvidia Earnings Beat Expectations"
    assert len(tiles[0]["card_angle"]) <= 58
    page = _read("static", "index.html")
    assert page.count("seedTitleHTML(t.card_title || t.title)") == 2
    assert "topic.card_angle || topic.angle" in page
    api = _read("ios", "FAM", "FAM", "API.swift")
    assert "case card, league, cardTitle, cardAngle" in api
    assert "Text(tile.cardHeading)" in _read("ios", "FAM", "FAM", "Views", "DailyView.swift")


def test_the_minute_refresh_keeps_scroll_and_an_open_pick():
    """Review: the poll redrew Explore's live rails whole every minute,
    which put a scrolled rail back at its first card and closed a team pick;
    the DailyFAM strip did the same whenever a score moved."""
    page = _read("static", "index.html")
    load = _fn(page, "  function loadLiveRails(quiet){", 1400)
    assert "if(quiet && (livePicking ||" in load
    assert 'keepRowScroll(document.getElementById("liveRails"), drawLiveRails)' in load
    keep = _fn(page, "  function keepRowScroll(root, redraw){", 500)
    assert "scrollLeft" in keep
    assert "keepRowScroll(strip.parentNode" in page


def test_the_friend_button_names_the_relation_after_a_remove():
    """Review: after Remove friend the button read Accept (the graph drawn
    from still had them as a follower), and a redraw that named nobody
    labelled every button as if nobody had asked."""
    page = _read("static", "index.html")
    remove = _fn(page, "  function removeFriend(userId){", 1200)
    assert remove.index("friendsData.followers = gone(") < remove.index("Motion.follow(userId, false)")
    assert "/ollowPerson\\('([^']*)'\\)/.exec(btn.getAttribute(\"onclick\")" in page


def test_odds_failures_are_counted_where_admin_reads_them():
    """`rule:failures-visible`: through `live_sources._json`, counted under
    Polymarket on /admin; no second record nobody reads."""
    import game_odds
    import provider_usage

    assert not hasattr(game_odds, "LAST_FAILURE")
    assert "live_sources._json(" in _read("game_odds.py")
    assert "polymarket" in provider_usage.PROVIDERS
