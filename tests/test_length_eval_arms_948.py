"""`tools/length_eval.py`'s search, Go Deeper and hard-name arms (PROBLEMS.md
§948, Phase 6), with a fake writer: no key, no model."""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import length_eval as E  # noqa: E402


class _Writer:
    """Writes a fixed script; learns a SAY line for a hard name."""

    def __init__(self, script, say=()):
        self.script, self.say, self.plans = script, say, []

    async def stream_sentences(self, plan, notes):
        self.plans.append(plan)
        notes.pronunciations = tuple(self.say)
        notes.thread = "how the vote was counted"
        for sentence in self.script:
            yield sentence


GOOD = ["The Fed held rates at 4.5% on Wednesday.", "Inflation is still above target.",
        "The next meeting is on March 18."]


def test_a_search_is_written_at_its_length_then_its_go_deeper():
    gen = _Writer(GOOD)
    row = asyncio.run(E.search_one(gen, "why did the fed hold", 1))
    assert row["close_last"] and not row["contract"] and row["voice_residue"] == 0
    deeper = row["go_deeper"]
    assert deeper["question"] == "how the vote was counted"
    assert gen.plans[1].context == "why did the fed hold"
    assert gen.plans[1].heard == " ".join(GOOD), "the Go Deeper reads its parent"
    longer = asyncio.run(E.search_one(_Writer(GOOD), "why did the fed hold", 3))
    assert "go_deeper" not in longer, "one Go Deeper a question, after the shortest"


def test_an_ending_that_asks_is_not_a_close_said_last():
    row = asyncio.run(E.search_one(_Writer(GOOD[:2] + ["Will they cut in March?"]), "q", 1.5))
    assert not row["close_last"] and "close_question" in row["contract"]


def test_a_hard_name_is_learned_and_never_voiced():
    good = asyncio.run(E.search_one(
        _Writer(["Sélestat is in Alsace.", "It has a famous library."],
                say=[("Sélestat", "say-lay-stah")]), "What's new in Sélestat", 1.5,
        name="Sélestat"))
    assert good["say"]["learned"] and not good["say"]["voiced"]
    bad = asyncio.run(E.search_one(
        _Writer(["SAY: Selestat = say-lay-stah.", "It has a library."]),
        "What's new in Sélestat", 1.5, name="Sélestat"))
    assert not bad["say"]["learned"] and bad["say"]["voiced"]
    assert "go_deeper" not in good


def test_the_report_counts_every_arm():
    rows = [asyncio.run(E.search_one(_Writer(GOOD), "q", 1)),
            {"arm": "search", "question": "broken", "minutes": 3, "error": "Boom"}]
    text = "\n".join(E.search_report(rows))
    assert "close said last: 2 of 2" in text
    assert "go deeper" in text and "failed: Boom" in text


def test_the_hard_names_are_the_plans():
    assert [n for n, _ in E.HARD_NAMES] == ["Sélestat", "Sagapolutele", "Nguyen",
                                             "Draisaitl", "Wojciechowska", "Khan Younis"]
    assert E.SEARCH_MINUTES == (1, 1.5, 3)


def test_the_weekly_audit_is_markdown_to_paste():
    import script_audit

    rows = [{"type": "search", "key": "k" * 64, "query": "q", "created": 1,
             "audit": script_audit.audit_script(["The vote was close.", "Will they cut?"]),
             "notices": {"close_lost": 1}}]
    report = script_audit.summarise(rows)
    report["days"] = 7
    report["length"] = {"types": {"search": {"episodes": 1, "seconds": {"median": 61.0, "p90": 61.0},
                                             "tail_seconds": {"median": 1.4}, "over_cap": 0.0}}}
    text = script_audit.weekly(report, {"search": {"listen_opened": {
        "yes": 1, "answered": 2, "share": 0.5}}}, day="2026-12-21")
    assert text.startswith("### Weekly script audit, 2026-12-21")
    assert "| search | 1 | 0 | 0 | 0 | close_question 1 | 1 |" in text
    assert "- search: opened 50% (2)" in text
    assert "| search | 1 | 61.0 | 61.0 | 1.4 | 0% |" in text


def test_only_and_skip_count_hard_names_too():
    import pathlib

    src = pathlib.Path(__file__).resolve().parent.parent.joinpath("tools", "length_eval.py").read_text()
    assert "names = list(HARD_NAMES)[args.skip:]" in src
    assert "names[:args.only] if args.only else names" in src
