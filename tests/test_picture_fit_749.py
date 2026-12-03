"""One episode, one picture, and a number for how well pictures fit
(PROBLEMS.md §749, the categorisation and picture audit of 2026-12-03).

The audit pushed twenty-five realistic episodes through the real picture
code against the seeded tree: tile and player disagreed on twelve, eleven
tiles had no picture, and ten of the writer's categories had no node. What
is pinned here:

* the labelled probe set: every writer category the audit used is now
  placed by the tree, and a tile filed under it wears the picture the
  player draws for it;
* the player gives up a tile's picture only when the written episode is on
  another branch (`thumbnails.on_branch`, the card's `keeps`);
* a question with no length is pictured by its written episode at any
  length, not by its words;
* a broad node's picture is the one whose scene shares the question's
  words, else the hash as before;
* a confident writer's phrase is embedded when the episode is stored;
* `picture_fit` counts what was served, and a wipe of the tree empties it.
"""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import cache as cache_mod  # noqa: E402
import categories as C  # noqa: E402
import category_audit  # noqa: E402
import picture_fit  # noqa: E402
import stories as S  # noqa: E402
import thumbnails as th  # noqa: E402
import topics as T  # noqa: E402
from cache import normalize_query  # noqa: E402


@pytest.fixture
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    t.reload()
    th._MEMO.clear()
    th._bump_generation()
    return t


def _put(row_id, facet="", scene=""):
    th.store().put(th.Thumb(row_id, th.STATUS_APPROVED, facet=facet,
                            mime="image/png", scene=scene),
                   b"img-" + row_id.encode())
    th._bump_generation()
    th._MEMO.clear()


@pytest.fixture
def painted(tree):
    """Every node and facet painted once: the picture follows the decision,
    not the painting."""
    for node in list(tree.nodes()) + list(T.FACETS):
        facet = th._facet_of_node(tree, node, T.FACETS) or node
        _put(node, facet)
    return tree


#: The audit's probe: (headline, the writer's `<<CATEGORY:>>`, the node it
#: must be filed under). Grow this set when a screenshot shows a new case.
PROBE = [
    ("Fed holds rates steady as inflation cools", "monetary policy",
     "central banks"),
    ("Why mortgage rates are falling this winter", "mortgages",
     "mortgage rates"),
    ("Nvidia earnings beat expectations on AI chip demand", "semiconductors",
     "semiconductors"),
    ("Taylor Swift adds stadium dates in London", "pop music", "pop music"),
    ("Hurricane season ends with a record for Atlantic storms", "hurricane",
     "tropical storms"),
    ("Miami Heat rally past the Celtics in overtime", "nba", "nba"),
    ("Heat wave grips Miami as power demand spikes", "heat wave",
     "heat waves"),
    ("Scheffler takes a two-stroke lead at the Hero World Challenge",
     "pga tour", "golf"),
    ("Lead found in school drinking water in Newark", "public health",
     "public health"),
    ("Supreme Court hears arguments on tariff powers", "supreme court",
     "supreme court"),
    ("The Jets fire their head coach after a 3-10 start", "nfl", "nfl"),
    ("How Ozempic is changing the snack food business", "weight loss drugs",
     "weight loss drugs"),
    ("Apple's new iPhone sales slow in China", "smartphones", "smartphones"),
    ("Bitcoin tops a new high as ETFs draw inflows", "cryptocurrency",
     "crypto"),
    ("A new study links ultra-processed food to depression", "nutrition",
     "nutrition"),
    ("Wicked: For Good breaks Thanksgiving box office record", "movies",
     "film"),
    ("SpaceX Starship completes its first orbital refuelling test",
     "spaceflight", "space technology"),
    ("Measles cases rise in West Texas", "infectious disease",
     "infectious disease"),
    ("Arsenal beat Chelsea to go five points clear", "premier league",
     "premier league"),
    ("Rock climbing gyms boom in suburban America", "rock climbing",
     "rock climbing"),
    ("Strait of Hormuz tanker traffic slows after Iran threats",
     "oil tankers", "shipping industry"),
    ("Dodgers sign Japanese pitcher to record deal", "mlb", "mlb"),
    ("Delta cancels hundreds of flights in winter storm", "airlines",
     "airlines"),
    ("Netflix raises prices again", "streaming services",
     "streaming business"),
]


@pytest.mark.parametrize("headline,words,node", PROBE)
def test_every_probe_category_is_placed_by_the_tree(tree, headline, words, node):
    assert S.resolve_category(words) == node


def test_every_probe_category_is_placed():
    # The set as a whole, as a rate: the audit found 15 of 25.
    t = T.category_tree()
    C.apply_seed(t)
    t.reload()
    placed = sum(bool(S.resolve_category(w)) for _h, w, _n in PROBE)
    assert placed == len(PROBE)


@pytest.mark.parametrize("headline,words,node", PROBE)
def test_a_tile_and_its_player_wear_one_picture(painted, headline, words, node):
    category = S.resolve_category(words)
    tile = T.Topic(id="t", title=headline, subtitle="", query=headline,
                   tags=(), icon="", category=category).as_dict()
    player = th.pick_for_player(f"{headline} {headline}",
                                key=normalize_query(headline),
                                category=category)
    assert tile["thumb"], headline
    assert th.row_of_url(tile["thumb"]) == th.row_of_url(player["url"])
    assert th.on_branch(tile["thumb"], category), "and on the episode's branch"


def test_the_storm_nodes_never_take_the_hockey_teams_games(tree):
    # "Carolina Hurricanes" is left to grow (`LEFT_TO_GROW`): no weather
    # alias may read the plural team name.
    assert "tropical storms" not in tree.match("Carolina Hurricanes beat the Rangers")
    assert "heat waves" not in tree.match("Miami Heat rally past the Celtics")


# --------------------------------------------------------------------------
# The player keeps a tile's picture only on the episode's branch
# --------------------------------------------------------------------------
def test_on_branch(tree):
    assert th.on_branch(th.url_for("nba", 1), "nba")
    assert th.on_branch(th.url_for("basketball#2", 1), "nba"), "borrowed above"
    assert th.on_branch("sports", "los angeles lakers"), "the facet above"
    assert th.on_branch("los angeles lakers", "nba"), "a subject below"
    assert not th.on_branch(th.url_for("sports", 1), "pop music")
    assert not th.on_branch("", "nba")


QUERY = "Taylor Swift adds stadium dates in London"


@pytest.fixture
def written(monkeypatch):
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache_mod.MemoryScriptCache())

    def put(query=QUERY, minutes=2, **extra):
        key = appmod._episode_key(appmod._validated_plan(query, minutes))
        appmod.SCRIPT_CACHE.put(key, ["A sentence."], 600, query, "", minutes,
                                "", "", "", **extra)
        return key
    return put


def test_the_card_says_to_give_up_an_off_branch_tile_picture(painted, written):
    written(minutes=2, category="pop music")
    with TestClient(appmod.app) as client:
        off = client.get("/api/episode/card", params={
            "q": QUERY, "minutes": 2,
            "shown": th.url_for("sports", 1)}).json()
        on = client.get("/api/episode/card", params={
            "q": QUERY, "minutes": 2,
            "shown": th.url_for("music industry", 1)}).json()
        plain = client.get("/api/episode/card", params={
            "q": QUERY, "minutes": 2}).json()
    assert off["placed"] and off["keeps"] is False
    assert th.node_of(th.row_of_url(off["thumb"])) == "pop music"
    assert on["keeps"] is True
    assert "keeps" not in plain, "an older client reads what it always read"


def test_the_player_asks_about_a_tiles_picture():
    page = open(os.path.join(os.path.dirname(appmod.__file__), "static",
                             "index.html"), encoding="utf-8").read()
    assert '"&shown=" + encodeURIComponent(PLAYER_CARD.tileThumb)' in page
    assert "d.keeps ? PLAYER_CARD.tileThumb : d.thumb" in page


def test_no_length_is_the_written_episode_at_any_length(painted, written):
    written(minutes=4, category="pop music")
    url = appmod._picture_url(QUERY, QUERY)
    assert th.node_of(th.row_of_url(url)) == "pop music"


# --------------------------------------------------------------------------
# The scene that fits
# --------------------------------------------------------------------------
def test_a_broad_nodes_picture_is_the_scene_the_question_names(tree):
    _put("geopolitical conflict", "world",
         scene="A summit table with flags and folders")
    _put("geopolitical conflict#2", "world",
         scene="Oil tankers queued in a narrow strait at dusk")
    _put("geopolitical conflict#3", "world",
         scene="A border crossing with a long line of trucks")
    row, _v = th.choose_picture("geopolitical conflict",
                                "why tanker traffic is slowing")
    assert row == "geopolitical conflict#2"
    row, _v = th.choose_picture("geopolitical conflict",
                                "trucks waiting at the border")
    assert row == "geopolitical conflict#3"


def test_with_nothing_shared_the_hash_chooses_as_before(tree):
    _put("football", "sports", scene="A floodlit pitch")
    _put("football#2", "sports", scene="A training ground in fog")
    key = "who wins the derby"
    picks = {th.choose_picture("football", key)[0] for _ in range(5)}
    assert len(picks) == 1, "one question, one picture, every time"


def test_scene_words_stem_and_drop_filler():
    assert "tanker" in th.scene_words("Oil tankers in a strait")
    assert "tanker" in th.scene_words("tanker traffic")
    assert "the" not in th.scene_words("the scene of the strait")


# --------------------------------------------------------------------------
# Embedded when written
# --------------------------------------------------------------------------
def test_unplaced_writer_words_are_embedded_when_stored(tree, monkeypatch):
    import category_near

    asked = []
    monkeypatch.setattr(category_near, "lookup",
                        lambda text, facet="", inline=1: asked.append((text, inline)))
    category_audit.note("Fair Haven's River Road dining", "River Road dining")
    assert asked == [("River Road dining", 1)]
    asked.clear()
    category_audit.note("Bitcoin tops a new high", "cryptocurrency")
    assert asked == [], "a phrase already placed needs no vector"


# --------------------------------------------------------------------------
# picture_fit
# --------------------------------------------------------------------------
def test_picture_fit_counts_and_reports(tree):
    picture_fit.note("tile", {"url": "/api/thumb/nba", "node": "nba"},
                     category="nba")
    picture_fit.note("tile", {"url": "/api/thumb/sports", "node": "sports",
                              "fallback": True}, category="nba")
    picture_fit.note("tile", None)
    picture_fit.note("tile", {"url": "/api/thumb/x", "node": "pop music"},
                     category="nba")
    picture_fit.note("player", {"url": "/api/thumb/nba", "node": "nba",
                                "placed": True}, keeps=False)
    report = picture_fit.report()
    tile = report["tile"]
    assert tile["served"] == 4
    assert tile["own"] == 2 and tile["borrowed"] == 1 and tile["none"] == 1
    assert tile["overruled"] == 1, "a picture off the category's branch"
    assert tile["rates"]["none"] == 0.25
    assert report["player"]["switched"] == 1
    assert report["player"]["rates"]["switched"] == 1.0
    assert picture_fit.pending() == {}, "the report flushed what it counted"


def test_a_page_of_tiles_is_counted(painted):
    T.Topic(id="t", title="Netflix raises prices again", subtitle="",
            query="Netflix raises prices again", tags=(), icon="",
            category="streaming business").as_dict()
    counted = picture_fit.pending()
    assert sum(n for (surface, *_r), n in counted.items() if surface == "tile") == 1


def test_spread_counts_what_it_moved_and_blanked(tree):
    _put("nba", "sports")
    tiles = [{"query": "a", "thumb": th.url_for("nba", 1)},
             {"query": "b", "thumb": th.url_for("nba", 1)}]
    th.spread(tiles)
    counted = picture_fit.pending()
    assert sum(n for (surface, kind, *_r), n in counted.items()
               if surface == "spread") == 1


def test_a_wipe_of_the_tree_empties_picture_fit(tree):
    picture_fit.note("tile", {"url": "/api/thumb/nba", "node": "nba"})
    picture_fit.flush()
    assert tree.picture_rows()
    tree.clear()
    assert tree.picture_rows() == []


def test_with_no_tree_nothing_is_kept_and_nothing_raises(monkeypatch):
    monkeypatch.setattr(T, "category_tree", lambda: C.EmptyTree())
    picture_fit.note("tile", {"url": "/api/thumb/nba"})
    assert picture_fit.flush() == 0
    assert picture_fit.pending(), "kept for the next flush"


def test_the_report_tool_prints_the_pictures(tree, capsys):
    sys.path.insert(0, os.path.join(os.path.dirname(appmod.__file__), "tools"))
    import categories_report

    picture_fit.note("tile", {"url": "/api/thumb/nba", "node": "nba"},
                     category="nba")
    assert categories_report.pictures(1, False) == 0
    out = capsys.readouterr().out
    assert "tile" in out and "own 100%" in out


# --------------------------------------------------------------------------
# The independent review's findings, pinned
# --------------------------------------------------------------------------
def test_keeps_is_judged_on_the_category_not_a_borrowed_picture(tree, written):
    # Only the facet is painted: a golf episode's player borrows `sports`,
    # and an NFL tile's picture is "above" nothing of golf's - it must go.
    _put("sports", "sports")
    _put("nfl", "sports")
    written(query="Scheffler leads the Hero", minutes=2, category="golf")
    with TestClient(appmod.app) as client:
        out = client.get("/api/episode/card", params={
            "q": "Scheffler leads the Hero", "minutes": 2,
            "shown": th.url_for("nfl", 1)}).json()
    assert out["placed"] and out["keeps"] is False


def test_a_provisional_answer_never_drops_the_tile_for_good():
    page = open(os.path.join(os.path.dirname(appmod.__file__), "static",
                             "index.html"), encoding="utf-8").read()
    assert "var want = d.keeps ? PLAYER_CARD.tileThumb : d.thumb;" in page
    assert "PLAYER_CARD.fromTile = false" not in page


@pytest.mark.parametrize("headline", [
    "Activision Blizzard announces layoffs", "Blizzard announces new Diablo",
    "The Cyclone roller coaster reopens"])
def test_a_company_or_a_ride_is_not_weather(tree, headline):
    found = tree.match(headline)
    assert "winter storms" not in found and "tropical storms" not in found


def test_confident_needs_the_questions_own_facet(tree):
    exact = lambda w: S.resolve_category(w, near=False)  # noqa: E731
    # The question points at no facet; only the keyword map's fallback
    # might - one episode is not enough.
    category_audit.note("tell me something interesting about the news",
                        "daily life habits", "tap")
    assert C.writer_subjects(tree, exact) == []
    # A caller asking for a higher bar gets it.
    category_audit.note("Iran's pressure in the Strait of Hormuz",
                        "Strait of Hormuz", "tap")
    assert C.writer_subjects(tree, exact, min_episodes=3) == []


def test_a_wipe_forgets_unflushed_counts():
    import demo_data

    picture_fit.note("tile", {"url": "/api/thumb/nba", "node": "nba"})
    demo_data._forget_what_the_log_taught()
    assert picture_fit.pending() == {}
