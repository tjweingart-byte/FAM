"""The score check held good sentences (PROBLEMS.md §1042): a count read as a
score, "have not lost" read as a loss, a shared record read as a level game.
The rest are sentences an outside review got a wrong score through with, in the
first version of this, and the shapes they came from."""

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


@pytest.mark.parametrize("sentence", [
    "With two minutes left, a 98 to 101 gap separates them.",
    "At the break a 48 to 51 gap separates them.",
    "Tonight a 40 to 48 deficit remains.",
    "For Chicago the 100 to 115 scoreline hurts.",
    "It was over quickly, and the 100 to 115 margin tells you why.",
    "Chicago lost at home, 100 to 115 amid boos.",
    "The Bulls lost again, 100 to 115 minus three starters.",
    "The Reds were eliminated 3 to 4 amid boos.",
    "Liverpool went through, 2 to 3 goals.",
    "The Reds took the opener three to four runs.",
    "The shootout: 3 to 4 penalties.",
    "Ajax bowed out 2 to 3 home fans.",
    "The champions signed off 17 to 20 wild celebrations.",
])
def test_the_scores_a_review_got_through_are_held(sentence):
    for live in (failed(), None):
        assert guard(live).mend(sentence) != sentence


def test_no_verb_and_no_ending_makes_a_score_a_count():
    """None of these verbs is in the guard's lists: a score needs none to be
    held, a count needs a word that asks for one."""
    for verb in ("bowed out", "fizzled out", "advanced", "folded", "came undone", "got through",
                 "were sent packing", "closed it out", "capitulated", "went missing"):
        for after in ("amid boos", "home fans", "wild celebrations", "via late chances", "boos",
                      "over rivals", "extra minutes", "to loud cheers"):
            for pair in ("3 to 4", "three to four", "100 to 115"):
                sentence = f"Ajax {verb} {pair} {after}."
                assert G.scores_in(sentence), sentence


@pytest.mark.parametrize("opener", ["", "A count of ", "A tally of ", "An aggregate of ", "A total of ",
                                    "The wrong end of ", "For ", "Perhaps ", "Reports say ", "They took "])
def test_a_verb_after_a_score_is_not_what_it_counts(opener):
    """The review's second pass: "17 to 20 sinks Michigan"."""
    for verb in ("sinks", "stings", "earns", "hands", "finishes", "completes", "closes", "clinches", "caps",
                 "buries", "haunts", "lingers", "decides", "secures", "delights", "flattens"):
        for tail in ("Michigan", "in Ann Arbor", "the crowd", ""):
            sentence = f"{opener}17 to 20 {verb} {tail}".strip() + "."
            assert G.scores_in(sentence), sentence


@pytest.mark.parametrize("sentence", [
    "Duke went home on the wrong end of 98 to 101 thrillers.",
    "Spain advanced on a count of 3 to 4 successful spot-kicks.",
    "Ajax had 2 to 3 markers.",
])
def test_a_plural_after_a_tally_is_still_a_score(sentence):
    assert G.scores_in(sentence)


def test_a_count_in_a_report_vouches_for_no_score():
    assert not G._report_pairs(["Ferrari will bring 3 to 4 new parts."])


@pytest.mark.parametrize("sentence,kept", [
    ("The Celtics have not lost since Nov. 29 at San Antonio.", True),
    ("Boston has not lost since.", True),
    ("Boston hasn't lost in a month.", True),
    ("The Bulls have not won in Boston since 2022.", True),
    ("The Bulls did not beat the Celtics by much.", False),
    ("The Celtics lost.", False),
    ("The Celtics have lost.", False),
    ("The Celtics not only lost, they were booed.", False),
    ("The Bulls won.", False),
    ("The Bulls beat the Celtics.", False),
    ("The Celtics had not lost in December, but they lost to Chicago.", False),
    # Each of these says who won.
    ("The Celtics had not lost all month, until tonight.", False),
    ("Boston had not lost at home since March, and now it has.", False),
    ("The Celtics hadn't lost since Nov. 29 until the Bulls ended the run.", False),
    ("The Bulls had not won in Boston since 2022, and that ended tonight.", False),
    ("Chicago had never won in Boston before Monday.", False),
    ("Boston hadn't lost to Chicago in five years, but that streak is over.", False),
    ("The Celtics had never lost this badly at home.", False),
    ("The Celtics have not lost like this in years.", False),
    ("The Celtics have not lost all month until now.", False),
    ("The Celtics have not lost since last night.", False),
    ("The Celtics have not lost since yesterday.", False),
    ("The Celtics have not lost since the final horn.", False),
    ("The Celtics have not lost since the Bulls beat them.", False),
    ("The Celtics have not lost since Chicago came to town.", False),
    ("The Bulls have not won since Monday.", False),
    ("The Bulls have not won since 2022.", True),
    ("The Celtics have not lost in a month.", True),
    ("The Celtics lost to a Bulls team that has not lost since November.", False),
    ("The Bulls beat a Celtics team that has not lost since Nov. 29.", False),
    ("The Bulls edged a Celtics side that hasn't lost in a month.", False),
    ("The Bulls won and Boston has not lost since November.", False),
    ("The Celtics were beaten by a Chicago team that hasn't won since December.", False),
    ("Chicago won in a building where Boston has not lost all season.", False),
    ("The Celtics have not lost this season apart from last night.", False),
    ("The Celtics have not lost all season aside from this one.", False),
    ("The Celtics have not lost since November other than Monday.", False),
    ("The Celtics have not lost all year save for last night.", False),
    ("The Celtics have not lost in Boston since last night.", False),
    ("The Bulls have not won in Boston since Monday.", False),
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
    ("The game is tied at 3 home runs.", False),
    ("The Celtics are tied with the Bulls at 48 rebounds.", False),
    ("The Bears are tied with the Packers at 3 sacks.", False),
])
def test_a_shared_record_is_not_a_level_game(sentence, kept):
    assert (guard(failed()).why_not(sentence) == "") is kept


def test_a_period_that_did_something_is_not_cut():
    """Spoken once: "the Bulls never led began"."""
    said = "Monday's loss at Atlanta was close, and the Bulls never led after the second quarter began."
    assert G.without_claims(said) == ""
    assert G.without_claims("Monday's loss was close, and the Bulls never led in the second quarter.")
