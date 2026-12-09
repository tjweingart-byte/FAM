"""Measure the production voice's words per minute from kept audio
(rule:content-driven-length, Phase 0 item 8 / Phase 6 calibration).

Read-only. For every kept episode's audio (`episode_audio` in scripts.db, or
its Postgres copy when DATABASE_URL is set), the speaking rate is

    count_words(every sentence but the last) / (start of the last sentence / 60)

- the counter is `episode_length.count_words`, the one the budgets and the
checks use, and measuring up to the last sentence's start leaves out the tail
silence `_finish` pads with. Reported per voice, with the median and spread;
`--write` puts the overall median into `episode_length_config.json`'s
`voice_wpm` (a change to review and commit, never applied in production).

    python tools/length_calibrate.py                 # report
    python tools/length_calibrate.py --days 14 --min 20
    python tools/length_calibrate.py --write         # update the config
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import episode_length  # noqa: E402
from config import settings  # noqa: E402
from paths import data_path  # noqa: E402


def rate(sentences: list, starts: list):
    """Words per minute for one episode's audio, or None when it cannot say."""
    if len(sentences) < 3 or len(starts) != len(sentences):
        return None
    spoken_until = float(starts[-1])
    if spoken_until <= 5:
        return None
    words = episode_length.count_words(" ".join(str(s) for s in sentences[:-1]))
    return words / (spoken_until / 60.0)


def measure(path: str, days: float) -> dict:
    since = time.time() - days * 86400 if days else 0
    by_voice: dict = defaultdict(list)
    with closing(db.connect(path)) as conn:
        rows = conn.execute(
            "SELECT voice, sentences, starts FROM episode_audio WHERE created >= ?",
            (since,)).fetchall()
    for voice, sentences, starts in rows:
        try:
            wpm = rate(json.loads(sentences), json.loads(starts))
        except (TypeError, ValueError):
            continue
        if wpm and 60 <= wpm <= 260:
            by_voice[voice or "?"].append(wpm)
    return by_voice


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", default="", help="scripts.db (default: the app's)")
    parser.add_argument("--days", type=float, default=30)
    parser.add_argument("--min", type=int, default=10,
                        help="episodes needed before a number is trusted")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    path = args.db or data_path("CACHE_PATH", "scripts.db", settings.cache_path)
    by_voice = measure(path, args.days)
    every = [w for rates in by_voice.values() for w in rates]
    print(f"configured voice_wpm: {episode_length.config()['voice_wpm']}")
    for voice, rates in sorted(by_voice.items()):
        spread = (f" (p10 {statistics.quantiles(rates, n=10)[0]:.0f}, "
                  f"p90 {statistics.quantiles(rates, n=10)[-1]:.0f})"
                  if len(rates) >= 10 else "")
        print(f"  {voice}: {statistics.median(rates):.1f} wpm over "
              f"{len(rates)} episode(s){spread}")
    if len(every) < args.min:
        print(f"only {len(every)} measurable episode(s); need {args.min}. "
              "Nothing written.")
        return 1
    median = round(statistics.median(every))
    print(f"all voices: {median} wpm over {len(every)} episode(s)")
    if args.write:
        cfg_path = episode_length.CONFIG_PATH
        cfg = json.loads(cfg_path.read_text())
        cfg["voice_wpm"] = median
        cfg_path.write_text(json.dumps(cfg, indent=1) + "\n")
        print(f"wrote voice_wpm={median} to {cfg_path.name}; review and commit it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
