"""§760: the summary-wording trial swaps exactly one instruction, and only
for the length of one call."""
import importlib.util
from pathlib import Path

import script_generator as sg

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "summary_eval", ROOT / "tools" / "summary_eval.py")
summary_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(summary_eval)


def _plan():
    return sg.plan_episode("how does a heat pump work", 1.5, search=False)


def test_todays_wording_is_where_the_tool_expects_it():
    assert summary_eval.CURRENT_RULE in sg.SYSTEM_PROMPT
    assert summary_eval.CURRENT_REQUEST in sg.build_prompt(_plan())


def test_the_candidate_changes_only_the_summarys_instruction():
    before, rules = sg.build_prompt(_plan()), sg.system_prompt()
    with summary_eval.candidate_wording():
        during, during_rules = sg.build_prompt(_plan()), sg.system_prompt()
    assert during == before.replace(summary_eval.CURRENT_REQUEST,
                                    summary_eval.CANDIDATE_REQUEST)
    assert during_rules == rules.replace(summary_eval.CURRENT_RULE,
                                         summary_eval.CANDIDATE_RULE)
    # The owner's length is kept: §747's words, and since §896 characters.
    assert "<<SUMMARY: six to ten words, at most 52 characters>>" in during, "the owner's length is kept"
    assert "at most 52 characters" in summary_eval.CANDIDATE_RULE


def test_nothing_is_left_swapped_afterwards():
    before, rules = sg.build_prompt(_plan()), sg.SYSTEM_PROMPT
    try:
        with summary_eval.candidate_wording():
            raise RuntimeError("a writer failed")
    except RuntimeError:
        pass
    assert sg.build_prompt(_plan()) == before and sg.SYSTEM_PROMPT == rules


def test_the_first_question_is_a_typed_playlist_topic_as_mixes_sends_it():
    from datetime import date

    asked = summary_eval.question(summary_eval.QUESTIONS[0], date(2026, 12, 2))
    assert asked.startswith('Today\'s daily episode of "Trending Stock/Finance", for Wednesday')
