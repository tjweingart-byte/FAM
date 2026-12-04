"""A shared playlist's link (PROBLEMS.md §741, the owner 12.2).

* Somebody the app is open to opens it live in the app.
* Anyone else - a guest, somebody on the waitlist, a link previewer - gets
  the playlist's own page: the edition the link was shared on, one episode
  whose audio is already kept, then "Hear more on FAM".
* The link previews with the playlist's name and picture.
* Adding somebody's playlist tells them in Messages - a badge, never a
  banner or a push - when they are friends.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import link_preview  # noqa: E402
import mixes as M  # noqa: E402
import sharing  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSWORD = "a-long-enough-password"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "MIXES", M.MixStore(str(tmp_path / "api.db")))


@pytest.fixture
def written(monkeypatch):
    """Which dated prompts are written ("title") and which kept ("audio")."""
    state = {"title": {}, "audio": set()}
    monkeypatch.setattr(appmod, "_today_title",
                        lambda prompt, minutes: state["title"].get(prompt, ""))
    monkeypatch.setattr(appmod, "_audio_is_kept",
                        lambda prompt, minutes: prompt in state["audio"])
    return state


def person(email: str, name: str = "", handle: str = "") -> TestClient:
    client = TestClient(appmod.app)
    res = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    if handle:
        client.post("/api/me", json={"name": name, "handle": handle})
    return client


def uid(client) -> str:
    return client.get("/api/auth/me").json()["user_id"]


def make_mix(client, name, entries, public=True):
    made = client.post("/api/mixes", json={"name": name, "topic_ids": entries,
                                            "public": public})
    assert made.status_code == 200, made.text
    return made.json()


def payload(html: str) -> dict:
    found = re.search(r"window\.FAM_PLAYLIST = (\{.*?\});</script>", html)
    assert found, "no payload on the page"
    return json.loads(found.group(1))


def edition(mix_id: str, day=None) -> list[dict]:
    mix = appmod.MIXES.get_public(mix_id)
    return appmod._mix_edition(mix, day or appmod.daily_edition.edition_day())


# --- who gets what ------------------------------------------------------------

def test_an_account_opens_the_playlist_live_in_the_app():
    bee = person("bee@fam.test", "Bee Owens", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    res = person("me@fam.test").get(f"/m/{gym['id']}?d=2026-01-01", follow_redirects=False)
    assert res.status_code == 302
    assert res.headers["location"] == f"/app?mix={gym['id']}"


def test_a_guest_gets_the_page_with_the_edition_and_its_written_episodes(written):
    bee = person("bee@fam.test", "Bee Owens", "bee")
    gym = make_mix(bee, "Gym", ["f:ai", "f:nfl"])
    first, second = edition(gym["id"])
    written["title"] = {first["query"]: "Why chips fell", second["query"]: "The Eagles collapse"}
    written["audio"] = {first["query"]}

    res = TestClient(appmod.app).get(f"/m/{gym['id']}", follow_redirects=False)
    assert res.status_code == 200
    assert "private" in res.headers["cache-control"]
    body = payload(res.text)
    assert body["name"] == "Gym"
    assert body["owner"] == {"name": "Bee Owens", "handle": "bee"}
    assert body["day"] == appmod.daily_edition.edition_day().isoformat()
    assert [e["title"] for e in body["episodes"]] == ["Why chips fell", "The Eagles collapse"]
    # §768: every written episode carries what playing it sends, kept
    # audio or not (it was the kept one alone).
    assert [e["kept"] for e in body["episodes"]] == [True, False]
    assert [e["written"] for e in body["episodes"]] == [True, True]
    assert body["episodes"][0]["query"] == first["query"]
    assert body["episodes"][1]["query"] == second["query"]
    # Nobody's id anywhere on the page.
    assert uid(bee) not in res.text
    assert "user_id" not in json.dumps(body)


def test_the_head_names_the_playlist_and_its_picture():
    bee = person("bee@fam.test", "Bee Owens", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    html = TestClient(appmod.app).get(f"/m/{gym['id']}",
                                      headers={"host": "fam.example.com"}).text
    assert '<meta property="og:type" content="music.playlist">' in html
    assert '<meta property="og:title" content="Gym">' in html
    assert "A daily FAM playlist by Bee Owens" in html
    day = appmod.daily_edition.edition_day().isoformat()
    assert f"/api/mixes/{gym['id']}/preview.jpg?d={day}" in html
    # Facebook's crawler is named the wide card, as an episode's is (§621).
    wide = TestClient(appmod.app).get(
        f"/m/{gym['id']}", headers={"host": "fam.example.com",
                                    "user-agent": "facebookexternalhit/1.1"}).text
    assert f"/api/mixes/{gym['id']}/wide.jpg?d={day}" in wide


def test_a_private_or_missing_playlist_is_a_page_saying_so():
    bee = person("bee@fam.test", "Bee", "bee")
    hidden = make_mix(bee, "Secret", ["f:ai"], public=False)
    for path in (f"/m/{hidden['id']}", "/m/nothing-here"):
        res = TestClient(appmod.app).get(path, follow_redirects=False)
        assert res.status_code == 404
        assert "Secret" not in res.text
        assert payload(res.text)["id"] == ""


def test_the_day_a_link_names_is_kept_only_while_an_episode_could_be():
    today = appmod.daily_edition.edition_day()
    assert appmod._mix_link_day(today.isoformat()) == today
    yesterday = today - timedelta(days=1)
    assert appmod._mix_link_day(yesterday.isoformat()) == yesterday
    assert appmod._mix_link_day((today + timedelta(days=1)).isoformat()) == today
    assert appmod._mix_link_day((today - timedelta(days=40)).isoformat()) == today
    assert appmod._mix_link_day("not a date") == today
    assert appmod._mix_link_day("") == today


def test_an_older_day_rebuilds_that_days_words():
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    today = appmod.daily_edition.edition_day()
    yesterday = today - timedelta(days=1)
    mix = appmod.MIXES.get_public(gym["id"])
    assert appmod._mix_edition(mix, yesterday)[0]["query"] == M.prompt_for(mix.items[0], yesterday)
    assert appmod._mix_edition(mix, yesterday)[0]["query"] != appmod._mix_edition(mix, today)[0]["query"]


def test_sharing_stamps_the_edition_on_the_link(monkeypatch):
    monkeypatch.setenv("FAM_ADMIN_ACCOUNTS", "bee@fam.test")
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    url = bee.post(f"/api/mixes/{gym['id']}/share",
                   headers={"host": "fam.example.com"}).json()["url"]
    assert url == (f"http://fam.example.com/m/{gym['id']}"
                   f"?d={appmod.daily_edition.edition_day().isoformat()}")


# --- the waitlist gate ------------------------------------------------------------

def _request(path: str, query: str = "", method: str = "GET") -> Request:
    return Request({"type": "http", "method": method, "path": path,
                    "query_string": query.encode(), "headers": []})


def _audio_query(q: str, mix_id: str, day: str, **extra) -> str:
    from urllib.parse import urlencode

    params = {"q": q, "minutes": str(appmod.daily_edition.minutes()),
              "cached_only": "true", "playlist": mix_id, "day": day, "surface": "share"}
    params.update(extra)
    return urlencode(params)


def test_only_a_written_episode_of_that_edition_passes_the_gate(written):
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai", "f:nfl", "f:stocks"])
    first, second, third = edition(gym["id"])
    written["title"] = {first["query"]: "One", second["query"]: "Two"}
    written["audio"] = {first["query"]}
    day = appmod.daily_edition.edition_day().isoformat()
    ok = appmod._shared_mix_request
    assert ok(_request("/api/audio", _audio_query(first["query"], gym["id"], day)))
    # §768, the owner 12.4: written but not yet voiced plays too, as a
    # shared episode does (until then it was refused: it wakes the voice).
    assert ok(_request("/api/audio", _audio_query(second["query"], gym["id"], day)))
    # Not written: the page can never have a script written for it.
    assert not ok(_request("/api/audio", _audio_query(third["query"], gym["id"], day)))
    # Anything else typed into the same URL.
    assert not ok(_request("/api/audio", _audio_query("something else", gym["id"], day)))
    assert not ok(_request("/api/audio", _audio_query(first["query"], gym["id"], day,
                                                      cached_only="false")))
    assert not ok(_request("/api/audio", _audio_query(first["query"], gym["id"], day,
                                                      voice="v2")))
    assert not ok(_request("/api/audio", _audio_query(first["query"], gym["id"], day,
                                                      minutes="5")))
    # The length is a number: the page sends what JSON gave it.
    assert ok(_request("/api/audio", _audio_query(
        first["query"], gym["id"], day, minutes=f"{appmod.daily_edition.minutes():.2f}")))
    for odd in ("nan", "", "1.5x"):
        assert not ok(_request("/api/audio", _audio_query(first["query"], gym["id"], day,
                                                          minutes=odd)))
    assert not ok(_request("/api/audio", _audio_query(first["query"], "nope", day)))
    # The pictures previewers fetch, and nothing else under /api/mixes/.
    assert ok(_request(f"/api/mixes/{gym['id']}/preview.jpg"))
    assert ok(_request(f"/api/mixes/{gym['id']}/wide.jpg"))
    assert ok(_request(f"/api/mixes/{gym['id']}/story.jpg"))
    assert ok(_request(f"/api/mixes/{gym['id']}/sticker.png"))
    assert not ok(_request(f"/api/mixes/{gym['id']}/card"))
    assert not ok(_request("/api/mixes"))


def test_a_private_playlists_episode_never_passes(written):
    bee = person("bee@fam.test", "Bee", "bee")
    secret = make_mix(bee, "Secret", ["f:ai"], public=False)
    mix = appmod.MIXES.get(uid(bee), secret["id"])
    prompt = appmod._mix_edition(mix, appmod.daily_edition.edition_day())[0]["query"]
    written["title"] = {prompt: "One"}
    written["audio"] = {prompt}
    day = appmod.daily_edition.edition_day().isoformat()
    assert not appmod._shared_mix_request(_request("/api/audio",
                                                   _audio_query(prompt, secret["id"], day)))


def test_the_waitlist_no_longer_closes_playlist_links():
    assert not any(p.startswith("/m") for p in appmod.WAITLIST_CLOSED_PAGE_PREFIXES)


# --- the preview picture ------------------------------------------------------------

def _jpeg(colour) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (300, 200), colour).save(out, format="JPEG")
    return out.getvalue()


def test_four_pictures_make_a_grid_and_fewer_the_first_alone():
    from PIL import Image

    four = Image.open(io.BytesIO(link_preview.mosaic(
        [_jpeg((200, 0, 0)), _jpeg((0, 200, 0)), _jpeg((0, 0, 200)), _jpeg((200, 200, 0))])))
    assert four.size == (link_preview.SIZE, link_preview.SIZE)
    corner = four.getpixel((10, 10))
    other = four.getpixel((link_preview.SIZE - 10, link_preview.SIZE - 10))
    assert corner[0] > 150 and corner[1] < 60
    assert other[0] > 150 and other[1] > 150
    one = Image.open(io.BytesIO(link_preview.mosaic([_jpeg((0, 200, 0)), b"not a picture"])))
    assert one.getpixel((600, 600))[1] > 150
    assert link_preview.mosaic([]) is None


def test_a_playlist_preview_is_drawn_with_its_label():
    assert link_preview.draw(None, "Gym", 1.5, link_preview.PLAYLIST_LABEL)[:2] == b"\xff\xd8"
    assert link_preview.wide(None, "Gym", 1.5, link_preview.PLAYLIST_LABEL)[:2] == b"\xff\xd8"


def test_a_playlists_preview_is_served_to_anyone_and_never_for_a_private_one():
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    hidden = make_mix(bee, "Secret", ["f:ai"], public=False)
    guest = TestClient(appmod.app)
    for name in ("preview.jpg", "wide.jpg"):
        res = guest.get(f"/api/mixes/{gym['id']}/{name}")
        assert res.status_code == 200 and res.headers["content-type"] == "image/jpeg"
        assert guest.get(f"/api/mixes/{hidden['id']}/{name}").status_code == 404


def test_the_picture_is_never_a_borrowed_one(monkeypatch, written):
    """§621: only the episodes' own pictures; `_preview_picture` already
    refuses a borrowed one, and the grid is drawn only from it."""
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    (only,) = edition(gym["id"])
    written["title"] = {only["query"]: "One"}
    asked = []
    monkeypatch.setattr(appmod, "_preview_picture",
                        lambda record: asked.append(record) or ("", None))
    mix = appmod.MIXES.get_public(gym["id"])
    assert appmod._mix_link_picture(mix, appmod.daily_edition.edition_day()) is None
    assert asked and asked[0]["query"] == only["query"]


# --- "added your playlist" in Messages ------------------------------------------------

def friends(a, b):
    a.post("/api/friends/follow", json={"user_id": uid(b)})
    b.post("/api/friends/follow", json={"user_id": uid(a)})


def test_a_friend_adding_your_playlist_is_a_badge_in_messages_once():
    bee = person("bee@fam.test", "Bee", "bee")
    me = person("me@fam.test", "Maya Lin", "maya")
    friends(bee, me)
    gym = make_mix(bee, "Gym", ["f:ai"])
    head = bee.get("/api/notifications?bootstrap=1").json()["head"]
    before = bee.get("/api/messages").json()["unread"]

    assert me.post(f"/api/mixes/{gym['id']}/add").status_code == 200
    inbox = bee.get("/api/messages").json()
    assert inbox["unread"] == before + 1
    last = inbox["threads"][0]["last"]
    assert last["kind"] == "system" and last["text"] == "added your playlist “Gym”"
    # A badge, never a banner.
    assert bee.get(f"/api/notifications?since={head}").json()["messages"] == []

    # Taken out and added again: said once.
    me.delete(f"/api/mixes/{gym['id']}/add")
    me.post(f"/api/mixes/{gym['id']}/add")
    thread = bee.get(f"/api/messages/thread?with={uid(me)}").json()
    rows = thread.get("messages", thread)
    assert sum(1 for m in rows if m.get("kind") == "system") == 1
    # Drawn under who did it, on iOS as on the web.
    (line,) = [m for m in rows if m.get("kind") == "system"]
    assert line["from"]["name"] == "Maya Lin"


def test_a_stranger_adding_it_says_so_too_but_cannot_be_replied_to():
    """The owner: "It can be shared to non friends". The line is FAM's
    notice; messaging a stranger is still refused."""
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    stranger = person("s@fam.test", "Sam Park", "sam")
    assert stranger.post(f"/api/mixes/{gym['id']}/add").status_code == 200
    inbox = bee.get("/api/messages").json()
    assert inbox["unread"] == 1
    assert inbox["threads"][0]["last"]["text"] == "added your playlist “Gym”"
    reply = bee.post("/api/messages", json={"to": uid(stranger), "text": "thanks!"})
    assert reply.status_code == 403


def test_no_notice_from_private_mode_or_somebody_blocked():
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    quiet = person("q@fam.test", "Quinn", "quinn")
    quiet.post("/api/preferences", json={"private_mode": True})
    quiet.post(f"/api/mixes/{gym['id']}/add")
    assert bee.get("/api/messages").json()["unread"] == 0

    blocked = person("b@fam.test", "Blake", "blake")
    appmod.MODERATION.block(uid(bee), uid(blocked))
    blocked.post(f"/api/mixes/{gym['id']}/add")
    assert bee.get("/api/messages").json()["unread"] == 0


# --- the pages ------------------------------------------------------------------

def _read(*parts) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_the_page_plays_every_written_episode_and_never_writes_one():
    page = _read("static", "playlist.html")
    assert sharing.HEAD_MARKER in page and sharing.DATA_MARKER in page
    # A replay, so the server never writes for this page.
    assert "cachedOnly: true, playlist: pl.id, day: pl.day" in page
    # §768: no one-episode limit, nothing remembered to enforce one, and
    # the playlist plays through to its next written episode.
    assert "Hear more on FAM" not in page
    assert "You've heard your episode" not in page
    assert "localStorage" not in page
    assert "nextAfter(i)" in page and "ep.written && ep.query" in page
    # The door stays, the owner's two lines (§758).
    assert "Want to hear more?" in page and "Create your own playlist on FAM" in page
    # Both transport gestures ([transport]).
    assert 'id="bar"' in page and 'id="back"' in page and 'id="fwd"' in page
    assert '"&playlist=" + encodeURIComponent(listener.playlist)' in _read("static", "fam-audio.js")


def test_the_app_says_who_shared_it_and_offers_share_or_invite():
    html = _read("static", "index.html")
    assert "' shared this playlist</div>'" in html
    assert "openPublicMix(m, true);" in html
    assert "function drawShareMixHead(m)" in html
    assert "<b>Invite to edit</b>They add topics to yours" in html
    assert "function shareMixInvite()" in html


def test_the_inbox_names_who_added_it_on_the_web_and_the_iphone():
    """"Maya added your playlist “Gym”" in the Messages list, not the bare
    line: the web's `firstName(t)` and iOS's `socialFirstName` of the
    thread's person."""
    html = _read("static", "index.html")
    assert 'escapeHtml((last.mine ? "You" : firstName(t)) + " " + (last.text || ""))' in html
    swift = _read("ios", "FAM", "FAM", "Views", "MessagesView.swift")
    one_to_one = swift.split('if kind == "system" && group {', 1)[1]
    assert 'if kind == "system" {' in one_to_one
    assert 'socialFirstName(t.name ?? "", handle: t.handle ?? "")' in one_to_one


# --- §768: the story is the link's own card ----------------------------------

def test_an_admin_share_names_the_playlists_story_pictures(monkeypatch):
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    monkeypatch.setattr(appmod, "_allowed_admin", lambda listener: True)
    got = bee.post(f"/api/mixes/{gym['id']}/share").json()
    assert got["external"] is True
    assert f"/api/mixes/{gym['id']}/story.jpg?d=" in got["story_image"]
    assert f"/api/mixes/{gym['id']}/sticker.png?d=" in got["story_sticker"]
    # A client from before them still has the old card.
    assert got["card"].endswith(f"/api/mixes/{gym['id']}/card")


def test_the_story_is_the_link_card_on_nine_by_sixteen():
    import io

    from PIL import Image

    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    guest = TestClient(appmod.app)
    story = guest.get(f"/api/mixes/{gym['id']}/story.jpg")
    assert story.status_code == 200 and story.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(story.content)).size == (1080, 1920)
    sticker = guest.get(f"/api/mixes/{gym['id']}/sticker.png")
    assert sticker.status_code == 200 and sticker.headers["content-type"] == "image/png"
    card = Image.open(io.BytesIO(sticker.content))
    # The wide link card over the title strip: wider than tall, where an
    # episode's sticker is its square over the strip.
    assert card.size[0] == 900 and card.size[0] > card.size[1]
    assert card.mode == "RGBA" and card.getpixel((0, 0))[3] == 0
    assert guest.get("/api/mixes/nope/story.jpg").status_code == 404


def test_a_playlist_card_is_the_wide_card_and_an_episodes_stays_square():
    import io

    import link_preview
    from PIL import Image

    episode = Image.open(io.BytesIO(link_preview.card(None, "A title", 1.5, "fam.test")))
    playlist = Image.open(io.BytesIO(link_preview.card(
        None, "Gym", 1.5, "fam.test", link_preview.PLAYLIST_LABEL)))
    assert episode.size[1] > episode.size[0] > playlist.size[1]
    # The owner, 12.4: a playlist's strip is dark, as Messages drew it; an
    # episode's stays light.
    assert playlist.getpixel((450, playlist.size[1] - 8))[:3] == link_preview.DARK_STRIP
    assert episode.getpixel((450, episode.size[1] - 8))[:3] == link_preview.STRIP


def test_a_guest_hears_a_written_episode_nobody_has_voiced_and_nothing_is_written(
        monkeypatch, tmp_path):
    """§768, end to end behind the waitlist: the real gate, the real audio
    endpoint and the real cache. A written script with no kept audio plays
    for somebody with no account; an unwritten item is refused."""
    import cache as cache_mod

    monkeypatch.setattr(appmod, "DEMO_MODE", False)
    import dataclasses

    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, waitlist=True))
    monkeypatch.setattr(appmod, "SCRIPT_CACHE",
                        cache_mod.SqliteScriptCache(str(tmp_path / "scripts.db")))
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai", "f:nfl"])
    first, second = edition(gym["id"])
    minutes = appmod.daily_edition.minutes()
    key = appmod._episode_key(appmod._validated_plan(first["query"], minutes))
    appmod.SCRIPT_CACHE.put(key, ["Chips fell on Tuesday.", "Here is why."], 600,
                            first["query"], minutes=minutes, title="Why chips fell")
    assert not appmod._audio_is_kept(first["query"], minutes)
    day = appmod.daily_edition.edition_day().isoformat()
    guest = TestClient(appmod.app)
    page = payload(guest.get(f"/m/{gym['id']}").text)
    assert [e["written"] for e in page["episodes"]] == [True, False]
    heard = guest.get("/api/audio?fmt=pcm&" + _audio_query(first["query"], gym["id"], day))
    assert heard.status_code == 200 and len(heard.content) > 1000
    refused = guest.get("/api/audio?fmt=pcm&" + _audio_query(second["query"], gym["id"], day))
    assert refused.status_code == 403
    # The app itself stays closed to the same visitor.
    assert guest.get("/api/audio?fmt=pcm&q=anything&minutes=1.5").status_code == 403
