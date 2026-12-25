"""The suite runs on every core, and three things that made it slow or
order-dependent stay fixed (§797)."""
from __future__ import annotations

import os
import pathlib

import pytest

import categories
import category_seed

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_the_seed_rebuilds_the_index_once_not_once_a_row(tmp_path, monkeypatch):
    store = categories.CategoryStore(str(tmp_path / "tree.db"))
    reloads = []
    real = categories.CategoryStore.reload
    monkeypatch.setattr(categories.CategoryStore, "reload",
                        lambda self: reloads.append(1) or real(self))
    added = categories.apply_seed(store)
    assert added > 100
    assert len(reloads) <= 3            # the seed's one, and the owner's pass
    assert categories.apply_seed(store) == 0


def test_a_seeded_node_sits_one_below_its_parent(tmp_path):
    store = categories.CategoryStore(str(tmp_path / "tree.db"))
    categories.apply_seed(store)
    for phrase, parent in category_seed.rows():
        node = store.get(categories.normalise(phrase))
        if node is None or not node.parent_id:
            continue
        assert node.depth == store.depth_of(node.parent_id) + 1, phrase
    # Read back from the table the same as it was held while seeding.
    held = {k: (v.parent_id, v.depth, v.source) for k, v in store.nodes().items()}
    again = categories.CategoryStore(store.path)
    assert held == {k: (v.parent_id, v.depth, v.source)
                    for k, v in again.nodes().items()}


def test_each_test_has_its_own_empty_stores(tmp_path):
    import app as appmod

    assert str(tmp_path) in appmod.ACCOUNTS.path
    assert str(tmp_path) in appmod.EVENTS.path
    assert appmod.MIXES.path == appmod.PUSH.path


@pytest.mark.sqlite_file
def test_each_tests_stores_are_files_of_its_own(tmp_path):
    """On SQLite a store is a file in the test's own folder. On Postgres a
    store is a schema and no file is ever written, so CI's Postgres job
    skips this one (§243)."""
    import app as appmod

    assert str(tmp_path) in appmod.SAVED.path
    assert pathlib.Path(appmod.SAVED.path).exists()


def test_the_dotenv_guard_is_set_for_every_test():
    assert os.environ.get("FAM_IGNORE_DOTENV") == "1"


def test_the_check_and_ci_run_the_suite_on_every_core():
    assert "-n auto --dist loadfile" in (ROOT / "dev.sh").read_text()
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "pytest tests/ -q -n auto --dist loadfile" in ci
    assert "pytest-xdist" in (ROOT / "requirements.txt").read_text()


def test_the_check_main_waits_for_is_one_ci_reports():
    """`Main` requires "postgres"; the matrix reports "postgres (0)" and so
    on, so one job carries the plain name, and fails when a part does (§785)."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    job = ci.split("\n  postgres-all:\n")[1]
    assert "    name: postgres\n    needs: postgres\n    if: always()\n" in job
    assert "needs.postgres.result" in job and 'test "$RESULT" = success' in job
