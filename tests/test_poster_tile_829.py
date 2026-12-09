"""DailyFAM's tile is a poster (§829).

The owner, 12.9: "Build option 1, have it fade out a little less, and keep
the three dots and the save in the top right. Also, make sure theres not
empty space at the bottom." Then: the picture stops where the words start,
at 4:3, fading lightly into the card; the words sit on the card under it.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()


def _rule(selector: str) -> str:
    m = re.search(r"(?m)^\s*" + re.escape(selector) + r"\{([^}]*)\}", INDEX)
    assert m, selector
    return m.group(1)


def test_the_picture_stops_where_the_words_start():
    """The owner, 12.9: "The thumbnail shouldn't go all the way to the
    bottom. It should still stop before the words start." The picture is a
    block above the words at 4:3, never laid over the whole card."""
    card = _rule(".feed-rail .seed-card, .sec-grid .seed-card")
    assert "flex-direction:column" in card and "justify-content" not in card
    thumb = _rule(".feed-rail .seed-card .seed-thumb, .sec-grid .seed-card .seed-thumb")
    assert "position:relative" in thumb and "inset:0" not in thumb
    assert "aspect-ratio:4/3" in thumb
    # No empty space at the bottom: a card the rail stretches gives the
    # extra height to its picture, which grows but never shrinks.
    assert "flex:1 0 auto" in thumb
    body = _rule(".feed-rail .seed-card-body, .sec-grid .seed-card-body")
    assert "gradient" not in body


def test_the_fade_is_light_and_never_solid():
    fade = _rule(".feed-rail .seed-card .seed-thumb::after, .sec-grid .seed-card .seed-thumb::after")
    alphas = [float(a) for a in re.findall(r"rgba\(30,26,36,([0-9.]+)\)", fade)]
    assert alphas and alphas[0] == 0 and max(alphas) < 0.8, alphas
    assert "pointer-events:none" in fade


def test_save_and_the_three_dots_stay_top_right():
    acts = _rule(".seed-acts")
    assert "top:6px" in acts and "right:6px" in acts
    # Nothing of the poster moves them, and the chip keeps clear of them.
    assert ".feed-rail .seed-acts" not in INDEX
    corner = _rule(".feed-rail .seed-thumb .seed-corner, .sec-grid .seed-thumb .seed-corner")
    assert "top:8px" in corner and "max-width:calc(100% - 76px)" in corner


def test_same_markup_so_every_tap_still_lands():
    """The poster is CSS only: the rail still draws picture, save, dots and
    corner inside `.seed-thumb`, then the words in `.seed-card-body`."""
    rail = INDEX.split("+ sec.topics.map(function(t){", 1)[1].split("}).join(", 1)[0]
    order = ["seedThumbOpen(t)", "seedActsHtml(t)", "seedCornerHTML(t, tag)",
             "seed-card-body", "seedTitleHTML(", "seedBecauseHTML(t)", "seedHook("]
    at = [rail.index(s) for s in order]
    assert at == sorted(at)
