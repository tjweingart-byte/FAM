"""Approve all, per league (§846). The owner, 12.10: "add an approve all
button per league" - several hundred school badges arrive at once after
§845. Only what is waiting in that one league is approved; nothing else
moves."""
from __future__ import annotations

import io

import pytest
from PIL import Image

import episode_logos as TL


def _png(shade=200) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (512, 512), (shade, 0, 0, 255)).save(out, "PNG")
    return out.getvalue()


def _put(held, league, key, shade=200):
    return held.put_file(league, key, key.title(), {"idTeam": "1", "strTeam": key},
                         f"https://r2.thesportsdb.com/{league}/{key}/{shade}.png",
                         _png(shade), "image/png")


def _seed():
    held = TL.store()
    _put(held, "ncaab", "duke blue devils")
    _put(held, "ncaab", "abilene christian wildcats")
    _put(held, "ncaab", "gonzaga bulldogs")
    held.decide("ncaab", "gonzaga bulldogs", "reject")
    _put(held, "ncaab", "kansas jayhawks")
    held.decide("ncaab", "kansas jayhawks", "block")
    _put(held, "ncaab", "texas longhorns")
    held.decide("ncaab", "texas longhorns", "approve")
    _put(held, "ncaab", "texas longhorns", shade=40)   # a rebrand waiting
    held.note(TL.Match("ncaab", "tcu horned frogs", "TCU Horned Frogs",
                       TL.STATUS_MISSING))
    _put(held, "nfl", "new england patriots")
    return held


def test_approve_all_takes_only_what_is_waiting_in_that_league():
    held = _seed()
    done = held.approve_all("ncaab")
    assert sorted(done["keys"]) == ["abilene christian wildcats", "duke blue devils",
                                    "texas longhorns"]
    status = {r.key: r.status for r in held.all(league="ncaab")}
    assert status["duke blue devils"] == TL.STATUS_LIVE
    assert status["gonzaga bulldogs"] == TL.STATUS_REJECTED
    assert status["kansas jayhawks"] == TL.STATUS_BLOCKED
    assert status["tcu horned frogs"] == TL.STATUS_MISSING
    # The rebrand's new file is the live one now.
    assert not held.get("ncaab", "texas longhorns").pending
    # Another league is untouched.
    assert held.get("nfl", "new england patriots").status == TL.STATUS_PENDING
    assert held.approve_all("ncaab")["approved"] == 0


def test_there_is_no_approve_everything():
    with pytest.raises(ValueError):
        TL.store().approve_all("")


@pytest.fixture
def client(monkeypatch):
    import app as appmod
    from fastapi.testclient import TestClient

    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    return TestClient(appmod.app)


def test_the_endpoint_is_admin_only_and_one_league(client):
    _seed()
    url = "/api/admin/episode-logos/approve-all"
    assert client.post(url, json={"league": "ncaab"}).status_code in (401, 404)
    admin = {"X-Admin-Token": "secret"}
    assert client.post(url, json={"league": "all"}, headers=admin).status_code == 422
    r = client.post(url, json={"league": "ncaab"}, headers=admin)
    assert r.status_code == 200 and r.json()["approved"] == 3
    assert TL.logo_for("ncaab", "duke blue devils")


def test_the_page_offers_it_per_league_and_asks_first():
    from pathlib import Path

    page = (Path(__file__).resolve().parent.parent / "admin_ui" / "episode_logos.html").read_text()
    assert 'id="approveAllBtn"' in page
    assert "/api/admin/episode-logos/approve-all" in page
    assert "confirm(" in page
    # Hidden with "All" leagues selected: per league only.
    assert "all.hidden = !lgNow || !nWait" in page
