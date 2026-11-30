"""§709: the Episode quality page read against the house standard.

Pinned here:

* the report carries what the house examples (`examples/*.txt`) score on
  the same code measures, so a node's story flow is read against that and
  not against 1.00;
* story flow still tells the house examples from the drafts that were
  rewritten (`examples/candidates/pairs`): a rewording that lifts both and
  narrows the gap is a worse measure, however green it makes the page;
* code storytelling only checks the ending, so it never moves Overall -
  only a trusted grade of it does;
* the report gives the same means by story shape, by writer and effort, and
  by length, beside the origins, and the writer's effort is recorded.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import episode_quality as Q  # noqa: E402
import script_generator as G  # noqa: E402
from script_generator import ScriptGenerator, ScriptNotes, plan_episode  # noqa: E402


def K(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


TREE = {"nfl": ["american football", "sports"], "american football": ["sports"],
        "sports": []}


def _report(**kw):
    return Q.report(resolve=lambda words: words if words in TREE else "",
                    ancestors=lambda node: TREE.get(node, []),
                    label_of=lambda node: node.title(), **kw)


TOLD = ["The Eagles beat Dallas twenty-four to ten on Sunday night in Philadelphia.",
        "It turned in the third quarter, because Jalen Hurts kept the ball on fourth down.",
        "Dallas had loaded the box, so Saquon Barkley found the edge for forty yards.",
        "That drive put Philadelphia two games clear in the NFC East."]


def _notes(**fields):
    notes = ScriptNotes()
    notes.structure = "sports_recap"
    notes.word_budget = 120
    notes.writer_model = "claude-haiku-5-5"
    notes.writer_effort = "medium"
    notes.category = "nfl"
    for name, value in fields.items():
        setattr(notes, name, value)
    return notes


# --- the house standard ------------------------------------------------------------


def test_the_house_examples_are_scored_on_the_same_measures():
    house = Q.house_benchmark()
    count = len([n for n in os.listdir(os.path.join(ROOT, "examples")) if n.endswith(".txt")])
    assert house["examples"] == count >= 5
    flow = house["scores"]["flow"]
    # The standard the page reads flow against is well short of 1.00 -
    # which is the point of showing it.
    assert 0.5 <= flow < 0.95
    assert house["min"]["flow"] <= flow
    # No evidence travels with an example, so information has nothing to go on.
    assert house["scores"]["information"] is None


def test_a_folder_that_is_missing_or_empty_is_a_benchmark_of_nothing(tmp_path):
    assert Q.house_benchmark(str(tmp_path / "nowhere"))["examples"] == 0
    (tmp_path / "one.txt").write_text("a question with no script")
    assert Q.house_benchmark(str(tmp_path))["examples"] == 0


def test_the_report_carries_the_house_row():
    Q.note(K("h1"), 1000, "eagles cowboys", 1, "search", TOLD, _notes())
    r = _report()
    assert r["house"] == Q.house_benchmark()
    assert r["code_not_in_overall"] == ["storytelling"]
    # Even with nothing written yet.
    Q.clear()
    assert _report()["house"]["examples"] >= 5


def _pairs():
    folder = os.path.join(ROOT, "examples", "candidates", "pairs")
    out = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith(".txt"):
            continue
        text = open(os.path.join(folder, name), encoding="utf-8").read()
        before = text.split("BEFORE:")[1].split("AFTER:")[0]
        out.append(Q.house_sentences(before))
    return out


def test_story_flow_still_tells_the_house_from_the_drafts():
    """§709 tried widening the joins flow counts (more cause and contrast
    words; openers that point back). Each lifted the drafts with the
    examples and narrowed the gap, +0.22 to +0.09 and +0.05. This holds the
    gap the measure has now."""
    drafts = _pairs()
    if not drafts:
        pytest.skip("no drafts kept in examples/candidates/pairs to compare against")
    house = Q.house_benchmark()["scores"]["flow"]
    drafted = sum(Q.measure(d)["scores"]["flow"] for d in drafts) / len(drafts)
    assert house - drafted >= 0.15


# --- storytelling's code score is an ending check ------------------------------------


def test_code_storytelling_never_moves_overall():
    ending = TOLD + ["So, to sum up, the Eagles won and Dallas lost."]
    clean = TOLD + ["Barkley finished with a hundred and forty yards in Philadelphia."]
    Q.note(K("e1"), 1000, "eagles cowboys", 1, "search", clean, _notes())
    Q.note(K("e2"), 1001, "eagles cowboys", 1, "prefetch", ending, _notes())
    origins = _report()["breakdowns"]["origin"]
    # Shown, and lower where the ending recaps ...
    assert origins["prefetch"]["code"]["storytelling"] < origins["search"]["code"]["storytelling"]
    # ... but Overall is the mean of the other five.
    for origin, script in (("search", clean), ("prefetch", ending)):
        scores = Q.measure(script, "eagles cowboys", "", 120)["scores"]
        five = [v for m, v in scores.items() if m != "storytelling" and v is not None]
        assert origins[origin]["overall"] == pytest.approx(sum(five) / len(five), abs=2e-3)


def test_a_trusted_storytelling_grade_does_move_overall(monkeypatch):
    monkeypatch.setattr(Q, "CALIBRATION_MIN", 2)
    for i in range(2):
        Q.note(K(f"t{i}"), 1000 + i, "eagles cowboys", 1, "search", TOLD, _notes())
    before = {n["node"]: n for n in _report()["nodes"]}["nfl"]["overall"]
    for i in range(2):
        grade = {"storytelling": {"score": 1, "quote": TOLD[0], "reason": "r"}}
        Q.store().set_grade(K(f"t{i}"), 1000 + i, grade, "m", 0.01)
        assert Q.label(f"{K(f't{i}')}.{1000 + i}", "storytelling", 1)
    r = _report()
    assert r["calibration"]["storytelling"]["trusted"] is True
    assert {n["node"]: n for n in r["nodes"]}["nfl"]["overall"] < before


# --- side by side ------------------------------------------------------------------


def test_the_means_are_given_by_shape_writer_and_length():
    Q.note(K("b1"), 1000, "eagles cowboys", 1, "search", TOLD, _notes())
    Q.note(K("b2"), 1001, "eagles cowboys", 3, "dailyfam", TOLD,
           _notes(structure="", writer_effort="low"))
    Q.note(K("b3"), 1002, "eagles cowboys", 1, "search", TOLD,
           _notes(writer_model="", writer_effort=""))
    r = _report()
    by = r["breakdowns"]
    assert set(by) == set(Q.BREAKDOWNS) == set(r["breakdown_labels"])
    assert by["origin"] == r["origins"]
    assert {k: v["episodes"] for k, v in by["structure"].items()} == {
        "sports_recap": 2, "general": 1}
    assert set(by["writer"]) == {"claude-haiku-5-5, medium", "claude-haiku-5-5, low",
                                 "not recorded"}
    assert {k: v["episodes"] for k, v in by["minutes"].items()} == {"1 min": 2, "3 min": 1}
    assert Q.store().get(K("b2"), 1001)["writer_effort"] == "low"


def test_a_batched_writer_records_its_effort(monkeypatch):
    plan = plan_episode("did the fed hold rates", 2, search=False)
    gen = ScriptGenerator.__new__(ScriptGenerator)
    notes = ScriptNotes()
    msg = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="The Fed held rates on Wednesday. "
                                 "<<TITLE: The Fed Holds>>")],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                              cache_creation_input_tokens=0, cache_read_input_tokens=0),
        stop_reason="end_turn", model="claude-haiku-5-5")
    gen.sentences_from_message(plan, notes, msg)
    assert notes.writer_model == "claude-haiku-5-5"
    assert notes.writer_effort == G.writer_for(notes)[1] != ""


def test_a_streamed_writer_records_the_effort_it_asked_for():
    """The stream reads it from the request it sent, as it reads the model."""
    source = open(os.path.join(ROOT, "script_generator.py"), encoding="utf-8").read()
    at = source.index("notes.writer_model = model   # for the quality record (§309)")
    assert re.search(r'notes\.writer_effort = str\(\s*\(request\.get\("output_config"\)',
                     source[at:at + 300])


def test_the_admin_page_reads_against_the_house_row():
    page = open(os.path.join(ROOT, "admin_ui", "tracker.html"), encoding="utf-8").read()
    assert "house examples" in page and "d.house" in page
    for name in Q.BREAKDOWNS:
        assert f'data-qby="{name}"' in page
    assert "ending check" in page and "code_not_in_overall" in page
