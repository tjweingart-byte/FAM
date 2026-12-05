"""The voice cost projection (tools/voice_cost.py).

What is pinned: a hosted voice is priced by the characters each way of running
it would voice - every written episode (as today), only played ones (on tap),
or only as far as anyone got plus a lookahead (stop early); the pod is a fixed
bill whatever is voiced; listens are matched to their episode; and reading
never creates a store.
"""
from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))

import metering  # noqa: E402
import voice_cost  # noqa: E402
from voice_cost import Episode  # noqa: E402


def _eps():
    return [
        Episode("a", 1, "search", chars=3000, seconds=200, listens=2,
                furthest=0.5, shares=[0.5, 0.2]),
        Episode("b", 2, "myfam", chars=3000, seconds=200),         # voiced ahead, unheard
        Episode("c", 3, "prefetch", chars=3000, seconds=200),      # script only, unheard
    ]


def test_three_ways_of_running_a_hosted_voice():
    chars = voice_cost.characters(_eps(), voices=1.0, ahead=("myfam",),
                                  lookahead_seconds=20)
    assert chars["as today"] == 6000          # the search and the voiced-ahead tile
    assert chars["on tap"] == 3000            # the played one, whole
    assert chars["stop early"] == 3000 * 0.6  # furthest 50% + 20 s of 200 s


def test_more_voices_kept_cost_more_today_only():
    two = voice_cost.characters(_eps(), voices=2.0, ahead=("myfam",))
    assert two["as today"] == 12000
    assert two["on tap"] == 3000


def test_projection_prices_and_the_pod_is_fixed():
    report = voice_cost.project(_eps(), {"voices_per_episode": 1.0}, days=30)
    lines = {ln["voice"]: ln for ln in report["lines"]}
    assert lines["ElevenLabs flash, as today"]["usd_month"] == round(6000 / 1000 * 0.05, 2)
    assert lines["ElevenLabs multilingual, on tap"]["usd_month"] == round(3000 / 1000 * 0.10, 2)
    pod = metering.GPU_USD_PER_HOUR * metering.GPU_HOURS_PER_DAY * 30
    assert lines["Chatterbox, always-on pod"]["usd_month"] == round(pod, 2)
    big = voice_cost.project(_eps(), {"voices_per_episode": 1.0}, days=30,
                             monthly_listens=200)
    big_lines = {ln["voice"]: ln for ln in big["lines"]}
    assert big_lines["Chatterbox, always-on pod"]["usd_month"] == round(pod, 2)
    assert big_lines["ElevenLabs flash, on tap"]["usd_month"] == round(
        3000 * 100 / 1000 * 0.05, 2)


def test_reads_the_stores_and_matches_listens(tmp_path, monkeypatch):
    import episode_quality

    for var, name in (("METERING_DB", "metering.db"), ("CACHE_PATH", "scripts.db")):
        monkeypatch.setenv(var, str(tmp_path / name))
    now = time.time()
    q = episode_quality.store()
    q.record({"key": "k1", "sourced": 1000, "at": now - 60, "query": "q",
              "minutes": 3, "origin": "search", "words": 0, "structure": "",
              "category": "", "title": "", "writer_model": "", "prompt": "",
              "word_budget": 0, "evidence": "", "measures": "{}",
              "sentences": json.dumps(["One two three.", "Four five."])}, now=now)
    q.note_listen("k1", 1002, "listener", heard=90, duration=180, minutes=3, now=now)
    q.note_listen("k1", 9999, "stranger", heard=180, duration=180, minutes=3, now=now)
    episodes, facts = voice_cost.gather(30, now)
    assert len(episodes) == 1
    ep = episodes[0]
    assert ep.chars == len("One two three. Four five.")
    assert ep.listens == 1 and ep.furthest == 0.5 and ep.seconds == 180
    assert facts["voices_per_episode"] == 1.0 and not facts["voices_measured"]
    assert not (tmp_path / "metering.db").exists()
    assert not (tmp_path / "scripts.db").exists()


def test_what_if_runs_with_no_stores(capsys):
    assert voice_cost.main(["--what-if", "--episodes", "10"]) == 0
    out = capsys.readouterr().out
    assert "ElevenLabs flash, on tap" in out and "Chatterbox, always-on pod" in out
