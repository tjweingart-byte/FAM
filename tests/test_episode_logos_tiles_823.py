"""Team logos on tiles (§823, TEAM_LOGOS.md step 5).

The owner, 12.9: "The logos shouldn't populate the rails or replace the
episode thumbnails" - a tile's logos are a badge on its own picture, bottom
left over its subject chip, never a picture and never a tile of their own.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()


def _fn(name: str, indent: str = "  ") -> str:
    return INDEX.split(f"function {name}(", 1)[1].split(f"\n{indent}}}\n", 1)[0]


def test_the_picture_is_untouched_and_the_logos_sit_over_it():
    """`seedThumbOpen` still draws the episode's own picture; the logos are
    added beside it, never in its place."""
    thumb = _fn("seedThumbOpen")
    assert "t.thumb" in thumb and "logos" not in thumb


def test_every_tile_draws_its_corner_once_with_logos_over_the_chip():
    corner = _fn("seedCornerHTML")
    # The logos first, the subject chip under them, in one stack.
    assert re.search(r"tileLogosHTML\(t, \"seed-logos\"\)", corner)
    assert corner.index("logos") < corner.index("seed-tag")
    # The rail, View more and the welcome samples all draw it; no tile
    # draws its chip on its own any more.
    # DailyFAM's rail and its full view draw the logos only: their subject
    # is a line under the picture (§831, `seedTopicHTML`).
    assert INDEX.count('+ seedCornerHTML(t, "")') == 2
    assert INDEX.count("+ seedCornerHTML(ep, tag)") == 1
    assert INDEX.count('<span class="seed-tag">') == 1
    css = INDEX.split(".seed-corner{", 1)[1].split("}", 1)[0]
    assert "flex-direction:column" in css and "position:absolute" in css


def test_a_tile_with_no_logos_draws_what_it_did():
    logos = _fn("tileLogosHTML")
    assert 'if(!list.length) return "";' in logos
    corner = _fn("seedCornerHTML")
    assert 'if(!logos && !tag) return "";' in corner


def test_explore_and_the_catalogue_wear_a_corner_pair():
    explore = _fn("exploreCardHTML")
    assert 'tileLogosHTML(ep, "corner-logos")' in explore
    row = _fn("myFamSearchRow")
    assert 'tileLogosHTML(ep, "corner-logos")' in row
    assert ".corner-logos{ position:absolute; left:1px; bottom:1px;" in INDEX


def test_no_rail_is_made_of_logos():
    """Nothing builds a tile out of a logo: `logos` is only ever read into a
    badge row, never into a tile's picture (`thumb`) or a rail's topics."""
    assert not re.search(r"thumb\s*[:=][^;\n]*logos", INDEX)
    assert not re.search(r"topics\.push\([^)]*logo", INDEX)
