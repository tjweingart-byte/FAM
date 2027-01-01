"""YourFAM: the tab that replaced Profile (the handoff's tab spec).

The interface draws; these pin what the server hands it, because every screen
in the tab is built on data the server already had - the follow graph, the
inbox, the vibes - and a hub that invented any of it would be the social
surface this project has a rule against.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

import app as appmod
import preferences as prefs_mod
import topics as topics_mod


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    with TestClient(appmod.app) as c:
        yield c


def signed_in(client, email, name, handle):
    client.post("/api/auth/signup", json={"email": email, "password": "password12"})
    client.post("/api/me", json={"name": name, "handle": handle})
    return client.get("/api/auth/me").json()["user_id"]


# --- the interest cap -----------------------------------------------------

def test_a_profile_shows_up_to_five_interests():
    """Five, at the owner's direction in the handoff, and both halves agree."""
    assert prefs_mod.PROFILE_INTERESTS_MAX == 5
    assert topics_mod.PROFILE_INTEREST_SLOTS == 5


TWELVE = ["tech", "money", "sports", "health", "culture", "world",
          "Surfing", "jazz", "Chess", "Sailing", "Ceramics", "Origami"]


def _chosen(client):
    return [r["id"] for r in client.get("/api/profile").json()["interests_chosen"]]


def test_twelve_interests_are_kept_and_five_are_shown(client):
    """§1055, the owner: "up to 12 interests and only 5 should show on their
    profile" - on their own page and on a friend's view of it."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    r = client.post("/api/preferences", json={"chosen_interests": TWELVE})
    assert r.status_code == 200, r.text
    body = client.get("/api/profile").json()
    assert body["interests_limit"] == prefs_mod.INTERESTS_CHOSEN_MAX == 12
    assert _chosen(client) == TWELVE, "a chosen interest was dropped or moved"
    assert [i["id"] for i in body["interests_shown"]] == TWELVE[:5]
    assert client.post("/api/preferences",
                       json={"chosen_interests": TWELVE + ["Gardening"]}).status_code == 422

    beth = TestClient(appmod.app)
    with beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/friends/follow", json={"user_id": me})
        client.post("/api/friends/follow", json={"user_id": her})
        seen = beth.get("/api/person", params={"handle": "ian"})
    assert seen.json()["interests"] == TWELVE[:5]
    assert not [t for t in TWELVE[6:] if t in seen.text], \
        "a friend's page carries interests that are not on the profile"


def test_an_older_app_never_loses_the_interests_it_was_not_sent(client):
    """An app from before the twelve is sent five and saves five as the whole
    set; the rest were chosen elsewhere and are not its to delete."""
    signed_in(client, "ian@b.com", "Ian", "ian")
    client.post("/api/preferences", json={"chosen_interests": TWELVE})
    assert client.get("/api/profile").json()["interests_max"] == 5, \
        "an old editor would offer twelve and save the five it was sent"
    swapped = TWELVE[1:5] + ["Gardening"]
    client.post("/api/preferences", json={"profile_interests": swapped})
    assert _chosen(client) == swapped + TWELVE[5:]
    # An empty list is still "choose for me", and clears them all.
    client.post("/api/preferences", json={"profile_interests": []})
    assert client.get("/api/profile").json()["interests_source"] == "top"


def _stored(client):
    body = client.get("/api/preferences").json()
    return body["interests"], body["topics"]


def _made_for_you(client):
    body = client.get("/api/myfam").json()
    rail = next(r for r in body["sections"] if r["key"] == "from_history")
    return body["taste_source"], rail["topics"][0]["tags"]


def test_a_ticked_interest_steers_made_for_you(client):
    """§1055, the owner: "Steer Made for you". Every one of them, not only
    the five on the profile - a heading, a listed subject and a typed one."""
    signed_in(client, "ian@b.com", "Ian", "ian")
    assert _made_for_you(client)[0] == "startup"
    client.post("/api/preferences", json={"chosen_interests": TWELVE})
    interests, topics = _stored(client)
    assert sorted(interests) == sorted(TWELVE[:6]) and topics == TWELVE[6:]

    # The sixth, which the profile does not draw, leads the rail.
    client.post("/api/preferences", json={"chosen_interests": TWELVE[6:11] + ["health"]})
    shown = [r["id"] for r in client.get("/api/profile").json()["interests_shown"]]
    assert "health" not in shown
    source, first = _made_for_you(client)
    assert source == "taste" and "health" in first, (source, first)


def test_unticking_a_heading_stops_it_and_leaves_a_follow(client):
    """The editor is the only screen that holds a heading, so it is where one
    is turned off; a followed subject is turned off where it is followed."""
    signed_in(client, "ian@b.com", "Ian", "ian")
    client.post("/api/preferences", json={"chosen_interests": ["tech", "money", "jazz"]})
    client.post("/api/preferences", json={"chosen_interests": ["money"]})
    assert _stored(client) == (["money"], ["jazz"])


def test_what_was_only_listened_to_is_offered_and_never_ticked(client):
    """§705: nothing they played may reach Made for you. The editor saves
    every tick, so it may not open with a guess ticked."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    for n in range(4):
        appmod.EVENTS.record(topics_mod.Event(
            me, "complete", f"t{n}", "nvidia chips and ai models", ("tech", "chips")))
    client.post("/api/preferences", json={"topics": ["jazz"]})
    body = client.get("/api/profile").json()
    assert "tech" in [r["id"] for r in body["interests_shown"]], "the page lost its row"
    assert "tech" in [r["id"] for r in body["interests_ranked"]], "it is not on offer"
    assert _chosen(client) == ["jazz"], "a guess was ticked for them"


def test_unfollowing_a_topic_unticks_it(client):
    """A ticked interest steers, so one that stopped may not stay ticked -
    nor be followed again by the next save of the editor."""
    signed_in(client, "ian@b.com", "Ian", "ian")
    client.post("/api/preferences", json={"chosen_interests": ["tech", "jazz", "Surfing"]})
    client.post("/api/preferences", json={"topics": ["Surfing"]})
    assert _chosen(client) == ["tech", "Surfing"]
    client.post("/api/preferences", json={"chosen_interests": ["tech", "Surfing", "Chess"]})
    assert _stored(client) == (["tech"], ["Surfing", "Chess"])


def test_an_older_apps_ticks_still_only_show(client):
    """Its editor says the ticks are what the profile shows, and no more."""
    signed_in(client, "ian@b.com", "Ian", "ian")
    client.post("/api/preferences", json={"profile_interests": ["tech", "money"]})
    assert _stored(client) == ([], [])


def test_the_editors_mark_the_five_that_show():
    page = _interface()
    assert "chosen_interests: identityIntPick.slice()" in page
    assert ".yf-int.extra .yf-int-fill{" in page
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "ios/FAM/FAM/Views/ProfileEdit.swift"),
              encoding="utf-8") as fh:
        swift = fh.read()
    assert "interestsLimit ?? shownInterests" in swift
    assert '"chosen_interests"' in swift and "extra ? 0.18 : 1" in swift


# --- the hub's avatar row -------------------------------------------------

def test_the_circle_is_friends_first_and_lit_only_by_what_is_stored(client):
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    beth = TestClient(appmod.app)
    with beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/friends/follow", json={"user_id": me})
        # A vibe is something she chose to show, so it may light her face.
        beth.post("/api/vibe", json={"query": "why bonds move", "minutes": 3,
                                     "title": "Bonds"})
    mike = TestClient(appmod.app)
    with mike:
        him = signed_in(mike, "mike@b.com", "Mike", "mike")
    client.post("/api/friends/follow", json={"user_id": him})
    client.post("/api/friends/follow", json={"user_id": her})

    circle = client.get("/api/profile").json()["circle"]
    assert [p["handle"] for p in circle] == ["beth"], \
        "a friend request nobody answered put its listener in the circle (§747)"
    by = {p["handle"]: p for p in circle}
    assert by["beth"]["friend"] is True
    assert by["beth"]["vibed"] and by["beth"]["fresh"]


@pytest.mark.usefixtures("everyone_friends")
def test_an_unread_message_rings_nobody(client):
    """§1036: the ring is a story and nothing else. It used to be lit by an
    unread message too, so a tap on a ringed face opened a profile."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    tj = TestClient(appmod.app)
    with tj:
        his = signed_in(tj, "tj@b.com", "TJ Weingart", "tj")
        tj.post("/api/messages", json={"to": me, "text": "listen to this"})
        tj.post("/api/friends/follow", json={"user_id": me})   # friends, §747
    client.post("/api/friends/follow", json={"user_id": his})
    assert client.get("/api/messages").json()["unread"] == 1, "no message was waiting"
    for row in (client.get("/api/profile").json()["circle"][0],
                client.get("/api/circle", params={"notes": 1}).json()["circle"][0]):
        assert row["stories"] == [] and row["fresh"] is False and row["vibed"] is False


def test_nobody_in_the_graph_is_an_empty_circle_not_strangers(client):
    signed_in(client, "ian@b.com", "Ian", "ian")
    assert client.get("/api/profile").json()["circle"] == []


# --- messages say what was shared ------------------------------------------

@pytest.mark.usefixtures("everyone_friends")
def test_a_shared_episode_is_previewed_by_its_subject(client):
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    tj = TestClient(appmod.app)
    with tj:
        signed_in(tj, "tj@b.com", "TJ", "tj")
        tj.post("/api/messages", json={
            "to": me, "query": "what the fed rate decision means for the stock market",
            "minutes": 7, "title": "The rate decision"})
    last = client.get("/api/messages").json()["threads"][0]["last"]
    assert last["kind"] == "episode"
    assert last["topic"] == topics_mod.TAG_LABELS["money"]


@pytest.mark.usefixtures("everyone_friends")
def test_you_finished_it_is_read_off_your_own_completions(client):
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    tj = TestClient(appmod.app)
    with tj:
        his = signed_in(tj, "tj@b.com", "TJ", "tj")
        tj.post("/api/messages", json={"to": me, "query": "why bonds move",
                                       "minutes": 3, "title": "Bonds"})
    first = client.get(f"/api/messages/thread?with={his}").json()["messages"][0]
    assert first["finished"] is False, "a receipt was drawn for nothing heard"
    client.post("/api/event", json={"kind": "complete", "text": "why bonds move"})
    again = client.get(f"/api/messages/thread?with={his}").json()["messages"][0]
    assert again["finished"] is True


# --- the Topic screen -----------------------------------------------------

def test_an_interest_page_generates_nothing_and_ends_on_the_bank(client):
    """Every card is something that already exists; the bank is the tail."""
    body = client.get("/api/interest?id=tech&limit=24").json()
    assert body["label"] == topics_mod.TAG_LABELS["tech"]
    assert body["episodes"], "the tech page was empty on a bank full of tech"
    bank = {t.query for t in topics_mod.TOPIC_BANK if "tech" in topics_mod.topic_tags(t)}
    assert {c["query"] for c in body["episodes"] if c["source"] == "bank"} <= bank
    assert all(c["source"] in ("story", "cache", "bank") for c in body["episodes"])


def test_an_interest_page_is_paged(client):
    first = client.get("/api/interest?id=tech&limit=2").json()
    assert len(first["episodes"]) == 2 and first["more"] is True
    second = client.get("/api/interest?id=tech&limit=2&offset=2").json()
    assert not ({c["query"] for c in first["episodes"]}
                & {c["query"] for c in second["episodes"]})


def test_a_typed_interest_is_matched_on_its_words(client):
    """Something the vocabulary cannot see still gets a page, not an error."""
    body = client.get("/api/interest?id=Surfing&label=Surfing").json()
    assert body["label"] == "Surfing"
    assert body["episodes"] == [] and body["reason"]


def test_friends_vibed_says_why_it_is_empty_without_a_graph(client):
    signed_in(client, "ian@b.com", "Ian", "ian")
    body = client.get("/api/interest?id=money&filter=friends").json()
    assert body["episodes"] == []
    assert "Follow" in body["reason"]


def test_friends_vibed_lists_what_the_circle_vibed_on_the_subject(client):
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    beth = TestClient(appmod.app)
    with beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/vibe", json={
            "query": "what the fed rate decision means for the stock market",
            "minutes": 3, "title": "The rate decision"})
        beth.post("/api/vibe", json={"query": "how sourdough starters work",
                                     "minutes": 3, "title": "Sourdough"})
        beth.post("/api/friends/follow", json={"user_id": me})   # friends, §747
    client.post("/api/friends/follow", json={"user_id": her})
    body = client.get("/api/interest?id=money&filter=friends").json()
    assert [c["title"] for c in body["episodes"]] == ["The rate decision"]
    assert body["episodes"][0]["vibed_by"]["handle"] == "beth"


# --- the interface keeps the spec's shape ----------------------------------

def _interface() -> str:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "static", "index.html"), encoding="utf-8") as fh:
        return fh.read()


def test_the_last_tab_is_yourfam_on_every_tab_bar():
    page = _interface()
    # Six since §181: Messages became a tab with a bar of its own. Five
    # since the 11.3 packet, when exploreFAM's reel and its bar went. Six
    # again since §691: a playlist's own page carries the tabs.
    assert page.count('<div class="lbl">yourFAM</div>') == page.count('<div class="tabbar">') == 6
    assert '<div class="lbl">Profile</div>' not in page


def test_what_came_off_the_hub_stays_off_it():
    """The spec's "removed on purpose, so don't bring these back"."""
    page = _interface()
    start = page.index("  function renderProfile(p, o){")
    end = page.index("  function loadHubMessages(){")
    body = page[start:end]
    assert "This month" not in body
    assert "thread-row" not in body
    assert "From your FAM" not in body


def test_the_chat_composer_has_no_vibe_button():
    """Sending is just sending: VIBE! in the composer mixed a share with a vibe."""
    page = _interface()
    start = page.index('<section class="screen" id="screen-thread">')
    end = page.index("</section>", start)
    assert "VIBE" not in page[start:end].upper().replace("VIBES", "")


def test_two_friends_vibing_the_same_episode_both_get_their_badge(client):
    """One row per episode would keep only the later of the two."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    ids = []
    for email, name, handle in (("beth@b.com", "Beth", "beth"),
                                ("mike@b.com", "Mike", "mike")):
        other = TestClient(appmod.app)
        with other:
            ids.append(signed_in(other, email, name, handle))
            other.post("/api/friends/follow", json={"user_id": me})   # §747
            other.post("/api/vibe", json={"query": "why bonds move",
                                          "minutes": 3, "title": "Bonds"})
    for uid in ids:
        client.post("/api/friends/follow", json={"user_id": uid})
    circle = client.get("/api/profile").json()["circle"]
    assert len(circle) == 2 and all(p["vibed"] for p in circle), circle


def test_edit_profile_never_replaces_topics_with_a_list_it_never_loaded():
    """`topics` is replaced wholesale, so appending to an unloaded list would
    wipe every topic somebody chose."""
    page = _interface()
    start = page.index("  function saveIdentityInterests(){")
    body = page[start:page.index("\n  }\n", start)]
    assert "Array.isArray(PREF_CHOICES.topics)" in body
    assert "PREF_CHOICES.topics) || []" not in body


def test_a_friends_vibes_are_stories_for_24_hours(client, monkeypatch):
    """27/09 packet: a face with the VIBE badge plays that friend's vibes
    like stories, oldest first, and the story comes down after 24 hours -
    off the avatar row, never off their profile."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    beth = TestClient(appmod.app)
    with beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/vibe", json={"query": "why bonds move", "minutes": 2, "title": "Bonds"})
        beth.post("/api/vibe", json={"query": "what the eagles changed", "minutes": 2,
                                     "title": "Eagles"})
        beth.post("/api/friends/follow", json={"user_id": me})   # friends, §747
    client.post("/api/friends/follow", json={"user_id": her})

    row = client.get("/api/profile").json()["circle"][0]
    assert row["vibed"] and [s["title"] for s in row["stories"]] == ["Bonds", "Eagles"]
    assert len(client.get("/api/person", params={"handle": "beth"}).json()["vibes"]) == 2

    later = appmod.time.time() + appmod.CIRCLE_VIBE_WINDOW + 60
    monkeypatch.setattr(appmod.time, "time", lambda: later)
    row = client.get("/api/profile").json()["circle"][0]
    assert not row["vibed"] and not row["fresh"] and row["stories"] == []
    person = client.get("/api/person", params={"handle": "beth"}).json()
    # A vibe stays on the profile for good; only the story comes down.
    assert len(person["vibes"]) == 2 and person["vibe_count"] == 2


def test_saved_and_vibed_episodes_can_be_filed_in_folders(client):
    """After §161: a listener makes folders on each shelf, names them, and
    chooses the folder for each episode. The two shelves keep their own
    folders; deleting a folder unfiles, never deletes."""
    signed_in(client, "ian@b.com", "Ian", "ian")
    client.post("/api/vibe", json={"query": "why bonds move", "minutes": 2, "title": "Bonds"})
    client.post("/api/saved", json={"query": "how tides work", "minutes": 2, "title": "Tides"})

    gym = client.post("/api/saved/folders", json={"name": "Gym", "kind": "vibe"}).json()["folder"]
    commute = client.post("/api/saved/folders", json={"name": "Commute"}).json()["folder"]
    assert [f["name"] for f in client.get("/api/vibes").json()["folders"]] == ["Gym"]
    assert [f["name"] for f in client.get("/api/saved").json()["folders"]] == ["Commute"]

    # A vibe goes in a vibe folder, and not in a saved one.
    assert client.post("/api/vibes/file", json={"query": "why bonds move", "minutes": 2,
                                                "folder_id": commute["id"]}).status_code == 400
    assert client.post("/api/vibes/file", json={"query": "why bonds move", "minutes": 2,
                                                "folder_id": gym["id"]}).json()["folder_id"] == gym["id"]
    body = client.get("/api/vibes").json()
    assert body["vibes"][0]["folder_id"] == gym["id"] and body["folders"][0]["items"] == 1

    item = client.get("/api/saved").json()["items"][0]
    assert client.post(f"/api/saved/{item['id']}/move",
                       json={"folder_id": commute["id"]}).json()["item"]["folder_id"] == commute["id"]
    assert client.post(f"/api/saved/{item['id']}/move",
                       json={"folder_id": gym["id"]}).status_code == 400

    # Renamed, then deleted: the vibe is still there, just unfiled.
    client.post(f"/api/saved/folders/{gym['id']}", json={"name": "Lifting"})
    assert client.get("/api/vibes").json()["folders"][0]["name"] == "Lifting"
    client.delete(f"/api/saved/folders/{gym['id']}")
    body = client.get("/api/vibes").json()
    assert body["folders"] == [] and body["vibes"][0]["folder_id"] == ""


def test_the_place_they_gave_is_shown_under_their_name(client):
    """10.7 packet: a location on the profile is printed under the name, on
    their own page and on the page a friend opens - just what they wrote,
    whichever parts they gave."""
    signed_in(client, "lou@b.com", "Lou", "lou")
    client.post("/api/preferences", json={"city": "San Francisco", "region": "CA",
                                           "country": "USA"})
    assert client.get("/api/profile").json()["location"] == "San Francisco, CA, USA"
    viewer = TestClient(appmod.app)
    with viewer:
        signed_in(viewer, "vi@b.com", "Vi", "vi")
        assert viewer.get("/api/person", params={"handle": "lou"}).json()[
            "location"] == "San Francisco, CA, USA"
        # Only a country is only a country; nothing given is nothing shown.
        client.post("/api/preferences", json={"city": "", "region": "", "country": "Canada"})
        assert viewer.get("/api/person", params={"handle": "lou"}).json()["location"] == "Canada"
        client.post("/api/preferences", json={"country": ""})
        assert viewer.get("/api/person", params={"handle": "lou"}).json()["location"] == ""
    page = _interface()
    # Beside the handle in YourFAM's hero since §341; absent when not given.
    assert "'<div class=\"yf-place\">' + (p.location ? escapeHtml(p.location) + ' · ' : '')" in page
    # And beside the handle in a friend's hero since §345.
    assert "'<div class=\"yf-place\">' + (pub.location ? escapeHtml(pub.location) + ' · ' : '')" in page
