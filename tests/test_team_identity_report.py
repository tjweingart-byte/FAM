"""The read-only count of episodes wearing the wrong team
(tools/team_identity_report.py, docs/team-identity-audit.md)."""
from __future__ import annotations

import importlib.util
import pathlib

import pytest

import categories as C
import thumbnails
import topics as T

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "team_identity_report", ROOT / "tools" / "team_identity_report.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


@pytest.fixture
def tree(monkeypatch):
    """The deployed tree's shape before §1020: a Bears node that "bears" is a
    name for, and no school read first - the fault this tool counts."""
    monkeypatch.setattr(C, "_shared_nicknames", lambda: frozenset())
    monkeypatch.setattr(C, "_school_spans", lambda words: [])
    t = T.category_tree()
    C.apply_seed(t)
    t.owner_add("chicago bears", "nfl", "test")
    t.owner_alias("bears", "chicago bears", "test")
    held = thumbnails.store()
    for node in ("sports", "nfl", "college sports", "college football", "chicago bears"):
        held.put(thumbnails.Thumb(node, thumbnails.STATUS_APPROVED, facet="sports",
                                  mime="image/png"), b"x")
    thumbnails._bump_generation()
    return t


def _row(query, title="", node=""):
    return {"query": query, "title": title, "category_node": node, "category": ""}


def test_the_incident_is_counted_and_a_real_bears_story_is_not(tree):
    out = R.report([
        _row("California Golden Bears quarterback transfer portal",
             "Cal QB Plans Transfer Portal Entry", "college sports"),
        _row("Chicago Bears sign a new tackle", "", "nfl"),
        _row("Chicago Bears injury report", "", "chicago bears"),
        _row("What moved the bond market today", "", "money"),
    ], tree)
    assert [line[0] for line in out["wrong"]] == ["Cal QB Plans Transfer Portal Entry"]
    assert out["wrong"][0][2] == "chicago bears"
    assert out["check"] == []
    assert out["episodes"] == 4 and out["sports"] == 3
    assert [line[0] for line in out["tagged"]] == ["Cal QB Plans Transfer Portal Entry"]


def test_a_bare_nickname_is_left_for_a_person_to_read(tree):
    out = R.report([_row("Bears win again on Sunday", "", "sports")], tree)
    assert out["wrong"] == []
    # Filed at the facet, the named team is not above it: whatever picture is
    # drawn, nothing here says it is wrong.
    assert out["shared"] == 1


def test_a_school_with_its_nickname_is_known_and_a_pro_team_is_not(tree):
    phrases = R.school_phrases()
    assert {"california golden bears", "golden bears", "baylor bears"} <= phrases
    assert "chicago bears" not in phrases
    assert {"bears", "tigers", "eagles"} <= R.shared_words()
    assert "steelers" not in R.shared_words()
