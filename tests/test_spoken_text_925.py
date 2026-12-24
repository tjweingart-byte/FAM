"""§925 (episode quality plan, P2.1): the gaps in section 4.3, closed.

Each row of the plan's table "Written / Handed to the voice", reproduced on
the commit before this one, with what the voice is given now. The rows the
plan found already right are pinned below them so they stay right.
"""
import pytest

from spoken_text import speakable


@pytest.mark.parametrize("written, said", [
    # A grouped number with a decimal part. Before: "forty-eight thousand
    # seven hundred twelve.35" - a full stop after a decimal stopped it
    # being read as one.
    ("The Dow closed at 48,712.35.",
     "The Dow closed at forty-eight thousand seven hundred twelve point three five."),
    ("It rose 3.5.", "It rose three point five."),
    # Month abbreviations before a day or a year.
    ("On Dec. 12.", "On December twelfth."),
    ("Jan. 6 and Feb. 3rd.", "January sixth and February third."),
    ("Since Sept. 11, 2001.", "Since September eleventh, two thousand one."),
    ("By Aug. 2027.", "By August twenty twenty-seven."),
    # Units after a number.
    ("100m in 9.58 seconds.", "one hundred meters in nine point five eight seconds."),
    ("2.9s at 250 km/h.", "two point nine seconds at two hundred fifty kilometers per hour."),
    ("2.5kg, 15 lbs, 6ft 2in.", "two point five kilograms, fifteen pounds, six feet two inches."),
    ("It hit 102°F.", "It hit one hundred two degrees Fahrenheit."),
    ("Just 1°C warmer.", "Just one degree Celsius warmer."),
    ("A 90° turn at 60 mph.", "A ninety degrees turn at sixty miles per hour."),
    ("31 pts, 25bps, 3x.", "thirty-one points, twenty-five basis points, three times."),
    ("The 4x100m relay.", "The four by one hundred meters relay."),
    # Other currencies, as the dollar is read.
    ("€4.5bn (£3.9bn).", "four point five billion euros (three point nine billion pounds)."),
    ("It costs £3.50 or ¥100.", "It costs three pounds fifty or one hundred yen."),
    ("€1 each.", "one euro each."),
    # Titles and places.
    ("St. Louis and Mt. Everest.", "Saint Louis and Mount Everest."),
    ("Gov. Newsom and Sen. Thune.", "Governor Newsom and Senator Thune."),
    ("Rep. Ocasio-Cortez, Gen. Milley, Prof. Lee.",
     "Representative Ocasio-Cortez, General Milley, Professor Lee."),
    ("Martin Luther King Jr. spoke.", "Martin Luther King Junior spoke."),
    ("It was King Jr. Then he left.", "It was King Junior. Then he left."),
    ("He lives on Main St. Then he left.", "He lives on Main Street. Then he left."),
    ("In St. Paul.", "In Saint Paul."),
    ("He left. In St. Paul.", "He left. In Saint Paul."),
    ("It is at 123 Main St.", "It is at one hundred twenty-three Main Street."),
    ("Main St. is closed.", "Main Street is closed."),
    ("the Wall St. Journal", "the Wall Street Journal"),
    # Ranges, said with "to".
    ("Rates of 4.25%-4.50%.", "Rates of four point two five to four point five zero percent."),
    ("From 10-15 percent.", "From ten to fifteen percent."),
    ("A 3.5-4.2 range.", "A three point five to four point two range."),
    # Feet and inches.
    ("He is 6'2\".", "He is six foot two."),
    ("He is 6’2”.", "He is six foot two."),
    # Equals.
    ("Here x = y.", "Here x equals y."),
    # Capitals for emphasis, said as the word; initialisms still spelled.
    ("He did NOT go.", "He did not go."),
    ("ALL of it. NEW rules.", "All of it. New rules."),
    ("5m people watched.", "five million people watched."),
    # Found on the way: an age's decade.
    ("In his 30s.", "In his thirties."),
])
def test_gap_closed(written, said):
    assert speakable(written) == said


@pytest.mark.parametrize("written, said", [
    ("It cost $4.5 billion.", "It cost four point five billion dollars."),
    ("It cost $20.", "It cost twenty dollars."),
    ("The final score was 37-14.", "The final score was thirty-seven to fourteen."),
    ("They carry a 62-41 record.", "They carry a sixty-two and forty-one record."),
    ("In 1998, and by 2026.", "In nineteen ninety-eight, and by twenty twenty-six."),
    ("The 2010s and the 2000s.", "The twenty tens and the two thousands."),
    ("It starts at 7:30 p.m.", "It starts at seven thirty P M."),
    ("World War II and Super Bowl LX.", "World War Two and Super Bowl Sixty."),
    ("The S&P 500 rose.", "The S and P five hundred rose."),
    ("Q3 results.", "Q three results."),
    ("No. 1 vs. Texas.", "number one versus Texas."),
    # What the new rules must not touch.
    ("They say: nothing has changed.", "They say: nothing has changed."),
    ("He scored 2 in the first.", "He scored two in the first."),
    ("The US and the WHO and AI.", "The U S and the W H O and A I."),
    ("In the 1990s.", "In the nineteen nineties."),
    ("Mar. was cold.", "Mar. was cold."),
])
def test_already_right_stays_right(written, said):
    assert speakable(written) == said


# --- P2.3: words are counted as they are said ------------------------------
@pytest.mark.parametrize("digits, words", [
    ("The Dow closed at 48,712.35.",
     "The Dow closed at forty-eight thousand seven hundred twelve point three five."),
    ("He threw for 612 yards on Dec. 12.",
     "He threw for six hundred twelve yards on December twelve."),
    ("The NFL said 3.5%.", "The N F L said three point five percent."),
    ("It cost $4.5 billion.", "It cost four point five billion dollars."),
])
def test_digits_and_their_spelled_form_count_the_same(digits, words):
    from episode_length import count_words
    assert count_words(digits) == count_words(words)


def test_a_grouped_decimal_is_not_one_word():
    from episode_length import count_words
    assert count_words("48,712.35") == 8   # forty-eight thousand seven hundred twelve point three five


def test_markers_are_still_not_words():
    from episode_length import count_words
    assert count_words("Up 3%. <<TITLE: Twelve words here>>") == 3
