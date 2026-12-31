"""The owner's screen reorganization, phase 1 (PROBLEMS.md §998).

dailyFAM leads with the listener's own four playlists under the friends'
faces; Pick up, What you missed, Most played and the friends' rail are off
it; and an episode left part way carries on from yourFAM's Recently listened.
"""

import os
import pathlib
import re
import time

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("FAKE_TTS", "1")

import app as appmod  # noqa: E402
import mixes as mixes_mod  # noqa: E402
import saved as saved_mod  # noqa: E402
import topics as topics_mod  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
IOS = ROOT / "ios" / "FAM" / "FAM"
DAY = 86400.0
NOW = 1_800_000_000.0


def _fn(name):
    return INDEX.split(f"function {name}(", 1)[1].split("\n  }\n", 1)[0]


def _swift(name):
    return next(IOS.rglob(name)).read_text(encoding="utf-8")


@pytest.fixture
def store(tmp_path):
    return mixes_mod.MixStore(str(tmp_path / "mixes.db"))


def _made(store, name, at, user="u"):
    mix = store.create(user, name, ["f:nfl"])
    store._conn().execute("UPDATE mixes SET created_at = ? WHERE id = ?", (at, mix.id))
    return store.get(user, mix.id)


def _names(store, user="u", now=NOW, joint=()):
    shown = store.list_for_user(user)
    by_id = {m.id: m.name for m in shown}
    return [by_id[i] for i in store.top_for_user(user, shown, joint, now=now)]


# ---- which four, and in what order ----

def test_most_played_first(store):
    a, b, c = (_made(store, n, NOW - 50 * DAY) for n in "abc")
    for day in (2, 1, 0):
        store.count_play("u", b.id, NOW - day * DAY)
    store.count_play("u", c.id, NOW - DAY)
    assert _names(store) == ["b", "c", "a"]


def test_a_tie_goes_to_the_one_played_latest(store):
    a, b = _made(store, "a", NOW - 9 * DAY), _made(store, "b", NOW - 2 * DAY)
    store.count_play("u", b.id, NOW - 5 * DAY)
    store.count_play("u", a.id, NOW - DAY)
    assert _names(store) == ["a", "b"]


def test_with_no_plays_the_newest_made_lead(store):
    for i, name in enumerate(["oldest", "older", "newer", "newest"]):
        _made(store, name, NOW - (10 - i) * DAY)
    assert _names(store) == ["newest", "newer", "older", "oldest"]


def test_unplayed_places_are_filled_by_the_newest_made(store):
    """The owner: "use how recently they made it as the backup weight if 4
    haven't been played"."""
    made = {n: _made(store, n, NOW - at * DAY)
            for n, at in (("old", 40), ("two", 2), ("one", 1), ("three", 3), ("four", 4))}
    store.count_play("u", made["old"].id, NOW - 20 * DAY)
    assert _names(store) == ["old", "one", "two", "three"]


def test_a_play_older_than_thirty_days_no_longer_counts(store):
    a, b = _made(store, "a", NOW - 60 * DAY), _made(store, "b", NOW - 50 * DAY)
    for day in range(35, 30, -1):
        store.count_play("u", a.id, NOW - day * DAY)
    assert _names(store) == ["b", "a"]


def test_fewer_than_four_are_all_there_and_none_is_none(store):
    assert _names(store) == []
    _made(store, "only", NOW - DAY)
    assert _names(store) == ["only"]


def test_a_playlist_heard_through_is_one_play(store):
    """The apps say so at every episode of it."""
    a, b = _made(store, "a", NOW - 9 * DAY), _made(store, "b", NOW - 9 * DAY)
    for minute in range(0, 21, 3):
        store.count_play("u", a.id, NOW - 3600 + minute * 60)
    for day in (2, 1):
        store.count_play("u", b.id, NOW - day * DAY)
    plays = store.plays_for("u", NOW)
    assert plays[a.id][0] == 1 and plays[b.id][0] == 2
    assert _names(store) == ["b", "a"]


def test_plays_are_the_listeners_own(store):
    a, b = _made(store, "a", NOW - 9 * DAY), _made(store, "b", NOW - 2 * DAY)
    store.count_play("someone else", a.id, NOW - DAY)
    assert _names(store) == ["b", "a"]


def test_a_play_from_before_plays_were_counted_is_one(store):
    a = _made(store, "a", NOW - 9 * DAY)
    _made(store, "b", NOW - DAY)
    store._conn().execute("UPDATE mixes SET played_at = ? WHERE id = ?", (NOW - 3 * DAY, a.id))
    assert _names(store) == ["a", "b"]
    # A joint one's stamp is anybody's in it, so it says nothing of theirs.
    assert _names(store, joint=[a.id]) == ["b", "a"]


def test_plays_go_with_the_playlist_and_with_the_account(store):
    a, b = _made(store, "a", NOW), _made(store, "b", NOW)
    for mix in (a, b):
        store.count_play("u", mix.id, NOW)
        store.count_play("friend", mix.id, NOW)
    store.delete("u", a.id)
    assert set(store.plays_for("friend", NOW)) == {b.id}
    store.forget("u")
    assert store._conn().execute("SELECT COUNT(*) FROM mix_plays").fetchone()[0] == 0


# ---- the server's answers ----

@pytest.fixture
def client():
    with TestClient(appmod.app) as c:
        yield c


def _signed_in(client, email):
    r = client.post("/api/auth/signup", json={"email": email, "password": "Password-1"})
    assert r.status_code == 200, r.text
    return client.get("/api/auth/me").json()["user_id"]


def test_the_playlists_answer_marks_the_four(client):
    _signed_in(client, "reorg-mixes@b.com")
    ids = [client.post("/api/mixes", json={"name": f"Mix {i}", "topic_ids": ["f:nfl"]}).json()["id"]
           for i in range(5)]
    client.post(f"/api/mixes/{ids[0]}/open", json={"played": True})
    page = client.get("/api/mixes?joint=1").json()["mixes"]
    top = {m["id"]: m["top"] for m in page}
    assert top[ids[0]] == 1
    assert sorted(top.values()) == [0, 1, 2, 3, 4]
    # Looked at is not played.
    client.post(f"/api/mixes/{ids[1]}/open", json={"played": False})
    again = {m["id"]: m["top"] for m in client.get("/api/mixes?joint=1").json()["mixes"]}
    assert again == top


def test_a_client_is_sent_the_rails_it_draws_and_an_old_one_all(client):
    _signed_in(client, "reorg-rails@b.com")
    keys = lambda path: [s["key"] for s in client.get(path).json()["sections"]]
    assert keys("/api/myfam") == [k for k, _ in topics_mod.SECTIONS]
    assert keys("/api/myfam?rails=from_history,world_trending") == ["from_history", "world_trending"]
    # A word the server does not know never empties the page.
    assert keys("/api/myfam?rails=nonsense") == [k for k, _ in topics_mod.SECTIONS]


def test_a_rail_nobody_sees_chooses_no_tiles():
    """It fills before Made for you, so dropped afterwards it would take
    tiles off the page altogether."""
    assert topics_mod.rails_wanted(["from_history"]) == {"from_history"}
    assert topics_mod.rails_wanted([]) == {k for k, _ in topics_mod.SECTIONS}
    src = (ROOT / "topics.py").read_text(encoding="utf-8")
    loop = src.split("for key in FILL_ORDER:", 1)[1][:600]
    assert "if key not in wanted and key not in UNSHELVED:" in loop


# ---- unfinished episodes, from the history ----

def _saved(tmp_path):
    return saved_mod.SavedStore(str(tmp_path / "saved.db"))


def test_the_history_says_where_an_episode_was_left(tmp_path):
    store = _saved(tmp_path)
    now = time.time()
    store.note_listen("u", "half", 3, "myfam", title="Half", at=now, episode="k@1")
    store.note_listen("u", "whole", 3, "myfam", title="Whole", at=now, episode="k@2")
    store.note_progress("u", "half", 3, 70, duration=100, episode="k@1")
    store.note_progress("u", "whole", 3, 99, duration=100, episode="k@2")
    rows = {r["query"]: r for r in store.history("u")}
    assert (rows["half"]["seconds"], rows["half"]["duration"]) == (70.0, 100.0)
    assert rows["whole"]["seconds"] == 0.0


def test_a_place_in_another_episode_is_not_a_place_in_this_one(tmp_path):
    store = _saved(tmp_path)
    store.note_listen("u", "q", 3, "myfam", at=time.time(), episode="k@yesterday")
    store.note_progress("u", "q", 3, 60, episode="k@today")
    assert store.history("u")[0]["seconds"] == 0.0


# ---- the page, on both clients ----

def test_the_page_is_faces_then_playlists_then_the_rails():
    screen = INDEX.split('id="screen-myfam"', 1)[1].split("</section>", 1)[0]
    at = [screen.index(f'id="{i}"') for i in ("dailyFriendSearchBtn", "myfamCircle", "homeMixes", "myfamFeed")]
    assert at == sorted(at)
    assert 'var HOME_RAILS = ["from_history", "world_trending"];' in INDEX
    assert "HOME_RAILS.indexOf(sec.key) !== -1" in _fn("renderMyFamFeed")
    daily = _swift("DailyView.swift")
    body = daily.split("LazyVStack(alignment: .leading, spacing: 0)", 1)[1][:2000]
    at = [body.index(x) for x in ("FacesRow()", "HomePlaylists()", "feed\n")]
    assert at == sorted(at)
    assert 'static let home = ["from_history", "world_trending"]' in _swift("API.swift")
    assert _swift("AppModel.swift").count("Self.homeRails(") == 3


def test_what_was_taken_off_is_gone_from_both():
    for gone in ("goDeeperBlock", "loadGoDeeper", "playGoDeeper", "gd-card"):
        assert gone not in INDEX, gone
    swift = "".join(p.read_text(encoding="utf-8") for p in IOS.rglob("*.swift"))
    for gone in ("PickUpBlock", "PickUpPage", "api/v1/godeeper", "Find new friends"):
        assert gone not in swift, gone
    # The server still answers an installed app that draws it.
    assert '"/api/godeeper"' in (ROOT / "app.py").read_text(encoding="utf-8")


def test_a_tile_opens_its_playlist_and_never_plays_it():
    tile = _fn("homeMixTileHTML")
    assert "openMix(" in tile and "play" not in tile.lower().replace("playlist", "")
    assert "coverOf(m)" in tile and "escapeHtml(m.name)" in tile
    home = _swift("DailyView.swift").split("struct HomePlaylists", 1)[1].split("// MARK: - View more", 1)[0]
    assert "model.openHomeMix(mix.id)" in home and "playMix" not in home
    assert ".lineLimit(2)" in home


def test_every_word_says_playlist():
    drawn = _fn("paintHomeMixes") + _fn("homePlaylistTiles") + _fn("homeMixTileHTML") + _fn("makeHomeMix")
    home = _swift("DailyView.swift").split("struct HomePlaylists", 1)[1].split("// MARK: - View more", 1)[0]
    # The web's heading went with §1037; its words are the grid's own label.
    for words in ("Your playlists", "See all playlists", "Create your first playlist"):
        assert words in drawn and words in home, words
    for text in re.findall(r">([^<>']*[a-z][^<>']*)<", drawn) + re.findall(r'(?:Text|create)\("([^"]+)"\)', home):
        assert not re.search(r"\bmix(es)?\b", text, re.I), text
    assert "openPlayFAM()" in drawn and "model.openPlaylists()" in home


def test_no_create_playlist_beside_the_playlists():
    """§1021: the owner took the tile off dailyFAM. Only somebody with no
    playlist at all is offered one there."""
    home = _swift("DailyView.swift").split("struct HomePlaylists", 1)[1].split("// MARK: - View more", 1)[0]
    assert "Create playlist" not in _fn("paintHomeMixes") and "Create playlist" not in home
    assert "if top.count > 2 { row(top, from: 2) }" in home


def test_the_chip_is_never_kept_and_never_passed_on():
    """§1037: All on every open, and for whoever signs in next."""
    assert 'var homeGridShows = "all";' in INDEX
    reset = INDEX.split("// Nor their list in Explore, or which one they had picked", 1)[0][-200:]
    assert 'homeGridShows = "all";' in reset
    assert "homeGridShows" not in "".join(re.findall(r"localStorage[^\n]*", INDEX))


def test_the_search_bar_on_dailyfam_is_a_door():
    """§1039: search works in one place, so nothing is typed here, and the
    words are searchFAM's own rather than a copy that could drift."""
    bar = INDEX.split('id="homeSearch"', 1)[1].split('id="myfamFeed"', 1)[0]
    assert "<input" not in bar and "<textarea" not in bar and "FAMiliarize" not in bar
    assert INDEX.index('id="homeMixes"') < INDEX.index('id="homeSearch"') < INDEX.index('id="myfamFeed"')
    opens = _fn("openHomeSearch")
    # In the tap itself: a phone raises no keyboard for a later focus.
    assert opens.index('setTab("home")') < opens.index(".focus(") and "setTimeout" not in opens
    # The mic goes the way the wake word does.
    heard = _fn("openHomeVoice")
    assert heard.index("Motion.still()") < heard.index('setTab("home")') < heard.index("openVoiceSearch()")
    assert 'getElementById("homeSearchMic").hidden = !speechRecognitionCtor()' in _fn("paintVoiceMic")


def test_recently_listened_is_on_yourfam():
    assert "Recently listened" in _fn("renderProfile")
    assert 'onclick="openHistory()"' in _fn("renderProfile")
    you = _swift("YouView.swift")
    assert 'Text("Recently listened")' in you and "youPath.append(.history)" in you
    shelves = _swift("Shelves.swift")
    assert '" LEFT"' in shelves and '" LEFT</b>"' in _fn("renderHistory")
