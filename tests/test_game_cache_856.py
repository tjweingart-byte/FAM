"""A game card's episode is written once per phase of the game, and the Sports
rail keeps strangers' finals at its back (§856, the owner 12.10, over a
screenshot of Explore with two finals nobody followed at the front: "the
final score should only show at the front of the list if the team is one of
the users favorites teams, if not it should slide to the back of the games
list. Also, every time someone generates an episode from one of these tiles
it makes a new episode ... if the game still hasn't started the preview
episode should be cached as soon as one person listens to it. During the
game, it should be cached for 15 minutes, then the follow up episode after
the game should be cached as soon as the first person generates it").

Why each tap wrote a new one: a game card asked the same words whatever the
game's state, and `ttl_for` made EI's reading of it - a sports `update` or
`recap` short of a confirmed `final`, or a game `in_progress` - never current.
"""
from __future__ import annotations

import asyncio
import dataclasses
import time
from datetime import datetime, timezone

import pytest

import app as app_mod
import balldontlie_scores
import cache as cache_mod
import topics as T
from cache import MemoryScriptCache
from config import settings
from pipeline import GenerationStats, PodcastPipeline
from script_generator import plan_episode
from tts import DebugEngine


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("TEAMS", "CARDS", "WEEK"):
        monkeypatch.setattr(balldontlie_scores, name, {})


def _row(gid, home, away, at, state, hs=None, as_=None):
    return {"id": gid, "status_state": state, "datetime": at.isoformat(),
            "date": at.date().isoformat(),
            "home_team": {"full_name": home}, "visitor_team": {"full_name": away},
            "home_team_score": hs, "visitor_team_score": as_}


def _card(monkeypatch, league, rows, now):
    days: dict = {}
    for row in rows:
        days.setdefault(row["date"], (now, []))[1].append(row)
    monkeypatch.setitem(balldontlie_scores.CARDS, league, days)


# --- 1. a stranger's final is at the back -------------------------------

def _rail(monkeypatch, interests=()):
    now = time.time()
    ended = datetime.fromtimestamp(now - 4 * 3600, tz=timezone.utc)
    later = datetime.fromtimestamp(now + 3 * 3600, tz=timezone.utc)
    _card(monkeypatch, "nba", [
        _row(1, "Boston Celtics", "Miami Heat", ended, "final", 110, 101),
        _row(2, "Los Angeles Lakers", "Phoenix Suns", ended, "final", 99, 97),
        _row(3, "Denver Nuggets", "Utah Jazz", later, "scheduled"),
    ], now)
    return [d["title"] for d in T.score_rails(interests, now, held=[], quotes={})["sports"]]


def test_a_final_nobody_here_follows_goes_behind_the_games_to_come(monkeypatch):
    titles = _rail(monkeypatch)
    assert titles.index("Denver Nuggets vs Utah Jazz") < titles.index(
        "Boston Celtics vs Miami Heat")
    assert titles.index("Denver Nuggets vs Utah Jazz") < titles.index(
        "Los Angeles Lakers vs Phoenix Suns")


def test_their_own_teams_final_stays_at_the_front(monkeypatch):
    titles = _rail(monkeypatch, ("Los Angeles Lakers",))
    assert titles[0] == "Los Angeles Lakers vs Phoenix Suns"
    # Anybody else's final is still behind what is to come.
    assert titles.index("Denver Nuggets vs Utah Jazz") < titles.index(
        "Boston Celtics vs Miami Heat")


def test_finals_last_keeps_order_and_moves_only_strangers_finals():
    rows = [{"title": "a", "card": {"state": "live", "home": "X", "away": "Y"}},
            {"title": "b", "card": {"state": "final", "home": "P", "away": "Q"}},
            {"title": "c", "card": {"state": "scheduled", "home": "R", "away": "S"}},
            {"title": "d", "card": {"state": "final", "home": "T", "away": "U"}}]
    assert [d["title"] for d in T._finals_last(rows, (), set())] == ["a", "c", "b", "d"]  # noqa: SLF001


# --- 2. one question per phase -------------------------------------------

def test_a_game_is_asked_about_by_its_phase():
    card = {"away": "Utah Jazz", "home": "Denver Nuggets"}
    game = "the NBA game between the Utah Jazz and the Denver Nuggets"
    assert T.game_query(dict(card, state="scheduled"), "NBA") == f"a preview of {game}"
    assert T.game_query(dict(card, state="live"), "NBA") == game
    assert T.game_query(dict(card, state="final"), "NBA") == f"how {game} ended"
    # No state: the game itself, as before (§739, §833).
    assert T.game_query(card, "NBA") == game
    assert len(set(T.game_queries(card, "NBA"))) == 3


def test_the_sweep_names_the_game_and_its_phase_by_id(monkeypatch):
    now = time.time()
    at = datetime.fromtimestamp(now + 2 * 3600, tz=timezone.utc)
    _card(monkeypatch, "nba", [_row(8, "Denver Nuggets", "Utah Jazz", at, "scheduled")], now)
    game = T.sweep_game("game-nba-8")
    assert game["card"]["state"] == "scheduled"
    assert game["card"]["starts_at"] == int(at.timestamp())
    assert T.sweep_game_query("game-nba-8").startswith("a preview of the NBA game")
    assert T.sweep_game("game-nba-9") is None and T.sweep_game("bank-1") is None


# --- 3. how long each phase stays current --------------------------------

def test_a_preview_is_current_until_kick_off():
    now = 1_000_000.0
    assert cache_mod.game_ttl("scheduled", now + 3600, now) == 3600
    # A start the scoreboard has not caught up with is a game under way.
    assert cache_mod.game_ttl("scheduled", now - 60, now) == settings.game_live_cache_seconds
    assert cache_mod.game_ttl("scheduled", 0, now) == settings.cache_ttl_volatile
    # A week ahead is still no longer than the ordinary ceiling.
    assert cache_mod.game_ttl("scheduled", now + 30 * 86400, now) == settings.cache_ttl_seconds


def test_a_game_under_way_is_current_for_fifteen_minutes():
    assert settings.game_live_cache_seconds == 900
    assert cache_mod.game_ttl("live", 0, 1.0) == 900


def test_a_result_is_current_like_anything_settled():
    assert cache_mod.game_ttl("final", 0, 1.0) == settings.cache_ttl_seconds
    assert cache_mod.game_ttl("", 0, 1.0) is None


# --- 4. the tap carries the phase; a made-up one carries nothing ---------

def test_a_game_cards_tap_carries_where_the_game_stands(monkeypatch):
    now = time.time()
    at = datetime.fromtimestamp(now - 1800, tz=timezone.utc)
    _card(monkeypatch, "nba", [_row(8, "Denver Nuggets", "Utah Jazz", at, "in_progress", 50, 48)], now)
    asked = T.sweep_game_query("game-nba-8")
    assert asked == "the NBA game between the Utah Jazz and the Denver Nuggets"
    plan = app_mod._with_game_phase(plan_episode(asked, 2), "game-nba-8")  # noqa: SLF001
    assert plan.game_state == "live"
    # A card drawn before kick-off still names the game.
    stale = app_mod._with_game_phase(  # noqa: SLF001
        plan_episode("a preview of " + asked, 2), "game-nba-8")
    assert stale.game_state == "live"
    # Another question under the id, or an id the scoreboard does not hold,
    # moves no window.
    assert app_mod._with_game_phase(plan_episode("anything else", 2), "game-nba-8").game_state == ""  # noqa: SLF001
    assert app_mod._with_game_phase(plan_episode(asked, 2), "game-nba-9").game_state == ""  # noqa: SLF001


# --- 5. the second listener hears the first one's episode ----------------

class LiveGameGenerator:
    """Writes as EI reads a game under way: sports, an update, in progress -
    which `ttl_for` alone makes never current."""

    def __init__(self):
        self.calls = 0

    async def stream_sentences(self, plan, notes=None):
        self.calls += 1
        if notes is not None:
            notes.live_status = "in_progress"
            notes.live_domain = "sports"
            notes.intent = "update"
        for n in range(40):
            yield f"Sentence number {n} about the game."
            await asyncio.sleep(0)

    async def cold_open(self, plan):
        yield "The game."

    async def top_up(self, plan, spoken_so_far, words_needed, notes=None):
        if False:  # pragma: no cover
            yield ""


def _listen(pipeline, plan):
    async def run():
        async for _ in pipeline.stream_pcm(plan, GenerationStats()):
            pass
    asyncio.run(run())


def test_a_game_under_way_is_written_once_for_fifteen_minutes():
    cache = MemoryScriptCache()
    gen = LiveGameGenerator()
    plan = dataclasses.replace(
        plan_episode("the NBA game between the Utah Jazz and the Denver Nuggets", 1),
        game_state="live")
    _listen(PodcastPipeline(generator=gen, engine=DebugEngine(), cache=cache), plan)
    _listen(PodcastPipeline(generator=gen, engine=DebugEngine(), cache=cache), plan)
    assert gen.calls == 1


class _RecordingCache(MemoryScriptCache):
    def __init__(self):
        super().__init__()
        self.ttls = []
        self.slides = []

    def put(self, key, sentences, ttl, *args, **kwargs):
        self.ttls.append(ttl)
        self.slides.append(bool(kwargs.get("slide")))
        return super().put(key, sentences, ttl, *args, **kwargs)


def test_a_final_built_on_a_game_still_under_way_is_not_kept_a_week():
    """The scoreboard said final, the evidence the script was written from
    said in progress: the window is the game's, not the result's."""
    cache = _RecordingCache()
    plan = dataclasses.replace(
        plan_episode("how the NBA game between the Utah Jazz and the Denver Nuggets ended", 1),
        game_state="final")
    _listen(PodcastPipeline(generator=LiveGameGenerator(), engine=DebugEngine(),
                            cache=cache), plan)
    assert cache.ttls == [settings.game_live_cache_seconds]
    assert cache.slides == [False]


def test_a_live_game_window_never_slides():
    cache = _RecordingCache()
    plan = dataclasses.replace(
        plan_episode("the NBA game between the Utah Jazz and the Denver Nuggets", 1),
        game_state="live")
    _listen(PodcastPipeline(generator=LiveGameGenerator(), engine=DebugEngine(),
                            cache=cache), plan)
    assert cache.ttls == [900] and cache.slides == [False]


def test_without_the_phase_a_game_under_way_is_still_never_current():
    cache = MemoryScriptCache()
    gen = LiveGameGenerator()
    plan = plan_episode("the NBA game between the Utah Jazz and the Denver Nuggets", 1)
    _listen(PodcastPipeline(generator=gen, engine=DebugEngine(), cache=cache), plan)
    _listen(PodcastPipeline(generator=gen, engine=DebugEngine(), cache=cache), plan)
    assert gen.calls == 2


def test_the_setting_is_copied_to_env_example():
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text()
    assert "GAME_LIVE_CACHE_SECONDS=900" in text
