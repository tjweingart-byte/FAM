"""The owner's 12.1 website notes (PROBLEMS.md §730).

The homepage's playable episodes: `WEBSITE_EPISODES` names shares by link,
id or title; a title is shared once under the website's name and is the
same link after that; the endpoint is open past the waitlist and its audio
is a shared episode's. Then the page: the row of three, the sheet that is
the link, and the smaller fixes - the arrow without its white outline, no
gold dot on a wide page, searchFAM's round mark.
"""

from __future__ import annotations

import dataclasses
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

import app as appmod
import cache as cache_mod
import sharing
import website_episodes as we

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")


# --- the setting -------------------------------------------------------------

def test_the_setting_reads_links_ids_and_titles_in_order_once_each():
    raw = (" https://familiarize.net/s/AbC123xyz_- | Kim Jong Un’s State Visit to Beijing"
           "|AbC123xyz_-9|Kim Jong Un’s State Visit to Beijing|a|b|c|d")
    got = we.entries(raw)
    assert got[:3] == ["https://familiarize.net/s/AbC123xyz_-",
                       "Kim Jong Un’s State Visit to Beijing", "AbC123xyz_-9"]
    assert len(got) == we.MOST
    assert we.share_id_of(got[0]) == "AbC123xyz_-"
    assert we.share_id_of("/s/abcd1234?x=1") == "abcd1234"
    assert we.share_id_of(got[2]) == "AbC123xyz_-9"
    # A title is never an id, nor is a single plain word.
    assert we.share_id_of(got[1]) == ""
    assert we.share_id_of("Thanksgiving") == ""


def test_the_default_is_the_three_the_owner_chose():
    assert we.entries(we.DEFAULT) == [
        "How Thanksgiving Became a Fixed Federal Holiday",
        "Why is the western conference so much better than the eastern one in the nba",
        "Asteroid Pallas Turns Around in December"]
    assert appmod.settings.website_episodes or True  # read without raising


def test_a_title_matches_through_case_quotes_and_punctuation():
    row = {"title": "Kim Jong Un’s State Visit to Beijing", "query": "kim jong un visit"}
    assert we.matches("kim jong un's state visit to beijing", row)
    assert we.matches("KIM JONG UN VISIT", row)
    assert not we.matches("Kim Jong Un", row)
    rows = [dict(row, plays=1, created=5.0, key="a"), dict(row, plays=3, created=1.0, key="b")]
    assert we.best("kim jong un's state visit to beijing", rows)["key"] == "b"
    assert we.best("nothing like it", rows) is None


def test_the_chip_is_the_broadest_facet_above_the_node():
    labels = {"sports": "Sports", "world": "World"}
    assert we.facet_label("nba", ["basketball", "sports"], labels) == "Sports"
    assert we.facet_label("world", [], labels) == "World"
    assert we.facet_label("odd", ["odder"], labels) == ""


# --- the endpoint ------------------------------------------------------------

@pytest.fixture
def site(tmp_path, monkeypatch):
    shares = sharing.ShareStore(str(tmp_path / "shares.db"))
    store = cache_mod.MemoryScriptCache()
    monkeypatch.setattr(appmod, "SHARES", shares)
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", store)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    appmod._WEBSITE_MEMO.clear()
    return shares, store


def _setting(monkeypatch, raw):
    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, website_episodes=raw))
    appmod._WEBSITE_MEMO.clear()


def test_a_title_is_shared_once_under_the_website_and_is_the_same_link_after(site, monkeypatch):
    shares, store = site
    query = "how did thanksgiving become a federal holiday"
    key = cache_mod.cache_key(query, 1.5, None, "", True)
    store.put(key, ["Lincoln proclaimed it in 1863."], 86400, query, minutes=1.5,
              title="How Thanksgiving Became a Fixed Federal Holiday")
    _setting(monkeypatch, "How Thanksgiving Became a Fixed Federal Holiday|Nothing Kept Under This")
    c = TestClient(appmod.app)
    first = c.get("/api/waitlist/episodes").json()["episodes"]
    assert len(first) == 1, "an entry with nothing kept is left out"
    ep = first[0]
    assert ep["title"] == "How Thanksgiving Became a Fixed Federal Holiday"
    assert ep["path"] == f"/s/{ep['id']}" and ep["join"] == sharing.JOIN_PATH
    assert ep["question"] == query and ep["episode"]
    assert ep["preview"] == f"/api/share/{ep['id']}/preview.jpg"
    assert "user_id" not in ep
    made = shares.made_by(we.SHARER)
    assert [s["id"] for s in made] == [ep["id"]]
    # Asked again after the memo, and after the episode leaves the cache:
    # the website's own share answers, and no second one is made.
    appmod._WEBSITE_MEMO.clear()
    store._data.clear()
    again = c.get("/api/waitlist/episodes").json()["episodes"]
    assert [e["id"] for e in again] == [ep["id"]]
    assert len(shares.made_by(we.SHARER)) == 1


def test_a_link_plays_the_share_it_names(site, monkeypatch):
    shares, _store = site
    made = shares.create("someone", "why is the west better in the nba", 1.5, "West vs East")
    _setting(monkeypatch, f"https://familiarize.net/s/{made['id']}")
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["id"] for e in got] == [made["id"]]


def test_none_found_is_an_empty_list_and_the_page_keeps_its_pictures(site, monkeypatch):
    _setting(monkeypatch, "Nothing Kept Under This")
    assert TestClient(appmod.app).get("/api/waitlist/episodes").json() == {"episodes": []}
    # The collage stays in the markup; the episodes only replace it once drawn.
    assert 'class="hm-collage"' in PAGE
    assert ".hm-hero.hm-live .hm-collage{ display:none; }" in PAGE
    assert "if(!eps.length || !window.FamAudio) return;" in PAGE


def test_the_endpoint_is_open_past_the_waitlist_and_its_audio_is_a_shared_episodes():
    assert "/api/waitlist/episodes".startswith(appmod.WAITLIST_OPEN_PREFIXES)
    # The sheet plays as the share page does: surface share, by episode id.
    sheet = PAGE.split("var episodeSheet", 1)[1].split("return { open: open };", 1)[0]
    assert '{ surface: "share", episode: episode }' in sheet
    assert '"/api/share/" + encodeURIComponent(ep.id) + "/open"' in sheet


# --- the page ----------------------------------------------------------------

def test_the_owners_pick_a_row_of_three_with_taller_centred_pictures_and_the_sheet_is_the_link():
    # Option 3, the row, chosen of three (12.1); the other two are gone.
    for gone in ("hm-v-", "HOME_HERO", "?hero=", "hm-ep-chip"):
        assert gone not in PAGE
    assert ".hm-hero.hm-live .hm-eps{ display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:16px; }" in PAGE
    # Taller than wide, and centred on the picture's middle.
    pic = re.findall(r"  \.hm-ep-pic\{[^}]*\}", PAGE)[-1]
    w, h = (int(x) for x in re.search(r"width:(\d+)px; height:(\d+)px", pic).groups())
    assert h > w
    assert "object-position:50% 50%" in PAGE
    sheet = PAGE.split("var episodeSheet", 1)[1].split("return { open: open };", 1)[0]
    # The address becomes the /s/<id> link while it plays, and goes back.
    assert "history.pushState({ hmEp: ep.id }, \"\", ep.path)" in sheet
    assert "history.back()" in sheet
    # The link's own door, to the form at the foot of the page.
    door = re.search(r'<a [^>]*id="hmSheetJoin"[^>]*>(.*?)</a>', PAGE).group(0)
    assert "data-hm-join" in door and "Be a part of the conversation with FAM" in door
    assert '<div class="hm-sheet" id="hmSheet"' in PAGE and "hidden>" in PAGE.split('id="hmSheet"', 1)[1][:200]


def test_the_arrow_has_no_white_outline_and_a_wide_page_no_gold_dot():
    assert "hm-arrow-halo" not in PAGE
    assert "@keyframes hm-pulse" not in PAGE
    dot = re.search(r"  \.hm-dot\{[^}]*\}", PAGE).group(0)
    assert "display:none" in dot and "background:var(--hm-gold)" not in dot
    phone = PAGE.split("@media (max-width: 760px){", 1)[1].split("\n  }\n", 1)[0]
    assert ".hm-dot{ display:block; }" in phone


def test_searchfam_is_marked_with_a_ring_round_like_its_button():
    assert '{ name: "searchFAM", where: "The centre button: searchFAM", mark: [50, 95.2], round: true,' in PAGE
    assert ".hm-mark.hm-mark-round{" in PAGE
    assert '$("hmMark").classList.toggle("hm-mark-round", !!s.round);' in PAGE
