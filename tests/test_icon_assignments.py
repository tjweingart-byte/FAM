"""The category audit's guard (docs/icon-audit.md, PROBLEMS.md §926).

The owner's screenshot of "Pick what you care about" showed Technology as
the news card, Business & Finance and Stocks & Economy as one chart, and
most of the picked tray as the grid. Every one of those came from a
category with no drawing of its own falling through to a placeholder. This
file fails when that can happen again:

* every category and subtopic of both fixed trees (the seed a fresh
  deployment holds, and production's: seed, migration, additions) has its
  own drawing in `subject_icons.NAMED`, unless its heading holds named
  things (`HOLDS_NAMED_THINGS`: teams, companies, places), which wear a logo
  and then their heading's drawing;
* nothing in a fixed tree resolves to the grid (`apps`) or the news card
  (`news`, which only News itself wears);
* siblings differ: headings on one tab, subjects under one heading, and the
  onboarding catalogue, but for the pairs in `ALLOWED_TWINS` below;
* the onboarding catalogue's drawings are `subject_icons`' and the door's
  tree carries them for both clients.

Building production's tree runs the migration and the additions in a
throwaway database: tens of seconds, once for the module.
"""
from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "tools"))

import subject_icons as si  # noqa: E402
import topics  # noqa: E402

HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")

#: Siblings allowed to share a glyph, each with why. Keyed by the tree, the
#: heading ("" for a tab's headings, then the tab id) and the glyph.
ALLOWED_TWINS = {
    # The seed tree lists two names for one race under Elections And
    # Politics; a ballot box is the only literal drawing either has.
    ("seed", "Elections And Politics", "vote"): {"Presidential Election", "National Elections"},
    # The seed's Healthcare System pairs the two public insurance
    # programmes; both are the card you show at the desk.
    ("seed", "Healthcare System", "passport"): {"Medicare", "Medicaid"},
    # Two basketball leagues on the Sports tab: each wears its league mark
    # first (rule 5), the ball only under a missing mark.
    ("production", "sports", "basketball"): {"NBA", "WNBA"},
}

PLACEHOLDERS = {"apps", "news"}


@pytest.fixture(scope="module")
def fixed():
    from subject_icons_table import fixed_trees

    return fixed_trees()


def _cat_icons() -> set:
    block = re.search(r"var CAT_ICONS = \{(.*?)\n\s*\};", HTML, re.S).group(1)
    return set(re.findall(r'^\s*"?([a-z0-9-]+)"?\s*:', block, re.M))


def _named_thing(sub: dict, m: dict) -> bool:
    return bool(m.get("under") or m.get("league")) or si.norm(sub["label"]) in si.HOLDS_NAMED_THINGS


def _nodes(tree: dict):
    """(tab, heading, entry, is-a-named-thing) for every node; a heading's
    own row has heading ""."""
    for w in tree["worlds"]:
        for sub in w["subtopics"]:
            yield w["id"], "", sub, False
            for m in sub.get("more") or ():
                yield w["id"], sub["label"], m, _named_thing(sub, m)


def test_every_glyph_named_is_drawn_on_both_clients():
    drawn = _cat_icons()
    assert set(si.NAMED.values()) <= si.GLYPHS <= drawn
    swift = (ROOT / "ios" / "FAM" / "FAM" / "SubjectIcons.swift").read_text()
    for g in si.GLYPHS:
        assert f'"{g}"' in swift, g


@pytest.mark.parametrize("which", ["seed", "production"])
def test_every_category_has_its_own_drawing(fixed, which):
    missing = [(tab, head, n["label"]) for tab, head, n, thing in _nodes(fixed[which])
               if not thing and si.norm(n["label"]) not in si.NAMED]
    assert not missing, f"{len(missing)} categories with no drawing of their own: {missing[:20]}"


@pytest.mark.parametrize("which", ["seed", "production"])
def test_nothing_in_the_tree_falls_to_a_placeholder(fixed, which):
    bad = [(tab, head, n["label"], n["icon"]) for tab, head, n, _ in _nodes(fixed[which])
           if n["icon"] in PLACEHOLDERS and si.norm(n["label"]) != "news"]
    assert not bad, bad[:20]
    drawn = _cat_icons()
    assert all(n["icon"] in drawn for _, _, n, _ in _nodes(fixed[which]))


@pytest.mark.parametrize("which", ["seed", "production"])
def test_siblings_differ(fixed, which):
    groups = defaultdict(lambda: defaultdict(set))
    for tab, head, n, thing in _nodes(fixed[which]):
        if thing:
            continue
        groups[head or tab][n["icon"]].add(n["label"])
    twins = []
    for parent, by_glyph in groups.items():
        for glyph, labels in by_glyph.items():
            if len(labels) > 1 and ALLOWED_TWINS.get((which, parent, glyph)) != labels:
                twins.append((parent, glyph, sorted(labels)))
    assert not twins, twins


def test_every_allowed_twin_is_still_needed(fixed):
    for (which, parent, glyph), labels in ALLOWED_TWINS.items():
        tree = fixed[which]
        seen = {n["label"] for tab, head, n, thing in _nodes(tree)
                if (head or tab) == parent and n["icon"] == glyph}
        assert seen == labels, (which, parent, glyph, seen)


def test_the_catalogue_is_drawn_by_subject_icons_and_told_apart():
    drawn = _cat_icons()
    seen = {}
    for item in topics.INTEREST_CATALOGUE:
        assert si.norm(item.label) in si.NAMED, item.label
        assert item.icon == si.icon_for(item.label), (item.label, item.icon)
        assert item.icon in drawn, item.icon
        assert item.icon not in seen, (item.label, seen.get(item.icon), item.icon)
        seen[item.icon] = item.label
    # The screenshot's three, as the owner asked.
    by_id = topics.CATALOGUE_BY_ID
    assert by_id["technology"].icon not in PLACEHOLDERS
    assert by_id["business"].icon != by_id["stocks"].icon


def test_the_door_reads_the_catalogue_icons_from_the_server(fixed):
    icons = fixed["production"]["icons"]
    for item in topics.INTEREST_CATALOGUE:
        assert icons[item.label.lower()] == item.icon
    app = (ROOT / "app.py").read_text()
    body = app.split("async def follow_tree(", 1)[1].split("\n\n\n", 1)[0]
    assert "catalogue=[i.label for i in topics_mod.INTEREST_CATALOGUE]" in body
    logo_of = HTML.split("function logoOf(", 1)[1].split("\n    }\n", 1)[0]
    assert "FOLLOW_TREE.icons" in logo_of
    api = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text()
    assert "var icons: [String: String]? = nil" in api
    door = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "Door.swift").read_text()
    assert "catalogueIcons = t.icons ?? [:]" in door


def test_dance_keeps_the_mirror_ball():
    """The owner, 2026-12-16: "Keep the mirror ball." (Lucide has no dancer.)"""
    assert topics.CATALOGUE_BY_ID["dance"].icon == "disco"
    assert si.icon_for("Dance") == "disco"


def test_typed_topic_pictures_are_drawings():
    import mixes

    drawn = _cat_icons()
    assert set(mixes._ICON_FOR_TAG.values()) <= drawn
    assert {t.icon for t in topics.TOPIC_BANK} <= drawn
    assert topics._icon_for_tags(("no-such-tag",)) in drawn


def test_the_selection_rules_sit_at_the_mapping():
    src = (ROOT / "subject_icons.py").read_text()
    head = src.split("NAMED = {", 1)[0]
    for words in ("Recognition", "literal object", "Siblings differ", "Fallback"):
        assert words in head, words
