"""§763: room in the listeners' database.

The owner (12.3), after the database ran at 97% of its memory: move GDELT's
copy out of it, keep nothing for ever by accident, run the cleanups on a
clock instead of at boot, and have `/api/health` name the biggest tables."""
from __future__ import annotations

import inspect
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as store_db  # noqa: E402
import gdelt  # noqa: E402
from config import settings  # noqa: E402


# -- GDELT's copy is a file, not the listeners' database --------------------
def test_the_copy_is_local_only_where_there_is_a_database(monkeypatch):
    import dataclasses

    on = dataclasses.replace(settings, gdelt_export_local=True)
    off = dataclasses.replace(settings, gdelt_export_local=False)
    monkeypatch.setattr(store_db, "enabled", lambda: True)
    monkeypatch.setattr(gdelt, "settings", on)
    assert gdelt.local() is True
    monkeypatch.setattr(gdelt, "settings", off)
    assert gdelt.local() is False
    monkeypatch.setattr(gdelt, "settings", on)
    monkeypatch.setattr(store_db, "enabled", lambda: False)
    assert gdelt.local() is False  # a file there already
    assert settings.gdelt_export_local is True  # the default


def test_a_local_copy_never_asks_the_database(tmp_path, monkeypatch):
    monkeypatch.setattr(gdelt, "local", lambda: True)

    def refused(*a, **k):
        raise AssertionError("the copy went to the listeners' database")

    monkeypatch.setattr(store_db, "connect", refused)
    path = str(tmp_path / "deeper" / "g.db")  # the folder is made
    store = gdelt.ExportStore(path)
    now = time.time()
    store.add_file("a.export.CSV.zip", now, [
        {"url": "https://e.x/1", "title": "Eagles sign a kicker", "domain": "e.x",
         "country": "US", "seen": now, "themes": "", "names": ""}], {}, now=now)
    assert os.path.isfile(path)
    assert store.has_file("a.export.CSV.zip")
    monkeypatch.setattr(gdelt, "store", lambda: store)
    monkeypatch.setattr(gdelt, "exists", lambda: True)
    report = gdelt.report()
    assert report["copy"] == "file" and report["copy_mb"] >= 0


def test_the_old_copy_is_dropped_only_when_the_copy_is_local(monkeypatch):
    dropped = []
    monkeypatch.setattr(store_db, "has_tables", lambda path: True)
    monkeypatch.setattr(store_db, "drop_schema",
                        lambda path: dropped.append(path) or True)
    monkeypatch.setattr(gdelt, "local", lambda: False)
    assert gdelt.drop_database_copy() is False and not dropped
    monkeypatch.setattr(gdelt, "local", lambda: True)
    assert gdelt.drop_database_copy() is True and len(dropped) == 1
    # Nothing there: nothing dropped, and a failure is never an outage.
    monkeypatch.setattr(store_db, "has_tables", lambda path: False)
    assert gdelt.drop_database_copy() is False

    def broken(path):
        raise RuntimeError("no database")

    monkeypatch.setattr(store_db, "has_tables", broken)
    assert gdelt.drop_database_copy() is False


def test_the_setting_is_copied():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    example = open(os.path.join(here, ".env.example")).read()
    for line in ("GDELT_EXPORT_LOCAL=1", "QUALITY_KEEP_DAYS=60",
                 "QUALITY_EVIDENCE_DAYS=14"):
        assert line in example, line


# -- retention ---------------------------------------------------------------
def test_quality_records_are_kept_sixty_days_by_default():
    import episode_quality

    if not os.environ.get("QUALITY_KEEP_DAYS"):
        assert episode_quality.KEEP_DAYS == 60
    assert episode_quality.EVIDENCE_DAYS <= episode_quality.KEEP_DAYS


def _editions(store, table, now):
    day = 86400.0
    with store._lock, store._connect() as db:
        for i, age in enumerate((90, 80, 45, 10, 1)):
            db.execute(
                f"INSERT INTO {table} (slot, status, claimed_at) VALUES (?, ?, ?)",
                (f"s{i}", "ready", now - age * day))


def _slots(store, table):
    with store._lock, store._connect() as db:
        return {r[0] for r in db.execute(f"SELECT slot FROM {table}").fetchall()}


def test_old_editions_go_and_recent_ones_stay(tmp_path):
    import daily_edition
    import trending_bank

    now = time.time()
    for store, table in (
            (trending_bank.BankStore(str(tmp_path / "t.db")), "editions"),
            (daily_edition.EditionStore(str(tmp_path / "m.db")), "daily_editions")):
        _editions(store, table, now)
        assert store.prune(now) == 3
        assert _slots(store, table) == {"s3", "s4"}
        assert store.prune(now) == 0
        # A deployment asleep for a year keeps what it last built.
        assert store.prune(now + 365 * 86400) == 0
        assert _slots(store, table) == {"s3", "s4"}


def test_reference_answers_past_their_life_are_deleted(tmp_path):
    import wikimedia
    from contextlib import closing

    store = wikimedia.ReferenceStore(str(tmp_path / "w.db"))
    now = time.time()
    with store._lock, closing(store._connect()) as db, db:
        db.execute("INSERT INTO answers (key, at, body) VALUES (?, ?, ?)",
                   ("old", now - wikimedia.CACHE_SECONDS - 60, "{}"))
        db.execute("INSERT INTO answers (key, at, body) VALUES (?, ?, ?)",
                   ("new", now - 60, "{}"))
    assert store.prune(now) == 1
    with store._lock, closing(store._connect()) as db:
        assert [r[0] for r in db.execute("SELECT key FROM answers").fetchall()] == ["new"]


# -- on a clock, not at boot -------------------------------------------------
def test_one_tidy_runs_every_step_and_survives_one_failing(monkeypatch):
    import app as appmod
    import wikimedia

    class Cache:
        def purge_expired(self):
            return 4

    class Broken:
        def prune(self):
            raise RuntimeError("no such table")

    monkeypatch.setattr(appmod, "SCRIPT_CACHE", Cache())
    monkeypatch.setattr(appmod, "_hold_sent_episodes", lambda: 0)
    monkeypatch.setattr(wikimedia, "store", lambda: Broken())
    counts = appmod._tidy_stores()
    assert counts["scripts"] == 4
    assert counts["reference_answers"] is None
    assert "reference_answers" in counts["errors"]
    assert {"attachments", "trending_editions", "daily_editions"} <= set(counts)


def test_nothing_is_purged_when_sent_episodes_could_not_be_held(monkeypatch):
    import app as appmod

    purged = []

    class Cache:
        def purge_expired(self):
            purged.append(1)
            return 9

    def broken():
        raise RuntimeError("messages unreadable")

    monkeypatch.setattr(appmod, "SCRIPT_CACHE", Cache())
    monkeypatch.setattr(appmod, "_hold_sent_episodes", broken)
    assert appmod._tidy_stores()["scripts"] == 0 and not purged


def test_boot_no_longer_purges_and_the_loop_is_started():
    import app as appmod

    boot = inspect.getsource(appmod.lifespan)
    assert "purge_expired" not in boot
    assert "_tidy_stores_forever()" in boot
    assert "_tidy_stores_forever)" in boot  # restartable from /admin
    loop = inspect.getsource(appmod._tidy_stores_forever)
    assert "asyncio.to_thread(_tidy_stores)" in loop  # never on the loop


# -- health names the tables ---------------------------------------------------
def test_tables_are_reported_with_their_dead_rows():
    rows = [("scripts", "scripts", 50 * 1048576, 900, 100),
            ("events", "events", 1048576, 0, 0)]
    out = store_db._table_rows(rows)
    assert out[0] == {"store": "scripts", "table": "scripts", "mb": 50.0,
                      "rows": 900, "dead_rows": 100, "dead_pct": 10.0}
    assert out[1]["dead_pct"] == 0.0
    assert "tables" in inspect.getsource(store_db.sizes)


def test_the_compaction_plan_is_smallest_first_and_skips_tidy_tables():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "tools"))
    import db_compact

    mb = 1048576
    rows = [("a", "tiny", mb // 2, 1, 99),      # too small to matter
            ("b", "small", 5 * mb, 50, 50),
            ("c", "clean", 80 * mb, 1000, 10),  # under the dead-space floor
            ("d", "big", 200 * mb, 100, 900)]
    assert [t["table"] for t in db_compact.plan(rows)] == ["small", "big"]
    assert [t["table"] for t in db_compact.plan(rows, store="d")] == ["big"]
    assert len(db_compact.plan(rows, everything=True)) == 4
    source = inspect.getsource(db_compact.main)
    assert 'if not args.yes' in source  # a dry run unless told


# -- §764: what one listener costs, and when to move up a plan ----------------
def test_a_tile_shown_twice_in_an_hour_is_logged_once(tmp_path):
    import topics as T

    store = T.EventStore(str(tmp_path / "e.db"))
    shown = [("for_you", "a"), ("for_you", "b"), ("trending", "a")]
    at = 1_000_000 * 3600.0 + 5
    assert store.record_impressions("u", shown, at=at) == 3
    assert store.record_impressions("u", shown, at=at + 600) == 0
    # One more tile in the same hour is the only new row.
    assert store.record_impressions("u", shown + [("for_you", "c")], at=at + 900) == 1
    # Somebody else, and the next hour, are occasions of their own.
    assert store.record_impressions("v", shown, at=at + 900) == 3
    assert store.record_impressions("u", shown, at=at + 3600) == 3
    # What the ranking reads is what it read before: occasions, not rows.
    assert store.impression_occasions("u") == {"a": 2, "b": 2, "c": 1}


def test_what_was_not_written_or_was_wiped_is_logged_again(tmp_path, monkeypatch):
    import topics as T

    store = T.EventStore(str(tmp_path / "e.db"))
    shown = [("for_you", "a"), ("for_you", "b")]
    at = 1_000_000 * 3600.0 + 5
    real = store._conn

    class Refusing:
        def executemany(self, *a, **k):
            raise RuntimeError("database away")

    # A write that failed is not "already logged": the next page tries again.
    monkeypatch.setattr(store, "_conn", lambda: Refusing())
    assert store.record_impressions("u", shown, at=at) == 0
    monkeypatch.setattr(store, "_conn", real)
    assert store.record_impressions("u", shown, at=at + 60) == 2
    # A wipe empties the rows, so it empties the memory of them too
    # ([wipe-derived]); so does erasing one listener.
    store.clear()
    assert store.record_impressions("u", shown, at=at + 120) == 2
    store.forget("u")
    assert store.record_impressions("u", shown, at=at + 180) == 2


def test_the_memory_of_what_was_shown_is_bounded(tmp_path, monkeypatch):
    import topics as T

    monkeypatch.setattr(T, "SHOWN_MEMO_LISTENERS", 3)
    store = T.EventStore(str(tmp_path / "e.db"))
    for n in range(10):
        store.record_impressions(f"u{n}", [("for_you", "a")], at=7200.0 * 500)
    assert len(store._shown) == 3


def test_impressions_are_kept_fourteen_days_by_default():
    import topics as T

    if not os.environ.get("IMPRESSION_KEEP_DAYS"):
        assert T.IMPRESSION_TTL == 14 * 86400
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    example = open(os.path.join(here, ".env.example")).read()
    assert "IMPRESSION_KEEP_DAYS=14" in example
    assert "DATABASE_MEMORY_MB=1024" in example


def test_health_says_compact_before_it_says_move_up(monkeypatch):
    import dataclasses

    import app as appmod

    monkeypatch.setattr(appmod, "settings",
                        dataclasses.replace(appmod.settings, database_memory_mb=1000))
    mb = 1048576
    fits = appmod._database_fit(300 * mb, [{"mb": 200, "dead_pct": 5.0}])
    assert fits["advice"] == "fits" and fits["live_mb"] == 290.0
    assert fits["live_pct_of_memory"] == 29.0
    bloated = appmod._database_fit(900 * mb, [{"mb": 600, "dead_pct": 60.0}])
    assert bloated["advice"].startswith("compact") and bloated["dead_mb"] == 360.0
    full = appmod._database_fit(900 * mb, [{"mb": 600, "dead_pct": 2.0}])
    assert "move up a plan" in full["advice"]


def test_audio_in_rows_is_counted(tmp_path):
    from cache import SqliteScriptCache

    cache = SqliteScriptCache(str(tmp_path / "c.db"))
    assert cache.audio_inline_bytes() == 0


def test_production_is_one_instance_and_never_scales_itself():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    blueprint = open(os.path.join(here, "render.yaml")).read()
    production = blueprint[blueprint.index("    name: fam\n"):]
    assert "numInstances: 1" in production
    assert "\n    scaling:" not in blueprint
