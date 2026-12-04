"""§759: a prompt FAM composed is never an episode's title, on any shelf."""
from datetime import date

import pytest

import episode_title
import mixes
import sharing
import topics

DAY = date(2026, 12, 2)
TYPED = mixes.prompt_for(mixes.custom_item("Trending Stock/Finance"), DAY)
FOLLOWED = mixes.prompt_for(mixes.followed_item("f:nfl"), DAY)
NARROWED = mixes.prompt_for(mixes.followed_item("f:nfl~Eagles"), DAY)


def test_the_prompts_are_the_ones_mixes_writes():
    assert TYPED.startswith('Today\'s daily episode of "Trending Stock/Finance", for Wednesday')
    assert FOLLOWED.startswith("The latest on ")


def test_a_composed_prompt_is_shown_as_its_subject():
    assert episode_title.shown("", TYPED) == "Trending Stock/Finance"
    assert episode_title.shown("", NARROWED) == "Eagles"
    assert episode_title.shown("", FOLLOWED) == episode_title.subject_of(FOLLOWED)
    assert "as of" not in episode_title.shown("", FOLLOWED)


@pytest.mark.parametrize("item", [
    mixes.custom_item("x" * mixes.MAX_QUERY) if hasattr(mixes, "MAX_QUERY")
    else mixes.custom_item("a very long typed topic " * 5),
    mixes.custom_item('the "founders" lesson of the day'),
    mixes.custom_item("stoic quote"),
    mixes.followed_item("f:nfl"),
    mixes.followed_item("f:nfl~Eagles"),
])
def test_every_prompt_mixes_can_compose_is_recognised(item):
    """The guard's subject is derived from `mixes.daily_prompt`, with and
    without its date - a new wording there fails here."""
    for prompt in (mixes.daily_prompt(item), mixes.prompt_for(item, DAY)):
        assert prompt
        assert episode_title.is_composed(prompt), prompt
        title = episode_title.shown("", prompt)
        assert title and len(title) <= episode_title.MAX_CHARS
        assert not episode_title.is_composed(title)
        assert "24 hours" not in title and "{date}" not in title


def test_a_stored_title_that_is_the_prompt_is_not_shown():
    assert episode_title.shown(TYPED, TYPED) == "Trending Stock/Finance"
    assert episode_title.shown("Okta Falls After Beating Forecasts", TYPED) == \
        "Okta Falls After Beating Forecasts"


def test_a_question_used_as_a_title_is_one_line():
    long = "can you tell me " + "why the fed held rates again " * 8
    title = episode_title.shown("", long)
    assert len(title) <= episode_title.MAX_CHARS and title.endswith("…")
    assert episode_title.shown("", "why the fed held rates") == "Why the fed held rates"
    assert episode_title.shown("", "") == ""


def test_the_writers_title_is_refused_when_it_is_the_request():
    q = "what happened with the fed yesterday"
    assert episode_title.settle("What Happened With The Fed Yesterday", "", q) == ""
    assert episode_title.settle("What Happened With The Fed Yesterday",
                                "Why the Fed Held Rates Again", q) == \
        "Why the Fed Held Rates Again"
    assert episode_title.settle("", "Okta Falls After a Beat", TYPED) == \
        "Okta Falls After a Beat"
    assert episode_title.settle(TYPED[:80], "", TYPED) == ""
    assert episode_title.settle("Why the Fed Held", "Other", q) == "Why the Fed Held"


def test_a_line_that_says_nothing_is_no_line():
    assert episode_title.line("Why the Fed held rates again.", "Why the Fed Held Rates Again") == ""
    assert episode_title.line(TYPED) == ""
    assert episode_title.line("Okta fell despite a beat.", "Okta Slides") == \
        "Okta fell despite a beat."


def test_a_tile_and_a_share_never_carry_the_prompt():
    assert topics.episode_tile(TYPED).title == "Trending Stock/Finance"
    assert sharing.share_title("", TYPED) == "Trending Stock/Finance"
    assert sharing.share_title(TYPED[:sharing.MAX_TITLE], TYPED) == "Trending Stock/Finance"
    assert sharing.question_title("what is the fed") == "What is the Fed"


def test_no_shelf_titles_an_episode_from_its_request_by_hand():
    """`rule:storage-durability`'s lesson: a guard is one function. The
    line every shelf used to carry must not come back."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent
    pattern = re.compile(r"query\"?\]?\[:1\]\.upper\(\)")
    for name in ("app.py", "topics.py", "cache.py", "communities.py", "social.py"):
        hits = [n for n, text in enumerate((root / name).read_text().splitlines(), 1)
                if pattern.search(text)]
        assert not hits, f"{name}:{hits} titles from the request; use episode_title.shown"


def test_the_interface_unwraps_a_composed_prompt_too():
    import pathlib

    html = (pathlib.Path(__file__).resolve().parent.parent / "static" / "index.html").read_text()
    assert "function composedSubject(" in html
    assert "var subject = composedSubject(promptText);" in html


def test_pick_up_names_a_composed_prompts_subject_itself():
    """An installed client titles a Pick up card with no title from its
    request, seven words of it; the server must not leave it to."""
    import inspect
    import app
    source = inspect.getsource(app)
    at = source.index('row["title"] = title or row.get("title") or ""')
    after = source[at:at + 600]
    assert 'episode_title.is_composed(row["query"])' in after
    assert 'episode_title.from_request(row["query"])' in after
