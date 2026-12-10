"""The 12.7 packet (§803): Explore's Sports rail shows final scores, not
only games to come; every DailyFAM rail shows eight and no "View more";
SpaceX gets the launch-pad picture; your story shows who viewed it."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import balldontlie_scores
import topics as T

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def _row(id_, home, away, at, state, home_score=None, away_score=None):
    row = {"id": id_, "status_state": state, "datetime": at.isoformat(),
           "date": at.date().isoformat(),
           "home_team": {"full_name": home}, "visitor_team": {"full_name": away}}
    if home_score is not None:
        row.update(home_team_score=home_score, visitor_team_score=away_score)
    return row


# --- "Display final scores too. Not just upcoming games" -----------------

def test_the_sports_rail_shows_how_todays_games_ended(monkeypatch):
    now = time.time()
    ended = datetime.fromtimestamp(now - 4 * 3600, tz=timezone.utc)
    later = datetime.fromtimestamp(now + 3 * 3600, tz=timezone.utc)
    old = datetime.fromtimestamp(now - 30 * 3600, tz=timezone.utc)
    # Grouped by UTC day: from 04:00 to 21:00 UTC the final and the game to
    # come share a day, and a dict literal keyed by day kept only the last.
    cards: dict = {}
    for at, row in (
            (ended, _row(1, "Detroit Red Wings", "Boston Bruins", ended, "final", 4, 2)),
            (later, _row(2, "Buffalo Sabres", "Toronto Maple Leafs", later, "scheduled")),
            (old, _row(3, "Chicago Blackhawks", "Dallas Stars", old, "final", 1, 3))):
        cards.setdefault(at.date().isoformat(), (now, []))[1].append(row)
    monkeypatch.setitem(balldontlie_scores.CARDS, "nhl", cards)
    sports = T.score_rails((), now, held=[], quotes={})["sports"]
    titles = [d["title"] for d in sports]
    final = next(d for d in sports if d["title"] == "Detroit Red Wings vs Boston Bruins")
    assert final["card"]["state"] == "final"
    assert final["card"]["home_score"] == 4 and final["card"]["away_score"] == 2
    assert final["league"] == "NHL"
    # A final none of whose teams they follow is at the back, after what is
    # to come (§859); a final older than the window is gone.
    assert titles.index("Detroit Red Wings vs Boston Bruins") > titles.index(
        "Buffalo Sabres vs Toronto Maple Leafs")
    assert "Chicago Blackhawks vs Dallas Stars" not in titles


def test_finals_are_capped_so_games_to_come_still_fit(monkeypatch):
    now = time.time()
    rows = []
    teams = ["Boston Bruins", "Buffalo Sabres", "Detroit Red Wings", "Florida Panthers",
             "Montreal Canadiens", "Ottawa Senators", "Tampa Bay Lightning",
             "Toronto Maple Leafs", "Carolina Hurricanes", "Columbus Blue Jackets",
             "New Jersey Devils", "New York Islanders", "New York Rangers",
             "Philadelphia Flyers", "Pittsburgh Penguins", "Washington Capitals",
             "Chicago Blackhawks", "Colorado Avalanche", "Dallas Stars", "Minnesota Wild"]
    for i in range(10):
        at = datetime.fromtimestamp(now - (i + 1) * 1800, tz=timezone.utc)
        rows.append((at, _row(i, teams[2 * i], teams[2 * i + 1], at, "final", 2, 1)))
    cards: dict = {}
    for at, row in rows:
        cards.setdefault(at.date().isoformat(), (now, []))[1].append(row)
    monkeypatch.setitem(balldontlie_scores.CARDS, "nhl", cards)
    sports = T.score_rails((), now, held=[], quotes={})["sports"]
    finals = [d for d in sports if (d.get("card") or {}).get("state") == "final"]
    assert len(finals) == T.FINALS_PER_RAIL
    # The latest result first.
    assert finals[0]["title"] == f"{teams[0]} vs {teams[1]}"


# --- "Add a way to see who has viewed my story" ---------------------------

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as appmod  # noqa: E402


@pytest.fixture
def _no_pacing(monkeypatch):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)


def _listener(name: str, handle: str) -> TestClient:
    c = TestClient(appmod.app)
    r = c.post("/api/auth/signup", json={"email": f"{handle}@example.com",
                                         "password": "password12"})
    assert r.status_code == 200, r.text
    assert c.post("/api/me", json={"name": name, "handle": handle}).status_code == 200
    return c


def _uid(c: TestClient) -> str:
    return c.get("/api/auth/me").json()["user_id"]


def _friends(a: TestClient, b: TestClient) -> None:
    a.post("/api/friends/follow", json={"user_id": _uid(b)})
    b.post("/api/friends/follow", json={"user_id": _uid(a)})


def test_your_story_says_who_watched_it_and_nobody_else_can_ask(_no_pacing):
    ann, ben, cat = (_listener("Ann", "ann"), _listener("Ben", "ben"),
                     _listener("Cat", "cat"))
    _friends(ann, ben)
    eid = ann.post("/api/vibe", json={"query": "how crew 12 comes home",
                                      "minutes": 2}).json()["id"]
    nid = ann.post("/api/story/note", json={"text": "Big day."}).json()["id"]

    def viewers(kind, item):
        r = ann.get("/api/story/viewers", params={"kind": kind, "id": item})
        assert r.status_code == 200, r.text
        return r.json()

    assert viewers("vibe", eid) == {"viewers": [], "count": 0}
    # Ben watches both; twice counts once; Ann watching her own never counts.
    assert ben.post("/api/story/view", json={"kind": "vibe", "id": eid}).json()["counted"]
    assert not ben.post("/api/story/view", json={"kind": "vibe", "id": eid}).json()["counted"]
    assert ben.post("/api/story/view", json={"kind": "note", "id": nid}).json()["counted"]
    assert not ann.post("/api/story/view", json={"kind": "vibe", "id": eid}).json()["counted"]
    seen = viewers("vibe", eid)
    assert seen["count"] == 1 and seen["viewers"][0]["handle"] == "ben"
    assert "user_id" not in seen["viewers"][0]
    assert viewers("note", nid)["count"] == 1

    # Cat follows nobody: she cannot claim a view of a story she was not shown.
    assert cat.post("/api/story/view", json={"kind": "vibe", "id": eid}).status_code == 404
    assert cat.post("/api/story/view", json={"kind": "note", "id": nid}).status_code == 404
    # Only the poster may ask who watched.
    assert ben.get("/api/story/viewers", params={"kind": "vibe", "id": eid}).status_code == 404
    # A guest is never logged.
    assert TestClient(appmod.app).post(
        "/api/story/view", json={"kind": "vibe", "id": eid}).status_code == 401


def test_a_deleted_viewer_leaves_the_list():
    social = appmod.SOCIAL
    ann, ben = "u-ann-800", "u-ben-800"
    for who, handle in ((ann, "ann800"), (ben, "ben800")):
        social.set_person(who, name=handle.title(), handle=handle)
    note = social.add_note(ann, "hello")
    assert social.view_story(ben, "note", note["id"])
    assert [v["handle"] for v in social.story_viewers(ann, "note", note["id"])] == ["ben800"]
    social.forget(ben)
    assert social.story_viewers(ann, "note", note["id"]) == []
    assert social.remove_note(note["id"], ann)
    assert social.story_viewers(ann, "note", note["id"]) is None


def test_the_story_viewer_has_the_button_bottom_left_on_your_own_story():
    assert 'id="storyViews"' in HTML and 'onclick="openStoryViewers()"' in HTML
    draw = HTML.split("function drawStoryViews(", 1)[1].split("\n  }\n", 1)[0]
    assert "person.mine" in draw and "/api/story/view" in draw
    assert ".story-views{ align-self:flex-start;" in HTML


# --- "Take away the see more entirely ... all 8 episodes" ------------------

def test_every_rail_is_eight_and_none_ends_in_view_more():
    assert T.SECTION_SIZE == 8
    render = HTML.split("function renderMyFamFeed(", 1)[1].split("\n  }\n", 1)[0]
    assert "openSection(" not in render and "View<br>more" not in render
    assert ".feed-more{" not in HTML


def test_the_ios_story_viewer_counts_views_and_shows_who_watched():
    """§805: the iPhone draws the viewers button too, on the same API."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM"
    api = (root / "API.swift").read_text()
    stories = (root / "Views" / "Stories.swift").read_text()
    assert '"api/v1/story/view"' in api and '"api/v1/story/viewers"' in api
    assert "struct StoryWatcher" in api
    assert "if who.mine && viewRef != nil && signedIn { watchersButton }" in stories
    assert "struct StoryWatchersSheet" in stories
    assert "pullingDown || watchersOpen" in stories   # the list pauses the story
    tick = stories.split("private func tick()", 1)[1].split("progress = 0", 1)[0]
    assert "noteView()" in tick


def test_the_player_reads_who_watched_your_vibe_of_the_episode(_no_pacing):
    """§806: the player's "Seen by", by the episode playing - your own vibe only."""
    ann, ben = _listener("Ann", "ann3"), _listener("Ben", "ben3")
    _friends(ann, ben)
    ask = {"q": "how  crew 12 comes home", "minutes": 2}
    none = {"vibe": 0, "viewers": [], "count": 0}
    assert ann.get("/api/story/episode-viewers", params=ask).json() == none
    eid = ann.post("/api/vibe", json={"query": "how crew 12 comes home",
                                      "minutes": 2}).json()["id"]
    got = ann.get("/api/story/episode-viewers", params=ask).json()
    assert got == {"vibe": eid, "viewers": [], "count": 0}
    ben.post("/api/story/view", json={"kind": "vibe", "id": eid})
    got = ann.get("/api/story/episode-viewers", params=ask).json()
    assert got["count"] == 1 and got["viewers"][0]["handle"] == "ben3"
    assert "user_id" not in got["viewers"][0]
    # Ben has not vibed it: he is never shown who watched Ann's.
    assert ben.get("/api/story/episode-viewers", params=ask).json() == none
    # Another length is another episode; a guest gets the empty answer.
    assert ann.get("/api/story/episode-viewers",
                   params={**ask, "minutes": 3}).json() == none
    assert TestClient(appmod.app).get("/api/story/episode-viewers",
                                      params=ask).json() == none


def test_the_ios_player_shows_who_watched_your_vibe(_no_pacing):
    """§806: the iPhone player asks by the episode and draws "Seen by" under
    the friends' faces; the v1 path is the same handler."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM"
    api = (root / "API.swift").read_text()
    now = (root / "NowPlaying.swift").read_text()
    player = (root / "Views" / "PlayerView.swift").read_text()
    assert '"api/v1/story/episode-viewers"' in api
    assert "Task { await askWatchers(ep, mine) }" in now
    assert "storyWatchers = list.isEmpty ? nil : list" in now
    assert "PlayerWatchersPill(watchers: watchers) { openWatchers() }" in player
    assert "StoryWatchersSheet(watchers: now.storyWatchers ?? [])" in player
    ann = _listener("Ann", "ann4")
    r = ann.get("/api/v1/story/episode-viewers", params={"q": "x", "minutes": 2})
    assert r.status_code == 200 and r.json()["vibe"] == 0


def test_the_web_player_shows_who_watched_your_vibe():
    """§808: the web player's "Seen by" pill, under the friends' faces."""
    assert 'id="playerSeen"' in HTML and 'onclick="openPlayerSeen()"' in HTML
    assert HTML.index('id="playerFriends"') < HTML.index('id="playerSeen"')
    # Asked by the minutes the episode plays at (and is vibed under), set by
    # `speakText` before this line: a DailyFAM tile's are not the bubble's.
    call = "loadPlayerSeen(query, currentPlayMinutes || selectedLengthMinutes, t, myToken);"
    assert call in HTML
    play = HTML[:HTML.index(call)]
    assert play.rindex("speakText(query, t.caption") > play.rindex("function ")
    load = HTML.split("function loadPlayerSeen(", 1)[1].split("\n  }\n", 1)[0]
    assert "/api/story/episode-viewers" in load
    assert "t.private" in load and "t.attach" in load and "AUTH.authenticated" in load
    assert "token !== playerSpeechToken" in load
    # Nothing at all until somebody has watched; taking the vibe back hides it.
    draw = HTML.split("function drawPlayerSeen(", 1)[1].split("\n  }\n", 1)[0]
    assert "list && list.length ? list : null" in draw and "box.hidden = true" in draw
    assert "setEchoed(false); drawPlayerSeen(null);" in HTML
    # One viewers list for the story and the player.
    assert HTML.count("function showViewersSheet(") == 1
    assert "showViewersSheet(playerSeen)" in HTML
    assert ".p-friends[hidden] + .p-seen{" in HTML
