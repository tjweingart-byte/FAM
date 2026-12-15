"""§914: the score check read "one hundred and sixty-eight points" as a
160-8 score and mended the sentence to "he is points ahead of Switzerland's
Marco Odermatt", which would have been spoken."""
from __future__ import annotations

import score_guard as g

STANDINGS = ("After nine of the season's forty-two races, he is one hundred "
             "and sixty-eight points ahead of Switzerland's Marco Odermatt.")


def test_a_hundred_and_a_hyphenated_number_is_one_number():
    assert g.scores_in(STANDINGS) == []
    assert g.scores_in("They lead by one hundred and twenty-one points.") == []


def test_spoken_scores_are_still_scores():
    assert g.scores_in("The Lakers won one hundred and twelve to ninety-eight.") == [(112, 98)]
    assert g.scores_in("They won one hundred and twenty to one hundred and five.") == [(120, 105)]
    assert g.scores_in("Denver won 112-98 on Sunday.") == [(112, 98)]


def test_a_mend_never_leaves_a_count_without_its_number():
    assert g.without_claims("He leads by 12-3 points over the field on Sunday night.") == ""


def test_a_mend_that_leaves_a_sentence_still_mends():
    assert (g.without_claims("The Bills beat the Packers 31-24 on Sunday night in Green Bay.")
            == "The Bills beat the Packers on Sunday night in Green Bay.")
