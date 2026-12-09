"""Team logos in the API (§820, TEAM_LOGOS.md step 3).

Every picture-bearing response carries `logos` beside its picture; the
files are served at `/api/logo/`, approved ones only, cached by version.
"""
from __future__ import annotations

import io

import pytest
from PIL import Image

import categories as C
import episode_logos as TL
import thumbnails as TH
import topics as T


@pytest.fixture(autouse=True)
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    TL._INDEX.update(at=0.0, names={}, nodes={})
    return t


@pytest.fixture
def client(monkeypatch):
    import app as appmod
    from fastapi.testclient import TestClient

    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    return TestClient(appmod.app)


def _approve(league, key, side=512):
    out = io.BytesIO()
    Image.new("RGBA", (side, side), (len(key) % 255, 40, 90, 255)).save(out, "PNG")
    held = TL.store()
    held.put_file(league, key, key, {"idTeam": "1", "strTeam": key},
                  f"https://r2.thesportsdb.com/{league}/{key}.png",
                  out.getvalue(), "image/png")
    held.decide(league, key, "approve")
    return TL.logo_for(league, key)["crc"]


def test_an_approved_logo_is_served_and_cached_for_an_hour(client):
    crc = _approve("nfl", "philadelphia eagles")
    url = TL.url_for("nfl", "philadelphia eagles", crc)
    assert url == f"/api/logo/nfl/philadelphia-eagles.png?v={crc}"
    r = client.get(url)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    # An hour, not a year: a takedown must reach a browser that has it (§822).
    assert r.headers["cache-control"] == "public, max-age=3600"
    assert Image.open(io.BytesIO(r.content)).size == (512, 512)
    small = client.get(url + "&size=small")
    assert Image.open(io.BytesIO(small.content)).size == (200, 200)
    assert Image.open(io.BytesIO(small.content)).mode == "RGBA"


def test_anything_not_approved_is_not_served(client):
    crc = _approve("nfl", "philadelphia eagles")
    url = TL.url_for("nfl", "philadelphia eagles", crc)
    # Another version, another league, a name no key can be.
    assert client.get(url.replace(crc, "00000000")).status_code == 404
    assert client.get("/api/logo/xfl/philadelphia-eagles.png").status_code == 404
    assert client.get("/api/logo/nfl/..%2Fsecrets.png").status_code == 404
    # A pending logo is not served.
    held = TL.store()
    held.put_file("nfl", "dallas cowboys", "Dallas Cowboys", {"idTeam": "2"},
                  "https://x/y.png", client.get(url).content, "image/png")
    assert client.get("/api/logo/nfl/dallas-cowboys.png").status_code == 404
    # A takedown is gone at once, cached or not.
    held.decide("nfl", "philadelphia eagles", "block")
    assert client.get(url).status_code == 404


def test_a_tile_carries_its_logos_and_none_is_an_empty_list():
    _approve("nfl", "philadelphia eagles")
    tile = T.Topic(id="t1", title="Eagles sign a kicker", subtitle="",
                   query="Philadelphia Eagles sign a new kicker",
                   tags=("sports",), icon="", category="nfl").as_dict()
    assert [(g["team"], g["league"]) for g in tile["logos"]] == [
        ("Philadelphia Eagles", "nfl")]
    assert tile["logos"][0]["url"].startswith("/api/logo/nfl/philadelphia-eagles.png?v=")
    other = T.Topic(id="t2", title="Rates hold", subtitle="",
                    query="Fed holds rates", tags=("money",), icon="").as_dict()
    assert other["logos"] == []


def test_a_game_card_wears_both_sides_once_its_screen_is_spread():
    _approve("nfl", "philadelphia eagles")
    _approve("nfl", "dallas cowboys")
    tiles = [{"query": "Cowboys game tonight", "title": "", "thumb": "",
              "league": "NFL", "logos": [],
              "card": {"home": "Dallas Cowboys", "away": "Philadelphia Eagles"}},
             {"query": "Philadelphia Eagles sign a new kicker", "title": "",
              "thumb": ""}]
    TH.spread(tiles)
    assert [g["team"] for g in tiles[0]["logos"]] == [
        "Philadelphia Eagles", "Dallas Cowboys"]
    # A row with no logos of its own is read from its words.
    assert [g["team"] for g in tiles[1]["logos"]] == ["Philadelphia Eagles"]


def test_the_players_card_carries_logos(client):
    _approve("nfl", "philadelphia eagles")
    r = client.get("/api/episode/card",
                   params={"q": "Philadelphia Eagles sign a new kicker",
                           "title": "The Eagles sign a kicker"})
    assert r.status_code == 200
    assert [g["team"] for g in r.json()["logos"]] == ["Philadelphia Eagles"]
    none = client.get("/api/episode/card", params={"q": "fed rate decision"})
    assert none.json()["logos"] == []


def test_a_logo_is_a_picture_anybody_shown_it_may_fetch():
    import app as appmod

    assert "/api/logo/" in appmod.PICTURE_PREFIXES
    assert "/api/logo/" in appmod.WAITLIST_OPEN_PREFIXES


def test_slugs_are_only_team_keys():
    assert TL.key_from_slug("philadelphia-eagles.png") == "philadelphia eagles"
    assert TL.key_from_slug("49ers.png") == "49ers"
    assert TL.key_from_slug("..png") == ""
    assert TL.key_from_slug("a--b.png") == ""
    assert TL.key_from_slug("Eagles.png") == ""
