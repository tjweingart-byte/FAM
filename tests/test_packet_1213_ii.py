"""The 12.13.26 implementations packet II (PROBLEMS.md §894), pinned.

1. A league on the picker is never tap-to-follow: it opens to its teams,
   A to Z, one row each with the logo on the left, its own row on top.
2. Made for you shows new episodes on a new open when the last open's
   tiles were not played - and never runs short for it.
"""
from __future__ import annotations

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import followable_teams as F  # noqa: E402
import stories  # noqa: E402
import team_logos  # noqa: E402
import topics as T  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts: str) -> str:
    with open(os.path.join(HERE, *parts), encoding="utf-8") as fh:
        return fh.read()


INDEX = _read("static", "index.html")
DOOR = _read("ios", "FAM", "FAM", "Views", "Door.swift")


@pytest.fixture
def store(tmp_path):
    return T.EventStore(str(tmp_path / "events.db"))


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    cats = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", cats)
    C.apply_seed(cats)
    T.reset_topic_tags()
    stories.seed([])
    yield cats
    stories.seed([])
    T.reset_topic_tags()


# --- 1. A league opens to its teams ----------------------------------------

@pytest.mark.parametrize("league", ["mls", "f1", "indycar", "nascar", "ipl",
                                    "euroleague", "ufc", "ncaaf", "ncaab",
                                    "wnba", "epl", "laliga", "bundesliga"])
def test_every_league_has_sides_to_list_a_to_z(league):
    names = F.picker_teams(league)
    assert len(names) >= 10, (league, names)
    assert names == sorted(names, key=str.lower)
    assert len({F.key_of(n) for n in names}) == len(names), "a side listed twice"


def test_a_basketball_club_never_shares_a_football_clubs_name():
    football = {F.key_of(n) for lg in ("epl", "laliga", "bundesliga")
                for n in F.picker_teams(lg)}
    assert not football & {F.key_of(n) for n in F.picker_teams("euroleague")}


def _kids(world: dict, label: str) -> list:
    want, out = label.lower(), []
    for sub in world["subtopics"]:
        if sub["label"].lower() == want:
            out += [m["label"] for m in sub.get("more", []) if not m.get("under")]
        out += [m["label"] for m in sub.get("more", [])
                if (m.get("under") or "").lower() == want]
    return out


def test_every_league_on_the_sports_tab_opens_to_teams(tree):
    dressed = team_logos.dress_follow_tree(F.dress_follow_tree(T.follow_tree()))
    sports = [w for w in dressed["worlds"] if w["id"] == "sports"][0]
    leagues = {x["label"] for s in sports["subtopics"] for x in [s] + s.get("more", [])
               if x.get("league")}
    assert {"NFL", "Major League Soccer", "Formula One", "College Football"} <= leagues
    for label in leagues:
        if team_logos.league_of(label) == "ucl":
            continue  # its sides are the provider's, read by the sweep
        assert _kids(sports, label), f"{label} opens to nothing"
    # A side two series share is listed under both; nothing twice in one.
    assert "Team Penske" in _kids(sports, "NASCAR") and "Team Penske" in _kids(sports, "IndyCar")
    for label in leagues:
        kids = _kids(sports, label)
        assert len(kids) == len(set(kids)), label
    # The tree itself is untouched: it is memoised and shared.
    plain = [w for w in T.follow_tree()["worlds"] if w["id"] == "sports"][0]
    assert not _kids(plain, "Major League Soccer")


def test_the_server_dresses_the_tree_with_the_teams():
    body = _read("app.py").split("async def follow_tree(", 1)[1][:1500]
    assert "followable_teams.dress_follow_tree(topics_mod.follow_tree())" in body


def test_web_a_league_circle_always_opens_and_lists_rows_logo_left():
    cell = INDEX.split("function cellHTML", 1)[1].split("function sportsHTML", 1)[0]
    assert "kidsOf(w, label).length > 0 || isLeague(w, label)" in cell
    opened = INDEX.split("function openedHTML", 1)[1].split("function isLeague", 1)[0]
    assert "ob-teams" not in opened and "teamHTML" not in opened
    assert "rowHTML(k.label, label, w.id" in opened
    row = INDEX.split("function rowHTML", 1)[1].split("function teamHTML", 1)[0]
    assert row.index("icoHTML(label, world)") < row.index("escapeHtml(label) + '</b>")


def test_iphone_a_league_circle_always_opens_and_lists_rows():
    cell = DOOR.split("private func sportCell(", 1)[1].split("private var forYou", 1)[0]
    assert "let opens = !kids(w, label).isEmpty || isLeague(w, label)" in cell
    view = DOOR.split("@ViewBuilder private func sportsView(", 1)[1].split("private func circleGrid(", 1)[0]
    assert "teamCell(" not in view and "LazyVGrid" not in view
    # One row each (§896 adds `quiet:`: no tab label on a tab's rows).
    assert "row(k.label, league, w.id, quiet: true)" in view


# --- 2. Made for you rotates on a new open ---------------------------------

def test_passed_over_in_order_shown_longest_ago_first(store):
    now = time.time()
    store.record_impressions("u", [("from_history", "b")], at=now - 7200)
    store.record_impressions("u", [("from_history", "a")], at=now - 5400)
    store.record_impressions("u", [("from_history", "c")], at=now - 600)
    store.record(T.Event("u", "play", "a", "", (), now - 5000))
    store.record_impressions("u", [("from_history", "d")], at=now - 3600)
    got = store.passed_over("u", "from_history", ordered=True, since=now - 86400,
                            before=now - T.PASSED_OVER_GAP)
    assert got == ["b", "d"], "played (a) and this open's (c) are not passed over"
    assert store.passed_over("", "from_history", before=now, since=0, ordered=True) == []


def _mfy(feed: dict) -> list:
    return [t["id"] for s in feed["sections"] if s["key"] == "from_history"
            for t in s["topics"]]


def test_a_new_open_shows_new_tiles_and_the_rail_never_runs_short(store):
    now = time.time()
    order: list = []
    first = _mfy(T.build_feed(store, "u", now=now, interests=["tech", "sports"],
                              has_account=True))
    assert len(first) == T.SECTION_SIZE
    second = _mfy(T.build_feed(store, "u", now=now, interests=["tech", "sports"],
                               has_account=True, skipped=first))
    assert len(second) == T.SECTION_SIZE
    assert not set(first) & set(second), "an unplayed tile came back on the next open"
    order = first + second
    for _ in range(8):
        shown = _mfy(T.build_feed(store, "u", now=now, interests=["tech", "sports"],
                                  has_account=True, skipped=list(order)))
        assert len(shown) == T.SECTION_SIZE, "skipping emptied the rail"
        order = [i for i in order if i not in shown] + shown


def test_when_nothing_new_is_left_the_longest_ago_comes_back_first(store):
    now = time.time()
    seen: list = []
    feed = lambda skipped: _mfy(T.build_feed(  # noqa: E731
        store, "u", now=now, interests=["tech", "sports"], has_account=True,
        skipped=skipped, passed=()))
    # Exhaust what is new.
    for _ in range(12):
        shown = feed(list(seen))
        seen += [i for i in shown if i not in seen]
    back = feed(list(seen))
    oldest = seen[:T.SECTION_SIZE * 2]
    assert set(back) & set(oldest), "recycling did not start with the longest ago"


def test_the_server_reads_this_mornings_opens_as_well_as_yesterdays():
    body = _read("app.py").split("def _draw_myfam(", 1)[1][:3000]
    assert "before=time.time() - topics_mod.PASSED_OVER_GAP" in body
    assert "ordered=True, since=today" in body
    assert "skipped=skipped" in body
    assert 'EVENTS.passed_over(user, "from_history", before=today' in body
    # Inside one visit the tiles hold: shorter than the hour an impression
    # is written once in, longer than a quick way back to the tab.
    assert 600 <= T.PASSED_OVER_GAP < T.FATIGUE_BUCKET
