"""§712: hockey filled the sports shelf. A rails edition re-held every sports
story it wrote, so a written game never left the pool, and held games count
against the sports cap, so no new game of any league could be composed. And a
stuck "in progress" row kept its league swept every quarter hour all day."""
from __future__ import annotations

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import balldontlie_scores as bs  # noqa: E402
import rails_edition  # noqa: E402
import stories as S  # noqa: E402
from cache import MemoryScriptCache  # noqa: E402
from tests.test_editions_359 import Writer, _pool, _story, on  # noqa: E402,F401

HOUR = 3600.0


def test_a_story_is_held_across_one_edition_gap_never_a_chain():
    S.reset()
    story = _story("preds", S.SPORTS, "how predators vs hurricanes played out",
                   age_hours=7.5)
    _pool(story)
    assert S.hold_until(story.id, time.time() + 10 * HOUR)
    # Twelve hours on, alive only by that hold: the next edition may not
    # extend it again.
    later = _story("preds", S.SPORTS, "how predators vs hurricanes played out",
                   age_hours=12.0)
    later = later.__class__(**{**later.__dict__, "shelf_life": 13 * HOUR})
    _pool(later)
    assert S.only_held(later)
    assert not S.hold_until(later.id, time.time() + 12 * HOUR)
    assert S.pool().stories[0].shelf_life == 13 * HOUR
    S.reset()


def test_the_next_edition_does_not_rewrite_a_story_kept_only_by_a_hold(on):
    old = _story("preds", S.SPORTS, "how predators vs hurricanes played out",
                 age_hours=12.0)
    old = old.__class__(**{**old.__dict__, "shelf_life": 13 * HOUR})
    fresh = _story("lakers", S.SPORTS, "what to watch for in lakers vs celtics",
                   age_hours=1.0)
    _pool(old, fresh)
    assert [x["query"] for x in rails_edition.subjects()] == [fresh.query]


def test_the_loop_ends_after_one_edition(on):
    _pool(_story("preds", S.SPORTS, "how predators vs hurricanes played out",
                 age_hours=7.5))
    asyncio.run(rails_edition.build(Writer(), MemoryScriptCache()))
    held = S.pool().stories[0]
    assert held.shelf_life > S.DOMAIN_SHELF_LIFE[S.SPORTS]
    # The next edition sees a story alive only by that hold, and leaves it.
    later = time.time() + 6 * HOUR
    assert S.only_held(held, later)
    assert rails_edition.subjects(later) == []


def test_a_stuck_in_progress_row_is_not_a_game_on():
    now = 1_790_000_000.0
    stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))  # noqa: E731
    stuck = {"id": 1, "status_state": "in_progress", "start_time_utc": stamp(now - 10 * HOUR)}
    live = {"id": 2, "status_state": "in_progress", "start_time_utc": stamp(now - 2 * HOUR)}
    nhl = bs.SHAPES["nhl"]
    assert not bs.watching([stuck], now, nhl)
    assert bs.watching([live], now, nhl)
    assert bs.watching([stuck, live], now, nhl)
