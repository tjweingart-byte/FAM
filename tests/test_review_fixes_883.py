"""§883's review of the branch before it merged: each finding, held.

1. A search that turns down a neighbour's longer script writes under its own
   key, never over the neighbour's row.
2. A search the cache cannot serve at its length is paced and asked consent
   for as a generation (`app._already_written`).
3. The markets-session material patterns leave true sentences alone.
4. A preamble before the JSON object is not spoken, nor the object read aloud.
5. A section or body in the wrong shape is still spoken; a section with no end
   does not run into the next.
6. A league's latest results are current only as long as a preview.
7. A named league never shadows a team placed in another; "F1 visa" and
   another sport's World Cup are not routed to the scoreboard.
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import episode_length as L  # noqa: E402
import live_route  # noqa: E402
import script_generator as sg  # noqa: E402
import structured_script as ss  # noqa: E402
from cache import MemoryScriptCache, cache_key, key_bucket  # noqa: E402
from config import settings  # noqa: E402


# --- 1. a neighbour's row is never written over ------------------------------
@pytest.fixture
def near_matching():
    object.__setattr__(settings, "cache_vector", True)
    try:
        yield settings
    finally:
        object.__setattr__(settings, "cache_vector", False)


def test_a_refused_neighbour_is_not_written_over(near_matching):
    import asyncio

    from pipeline import GenerationStats, PodcastPipeline
    from script_generator import plan_episode
    from tts import DebugEngine

    from test_pipeline import CountingGenerator

    store = MemoryScriptCache()
    long = ["word " * 20 + "."] * 14          # two minutes, a browse row
    theirs = cache_key("why do cats purr", 1.5)
    store.put(theirs, list(long), 600, "why do cats purr", "", 1.5, key_bucket(1.5))
    assert store.nearest(key_bucket(1.5), "what makes cats purr"), "no neighbour: proves nothing"

    plan = plan_episode("what makes cats purr", 1.5)
    stats = GenerationStats()
    pipe = PodcastPipeline(generator=CountingGenerator(), engine=DebugEngine(), cache=store)

    async def run():
        async for _ in pipe.stream_pcm(plan, stats):
            pass
    asyncio.run(run())

    assert stats.match != "near"
    assert store.get(theirs) == long, "the neighbour's row was written over"
    assert stats.episode_key != theirs


# --- 2. paced and consented as a generation ----------------------------------
def test_a_kept_script_too_long_for_the_search_is_not_already_written(monkeypatch):
    import app

    store = MemoryScriptCache()
    plan = sg.plan_episode("eagles giants", 1.5, search=False)
    key = app._episode_key(plan)
    assert key
    monkeypatch.setattr(app, "SCRIPT_CACHE", store)
    store.put(key, ["word " * 20 + "."] * 14, 600, plan.query, "", 1.5, "")
    assert not app._already_written(plan)
    store.put(key, ["word " * 20 + "."] * 6, 600, plan.query, "", 1.5, "")
    assert app._already_written(plan)


# --- 3. true sentences are not material talk ---------------------------------
@pytest.mark.parametrize("sentence", [
    "So Sunday is the last day the exhibit is open.",
    "So Friday is the last day with tickets on sale.",
    "The last day we can vote early is Tuesday.",
])
def test_a_last_day_is_news(sentence):
    assert not sg.is_material_sentence(sentence)


@pytest.mark.parametrize("sentence", [
    "So Thursday is the most recent day the story can describe.",
    "The last session with a reported close is Thursday.",
    "So Friday is the latest session we have.",
])
def test_which_session_is_latest_is_still_material(sentence):
    assert sg.is_material_sentence(sentence)


# --- 4 and 5. the reader ------------------------------------------------------
def read(text: str, step: int = 5) -> str:
    stream = ss.StructuredStream(L.structure("myfam"))
    out = "".join(stream.feed(text[i:i + step]) for i in range(0, len(text), step))
    return out + stream.finish()


OBJECT = ('{"angle":"x","lede":"The Eagles lost on Sunday.","nut_graf":"It hurt. '
          'It matters.","body_points":["a"],"body":["One point here."],'
          '"close":"Next is Dallas."}')


def test_a_preamble_before_the_object_is_not_spoken():
    out = read("Here is the episode, written as the JSON object:\n" + OBJECT)
    # Sections are passed on after a blank line since §931 (P5.1): the
    # words are what is compared.
    out = " ".join(out.split())
    assert out.strip() == ("The Eagles lost on Sunday. It hurt. It matters. "
                           "One point here. Next is Dallas.")


def test_prose_is_still_spoken_as_prose():
    text = "The Eagles lost on Sunday to Arizona. It hurt a great deal for the fans."
    assert read(text) == text


def test_a_body_string_and_a_close_list_are_spoken():
    out = read('{"angle":"x","lede":"A won.","nut_graf":"B. C.","body":"One. Two.",'
               '"close":["Next Dallas.","Then home."]}')
    assert "One. Two." in out and "Next Dallas. Then home." in out


def test_a_section_with_no_end_does_not_run_into_the_next():
    out = read('{"angle":"x","lede":"The Eagles won on Sunday","nut_graf":"They lead. '
               'It holds.","body":["One point"],"close":"Next is Dallas"}')
    out = " ".join(out.split())        # §931: a blank line between sections
    assert "The Eagles won on Sunday. They lead." in out
    assert "One point. Next is Dallas." in out


# --- 6. a league's results move ------------------------------------------------
def test_a_league_roundup_is_current_only_as_a_preview_is():
    import live_facts

    facts = live_facts.LiveFacts(domain="sports", source="x",
                                 as_of=live_facts.datetime.now(live_facts.timezone.utc),
                                 facts=["a"], status=live_facts.FINAL, moving=True)
    assert facts.moving
    source = open(os.path.join(os.path.dirname(sg.__file__), "script_generator.py")).read()
    assert 'getattr(plan.live, "facts", None), "moving", False)' in source


# --- 7. routing --------------------------------------------------------------
@pytest.mark.parametrize("text", ["F1 visa rules for students",
                                  "Rugby World Cup news", "the cricket world cup final"])
def test_not_the_scoreboard(text):
    assert live_route.leagues_in(text) == []


@pytest.mark.parametrize("text,league", [("Formula 1 this weekend", "f1"),
                                         ("the World Cup draw", "fifa")])
def test_still_the_scoreboard(text, league):
    assert live_route.leagues_in(text) == [league]


# --- the eval's rerun: a hundred is one number ---------------------------------
@pytest.mark.parametrize("text,pair", [
    ("They beat Charlotte one hundred seventeen to one hundred three.", (117, 103)),
    ("beating Atlanta one hundred eleven to ninety-seven", (111, 97)),
    ("a hundred and five to one hundred", (105, 100)),
    ("won twenty-four to seventeen", (24, 17)),
])
def test_a_basketball_score_said_in_words_is_read_whole(text, pair):
    import score_guard

    assert score_guard.scores_in(text) == [pair]
