"""§894: a game stays inside its own league and level.

The owner, 12.14.26, over "Auburn Tigers face Alabama State Hornets" (a men's
college basketball game, "Because you follow Los Angeles Lakers"): "Be
careful not to veer too far away from what the followed topic is. This
happens most consistently with ncaa sports. Because the team names are the
same for different sports, investigate potential solutions to this."

The deployment's tree grew one-word nicknames before §826 ("hornets" under
the Charlotte Hornets, "tigers" under the Detroit Tigers). A game card's tags
were read from its sides' words, so the Alabama State Hornets carried the
NBA, and the NBA is the Lakers' subject next door. §886's sport check could
not see it (both basketball), and the misfiled tag's own headings voted for
it (a Detroit Tigers follower got the game too). Pinned here:

* a game card is tagged within the league its provider names (fix 1), at the
  sweep and when its question is read against the tree;
* the sport check never counts the checked tag's own branch, and a pro
  subject is never offered a college game (fix 2);
* a grown node that is only a nickname several teams share is left out of
  the tree and never minted again (fix 3);
* the real thing still arrives: a Lakers game, a college game for a college
  follower.
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import balldontlie as B  # noqa: E402
import balldontlie_scores as BS  # noqa: E402
import categories as C  # noqa: E402
import stories  # noqa: E402
import topics as T  # noqa: E402


@pytest.fixture()
def log(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    # What the deployment grew before §826: one-word nicknames, each under
    # the professional team that brought it. Fix 3 now refuses and hides
    # them, so fixes 1 and 2 are pinned with that check off - each fix
    # stands on its own.
    monkeypatch.setattr(C, "_shared_nicknames", lambda: frozenset())
    store.mint("hornets", "charlotte hornets", source="search")
    store.mint("tigers", "detroit tigers", source="search")
    T.reset_topic_tags()
    T._CHOSEN_MEMO.clear()
    monkeypatch.setattr(T, "world_inventory", lambda *a, **k: ([], []))
    stories.seed([])
    yield T.EventStore(str(tmp_path / "events.db"))
    stories.seed([])
    T.reset_topic_tags()


def game(subject, tags, status="in_progress", query=""):
    scope, key, label = stories._geography(())
    return stories.Story(
        subject=subject, title=subject, angle=f"why {subject}",
        query=query or f"{subject} tonight", domain=stories.ATTENTION,
        source="balldontlie", tags=tuple(tags), strength=0.8,
        first_seen=time.time(),
        shelf_life=stories.DOMAIN_SHELF_LIFE[stories.ATTENTION], countries=(),
        geo_scope=scope, geo_key=key, geo=label, live_status=status,
        live_line="Auburn Tigers 51, Alabama State Hornets 30" if status else "")


def titles(log, interests):
    feed = T.build_feed(log, "me", has_account=True, country="US",
                        interests=interests)
    tiles = next(s for s in feed["sections"] if s["key"] == "from_history")["topics"]
    return [t["title"] for t in tiles]


AUBURN = "Auburn Tigers vs Alabama State Hornets"
# What the sweep wrote before §894: every match of the sides' words.
MISFILED = ("baseball", "basketball", "charlotte hornets", "college basketball",
            "college sports", "detroit tigers", "hornets", "mlb", "nba",
            "sports", "tigers")


# --- fix 1: a game card's tags are its league's -----------------------------

def test_a_college_game_is_never_tagged_with_a_pro_league(log):
    tags = BS.game_tags(B.LEAGUES["ncaab"], "Auburn Tigers", "Alabama State Hornets")
    assert "college basketball" in tags
    assert not {"nba", "charlotte hornets", "hornets", "mlb", "detroit tigers",
                "tigers", "basketball", "baseball"} & set(tags)


def test_a_pro_game_keeps_its_own_teams(log):
    tags = BS.game_tags(B.LEAGUES["nba"], "Charlotte Hornets", "Los Angeles Lakers")
    assert {"nba", "charlotte hornets", "los angeles lakers"} <= set(tags)


def test_a_league_the_tree_cannot_place_is_tagged_as_before(log):
    assert T.within_league(("sports", "nba"), "") == ("sports", "nba")


def test_a_games_question_cannot_add_another_league(log):
    clean = BS.game_tags(B.LEAGUES["ncaab"], "Auburn Tigers", "Alabama State Hornets")
    topic = T.Topic(id="st-x", title=AUBURN, subtitle="", query=f"{AUBURN} tonight",
                            tags=clean, icon="sports", live_status="in_progress")
    assert not {"nba", "hornets", "charlotte hornets", "mlb"} & set(T.topic_tags(topic))
    # Not a game: the question is read as it always was.
    news = T.Topic(id="st-y", title="Hornets", subtitle="", query="Charlotte Hornets trade",
                   tags=("sports",), icon="sports")
    assert "charlotte hornets" in T.topic_tags(news)


# --- fix 2: the ranking checks the level, and the evidence is the story's ----

def test_a_lakers_follower_is_not_offered_a_misfiled_college_game(log):
    stories.seed([game(AUBURN, MISFILED)])
    assert AUBURN not in titles(log, ["Los Angeles Lakers"])


def test_a_misfiled_tags_own_headings_do_not_vote_for_it(log):
    # "tigers" brought the MLB and baseball; neither is the game's own.
    stories.seed([game(AUBURN, MISFILED)])
    assert AUBURN not in titles(log, ["Detroit Tigers"])


def test_a_real_lakers_game_still_arrives(log):
    lakers = "Los Angeles Lakers vs Charlotte Hornets"
    tags = BS.game_tags(B.LEAGUES["nba"], "Los Angeles Lakers", "Charlotte Hornets")
    stories.seed([game(lakers, tags)])
    assert lakers in titles(log, ["Los Angeles Lakers"])


def test_a_college_game_still_reaches_a_college_follower(log):
    texas = "Texas vs Georgia"
    tags = BS.game_tags(B.LEAGUES["ncaaf"], "Texas Longhorns", "Georgia Bulldogs")
    stories.seed([game(texas, tags)])
    assert texas in titles(log, ["Cal Football"])


def test_the_level_check_is_for_games_only(log):
    # A draft story may name a college and a pro side at once.
    news = game("Lakers draft Auburn guard", ("basketball", "college basketball",
                                              "los angeles lakers", "nba", "sports"),
                status="")
    topic = T.Topic(id="st-n", title=news.title, subtitle="", query=news.query,
                    tags=news.tags, icon="sports")
    assert not T.wrong_level(topic, "nba")
    as_game = T.Topic(id="st-g", title=news.title, subtitle="", query=news.query,
                      tags=news.tags, icon="sports", live_status="in_progress")
    assert T.wrong_level(as_game, "nba")


def test_levels(log):
    assert T.level_of("college basketball") == "college"
    assert T.level_of("college football") == "college"
    assert T.level_of("nba") == "pro"
    assert T.level_of("basketball") == ""


# --- fix 3: a nickname several teams share is never a node alone ------------

@pytest.fixture()
def tree(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    yield store
    T.reset_topic_tags()


def test_shared_nicknames_are_derived_from_the_teams_known():
    import category_seed

    shared = category_seed.shared_nicknames()
    # Two teams (Auburn, LSU, the Detroit Tigers), or a team and a word.
    assert {"tigers", "hornets", "wildcats", "bulldogs", "eagles"} <= shared
    # One team's own name stays matchable.
    assert not {"bengals", "lakers", "crimson tide", "red sox"} & shared


def test_a_shared_nickname_is_not_minted(tree):
    assert tree.mint("hornets", "charlotte hornets", source="search") is None
    assert tree.get("hornets") is None
    # With its school or city, it is a team.
    assert tree.mint("alabama state hornets", "college basketball",
                     source="search") is not None


def test_one_already_grown_is_left_out_of_the_tree_as_read(tree):
    # A row grown before §894, written as the old mint wrote it.
    conn = tree._conn()
    conn.execute("INSERT INTO categories (id, label, parent_id, depth, source,"
                 " first_seen, last_seen, uses, listeners) VALUES"
                 " ('hornets', 'hornets', 'charlotte hornets', 4, 'search',"
                 " 1.0, 1.0, 3, 3)")
    conn.commit()
    tree.reload()
    assert tree.get("hornets") is None
    assert "hornets" in tree.silenced()
    assert "nba" not in tree.match("Auburn Tigers vs Alabama State Hornets")


def test_the_seed_keeps_its_own_teams(tree):
    assert tree.get("charlotte hornets") is not None
    assert "nba" in tree.match("the Charlotte Hornets tonight")


def test_no_alias_is_a_shared_nickname():
    # The owner, 12.14.26: "Remove bruins and oilers from the seed aliases".
    # An alias files every headline holding the word under its one team, so
    # a nickname several teams share ("bruins" is UCLA's too) is never one.
    import category_seed

    assert not set(category_seed.ALIASES) & category_seed.shared_nicknames()
