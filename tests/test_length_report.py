"""tools/length_report.py: true lengths by episode type, from the real stores."""
from __future__ import annotations

import pytest
import json
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "tools"))  # never first: tools/ shadows app modules

import length_report as R  # noqa: E402

from cache import SqliteScriptCache  # noqa: E402
from episode_quality import QualityStore  # noqa: E402

RATE = 24000


def _sentences(n: int, words: int = 10) -> list:
    return [" ".join(["word"] * (words - 1)) + " end." for _ in range(n)]


def _keep(store, key, query, origin, minutes, seconds, n=12, thread="", threads=()):
    """A script row and its audio: `n` ten-word sentences spread evenly over
    `seconds`, the last starting 4 s before the end."""
    sentences = _sentences(n)
    store.put(key, sentences, ttl=3600, query=query, minutes=minutes,
              origin=origin, thread=thread, threads=threads)
    step = (seconds - 4.0) / (n - 1)
    starts = [round(i * step, 2) for i in range(n)]
    pcm = b"\x00\x00" * int(seconds * RATE)
    assert store.put_audio(key, "v1", RATE, pcm, sentences, starts)


def test_pure_measures():
    assert R.audio_seconds(48000, 24000) == 2.0
    assert R.audio_seconds(0, 24000) is None
    sentences = _sentences(4)
    # 30 words before the last sentence, which starts at 12 s: 150 wpm.
    assert R.speaking_rate(sentences, [0, 4, 8, 12]) == 150.0
    assert R.speaking_rate(sentences[:2], [0, 4]) is None
    # The last sentence takes 4 s at 150 wpm; 2 s of room tone after it.
    assert R.tail_seconds(sentences, [0, 4, 8, 12], 18.0, 150.0) == 2.0
    nexts = {"why did it happen"}
    assert R.episode_type("search", 2, "Why did it  happen", nexts) == "go_deeper"
    assert R.episode_type("myfam", 1.5, "why did it happen", nexts) == "myfam"
    assert R.episode_type("", 1.5, "x", nexts) == "other"


def test_report_from_the_real_stores(tmp_path):
    scripts = SqliteScriptCache(str(tmp_path / "scripts.db"))
    quality = QualityStore(str(tmp_path / "q.db"))
    _keep(scripts, "a", "the eagles win", "myfam", 1.5, 100.0,
          thread="what the eagles do next")
    _keep(scripts, "b", "the fed holds", "myfam", 1.5, 170.0)
    _keep(scripts, "c", "how tides work", "search", 2, 125.0)
    # Asked from episode a's NEXT line: a Go Deeper, whatever its surface.
    _keep(scripts, "d", "what the eagles do next", "search", 1, 75.0)
    quality.record({"key": "b", "sourced": 1, "at": time.time(),
                    "query": "the fed holds", "minutes": 1.5, "origin": "myfam",
                    "structure": "", "category": "", "title": "",
                    "writer_model": "", "prompt": "", "words": 400,
                    "word_budget": 300, "sentences": "[]", "evidence": "",
                    "measures": json.dumps({"length": {
                        "budget_words": 300, "final_words": 400,
                        "repairs": ["over_ceiling"], "status": "ok"}})})

    episodes = R.collect(scripts.path, quality.path, days=1)
    report = R.summarise(episodes, cap=135, target=90)
    types = report["types"]
    assert set(types) == {"myfam", "search", "go_deeper"}

    myfam = types["myfam"]
    assert myfam["episodes"] == 2
    assert myfam["seconds"]["max"] == 170.0
    assert myfam["over_cap"] == 0.5 and myfam["over_2m45"] == 0.5
    assert myfam["content_driven"]["repaired"] == 1.0
    assert myfam["words"]["max"] == 400  # the quality row's count wins

    # A two-minute search that ran 2:05 drifted past what was chosen.
    assert types["search"]["over_selected"] == 1.0
    assert types["search"]["over_selected_seconds"]["median"] == 5.0
    # The one-minute Go Deeper ran 1:15: over too.
    assert types["go_deeper"]["over_selected"] == 1.0

    text = R.render(report)
    assert "myfam: 2 episode(s)" in text and "over the selected length" in text
    # 110 words over 2:05 and 2:50 is under 60 wpm: a broken row, not a
    # voice, so only the two plausible rates are counted.
    assert report["wpm_by_voice"]["v1"]["n"] == 2


def test_a_machine_with_no_episodes_reports_nothing(tmp_path, capsys):
    assert R.collect(str(tmp_path / "none.db"), str(tmp_path / "q.db"), 14) == []
    assert "no kept episode audio" in R.render(R.summarise([], 135, 90))


@pytest.mark.before_ear
def test_structured_episodes_are_reported(capsys):
    """§882: the frame's sentence counts, trims and revisions, per type."""
    def ep(lede, trimmed, revised):
        structure = {"mode": "json", "spoken_words": 220, "trimmed": trimmed,
                     "long_sentences": 0,
                     "lede": {"sentences": lede}, "nut_graf": {"sentences": 2},
                     "close": {"sentences": 1},
                     "body": {"spoken_paragraphs": 3}}
        return {"type": "myfam", "seconds": 95.0, "words": 230, "wpm": 150.0,
                "tail": 1.0, "minutes": 1.5, "voice": "v",
                "length": {"structure": structure, "revised": revised,
                           "final_words": 230}}
    report = R.summarise([ep(1, False, False), ep(3, True, True),
                                      ep(2, False, False), ep(2, False, False)],
                                     cap=135, target=90)
    st = report["types"]["myfam"]["structured"]
    assert st["with_structure"] == 4
    assert st["frame_held"] == 0.75 and st["trimmed"] == 0.25 and st["revised"] == 0.25
    assert "frame held 75%" in R.render(report)


def test_since_splits_by_when_the_script_was_written_and_voicings_are_counted():
    """§921 (P0.3): "over 2:15" read for scripts written under §882's cap
    alone, and one script voiced twice told from two scripts."""
    import datetime as dt

    cut = dt.datetime(2026, 12, 11, tzinfo=dt.timezone.utc).timestamp()

    def ep(key, voice, seconds, written):
        return {"key": key, "voice": voice, "seconds": seconds, "wpm": 160,
                "minutes": 1.5, "words": 240, "tail": 1.0, "type": "myfam",
                "length": {}, "written": written}

    episodes = [ep("a", "v1", 170.0, cut - 86400), ep("a", "v2", 120.0, cut - 86400),
                ep("b", "v1", 100.0, cut + 3600)]
    report = R.summarise(episodes, cap=135, target=90)
    assert report["voicings"]["scripts"] == 2
    assert report["voicings"]["voiced_more_than_once"] == 1
    report["since"] = R.split_since(episodes, "2026-12-11", 135, 90)
    assert report["since"]["before"]["types"]["myfam"]["over_cap"] == 0.5
    assert report["since"]["after"]["types"]["myfam"]["over_cap"] == 0.0
    text = R.render(report)
    assert "written before / after 2026-12-11" in text
    assert "voiced in more than one voice" in text
