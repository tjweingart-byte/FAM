"""§896: every topic in the picker wears a drawing of its own, chosen by the
server (`subject_icons`), drawn alike by both clients; grey until picked, then the gradient (§897); the +
in one column and a real three-state button; no repeated tab label.

The owner, over the News tab: "This still doesn't feel like a finished
product. It looks like a place holder." Plan: docs/picker-icons.md.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import subject_icons as si  # noqa: E402
from subject_icons_table import trees  # noqa: E402

HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
DOOR = (ROOT / "ios" / "FAM" / "FAM" / "Views" / "Door.swift").read_text(encoding="utf-8")
SWIFT_ICONS = (ROOT / "ios" / "FAM" / "FAM" / "SubjectIcons.swift").read_text(encoding="utf-8")
API = (ROOT / "ios" / "FAM" / "FAM" / "API.swift").read_text(encoding="utf-8")


def _cat_icons() -> set:
    block = re.search(r"var CAT_ICONS = \{(.*?)\n\s*\};", HTML, re.S).group(1)
    return set(re.findall(r'^\s*"?([a-z0-9-]+)"?\s*:', block, re.M))


def _fn(name):
    return HTML.split("function " + name + "(", 1)[1].split("\n    }\n", 1)[0]


# --- the server's choice -----------------------------------------------------

def test_every_drawing_named_is_one_both_clients_can_draw():
    named = set(si.NAMED.values()) | {g for _, g in si.RULES} | set(si.WORLDS.values())
    assert named <= si.GLYPHS
    assert si.GLYPHS <= _cat_icons()
    swift = set(re.search(r"static let names: Set<String> = \[(.*?)\]", SWIFT_ICONS).group(1)
                .replace('"', "").replace(" ", "").split(","))
    assert si.GLYPHS <= swift


def test_every_heading_of_both_vocabularies_is_chosen_not_defaulted():
    """No heading falls through to its tab's drawing: each is named by hand
    or by a pattern, so each was a decision."""
    for name, tree in trees().items():
        for w in tree["worlds"]:
            for sub in w["subtopics"]:
                assert si._own(sub["label"], w["id"]), (name, w["id"], sub["label"])


def test_every_entry_in_both_trees_wears_a_drawing():
    count = 0
    for tree in trees().values():
        for w in tree["worlds"]:
            for sub in w["subtopics"]:
                assert sub["icon"] in si.GLYPHS
                for m in sub["more"]:
                    assert m["icon"] in si.GLYPHS, m
                    count += 1
    assert count > 900


def test_headings_on_one_tab_are_told_apart():
    """Within a tab, each heading its own drawing; the NBA and the WNBA are
    both basketball, and both wear their league's mark over it."""
    for name, tree in trees().items():
        for w in tree["worlds"]:
            dup = {g: n for g, n in Counter(s["icon"] for s in w["subtopics"]).items() if n > 1}
            assert dup in ({}, {"basketball": 2}), (name, w["id"], dup)


def test_the_regions_draw_their_own_map():
    # The owner, 2026-12-16: "Accept the region lenses as they are."
    for label, glyph in (("Europe", "europe"), ("Africa", "africa"), ("Asia", "asia"),
                         ("Americas", "americas"), ("Middle East", "mideast"),
                         ("Australia & Pacific", "oceania"), ("Australia Pacific", "oceania")):
        assert si.icon_for(label, (), "world") == glyph


def test_a_child_with_no_drawing_of_its_own_wears_its_parents():
    tree = si.dress_follow_tree({"worlds": [
        {"id": "world", "label": "World", "subtopics": [
            {"label": "Europe", "more": [{"label": "France"}, {"label": "Ukraine war"}]}]},
        {"id": "business", "label": "Business", "subtopics": [
            {"label": "Industries", "more": [{"label": "Airlines & aviation"},
                                             {"label": "Boeing", "under": "Airlines & aviation"}]}]},
    ]})
    europe, industries = tree["worlds"][0]["subtopics"][0], tree["worlds"][1]["subtopics"][0]
    assert [m["icon"] for m in europe["more"]] == ["europe", "swords"]
    assert [m["icon"] for m in industries["more"]] == ["plane", "plane"]


def test_a_teams_name_is_not_its_subject():
    """On the Sports tab only a sport's words are read: a team draws its
    league, whatever its nickname says."""
    for team, league, glyph in (("Carolina Hurricanes", "NHL", "hockey"),
                                ("Tampa Bay Lightning", "NHL", "hockey"),
                                ("Colorado Avalanche", "NHL", "hockey"),
                                ("Houston Rockets", "NBA", "basketball"),
                                ("Oklahoma City Thunder", "NBA", "basketball"),
                                ("Athletics", "MLB", "baseball"),
                                ("Oakland Athletics", "MLB", "baseball")):
        assert si.icon_for(team, (league,), "sports") == glyph, team


def test_patterns_match_whole_words_only():
    """The old client patterns drew a paw for Education ("cat"), a chart for
    Corporate news ("rate"), a ballot for Electric vehicles ("elect")."""
    assert si.icon_for("Educational Outreach", (), "culture") != "paw"
    assert si.icon_for("Corporate Watch", (), "business") != "chart"
    # "Fantasy Novels" is now named (a wand, the category audit); the pattern
    # still reads a novel no tree holds.
    assert si.icon_for("Novels of the Sea", (), "culture") == "book"
    assert si.icon_for("Stomach Flu Outbreaks", (), "health") == "syringe"
    js = HTML.split("var WORD_ICONS", 1)[1].split("];", 1)[0]
    for loose in ("/pet|dog|cat", "|rate|", "/elect|", "|tech/"):
        assert loose not in js, loose


def test_no_faith_wears_anothers_building():
    """Since the category audit (docs/icon-audit.md) each faith has its own
    drawing: none wears a church but the Catholic Church, and none shares
    Religion's praying hands or another faith's sign."""
    faiths = ("Islam", "Judaism", "Hinduism", "Buddhism", "Christianity")
    drawn = [si.icon_for(f, ("Religion",), "culture") for f in faiths]
    assert len(set(drawn)) == len(faiths), drawn
    assert "church" not in drawn and "pray" not in drawn, drawn
    # The owner, 2026-12-16: "Keep the faith glyphs as they are."
    assert dict(zip(faiths, drawn)) == {"Islam": "moon", "Judaism": "star", "Hinduism": "flame",
                                        "Buddhism": "flower", "Christianity": "cross"}
    assert si.icon_for("Catholic Church", ("Christianity",), "culture") == "church"


def test_the_endpoint_and_the_preview_dress_the_tree():
    app = (ROOT / "app.py").read_text()
    body = app.split("async def follow_tree(", 1)[1].split("\n\n\n", 1)[0]
    assert "subject_icons.dress_follow_tree(" in body
    assert "subject_icons.dress_follow_tree(" in (ROOT / "preview" / "build_preview.py").read_text()


# --- the clients --------------------------------------------------------------

def test_both_clients_draw_the_servers_choice_first():
    assert "logoMemo.icons" in _fn("iconFor") and "icons[m.label.toLowerCase()] = m.icon" in HTML
    assert "var icon: String? = nil" in API
    assert "if let named = treeIcons[label.lowercased()]" in DOOR
    # Every drawing in the picker goes through it; the word list is its fallback.
    assert "DoorModel.icon(" not in DOOR and DOOR.count("Self.icon(") == 1


def test_the_drawings_are_credited():
    assert "From Lucide (https://lucide.dev), ISC licence" in HTML
    assert "Natural Earth" in HTML


def test_quiet_until_picked_on_both_clients():
    """§897 (the owner's Mix I) replaced §896's tint per tab: a drawing has
    no box, is grey until picked and takes the FAM gradient once picked; a
    team's logo keeps its colours in both states."""
    assert "data-w" not in _fn("icoHTML") and "--tint" not in HTML
    assert "DoorTint" not in DOOR
    assert '<linearGradient id="obIcoGrad" gradientUnits="userSpaceOnUse"' in HTML
    row = ".ob-row:not(.ob-cell):not(.ob-team)"
    assert row + ' > .ob-ico:not(.ob-logo){ background:none; color:var(--ico-quiet);' in HTML
    assert row + '[aria-pressed="true"] > .ob-ico:not(.ob-logo) svg' in HTML
    assert "stroke:url(#obIcoGrad)" in HTML
    # The picker is dark in either theme (§735): its colours are declared
    # once, with the door's dark palette.
    assert HTML.count("--ico-quiet:") == 1 and "--ico-quiet:#CFC8DE; --ico-g2:#E88FA8;" in HTML
    assert "on ? AnyShapeStyle(DoorIconGradient.picked) : AnyShapeStyle(DoorIconGradient.quiet)" in DOOR
    # No dot anywhere: the colour is the state, not a mark.
    assert "ob-dot" not in HTML


def test_rows_on_a_tab_carry_no_tab_label_and_keep_the_arrows_room():
    row = _fn("rowHTML")
    assert "(o.quiet ? \"\" : '<small>'" in row
    assert 'class="ob-more-slot"' in row
    world = _fn("worldHTML")
    assert "var o = { quiet: true, slot: opens };" in world
    # The arrow is drawn only on a subject with something under it.
    assert 'rowHTML(sub.label, w.label, w.id, "", more.length > 0, o)' in world
    assert ".ob-more-slot{ flex:none; width:40px; margin-left:4px; }" in HTML
    assert "if !quiet {" in DOOR and "} else if opens {" in DOOR


def test_the_check_has_three_states_and_pops_unless_motion_is_reduced():
    assert ".ob-check{ flex:none; position:relative; width:28px; height:28px;" in HTML
    assert ".ob-check .plus{ width:12px; height:12px; stroke:var(--text);" in HTML
    toggle = HTML.split("    function toggle(row){", 1)[1].split("\n    }\n", 1)[0]
    assert 'r.querySelector(".ob-check")' in toggle and "T.codePop" in toggle
    check = DOOR.split("struct DoorCheck", 1)[1].split("\n}\n", 1)[0]
    assert "accessibilityReduceMotion" in check and "guard now, !reduceMotion" in check
    assert ".frame(width: 28, height: 28)" in check
