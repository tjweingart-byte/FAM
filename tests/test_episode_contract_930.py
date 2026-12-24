"""One contract for every writer (PROBLEMS.md §930, P4.3).

`episode_contract.check` is the one place "consistent" is decided: the browse
revision, the quality record, `script_audit` and `length_eval` all count with
it. No key, no voice.
"""
from __future__ import annotations

import pytest
import episode_contract as C
import episode_length as L
import structured_script


_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def _word(i: int, j: int) -> str:
    return "w" + _LETTERS[i % 26] + _LETTERS[(i // 26) % 26] + _LETTERS[j % 26] + _LETTERS[j // 26]


def _sentence(i: int, words: int = 10) -> str:
    return "Point " + " ".join(_word(i, j) for j in range(words - 1)) + "."


def _clean(kind="myfam"):
    s = L.structure(kind)
    return C.Script(
        lede=[_sentence(1)],
        nut_graf=[_sentence(i) for i in range(2, 2 + s.nut_graf.min_sentences)],
        body=[[_sentence(10)], [_sentence(11)]],
        close=[_sentence(20)])


@pytest.mark.before_ear
def test_a_script_that_holds_every_limit_has_no_violations():
    assert C.check(_clean()) == []


@pytest.mark.before_ear
def test_every_code_is_known_and_counted():
    script = _clean()
    script.close = ["So what happens next?"]
    found = C.check(script)
    assert {v.code for v in found} <= set(C.CODES)
    assert C.codes(found) == {"close_question": 1}


def test_frame_counts_and_words():
    s = L.structure("myfam")
    script = _clean()
    script.lede = [_sentence(i) for i in range(s.lede.max_sentences + 1)]
    codes = C.codes(C.check(script, "myfam"))
    assert codes.get("frame_sentences") == 1


def test_long_sentences_repeats_and_a_recap_are_caught():
    s = L.structure("myfam")
    script = _clean()
    script.body = [[_sentence(30, s.max_sentence_words + 5)]]
    script.close = ["To sum up, the council voted and the plan goes ahead now."]
    codes = C.codes(C.check(script))
    assert codes["long_sentence"] == 1 and codes["recap"] == 1


def test_a_retold_lede_is_a_repeat():
    script = _clean()
    lede = "The city council approved the new harbour budget on Tuesday evening."
    script.lede = [lede]
    script.close = ["The city council approved the new harbour budget on Tuesday, again."]
    assert C.codes(C.check(script)).get("repeat") == 1


def test_an_unterminated_end_and_residue():
    script = C.from_sentences(["It opened at nine.", "Then it stopped at half"])
    codes = C.codes(C.check(script))
    assert codes["unterminated_end"] == 1
    assert "residue" not in C.codes(C.check(C.from_sentences(["It cost $5."])))
    assert C.codes(C.check(C.from_sentences(["It was a | b."])))["residue"] == 1


def test_an_unframed_script_skips_only_the_frame():
    script = C.from_sentences([_sentence(1)] * 1 + [_sentence(i) for i in range(2, 12)])
    assert script.framed is False
    assert C.check(script) == []


def test_prose_is_read_by_its_blank_lines():
    text = "\n\n".join([_sentence(1), " ".join([_sentence(2), _sentence(3)]),
                        _sentence(4), _sentence(5) + "\n<<TITLE: x>>"])
    script = C.from_prose(text)
    assert script.framed and len(script.nut_graf) == 2
    assert script.close == [_sentence(5)]
    assert not C.from_prose("One. Two. Three.").framed


def test_the_browse_revision_asks_from_the_contract():
    """`StructuredStream.violations` is the contract's messages, word for
    word, so the revision and every count agree."""
    stream = structured_script.StructuredStream(L.structure("myfam"))
    stream.feed('{"angle": "a", "lede": "' + _sentence(1) + '", "nut_graf": "'
                + _sentence(2) + " " + _sentence(3) + '", "body_points": [], "body": ["'
                + _sentence(4) + '"], "close": "So what now?"}')
    stream.finish()
    found = C.check(stream.contract_script(), "myfam")
    assert stream.violations() == [v.message for v in found]
    assert "close_question" in C.codes(found)
    assert stream.record()["contract"] == C.codes(found)


def test_script_audit_counts_with_the_contract():
    import sys
    from pathlib import Path

    sys.path.append(str(Path(__file__).resolve().parent.parent / "tools"))
    import script_audit

    audit = script_audit.audit_script(["It opened.", "Was it worth it?"])
    assert audit["contract"] == {"close_question": 1}
