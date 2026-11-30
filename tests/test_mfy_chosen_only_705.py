"""§705: Made for you is ranked on the topics a listener chose, and on
nothing else.

The owner, 11.30: "Right now it is influenced by a lot different things
(what you've listened to, vibed, etc) and not enough by the interests you
choose. This should be entirely determined by the interests the user has
selected in their bio, and not by any other source."

Pinned here:

* two listeners with the same topics and opposite histories get the same
  rail, and the same View more;
* listening with no topic chosen leaves the rail on Start here;
* where a listener lives lifts nothing on it;
* the two call sites hand the ranker no crowd, learned or semantic term;
* what they heard or waved off is still kept off it.
"""
import inspect
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import stories  # noqa: E402
import topics as T  # noqa: E402


@pytest.fixture()
def log(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    monkeypatch.setattr(T, "world_inventory", lambda *a, **k: ([], []))
    stories.seed([])
    yield T.EventStore(str(tmp_path / "events.db"))
    stories.seed([])
    T.reset_topic_tags()


def story(subject, tags, domain=stories.ATTENTION):
    scope, key, label = stories._geography(())
    return stories.Story(
        subject=subject, title=subject, angle=f"why {subject}",
        query=f"{subject} tonight", domain=domain, source="test",
        tags=tuple(tags), strength=0.8, first_seen=time.time(),
        shelf_life=stories.DOMAIN_SHELF_LIFE[domain], countries=(),
        geo_scope=scope, geo_key=key, geo=label)


POOL = [story("Boston Celtics vs New York Knicks", ("sports",), stories.SPORTS),
        story("Dallas Cowboys vs Philadelphia Eagles", ("sports",),
              stories.SPORTS),
        story("Fed holds rates", ("money",)),
        story("Taylor Swift announces a tour", ("culture",)),
        story("Cincinnati city council passes a budget", ("politics",))]

#: Everything a listener can do that used to move the rail.
LOUD = [("search", "philadelphia eagles injury report"),
        ("complete", "dallas cowboys vs philadelphia eagles tonight"),
        ("vibe", "taylor swift announces a tour tonight"),
        ("share", "taylor swift tour dates"),
        ("save", "fed holds rates tonight"),
        ("mix_add", "stock market today"),
        ("pick", "philadelphia eagles")]


def listen(log, user, rows=LOUD):
    for kind, text in rows:
        log.record(T.Event(user, kind, "", text, T.tags_for_text(text),
                           at=time.time() - 3600))


def rail(log, user, interests, **more):
    feed = T.build_feed(log, user, has_account=True, country="US",
                        interests=interests, **more)
    made = next(s for s in feed["sections"] if s["key"] == "from_history")
    return feed, [t["id"] for t in made["topics"]]


def more(log, user, interests, **extra):
    body = T.build_section(log, user, "from_history", has_account=True,
                           country="US", interests=interests, **extra)
    return body, [t["id"] for t in body["topics"]]


def test_the_same_topics_are_the_same_rail_whatever_was_heard(log):
    stories.seed(POOL)
    listen(log, "loud")
    for chosen in (["Boston Celtics"], ["money", "Boston sports"], ["culture"]):
        _f, quiet = rail(log, "quiet", chosen)
        _f, loud = rail(log, "loud", chosen)
        assert quiet and loud == quiet, chosen
        assert more(log, "loud", chosen)[1] == more(log, "quiet", chosen)[1]


def test_listening_alone_never_makes_the_rail(log):
    stories.seed(POOL)
    _f, before = rail(log, "me", [])
    listen(log, "me")
    feed, after = rail(log, "me", [])
    assert feed["taste_source"] == "startup"
    assert after == before
    body, _ids = more(log, "me", [])
    assert body["taste_source"] == "startup"
    # One chosen topic is what retires the prior.
    feed, _ids = rail(log, "me", ["Boston Celtics"])
    assert feed["taste_source"] == "taste"


def test_the_rail_is_the_chosen_topic_not_the_loudest_listening(log):
    stories.seed(POOL)
    listen(log, "me")
    feed, _ids = rail(log, "me", ["Boston Celtics"])
    made = next(s for s in feed["sections"] if s["key"] == "from_history")
    titles = [t["title"] for t in made["topics"]]
    assert "Boston Celtics vs New York Knicks" == titles[0]
    assert "Dallas Cowboys vs Philadelphia Eagles" not in titles
    assert "Taylor Swift announces a tour" not in titles


def test_where_they_live_lifts_nothing(log):
    stories.seed(POOL)
    place = dict(place=["cincinnati", "ohio"], place_name="Cincinnati, Ohio")
    assert rail(log, "me", ["money"], **place)[1] == rail(log, "me", ["money"])[1]
    assert more(log, "me", ["money"], **place)[1] == more(log, "me", ["money"])[1]


def test_chosen_taste_holds_no_event_and_no_word():
    profile, familiar = T.chosen_taste(["Boston Celtics"])
    assert profile and max(profile.values()) == pytest.approx(T.INTEREST_WEIGHT)
    assert not frozenset(familiar) and not familiar.filed
    assert "boston celtics" in familiar.names
    assert T.chosen_taste([]) [0] == {}


@pytest.mark.parametrize("builder", [T.build_feed, T.build_section])
def test_the_call_sites_pass_no_other_source(builder):
    """Read off the source, because every one of these is a silent `{}` or
    None on a machine with no model and no trained order - a behavioural
    test here would pass with them wired back in."""
    source = inspect.getsource(builder)
    call = source[source.index("picks = rank_from_history("):]
    call = call[:call.index(")\n") + 1]
    assert "chosen_profile" in call
    for banned in ("engage", "semantic", "learned", "local"):
        assert banned not in call, banned
    assert "taste_vectors" not in source and "learned_rank" not in source


def test_heard_and_waved_off_are_still_kept_off(log):
    stories.seed(POOL)
    feed, ids = rail(log, "me", ["Boston Celtics"])
    made = next(s for s in feed["sections"] if s["key"] == "from_history")
    first = made["topics"][0]
    log.record(T.Event("me", T.NOT_INTERESTED, first["id"], first["query"],
                       (), at=time.time()))
    assert first["id"] not in rail(log, "me", ["Boston Celtics"])[1]
