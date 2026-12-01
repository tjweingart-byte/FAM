"""YourFAM's hero layout (§341): the owner's pick from the ten-layout deck -
option 4's centred header, option 2's three numbers, and Vibes / Mixes as a
grid of picture tiles."""
from __future__ import annotations

import pathlib
import re
import sys

import pytest
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app as appmod  # noqa: E402

INDEX = (ROOT / "static" / "index.html").read_text()


def _fn(name):
    start = INDEX.index(f"function {name}(")
    return INDEX[start:INDEX.index("\n  }\n", start)]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    with TestClient(appmod.app) as c:
        yield c


def test_every_vibe_and_mix_on_the_profile_carries_a_picture_field(client):
    client.post("/api/auth/signup", json={"email": "ian@b.com", "password": "password12"})
    client.post("/api/me", json={"name": "Ian", "handle": "ian"})
    client.post("/api/vibe", json={"query": "why bonds move", "minutes": 3,
                                   "title": "Bonds"})
    client.post("/api/mixes", json={"name": "Morning", "topic_ids": ["fed-next-move"]})
    body = client.get("/api/profile").json()
    assert body["echoes"] and all("thumb" in e for e in body["echoes"])
    assert all(isinstance(e["thumb"], str) for e in body["echoes"])
    assert all("thumb" in m for m in body["mixes"])


def test_a_picture_that_fails_is_an_empty_string(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("no pictures")
    monkeypatch.setattr(appmod, "_player_picture", boom)
    assert appmod._picture_url("why bonds move") == ""


def test_the_hero_then_three_numbers_then_the_buttons():
    body = _fn("renderProfile")
    hero, stats, acts = (body.index('class="yf-hero"'), body.index('class="yf-stats"'),
                         body.index('yf-acts yf-acts-centre'))
    assert hero < stats < acts < body.index("interestLineHTML(")
    # Each number is a door: friends to the Friends page, vibes to My Vibe,
    # playlists to myFAM's playlists (§727: the grid they turned is gone).
    assert body.count('class="yf-stat"') == 3
    assert 'onclick="openFriends()"' in body
    assert 'onclick="openMyVibe()"' in body
    assert "onclick=\"openPlayFAM(\\'mixes\\')\"" in body
    # Worded for the number held.
    assert 'plural(friends, "friend")' in body and 'plural(vibes, "vibe")' in body
    assert '(mixCount === 1 ? "playlist" : "playlists")' in body


def test_the_hub_cards_are_gone():
    body = _fn("renderProfile")
    for gone in ("yf-msgcard", "yf-shelf-tile", "View Your FAM", "Find new friends"):
        assert gone not in body, gone


def test_your_page_is_listening_and_rankings_tabs_since_727():
    # The owner's round-five picks (§727) replaced the Vibes / Playlists grid
    # on your own page; a friend's page keeps its grid (`showPersonShelf`).
    body = _fn("renderProfile")
    assert body.index('data-shelf="listening"') < body.index('data-shelf="rankings"')
    assert 'id="yfStats"' in body and 'id="yfGrid"' not in body
    assert "drawProfileStats()" in body
    assert "/api/profile/stats" in _fn("loadProfileStats")
    rule = re.search(r"\.yf-pics\{[^}]*\}", INDEX).group(0)
    assert "repeat(3, 1fr)" in rule
