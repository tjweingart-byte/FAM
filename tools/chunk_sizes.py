"""Are short chunks read worse? Measured before anything is built (PROBLEMS.md
§931, P5.2), from the voice worker's own counts.

P5.1 ends a chunk at every section start, so more chunks are short. The plan's
question: do chunks under five words carry more than their share of retakes
(§652, a reading said twice), squeal retakes (§856) and readings that ran
short (P5.3)? Only if they do does `SpeechAssembler.flush` merge a final
fragment under five words into the chunk before it.

The worker counts every reading by its size in words since it started
(`ChatterboxEngine.by_words`, in its `/health` as `readings_by_words`). This
reads that and answers the question:

    python tools/chunk_sizes.py --url https://<worker-host>:<port>
    python tools/chunk_sizes.py --file health.json       # a saved /health
    python tools/chunk_sizes.py --url ... --json

The worker's bearer token, if it has one, is read from `REMOTE_VOICE_TOKEN`.
Read-only; costs no synthesis. A worker that restarted has counted only since
then: let it voice a day of episodes first.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

#: The bucket P5.2 asks about: chunks under five words.
SHORT = "1-4"
#: Below this many problems in all the answer is "not enough yet".
MIN_PROBLEMS = 5


def table(by_words: dict) -> list[dict]:
    """One row a bucket: readings, problems, and each one's share of all."""
    rows = []
    readings = sum(int(r.get("readings", 0)) for r in by_words.values())
    problems = sum(_problems(r) for r in by_words.values())
    for bucket, r in sorted(by_words.items(), key=lambda kv: _low(kv[0])):
        n, p = int(r.get("readings", 0)), _problems(r)
        rows.append({"bucket": bucket, "readings": n,
                     "retakes": int(r.get("retakes", 0)),
                     "squeal_retakes": int(r.get("squeal_retakes", 0)),
                     "short": int(r.get("short", 0)), "problems": p,
                     "reading_share": round(n / readings, 3) if readings else 0.0,
                     "problem_share": round(p / problems, 3) if problems else 0.0})
    return rows


def verdict(by_words: dict) -> str:
    """The answer to P5.2, in a sentence."""
    rows = {r["bucket"]: r for r in table(by_words)}
    problems = sum(r["problems"] for r in rows.values())
    if problems < MIN_PROBLEMS:
        return (f"Not enough yet: {problems} problem reading(s) in all. Let the "
                "worker voice more episodes before deciding.")
    short = rows.get(SHORT)
    if not short or not short["readings"]:
        return "No chunk under five words has been read; nothing to merge."
    if short["problem_share"] > short["reading_share"]:
        return (f"Chunks under five words are {short['reading_share']:.0%} of readings "
                f"and {short['problem_share']:.0%} of problems: more than their share. "
                "Build P5.2's merge (a final fragment under five words joins the "
                "chunk before it while that chunk is not yet voiced).")
    return (f"Chunks under five words are {short['reading_share']:.0%} of readings and "
            f"{short['problem_share']:.0%} of problems: no more than their share. "
            "Build nothing.")


def _problems(row: dict) -> int:
    return sum(int(row.get(k, 0)) for k in ("retakes", "squeal_retakes", "short"))


def _low(bucket: str) -> int:
    try:
        return int(bucket.split("-")[0].rstrip("+"))
    except ValueError:
        return 0


def _health(url: str) -> dict:
    import httpx

    token = os.environ.get("REMOTE_VOICE_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = httpx.get(url.rstrip("/") + "/health", headers=headers, timeout=20)
    response.raise_for_status()
    return response.json()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="the voice worker's address")
    source.add_argument("--file", help="a saved /health JSON")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    health = _health(args.url) if args.url else json.load(open(args.file))
    by_words = health.get("readings_by_words") or {}
    if not by_words:
        print("This worker reports no readings_by_words: it is older than §931, "
              "or has voiced nothing since it started.")
        return 1
    rows, answer = table(by_words), verdict(by_words)
    if args.json:
        print(json.dumps({"rows": rows, "verdict": answer,
                          "short_readings": health.get("short_readings")}, indent=2))
        return 0
    print(f"{'words':>7} {'readings':>9} {'retakes':>8} {'squeal':>7} {'short':>6} "
          f"{'of reads':>9} {'of problems':>12}")
    for r in rows:
        print(f"{r['bucket']:>7} {r['readings']:>9} {r['retakes']:>8} "
              f"{r['squeal_retakes']:>7} {r['short']:>6} {r['reading_share']:>9.0%} "
              f"{r['problem_share']:>12.0%}")
    print()
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
