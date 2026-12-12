"""A followed playlist topic's daily episode is its top five (PROBLEMS.md §877).

The owner, 12.12: "Each category in the myFAM page should have one episode at
the top everyday that has the top 5 stories in that topic. This should be 1
minute and 30 seconds total, and should briefly cover all five."
"""
from __future__ import annotations

import episode_length as L
import length_planner
import mixes as M
from episode_length import Beat
from script_generator import content_length_blocks, plan_episode

DAY = "Saturday, December 12, 2026"


def _prompt(topic_id: str) -> str:
    return M.daily_prompt(M.followed_item(topic_id)).replace(M.DAILY_DATE, DAY)


def _beats(n: int) -> dict:
    return {f"b{i}": Beat(f"b{i}", f"story {i}", "why", 1 if i == 1 else 2,
                          "new", "complex") for i in range(1, n + 1)}


def test_a_followed_subject_asks_for_its_top_five():
    for tid in ("f:nfl", "f:nfl~Eagles"):
        words = _prompt(tid)
        assert "top five stories" in words
        assert M.is_roundup(words)
        assert L.kind_for("dailyfam", words) == L.ROUNDUP


def test_a_typed_topic_is_never_a_top_five():
    typed = M.daily_prompt(M.custom_item("a stoic quote")).replace(M.DAILY_DATE, DAY)
    assert not M.is_roundup(typed)
    assert not M.is_roundup("what are the top five stories in the NFL")


def test_only_a_dailyfam_episode_becomes_a_top_five():
    words = _prompt("f:nfl")
    assert L.kind_for("myfam", words) == "myfam"
    assert L.kind_for("dailyfam", "The latest on NFL as of " + DAY + ".") == "dailyfam"


def test_the_existing_parsers_still_read_the_prompt():
    # The web's composedSubject, the categorizer and the edition cache read
    # "The latest on X as of <date>"; the change is in the ending only.
    import cache
    from agents import categorizer

    words = _prompt("f:nfl")
    assert words.startswith("The latest on NFL as of " + DAY)
    assert categorizer._DAILY.match(words)
    assert cache.is_edition_prompt(words)


def test_five_stories_make_a_minute_and_a_half():
    plan = L.decide(L.ROUNDUP, _beats(5), [f"b{i}" for i in range(1, 6)], [])
    assert plan.status == L.STATUS_OK
    assert len(plan.selected) == 5
    assert plan.budget_words == 225
    assert plan.estimated_sec == 90


def test_never_more_than_five():
    plan = L.decide(L.ROUNDUP, _beats(8), [f"b{i}" for i in range(1, 9)], [])
    assert plan.selected[0] == "b1"
    assert len(plan.selected) == 5
    assert len(plan.held) == 3
    assert plan.estimated_sec <= 90


def test_fewer_stories_are_told_short_never_padded():
    plan = L.decide(L.ROUNDUP, _beats(2), ["b1", "b2"], [], widened=True)
    assert plan.status == L.STATUS_INSUFFICIENT
    assert plan.selected == ["b1", "b2"]
    assert plan.budget_words < plan.floor_words


def test_apply_mode_makes_the_plan_a_top_five():
    plan = L.apply_mode(plan_episode(_prompt("f:nfl"), 1.5), "dailyfam")
    assert plan.length_kind == L.ROUNDUP
    assert plan.minutes == 1.5          # the key's minutes are untouched


def test_the_planner_and_the_writer_are_told():
    plan = L.apply_mode(plan_episode(_prompt("f:nfl"), 1.5), "dailyfam")
    asked = length_planner.build_prompt(plan)
    assert "daily top five" in asked and "at most 5" in asked
    body, _finish, _time = content_length_blocks(
        __import__("dataclasses").replace(plan, length_mode="content_driven_open"))
    assert "daily top five" in body
    decided = L.decide(L.ROUNDUP, _beats(5), [f"b{i}" for i in range(1, 6)], [])
    body, _finish, _time = content_length_blocks(
        __import__("dataclasses").replace(plan, length_plan=decided))
    assert "daily top five" in body and "story 5" in body


def test_an_ordinary_dailyfam_plan_is_unchanged():
    plan = L.apply_mode(plan_episode("The latest on NFL as of " + DAY + ".", 1.5),
                        "dailyfam")
    assert plan.length_kind == "dailyfam"
    assert "daily top five" not in length_planner.build_prompt(plan)
