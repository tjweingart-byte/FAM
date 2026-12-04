"""The owner's 12.1 website notes (PROBLEMS.md §732).

The homepage's playable episodes: `WEBSITE_EPISODES` names shares by link,
id or title; a title is shared once under the website's name and is the
same link after that; the endpoint is open past the waitlist and its audio
is a shared episode's. Then the page: the phone in the hero that plays them
(§765, in place of §732's row of three and its sheet), and the smaller fixes - the arrow without its white outline, no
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
    # FAM's own episode first (§734), then Ian's pair, hand-written (§766).
    import house_episodes

    assert we.entries(we.DEFAULT) == [
        "What Is FAM",
        "Why It Feels Like Time Moves Faster as You Get Older",
        "Why Walking Might Be the Most Underrated Exercise"]
    # Each is a house episode, so the page plays these words and no namesake.
    assert [house_episodes.named(e) for e in we.entries(we.DEFAULT)] == list(house_episodes.EPISODES)
    assert appmod.settings.website_episodes or True  # read without raising


def test_the_hand_written_pair_fit_their_length_and_end_plainly():
    import house_episodes

    for ep in house_episodes.EPISODES:
        words = sum(len(line.split()) for line in ep.sentences)
        # A minute and a half at the voice's pace, with the room the
        # first one was given (§734's was 259 words).
        assert ep.minutes == 1.5 and 200 <= words <= 265, (ep.title, words)
        # No line is a question, and none teases (`endings-do-not-tease`).
        assert all(line.strip() and not line.rstrip().endswith("?") for line in ep.sentences)
        # The card's one line is six to ten words where it was written new.
        assert ep.summary and not ep.summary.endswith("?")
    # Asked as a person would ask it, at the browse length, it is the key.
    assert house_episodes.named("Why does it feel like time moves faster as you get older?") \
        is house_episodes.TIME_MOVES_FASTER
    assert house_episodes.named("why is walking the most underrated exercise") \
        is house_episodes.WALKING_UNDERRATED


def test_all_three_reach_the_website_once_voiced(site, monkeypatch):
    import asyncio

    import house_episodes

    shares, store = site
    put = asyncio.run(house_episodes.ensure(store))
    assert set(put.values()) == {"written"} and len(put) == 3
    for ep in house_episodes.EPISODES:
        store.put_audio(house_episodes.KEYS[ep.query], "v", 24000, b"\0\0" * 2400, list(ep.sentences), [0.0])
    _setting(monkeypatch, we.DEFAULT)
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["title"] for e in got] == [ep.title for ep in house_episodes.EPISODES]
    assert [e["minutes"] for e in got] == [1.5, 1.5, 1.5]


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
    phone = _phone()
    assert '{ surface: "share", episode: ep.episode }' in phone
    assert '"/api/share/" + encodeURIComponent(ep.id) + "/open"' in phone


# --- the page ----------------------------------------------------------------

def _phone() -> str:
    """The hero's player (§765), which took the sheet's place."""
    return PAGE.split("var episodePhone = (function(){", 1)[1].split("return { load: load, pick: pick };", 1)[0]


def test_the_episodes_play_on_a_phone_in_the_hero_not_in_a_sheet():
    # §765 (the owner, 12.4) supersedes §732's row of three and its sheet:
    # the episodes are listed beside a phone that plays the one tapped.
    for gone in ("hm-v-", "HOME_HERO", "?hero=", "hm-ep-chip", "hmSheet", "hm-sheet",
                 "episodeSheet", "episodeTurns", "HOME_EP_MS", "history.pushState({ hmEp"):
        assert gone not in PAGE
    for control in ('id="hmPhPlay"', 'id="hmPhBack"', 'id="hmPhFwd"', 'id="hmPhBar" role="slider"'):
        assert control in PAGE
    # Back and forward wait for audio (`no-dead-controls`), and say so.
    assert re.search(r'id="hmPhBack" aria-label="Back 15 seconds" disabled', PAGE)
    phone = _phone()
    assert '$("hmPhBack").disabled = $("hmPhFwd").disabled = !live();' in phone
    assert "window.FamAudio.skip(-15)" in phone and "window.FamAudio.skip(15)" in phone
    assert "window.FamAudio.seek(seconds)" in phone
    # The first is loaded and waits; nothing starts by itself.
    load = phone.split("function load(list){", 1)[1]
    assert "show(eps[0]);" in load and "start()" not in load
    # A tap on another plays it; on the loaded one it is the play button.
    assert "if(next === ep){ toggle(); return; }" in phone and "show(next); start();" in phone
    # The picture is centred on its middle.
    assert "object-position:50% 50%" in PAGE


def test_on_a_computer_the_phone_and_episodes_are_right_of_the_words():
    wide = PAGE.split("@media (min-width: 1000px){", 1)[1].split("\n  }\n", 1)[0]
    assert ".hm-hero.hm-live{ flex-direction:row; text-align:left; }" in wide
    assert ".hm-hero.hm-live .hm-eps{ flex:none; flex-direction:row;" in wide
    hero = PAGE.split('<div class="hm-hero">', 1)[1].split("<!-- What is FAM", 1)[0]
    assert hero.index('class="hm-hero-copy"') < hero.index('id="hmPh"') < hero.index('id="hmEpsList"')
    # Under that width, one centred column.
    assert ".hm-hero.hm-live{ flex-direction:column; flex-wrap:nowrap; align-items:center; text-align:center; }" in PAGE
    assert "Too much information and not enough time.</h1>" in hero
    assert 'href="#hmScreens">How it works</a>' in hero


def test_the_top_bar_stays_while_the_page_scrolls():
    rule = re.search(r"  \.hm\.hm-nav\{[^}]*\}", PAGE).group(0)
    assert "position:fixed" in rule and "top:0" in rule and "z-index:15" in rule
    # Outside the hero's layer, which later sections paint over.
    top = PAGE.split('id="landing">', 1)[1]
    assert top.index('<header class="hm hm-nav">') < top.index('<div class="hm hm-top" id="home">')
    bar = top.split('<header class="hm hm-nav">', 1)[1].split("</header>", 1)[0]
    for held in ('class="hm-logo"', "How it works", "Our story", "Join the waitlist", "Sign in"):
        assert held in bar
    assert ".hm-top{ padding-top:calc(max(12px, env(safe-area-inset-top)) + 60px); }" in PAGE
    assert "html{ scroll-padding-top:84px; }" in PAGE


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


def test_the_phone_never_asks_the_question_in_the_episodes_place():
    phone = _phone()
    assert "err.status === 409" not in phone
    assert 'if(!ep.episode){ say("That episode could not be played just now."); return; }' in phone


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


def test_loading_another_episode_stops_the_one_playing():
    show = _phone().split("function show(next){", 1)[1].split("\n    }\n", 1)[0]
    assert "window.FamAudio.stop()" in show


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


# --- FAM's own episode on the website (§765) ---------------------------------

def test_a_title_with_no_long_word_can_still_be_searched_for():
    # "What Is FAM": two common words and one of three letters. The
    # four-letter floor left nothing to ask the cache with, so the website
    # never found FAM's own episode.
    assert we.search_words("What Is FAM") == ["fam"]
    assert we.search_words("Why is the NBA") == ["nba"]
    # A title of common words only is asked for by all of them.
    assert we.search_words("What is it") == ["what", "is", "it"]
    # Long words still lead, as before.
    assert we.search_words("Asteroid Pallas Turns Around in December")[0] == "asteroid"


def _house(store):
    import asyncio

    import house_episodes

    assert asyncio.run(house_episodes.ensure(store))["what is FAM"] == "written"
    ep = house_episodes.WHAT_IS_FAM
    key = house_episodes.KEYS[ep.query]
    store.put_audio(key, "v", 24000, b"\0\0" * 2400, list(ep.sentences), [0.0])
    return ep, key


def test_what_is_fam_reaches_the_website_by_its_title(site, monkeypatch):
    shares, store = site
    ep, key = _house(store)
    _setting(monkeypatch, "What Is FAM")
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert [e["title"] for e in got] == ["What Is FAM"]
    assert got[0]["question"] == ep.query
    assert store.resolve_episode(got[0]["episode"]) == key


def test_the_house_episode_is_its_own_words_never_a_namesake(site, monkeypatch):
    # Somebody asks "what is FAM" at three minutes and is written a
    # researched episode with the same name, played more. The website
    # still plays the house episode: it is read by its key, not its title.
    shares, store = site
    ep, key = _house(store)
    other = cache_mod.cache_key("what is FAM", 3, None, "", True)
    store.put(other, ["A researched guess."], 86400, "what is FAM", minutes=3, title="What Is FAM")
    store.put_audio(other, "v", 24000, b"\0\0" * 2400, ["A researched guess."], [0.0])
    for _ in range(5):
        store.record_play(other)
    _setting(monkeypatch, "What Is FAM")
    got = TestClient(appmod.app).get("/api/waitlist/episodes").json()["episodes"]
    assert len(got) == 1 and store.resolve_episode(got[0]["episode"]) == key
    assert got[0]["minutes"] == 1.5


def test_new_house_words_replace_the_old_on_the_same_link_once_voiced(site, monkeypatch):
    import asyncio

    import house_episodes

    shares, store = site
    ep, key = _house(store)
    _setting(monkeypatch, "What Is FAM")
    c = TestClient(appmod.app)
    first = c.get("/api/waitlist/episodes").json()["episodes"][0]
    # The words are rewritten (as on a deploy): put again, audio dropped.
    new = dataclasses.replace(ep, sentences=("New words one.", "New words two."))
    monkeypatch.setattr(house_episodes, "EPISODES", (new,))
    # (an episode's id is its key and the second it was sourced)
    import time
    time.sleep(1.1)
    assert asyncio.run(house_episodes.ensure(store)) == {"what is FAM": "written"}
    appmod._WEBSITE_MEMO.clear()
    waiting = c.get("/api/waitlist/episodes").json()["episodes"]
    # Not voiced yet: the page keeps the episode it had, or none - never
    # a link to words with no audio.
    assert [e["episode"] for e in waiting] in ([first["episode"]], [])
    store.put_audio(key, "v", 24000, b"\0\0" * 2400, list(new.sentences), [0.0, 1.0])
    appmod._WEBSITE_MEMO.clear()
    after = c.get("/api/waitlist/episodes").json()["episodes"][0]
    assert after["id"] == first["id"], "the same link"
    assert after["episode"] != first["episode"]
    assert store.get(store.resolve_episode(after["episode"]), current=False) == list(new.sentences)
    assert len(shares.made_by(we.SHARER)) == 1


def test_the_title_search_orders_by_the_tables_own_column():
    # Postgres names the sourced-at CASE "created" after its ELSE branch, so
    # a bare `ORDER BY created` was ambiguous there and every title search
    # failed and answered [] (Main's Postgres job, §765). SQLite never minded.
    import inspect

    body = inspect.getsource(cache_mod.SqliteScriptCache.titled_like)
    assert "ORDER BY scripts.created DESC" in body
    assert '" ORDER BY created' not in body
