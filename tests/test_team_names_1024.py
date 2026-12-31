"""§1024: a nickname several teams share never stands for one of them, and a
school's name is read before anything inside it.

"Cal QB Plans Transfer Portal Entry" (the California Golden Bears) wore the
Chicago Bears' picture: the owner's reviewed tree held "bears" as another
name for `chicago bears` (docs/team-identity-audit.md)."""
from __future__ import annotations

import pytest

import balldontlie as B
import balldontlie_scores as BS
import categories as C
import category_collisions
import category_seed
import category_vocabulary
import college_conferences as cc
import stories
import thumbnails
import topics as T
from agents import categorizer

INCIDENT = ("California Golden Bears quarterback transfer portal "
            "Cal QB Plans Transfer Portal Entry")
PRO = {"nfl", "nba", "mlb", "nhl", "wnba"}


@pytest.fixture
def tree():
    """The deployed tree's shape: the owner's teams, and the shared nicknames
    recorded for them the way the migration wrote them."""
    t = T.category_tree()
    C.apply_seed(t)
    for full, league in (("chicago bears", "nfl"), ("detroit lions", "nfl"),
                         ("philadelphia eagles", "nfl"), ("detroit tigers", "mlb")):
        if t.get(full) is None:
            t.owner_add(full, league, "test")
        t._record(full.split()[-1], "merged", full, "the reviewed table")
    t._record("packers", "merged", "green bay packers", "the reviewed table")
    t.owner_add("cal golden bears", "college sports", "test")
    t.reload()
    category_vocabulary.reset()
    T.reset_topic_tags()
    return t


def _pro(tree, nodes) -> list:
    return [n for n in nodes if n in PRO or PRO & set(tree.ancestors(n))]


def test_the_owners_shared_nicknames_are_kept_on_disk_and_not_read(tree):
    assert tree.alias_of("bears") == "" and tree.alias_of("tigers") == ""
    assert tree.unread_aliases()["bears"] == "chicago bears"
    assert "chicago bears" not in tree.match("Bears win again on Sunday")
    # Nothing grows it back as a category of its own either.
    assert tree.mint("bears", "nfl", source="search") is None
    # A nickname only one team has, and the full name, are the team.
    assert "green bay packers" in tree.match("Packers win again on Sunday")
    assert "chicago bears" in tree.match("Chicago Bears sign a tackle")


def test_an_admin_is_told_why_a_shared_nickname_is_refused(tree):
    with pytest.raises(ValueError, match="several teams share"):
        tree.owner_alias("eagles", "philadelphia eagles")
    # Refused only for a team it is the nickname of.
    if tree.get("fever") is None:
        tree.owner_alias("fever", "public health")
        assert tree.alias_of("fever") == "public health"


@pytest.mark.parametrize("filed", ["", "sports", "college sports", "college football",
                                   "sports business"])
def test_the_incident_never_wears_the_chicago_bears(tree, filed):
    held = thumbnails.store()
    for node in ("sports", "nfl", "college sports", "chicago bears", "california"):
        held.put(thumbnails.Thumb(node, thumbnails.STATUS_APPROVED, facet="sports",
                                  mime="image/png"), b"x")
    thumbnails._bump_generation()
    for pick in (thumbnails.pick_for_tile, thumbnails.pick_for_player):
        got = pick(INCIDENT, category=filed, key="k") or {}
        assert got.get("node") in ("college sports", "sports"), (pick.__name__, filed, got)


@pytest.mark.parametrize("league, verb", [
    ("ncaaf", "quarterback enters the transfer portal"),
    ("ncaab", "guard enters the transfer portal")])
def test_no_division_one_school_is_read_as_a_professional_team(tree, league, verb):
    wrong = {}
    for full, _conference in cc.teams(league):
        nodes = tree.match(f"{full} {verb}")
        if _pro(tree, nodes) or "college sports" not in nodes:
            wrong[full] = nodes
    assert wrong == {}


def test_every_professional_team_in_the_tree_is_still_read_by_its_full_name(tree):
    lost = [full for full, node in category_seed.all_teams().items()
            if node and tree.get(node) and node not in tree.match(f"{full} win tonight")]
    # "49ers" holds a digit, so the seed's phrase never matched (not new).
    assert lost in ([], ["san francisco 49ers"])


def test_a_school_is_its_own_node_under_any_of_its_names(tree):
    for text in ("California Golden Bears", "Cal Golden Bears", "Cal Bears"):
        assert "cal golden bears" in tree.match(f"{text} spring game"), text
        assert "california" not in tree.match(f"{text} spring game"), text


def test_a_name_also_said_outside_the_school_still_counts(tree):
    both = tree.match("Chicago Bears draft the California Golden Bears quarterback")
    assert {"chicago bears", "cal golden bears"} <= set(both)
    if tree.get("california"):
        assert "california" in tree.match(
            "California Golden Bears stadium vote divides California")


def test_the_weather_and_the_places_are_not_schools():
    for text in ("St. John's storm knocks out power", "Houston flooding", "Miami heat wave",
                 "Golden State Warriors", "Carolina Panthers", "Boston Bruins"):
        assert cc.school_spans(cc.words_in(text)) == [], text


def test_an_animal_or_a_storm_is_not_the_side_named_after_it(tree):
    for text in ("Montana grizzlies lose endangered species protection",
                 "Maine black bears wildlife survey", "Florida gators and wetland habitat",
                 "Miami hurricanes: how the city plans for landfall"):
        assert "college sports" not in tree.match(text), text
        assert categorizer.suggest(None, text).node != "college sports", text
    # A nickname with no school and nothing about sport decides nothing.
    [(_name, decided, _readings, cued)] = categorizer.clashes("Golden eagles return to Ireland")
    assert decided is None and not cued
    assert "college sports" in tree.match("Montana Grizzlies win Big Sky title")
    assert categorizer.suggest(None, "Golden Bears game tonight").node == "college sports"


def test_a_nickname_picked_out_of_a_schools_name_is_not_the_pro_team():
    nfl = [{"id": 1, "full_name": "Arizona Cardinals", "name": "Cardinals"},
           {"id": 2, "full_name": "Chicago Bears", "name": "Bears"}]
    college = [{"id": 7, "full_name": "California Golden Bears", "name": "Golden Bears"}]

    def three(teams, entity, text):
        one = B.pick_team(teams, entity, text)
        return [{t["id"] for t in rows} for rows in (
            [one] if one else [], B.pick_teams(teams, entity, text),
            BS.teams_named(teams, text, entity, nicknames=True))]

    # The brief names the entity "Cardinals"; the question says whose.
    assert three(nfl, "Cardinals", "Louisville Cardinals NFL draft") == [set()] * 3
    assert three(nfl, "Bears", "California Golden Bears quarterback NFL draft") == [set()] * 3
    # Said on its own, or beside the school, it is still the team.
    assert three(nfl, "Cardinals", "Cardinals score tonight") == [{1}] * 3
    assert three(nfl, "Bears", "Cal Golden Bears vs Chicago Bears") == [{2}] * 3
    assert three(nfl, "Bears", "") == [{2}] * 3
    # The school's own row is found by its own nickname.
    assert three(college, "Golden Bears", "Cal Golden Bears game") == [{7}] * 3


def test_the_watcher_does_not_tie_a_schools_story_to_the_pro_team():
    import episode_logos

    names = episode_logos.names_team
    assert not names("Arizona Cardinals", "Louisville Cardinals hire new coach")
    assert not names("Chicago Bears", "California Golden Bears lose QB to the portal")
    assert names("Arizona Cardinals", "Cardinals hire new coach")
    assert names("Chicago Bears", "Bears sign Baylor Bears receiver")
    assert names("Golden State Warriors", "Warriors land Davis")


def test_the_mark_a_school_leaves_joins_no_two_words():
    left = cc.without_schools("Detroit LSU Tigers lions").split()
    assert left == ["detroit", cc.SCHOOL_MARK, "lions"]


def test_a_followers_tags_do_not_carry_the_pro_team(tree):
    tags = stories.category_tags("college football", INCIDENT)
    assert not {"nfl", "chicago bears"} & set(tags)


def test_the_vocabulary_does_not_bring_the_nickname_back(tree):
    assert category_vocabulary.match("Lakers game tonight")[0] == ("los angeles lakers",)
    for text in ("LSU Tigers football game", "Red Raiders game",
                 "Penn State Nittany Lions football game"):
        assert _pro(tree, category_vocabulary.match(text, "sports", tree)[0]) == [], text
        assert categorizer.suggest(None, text).node in (
            "college sports", "sports", ""), text


def test_a_shared_nickname_alone_is_a_tie_and_the_league_settles_it(tree):
    assert set(category_vocabulary.match("Tigers win the game", "sports", tree)[0]) == {
        "detroit tigers", "college sports"}
    assert categorizer.suggest(None, "Tigers win the game").node == "sports"
    assert category_vocabulary.match("NFL: Lions game tonight", "sports", tree)[0] == (
        "detroit lions",)


# ------------------------------------------------------------------ the clash table
def test_a_school_named_in_full_decides_the_clash(tree):
    for text in ("California Golden Bears quarterback", "Louisville Cardinals quarterback",
                 "Louisville Cardinals quarterback NFL draft", "Miami Hurricanes game"):
        [(_name, decided, _readings, _cued)] = categorizer.clashes(text)
        assert decided.node == "college sports", text


def test_a_quarterback_alone_does_not_mean_the_nfl():
    [(name, decided, readings, cued)] = categorizer.clashes("Bears quarterback out")
    assert decided is None and cued
    assert {r.node for r in readings} == {"nfl", "college sports"}
    [(_n, decided, _r, _c)] = categorizer.clashes("Bears quarterback enters transfer portal")
    assert decided.node == "college sports"
    [(_n, decided, _r, _c)] = categorizer.clashes("Bears quarterback out for Chicago")
    assert decided.node == "nfl"
    # No college reading: the word still settles these.
    [(_n, decided, _r, _c)] = categorizer.clashes("Jets quarterback out")
    assert decided.node == "nfl"


def test_every_clash_name_a_college_side_plays_under_has_a_college_reading():
    college = {cc.nickname(s).split()[-1].lower() for s in cc.all_schools()}
    for name in set(category_collisions.COLLISIONS) & college:
        assert any(r.node == "college sports"
                   for r in category_collisions.COLLISIONS[name]), name


# ------------------------------------------------------------------ the scoreboard
NFL = [{"id": 1, "full_name": "Chicago Bears", "name": "Bears"},
       {"id": 2, "full_name": "Arizona Cardinals", "name": "Cardinals"}]
NCAAF = [{"id": 1, "full_name": "LSU Tigers", "name": "Tigers"},
         {"id": 2, "full_name": "Clemson Tigers", "name": "Tigers"},
         {"id": 3, "full_name": "California Golden Bears", "name": "Golden Bears"}]


def _named(teams, text, entity=""):
    return [t["full_name"] for t in BS.teams_named(teams, text, entity, nicknames=True)]


def test_a_schools_draft_question_never_finds_a_pro_team():
    assert _named(NFL, "California Golden Bears quarterback NFL draft stock") == []
    assert _named(NFL, "Louisville Cardinals NFL draft prospects") == []
    assert _named(NFL, "NFL Bears injury report") == ["Chicago Bears"]
    assert _named(NFL, "Chicago Bears scout California Golden Bears QB, NFL") == [
        "Chicago Bears"]


def test_a_nickname_two_schools_share_names_neither():
    assert _named(NCAAF, "college football Tigers tonight") == []
    assert _named(NCAAF, "Tigers", "Tigers") == []
    assert _named(NCAAF, "LSU Tigers college football") == ["LSU Tigers"]
    assert _named(NCAAF, "Cal Bears college football") == ["California Golden Bears"]
    assert B.pick_teams(NCAAF, "Tigers", "Tigers college football") == []
    assert len(B.pick_teams(NCAAF, "", "LSU Tigers at Clemson Tigers")) == 2


def test_a_team_long_gone_does_not_silence_a_pro_nickname():
    # The provider's NBA catalogue holds the Waterloo Hawks.
    nba = [{"id": 1, "full_name": "Atlanta Hawks", "name": "Hawks"},
           {"id": 2, "full_name": "Waterloo Hawks", "name": "Hawks"}]
    assert "Atlanta Hawks" in _named(nba, "NBA Hawks tonight")
