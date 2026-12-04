"""§771: "What Is FAM" wears its own picture, everywhere an episode's
picture is drawn (the owner's pick of five, "use it everywhere")."""
import asyncio
import dataclasses
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app as appmod
import cache as cache_mod
import feedback
import house_episodes
import sharing
import social
import thumbnails

EP = house_episodes.WHAT_IS_FAM
ROW = "house.what-is-fam"


@pytest.fixture
def site(tmp_path, monkeypatch):
    shares = sharing.ShareStore(str(tmp_path / "shares.db"))
    store = cache_mod.MemoryScriptCache()
    monkeypatch.setattr(appmod, "SHARES", shares)
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", store)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "settings", dataclasses.replace(
        appmod.settings, website_episodes="What Is FAM"))
    appmod._WEBSITE_MEMO.clear()
    assert asyncio.run(house_episodes.ensure(store))[EP.query] == "written"
    key = house_episodes.KEYS[EP.query]
    store.put_audio(key, "v", 24000, b"\0\0" * 2400, list(EP.sentences), [0.0])
    return shares, store


def test_the_picture_ships_and_is_the_players_shape():
    assert house_episodes.picture_row(EP) == ROW
    data, mime = house_episodes.picture_bytes(ROW)
    assert mime == "image/jpeg"
    with Image.open(io.BytesIO(data)) as im:
        assert im.size == (1200, 900)          # 4:3, as the player draws
    # Only a file an episode names is read, whatever is asked for.
    assert house_episodes.picture_bytes("house.../../config") is None
    assert house_episodes.picture_bytes("sports") is None
    # A made-up name is refused without being remembered (a public route).
    assert "house.../../config" not in house_episodes._PICTURES


def test_its_address_passes_everything_that_checks_a_picture():
    url = house_episodes.picture_for(EP.query)["url"]
    assert url.startswith(f"/api/thumb/{ROW}?v=")
    assert social.clean_thumb(url) == url              # a vibe may carry it
    assert feedback.thumb_path(url) == url             # so may a report
    assert url.startswith(sharing.PAGE_PICTURE_PREFIXES)
    assert thumbnails.row_of_url(url) == ROW


def test_by_title_or_question_at_the_house_length_only():
    assert house_episodes.picture_for("What Is FAM", 1.5)
    assert house_episodes.picture_for("what is fam?")
    # Another length is a researched episode of its own (§766).
    assert house_episodes.picture_for(EP.query, 3) is None
    assert house_episodes.picture_for("what is the nfl") is None
    # The other two have their own as well (§772), each a different file.
    urls = {house_episodes.picture_for(e.query, e.minutes)["url"]
            for e in house_episodes.EPISODES}
    assert len(urls) == 3
    for e in house_episodes.EPISODES:
        with Image.open(io.BytesIO(house_episodes.picture_bytes(
                house_episodes.picture_row(e))[0])) as im:
            assert im.size == (1200, 900), e.title


def test_the_route_serves_it_with_no_thumbnail_store(monkeypatch):
    monkeypatch.setattr(thumbnails, "_exists", lambda: False)
    got = TestClient(appmod.app).get(f"/api/thumb/{ROW}")
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert "immutable" in got.headers["cache-control"]
    assert TestClient(appmod.app).get("/api/thumb/house.nothing").status_code == 404


def test_the_player_the_website_and_the_link_all_draw_it(site, monkeypatch):
    client = TestClient(appmod.app)
    url = house_episodes.picture_for(EP.query)["url"]
    # The player: its own, placed, so it replaces whatever a tile showed.
    card = client.get("/api/episode/card", params={
        "q": EP.query, "title": EP.title, "minutes": 1.5,
        "shown": "/api/thumb/sports"}).json()
    assert card["thumb"] == url and card["placed"] and not card["fallback"]
    assert card["keeps"] is False
    # The homepage's phone and list.
    got = client.get("/api/waitlist/episodes").json()["episodes"]
    assert [e["title"] for e in got] == ["What Is FAM"]
    assert got[0]["picture"] == url
    # A shared link's drawn preview is made from the same bytes.
    row, data = appmod._preview_picture(
        {"query": EP.query, "title": EP.title, "minutes": 1.5})
    assert row == ROW and data == house_episodes.picture_bytes(ROW)[0]
    assert client.get(got[0]["preview"]).status_code == 200
    # A list row asked by its question alone (the catalogue, a profile).
    assert appmod._picture_url(EP.query, EP.title) == url


def test_a_missing_file_falls_back_to_the_categorys_picture(monkeypatch):
    monkeypatch.setattr(house_episodes, "PICTURE_DIR", house_episodes.PICTURE_DIR / "nowhere")
    monkeypatch.setattr(house_episodes, "_PICTURES", {})
    assert house_episodes.picture_for(EP.query) is None
