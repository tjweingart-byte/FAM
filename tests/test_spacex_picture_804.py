"""§804, the owner 12.7: "use the aerospace picture for SpaceX episodes".
An episode whose words name SpaceX or Starship wears the approved
`aerospace` picture - on its tile and in the player, whatever its category -
and falls back to the ordinary choice while that picture is not approved."""
from __future__ import annotations

import pytest

import categories as C
import thumbnails as th
import topics as T


@pytest.fixture
def tree():
    t = T.category_tree()
    C.apply_seed(t)
    t.reload()
    th._MEMO.clear()
    th._bump_generation()
    return t


def _put(row_id, status=th.STATUS_APPROVED, facet="tech"):
    th.store().put(th.Thumb(row_id, status, facet=facet, mime="image/png"),
                   b"img-" + row_id.encode())
    th._bump_generation()
    th._MEMO.clear()


@pytest.mark.parametrize("title, category", [
    ("SpaceX Starship completes its first orbital refuelling test", "space technology"),
    ("How SpaceX is bringing the Crew-12 astronauts home", ""),
    ("Starship's next flight, explained", "reusable rockets"),
    ("What SpaceX's IPO would be worth", "stock market"),
])
def test_a_spacex_episode_wears_the_aerospace_picture(tree, title, category):
    for node in ("space technology", "reusable rockets", "tech", "aerospace"):
        _put(node)
    for pick in (th.pick_for_tile(title, ("tech",), category=category),
                 th.pick_for_player(title, category=category)):
        assert pick and pick["node"] == "aerospace", (title, pick)


def test_until_the_picture_is_approved_nothing_changes(tree):
    _put("space technology")
    _put("aerospace", status=th.STATUS_REVIEW)
    pick = th.pick_for_player("SpaceX Starship completes its first orbital "
                              "refuelling test", category="space technology")
    assert pick and pick["node"] == "space technology"


def test_a_word_inside_another_is_not_the_name(tree):
    _put("aerospace")
    assert th.named_picture("spacexplorer weekly", {"aerospace": 1}) == ""
    assert th.named_picture("SpaceX's launch", {"aerospace": 1}) == "aerospace"
    assert th.named_picture("Rocket Lab's launch", {"aerospace": 1}) == ""
