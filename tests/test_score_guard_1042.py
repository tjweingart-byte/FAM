"""The score check held good sentences (PROBLEMS.md §1042): a count read as a
score, "have not lost" read as a loss, a shared record read as a level game.
Nothing it was built to hold gets through."""

from __future__ import annotations

import pytest

import live_facts
import score_guard as G
from test_score_guard_259 import failed, guard, scoreboard

BOSTON_WON = scoreboard(live_facts.FINAL, "Boston Celtics beat Chicago Bulls 115 to 100.")


@pytest.mark.parametrize("sentence", [
    # Removed from real scripts, word for word.
    "That is roughly three to five laps on average, and it applies to 2027 only.",
    "The standard distance drops by 15 kilometres, from about 305 to 290, or roughly three to five laps.",
    "From 2027 the FIA starts building a department of 12 to 15 full-time racing stewards.",
    "Front Office Sports reported Thursday that the tour is cutting 20 to 30 employees, with more cuts possible.",
    "The tour says 20 to 30 jobs have gone, and it is betting that taking control of its own media "
    "will bring the money back.",
    # The same shape, with nouns no list had.
    "Ferrari will bring 3 to 4 new parts to Bahrain.",
    "Three to five of the teams could move.",
    "The club wants 12 to 15 people in the department.",
])
def test_a_range_of_things_is_not_a_score(sentence):
    assert G.scores_in(sentence) == []
    assert guard(failed()).mend(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    "The Reds lost 3 to 4.",
    "The Cubs beat the Reds, 3 to 4, thanks to two late runs.",
    "The Reds trail the Cubs 3 to 4 entering extra innings.",
    "It's 3 to 4 entering extra innings.",
    "It is 3 to 4 visitors ahead.",
    "Dallas 10 to 31 losers in Seattle.",
    "Dallas fell 10 to 31 behind three forced turnovers.",
    "Dallas went down 10 to 31 with two costly fumbles.",
    "The score was 17 to 20 before two late field goals.",
    "They finished 17 to 20 after missed kicks.",
    "Houston was ahead 14 to 17 now.",
    "Buffalo 20 to 24 Rams.",
    "The final, 20 to 24, sends the Rams on.",
    "Seattle scored first and lost ten to thirteen on missed chances.",
    "The visitors were beaten 2 to 3 despite dominating both halves.",
    "At halftime it was 48 to 51 Lakers.",
    "A 3-4 loss.", "The 5-8 Cowboys host Seattle.", "Both 5-8 teams need a win.",
])
def test_a_score_is_still_a_score(sentence):
    assert G.scores_in(sentence), sentence
    assert guard(failed()).mend(sentence) != sentence


@pytest.mark.parametrize("verb", ["lost", "won", "led", "trailed", "were beaten", "went down",
                                  "are up", "are down", "finished", "sit at", "are", "drew"])
@pytest.mark.parametrize("after", [".", ", and two late goals settled it.", " to the visitors.",
                                   " with two goals late.", " after extra innings.",
                                   " on penalties.", " thanks to late goals.",
                                   " early points and all."])
def test_every_way_of_saying_a_rising_score_is_held(verb, after):
    sentence = f"The Reds {verb} 3 to 4{after}"
    assert G.scores_in(sentence) == [(3, 4)], sentence


def test_a_count_in_a_report_vouches_for_no_score():
    assert not G._report_pairs(["Ferrari will bring 3 to 4 new parts."])


@pytest.mark.parametrize("sentence,kept", [
    ("The Celtics have not lost since Nov. 29 at San Antonio.", True),
    ("Boston has not lost since.", True),
    ("Boston hasn't lost in a month.", True),
    ("The Bulls have not won in Boston since 2022.", True),
    ("The Bulls did not beat the Celtics all year.", True),
    ("The Celtics lost.", False),
    ("The Celtics have lost.", False),
    ("The Celtics not only lost, they were booed.", False),
    ("The Bulls won.", False),
    ("The Bulls beat the Celtics.", False),
    ("The Celtics had not lost in December, but they lost to Chicago.", False),
])
def test_not_losing_is_not_a_loss(sentence, kept):
    assert (guard(BOSTON_WON).why_not(sentence) == "") is kept, guard(BOSTON_WON).why_not(sentence)


@pytest.mark.parametrize("sentence,kept", [
    ("Zach Ertz is tied with Harold Carmichael at 589 catches, the franchise record.", True),
    ("Two of them are tied at 14 sacks.", True),
    ("The Bills are tied with the Rams.", False),
    ("The Bills are tied with the Rams at 14 points.", False),
    ("The Bills are tied with the Rams at two touchdowns.", False),
    ("The game is tied at 14.", False),
    ("The Reds are tied with the Cubs at 3 runs.", False),
])
def test_a_shared_record_is_not_a_level_game(sentence, kept):
    assert (guard(failed()).why_not(sentence) == "") is kept


def test_a_period_that_did_something_is_not_cut():
    """Spoken once: "the Bulls never led began"."""
    said = "Monday's loss at Atlanta was close, and the Bulls never led after the second quarter began."
    assert G.without_claims(said) == ""
    assert G.without_claims("Monday's loss was close, and the Bulls never led in the second quarter.")
