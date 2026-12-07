"""§798: a listener's followed teams cost 1.9 s of the processor everyone waits on.

After the worker split (§795) production still took 20 s to launch the app.
`/api/health`'s slow stacks showed `topics.chosen_subjects` ->
`followable_teams.follow_nicknames` -> `_school_of` -> `key_of` on the event
loop. With the college catalogues held, one profile of six interests made
1.6 million `key_of` calls: `follow_nicknames` was rebuilt on every call and
`_school_of` tried 94 aliases per college team. And the web's ten-minute
re-read of the category tree restamped it whether or not anything changed,
emptying every cache keyed on the stamp for every listener at once.
"""
from __future__ import annotations

import asyncio
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import balldontlie_scores as bs  # noqa: E402
import followable_teams as ft  # noqa: E402
import power_conferences  # noqa: E402
import topics  # noqa: E402


def _old_school_of(name):
    key = ft.key_of(name)
    for _conference, schools in power_conferences.CONFERENCES.items():
        for aliases, mascot in schools:
            for alias in aliases:
                if key == ft.key_of(f"{alias} {mascot}"):
                    school = ft.key_of(aliases[0])
                    return "" if ft._bare_place(school) else school  # noqa: SLF001
    words = key.split()
    if len(words) < 2:
        return ""
    school = " ".join(words[:-1])
    return "" if ft._bare_place(school) else school  # noqa: SLF001


def test_school_of_answers_as_the_loop_did():
    names = [f"{a} {m}" for schools in power_conferences.CONFERENCES.values()
             for aliases, m in schools for a in aliases]
    names += ["Michigan Wolverines", "New Mexico Lobos", "Gonzaga Bulldogs", "Duke", ""]
    for name in names:
        assert ft._school_of(name) == _old_school_of(name), name  # noqa: SLF001


def _catalogues(monkeypatch):
    rng = random.Random(1)
    words = ["North", "South", "State", "Tech", "Saint", "Valley", "Central"]
    mascots = ["Eagles", "Tigers", "Bears", "Wildcats", "Owls", "Rams"]
    for league, n in (("ncaab", 362), ("ncaaf", 260), ("ncaaw", 360)):
        teams = {i: {"id": i, "full_name": f"{rng.choice(words)} {rng.choice(words)}{i} "
                                           f"{rng.choice(mascots)}"} for i in range(n)}
        monkeypatch.setitem(bs.TEAMS, league, (time.time(), teams))
    monkeypatch.setattr(ft, "_SEEN", {"at": 0.0, "teams": {}, "leagues": {}})


def test_nicknames_are_built_once_until_the_teams_change(monkeypatch):
    _catalogues(monkeypatch)
    built = []
    real = ft._follow_nicknames  # noqa: SLF001
    monkeypatch.setattr(ft, "_follow_nicknames", lambda: built.append(1) or real())
    first = ft.follow_nicknames()
    assert ft.follow_nicknames() is first and len(built) == 1
    monkeypatch.setitem(ft._SEEN, "at", 0.0)  # noqa: SLF001 - known() rebuilds
    ft.follow_nicknames()
    assert len(built) == 2


def test_a_profile_of_followed_teams_is_cheap(monkeypatch):
    _catalogues(monkeypatch)
    topics._CHOSEN_MEMO.clear()  # noqa: SLF001
    start = time.perf_counter()
    topics.chosen_subjects(["Celtics", "Boston sports", "Gonzaga", "Arsenal",
                            "technology", "Taylor Swift"])
    # Was 1.9 s on a laptop; a generous bound for a slow CI machine.
    assert time.perf_counter() - start < 0.5


def test_the_web_reloads_the_tree_only_when_it_changed(monkeypatch):
    import app as appmod

    class Tree:
        def __init__(self):
            self.prints = iter([(1,), (1,), (1,), (2,), (2,)])
            self.reloads = 0

        def fingerprint(self):
            return next(self.prints)

        def reload(self):
            self.reloads += 1

    tree = Tree()
    monkeypatch.setattr(appmod.topics_mod, "category_tree", lambda: tree)

    async def go():
        task = asyncio.create_task(appmod._reload_categories_forever(every=0.01))  # noqa: SLF001
        await asyncio.sleep(0.2)
        task.cancel()
    asyncio.run(go())
    # boot (1), then 1, 1 (unchanged), 2 (changed: one reload), 2, then the
    # iterator is spent and each later check fails and is logged.
    assert tree.reloads == 1


def test_a_profile_of_heard_texts_is_cheap(monkeypatch):
    """`/api/profile/stats` took 34 s: `topics.taste` asked `_names_a_sport`
    for every text heard, each a fold of every team in every catalogue."""
    _catalogues(monkeypatch)
    texts = [f"What happened with story {i} about the Fed today" for i in range(300)]
    start = time.perf_counter()
    for text in texts:
        topics._names_a_sport(text)  # noqa: SLF001
    assert time.perf_counter() - start < 1.0      # was 2.1 s here
    start = time.perf_counter()
    for text in texts:
        topics._names_a_sport(text)  # noqa: SLF001
    assert time.perf_counter() - start < 0.05     # the same texts again


def test_a_new_catalogue_is_seen_at_once(monkeypatch):
    monkeypatch.setattr(bs, "TEAMS", {})
    assert not topics._names_a_sport("Zorblax Quasars beat the spread")  # noqa: SLF001
    monkeypatch.setitem(bs.TEAMS, "nba", (time.time(), {1: {"id": 1, "full_name": "Zorblax Quasars"}}))
    assert topics._names_a_sport("Zorblax Quasars beat the spread")  # noqa: SLF001
