"""§799: a store "exists" when its tables do, not when a file does.

With `DATABASE_URL` set every store lives in Postgres and no SQLite file is
ever written, so `os.path.exists(data_path(...))` is False for ever. It looked
right while the web process painted pictures and built Trending itself - that
opened the store, and an open handle answered yes. Once those jobs moved to
fam-worker (§795) the web never opened them, and /admin/thumbnails showed
nothing, tiles lost their pictures and Trending's rail read no edition.
"""
from __future__ import annotations

import pathlib
import re

import db as store_db

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_no_store_is_judged_by_a_file():
    pattern = re.compile(r"os\.path\.exists\(\s*data_path\(")
    found = []
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if rel.parts[0] in {"tests", ".git", "node_modules", "venv", ".venv"}:
            continue
        if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
            found.append(str(rel))
    assert not found, ("a store's existence is a file check, which is always "
                       f"False on Postgres - use db.has_tables: {found}")


def test_each_store_asks_for_its_tables(monkeypatch, tmp_path):
    import local_news
    import thumbnails
    import trending_bank
    from agents import supervisor_training

    asked = []

    def has_tables(path):
        asked.append(pathlib.Path(str(path)).name)
        return True

    monkeypatch.setattr(store_db, "has_tables", has_tables)
    monkeypatch.setattr(thumbnails, "_STORE", None)
    monkeypatch.setattr(trending_bank, "_STORE", None)
    monkeypatch.setattr(supervisor_training, "_STORE", [None])
    for var in ("THUMBNAILS_DB", "TRENDING_BANK_DB", "LOCAL_NEWS_DB", "AGENTS_DB"):
        monkeypatch.setenv(var, str(tmp_path / "none" / f"{var.lower()}.db"))

    assert thumbnails._exists()
    assert trending_bank._exists()
    assert local_news.exists()
    assert supervisor_training.exists()
    assert len(asked) == 4


def test_a_missing_picture_store_is_asked_once_a_window(monkeypatch):
    """Every tile asks; under Postgres a no is a round trip, so it is kept
    for `REFRESH_SECONDS`. A yes is kept by `db.has_tables` itself."""
    import thumbnails

    calls = []
    monkeypatch.setattr(store_db, "enabled", lambda: True)
    monkeypatch.setattr(store_db, "has_tables",
                        lambda path: calls.append(path) or False)
    monkeypatch.setattr(thumbnails, "_STORE", None)
    monkeypatch.setattr(thumbnails, "_ABSENT_AT", [None])
    clock = [1000.0]
    monkeypatch.setattr(thumbnails.time, "time", lambda: clock[0])

    assert not any(thumbnails._exists() for _ in range(50))
    assert len(calls) == 1
    clock[0] += thumbnails.REFRESH_SECONDS + 1
    assert not thumbnails._exists()
    assert len(calls) == 2
