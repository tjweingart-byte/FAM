"""The shared playlist, §752 (the owner 12.3).

* Only an admin shares a playlist outside FAM - a link, a story card, any
  destination. Everybody else still sends it to people inside FAM.
* The page a playlist link lands on is option 2 of five: a small picture
  beside the title, every episode with its own picture, and "Create your own
  playlist on FAM" pinned above a mini player, going to the waitlist.
"""
from __future__ import annotations

import json
import os
import re
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import mixes as M  # noqa: E402
import sharing  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSWORD = "a-long-enough-password"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "MIXES", M.MixStore(str(tmp_path / "api.db")))
    monkeypatch.delenv("FAM_ADMIN_ACCOUNTS", raising=False)


def person(email: str, name: str = "", handle: str = "") -> TestClient:
    client = TestClient(appmod.app)
    res = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    if handle:
        client.post("/api/me", json={"name": name, "handle": handle})
    return client


def make_mix(client, name, entries):
    made = client.post("/api/mixes", json={"name": name, "topic_ids": entries, "public": True})
    assert made.status_code == 200, made.text
    return made.json()


def payload(html: str) -> dict:
    found = re.search(r"window\.FAM_PLAYLIST = (\{.*?\});</script>", html)
    assert found, "no payload on the page"
    return json.loads(found.group(1))


# --- who may share it outside FAM -----------------------------------------------

def test_a_listener_who_is_not_an_admin_gets_no_way_outside_fam():
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    body = bee.post(f"/api/mixes/{gym['id']}/share",
                    headers={"host": "fam.example.com"}).json()
    assert body["external"] is False
    assert body["targets"] == {}
    assert body["url"] == "" and body["card"] == ""
    # Sending it to somebody inside FAM still works: the message is there.
    assert "Gym" in body["message"]


def test_an_admin_gets_every_destination_and_the_story_card(monkeypatch):
    monkeypatch.setenv("FAM_ADMIN_ACCOUNTS", "bee@fam.test")
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    body = bee.post(f"/api/mixes/{gym['id']}/share",
                    headers={"host": "fam.example.com"}).json()
    assert body["external"] is True
    assert set(body["targets"]) == set(sharing.TARGET_KEYS)
    assert "instagram_story" in body["targets"]
    assert body["card"].endswith(f"/api/mixes/{gym['id']}/card")
    assert body["url"] in body["message"]


def test_the_share_sheet_hides_anywhere_else_when_the_server_says_so():
    page = open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8").read()
    assert 'id="shareElsewhere"' in page
    assert "d.external !== false" in page
    assert "shareTargets.message" in page


# --- the page ---------------------------------------------------------------------

def test_the_payload_carries_each_episodes_own_picture_and_a_cover():
    view = {"id": "m1", "name": "Gym", "day": "2026-12-03",
            "cover": "/api/thumb/nfl?v=3",
            "episodes": [
                {"topic": "AI", "title": "One", "query": "q1", "kept": True,
                 "picture": "/api/thumb/ai?v=1"},
                {"topic": "NFL", "title": "Two", "query": "q2", "kept": False,
                 "picture": "https://elsewhere.example/x.jpg"},
                {"topic": "Art", "title": "", "query": "q3", "kept": False},
            ]}
    body = sharing.playlist_payload(view, url="")
    assert body["cover"] == "/api/thumb/nfl?v=3"
    # Only this server's own pictures are drawn.
    assert [e["picture"] for e in body["episodes"]] == ["/api/thumb/ai?v=1", "", ""]


def test_a_borrowed_picture_is_never_drawn_on_the_page(monkeypatch):
    monkeypatch.setattr(appmod, "_player_picture",
                        lambda q, t="", m=0, *a, **k: {"url": "/api/thumb/x", "fallback": True})
    assert appmod._own_picture_url("q", "t", 1) == ""
    monkeypatch.setattr(appmod, "_player_picture",
                        lambda q, t="", m=0, *a, **k: {"url": "/api/thumb/x", "fallback": False})
    assert appmod._own_picture_url("q", "t", 1) == "/api/thumb/x"


def test_the_view_takes_the_first_episodes_picture_without_a_cover(monkeypatch):
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai", "f:nfl"])
    monkeypatch.setattr(appmod, "_today_title", lambda prompt, minutes: "Titled")
    monkeypatch.setattr(appmod, "_audio_is_kept", lambda prompt, minutes: False)
    monkeypatch.setattr(appmod, "_own_picture_url", lambda q, t, m: "/api/thumb/" + q[:3])
    mix = appmod.MIXES.get_public(gym["id"])
    view = appmod._mix_link_view(mix, appmod.daily_edition.edition_day())
    assert view["cover"] == view["episodes"][0]["picture"] != ""


def test_the_page_is_option_two():
    page = open(os.path.join(ROOT, "static", "playlist.html"), encoding="utf-8").read()
    # The door, worded as the owner drew it (§757): the question, then the
    # button with its arrow, to the waitlist.
    assert re.search(r'<p class="join-lede">Want to hear more\?</p>\s*'
                     r'<a class="door" data-door="join" href="/waitlist" id="join">'
                     r'Create your own playlist on FAM &rarr;</a>', page)
    # Pinned with the mini player at the bottom; the picture beside the title.
    assert 'class="dock"' in page and 'class="mini' in page
    assert 'class="head"' in page and 'id="cover"' in page
    # Both transport gestures stay.
    assert 'id="bar"' in page and 'id="back"' in page and 'id="fwd"' in page


def test_a_guest_sees_the_page_with_pictures(monkeypatch):
    bee = person("bee@fam.test", "Bee", "bee")
    gym = make_mix(bee, "Gym", ["f:ai"])
    monkeypatch.setattr(appmod, "_today_title", lambda prompt, minutes: "Titled")
    monkeypatch.setattr(appmod, "_audio_is_kept", lambda prompt, minutes: True)
    monkeypatch.setattr(appmod, "_own_picture_url", lambda q, t, m: "/api/thumb/ai?v=2")
    res = TestClient(appmod.app).get(f"/m/{gym['id']}")
    assert res.status_code == 200
    body = payload(res.text)
    assert body["cover"] == "/api/thumb/ai?v=2"
    assert body["episodes"][0]["picture"] == "/api/thumb/ai?v=2"
    assert "Create your own playlist on FAM" in res.text
