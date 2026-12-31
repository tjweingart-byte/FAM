"""The sealed invitation opens (PROBLEMS.md §1015, sealed-invitation-plan.md
phase 2): who the envelope opens for, what the server puts on it, and the
page's one storyboard. The motion itself is `tools/smoke_invite.py`.
"""
from __future__ import annotations

import base64
import io
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import link_preview

from test_invite_page_phase1 import DESKTOP, IPHONE, _inviter, world  # noqa: F401
from test_named_invites_1008 import PAGE, _friend, _make, _signed_in

ANDROID = "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"


def _opens(page):
    found = re.search(r'<meta name="fam-invite" content="([^"]*)" data-opens="([01])">', page)
    return found.group(1), found.group(2) == "1"


def test_the_envelope_opens_on_a_phone_and_not_on_a_computer(world):
    _uid, code = _inviter(world)
    made = _make(_signed_in())
    for agent, opens in ((IPHONE, True), (ANDROID, True), (DESKTOP, False)):
        assert _opens(_friend(agent).get(made["link"]).text) == (made["token"], opens)
    # A member's own link opens too, under its own key: it is its own page.
    assert _opens(_friend().get(f"/invite/{code}").text) == (code, True)
    assert _opens(_friend().get("/i/nosuchinvite12345678").text)[1] is True


def test_it_opens_for_a_member_only_while_nobody_has_used_it(world):
    _uid, code = _inviter(world)
    c = _signed_in()
    made = _make(c)
    c.headers["user-agent"] = IPHONE
    assert _opens(c.get(made["link"]).text)[1] is True
    # Walked past the card (`unopened`), so nothing plays behind it.
    assert _opens(c.get(f"/invite/{code}").text)[1] is False
    world.INVITES.named.joined(made["token"], "somebody")
    assert _opens(c.get(made["link"]).text)[1] is False


def test_the_address_is_handwritten_in_the_page_itself(world):
    from PIL import Image

    _inviter(world)
    made = _make(_signed_in())
    page = _friend().get(made["link"]).text
    front = page[page.index('class="part front"'):page.index('class="flap"')]
    data = base64.b64decode(re.search(r"data:image/png;base64,([^\"]+)", front).group(1))
    assert data == link_preview.handwriting("TJ")[0] and len(data) < 8000
    picture = Image.open(io.BytesIO(data)).convert("RGBA")
    inks = {ink[:3] for _n, ink in picture.getcolors(1 << 16) if ink[3]}
    assert inks == {link_preview.WRITING}
    # What it says is the card's to say: the envelope is hidden from a reader.
    assert 'class="part front" aria-hidden="true"' in page
    assert "<!--FAM_INVITE" not in page


def test_the_handwriting_fits_and_falls_back_as_the_picture_does():
    for name in ("", "TJ", "Al", "Christopher Jonathan", "Wwwwwwwwwwwwwwwwwwww"):
        _data, wide, high = link_preview.handwriting(name)
        assert wide <= link_preview.ENVELOPE[0] and high == 44
    assert link_preview.handwriting("李雷") == link_preview.handwriting("")


def test_the_page_waits_for_no_font_and_no_library():
    css = [line for line in PAGE.splitlines() if "fonts.googleapis.com/css2" in line]
    assert len(css) == 2 and 'media="print"' in css[0] and css[1].startswith("<noscript>")
    scripts = re.findall(r"<script src=\"([^\"]+)\"([^>]*)>", PAGE)
    assert scripts == [("/fam-audio.js", " defer")]
    # No player is named by the class that opens it (it once was, and the
    # whole page took a 64-pixel button's width).
    assert 'className = "js opens held"' in PAGE and "js play" not in PAGE


def test_one_storyboard_and_the_plans_numbers():
    root = PAGE[PAGE.index(":root{"):PAGE.index("*{ box-sizing")]
    times = {k: int(v) for k, v in re.findall(r"--([td]-\w+):(\d+)ms;", root)}
    assert times == {"t-in": 0, "d-in": 450, "t-seal": 500, "d-seal": 400, "t-burst": 650,
                     "d-burst": 850, "t-flap": 750, "d-flap": 400, "t-card": 1100, "d-card": 900,
                     "t-over": 1550, "t-drop": 1500, "d-drop": 500, "t-line": 1700, "d-line": 300,
                     "t-cta": 1900, "d-cta": 200, "t-fill": 2100, "d-fill": 1200}
    # The script moves on when the stylesheet's button is full: one clock.
    assert 'ms("--t-fill") + ms("--d-fill") - gone' in PAGE
    assert "prefers-reduced-motion: reduce" in PAGE
