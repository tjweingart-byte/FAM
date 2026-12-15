"""§913: a playlist's "Trending in <subject>" is a pick - popular, but still
relevant to the listener - and a title names what its script says.

The owner's 12.14 notes: "Define 'Trending' - popular, but still relevant to
ME", over a Monday "Trending Sports Story" that played a World Cup slalom
titled "The Sports Story Dominating Monday's Headlines" when the listener
wanted the Sunday night comeback.
"""
from __future__ import annotations

import time

import episode_intelligence as ei
import episode_title
import mix_trending
import mixes
import stories
from cache import normalize_query

SKI = ("Pinheiro Braathen completes Val d'Isere slalom double",
       "Pinheiro Braathen wins the Val d'Isere slalom: what is happening and why it matters")
SNF = ("Eagles rally from 17 down to beat Cowboys on Sunday Night Football",
       "Eagles comeback beats Cowboys on Sunday Night Football: what is happening and why it matters")
FED = ("Fed holds rates steady", "The Fed holds rates: what is happening and why it matters")


def _story(pair, coverage, tags=("sports",)):
    title, query = pair
    return stories.Story(subject=title, title=title, angle="", query=query,
                         tags=tags, coverage=coverage, first_seen=time.time())


def _edition():
    # The slalom is the more widely run of the two sports stories.
    return [_story(SKI, 80), _story(SNF, 60), _story(FED, 200, ("business",))]


# --- the item ---------------------------------------------------------------
def test_typed_trending_topic_becomes_the_pick():
    item = mixes.custom_item("Trending Sports Story")
    assert item.id == "t:sports" and item.trending
    assert item.title == "Trending in Sports"
    assert not item.custom and not item.follow


def test_a_trending_topic_saved_before_911_reads_as_the_pick():
    stored = {"id": "q:abc", "title": "Trending Sports Story",
              "query": "Trending Sports Story", "custom": True, "added_by": "u1"}
    item = mixes.MixItem.from_dict(stored)
    assert item.id == "t:sports" and item.added_by == "u1"
    # And it stores and reads back as itself.
    again = mixes.MixItem.from_dict(item.stored_dict())
    assert again == item


def test_only_catalogue_subjects_become_picks():
    for typed in ("a stoic quote", "Top stories", "Trending Stock/Finance",
                  "founders lesson of the day"):
        assert mixes.trending_subject(typed) == "", typed
    assert mixes.trending_subject("top NFL story") == "nfl"
    assert mixes.trending_subject("what's trending in business") == "business"


def test_clean_items_takes_the_id_back():
    assert [i.id for i in mixes.clean_items(["t:sports", "f:nfl"])] == ["t:sports", "f:nfl"]


def test_its_shared_words_are_the_subjects_top_five():
    """With nothing in the edition, it plays what a follower of the subject
    plays: one episode for both."""
    pick = mixes.trending_item("t:sports")
    follow = mixes.followed_item("f:sports")
    assert mixes.daily_prompt(pick) == mixes.daily_prompt(follow)
    assert mixes.is_roundup(mixes.prompt_for(pick))


# --- the pick -----------------------------------------------------------------
def test_candidates_are_the_editions_stories_in_the_subject():
    titles = [s.title for s in mix_trending.candidates("sports", _edition())]
    assert titles == [SKI[0], SNF[0]]
    assert [s.title for s in mix_trending.candidates("nfl", _edition())] == [SNF[0]]


def test_with_nothing_chosen_the_most_covered_story_plays():
    found = mix_trending.pick("sports", _edition())
    assert found.story.title == SKI[0] and found.why == mix_trending.WHY_POPULAR


def test_a_followed_team_beats_a_wider_story():
    for interests in (("Philadelphia Eagles",), ("nfl",), ("Dallas Cowboys",)):
        found = mix_trending.pick("sports", _edition(), interests)
        assert found.story.title == SNF[0], interests
        assert found.why == mix_trending.WHY_FOLLOWED


def test_the_playlists_own_rows_are_choices():
    followed = mixes.clean_items(["f:nfl~Eagles"])
    found = mix_trending.pick("sports", _edition(), (), followed=followed)
    assert found.story.title == SNF[0]


def test_a_team_in_another_league_is_not_the_followed_one():
    found = mix_trending.pick("sports", _edition(), ("Charlotte Hornets",))
    assert found.story.title == SKI[0]


def test_a_heading_everyone_shares_is_no_reason():
    found = mix_trending.pick("sports", _edition(), ("sports",))
    assert found.why == mix_trending.WHY_POPULAR


def test_a_heard_story_is_never_offered_again():
    heard = {normalize_query(SNF[1])}
    found = mix_trending.pick("sports", _edition(), ("nfl",), heard)
    assert found.story.title == SKI[0]
    heard.add(normalize_query(SKI[1]))
    assert mix_trending.pick("sports", _edition(), ("nfl",), heard) is None


def test_plays_knows_every_story_it_could_pick():
    assert mix_trending.plays("sports", _edition(), SNF[1])
    assert not mix_trending.plays("sports", _edition(), FED[1])


# --- the title ----------------------------------------------------------------
SCRIPT = (
    "On Sunday in Val d'Isere, Switzerland's Meillard led after the first run, "
    "then skied out near the finish. Brazil's Lucas Pinheiro Braathen took the "
    "win. It completed a weekend double for Pinheiro Braathen, who won "
    "Saturday's giant slalom too. He had to get through his own scare on the "
    "way. Pinheiro Braathen had been sent airborne early on the run. He was "
    "battling worsening conditions and fading light on the notoriously "
    "demanding Face de Bellevarde.")


def test_a_title_of_request_words_is_refused():
    assert not episode_title.names_its_story(
        "The Sports Story Dominating Monday's Headlines", SCRIPT)
    assert episode_title.acceptable(
        "The Sports Story Dominating Monday's Headlines", "q", SCRIPT) == ""


def test_a_title_naming_the_story_is_kept():
    for title in ("Pinheiro Braathen Sweeps Val d'Isere",
                  "Brazil's Skier Completes a Weekend Double"):
        assert episode_title.acceptable(title, "q", SCRIPT) == title


def test_settle_falls_to_the_brief_when_the_writers_names_nothing():
    assert episode_title.settle("The Story Everyone Is Talking About Today",
                                "Pinheiro Braathen's Val d'Isere Double",
                                "q", SCRIPT) == "Pinheiro Braathen's Val d'Isere Double"


def test_no_script_or_a_short_one_judges_nothing():
    title = "The Sports Story Dominating Monday's Headlines"
    assert episode_title.acceptable(title, "q") == title
    assert episode_title.names_its_story(title, "Too short to judge.")


def test_the_house_episodes_keep_their_titles():
    import house_episodes

    for ep in house_episodes.EPISODES:
        script = getattr(ep, "script", "") or " ".join(getattr(ep, "sentences", ()) or ())
        assert episode_title.names_its_story(ep.title, script), ep.title


# --- the opening ----------------------------------------------------------------
def test_the_plan_names_where_as_a_slot():
    assert "opening_where" in ei.OUTLINE_SCHEMA["required"]
    brief = ei.fallback_brief("who won the slalom", "test")
    ei._outline_from(brief, {"beats": [{"does": "what the result was", "needs": []}],
                             "opening_who": "the winner",
                             "opening_where": "the venue and the country it is in"}, 2)
    assert brief.outline_opening["where"] == "the venue and the country it is in"
    assert "where - the venue" in ei.build_outline_note(brief)


def test_the_writer_is_told_to_place_what_listeners_cannot():
    brief = ei.fallback_brief("who won the slalom", "test")
    ei._outline_from(brief, {"beats": [{"does": "what the result was", "needs": []}],
                             "opening_where": "the venue and its country"}, 2)
    assert "in the French Alps" in ei.build_outline_note(brief)
    # No place slot, no placing line: the instructions do not grow (§913).
    ei._outline_from(brief, {"beats": [{"does": "what the result was", "needs": []}],
                             "opening_who": "the winner"}, 2)
    assert "French Alps" not in ei.build_outline_note(brief)


# --- the playlist, per viewer ------------------------------------------------------
def test_the_row_plays_each_viewers_pick(monkeypatch):
    import app as appmod
    import trending_bank

    edition = _edition()
    monkeypatch.setattr(trending_bank, "stories_in_memory", lambda now=None: edition)
    monkeypatch.setattr(trending_bank, "edition_in_memory", lambda now=None: None)
    chosen = {"eagles-fan": ("nfl",), "nobody": ()}
    monkeypatch.setattr(appmod, "_chosen_interests", lambda user: chosen.get(user, ()))
    mix = mixes.Mix("m1", "owner", "Monday", mixes.clean_items(["t:sports"]),
                    time.time(), time.time())
    shared = mixes.daily_prompt(mix.items[0])
    for viewer, want in (("eagles-fan", SNF), ("nobody", SKI)):
        body = {"items": [i.as_dict() for i in mix.items]}
        appmod._mix_trending(viewer, mix, body, [])
        out = body["items"][0]
        assert out["prompt"] == want[1], viewer
        assert out["trending_pick"]["title"] == want[0]
        assert out["minutes"] == appmod.BROWSE_MINUTES
        assert out["daily_prompt"] == shared


def test_with_nothing_in_the_subject_the_row_keeps_its_top_five(monkeypatch):
    import app as appmod
    import trending_bank

    monkeypatch.setattr(trending_bank, "stories_in_memory", lambda now=None: [])
    mix = mixes.Mix("m1", "owner", "Monday", mixes.clean_items(["t:sports"]),
                    time.time(), time.time())
    body = {"items": [i.as_dict() for i in mix.items]}
    before = dict(body["items"][0])
    appmod._mix_trending("anyone", mix, body, [])
    assert body["items"][0] == before


def test_two_typed_topics_that_read_as_one_pick_are_one_row(tmp_path):
    store = mixes.MixStore(str(tmp_path / "m.db"))
    mix = store.create("u1", "Monday", [{"query": "Trending Sports Story"},
                                        {"query": "Fed rate decision"}])
    # Written before §913: two typed topics, both asking for sports' trending.
    import json
    raw = json.dumps([
        {"id": "q:a", "title": "Trending Sports Story", "query": "Trending Sports Story", "custom": True},
        {"id": "q:b", "title": "top sports story", "query": "top sports story", "custom": True},
        {"id": "q:c", "title": "Fed", "query": "Fed rate decision", "custom": True}])
    with store._conn() as db:
        db.execute("UPDATE mixes SET items = ? WHERE id = ?", (raw, mix.id))
    ids = [i.id for i in store.get("u1", mix.id).items]
    assert ids == ["t:sports", "q:c"]
