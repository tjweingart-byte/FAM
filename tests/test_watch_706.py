"""§706: the watcher - news about what somebody follows, found as it
emerges - and the rails back to a title and a direction.

The owner's board, 11.30: interest Cal Football; event, Cal fires its head
coach; tile on Made for you, titled by the event. And of playlists: "random
house fire with zero relevance to anyone ... if there is no relevance, then
there is no value."

Pinned here:

* a spec is built in code with no model, and a model adds people;
* only a headline that names the subject is a match, and a look-alike is not;
* the judge's no makes nothing, and so does a judge that cannot be asked;
* a story already judged is not judged again, and one still reported moves
  its clock;
* an event leads Made for you with its reason and replaces the standing tile;
* a playlist item plays the event, a watched quiet one is skipped, and an
  unwatched one is its daily episode exactly as before;
* a typed name is shown to a model only when a follower said yes;
* the rails edition is off unless asked for.
"""
import asyncio
import dataclasses
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as C  # noqa: E402
import config  # noqa: E402
import daily_edition  # noqa: E402
import gdelt  # noqa: E402
import mixes  # noqa: E402
import stories  # noqa: E402
import topics as T  # noqa: E402
import watch  # noqa: E402

FIRED = ["Cal fires head coach Tosh Lupoi after one season",
         "Cal Football fires Tosh Lupoi, begins search for new coach",
         "Tosh Lupoi out at Cal football after one year"]


@pytest.fixture()
def on(tmp_path, monkeypatch):
    settings = dataclasses.replace(config.settings, gdelt=True, watch=True,
                                   watch_min_outlets=2)
    monkeypatch.setattr(config, "settings", settings)
    monkeypatch.setattr(gdelt, "settings", settings, raising=False)
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    T._CHOSEN_MEMO.clear()
    monkeypatch.setattr(T, "world_inventory", lambda *a, **k: ([], []))
    stories.seed([])
    watch.reset(watch.WatchStore(str(tmp_path / "watch.db")))
    yield settings
    watch.reset()
    stories.seed([])
    T.reset_topic_tags()


def headlines(titles, now=None, start=0):
    now = time.time() if now is None else now
    rows = [{"url": f"https://outlet{start + n}.example/story-{start + n}",
             "title": title, "domain": f"outlet{start + n}.example",
             "country": "", "seen": now - 60 * (n + 1), "themes": "",
             "names": ""} for n, title in enumerate(titles)]
    gdelt.store().add_file(f"f{start}-{len(titles)}.gkg.csv.zip", now, rows, {})


def model(monkeypatch, verdicts=None, spec=None, calls=None, fail=False):
    """Stand in for the SDK: one answer for the spec call, one for the judge."""
    class Messages:
        async def create(self, **kw):
            if calls is not None:
                calls.append(kw)
            if fail:
                raise RuntimeError("no key")
            if kw["system"] == watch.SPEC_SYSTEM:
                body = spec or {"kind": "team", "names": [], "people": [],
                                "exclude": []}
            else:
                body = {"verdicts": verdicts or []}
            return SimpleNamespace(stop_reason="end_turn", usage=None, content=[
                SimpleNamespace(type="text", text=json.dumps(body))])

    import anthropic_client

    monkeypatch.setattr(anthropic_client, "build_async_client",
                        lambda *_a, **_k: SimpleNamespace(messages=Messages()))


def yes(n=1, title="Cal fires Tosh Lupoi after one year"):
    return {"n": n, "about": True, "matters": True, "new": True,
            "title": title, "direction": "Why Cal moved on so quickly",
            "query": "why did Cal fire head coach Tosh Lupoi after one season",
            "why": "a firing"}


def no(n=1, why="one incident"):
    return {"n": n, "about": True, "matters": False, "new": True, "title": "",
            "direction": "", "query": "", "why": why}


CAL = [{"label": "Cal Football", "followers": 3, "sendable": True}]


def run(subjects=CAL, now=None):
    return asyncio.run(watch.run_pass(subjects, now))


# --- 1. the spec -----------------------------------------------------------

def test_a_spec_is_built_in_code_and_a_model_adds_people(on, monkeypatch):
    spec = watch.code_spec("cal football", "Cal Football")
    assert spec.names == ("cal football",) and spec.source == "code"
    model(monkeypatch, spec={"kind": "team", "names": ["California Golden Bears",
                                                       "Golden Bears"],
                             "people": ["Tosh Lupoi"],
                             "exclude": ["Cal Poly", "football"]})
    better = asyncio.run(watch.enrich(spec))
    assert better.source == "model" and better.kind == "team"
    assert "california golden bears" in better.names
    assert better.people == ("tosh lupoi",)
    # A field's own word is never a name, or a look-alike.
    assert "football" not in better.exclude and "cal poly" in better.exclude


def test_a_spec_is_made_once_and_shared(on, monkeypatch):
    calls = []
    model(monkeypatch, calls=calls)
    headlines(["Something else entirely happened", "Another unrelated thing"])
    run()
    run()
    assert sum(1 for c in calls if c["system"] == watch.SPEC_SYSTEM) == 1
    assert watch.store().spec("cal football").source == "model"


# --- 2. detect ---------------------------------------------------------------

def test_only_a_headline_naming_the_subject_matches(on):
    headlines(FIRED + ["Stanford hires a new coordinator",
                       "Cal Poly football wins its opener"])
    spec = dataclasses.replace(watch.code_spec("cal football", "Cal Football"),
                               names=("cal football", "cal"),
                               people=("tosh lupoi",), exclude=("cal poly",))
    found, touched = watch.detect(spec, time.time())
    assert len(found) == 1 and not touched
    assert found[0].outlets == 3
    assert all("Lupoi" in h for h in found[0].headlines)


def test_one_outlet_is_not_a_story(on):
    headlines(FIRED[:1])
    spec = dataclasses.replace(watch.code_spec("cal football", "Cal Football"),
                               people=("tosh lupoi",))
    assert watch.detect(spec, time.time()) == ([], [])


# --- 3. judge ----------------------------------------------------------------

def test_a_yes_is_an_event_and_a_no_is_nothing(on, monkeypatch):
    model(monkeypatch, verdicts=[yes()],
          spec={"kind": "team", "names": [], "people": ["Tosh Lupoi"],
                "exclude": []})
    headlines(FIRED)
    report = run()
    assert report["made"] == 1 and report["turned_down"] == 0
    event = watch.events_for("Cal Football")[0]
    assert event.title == "Cal fires Tosh Lupoi after one year"
    assert "Tosh Lupoi" in event.query

    watch.reset(watch.WatchStore(watch.store().path + ".2"))
    model(monkeypatch, verdicts=[no()])
    report = run([{"label": "Los Angeles", "followers": 1, "sendable": True}])
    assert report["made"] == 0


def test_the_house_fire_is_turned_down_and_not_asked_about_again(on, monkeypatch):
    calls = []
    model(monkeypatch, verdicts=[no()], calls=calls)
    headlines(["House fire in Los Angeles displaces family of four",
               "Los Angeles house fire: family of four displaced"])
    la = [{"label": "Los Angeles", "followers": 2, "sendable": True}]
    first = run(la)
    assert first["turned_down"] == 1 and not watch.events_for("Los Angeles")
    judged = sum(1 for c in calls if c["system"] == watch.JUDGE_SYSTEM)
    second = run(la)
    assert second["candidates"] == 0
    assert sum(1 for c in calls if c["system"] == watch.JUDGE_SYSTEM) == judged


def test_a_judge_that_cannot_be_asked_makes_nothing_and_says_so(on, monkeypatch):
    model(monkeypatch, fail=True)
    headlines(FIRED)
    report = run()
    assert report["made"] == 0 and "could not be asked" in report["detail"]
    assert not watch.events_for("Cal Football")
    # Nothing was remembered, so the same story is judged once it can be.
    model(monkeypatch, verdicts=[yes()])
    watch._forget_snapshot()
    assert run()["made"] == 1
    assert watch.report()["model_error"] is None


def test_a_title_that_states_a_result_is_refused(on, monkeypatch):
    model(monkeypatch, verdicts=[yes(title="Cal beats Stanford after firing")])
    headlines(FIRED)
    assert run()["made"] == 0


def test_a_story_still_reported_moves_its_clock_and_is_not_rejudged(on, monkeypatch):
    calls = []
    model(monkeypatch, verdicts=[yes()], calls=calls)
    now = time.time()
    headlines(FIRED, now - 3 * 3600)
    run(now=now - 3 * 3600 + 60)
    before = watch.store().remembered(0)[0]
    headlines(["Cal fires Tosh Lupoi: what the head coach search looks like",
               "After firing Tosh Lupoi, Cal football turns to its search"],
              now, start=10)
    report = run(now=now)
    assert report["still_reported"] == 1 and report["candidates"] == 0
    after = watch.store().remembered(0)[0]
    assert after.last_seen > before.last_seen
    assert sum(1 for c in calls if c["system"] == watch.JUDGE_SYSTEM) == 1


def test_a_typed_name_nobody_agreed_to_send_is_never_shown_to_a_model(on, monkeypatch):
    calls = []
    model(monkeypatch, verdicts=[yes()], calls=calls)
    headlines(FIRED)
    report = run([{"label": "Cal Football", "followers": 1, "sendable": False}])
    assert calls == [] and report["made"] == 0
    assert not watch.alive("Cal Football")


# --- 5. place: Made for you --------------------------------------------------

def made(log, interests):
    feed = T.build_feed(log, "me", has_account=True, country="US",
                        interests=interests)
    return next(s for s in feed["sections"] if s["key"] == "from_history")["topics"]


def test_the_event_leads_made_for_you_with_its_reason(on, monkeypatch, tmp_path):
    model(monkeypatch, verdicts=[yes()])
    headlines(FIRED)
    run()
    log = T.EventStore(str(tmp_path / "events.db"))
    tiles = made(log, ["Cal Football"])
    assert tiles[0]["title"] == "Cal fires Tosh Lupoi after one year"
    assert tiles[0]["why"] == "Cal Football"
    assert tiles[0]["id"].startswith(watch.ID_PREFIX)
    # The standing tile gives way to the news about the same subject.
    assert "Cal Football: What's New This Week" not in [t["title"] for t in tiles]
    # View more leads with it too, and somebody who follows something else
    # is shown neither.
    more = T.build_section(log, "me", "from_history", has_account=True,
                           interests=["Cal Football"])
    assert more["topics"][0]["id"] == tiles[0]["id"]
    assert tiles[0]["id"] not in [t["id"] for t in made(log, ["Boston Celtics"])]
    assert watch.query_for(tiles[0]["id"]).startswith("why did Cal fire")


def test_a_heard_event_is_not_offered_again(on, monkeypatch, tmp_path):
    model(monkeypatch, verdicts=[yes()])
    headlines(FIRED)
    run()
    log = T.EventStore(str(tmp_path / "events.db"))
    first = made(log, ["Cal Football"])[0]
    log.record(T.Event("me", "play", first["id"], first["query"], (),
                       at=time.time()))
    log.mark_heard("me", first["query"], time.time(), first["id"])
    # Half of it heard (§837): a tap alone leaves it on the rails.
    log.mark_rail_heard("me", first["query"], time.time(), first["id"])
    assert first["id"] not in [t["id"] for t in made(log, ["Cal Football"])]


def test_with_nothing_raised_the_rail_is_the_rail_it_was(on, tmp_path, monkeypatch):
    # The composed tile, behind the switch §720 turned off.
    monkeypatch.setattr(T, "INTEREST_TILES_ON_RAIL", True)
    log = T.EventStore(str(tmp_path / "events.db"))
    titles = [t["title"] for t in made(log, ["Cal Football"])]
    assert titles[0] == "Cal Football: What's New This Week"


# --- 5 and 6. place: a playlist ---------------------------------------------

def followed(focus="Cal Football"):
    return mixes.followed_item(f"f:college-football~{focus}"
                               if "college-football" in T.CATALOGUE_BY_ID
                               else f"f:{next(iter(T.CATALOGUE_BY_ID))}~{focus}")


def test_an_unwatched_item_is_its_daily_episode_exactly_as_before(on):
    item = followed()
    assert daily_edition.watched(item) is None
    assert daily_edition.prompt_for(item) == mixes.prompt_for(
        item, daily_edition.edition_day())
    assert not daily_edition.is_quiet(item)


def test_a_playlist_item_plays_the_event(on, monkeypatch):
    model(monkeypatch, verdicts=[yes()])
    headlines(FIRED)
    run()
    item = followed()
    kind, event = daily_edition.watched(item)
    assert kind == watch.EVENT
    assert daily_edition.prompt_for(item) == event.query
    # The same words the Made for you tile sends: one script for both.
    assert event.query == watch.query_for(event.id)


def test_a_watched_subject_with_nothing_new_is_quiet_and_not_written(on, monkeypatch):
    model(monkeypatch)
    headlines(["Something else entirely happened", "Another unrelated thing"])
    run()
    item = followed()
    assert daily_edition.watched(item) == (watch.QUIET, 0.0)
    assert daily_edition.is_quiet(item)

    class Store:
        def all_mixes(self):
            return [SimpleNamespace(items=[item])]

    assert daily_edition.subjects(Store()) == []
    # And the item still knows its daily words, for a client that plays them.
    assert "The latest on" in daily_edition.prompt_for(item)


def test_quiet_needs_a_watcher_that_is_demonstrably_working(on, monkeypatch):
    model(monkeypatch)
    headlines(["Something else entirely happened", "Another unrelated thing"])
    now = time.time()
    run(now=now)
    item = followed()
    assert daily_edition.is_quiet(item, now)
    # The pass stopped: after two and a half intervals nobody is watching.
    later = now + 2.6 * config.settings.watch_seconds
    watch._forget_snapshot()
    assert daily_edition.watched(item, later) is None
    # The model stopped answering: the same.
    watch._forget_snapshot()
    watch.store().note(model_failed_at=now + 5)
    assert daily_edition.watched(item, now + 10) is None


def test_off_is_off(on, monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, watch=False))
    headlines(FIRED)
    assert run()["detail"].startswith("off")
    assert watch.tiles_for(T.chosen_subjects(["Cal Football"])) == []
    assert watch.for_names(["Cal Football"]) is None


# --- the rails are a title and a direction again -----------------------------

def test_the_rails_edition_is_off_unless_asked_for(monkeypatch):
    monkeypatch.delenv("RAILS_EDITION", raising=False)
    assert config.Settings().rails_edition is False
    monkeypatch.setenv("RAILS_EDITION", "1")
    assert config.Settings().rails_edition is True
    assert config.Settings().daily_edition_active_hours == 48.0


def test_staging_never_runs_the_watcher():
    import spend_guard

    assert spend_guard.FORCED["WATCH"] == "0"


# --- the server's side -------------------------------------------------------

def test_the_server_lists_what_is_followed_and_what_may_be_sent(on, tmp_path,
                                                                 monkeypatch):
    import app as A
    import consent
    import preferences

    prefs = preferences.PreferenceStore(str(tmp_path / "prefs.db"))
    agreed = consent.ConsentStore(str(tmp_path / "consent.db"))
    monkeypatch.setattr(A, "PREFS", prefs)
    monkeypatch.setattr(A, "CONSENT", agreed)
    monkeypatch.setattr(A, "MIXES", mixes.MixStore(str(tmp_path / "mixes.db")))
    prefs.save("a", topics=["Boston Celtics", "Zorblat Quarterly"])
    prefs.save("b", topics=["Boston Celtics"])
    rows = {r["label"].lower(): r for r in A._watch_subjects()}
    assert rows["boston celtics"]["followers"] == 2
    assert rows["boston celtics"]["sendable"]          # FAM's own vocabulary
    assert not rows["zorblat quarterly"]["sendable"]   # only a listener's words
    agreed.record("a", True)
    rows = {r["label"].lower(): r for r in A._watch_subjects()}
    assert rows["zorblat quarterly"]["sendable"]


def test_a_playlist_row_says_quiet_and_an_event_names_it(on, monkeypatch):
    import app as A

    item = followed()
    mix = SimpleNamespace(items=[item])
    model(monkeypatch)
    headlines(["Something else entirely happened", "Another unrelated thing"])
    run()
    body = {"items": [item.as_dict()]}
    A._mix_watch(mix, body)
    assert body["items"][0]["quiet"] is True
    assert body["items"][0]["quiet_since"] == 0.0

    model(monkeypatch, verdicts=[yes()])
    headlines(FIRED, start=20)
    run()
    body = {"items": [item.as_dict()]}
    found = A._mix_watch(mix, body)
    # The title is set last (§716): nothing that orders the mix reads an
    # unwritten event as written.
    assert "episode_title" not in body["items"][0]
    A._mix_event_titles(body, found)
    row = body["items"][0]
    assert "quiet" not in row
    assert row["episode_title"] == "Cal fires Tosh Lupoi after one year"
    assert row["prompt"].startswith("why did Cal fire")
    # And those words are a playlist episode, not a search (§656).
    assert A._mix_plays(mix, row["prompt"])
    assert not A._mix_plays(mix, "why did somebody else do something")
