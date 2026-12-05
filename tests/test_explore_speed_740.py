"""§740: Explore loads without a read per episode, and never waits for a
refiling.

The owner (12.2): "What is the reason for this always taking so long to
load" - Explore sat on "Loading today's stories…". Its request filed every
kept episode of the week by reading each one's category from the cache, then
read each card's summary, and the filing was kept 30 seconds: 921 reads a
cold page, about 2.5 s at a Postgres round trip each. Now the rows come with
their category and summary in the one read, the last filing answers while
the next is made, and whether a script swears is judged once at the write
rather than read off every script on every filing."""
from __future__ import annotations

import os
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import cache as cache_mod  # noqa: E402
import categories as C  # noqa: E402
import content_filter  # noqa: E402
import mixes as M  # noqa: E402
import preferences as P  # noqa: E402
import topics as T  # noqa: E402
from cache import MemoryScriptCache, SqliteScriptCache  # noqa: E402


@pytest.fixture
def client(monkeypatch, tmp_path):
    C.apply_seed(T.category_tree())
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", SqliteScriptCache(str(tmp_path / "c.db")))
    monkeypatch.setattr(appmod, "MIXES", M.MixStore(str(tmp_path / "m.db")))
    monkeypatch.setattr(appmod, "PREFS", P.PreferenceStore(str(tmp_path / "p.db")))
    monkeypatch.setattr(appmod, "_day_start", lambda: time.time() - 3600)
    monkeypatch.setattr(appmod, "_trending_keys", lambda now: {})
    appmod._CATEGORY_MEMO.update(at=0.0, stores=None)
    return TestClient(appmod.app)


def _put(key, title, category="nba", summary="", sentences=("A sentence.",),
         author="someone"):
    appmod.SCRIPT_CACHE.put(key, list(sentences), 7 * 86400, "q " + key, "", 2, "",
                            "", author, title=title, summary=summary,
                            category=category, origin="search")


def _forbid_per_row_reads(monkeypatch):
    """Every per-row read a shelf used to make, made to fail the test."""
    def boom(*_a, **_k):
        raise AssertionError("a shelf read one row of the cache again")
    store = appmod.SCRIPT_CACHE
    for name in ("category_pair", "summary", "script", "category", "category_node"):
        monkeypatch.setattr(store, name, boom)


# --- one read ---------------------------------------------------------------

def test_explore_reads_the_cache_once(client, monkeypatch):
    for n in range(12):
        _put(f"k{n}", f"Story {n}", summary=f"Line {n}.")
    _forbid_per_row_reads(monkeypatch)
    res = client.get("/api/categories/episodes", params={"id": "all", "sort": "trending"})
    assert res.status_code == 200
    rows = res.json()["episodes"]
    assert len(rows) == 12
    assert {r["hook"] for r in rows} == {f"Line {n}." for n in range(12)}
    assert {r["node"] for r in rows} == {"nba"}
    # And the chips' counts share the filing rather than making their own.
    assert client.get("/api/categories").status_code == 200


def test_a_row_with_no_summary_still_shows_its_first_sentence(client):
    _put("k1", "A story", summary="", sentences=("The first thing that happened.", "More."))
    rows = client.get("/api/categories/episodes",
                      params={"id": "all", "sort": "trending"}).json()["episodes"]
    assert rows[0]["hook"] == "The first thing that happened."


def test_a_cards_line_is_scrubbed_where_it_is_shown(client):
    """`recent` hands the summary on unscrubbed (`summary_raw`); the card's
    line is scrubbed on its way out, as `summary(key)` scrubbed it."""
    word = sorted(content_filter.SLURS)[0]
    said = f"They called him a {word} on air."
    _put("k1", "A story", summary=said)
    rows = client.get("/api/categories/episodes",
                      params={"id": "all", "sort": "trending"}).json()["episodes"]
    assert rows[0]["hook"] == content_filter.scrub(said) != said


def test_a_rows_picture_is_chosen_from_the_category_it_was_read_with(client, monkeypatch):
    _put("k1", "A story", category="nba")
    seen = []

    def pick(words, key="", category=""):
        seen.append(category)
        return {"url": "/api/thumb/" + category}
    import thumbnails
    monkeypatch.setattr(thumbnails, "pick_for_player", pick)
    monkeypatch.setattr(appmod, "_episode_category",
                        lambda key: pytest.fail("the picture read the row again"))
    rows = client.get("/api/categories/episodes",
                      params={"id": "all", "sort": "trending"}).json()["episodes"]
    assert rows[0]["thumb"] == "/api/thumb/nba" and seen == ["nba"]


def test_the_catalogue_reads_no_row_twice_for_its_pictures(client, monkeypatch):
    for n in range(5):
        _put(f"k{n}", f"Story {n}", category="nba" if n % 2 else "", author="other")
    _forbid_per_row_reads(monkeypatch)
    got = client.get("/api/myfam/catalog").json()["episodes"]
    assert len(got) == 5


def test_a_store_whose_rows_carry_no_category_is_still_asked_per_row(monkeypatch):
    """A test double or an older store: filed as before, by `_episode_category`."""
    monkeypatch.setattr(appmod, "_episode_category", lambda key: "nfl")
    node, chain, written = appmod._filed_under_read({"key": "k", "title": "t", "query": "q"})
    assert node == "nfl" and written == "nfl" and "nfl" in chain


@pytest.mark.parametrize("make", [
    lambda tmp: SqliteScriptCache(str(tmp / "r.db")),
    lambda tmp: MemoryScriptCache(),
])
def test_recent_rows_carry_their_category_and_summary(make, tmp_path):
    store = make(tmp_path)
    store.put("k", ["One."], 3600, "q", "", 2, "", "", "a", title="T",
              summary="The line.", origin="search", category="nba", category_node="nba")
    row = store.recent(5)[0]
    assert (row["category"], row["category_node"], row["summary_raw"]) == ("nba", "nba", "The line.")


# --- the E, judged once -----------------------------------------------------

def test_the_e_is_judged_at_the_write_and_read_without_the_script(tmp_path):
    store = SqliteScriptCache(str(tmp_path / "e.db"))
    store.put("k", ["What a shitty thing happened."], 3600, "q", "", 2, "", "", "a",
              origin="search")
    with store._conn() as conn:
        mark = conn.execute("SELECT explicit_mark FROM scripts").fetchone()[0]
        assert mark == cache_mod.explicit_mark(True)
        # The script is not what answers: a clean one under the mark still has its E.
        conn.execute("UPDATE scripts SET sentences = '[\"Clean.\"]'")
    assert store.recent(5)[0]["explicit"] is True


def test_a_row_judged_by_another_list_is_read_off_its_script(tmp_path):
    store = SqliteScriptCache(str(tmp_path / "e.db"))
    store.put("k", ["Clean words only."], 3600, "q", "", 2, "", "", "a", origin="search")
    with store._conn() as conn:
        conn.execute("UPDATE scripts SET explicit_mark = 'older:1'")
    assert store.recent(5)[0]["explicit"] is False


def test_rows_from_before_the_mark_are_judged_once_at_boot(tmp_path):
    store = SqliteScriptCache(str(tmp_path / "e.db"))
    store.put("a", ["What a shitty day."], 3600, "qa", "", 2, "", "", "x", origin="search")
    store.put("b", ["Clean."], 3600, "qb", "", 2, "", "", "x", origin="search")
    with store._conn() as conn:
        conn.execute("UPDATE scripts SET explicit_mark = ''")
    assert store.mark_explicit(batch=1) == 2
    with store._conn() as conn:
        marks = dict(conn.execute("SELECT key, explicit_mark FROM scripts"))
    assert marks == {"a": cache_mod.explicit_mark(True), "b": cache_mod.explicit_mark(False)}
    assert store.mark_explicit() == 0


def test_the_list_version_names_the_list():
    assert content_filter.PROFANITY_VERSION
    assert cache_mod.explicit_mark(True) != cache_mod.explicit_mark(False)


# --- never waiting for a refiling -------------------------------------------

def test_a_recent_filing_answers_at_once_and_one_thread_files_again(client, monkeypatch):
    _put("k1", "Old story")
    first = appmod._filed_shelf()
    asked = []
    monkeypatch.setattr(appmod, "_refile_later", lambda: asked.append(1))
    monkeypatch.setattr(appmod, "_file_shelf",
                        lambda stores: pytest.fail("a listener waited for a filing"))
    appmod._CATEGORY_MEMO["at"] = time.monotonic() - appmod.CATEGORY_MEMO_SECONDS - 1
    assert appmod._filed_shelf() is first and asked == [1]


def test_long_past_its_life_the_asker_files(client, monkeypatch):
    _put("k1", "Old story")
    appmod._filed_shelf()
    _put("k2", "New story")
    appmod._CATEGORY_MEMO["at"] = time.monotonic() - appmod.CATEGORY_STALE_SECONDS - 1
    assert {r["title"] for r in appmod._filed_shelf()} == {"Old story", "New story"}


def test_the_background_refiling_lands(client):
    _put("k1", "Old story")
    appmod._filed_shelf()
    _put("k2", "New story")
    appmod._CATEGORY_MEMO["at"] = time.monotonic() - appmod.CATEGORY_MEMO_SECONDS - 1
    assert {r["title"] for r in appmod._filed_shelf()} == {"Old story"}
    for _ in range(200):
        if not appmod._CATEGORY_REFILING.is_set():
            break
        time.sleep(0.01)
    assert {r["title"] for r in appmod._filed_shelf()} == {"Old story", "New story"}


def test_requests_arriving_together_share_one_filing(client, monkeypatch):
    _put("k1", "A story")
    real = appmod._file_shelf
    calls = []

    def slow(stores):
        calls.append(1)
        time.sleep(0.05)
        return real(stores)
    monkeypatch.setattr(appmod, "_file_shelf", slow)
    threads = [threading.Thread(target=appmod._filed_shelf) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == [1]


def test_listeners_in_other_zones_share_one_filing(client, monkeypatch):
    """"Today" is each listener's own; the filing is everybody's."""
    _put("k1", "Made two hours ago")
    with appmod.SCRIPT_CACHE._conn() as conn:
        conn.execute("UPDATE scripts SET created = ?", (time.time() - 7200,))
    calls = []
    real = appmod._file_shelf
    monkeypatch.setattr(appmod, "_file_shelf", lambda s: calls.append(1) or real(s))
    monkeypatch.setattr(appmod, "_day_start", lambda: time.time() - 3600)
    assert [r["today"] for r in appmod._filed_rows()] == [False]
    monkeypatch.setattr(appmod, "_day_start", lambda: time.time() - 3 * 3600)
    assert [r["today"] for r in appmod._filed_rows()] == [True]
    assert calls == [1]


def test_the_first_filing_is_made_at_boot():
    import inspect
    src = inspect.getsource(appmod.lifespan)
    assert "_warm_filing" in src
    warm = inspect.getsource(appmod._warm_filing)
    assert "mark_explicit" in warm and "_file_shelf" in warm


# --- the app: asked for ahead, drawn as last seen ----------------------------

import pathlib  # noqa: E402

HTML = (pathlib.Path(__file__).resolve().parent.parent / "static" / "index.html").read_text(
    encoding="utf-8")


def _fn(name: str) -> str:
    return HTML.split(f"function {name}(", 1)[1].split("\n  }\n", 1)[0]


def test_explore_is_asked_for_once_the_dailyfam_page_has_drawn():
    feed = _fn("loadMyFamFeed")
    # After the page drew, never before it or beside its own requests.
    assert feed.index("rememberFeed(data)") < feed.index("exploreAheadSoon()")
    ahead = _fn("exploreAheadSoon")
    assert "exploreAheadAsked" in ahead and "setTimeout" in ahead and "askExploreAll()" in ahead


def test_all_shares_one_request_and_keeps_its_answer_for_this_account():
    ask = _fn("askExploreAll")
    assert "if(exploreAsking && exploreAskingWho === who) return exploreAsking;" in ask
    assert 'rememberLateRow("famLastExplore"' in ask
    # Screened for whoever asked: an answer that lands after a change of
    # account is neither drawn nor kept as the next one's.
    assert ask.index('if(who !== (AUTH.user_id || "")) throw') < ask.index("exploreKept = {")
    load = _fn("loadCategoryEpisodes")
    assert ": askExploreAll())" in load


def test_a_kept_answer_is_drawn_on_the_arrivals_frame_and_replaced_only_if_it_differs():
    load = _fn("loadCategoryEpisodes")
    kept = load.split("if(kept){", 1)[1].split("\n      return;\n", 1)[0]
    assert kept.index("drawCategoryPanel();") < kept.index("askExploreAll()")
    assert "catPage.loading = false;" in kept and "catPanelIdle(el);" in kept
    assert "if(changed) drawCategoryPanel();" in kept
    # Only All is kept: a category's page is asked for as before.
    assert "var kept = node ? null : keptExploreAll();" in load


def test_a_kept_copy_is_never_drawn_old_and_ages_with_the_clock():
    kept = _fn("keptExploreAll")
    assert "EXPLORE_KEPT_MS" in kept and "made_age_seconds" in kept
    assert "var EXPLORE_KEPT_MS = 6 * 3600 * 1000;" in HTML
    # The day a card says is part of what decides a redraw.
    assert "episodeDayLabel(ep.made_age_seconds)" in _fn("exploreCardsSay")


def test_the_kept_copy_leaves_with_the_listener():
    forget = _fn("forgetOfflineCopies")
    assert 'localStorage.removeItem("famLastExplore")' in forget
    assert "exploreKept = null;" in forget and "exploreAheadAsked = false;" in forget
    assert "exploreAsking = null;" in forget


# --- the iPhone: the same, in memory ----------------------------------------

IOS = pathlib.Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM"


def test_the_iphone_warms_explore_and_draws_it_as_last_answered():
    mixes = (IOS / "Mixes.swift").read_text(encoding="utf-8")
    panel = (IOS / "Views" / "CategoryViews.swift").read_text(encoding="utf-8")
    # Build 18 (§782): `warm()` - the playlists, then the categories, then
    # All, one after the other - became three reads asked at once beside the
    # feed, and All is asked with its bytes so the device keeps it too.
    warm = mixes.split("func warmExploreAll() async -> Bool {", 1)[1].split("\n    }\n", 1)[0]
    assert "api.categoryEpisodesKeeping(FAMAPI.exploreAll)" in warm and "keepExploreAll(read.0" in warm
    reset = mixes.split("func reset() {", 1)[1].split("\n    }\n", 1)[0]
    assert "exploreAll = nil" in reset and "resets += 1" in reset
    assert "static let exploreKeptFor: TimeInterval = 6 * 3600" in mixes
    load = panel.split("private func load() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "let kept = mixes.keptExploreAll" in load
    assert load.index("mixes.keptExploreAll") < load.index("model.api.categoryEpisodesKeeping(wanted)")
    assert "mixes.keepExploreAll(answer, bytes: read.1, asked: account)" in load
    assert "if asker != mixes.resets { return }" in load and "asker == resets" in warm
    assert "if page != nil && pageNode == wanted { return }" in load


# --- the review's fixes -----------------------------------------------------

def test_the_backfill_never_overwrites_a_mark_a_rewrite_just_made(tmp_path, monkeypatch):
    """Between the backfill's read and its write, a `put` rewrote the row
    with a script that swears: the old script's verdict must not land."""
    store = SqliteScriptCache(str(tmp_path / "e.db"))
    store.put("k", ["Clean."], 3600, "q", "", 2, "", "", "a", origin="search")
    with store._conn() as conn:
        conn.execute("UPDATE scripts SET explicit_mark = ''")
    real = cache_mod._explicit_json

    def judged_then_rewritten(sentences_json):
        verdict = real(sentences_json)
        store.put("k", ["What a shitty day."], 3600, "q", "", 2, "", "", "a",
                  origin="search")
        return verdict
    monkeypatch.setattr(cache_mod, "_explicit_json", judged_then_rewritten)
    store.mark_explicit()
    monkeypatch.setattr(cache_mod, "_explicit_json", real)
    assert store.recent(5)[0]["explicit"] is True


def test_a_wipe_drops_the_filing_it_was_made_from(client):
    import inspect
    _put("k1", "A story")
    assert appmod._filed_shelf()
    appmod._HOOK_MEMO["lines"]["k1"] = ("old line", time.monotonic())
    assert appmod._forget_filing() is True
    assert appmod._CATEGORY_MEMO.get("at") == 0.0 and "rows" not in appmod._CATEGORY_MEMO
    assert appmod._HOOK_MEMO["lines"] == {}
    src = inspect.getsource(appmod.admin_wipe)
    assert 'report["explore_filing_dropped"] = _forget_filing()' in src
    assert src.index("_forget_filing()") > src.index("if not req.dry_run:")


def test_blocking_or_reporting_drops_the_kept_explore():
    forget = _fn("forgetExploreAll")
    assert "exploreKept = null;" in forget and "exploreAsking = null;" in forget
    assert 'localStorage.removeItem("famLastExplore")' in forget
    assert "forgetExploreAll();" in _fn("sendReport")
    block = _fn("blockPerson")
    assert block.index('toast("Blocked");') < block.index("forgetExploreAll();")
    social = (IOS / "Views" / "SocialParts.swift").read_text(encoding="utf-8")
    assert "MixesModel.live?.forgetExploreAll()" in social
    assert "model.mixes.forgetExploreAll()" in social
    mixes = (IOS / "Mixes.swift").read_text(encoding="utf-8")
    assert "static weak var live: MixesModel?" in mixes and "Self.live = self" in mixes
