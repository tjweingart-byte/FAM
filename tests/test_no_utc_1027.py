"""Nobody is ever shown a time in UTC (§1027).

The owner, 12.31.26, over a tile reading "Starts 01:00 UTC": "I never want to
see anything displayed in UTC."
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import balldontlie_scores as bs
import listener_clock
import quotas
import topics as T

ROOT = Path(__file__).resolve().parent.parent
#: 31 December 2026, 18:00 UTC: 1 PM in New York.
NOW = datetime(2026, 12, 31, 18, 0, tzinfo=timezone.utc).timestamp()


@pytest.mark.parametrize("zone,line,said", [
    # 01:00 UTC is this evening in New York and Los Angeles.
    ("America/New_York", "Starts 01:00 UTC", "Starts 8:00 PM"),
    ("America/Los_Angeles", "Starts 01:00 UTC", "Starts 5:00 PM"),
    # In Tokyo it is already 3 AM on Friday, and the game is that morning.
    ("Asia/Tokyo", "Starts 01:00 UTC", "Starts 10:00 AM"),
    # In London it is tomorrow, so the day is said.
    ("Europe/London", "Starts 01:00 UTC", "Starts Fri 1:00 AM"),
    # A device that named no zone reads the edition's, which says whose it is.
    ("", "Starts 01:00 UTC", "Starts 8:00 PM EST"),
])
def test_a_games_start_is_on_the_listeners_clock(zone, line, said):
    with listener_clock.using(zone):
        assert bs.shown_line(line, NOW) == said


def test_a_start_further_off_is_dated_by_the_games_own_time():
    at = datetime(2027, 1, 4, 1, 0, tzinfo=timezone.utc).timestamp()
    with listener_clock.using("America/New_York"):
        assert bs.shown_line("Starts 01:00 UTC", NOW, at) == "Starts Sun 8:00 PM"


@pytest.mark.parametrize("line", ["", "Today", "Up 2.0% today",
                                  "Live · Chiefs 21–14 Bills · 5:21 - 3rd Quarter",
                                  "Final · Bills 40–37 Packers"])
def test_any_other_line_is_left_alone(line):
    assert bs.shown_line(line, NOW) == line


def _there(zone):
    """01:00 UTC tonight on that zone's clock, whatever the season."""
    at = bs.start_at("01:00", time.time())
    return datetime.fromtimestamp(at, ZoneInfo(zone)).strftime("%-I:%M %p")


def _tile(line="Starts 01:00 UTC", starts_at=0.0):
    return T.Topic(id="live-x", title="Mavericks host the Suns", subtitle="s", query="q",
                   tags=("sports",), icon="", live_line=line, live_status="scheduled",
                   starts_at=starts_at, subject="Dallas Mavericks vs Phoenix Suns")


def test_a_tile_leaves_the_server_on_the_listeners_clock_and_its_card_still_reads():
    tile = _tile()
    with listener_clock.using("America/New_York"):
        line = tile.as_dict()["live_line"]
    assert re.fullmatch(r"Starts (?:[A-Z][a-z]{2} )?" + _there("America/New_York"), line), line
    # The held line is untouched: it is what the score card is read back from.
    assert T.game_card(tile)["starts_utc"] == "01:00"


def test_a_tile_names_the_day_of_the_games_own_start():
    """The sweep reads tomorrow's games too, and a line holds only "HH:MM":
    tomorrow's 6 PM is not tonight's."""
    ny = ZoneInfo("America/New_York")
    at = (datetime.now(ny) + timedelta(days=1)).replace(
        hour=18, minute=0, second=0, microsecond=0)
    line = f"Starts {at.astimezone(timezone.utc):%H:%M} UTC"
    with listener_clock.using("America/New_York"):
        assert _tile(line, at.timestamp()).as_dict()["live_line"] == f"Starts {at:%a} 6:00 PM"


def test_the_start_travels_from_the_sweep_to_the_tile_and_survives_a_save():
    import dataclasses

    import stories

    start = datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc)
    signal = stories.Signal(
        subject="Dallas Mavericks vs Phoenix Suns", observation="o", domain=stories.SPORTS,
        source="BALLDONTLIE", tags=("sports",), live_line="Starts 01:00 UTC",
        live_status="scheduled", starts_at=start.timestamp())
    story = stories.template(signal, NOW)
    assert story.starts_at == start.timestamp()
    # A sweep that says nothing of the game keeps it; one that moves it, moves it.
    quiet = stories._seen_again(story, dataclasses.replace(signal, live_line="", starts_at=0.0), NOW + 60)
    assert quiet.starts_at == start.timestamp()
    moved = stories._seen_again(story, dataclasses.replace(
        signal, live_line="Starts 02:00 UTC", starts_at=start.timestamp() + 3600), NOW + 60)
    assert moved.starts_at == start.timestamp() + 3600
    assert T.topics_from_stories([story], now=NOW)[0].starts_at == start.timestamp()


def test_a_start_time_carries_no_age():
    """"Starts 7:00 PM · 19 h ago" says the game began: a day's games are read
    once, just after midnight UTC. Only a score is as old as its reading."""
    page = (ROOT / "static" / "index.html").read_text()
    live = page.split("function seedLiveHtml(topic){", 1)[1].split("\n  }\n", 1)[0]
    assert 'if(at && topic.live_status !== "scheduled"){' in live
    swift = (ROOT / "ios/FAM/FAM/Views/DailyView.swift").read_text()
    assert 'if tile.liveAsOf > 0 && tile.liveStatus != "scheduled" {' in swift


def test_two_listeners_read_one_tile_on_two_clocks():
    tile, said = _tile(), []
    for zone in ("America/New_York", "America/Los_Angeles"):
        with listener_clock.using(zone):
            said.append(tile.as_dict()["live_line"])
    assert said[0].endswith(_there("America/New_York"))
    assert said[1].endswith(_there("America/Los_Angeles")) and said[0] != said[1]


def test_a_device_reads_its_own_clock_over_the_wire(monkeypatch):
    """Through the middleware: `X-FAM-TZ` decides what the answer says."""
    from fastapi.testclient import TestClient

    import app as appmod
    import stories

    class Pool:
        def held(self, now=None):
            return ["held"]

    monkeypatch.setattr(stories, "pool", lambda: Pool())
    monkeypatch.setattr(T, "topics_from_stories", lambda *a, **k: [_tile()])
    monkeypatch.setattr(T, "followed_games", lambda *a, **k: [])
    monkeypatch.setattr(T, "followed_quotes", lambda *a, **k: [])
    client = TestClient(appmod.app)
    for zone in ("America/New_York", "America/Los_Angeles"):
        got = client.get("/api/live/now", params={"ids": "live-x"},
                         headers={listener_clock.HEADER: zone})
        assert got.status_code == 200, got.text
        assert got.json()["lines"][0]["live_line"].endswith(_there(zone)), got.json()


def test_a_limit_says_when_it_comes_back_on_the_readers_clock():
    import entitlements

    day = entitlements.Limit("episode", "day", 5)
    week = entitlements.Limit("episode", "week", 1)
    with listener_clock.using("America/New_York"):
        assert "You get more at 7:00 PM. " in quotas._refusal("episode", "free", day, 5, NOW)
        assert "You get more at 7:00 PM on Sunday 3 January." in quotas._refusal(
            "episode", "free", week, 1, NOW)


def test_admin_times_are_the_editions():
    with listener_clock.using("Asia/Tokyo"):
        assert listener_clock.house(NOW) == "1:00 PM EST"
        assert listener_clock.house(NOW, day=True) == "2026-12-31 1:00 PM EST"


def test_no_code_composes_a_time_in_utc_for_anybody_to_read():
    """The one held line (`live_line`) is the exception: it is read back by
    `score_card` and put on the listener's clock by `shown_line`."""
    held = {("balldontlie_scores.py", "Starts {start:%H:%M} UTC")}
    found = set()
    for path in [*ROOT.glob("*.py"), *(ROOT / "agents").glob("*.py")]:
        for m in re.finditer(r'["\'][^"\'\n]*%H:%M[^"\'\n]*UTC[^"\'\n]*["\']', path.read_text()):
            found.add((path.name, m.group(0).strip("\"'")))
    assert found == held
    for page in (ROOT / "admin_ui").glob("*.html"):
        text = re.sub(r"(?m)^\s*//.*$", "", page.read_text())
        assert not re.search(r"\bUTC\b", text), page.name
