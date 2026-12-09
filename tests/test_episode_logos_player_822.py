"""Team logos on the player, the share cards and the picker (§822,
TEAM_LOGOS.md step 4).

The player and the mini player draw the logos `/api/episode/card` names;
every drawn share picture carries the same logos, composited by Pillow,
never painted; the follow screen's teams wear theirs, the name under the
logo in a league's grid.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import categories as C
import link_preview as LP
import sharing
import episode_logos as TL
import topics as T

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()

#: A pure colour no picture or card here otherwise uses.
RED = (230, 20, 30)


@pytest.fixture(autouse=True)
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    TL._INDEX.update(at=0.0, names={}, nodes={})
    return t


def _png(colour=RED, side=512) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (side, side), colour + (255,)).save(out, "PNG")
    return out.getvalue()


def _approve(league, key, colour=RED):
    held = TL.store()
    held.put_file(league, key, key, {"idTeam": "1", "strTeam": key},
                  f"https://r2.thesportsdb.com/{league}/{key}.png",
                  _png(colour), "image/png")
    held.decide(league, key, "approve")
    return TL.logo_for(league, key)["crc"]


def _red_near(im, box) -> int:
    """How many pixels inside `box` are the logo's red."""
    crop = im.convert("RGB").crop(box)
    pixels = getattr(crop, "get_flattened_data", crop.getdata)()
    return sum(1 for p in pixels if p[0] > 190 and p[1] < 80 and p[2] < 80)


def _picture() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 600), (40, 90, 140)).save(out, "JPEG")
    return out.getvalue()


# --- the share cards --------------------------------------------------------

def test_the_square_preview_wears_the_logos_bottom_left():
    plain = Image.open(io.BytesIO(LP.draw(_picture(), "Eagles at Cowboys", 1.5)))
    worn = Image.open(io.BytesIO(LP.draw(_picture(), "Eagles at Cowboys", 1.5,
                                         logos=[_png(), _png()])))
    corner = (0, LP.SIZE - 300, 420, LP.SIZE)
    assert _red_near(plain, corner) == 0
    assert _red_near(worn, corner) > 2000
    # The badge and the play button are where they were.
    assert _red_near(worn, (0, 0, 300, 200)) == 0
    assert _red_near(worn, (LP.SIZE - 300, LP.SIZE - 300, LP.SIZE, LP.SIZE)) == 0


def test_a_cover_with_no_picture_wears_them_top_right():
    worn = Image.open(io.BytesIO(LP.draw(None, "Eagles at Cowboys", 1.5,
                                         logos=[_png()])))
    assert _red_near(worn, (LP.SIZE - 400, 0, LP.SIZE, 320)) > 1000
    assert _red_near(worn, (0, LP.SIZE - 300, 420, LP.SIZE)) == 0


def test_every_drawing_carries_them():
    logos = [_png()]
    wide = Image.open(io.BytesIO(LP.wide(_picture(), "Eagles win", 1.5, logos=logos)))
    assert _red_near(wide, (0, LP.WIDE[1] - 200, 260, LP.WIDE[1])) > 500
    wide_cover = Image.open(io.BytesIO(LP.wide(None, "Eagles win", 1.5, logos=logos)))
    assert _red_near(wide_cover, (LP.WIDE[0] - 260, 0, LP.WIDE[0], 200)) > 500
    post = Image.open(io.BytesIO(LP.post(_picture(), "Eagles win", "A hook.", 1.5,
                                         logos=logos)))
    assert _red_near(post, (0, LP.POST_PICTURE - 260, 300, LP.POST_PICTURE)) > 1000
    sticker = Image.open(io.BytesIO(LP.card(_picture(), "Eagles win", 1.5, logos=logos)))
    assert _red_near(sticker, (0, 0, sticker.size[0], sticker.size[0])) > 500
    story = Image.open(io.BytesIO(LP.story(_picture(), "Eagles win", 1.5, logos=logos)))
    assert _red_near(story, (0, 0) + story.size) > 500


def test_a_crest_is_drawn_whole_never_cropped():
    """A wide crest is scaled to fit inside its disc: its two far ends are
    both on the picture."""
    out = io.BytesIO()
    crest = Image.new("RGBA", (600, 150), (0, 0, 0, 0))
    crest.paste((230, 20, 30, 255), (0, 0, 40, 150))      # its left end
    crest.paste((230, 20, 30, 255), (560, 0, 600, 150))   # its right end
    crest.save(out, "PNG")
    im = Image.new("RGB", (400, 400), (0, 0, 0))
    LP._logos(im, [out.getvalue()], 100, 100, 200)
    left = _red_near(im, (100, 100, 200, 300))
    right = _red_near(im, (200, 100, 300, 300))
    assert left > 50 and right > 50


def test_a_logo_that_will_not_open_draws_nothing_and_a_pair_needs_both():
    im = Image.new("RGB", (400, 400), (0, 0, 0))
    before = im.tobytes()
    LP._logos(im, [_png(), b"not a png"], 10, 10, 120)
    assert im.tobytes() == before
    assert LP.draw(_picture(), "x", 1, logos=[b"junk"]) is not None


def test_picture_bytes_reads_live_files_only_and_a_pair_or_nothing():
    _approve("nfl", "philadelphia eagles")
    found = TL.for_episode("Philadelphia Eagles beat the Dallas Cowboys")
    # Only one side is live: the decision already says none.
    assert found == []
    _approve("nfl", "dallas cowboys", (20, 30, 230))
    found = TL.for_episode("Philadelphia Eagles beat the Dallas Cowboys")
    assert len(found) == 2
    got = TL.picture_bytes(found)
    assert len(got) == 2 and all(Image.open(io.BytesIO(b)).size == (512, 512) for b in got)
    TL.store().decide("nfl", "dallas cowboys", "block")
    assert TL.picture_bytes(found) == []


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as appmod

    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "SHARES", sharing.ShareStore(str(tmp_path / "shares.db")))
    appmod._PREVIEWS.clear()
    return TestClient(appmod.app)


def test_a_shared_episodes_preview_wears_its_logos_and_a_takedown_redraws(client):
    _approve("nfl", "philadelphia eagles")
    _approve("nfl", "dallas cowboys", (20, 30, 230))
    sid = client.post("/api/share", json={
        "query": "Philadelphia Eagles at Dallas Cowboys", "minutes": 1.5,
        "title": "Eagles at Cowboys"}).json()["share"]["id"]
    got = client.get(f"/api/share/{sid}/preview.jpg")
    assert got.status_code == 200
    im = Image.open(io.BytesIO(got.content))
    assert _red_near(im, (0, 0) + im.size) > 1000
    # Blocked: the memo is keyed on the logos, so the next fetch is redrawn.
    TL.store().decide("nfl", "philadelphia eagles", "block")
    again = Image.open(io.BytesIO(client.get(f"/api/share/{sid}/preview.jpg").content))
    assert _red_near(again, (0, 0) + again.size) == 0
    for name in ("wide.jpg", "sticker.png", "story.jpg", "post.jpg"):
        assert client.get(f"/api/share/{sid}/{name}").status_code == 200, name


def test_without_logos_the_share_pictures_are_unchanged(client):
    sid = client.post("/api/share", json={
        "query": "what nvidia announced", "minutes": 1,
        "title": "Nvidia's Latest Moves"}).json()["share"]["id"]
    got = client.get(f"/api/share/{sid}/preview.jpg")
    assert got.status_code == 200
    assert got.content == LP.draw(None, "Nvidia's Latest Moves", 1)


# --- the picker -------------------------------------------------------------

def test_the_follow_tree_gives_a_team_its_logo(client):
    crc = _approve("nfl", "philadelphia eagles")
    tree = client.get("/api/follow/tree").json()
    teams = {m["label"]: m for w in tree["worlds"] for s in w["subtopics"]
             for m in s.get("more", [])}
    eagles = teams["Philadelphia Eagles"]
    assert eagles["logo"] == TL.url_for("nfl", "philadelphia eagles", crc)
    # A team with no live logo, and anything not a team, carries none.
    assert "logo" not in teams["Dallas Cowboys"]
    assert "logo" not in teams["NFL"]
    # The shared, memoised tree is never written into.
    assert "logo" not in str(T.follow_tree())


def test_a_name_two_leagues_share_is_read_in_the_one_it_is_listed_under():
    _approve("nba", "sacramento kings")
    assert TL.for_team("Sacramento Kings", "NBA").startswith("/api/logo/nba/")
    assert TL.for_team("Sacramento Kings", "NHL") == ""
    assert TL.for_team("Not A Team", "NFL") == ""


def test_with_nothing_live_the_tree_is_returned_as_it_is():
    tree = T.follow_tree()
    assert TL.dress_follow_tree(tree) is tree


def test_episode_logos_off_draws_none_anywhere(monkeypatch):
    import dataclasses

    _approve("nfl", "philadelphia eagles")
    monkeypatch.setattr(TL, "settings", dataclasses.replace(TL.settings, episode_logos=False))
    tree = T.follow_tree()
    assert TL.dress_follow_tree(tree) is tree
    assert TL.for_team("Philadelphia Eagles", "NFL") == ""


# --- the web client ---------------------------------------------------------

def test_the_player_and_mini_player_draw_the_cards_logos():
    assert 'id="playerLogos"' in INDEX
    body = INDEX.split("function askPlayerCard", 1)[1].split("function loadPlayerCard", 1)[0]
    assert "takeCardLogos(d)" in body
    load = INDEX.split("function loadPlayerCard", 1)[1].split("\n  }\n", 1)[0]
    assert "paintPlayerLogos()" in load and "tileLogos" in load
    thumb = INDEX.split("function paintNowThumb", 1)[1].split("\n  }\n", 1)[0]
    assert "teamLogosHTML(PLAYER_CARD.logos)" in thumb
    # Small files; a failed one hides the row; gone under captions.
    helper = INDEX.split("function teamLogosHTML", 1)[1].split("\n  }\n", 1)[0]
    assert "teamLogoSrc(l.url)" in helper and "teamLogoFailed" in helper
    assert "size=small" in INDEX.split("function teamLogoSrc", 1)[1].split("\n  }\n", 1)[0]
    assert "#playerStage:has(#ccPanel:not(.off)) .p-logos{ display:none; }" in INDEX


def test_the_picker_shows_a_leagues_teams_as_logos_with_names_under():
    world = INDEX.split("function worldHTML", 1)[1].split("function searchHTML", 1)[0]
    assert "teamHTML(t, on, w.id)" in world and "ob-teams" in world
    team = INDEX.split("function teamHTML", 1)[1].split("function checkHTML", 1)[0]
    # The logo first, then the name under it.
    assert re.search(r"icoHTML\(label, world\) \+ '<b class=\"ob-team-n\">", team)
    assert ".ob-row.ob-team{ position:relative; flex-direction:column;" in INDEX
    # Every row - search results, a league's own row - wears a logo too.
    row = INDEX.split("function rowHTML", 1)[1].split("function teamHTML", 1)[0]
    assert "icoHTML(label, world)" in row
    # A failed file leaves the glyph.
    ico = INDEX.split("function icoHTML", 1)[1].split("\n    }\n", 1)[0]
    assert "classList.remove(\\'ob-logo\\')" in ico


def test_the_player_reads_its_league_from_the_episodes_category(client, monkeypatch):
    # §823's review: the card keyed the logos on a node it never set, so an
    # everyday nickname ("Giants") never found its league on the player.
    import app as appmod

    _approve("nfl", "new york giants")
    monkeypatch.setattr(appmod, "_playing_category",
                        lambda *a, **k: "nfl")
    got = client.get("/api/episode/card", params={
        "q": "Giants sign a new kicker", "minutes": 1.5}).json()
    assert [l["league"] for l in got["logos"]] == ["nfl"]
