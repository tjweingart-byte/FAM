"""PROBLEMS.md §1035: a gold ring is a story that is up now, and nothing else.

The owner, 12.31.26, with a recording: "there is a bug that pops up every once
in a while that shows that someone has something on their story when they
actually don't". A ringed face opened a profile with no story on it.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as appmod
from tests.test_yourfam import client, signed_in  # noqa: F401 - the fixture

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "static" / "index.html").read_text()
IOS = ROOT / "ios" / "FAM" / "FAM"


def _fn(name: str) -> str:
    start = INDEX.index("  function " + name + "(")
    return INDEX[start:INDEX.index("\n  }\n", start)]


@pytest.fixture
def pair(client):
    """Ian, signed in, and his friend Beth's own client."""
    me = signed_in(client, "ian@b.com", "Ian", "ian")
    with TestClient(appmod.app) as beth:
        her = signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/friends/follow", json={"user_id": me})
        client.post("/api/friends/follow", json={"user_id": her})
        yield client, beth, me


def _row(client, notes=1):
    return client.get("/api/circle", params={"notes": notes}).json()["circle"][0]


def _story(client):
    return client.get("/api/person", params={"handle": "beth"}).json()["story"]


def _agree(client, up: bool):
    row = _row(client)
    assert row["fresh"] is up and bool(row["stories"]) is up
    assert _story(client) is up, "the profile and the faces row disagree"


def test_a_vibe_rings_both_places_until_the_story_comes_down(pair, monkeypatch):
    client, beth, _ = pair
    _agree(client, False)
    beth.post("/api/vibe", json={"query": "why bonds move", "minutes": 2, "title": "Bonds"})
    _agree(client, True)
    later = appmod.time.time() + appmod.CIRCLE_VIBE_WINDOW + 60
    monkeypatch.setattr(appmod.time, "time", lambda: later)
    # The profile's ring ran for two days, over a story that lasts one.
    _agree(client, False)


def test_a_vibe_taken_off_the_story_takes_its_ring(pair):
    client, beth, _ = pair
    beth.post("/api/vibe", json={"query": "why bonds move", "minutes": 2, "title": "Bonds"})
    vibe = _row(client)["stories"][0]["id"]
    assert beth.delete(f"/api/vibe/story/{vibe}").status_code == 200
    _agree(client, False)
    # Still a vibe on the profile, which is what the old ring read.
    assert len(client.get("/api/person", params={"handle": "beth"}).json()["vibes"]) == 1


def test_a_note_alone_rings_only_a_client_that_can_play_it(pair):
    client, beth, _ = pair
    beth.post("/api/story/note", json={"text": "good morning", "style": {}})
    _agree(client, True)
    row = _row(client, notes=0)
    assert row["stories"] == [] and row["fresh"] is False


def test_somebody_who_is_not_let_in_is_told_of_no_story(client):
    signed_in(client, "ian@b.com", "Ian", "ian")
    with TestClient(appmod.app) as beth:
        signed_in(beth, "beth@b.com", "Beth", "beth")
        beth.post("/api/vibe", json={"query": "why bonds move", "minutes": 2, "title": "Bonds"})
    page = client.get("/api/person", params={"handle": "beth"}).json()
    assert page["locked"] is True and page["story"] is False


def test_the_web_rings_a_story_and_nothing_else():
    ring = _fn("yfRingClass")
    assert "person.fresh" not in ring and "hasStories(person)" in ring
    assert "pub.story === true" in INDEX and "2 * 86400" not in _fn("renderFriendProfile")
    # A row drawn from the copy on the device loses what has come down since.
    paint = _fn("paintMyFamCircle")
    assert paint.index("dropOldStories") < paint.index("circleRowHTML()")
    assert int(re.search(r"var STORY_LIFE = (\d+) \* 3600", INDEX)[1]) * 3600 == appmod.CIRCLE_VIBE_WINDOW


def test_the_iphone_rings_a_story_and_nothing_else():
    faces = (IOS / "Views" / "Stories.swift").read_text()
    api = (IOS / "API.swift").read_text()
    person = (IOS / "Views" / "PersonView.swift").read_text()
    assert "person.fresh" not in faces and "model.circle?.current()" in faces
    hours = re.search(r"static let storyLife: Double = (\d+) \* 3600", api)
    assert int(hours[1]) * 3600 == appmod.CIRCLE_VIBE_WINDOW
    assert "page?.story == true" in person and "48 * 3600" not in person
