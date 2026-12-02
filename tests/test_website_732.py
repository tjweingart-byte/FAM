"""The owner's 12.1 website notes (PROBLEMS.md §732).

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
    # A title of several words is never an id. One word may be either: an
    # id can be letters alone, so the caller asks the shares first.
    assert we.share_id_of(got[1]) == ""
    assert we.share_id_of("AbcdEfghIjkl") == "AbcdEfghIjkl"


def test_the_default_is_the_three_the_owner_chose():
    # The first swapped for FAM's own episode (§734: "replace the
    # thanksgiving one").
    assert we.entries(we.DEFAULT) == [
        "What Is FAM",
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
    store.put_audio(key, "v", 24000, b"\0\0" * 2400, ["Lincoln proclaimed it in 1863."], [0.0])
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
    # Asked again after the memo: the website's own share answers, and no
    # second one is made.
    appmod._WEBSITE_MEMO.clear()
    again = c.get("/api/waitlist/episodes").json()["episodes"]
    assert [e["id"] for e in again] == [ep["id"]]
    assert len(shares.made_by(we.SHARER)) == 1


def _kept(store, query, title="", audio=True):
    key = cache_mod.cache_key(query, 1.5, None, "", True)
    store.put(key, ["One sentence."], 86400, query, minutes=1.5, title=title)
    if audio:
        store.put_audio(key, "v", 24000, b"\0\0" * 2400, ["One sentence."], [0.0])
    return cache_mod.episode_id(key, store.sourced_at(key))


def test_a_link_plays_the_share_it_names(site, monkeypatch):
    shares, store = site
    query = "why is the west better in the nba"
    made = shares.create("someone", query, 1.5, "West vs East", episode=_kept(store, query))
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
    assert ".hm-eps-track{ display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:16px; }" in PAGE
    # Taller than wide, and centred on the picture's middle.
    # The picture fills the tile's left edge top to bottom, and the tile is
    # taller than the picture is wide.
    pic = re.findall(r"  \.hm-ep-pic\{[^}]*\}", PAGE)[-1]
    tile = re.findall(r"  \.hm-ep\{[^}]*\}", PAGE)[-1]
    assert "align-items:stretch" in tile
    assert int(re.search(r"min-height:(\d+)px", tile).group(1)) > int(re.search(r"width:(\d+)px", pic).group(1))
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


def test_only_a_whole_kept_episode_is_offered_and_it_is_held(site, monkeypatch):
    # The owner: "an actual episode link that will not change or expire ...
    # fully cached". No audio kept, or no episode named: left off the page,
    # so a tap never writes one.
    shares, store = site
    whole = shares.create("someone", "asteroid pallas", 1.5, "Pallas",
                          episode=_kept(store, "asteroid pallas"))
    no_audio = shares.create("someone", "thanksgiving history", 1.5, "Thanksgiving",
                             episode=_kept(store, "thanksgiving history", audio=False))
    no_episode = shares.create("someone", "nba west", 1.5, "NBA")
    _setting(monkeypatch, "|".join(s["id"] for s in (no_audio, whole, no_episode)))
    held = []
    real = store.hold_episode
    monkeypatch.setattr(store, "hold_episode", lambda e, until: held.append(e) or real(e, until))
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["id"] for e in got] == [whole["id"]]
    assert whole["episode"] in held


def test_the_same_question_keeps_its_link_and_its_episode(site, monkeypatch):
    # A title that stops matching (a rewritten title) finds the website's
    # share for the same question again rather than re-pointing it.
    shares, store = site
    first = _kept(store, "how did thanksgiving become a federal holiday",
                  title="How Thanksgiving Became a Fixed Federal Holiday")
    made = shares.create(we.SHARER, "how did thanksgiving become a federal holiday", 1.5,
                         "Old title", episode=first)
    _setting(monkeypatch, "How Thanksgiving Became a Fixed Federal Holiday")
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["id"] for e in got] == [made["id"]]
    assert shares.get(made["id"])["episode"] == first


def test_the_sheet_never_asks_the_question_in_the_episodes_place():
    sheet = PAGE.split("var episodeSheet", 1)[1].split("return { open: open };", 1)[0]
    assert "start(\"\")" not in sheet and "err.status === 409" not in sheet
    assert 'if(!episode){ say("That episode could not be played just now."); return; }' in sheet


def test_on_a_phone_one_at_a_time_turning_every_two_seconds():
    assert "var HOME_EP_MS = 2000;" in PAGE
    turns = PAGE.split("function episodeTurns", 1)[1].split("var episodeSheet", 1)[0]
    # Still while one plays, while hidden, and for less motion.
    assert 'if(document.hidden || !$("hmSheet").hidden) return;' in turns
    assert "if(homeStill() || !narrow.matches || count < 2) return;" in turns
    phone = "".join(b.split("\n  }\n", 1)[0] for b in PAGE.split("@media (max-width: 760px){")[1:])
    assert ".hm-eps-track .hm-ep{ flex:0 0 100%; max-width:100%; }" in phone


def test_the_video_is_the_founders_film_in_a_wide_frame():
    # The owner's 12.1 notes: "This video should be replaced by this one",
    # then the link, https://youtu.be/7WGrKzy-eYY. It is wide, so the frame
    # is 16:9, no longer the upright Short's 9:16.
    assert '<div class="yt" data-yt="7WGrKzy-eYY">' in PAGE
    assert "https://i.ytimg.com/vi/7WGrKzy-eYY/hqdefault.jpg" in PAGE
    assert "qhS5jRtMkHs" not in PAGE
    frame = re.search(r"  \.yt\{[^}]*\}", PAGE).group(0)
    assert "aspect-ratio:16/9" in frame and "9/16" not in frame


def test_a_visit_does_not_write_the_hold_is_once_per_memo_window(site, monkeypatch):
    shares, store = site
    made = shares.create("someone", "asteroid pallas", 1.5, "Pallas",
                         episode=_kept(store, "asteroid pallas"))
    _setting(monkeypatch, made["id"])
    held = []
    real = store.hold_episode
    monkeypatch.setattr(store, "hold_episode", lambda e, until: held.append(e) or real(e, until))
    c = TestClient(appmod.app)
    for _ in range(3):
        assert [e["id"] for e in c.get("/api/waitlist/episodes").json()["episodes"]] == [made["id"]]
    assert held == [made["episode"]]


def test_a_title_is_never_shared_to_a_copy_without_audio(site, monkeypatch):
    shares, store = site
    _kept(store, "thanksgiving history", title="How Thanksgiving Became a Fixed Federal Holiday",
          audio=False)
    _setting(monkeypatch, "How Thanksgiving Became a Fixed Federal Holiday")
    assert TestClient(appmod.app).get("/api/waitlist/episodes").json() == {"episodes": []}
    assert shares.made_by(we.SHARER) == []


def test_every_way_of_closing_the_sheet_stops_the_episode():
    sheet = PAGE.split("var episodeSheet", 1)[1].split("return { open: open };", 1)[0]
    hide = sheet.split("function hide(){", 1)[1].split("\n    }\n", 1)[0]
    assert "window.FamAudio.stop()" in hide and "keepPlaying" not in sheet
    assert 'window.addEventListener("popstate", function(){ if(pushed){ pushed = false; } hide(); });' in sheet
    assert '$("hmSheetJoin").addEventListener("click", function(){ close(); });' in sheet


def test_a_bare_id_of_letters_alone_is_still_its_share(site, monkeypatch):
    # secrets.token_urlsafe(9) is letters alone about one time in twelve;
    # such an id was read as a title and its episode left off.
    shares, store = site
    made = shares.create("someone", "asteroid pallas", 1.5, "Pallas",
                         episode=_kept(store, "asteroid pallas"))
    with shares._conn() as conn:
        conn.execute("UPDATE shares SET id = 'AbcdEfghIjkl' WHERE id = ?", (made["id"],))
    _setting(monkeypatch, "AbcdEfghIjkl")
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["id"] for e in got] == ["AbcdEfghIjkl"]


def test_the_sheet_is_lifted_out_of_the_heros_layer():
    # Inside the hero's .hm (z-index 1) the sections under the hero painted
    # over the open sheet, covering its door to the waitlist.
    sheet = PAGE.split("var episodeSheet = (function(){", 1)[1][:200]
    assert 'document.body.appendChild($("hmSheet"));' in sheet
    rule = re.search(r"  \.hm-sheet\{[^}]*\}", PAGE).group(0)
    assert "--hm-gold:" in rule and "--hm-ink:" in rule and "position:fixed" in rule
    assert ".hm-sheet a{ text-decoration:none; }" in PAGE


# --- §733: the other two were missing on the site ---------------------------

def test_a_title_past_the_newest_rows_is_still_found(site, monkeypatch):
    shares, store = site
    _kept(store, "asteroid pallas december", title="Asteroid Pallas Turns Around in December")
    # Thousands written since: `recent` would never reach it.
    monkeypatch.setattr(store, "recent", lambda *a, **k: [])
    _setting(monkeypatch, "Asteroid Pallas Turns Around in December")
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["title"] for e in got] == ["Asteroid Pallas Turns Around in December"]


def test_a_title_written_a_little_differently_is_still_the_episode(site, monkeypatch):
    shares, store = site
    query = "why is the western conference so much better than the eastern conference in the nba"
    _kept(store, query)
    _setting(monkeypatch, "Why is the western conference so much better than the eastern one in the nba")
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["question"] for e in got] == [query]


def test_a_merely_similar_title_is_not_taken():
    row = {"title": "Asteroid Bennu Sample Returns to Earth", "query": "bennu"}
    assert we.closeness("Asteroid Pallas Turns Around in December", row) < we.CLOSE
    assert we.best("Asteroid Pallas Turns Around in December", [row]) is None
    assert we.search_words("Why is the western conference so much better than the eastern one in the nba") == [
        "conference", "eastern", "western"]


def test_the_sqlite_cache_searches_title_and_question(tmp_path):
    store = cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))
    store.put("k1", ["x."], 86400, "pallas question", minutes=1.5,
              title="Asteroid Pallas Turns Around in December")
    store.put("k2", ["x."], 86400, "why is the western conference better", minutes=1.5)
    assert [r["key"] for r in store.titled_like(["pallas", "december"])] == ["k1"]
    assert [r["key"] for r in store.titled_like(["WESTERN"])] == ["k2"]
    assert store.titled_like(["nothing"]) == []
    assert store.titled_like(["%"]) == []
