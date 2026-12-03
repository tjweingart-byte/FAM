"""The follow graph, and sending an episode to somebody inside the app."""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod
import messages as messages_mod
import social as social_mod


@pytest.fixture
def store(tmp_path):
    return messages_mod.MessageStore(str(tmp_path / "messages.db"))


@pytest.fixture
def graph(tmp_path):
    social = social_mod.SocialStore(str(tmp_path / "social.db"))
    social.set_person("a", "Ana", "ana")
    social.set_person("b", "Ben", "ben")
    social.set_person("c", "Cy", "cy")
    return social


# --- the follow graph -----------------------------------------------------

def test_following_is_one_sided_and_friendship_is_the_mutual_case(graph):
    """Asymmetric like the copy already says, and mutuals derived rather than
    stored - so there is no accept step to get wrong and no way for the two
    directions to disagree."""
    graph.follow("a", "b")
    assert graph.is_following("a", "b") and not graph.is_following("b", "a")
    assert graph.friends("a") == []
    graph.follow("b", "a")
    assert [p["handle"] for p in graph.friends("a")] == ["ben"]


def test_following_twice_changes_nothing(graph):
    assert graph.follow("a", "b") is True
    assert graph.follow("a", "b") is False


def test_nobody_can_follow_themselves(graph):
    """Not a moral position: friends is the intersection of following and
    followers, so a self-follow puts everybody in their own circle."""
    with pytest.raises(social_mod.SocialError):
        graph.follow("a", "a")


def test_counts_are_derived_rather_than_kept(graph):
    """A denormalised counter is a number that can be wrong, and this app has
    a rule about inventing numbers on a profile page."""
    graph.follow("a", "b")
    graph.follow("c", "b")
    assert graph.follow_counts("b") == {"following": 0, "followers": 2,
                                        "friends": 0}


def test_the_counts_include_friends(graph):
    """The reported bug: a mutual follow read back as "0 friends, 1 following,
    1 follower". Two screens print `follows.friends` and this returned only the
    two directions, so `undefined || 0` put a zero next to the pair that make
    it a one - three numbers contradicting each other on the one page with a
    rule against inventing any."""
    graph.follow("a", "b")
    assert graph.follow_counts("a")["friends"] == 0, "one-way is not a friend"
    graph.follow("b", "a")
    assert graph.follow_counts("a")["friends"] == 1
    assert graph.follow_counts("b")["friends"] == 1


def test_the_friend_count_and_the_friend_list_can_never_disagree(graph):
    """Counted in SQL, listed as a set intersection. Two definitions of what a
    friend is would be the bug this module avoids by never storing mutuality,
    so every arrangement is checked against the list rather than a number."""
    graph.follow("a", "b")
    graph.follow("b", "a")
    graph.follow("a", "c")
    graph.follow("c", "b")
    for who in ("a", "b", "c"):
        assert graph.follow_counts(who)["friends"] == len(graph.friends(who)), who


def test_a_missing_listener_counts_zero_friends_rather_than_nothing(graph):
    """A key that is absent and a key that is zero read the same in Python and
    differently in JavaScript, which is exactly how this shipped."""
    assert graph.follow_counts("nobody") == {"following": 0, "followers": 0,
                                             "friends": 0}


def test_people_can_be_found_by_handle_or_name(graph):
    assert [p["handle"] for p in graph.find_people("be")] == ["ben"]
    assert [p["handle"] for p in graph.find_people("An")] == ["ana"]


def test_a_one_letter_search_returns_nothing(graph):
    """It would return most of the listener table, which is a directory dump
    rather than a search."""
    assert graph.find_people("a") == []


def test_somebody_with_no_handle_is_not_in_the_directory(graph):
    graph.seen("ghost")
    assert graph.find_people("gh") == []


def test_deleting_a_listener_removes_them_from_both_directions(graph):
    """Otherwise they stay in somebody else's follower count, pointing at an id
    that no longer resolves to a person."""
    graph.follow("a", "b")
    graph.follow("b", "a")
    graph.forget("b")
    assert graph.follow_counts("a") == {"following": 0, "followers": 0,
                                       "friends": 0}


# --- messages -------------------------------------------------------------

def test_a_thread_id_is_the_same_from_both_sides(store):
    """Derived rather than allocated, so two people opening the conversation at
    once cannot create two threads and split the history."""
    assert messages_mod.thread_id("a", "b") == messages_mod.thread_id("b", "a")


def test_you_cannot_message_yourself(store):
    with pytest.raises(messages_mod.MessageError):
        store.send("a", "a", text="hello")


def test_an_episode_share_carries_the_question_and_not_the_audio(store):
    """The whole cost design: a share is a row pointing at a query whose script
    already exists, so sending an episode to ten people costs ten rows and not
    ten episodes."""
    message = store.send("a", "b", kind="episode", query="why bonds move",
                         minutes=3, title="Bonds")
    assert message.query == "why bonds move" and message.minutes == 3
    assert message.text == ""


def test_an_episode_share_needs_a_question(store):
    with pytest.raises(messages_mod.MessageError):
        store.send("a", "b", kind="episode", query="")


def test_an_empty_text_message_is_refused(store):
    with pytest.raises(messages_mod.MessageError):
        store.send("a", "b", text="   ")


def test_a_thread_reads_oldest_first(store):
    store.send("a", "b", text="first", at=100)
    store.send("b", "a", text="second", at=200)
    assert [m.text for m in store.thread("a", "b")] == ["first", "second"]


def test_the_inbox_shows_the_last_message_per_conversation(store):
    store.send("a", "b", text="old", at=100)
    store.send("a", "b", text="new", at=200)
    store.send("a", "c", text="elsewhere", at=150)
    inbox = store.inbox("a")
    assert len(inbox) == 2
    assert inbox[0]["last"]["text"] == "new"


def test_unread_counts_only_what_arrived_for_you(store):
    store.send("a", "b", text="hello")
    assert store.unread_total("b") == 1
    assert store.unread_total("a") == 0


def test_opening_a_thread_marks_it_read(store):
    store.send("a", "b", text="hello", at=100)
    store.mark_read("b", "a", at=200)
    assert store.unread_total("b") == 0


def test_a_message_arriving_after_a_read_is_unread_again(store):
    store.send("a", "b", text="hello", at=100)
    store.mark_read("b", "a", at=200)
    store.send("a", "b", text="again", at=300)
    assert store.unread_total("b") == 1


def test_mine_is_reported_rather_than_the_senders_id(store):
    """The client needs to know which side to draw the bubble on, and does not
    need somebody else's listener id to do it."""
    message = store.send("a", "b", text="hello")
    assert message.as_dict("a")["mine"] is True
    assert "sender" not in message.as_dict("b")


def test_deleting_a_listener_removes_their_side_of_a_conversation(store):
    """The other person's messages stay: those are their words, not this
    listener's data."""
    store.send("a", "b", text="mine")
    store.send("b", "a", text="theirs")
    store.forget("a")
    assert [m.text for m in store.thread("a", "b")] == ["theirs"]


# --- through the app ------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    with TestClient(appmod.app) as c:
        yield c


def signed_in(client, email, name, handle):
    client.post("/api/auth/signup", json={"email": email, "password": "password12"})
    client.post("/api/me", json={"name": name, "handle": handle})
    return client.get("/api/auth/me").json()["user_id"]


def test_two_listeners_can_find_follow_and_message_each_other(client):
    ana = signed_in(client, "ana@b.com", "Ana", "ana")
    client.post("/api/auth/logout")
    signed_in(client, "ben@b.com", "Ben", "ben")

    found = client.get("/api/people?q=ana").json()["people"]
    assert [p["handle"] for p in found] == ["ana"]
    assert found[0]["following"] is False

    assert client.post("/api/friends/follow",
                       json={"handle": "ana"}).json()["counts"]["following"] == 1
    # Following is not enough: a message goes only between friends (§520).
    one_way = client.post("/api/messages", json={"to": ana, "text": "hi"})
    assert one_way.status_code == 403
    assert one_way.json()["error"] == "You can message people who follow you back."

    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "ana@b.com", "password": "password12"})
    client.post("/api/friends/follow", json={"handle": "ben"})
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "ben@b.com", "password": "password12"})
    sent = client.post("/api/messages", json={
        "to": ana, "query": "why bonds move", "minutes": 3, "title": "Bonds"})
    assert sent.status_code == 200, sent.text
    assert sent.json()["message"]["kind"] == "episode"

    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "ana@b.com", "password": "password12"})
    inbox = client.get("/api/messages").json()
    assert inbox["unread"] == 1
    assert inbox["threads"][0]["name"] == "Ben"


def test_a_search_never_returns_yourself(client):
    signed_in(client, "ana@b.com", "Ana", "ana")
    assert client.get("/api/people?q=ana").json()["people"] == []


def test_following_somebody_who_does_not_exist_is_a_404(client):
    signed_in(client, "ana@b.com", "Ana", "ana")
    assert client.post("/api/friends/follow",
                       json={"handle": "nobody"}).status_code == 404


def test_friends_need_an_account(client):
    assert client.get("/api/friends").status_code == 401
    assert client.get("/api/messages").status_code == 401


# --- new followers, and what clears them ----------------------------------
#
# There is no push and will not be until the app exists, so "___ started
# following you" is answered the next time this listener's own app asks. The
# question is a query over the follow graph's own timestamps against one column
# saying when they last looked - not a second table with its own read state.


def test_a_new_follower_is_reported_until_the_tab_is_opened(client):
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    nadia = TestClient(appmod.app)
    with nadia:
        signed_in(nadia, "nadia@b.com", "Nadia", "nadia")
        nadia.post("/api/friends/follow", json={"user_id": me})

    fresh = client.get("/api/friends").json()["new_followers"]
    assert [p["handle"] for p in fresh] == ["nadia"]
    assert fresh[0]["follows_back"] is False, \
        "Follow back was not offered to somebody who is not followed"

    # Asking again does not clear it: a badge that cleared itself the moment
    # something drew it would be a count nobody got to read.
    assert len(client.get("/api/friends").json()["new_followers"]) == 1

    client.post("/api/friends/seen")
    assert client.get("/api/friends").json()["new_followers"] == []


def test_somebody_already_followed_is_not_offered_a_follow_back(client):
    """Offering it there is a control that cannot do anything."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    beth = TestClient(appmod.app)
    with beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        client.post("/api/friends/follow", json={"user_id": her})
        beth.post("/api/friends/follow", json={"user_id": me})
    fresh = client.get("/api/friends").json()["new_followers"]
    assert [p["follows_back"] for p in fresh] == [True]


def test_a_follower_arriving_after_a_look_is_new_again(client):
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    first = TestClient(appmod.app)
    with first:
        signed_in(first, "beth@b.com", "Beth", "beth")
        first.post("/api/friends/follow", json={"user_id": me})
    client.post("/api/friends/seen")
    assert client.get("/api/friends").json()["new_followers"] == []

    later = TestClient(appmod.app)
    with later:
        signed_in(later, "nadia@b.com", "Nadia", "nadia")
        later.post("/api/friends/follow", json={"user_id": me})
    assert [p["handle"] for p in
            client.get("/api/friends").json()["new_followers"]] == ["nadia"]


# --- another listener's profile -------------------------------------------
#
# Only what they chose to publish. What somebody has listened to is theirs,
# and this endpoint exists precisely because that line needed drawing in code
# rather than by having no endpoint at all.


def test_a_person_profile_carries_only_what_they_published(client):
    signed_in(client, "ian@b.com", "Ian", "ian")
    beth = TestClient(appmod.app)
    with beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/preferences", json={"interests": ["tech", "sports"]})
        mix = beth.post("/api/mixes", json={"name": "Morning",
                                            "topic_ids": ["ai-agents"]}).json()
        beth.patch(f"/api/mixes/{mix['id']}", json={"public": True})
        beth.post("/api/mixes", json={"name": "Private one", "public": False,
                                      "topic_ids": ["fed-next-move"]})
        beth.post("/api/vibe", json={"query": "why bonds move", "title": "Bonds",
                                     "minutes": 2})
        # Behaviour, which must not reach anybody else.
        for _ in range(4):
            beth.post("/api/event", json={"kind": "complete",
                                          "topic_id": "ai-agents"})
        client.post("/api/friends/follow", json={"user_id": her})
        # Friends (§745): a request alone opens no vibes or interests.
        beth.post("/api/friends/follow", json={"handle": "ian"})

    body = client.get("/api/person?handle=beth").json()
    assert body["name"] == "Beth" and body["handle"] == "beth"
    assert [m["name"] for m in body["mixes"]] == ["Morning"], \
        "a private mix reached somebody else's screen"
    assert [v["title"] for v in body["vibes"]] == ["Bonds"]
    assert body["vibe_count"] == 1
    assert set(body["interests"]) == {"tech", "sports"}

    # The line this endpoint exists to keep.
    for leaked in ("played", "finished", "searched", "open_threads",
                   "subjects", "user_id", "listener"):
        assert leaked not in body, f"{leaked!r} reached another listener"


def test_a_hidden_interest_does_not_reach_another_listener(client):
    """"Which topics they choose to publicly share", from the edit screen. The
    hidden set is stored rather than the shared one, so an existing row means
    "all of them" - the alternative defaults every profile in the app to an
    empty pill row that reads as broken."""
    signed_in(client, "ian@b.com", "Ian", "ian")
    beth = TestClient(appmod.app)
    with beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/preferences", json={"interests": ["tech", "sports", "money"]})
        beth.post("/api/preferences", json={"hidden_interests": ["sports"]})
        client.post("/api/friends/follow", json={"user_id": her})
        beth.post("/api/friends/follow", json={"handle": "ian"})   # friends, §745
        # Their own screen still shows all of them: hiding is about the
        # profile, not about the ranker or the editor.
        theirs = beth.get("/api/preferences").json()
        assert set(theirs["interests"]) == {"tech", "sports", "money"}
        assert theirs["hidden_interests"] == ["sports"]

    body = client.get("/api/person?handle=beth").json()
    assert set(body["interests"]) == {"tech", "money"}
    assert "sports" not in body["interests"]


def test_a_person_nobody_can_find_is_a_404(client):
    signed_in(client, "ian@b.com", "Ian", "ian")
    assert client.get("/api/person?handle=nobody").status_code == 404
    # And an id alone is not a way in: the graph is the boundary.
    assert client.get("/api/person?user_id=anon_made_up").status_code == 404


# --- a conversation that updates itself (§107) -----------------------------
#
# The reported bug: "when I stay in the chat with someone, the messages they
# send don't automatically appear". They did not appear at all - the thread was
# fetched once, when the screen opened, so two people talking had to leave the
# chat and come back to see each other. That is not a slow chat; it is a chat
# that does not work.


def test_a_thread_can_be_topped_up_from_a_cursor(store):
    first = store.send("a", "b", text="one")
    second = store.send("b", "a", text="two")
    assert [m.text for m in store.thread("a", "b")] == ["one", "two"]
    assert [m.text for m in store.thread("a", "b", after_id=first.id)] == ["two"]
    assert store.thread("a", "b", after_id=second.id) == []


def test_the_cursor_is_an_id_rather_than_a_timestamp(store):
    """Two messages can share a `time.time()`, and a `> at` cursor silently
    drops the second of any such pair - which on a chat is a lost message."""
    a = store.send("a", "b", text="one", at=1000.0)
    b = store.send("b", "a", text="two", at=1000.0)
    assert a.at == b.at
    assert [m.text for m in store.thread("a", "b", after_id=a.id)] == ["two"]


def test_only_what_arrived_for_this_listener_raises_a_banner(store):
    """A notification about your own message only looks obviously wrong after
    it ships."""
    mine = store.send("a", "b", text="from me")
    theirs = store.send("b", "a", text="to me")
    assert [m.id for m in store.arrived_for("a")] == [theirs.id]
    assert [m.id for m in store.arrived_for("b")] == [mine.id]
    assert store.arrived_for("a", after_id=theirs.id) == []


def test_the_starting_cursor_is_the_newest_message_already_there(store):
    """Without it, opening the app raises a banner for every message ever sent
    to this listener - the standard way this feature is got wrong."""
    assert store.latest_id("a") == 0
    store.send("a", "b", text="from me")
    assert store.latest_id("a") == 0, "your own message is not news to you"
    theirs = store.send("b", "a", text="to me")
    assert store.latest_id("a") == theirs.id


@pytest.mark.usefixtures("everyone_friends")
def test_the_thread_endpoint_returns_only_what_is_new(client):
    ana = signed_in(client, "ana@b.com", "Ana", "ana")
    client.post("/api/auth/logout")
    signed_in(client, "ben@b.com", "Ben", "ben")
    client.post("/api/messages", json={"to": ana, "text": "first"})

    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "ana@b.com", "password": "password12"})
    them = client.get("/api/messages").json()["threads"][0]["with"]
    opened = client.get("/api/messages/thread", params={"with": them}).json()
    assert [m["text"] for m in opened["messages"]] == ["first"]
    assert opened["partial"] is False and opened["head"] == opened["messages"][-1]["id"]

    quiet = client.get("/api/messages/thread",
                       params={"with": them, "since": opened["head"]}).json()
    assert quiet["messages"] == []
    assert quiet["partial"] is True
    assert quiet["head"] == opened["head"], \
        "an empty poll must still hand back a cursor, or the client has none"


@pytest.mark.usefixtures("everyone_friends")
def test_notifications_report_a_message_and_a_follow_together(client):
    """One poll for both, because the interface asks both questions from the
    same timer and two endpoints is two things to keep in step."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    start = client.get("/api/notifications", params={"bootstrap": True}).json()
    assert start["messages"] == [] and start["follows"] == []

    nadia = TestClient(appmod.app)
    with nadia:
        signed_in(nadia, "nadia@b.com", "Nadia", "nadia")
        nadia.post("/api/friends/follow", json={"user_id": me})
        nadia.post("/api/messages", json={"to": me, "text": "hello"})

    news = client.get("/api/notifications", params={"since": start["head"]}).json()
    assert [m["text"] for m in news["messages"]] == ["hello"]
    assert news["messages"][0]["from"]["name"] == "Nadia"
    assert news["messages"][0]["from"]["handle"] == "nadia", \
        "tapping the banner opens the chat, so it has to say who with"
    assert [p["handle"] for p in news["follows"]] == ["nadia"]
    assert news["unread"] == 1

    # And the same poll again says nothing new, rather than saying it twice.
    assert client.get("/api/notifications",
                      params={"since": news["head"]}).json()["messages"] == []


@pytest.mark.usefixtures("everyone_friends")
def test_bootstrapping_never_announces_what_was_already_there(client):
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    nadia = TestClient(appmod.app)
    with nadia:
        signed_in(nadia, "nadia@b.com", "Nadia", "nadia")
        nadia.post("/api/messages", json={"to": me, "text": "sent while away"})

    start = client.get("/api/notifications", params={"bootstrap": True}).json()
    assert start["messages"] == [], "the app announced a message it had already"
    assert start["head"] > 0
    assert start["unread"] == 1, "it is still unread, it is just not news"
    assert client.get("/api/notifications",
                      params={"since": start["head"]}).json()["messages"] == []


@pytest.mark.usefixtures("everyone_friends")
def test_reading_one_conversation_does_not_silence_another(client):
    """Read state is about a thread somebody opened; announced state is about a
    banner this client raised. Deriving one from the other means opening a chat
    loses the notifications for every other."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    start = client.get("/api/notifications", params={"bootstrap": True}).json()
    for who in ("nadia", "beth"):
        other = TestClient(appmod.app)
        with other:
            signed_in(other, f"{who}@b.com", who.title(), who)
            other.post("/api/messages", json={"to": me, "text": f"from {who}"})

    threads = client.get("/api/messages").json()["threads"]
    client.get("/api/messages/thread", params={"with": threads[0]["with"]})

    news = client.get("/api/notifications", params={"since": start["head"]}).json()
    assert len(news["messages"]) == 2, \
        "opening one conversation swallowed the other's notification"


def test_an_anonymous_listener_polls_quietly(client):
    """Polled on a timer, and a timer that 401s every few seconds is an app
    that looks broken in the console for no reason."""
    body = client.get("/api/notifications").json()
    assert body == {"messages": [], "follows": [], "head": 0, "unread": 0}


def test_knowing_an_id_does_not_open_a_conversation(client):
    """A stranger who has another listener's id cannot message them, nor put
    them in a group (§520)."""
    ana = signed_in(client, "ana@b.com", "Ana", "ana")
    client.post("/api/auth/logout")
    signed_in(client, "ben@b.com", "Ben", "ben")
    assert client.post("/api/messages", json={"to": ana, "text": "hi"}).status_code == 403
    assert client.post("/api/messages/groups", json={"user_ids": [ana]}).status_code == 400


def test_a_group_may_hold_strangers_and_tells_each_member_who(client):
    """Whoever makes a group must be friends with everyone in it; the others
    need not be friends with each other, and each is told who they are not
    friends with (§520)."""
    ana = signed_in(client, "ana@b.com", "Ana", "ana")
    client.post("/api/auth/logout")
    ben = signed_in(client, "ben@b.com", "Ben", "ben")
    client.post("/api/auth/logout")
    cal = signed_in(client, "cal@b.com", "Cal", "cal")
    # Cal is friends with Ana and with Ben; Ana and Ben are strangers.
    for a, b in ((cal, ana), (ana, cal), (cal, ben), (ben, cal)):
        appmod.SOCIAL.follow(a, b)
    made = client.post("/api/messages/groups", json={"user_ids": [ana, ben]})
    assert made.status_code == 200, made.text
    group = made.json()["group"]
    assert group["warning"] == ""  # the maker is friends with everyone
    gid = group["user_id"]

    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "ana@b.com", "password": "password12"})
    seen = client.get("/api/messages/thread", params={"with": gid}).json()["with"]
    assert seen["warning"] == ("You’re not friends with Ben. "
                               "Everyone in this group can see what you send here.")
    assert {m["handle"]: m["friend"] for m in seen["members"] if not m["me"]} == {
        "ben": False, "cal": True}
    # And Ana, who is not friends with Ben, cannot start a group with him.
    assert client.post("/api/messages/groups",
                       json={"user_ids": [ben, cal]}).status_code == 400
