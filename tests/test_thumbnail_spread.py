"""No picture twice on one screen, and a watched team's story wears the
team's picture (the owner, 12.2: "First thing I see is the same thumbnail?
... Repeat thumbnail on the same screen should never happen").

The screenshot: Made for you's first two cards - "Luka Doncic opens up about
potentially retiring in Los Angeles" (because you follow the Lakers) and
"MLB officially enters lockout, freezing Dodgers' roster moves" (because
you follow the Los Angeles Dodgers) - both wore one city's picture,
labelled WORLD. Two faults, pinned here:

* the watcher's tile carried its subject only as a tag, so the picture was
  the deepest node the headline's words named - a place under world, deeper
  than the team - and the tile's own facet was never asked;
* nothing on the server looked at a screen whole, so two tiles that
  resolved to one picture both wore it.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import thumbnails as th  # noqa: E402
import topics as T  # noqa: E402


@pytest.fixture
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    # A city grown under world, as deep as a team: the production shape the
    # screenshot implies (a place's node from local stories).
    t.mint("united states", parent_id="world", source="owner")
    t.mint("california", parent_id="united states", source="owner")
    t.mint("los angeles", parent_id="california", source="owner")
    t.reload()
    th._MEMO.clear()
    th._bump_generation()
    return t


def _put(row_id, facet="sports"):
    th.store().put(th.Thumb(row_id, th.STATUS_APPROVED, facet=facet,
                            mime="image/png", scene=""),
                   b"img-" + row_id.encode())
    th._bump_generation()


def _row(tile):
    return th.row_of_url(tile["thumb"])


# --- the watched team's story ----------------------------------------------


def test_without_the_tiles_facet_the_city_outranks_the_team(tree):
    # The premise: the deepest node wins, and at one depth the name breaks
    # the tie - "los angeles" before "los angeles lakers".
    order = sorted(("los angeles", "los angeles lakers"),
                   key=lambda n: (-tree.depth_of(n), n))
    assert order[0] == "los angeles"


def test_a_watch_tile_wears_its_subjects_picture_not_the_citys(tree):
    import watch

    _put("los angeles", facet="world")
    _put("los angeles lakers")
    event = watch.Event(
        id="watch:1", key="los angeles lakers", label="Lakers",
        title="Luka Doncic opens up about potentially retiring in Los Angeles",
        angle="What his comments reveal about his future with the Lakers",
        query="Luka Doncic retiring in Los Angeles Lakers future",
        why="", outlets=3, first_seen=0.0, last_seen=0.0)
    tile = watch.tile(event, ("los angeles lakers",), now=0.0).as_dict()
    assert th.node_of(_row(tile)) == "los angeles lakers"
    assert tile["thumb_facet"] == "sports"


def test_a_tagged_tile_reads_words_inside_its_own_facet(tree):
    _put("los angeles", facet="world")
    _put("los angeles dodgers")
    topic = T.Topic(id="x", title="MLB officially enters lockout, freezing "
                    "Dodgers' roster moves", subtitle="",
                    query="Los Angeles Dodgers MLB lockout roster",
                    tags=("los angeles dodgers",), icon="sports")
    tile = topic.as_dict()
    assert th.node_of(_row(tile)) == "los angeles dodgers"


def test_a_tile_whose_facet_names_nothing_reads_every_node(tree):
    # Only a narrowing: a money tile about a Los Angeles question still
    # wears the city when nothing under money is named.
    _put("los angeles", facet="world")
    topic = T.Topic(id="y", title="Rents in Los Angeles", subtitle="",
                    query="rents in los angeles", tags=("money",),
                    icon="money")
    assert th.node_of(_row(topic.as_dict())) == "los angeles"


# --- one screen, no repeats ------------------------------------------------


def _tile(node, query, borrowed=False):
    row, version = th.store().pictures(node)[0]
    return {"query": query, "thumb": th.url_for(row, version),
            "thumb_borrowed": borrowed, "thumb_facet": "sports"}


def test_a_repeat_takes_another_of_its_nodes_pictures(tree):
    for row in ("nba", "nba#2", "nba#3"):
        _put(row)
    tiles = [_tile("nba", f"nba story {i}") for i in range(3)]
    th.spread(tiles)
    rows = [_row(t) for t in tiles]
    assert len(set(rows)) == 3
    assert {th.node_of(r) for r in rows} == {"nba"}


def test_then_a_picture_from_above_it_marked_borrowed(tree):
    _put("los angeles lakers")
    _put("nba")
    _put("sports")
    tiles = [_tile("los angeles lakers", f"lakers story {i}") for i in range(3)]
    th.spread(tiles)
    assert [_row(t) for t in tiles] == ["los angeles lakers", "nba", "sports"]
    assert [t["thumb_borrowed"] for t in tiles] == [False, True, True]


def test_then_no_picture_never_another_branchs(tree):
    _put("los angeles lakers")
    _put("politics", facet="politics")
    tiles = [_tile("los angeles lakers", "one"),
             _tile("los angeles lakers", "two")]
    th.spread(tiles)
    assert _row(tiles[0]) == "los angeles lakers"
    assert tiles[1]["thumb"] == ""
    assert tiles[1]["thumb_borrowed"] is False


def test_a_tile_on_its_own_picture_keeps_it_over_a_borrower(tree):
    _put("nba")
    _put("nba#2")
    first = _tile("nba", "a lakers story", borrowed=True)
    second = _tile("nba", "the nba", borrowed=False)
    th.spread([first, second])
    assert _row(second) == "nba"
    assert _row(first) == "nba#2"


def test_one_question_twice_is_one_episode(tree):
    _put("nba")
    _put("nba#2")
    tiles = [_tile("nba", "Same Question"), _tile("nba", "same  question")]
    th.spread(tiles)
    assert _row(tiles[0]) == _row(tiles[1]) == "nba"


def test_a_long_list_repeats_only_past_the_window(tree):
    _put("nba")
    tiles = [_tile("nba", f"q{i}") for i in range(5)]
    th.spread(tiles, window=3)
    assert [bool(t["thumb"]) for t in tiles] == [True, False, False, True,
                                                 False]


def test_tiles_with_no_picture_are_left_alone(tree):
    tiles = [{"query": "a", "thumb": ""}, {"query": "b"}, "not a tile"]
    assert th.spread(tiles) == tiles
    assert tiles[0]["thumb"] == ""


def test_spread_never_raises(tree, monkeypatch):
    _put("nba")
    tiles = [_tile("nba", "a"), _tile("nba", "b")]
    monkeypatch.setattr(th, "store", lambda: (_ for _ in ()).throw(OSError()))
    assert th.spread(tiles) is tiles


def test_the_rails_page_spreads_across_sections(tree):
    import app

    for row in ("nba", "nba#2"):
        _put(row)
    sections = [{"topics": [_tile("nba", "a")]},
                {"topics": [_tile("nba", "b")],
                 "groups": [{"topics": [_tile("nba", "c")]}]}]
    app._spread_pictures(sections)
    rows = [_row(sections[0]["topics"][0]), _row(sections[1]["topics"][0])]
    assert rows == ["nba", "nba#2"]
    # The third has nothing free on its branch: no picture.
    assert sections[1]["groups"][0]["topics"][0]["thumb"] == ""


def test_a_borrowed_picture_is_remembered_per_tags(tree):
    # One title, two tiles filed under different branches: neither node is
    # painted, so each borrows from above its own - and the memo of the
    # first must not answer for the second.
    _put("nba")
    _put("california", facet="world")
    words = "Los Angeles Lakers and the city of Los Angeles"
    sport = th.pick_for_player(words, tags=("los angeles lakers",))
    place = th.pick_for_player(words, tags=("los angeles",))
    assert th.node_of(sport["picture"]) == "nba"
    assert th.node_of(place["picture"]) == "california"


# --- the review's findings (§740) ------------------------------------------


def _event(title, query):
    import watch

    return watch.Event(id="watch:2", key="k", label="L", title=title,
                       angle="", query=query, why="", outlets=3,
                       first_seen=0.0, last_seen=0.0)


def test_a_broad_follow_still_wears_the_team_its_headline_names(tree):
    import watch

    _put("nfl")
    _put("philadelphia eagles")
    tile = watch.tile(_event("Eagles sign a veteran quarterback",
                             "Philadelphia Eagles sign veteran quarterback"),
                      ("nfl",), now=0.0).as_dict()
    assert th.node_of(_row(tile)) == "philadelphia eagles"


def test_a_follow_whose_headline_names_nothing_beneath_it_wears_it(tree):
    import watch

    _put("nfl")
    _put("los angeles", facet="world")
    tile = watch.tile(_event("League owners meet in Los Angeles",
                             "NFL owners meeting Los Angeles"),
                      ("nfl",), now=0.0).as_dict()
    assert th.node_of(_row(tile)) == "nfl"


def test_a_moved_tile_never_blanks_one_higher_on_the_page(tree):
    # A Lakers story borrows nba; two Celtics stories share the Celtics'
    # one picture. The second Celtics story moves up the branch - but the
    # Lakers story above it keeps nba, and the mover takes the next.
    _put("boston celtics")
    _put("nba")
    _put("basketball")
    tiles = [_tile("nba", "lakers story", borrowed=True),
             _tile("boston celtics", "celtics one"),
             _tile("boston celtics", "celtics two")]
    th.spread(tiles)
    assert [_row(t) for t in tiles] == ["nba", "boston celtics", "basketball"]


def test_pictures_already_on_screen_are_never_handed_out(tree):
    for row in ("nba", "nba#2", "nba#3"):
        _put(row)
    tiles = [_tile("nba", "a"), _tile("nba", "b")]
    th.spread(tiles, taken=("nba",))
    assert [_row(t) for t in tiles] == ["nba#2", "nba#3"]


def test_view_more_sends_its_heads_pictures():
    import pathlib

    html = (pathlib.Path(__file__).resolve().parent.parent
            / "static" / "index.html").read_text()
    assert '"&taken=" + encodeURIComponent(heldPictures(head)' in html
    # The rail's own copy of a tile is never overwritten by View more's.
    assert "if(!myFamTopics[t.id]) myFamTopics[t.id] = t;" in html


def test_taken_is_read_as_row_names_and_capped():
    import app

    assert app._taken_pictures(" nba#2 ,, sports ") == ("nba#2", "sports")
    many = ",".join(f"n{i}" for i in range(100))
    assert len(app._taken_pictures(many)) == app.MAX_TAKEN_PICTURES
