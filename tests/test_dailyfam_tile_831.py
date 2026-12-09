"""DailyFAM's tile is a poster (§831).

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


def test_the_picture_is_a_set_size_above_the_words():
    """The owner, 12.9: "The thumbnail shouldn't go all the way to the
    bottom" and "The thumbnail pictures should have a set size". 4:3, never
    grown by the rail's stretch, never laid over the card."""
    card = _rule(".feed-rail .seed-card, .sec-grid .seed-card")
    assert "flex-direction:column" in card
    thumb = _rule(".feed-rail .seed-card .seed-thumb, .sec-grid .seed-card .seed-thumb")
    assert "aspect-ratio:4/3" in thumb and "flex:none" in thumb and "inset:0" not in thumb
    # No empty space: a card ends at its words, never stretched to its
    # tallest neighbour.
    assert "align-items:flex-start" in _rule(".feed-rail:has(.seed-card)")
    body = _rule(".feed-rail .seed-card-body, .sec-grid .seed-card-body")
    assert "gradient" not in body and "flex:1" not in body


def test_the_subject_is_a_line_under_the_picture_and_faces_bottom_right():
    """"The topic should be in the format of the screenshot, not in the top
    left or covering the thumbnail at all"; "The accounts of people that
    listened should be in the bottom right"."""
    assert INDEX.count("+ seedTopicHTML(tag)") == 2
    assert INDEX.count('+ seedCornerHTML(t, "")') == 2
    topic = _rule(".seed-topic")
    assert "Geist Mono" in topic and "uppercase" in topic
    faces = _rule(".feed-rail .seed-thumb.has-friends .seed-friends, "
                  ".sec-grid .seed-thumb.has-friends .seed-friends")
    assert "bottom:8px" in faces
    assert "right:8px" in _rule(".seed-card .seed-friends")


def test_the_fade_is_light_and_never_solid():
    fade = _rule(".feed-rail .seed-card .seed-thumb::after, .sec-grid .seed-card .seed-thumb::after")
    alphas = [float(a) for a in re.findall(r"rgba\(30,26,36,([0-9.]+)\)", fade)]
    assert alphas and alphas[0] == 0 and max(alphas) < 0.8, alphas
    assert "pointer-events:none" in fade


def test_save_and_the_three_dots_stay_top_right():
    acts = _rule(".seed-acts")
    assert "top:6px" in acts and "right:6px" in acts
    # Nothing of the new tile moves them.
    assert ".feed-rail .seed-acts" not in INDEX


def test_same_markup_so_every_tap_still_lands():
    """The rail still draws picture, save, dots and logos inside
    `.seed-thumb`, then the subject and the words in `.seed-card-body`."""
    rail = INDEX.split("+ sec.topics.map(function(t){", 1)[1].split("}).join(", 1)[0]
    order = ["seedThumbOpen(t)", "seedActsHtml(t)", 'seedCornerHTML(t, "")',
             "seed-card-body", "seedTopicHTML(tag)", "seedTitleHTML(", "seedBecauseHTML(t)", "seedHook("]
    at = [rail.index(s) for s in order]
    assert at == sorted(at)


def test_the_whole_sentence_shows_capitalised_under_the_title():
    """The owner, 12.9: "the whole descriptive sentence should be visible
    (and right under the title). Also, capitalize the first letter of those
    sentences." No clamp on these cards, a short line the server could only
    cut with an ellipsis gives way to the whole angle, and the first letter
    is a capital."""
    why = _rule(".feed-rail .seed-why, .sec-grid .seed-why")
    assert "-webkit-line-clamp:unset" in why and "margin-top:auto" not in why
    hook = INDEX.split("function seedHook(", 1)[1].split("\n  }\n", 1)[0]
    assert "/" + "\\" + "u2026$/.test(line)" in hook and "line = topic.angle" in hook
    assert hook.count("capFirst(") == 2
    cap = INDEX.split("function capFirst(", 1)[1].split("\n  }\n", 1)[0]
    assert "toUpperCase()" in cap


def test_cards_are_a_little_wider():
    """"They can be a little wider so the thumbnail looks bigger.\""""
    rules = re.findall(r"(?m)^\s*\.feed-rail \.seed-card\{([^}]*)\}", INDEX)
    widths = [int(w) for r in rules for w in re.findall(r"(?<![-\w])width:(\d+)px", r)]
    # The later rule wins: the last width is the card's.
    assert widths and widths[-1] > 150, widths
