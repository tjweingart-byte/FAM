"""Sign-up and sign-in motion, round four: the app's picks (PROBLEMS.md §723).

The owner chose 6B 7B 8A 9B 10A 11B 12A from the sign-up motion deck. These
pin that each is wired where it belongs, that every new duration stays inside
the motion rule's 450 ms, and that all of it goes through `Motion.on()` - so
reduced motion turns it off - without a browser. `tools/smoke_preview.py`
and the deck's probe drive them for real.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def _module() -> str:
    start = HTML.index("var SignupMotion = (function(){")
    end = HTML.index("})();", start)
    return HTML[start:end]


def test_new_duration_tokens_stay_inside_the_motion_rule():
    start = HTML.index("/* Sign-up, round four (§723)")
    block = HTML[start:HTML.index("--dur-gather-stagger", start) + 40]
    values = [int(v) for v in re.findall(r"--dur-[a-z-]+:(\d+)ms", block)]
    assert len(values) == 9, values
    assert max(values) <= 450, values


def test_every_movement_asks_motion_first():
    mod = _module()
    # Each exported mover returns early unless Motion.on() says it may move.
    for name in ("clock", "sampleIn", "digit", "tick", "open", "said", "letters",
                 "pop", "rise", "joinList", "gather"):
        body = mod[mod.index("function " + name + "("):]
        body = body[:body.index("\n    }\n")]
        assert "M.on()" in body, f"{name} moves without asking Motion.on()"
    # `wrong` always draws the line (it is the message, not decoration) but
    # only animates it when motion is on.
    wrong = mod[mod.index("function wrong("):]
    wrong = wrong[:wrong.index("\n    }\n")]
    assert "if(!M.on()) return;" in wrong
    assert wrong.index("host.appendChild(line)") < wrong.index("if(!M.on()) return;")


def test_each_pick_is_wired_where_it_belongs():
    # 6B: the welcome clock, held under a finger.
    assert "SignupMotion.clock(bar, WELCOME_TURN_MS" in HTML
    assert 'onpointerdown="holdWelcomeClock(true)"' in HTML
    assert "setInterval(function(){\n            if(!document.getElementById(\"screen-welcome\")" not in HTML
    # 7B: the line under the wrong field, for sign-in, reset and set-password.
    assert HTML.count("SignupMotion.wrong(") >= 3
    # 8A: one real input under the boxes; pasted separators are read.
    assert 'id="resetCodeBoxes"' in HTML and 'class="code-input" id="resetCode"' in HTML
    assert 'input.value.replace(/\\D/g, "").slice(0, 6)' in HTML
    assert 'maxlength="6" placeholder="123456"' not in HTML
    # 9B: said on a match, never red while typing.
    assert 'id="passwordFirstMatch"' in HTML and "function drawPasswordMatch()" in HTML
    # 10A: the card is the first run's only, drawn from the fields.
    assert re.search(r'class="id-card" id="identityCard" data-first-run', HTML)
    assert "paintIdentityCard(true);" in HTML
    # 11B: taps that change what is followed animate; opening the screen does not.
    assert HTML.count("renderPickedSummary(true);") == 6
    assert "if(moved) SignupMotion.joinList(before, beforeN);" in HTML
    # 12A: the gather starts on the same frame as the hand-off.
    fin = HTML[HTML.index("  function finishIntro(){"):]
    fin = fin[:fin.index("\n  }\n")]
    assert fin.index("SignupMotion.gather();") < fin.index("finishEntry();")


def test_the_identity_card_never_invents_a_person():
    paint = HTML[HTML.index("  function paintIdentityCard(quiet){"):]
    paint = paint[:paint.index("\n  }\n")]
    for field in ("identityName", "identityHandle", "identityPlace"):
        assert field in paint
    # Nothing but the fields and the chosen picture: no sample names.
    assert not re.search(r"Sam|Rivera|example", paint)
