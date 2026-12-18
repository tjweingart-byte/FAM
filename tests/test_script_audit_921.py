"""tools/script_audit.py (§921, P0.1): what kept scripts say, read-only, on a
fixture store holding one of each defect. No key, no model."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "tools"))  # never first: tools/ shadows app modules

import script_audit as A  # noqa: E402

import pipeline_errors  # noqa: E402
from cache import SqliteScriptCache  # noqa: E402

CLEAN = ["The first record of a decorated tree comes from Alsace.",
         "A town paid a forester to guard the firs.",
         "By the 1840s the custom had reached London."]


def _store(tmp_path):
    store = SqliteScriptCache(str(tmp_path / "scripts.db"))
    rows = {
        "clean": ("where the tree began", "search", CLEAN),
        "say": ("the alsace tree", "search",
                ["SAY: Sélestat = say-lay-STAH\n\nStrasbourg raised a tree in 1539."] + CLEAN),
        "fragment": ("who first decorated", "search",
                     CLEAN + ["Historians don't agree on who first dec"]),
        "json": ("eagles giants", "myfam", CLEAN + ["],. :."]),
        "timeline": ("a history", "search",
                     ["In 1521 a town kept a record.", "In 1539 the cathedral raised one.",
                      "By 1605 a visitor described it.", "It spread."]),
    }
    for key, (query, origin, sentences) in rows.items():
        store.put(key, sentences, ttl=3600, query=query, minutes=1.5, origin=origin)
    return store


def test_each_defect_is_found_and_the_clean_row_is_not(tmp_path):
    _store(tmp_path)
    errors = pipeline_errors.ErrorStore(str(tmp_path / "errors.db"))
    import time
    errors.add([pipeline_errors.row("writer", "stopped at its word valve",
                                    "336 of about 225 words", "who first decorated",
                                    pipeline_errors.NOTICE, at=time.time())])
    rows = {r["key"]: r for r in A.collect(str(tmp_path / "scripts.db"),
                                           str(tmp_path / "errors.db"), 1)}
    assert A.score(rows["clean"]) == 0
    assert "say" in rows["say"]["audit"]["residue"]
    assert "line_break" in rows["say"]["audit"]["residue"]
    assert rows["say"]["audit"]["voice_residue"]
    assert rows["fragment"]["audit"]["fragment_end"]
    assert rows["fragment"]["notices"] == {"valve": 1}
    assert rows["json"]["audit"]["voice_residue"]
    assert rows["timeline"]["audit"]["timeline"]
    report = A.summarise(list(rows.values()))
    search = report["types"]["search"]
    assert search["scripts"] == 4 and search["fragment_end"] == 1
    assert search["worst"][0]["key"] in ("say", "fragment")
    assert "myfam" in report["types"]
    text = A.render(report)
    assert "residue in a kept sentence" in text


def test_it_never_writes_without_yes(tmp_path, capsys):
    store = _store(tmp_path)
    args = ["--days", "1", "--scripts-db", str(tmp_path / "scripts.db"),
            "--quality-db", str(tmp_path / "q.db"),
            "--errors-db", str(tmp_path / "errors.db"), "--retire"]
    assert A.main(args) == 0
    assert "nothing changed" in capsys.readouterr().out
    assert store.get("say", current=False)
    assert A.main(args + ["--yes"]) == 0
    assert not SqliteScriptCache(str(tmp_path / "scripts.db")).get("say")
    assert SqliteScriptCache(str(tmp_path / "scripts.db")).get("clean")


def test_a_machine_with_no_scripts_reports_nothing(tmp_path):
    assert A.collect(str(tmp_path / "none.db"), str(tmp_path / "e.db"), 14) == []
    assert "no kept scripts" in A.render(A.summarise([]))
