"""The waitlist page's motion: the owner's sign-up picks (1B 2A 3A 4B 5C).

Pinned statically, as the rest of the page's script is: each pick has its
hook where the page draws that moment, the block stands down under the
system's reduced motion, every curve and time is a token on :root, and no
movement is longer than the motion rule's 450 ms.
"""
from __future__ import annotations

import pathlib
import re

PAGE = (pathlib.Path(__file__).resolve().parent.parent / "static" / "waitlist.html").read_text(encoding="utf-8")


def _block() -> str:
    start = PAGE.index("var WaitMotion = (function(){")
    end = PAGE.index("function showLanding(){", start)
    return PAGE[start:end]


def test_each_pick_is_wired_where_its_moment_is_drawn():
    assert "WaitMotion.landing();" in PAGE                       # 1B
    assert 'WaitMotion.joined($("joinBtn"));' in PAGE             # 2A
    assert 'WaitMotion.place($("placeBig")' in PAGE               # 3A
    assert 'WaitMotion.friends($("freeMonthDots"), have);' in PAGE  # 4B
    assert 'WaitMotion.granted($("grantedCard"));' in PAGE         # 5C


def test_joined_is_drawn_only_on_the_servers_yes():
    # In the join's `.then`, never before the request or in its `.catch`.
    then = PAGE.index('api("/api/waitlist/join"')
    catch = PAGE.index(".catch(", then)
    hook = PAGE.index("WaitMotion.joined(")
    assert then < hook < catch


def test_reduced_motion_turns_every_pick_off():
    block = _block()
    assert "prefers-reduced-motion: reduce" in block
    for name in ("words", "joined", "place", "friends", "granted"):
        body = block[block.index("function " + name + "("):]
        body = body[:body.index("\n    }\n")]
        assert "still()" in body, name


def test_curves_and_times_are_tokens():
    root = PAGE[PAGE.index(":root{"):PAGE.index("}", PAGE.index(":root{"))]
    for token in ("--ease-out", "--ease-in", "--ease-in-out", "--dur-word", "--dur-odo",
                  "--dur-land", "--dur-doors", "--dur-rise", "--dur-tick"):
        assert token in root, token
        assert '"' + token + '"' in _block(), token


def test_no_movement_is_longer_than_450ms():
    root = PAGE[PAGE.index(":root{"):PAGE.index("}", PAGE.index(":root{"))]
    for value in re.findall(r"--dur-[a-z-]+:(\d+)ms", root):
        assert int(value) <= 450, value
    for value in re.findall(r'ms\("--dur-[a-z-]+", (\d+)\)', _block()):
        assert int(value) <= 450, value


def test_doors_never_take_a_tap():
    assert re.search(r"\.door\{[^}]*pointer-events:none", PAGE)
    assert 'l.setAttribute("aria-hidden", "true")' in _block()
