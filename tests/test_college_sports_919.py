"""College Sports (§919, `docs/college-sports/PLAN.md`): one picker circle,
each school's own sports under it, a follow is (school, sport) saved as
"Alabama softball", and an old school follow becomes its football and men's
basketball."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import college_conferences
import college_sports
import college_sports as cs
import episode_logos
import topics

ROOT = Path(__file__).resolve().parent.parent


def sports_of(school_id):
    return college_sports.school(school_id)["sports"]


# ---- the data -------------------------------------------------------------

def test_every_school_of_the_data_file_and_every_directory_school_is_listed():
    rows = college_sports.schools()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    assert sum(1 for r in rows if r["audited"]) == college_sports.data()["meta"]["school_count"] == 152
    # The owner kept every Division I school (12.16.26).
    assert {r["directory"] for r in rows} == {
        s for s in college_conferences.all_schools() if college_conferences.leagues_of_school(s)}


def test_headings_are_the_data_files_eleven_first_in_order():
    order = college_sports.group_order()
    assert order[:11] == college_sports.data()["picker_group_order"]
    groups = [r["picker_group"] for r in college_sports.schools()]
    # Each heading's schools together, A to Z.
    for g in order:
        names = [r["school"] for r in college_sports.schools() if r["picker_group"] == g]
        assert names == sorted(names, key=str.lower)
    assert [g for i, g in enumerate(groups) if i == 0 or groups[i - 1] != g] == order


def test_sports_are_in_the_data_files_order_and_named_once():
    keys = [s["key"] for s in college_sports.sports()]
    assert keys[:5] == ["football", "mbb", "wbb", "baseball", "softball"]
    assert len(keys) == 14
    nationals = [s["national"] for s in college_sports.sports()]
    assert len(set(nationals)) == 14


def test_alabamas_dropdown_is_exactly_its_sports():
    labels = [college_sports.sport(k)["label"] for k in sports_of("alabama")]
    assert labels == ["Football", "Men's Basketball", "Women's Basketball", "Baseball",
                      "Softball", "Women's Volleyball", "Women's Soccer", "Women's Gymnastics"]


@pytest.mark.parametrize("school_id, absent", [
    ("vanderbilt", "softball"), ("gonzaga", "football"), ("wisconsin", "baseball"),
    ("iowa-state", "baseball"), ("iowa-state", "wgym"), ("oklahoma-state", "wvb"),
])
def test_a_sport_a_school_does_not_play_is_never_offered(school_id, absent):
    assert absent not in sports_of(school_id)
    assert college_sports.topic(school_id, absent) == ""


def test_ohio_state_plays_all_fourteen():
    assert len(sports_of("ohio-state")) == 14


def test_an_unaudited_school_offers_what_the_directory_knows():
    row = next(r for r in college_sports.schools() if not r["audited"])
    assert set(row["sports"]) <= {"football", "mbb", "wbb"}
    assert row["sports"]


def test_every_school_has_a_logo_on_the_logo_table():
    """No school is left without a logo it could be given: every school is
    a team the logo sweep reads and the owner approves on
    /admin/episode-logos. Until one is approved, the picker draws the
    school's initials, never an empty circle."""
    ours = episode_logos.our_teams()
    names = {key for (_lg, key) in ours}
    for (_lg, _key), (_said, had) in ours.items():
        names |= set(had)
    missing = [r["display_name"] for r in college_sports.schools()
               if episode_logos._key(college_conferences.full_name(r["directory"])) not in names]  # noqa: SLF001
    assert missing == []
    assert all(college_sports.initials(r) for r in college_sports.schools())


# ---- what a follow is -----------------------------------------------------

def test_a_follow_is_the_school_and_the_sport_never_the_nickname():
    assert college_sports.topic("alabama", "softball") == "Alabama softball"
    assert college_sports.topic("tennessee", "wbb") == "Tennessee women's basketball"
    assert college_sports.topic(None, "football") == "College Football"
    assert college_sports.parse("alabama SOFTBALL") == ("alabama", "softball")
    assert college_sports.parse("College Basketball") == (None, "mbb")
    assert college_sports.parse("Alabama") is None


def test_every_offered_follow_reads_back_as_itself():
    for r in college_sports.schools():
        for k in r["sports"]:
            assert college_sports.parse(college_sports.topic(r["id"], k)) == (r["id"], k)


def test_the_clients_rule_makes_the_same_topic():
    """A client makes a topic as `school + " " + word`; it must be the
    server's."""
    block = college_sports.follow_block()
    words = {s["key"]: s["word"] for s in block["sports"]}
    for g in block["groups"]:
        for s in g["schools"]:
            for k in s["sports"]:
                assert f"{s['school']} {words[k]}" == college_sports.topic(s["id"], k)


def test_a_followed_schools_scored_sport_keeps_its_games_on_the_strip():
    teams = topics.followed_teams(["Alabama football", "LSU baseball"])
    assert "alabama crimson tide" in teams
    assert not any("lsu" in t for t in teams)


def test_a_college_sports_follow_is_its_own_subject():
    got = topics.chosen_subjects(["LSU baseball"])
    assert [s.name for s in got] == ["lsu baseball"]


# ---- the migration (PLAN 4.3) --------------------------------------------

def test_a_team_followed_under_college_football_becomes_football_and_mbb():
    new, moved = college_sports.migrate_topics(["Georgia Bulldogs"])
    assert new == ("Georgia football", "Georgia men's basketball")
    assert moved == [("Georgia Bulldogs", list(new))]


def test_a_school_without_football_becomes_mbb_alone():
    new, _ = college_sports.migrate_topics(["Gonzaga Bulldogs"])
    assert new == ("Gonzaga men's basketball",)


def test_the_league_circles_become_national_follows():
    new, _ = college_sports.migrate_topics(["College Football", "Men's College Basketball",
                                            "Women's College Basketball"])
    assert new == ("College Football", "College Basketball", "Women's College Basketball")


def test_the_migration_keeps_everything_else_in_place_and_runs_twice_safely():
    before = ["Philadelphia Eagles", "Alabama Crimson Tide", "Alabama", "Taylor Swift"]
    once, moved = college_sports.migrate_topics(before)
    assert once == ("Philadelphia Eagles", "Alabama football", "Alabama men's basketball",
                    "Alabama", "Taylor Swift")
    twice, again = college_sports.migrate_topics(once)
    assert twice == once and again == []


def test_georgia_still_on_the_score_strip_after_migrating():
    new, _ = college_sports.migrate_topics(["Georgia Bulldogs"])
    assert "georgia bulldogs" in topics.followed_teams(new)


class _Prefs:
    def __init__(self, held):
        self.held = dict(held)

    def all_followed(self):
        return [(u, (), t) for u, t in self.held.items()]

    def save(self, user, topics=None):
        self.held[user] = tuple(topics)

    def get(self, user):
        class _P:
            pass

        p = _P()
        p.topics = self.held.get(user, ())
        return p


def test_the_store_migration_moves_each_listener_once(caplog):
    prefs = _Prefs({"a": ("Alabama Crimson Tide",), "b": ("Eagles",)})
    report = college_sports.migrate_store(prefs)
    assert report["listeners"] == 1
    assert prefs.held["a"] == ("Alabama football", "Alabama men's basketball")
    assert prefs.held["b"] == ("Eagles",)
    assert college_sports.migrate_store(prefs)["listeners"] == 0


# ---- the API --------------------------------------------------------------

def test_the_follow_block_replaces_the_three_league_circles():
    block = college_sports.follow_block()
    assert block["label"] == "College Sports"
    assert {"college football", "college basketball", "womens college basketball"} <= set(
        block["replaces_labels"])
    assert [g["label"] for g in block["groups"]][:11] == college_sports.data()["picker_group_order"]
    json.dumps(block)


def test_the_follow_block_carries_a_logo_only_when_one_is_approved():
    block = college_sports.follow_block(lambda name: "/api/logo/x.png" if name == "Alabama Crimson Tide" else "")
    first = block["groups"][0]["schools"]
    assert first[0]["id"] == "alabama" and first[0]["logo"] == "/api/logo/x.png"
    assert "logo" not in first[1]


# ---- the iPhone (written without a compiler, as PARITY.md says) ----------

def _swift(name):
    from pathlib import Path

    return (Path(__file__).resolve().parent.parent / "ios" / "FAM" / "FAM" / name).read_text()


def test_the_iphone_decodes_and_draws_college_sports():
    api = _swift("API.swift")
    assert "var college: CollegeSports? = nil" in api
    door = _swift("Views/Door.swift")
    # Topics are made by the server's rule, school + " " + word.
    assert 'CollegeItem(topic: "\\(school.school) \\($0.word)", label: $0.label)' in door
    assert "leagues = leagues.filter { !door.collegeReplaced($0) } + [Self.collegeLabel]" in door
    # (+) opens; it follows nothing by itself.
    row = door[door.index("@ViewBuilder private func collegeRow("):door.index("private func collegeDrop(")]
    assert "collegeOpen = isOpen ? \"\" : id" in row and "door.toggle" not in row


def test_the_iphone_never_draws_an_empty_logo_circle():
    logos = _swift("Views/TeamLogos.swift")
    icon = logos[logos.index("struct TeamLogoIcon"):logos.index("final class LogoStore")]
    # The glyph until the logo is in hand, from the cache - no AsyncImage
    # whose loading or cancelled state is an empty disc.
    assert "AsyncImage(" not in icon and "CachedLogo(url: url, side: side) { glyph() }" in icon
    school = logos[logos.index("struct SchoolLogo"):]
    assert "school?.initials" in school
    assert "LogoStore.shared.prefetch(urls)" in _swift("Views/Door.swift")


def test_the_watcher_finds_a_school_sport_by_its_other_names():
    """PLAN 4.4: a (school, sport) follow needs no score feed - the watcher
    reads headlines for it, by every name a headline uses."""
    import watch

    names = watch.code_spec("lsu baseball", "LSU baseball").names
    assert "lsu baseball" in names and "lsu tigers baseball" in names
    assert watch.code_spec("eagles", "Eagles").names == ("eagles",)


def _named(title, follows):
    import topics

    class _T:
        pass

    t = _T()
    t.id = t.title = title
    t.query = ""
    words = topics.FamiliarWords().naming(topics.followed_names(follows))
    return topics.followed_name(t, words)


def test_a_migrated_follow_still_names_the_schools_stories():
    """An old "Alabama Crimson Tide" follow matched every story saying the
    side; after the migration its football and men's basketball must too,
    or Made for you loses the school (review of §919)."""
    follows = ["Alabama football", "Alabama men's basketball"]
    assert _named("Alabama Crimson Tide rout Georgia", follows) == "alabama football"
    assert _named("Alabama basketball falls to Auburn", follows) == "alabama men s basketball"


def test_a_specific_sport_wins_over_the_school_alone():
    follows = ["Alabama football", "Alabama softball"]
    assert _named("Alabama Crimson Tide softball sweeps LSU", follows) == "alabama softball"
    # Softball alone never claims the side's every story.
    assert _named("Alabama Crimson Tide rout Georgia", ["Alabama softball"]) == ""


def test_a_topic_parses_as_the_ranker_spells_it():
    assert cs.parse("alabama men s basketball") == ("alabama", "mbb")
    assert cs.parse("Alabama men's basketball") == ("alabama", "mbb")


def test_search_reads_basketball_as_mens_basketball_and_opens_once():
    web = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 's.key === "mbb" ? ["basketball"] : []' in web
    assert "csAutoFor !== term" in web
    swift = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "Door.swift").read_text(encoding="utf-8")
    assert '(s.key == "mbb" ? ["basketball"] : [])' in swift
    assert "collegeAutoFor != term" in swift


def test_the_store_migration_keeps_a_follow_made_while_it_ran():
    """It reads everyone at boot; a listener who follows something before
    their turn keeps it (review of §919)."""
    prefs = _Prefs({"a": ("Alabama Crimson Tide",)})
    boot = prefs.all_followed()
    prefs.held["a"] = ("Alabama Crimson Tide", "Eagles")
    prefs.all_followed = lambda: boot
    college_sports.migrate_store(prefs)
    assert prefs.held["a"] == ("Alabama football", "Alabama men's basketball", "Eagles")
