"""§980: "Trail" in the Portland Trail Blazers was read as the verb, so the
score check took out every sentence naming them as a claim about who is ahead.
Two paid runs lost the Celtics episode its opening to it, both ways."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

import live_facts
import score_guard


def _guard(status):
    look = live_facts.LiveLookup(
        "sports", live_facts.FACTS, facts=live_facts.LiveFacts(
            domain="sports", source="BALLDONTLIE scores",
            as_of=datetime.now(timezone.utc), status=status,
            facts=["The Boston Celtics host the Portland Trail Blazers."]))
    return score_guard.ScoreGuard(NS(live=look, query="What's new with the Boston Celtics",
                                     evidence="", packet=None))


@pytest.mark.parametrize("sentence", [
    "The Boston Celtics host the Portland Trail Blazers tonight at 7:30 Eastern.",
    "The Trail Blazers are in Boston on Wednesday.",
])
def test_the_trail_blazers_are_a_name(sentence):
    guard = _guard(live_facts.SCHEDULED)
    assert guard.active
    assert guard.why_not(sentence) == ""


@pytest.mark.parametrize("sentence", [
    "The Trail Blazers trail Boston by six.",
    "The Celtics lead the Trail Blazers.",
    "The Celtics trail the Trail Blazers.",
])
def test_who_is_ahead_is_still_held(sentence):
    assert "who is ahead" in _guard(live_facts.SCHEDULED).why_not(sentence)
