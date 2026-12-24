"""§980: the Fed's own way of writing its range reached the voice as
"four to four to one/four percent"."""
import pytest

from spoken_text import speakable


@pytest.mark.parametrize("written,said", [
    ("a range of 4 to 4-1/4 percent.", "a range of four to four and a quarter percent."),
    ("from 4-1/4 to 4-1/2 percent.", "from four and a quarter to four and a half percent."),
    ("rose to 4 1/4%.", "rose to four and a quarter percent."),
    ("rose to 4¼ percent.", "rose to four and a quarter percent."),
    ("cut by 1/4 percent.", "cut by one quarter percent."),
    ("cut by 1/4%.", "cut by one quarter percent."),
    ("a 5 1/2-point favorite", "a five and a half-point favorite"),
    ("The Artemis III crew.", "The Artemis Three crew."),
    # As they were.
    ("3/4 of voters agreed.", "three quarters of voters agreed."),
    ("They won 4-1 on Sunday.", "They won four to one on Sunday."),
    ("It was open 24/7.", "It was open twenty-four seven."),
    ("up 3.6% to 4.25%", "up three point six percent to four point two five percent"),
])
def test_fractions_are_said(written, said):
    assert speakable(written) == said
