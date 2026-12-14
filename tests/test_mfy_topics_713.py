"""§713: Made for you goes to the subject next door before anything generic,
says which tiles only filled the row, gives a followed topic a row of its
own, and asks before following what somebody keeps playing.

The owner, 11.30: "Make sure that made for you is accurately placing
episodes within topics (if there is no cal football, it should be able to
go to another football story rather than a generic episode). Have story
priority ordered effectively based on someone's interests."

Pinned here:

* a live story filed under the subject a chosen one sits under is offered,
  ahead of every generic tile, and says what it is related to;
* the nearer subject ranks first, and a minor-league fixture is still not
  bought by kinship;
* a story in a field they did not choose is still not offered;
* a tile that only filled the floor says so, and a cold rail labels nothing;
* a followed topic with two or more tiles gets a row, only when asked for;
* three plays on one unfollowed subject is a question, never a ranking.
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import stories  # noqa: E402
import topics as T  # noqa: E402


@pytest.fixture()
def log(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    T._CHOSEN_MEMO.clear()
    monkeypatch.setattr(T, "world_inventory", lambda *a, **k: ([], []))
    stories.seed([])
    yield T.EventStore(str(tmp_path / "events.db"))
    stories.seed([])
    T.reset_topic_tags()


def story(subject, tags, domain=stories.ATTENTION, minor=False, strength=0.8):
    scope, key, label = stories._geography(())
    return stories.Story(
        subject=subject, title=subject, angle=f"why {subject}",
        query=f"{subject} explained", domain=domain, source="test",
        tags=tuple(tags), strength=strength, first_seen=time.time(),
        shelf_life=stories.DOMAIN_SHELF_LIFE[domain], countries=(),
        geo_scope=scope, geo_key=key, geo=label, minor_league=minor)


def made(log, interests, **more):
    feed = T.build_feed(log, "me", has_account=True, country="US",
                        interests=interests, **more)
    return feed, next(s for s in feed["sections"]
                      if s["key"] == "from_history")["topics"]


# A college game: Cal Football's subject next door is college football
# (12.8.26 packet). The tree's "football" is soccer.
FOOTBALL = story("Texas and Georgia meet for the playoff",
                 ("sports", "american football", "college football"))
NBA = story("Lakers trade for a new center", ("sports", "basketball", "nba"))
FED = story("Fed holds rates", ("money",))


def test_no_cal_football_goes_to_another_football_story(log):
    stories.seed([FOOTBALL, NBA, FED])
    _feed, tiles = made(log, ["Cal Football"])
    titles = [t["title"] for t in tiles]
    assert FOOTBALL.title in titles
    at = titles.index(FOOTBALL.title)
    # §886: its card no longer says which followed topic brought it.
    assert "related" not in tiles[at] and not tiles[at].get("why")
    # Ahead of every tile that only filled the row.
    fillers = [n for n, t in enumerate(tiles) if "filler" in t]
    assert fillers and at < min(fillers)
    # And basketball and the Fed are nobody's kin here.
    assert NBA.title not in titles and FED.title not in titles
    more = T.build_section(log, "me", "from_history", has_account=True,
                           interests=["Cal Football"])
    assert FOOTBALL.title in [t["title"] for t in more["topics"]]


def test_kin_is_the_subject_above_never_the_whole_heading(log):
    kin = T.chosen_kin(["Boston Celtics"])
    assert kin.get("nba") == "Boston Celtics"
    # One step up and no further (§155's Division II fixture).
    assert "basketball" not in kin and "sports" not in kin
    assert "american football" not in T.chosen_kin(["Philadelphia Eagles"])
    assert T.chosen_kin(["sports"]) == {}


def test_the_nearer_subject_ranks_first(log):
    college = story("Ohio State and Michigan set for Saturday",
                    ("sports", "american football", "college football"))
    pro = story("Cowboys and Eagles set for Sunday",
                ("sports", "american football", "nfl"))
    stories.seed([pro, college])
    _feed, tiles = made(log, ["college football"])
    titles = [t["title"] for t in tiles]
    assert titles.index(college.title) < titles.index(pro.title)


def test_a_minor_league_fixture_is_still_not_bought_by_kinship(log):
    stories.seed([story("Wofford vs Mercer",
                        ("sports", "american football", "college football"),
                        domain=stories.SPORTS, minor=True), FOOTBALL])
    _feed, tiles = made(log, ["Cal Football"])
    titles = [t["title"] for t in tiles]
    assert "Wofford vs Mercer" not in titles and FOOTBALL.title in titles


def test_a_filler_says_so_and_a_cold_rail_labels_nothing(log, monkeypatch):
    # The composed tile leads here, behind the switch §720 turned off.
    monkeypatch.setattr(T, "INTEREST_TILES_ON_RAIL", True)
    _feed, tiles = made(log, ["Cal Football"])
    assert tiles[0]["why"] == "Cal Football"
    # A tile under their own heading is theirs; one from another heading
    # only filled the row, and says so.
    # §910: the filler line is sent empty, so no card draws it.
    for tile in tiles[1:]:
        ours = "sports" in tile["tags"]
        assert ("filler" in tile) == (not ours), tile["title"]
        assert not tile.get("filler"), tile["title"]
    assert T.FILLER_LABEL == ""
    feed, cold = made(log, [])
    assert feed["taste_source"] == "startup"
    # §720, the switch off: nothing names Cal Football here, so nothing
    # says "Because you follow", and nothing composed stands in for it.
    monkeypatch.setattr(T, "INTEREST_TILES_ON_RAIL", False)
    _feed, off = made(log, ["Cal Football"])
    assert not any("What's New This Week" in t["title"] for t in off)
    assert not any(t.get("why") for t in off)
    assert not any(t.get("filler") or t.get("related") for t in cold)


def test_no_row_per_topic_even_when_asked_for(log):
    """§734, the owner: "Do not add new rails at all ever." """
    games = [story(f"Football story number {n}",
                   ("sports", "american football", "college football"),
                   strength=0.9 - n / 20) for n in range(7)]
    stories.seed(games)
    feed, _tiles = made(log, ["Cal Football"], shelves=True)
    assert not any(s.get("shelf") for s in feed["sections"])


def test_a_followed_topic_gets_a_row_only_when_asked_for(log, monkeypatch):
    # The mechanism, with the switch §734 turned off turned back on.
    monkeypatch.setattr(T, "SUBJECT_SHELVES", True)
    games = [story(f"Football story number {n}",
                   ("sports", "american football", "college football"),
                   strength=0.9 - n / 40)
             # Enough for an eight-tile rail (§803) and a row after it.
             for n in range(T.SECTION_SIZE + T.SHELF_MINIMUM + 3)]
    stories.seed(games)
    feed, _tiles = made(log, ["Cal Football"])
    assert not any(s.get("shelf") for s in feed["sections"])
    feed, tiles = made(log, ["Cal Football"], shelves=True)
    keys = [s["key"] for s in feed["sections"]]
    shelf = feed["sections"][keys.index("from_history") + 1]
    assert shelf["shelf"] and shelf["title"] == "More Cal Football"
    assert shelf["key"] == "shelf-cal-football"
    assert len(shelf["topics"]) >= T.SHELF_MINIMUM
    # No tile is on the page twice.
    on_rail = {t["id"] for t in tiles}
    assert not on_rail & {t["id"] for t in shelf["topics"]}
    assert not any(t.get("related") for t in shelf["topics"])  # §886


def test_one_tile_is_not_a_row(log):
    stories.seed([FOOTBALL])
    feed, _tiles = made(log, ["Cal Football"], shelves=True)
    assert not any(s.get("shelf") for s in feed["sections"])


def played(log, text, at_ago=3600.0, kind="complete"):
    log.record(T.Event("me", kind, "", text, T.tags_for_text(text),
                       at=time.time() - at_ago))


def test_three_plays_on_one_subject_ask_nothing_and_rank_nothing(log):
    # §886: "Follow X?" is gone; three plays still never rank.
    stories.seed([FOOTBALL])
    before = [t["id"] for t in made(log, ["Cal Football"])[1]]
    for text in ("cincinnati bengals injury report",
                 "how the cincinnati bengals rebuilt their line",
                 "cincinnati bengals playoff chances"):
        played(log, text)
    feed, tiles = made(log, ["Cal Football"])
    assert feed["follow_ask"] == {}
    assert [t["id"] for t in tiles] == before
    # The mechanism is kept behind the switch.
    assert T.listening_suggestion(log.for_user("me"), ["Cal Football"])["plays"] == 3


def test_the_same_episode_three_times_is_one_play(log):
    for _ in range(4):
        played(log, "cincinnati bengals injury report")
    assert T.listening_suggestion(log.for_user("me"), []) == {}
    played(log, "bengals from long ago one", at_ago=T.HALF_LIFE + 60)
    played(log, "bengals from long ago two", at_ago=T.HALF_LIFE + 60)
    assert T.listening_suggestion(log.for_user("me"), []) == {}


# 12.8.26 packet, the owner over five Champions League games marked "Related
# to Cal Football": "These games are not really related to cal football and
# it recommended 5 soccer games...that's too much. A because you listened
# should only be directly adjacent, and a users interests should have
# priority over the because you listened episodes."

SOCCER = [story(t, ("sports", "football", "champions league"))
          for t in ("Roma faces Sporting in Europe", "AEK Athens hosts Galatasaray",
                    "Aston Villa take on PSG", "Barcelona faces Manchester City",
                    "Arsenal meet Real Madrid")]


def test_a_school_side_is_its_college_sport_and_nothing_above_it(log):
    assert T.chosen_kin(["Cal Football"]) == {"college football": "Cal Football"}
    assert T.chosen_kin(["duke basketball"]) == {"college basketball": "Duke basketball"}
    # A word that is no school is read as before.
    assert "college football" not in T.chosen_kin(["fantasy football"])


def test_soccer_is_not_next_door_to_cal_football(log):
    stories.seed(SOCCER + [FOOTBALL])
    _feed, tiles = made(log, ["Cal Football"])
    # The subject next door is no longer labelled (§886): read by title.
    titles = [t["title"] for t in tiles]
    assert FOOTBALL.title in titles
    assert not any(s.title in titles for s in SOCCER)


def test_the_subject_next_door_is_capped_and_comes_after_their_own(log):
    games = [story(f"College game {n}", ("sports", "american football",
                                         "college football"), strength=0.9)
             for n in range(6)]
    own = story("Cal Football names a new coordinator",
                ("sports", "american football", "college football"), strength=0.5)
    stories.seed(games + [own])
    _feed, tiles = made(log, ["Cal Football"])
    # Unlabelled since §886: the next-door tiles are the college games.
    related = [n for n, t in enumerate(tiles) if t["title"].startswith("College game")]
    assert len(related) == T.RELATED_MAX
    titles = [t["title"] for t in tiles]
    assert titles.index(own.title) < min(related)


def test_the_cap_never_touches_a_followed_subjects_own_stories(log):
    # Review of the cap above: an NFL follower's NFL games are theirs, not
    # next door, even when they never say "NFL" - all of them stay.
    games = [story(f"Cowboys and Eagles game {n}",
                   ("sports", "american football", "nfl")) for n in range(6)]
    stories.seed(games)
    _feed, tiles = made(log, ["NFL"])
    shown = [t for t in tiles if t["title"].startswith("Cowboys and Eagles")]
    assert len(shown) == 6
    # And one step up from a followed subject is still capped.
    stories.seed(games)
    _feed, tiles = made(log, ["college football"])
    assert sum(t["title"].startswith("Cowboys and Eagles") for t in tiles) == T.RELATED_MAX


# --- §886: the owner's 12.13.26 packet, over a Florida Gulf Coast Eagles
# basketball game shown to a Philadelphia Eagles follower: "Be careful not to
# veer too far away from what the followed topic is".

def test_a_story_filed_under_a_followed_team_but_another_sport_is_not_theirs(log):
    misfiled = story("Eagles and Braves battle it out",
                     ("sports", "basketball", "college basketball",
                      "philadelphia eagles"), domain=stories.SPORTS)
    real = story("Eagles visit the Cowboys",
                 ("sports", "american football", "nfl", "philadelphia eagles"),
                 domain=stories.SPORTS)
    stories.seed([misfiled, real])
    _feed, tiles = made(log, ["Philadelphia Eagles"])
    titles = [t["title"] for t in tiles]
    assert real.title in titles and misfiled.title not in titles


def test_the_sport_guard_reads_the_story_not_the_word_football(log):
    assert T.sport_of("philadelphia eagles") == "american football"
    assert T.sport_of("college basketball") == "basketball"
    assert T.sport_of("college football") == "american football"
    assert T.sport_of("premier league") == "football"
    assert T.sport_of("money") == ""
    # A college game's question says "football", which the tree reads as
    # soccer: it never outvotes the story's American football.
    stories.seed([FOOTBALL])
    _feed, tiles = made(log, ["Cal Football"])
    assert FOOTBALL.title in [t["title"] for t in tiles]
