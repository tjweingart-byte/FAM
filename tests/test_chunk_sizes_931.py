"""Short chunks measured before anything is built, and a short reading
reported (PROBLEMS.md §931, P5.2 and P5.3). No voice: the counts are fed in."""
from __future__ import annotations

import os
import struct
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import chunk_sizes  # noqa: E402
import pace_level  # noqa: E402
import tts  # noqa: E402


def test_words_fall_in_buckets():
    assert pace_level.word_bucket("one two three") == "1-4"
    assert pace_level.word_bucket(" ".join(["w"] * 5)) == "5-9"
    assert pace_level.word_bucket(" ".join(["w"] * 34)) == "20-34"
    assert pace_level.word_bucket(" ".join(["w"] * 60)) == "35+"
    assert pace_level.word_bucket("") == "0"


def test_short_chunks_over_their_share_say_build_the_merge():
    by = {"1-4": {"readings": 10, "retakes": 4, "squeal_retakes": 2, "short": 0},
          "20-34": {"readings": 90, "retakes": 2, "squeal_retakes": 1, "short": 1}}
    answer = chunk_sizes.verdict(by)
    assert "more than their share" in answer and "Build P5.2" in answer
    rows = {r["bucket"]: r for r in chunk_sizes.table(by)}
    assert rows["1-4"]["reading_share"] == 0.1 and rows["1-4"]["problem_share"] == 0.6


def test_short_chunks_at_their_share_say_build_nothing():
    by = {"1-4": {"readings": 10, "retakes": 1},
          "20-34": {"readings": 90, "retakes": 9}}
    assert chunk_sizes.verdict(by).endswith("Build nothing.")


def test_too_few_problems_decide_nothing():
    assert chunk_sizes.verdict({"1-4": {"readings": 3, "retakes": 1}}).startswith("Not enough")


def _pcm(seconds: float, rate: int = 24000) -> bytes:
    return struct.pack("<h", 8000) * int(seconds * rate)


def test_a_reading_that_ran_short_is_counted_and_logged(monkeypatch, caplog):
    E = tts.ChatterboxEngine
    monkeypatch.setattr(E, "by_words", {})
    monkeypatch.setattr(E, "short_readings", 0)
    text = " ".join(["word"] * 10)                 # 4 s at 150 wpm
    import dataclasses
    monkeypatch.setattr(tts, "settings", dataclasses.replace(tts.settings, target_wpm=150))
    with caplog.at_level("WARNING"):
        E._count_reading(text, _pcm(1.0), 24000, (E.retakes, E.squeal_retakes))
        E._count_reading(text, _pcm(4.0), 24000, (E.retakes, E.squeal_retakes))
    assert E.short_readings == 1
    assert E.by_words["10-19"] == {"readings": 2, "retakes": 0, "squeal_retakes": 0, "short": 1}
    assert "a reading ran short" in caplog.text


def test_the_worker_reports_them(monkeypatch):
    from voice_worker import server
    monkeypatch.setattr(tts.ChatterboxEngine, "by_words", {"1-4": {"readings": 1}})
    assert server._by_words() == {"1-4": {"readings": 1}}
