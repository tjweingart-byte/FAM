"""What the score check did, from the quality rows - read-only (D11, S0.2).

`ScoreGuard` records every sentence it removes or alters
(`ScoreGuard.decisions`, kept on each episode's quality row as
`measures["score_check"]`, docs/SCORE_CHECK_PLAN.md S0.1). This counts them
for the last fourteen days:

- by reason class (score, period, who is ahead, level, result, under way...);
- by scoreboard outcome (facts / none / failed / no entity);
- by league (the scoreboard's, where there was one) and by surface (the
  row's origin: search, myfam, dailyfam, trending, prefetch...);
- and lists the fifty most recent sentences with what they became, which
  the owner labels "right to remove" or "should have been said" for the
  set every later phase is measured on (S0.3).

    python tools/score_check_report.py              # last 14 days
    python tools/score_check_report.py --days 3 --json
    python tools/score_check_report.py --recent 100
    python tools/score_check_report.py --notices    # every past notice (S0.3)

`--notices` prints the score check's `/admin` notices instead - every one in
the window, where `/admin` shows a kind's newest eight - with the question
and the first sentence each removed: what the owner labels for S0.3 from
before S0.1 kept every sentence.

Reads `EPISODE_QUALITY_DB` (or Postgres with DATABASE_URL), never writes,
never calls a model or the network. Run where the production data is (a
Render shell); here it reports nothing. Rows written before S0.1 carry no
record and are not counted.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import score_guard  # noqa: E402

DAYS = 14
RECENT = 50


def summarize(rows, days: float = DAYS, recent: int = RECENT) -> dict:
    """The report from quality rows (`at`, `key`, `query`, `origin`,
    `measures`). Pure: tested without a database."""
    episodes = touched = 0
    by = {"reason": Counter(), "board": Counter(), "league": Counter(),
          "surface": Counter(), "outcome": Counter()}
    per_episode = Counter()
    sentences = []
    for row in rows:
        episodes += 1
        try:
            measures = json.loads(row.get("measures") or "{}")
        except (TypeError, ValueError):
            continue
        checked = measures.get("score_check") or []
        if not checked:
            continue
        touched += 1
        surface = str(row.get("origin") or "") or "unknown"
        for d in checked:
            board = score_guard.BOARD_GROUPS.get(str(d.get("board") or "none"),
                                                 str(d.get("board") or "none"))
            by["reason"][d.get("reason") or "other"] += 1
            by["board"][board] += 1
            by["league"][d.get("league") or "-"] += 1
            by["surface"][surface] += 1
            by["outcome"][d.get("outcome") or "removed"] += 1
            sentences.append({
                "at": float(row.get("at") or 0), "query": row.get("query") or "",
                "episode": f"{row.get('key', '')}.{row.get('sourced', '')}",
                "surface": surface, "board": board,
                "league": d.get("league") or "", "reason": d.get("reason") or "",
                "why": d.get("why") or "", "outcome": d.get("outcome") or "",
                "sentence": d.get("sentence") or "", "became": d.get("became") or ""})
        per_episode[len(checked)] += 1
    sentences.sort(key=lambda s: -s["at"])
    return {"days": days, "episodes": episodes, "episodes_touched": touched,
            "decisions": len(sentences),
            "by": {name: dict(c.most_common()) for name, c in by.items()},
            "per_episode": dict(sorted(per_episode.items())),
            "recent": sentences[:recent]}


def _rows(days: float) -> list:
    import episode_quality

    since = time.time() - days * 86400
    return episode_quality.store()._rows(
        "SELECT key, sourced, at, query, origin, measures FROM episodes "
        "WHERE at >= ? ORDER BY at DESC", (since,))


def notices(rows) -> list:
    """The score check's notices among pipeline error rows, newest first."""
    return sorted(({"at": float(r.get("at") or 0), "kind": r.get("kind") or "",
                    "query": r.get("query") or "", "detail": r.get("detail") or ""}
                   for r in rows if str(r.get("kind") or "").startswith("score check")),
                  key=lambda r: -r["at"])


def _notice_rows(days: float) -> list:
    import pipeline_errors

    return pipeline_errors.ErrorStore().since(time.time() - days * 86400)


def show_notices(found: list) -> None:
    print(f"{len(found)} score check notices\n")
    for i, n in enumerate(found, 1):
        when = time.strftime("%m-%d %H:%M", time.localtime(n["at"]))
        print(f"{i:>3}. {when}  {n['kind']}\n     asked: {n['query']}\n"
              f"     {n['detail']}\n")


def show(report: dict) -> None:
    print(f"{report['episodes']} episodes kept in the last {report['days']:g} days; "
          f"the score check touched {report['episodes_touched']} "
          f"({report['decisions']} sentences)\n")
    for name, title in (("outcome", "outcome"), ("reason", "reason class"),
                        ("board", "scoreboard"), ("league", "league"),
                        ("surface", "surface")):
        counts = report["by"][name]
        if not counts:
            continue
        print(f"  by {title}:")
        for value, n in counts.items():
            print(f"    {value:<22}{n:>6}")
        print()
    if report["per_episode"]:
        print("  sentences touched per episode: " + ", ".join(
            f"{k}: {v}" for k, v in report["per_episode"].items()) + "\n")
    print(f"  the {len(report['recent'])} most recent:")
    for i, s in enumerate(report["recent"], 1):
        when = time.strftime("%m-%d %H:%M", time.localtime(s["at"]))
        print(f"\n  {i:>3}. [{s['outcome']}, {s['reason']}; board {s['board']}"
              f"{', ' + s['league'] if s['league'] else ''}; {s['surface']}] {when}")
        print(f"       asked: {s['query'][:100]}")
        print(f"       wrote: {s['sentence']}")
        if s["became"]:
            print(f"       spoke: {s['became']}")
        print(f"       why:   {s['why']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=float, default=DAYS)
    parser.add_argument("--recent", type=int, default=RECENT)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--notices", action="store_true",
                        help="every past score check notice on /admin, in full")
    args = parser.parse_args(argv)
    if args.notices:
        found = notices(_notice_rows(args.days))
        if args.json:
            print(json.dumps(found, indent=2))
        else:
            show_notices(found)
        return 0
    report = summarize(_rows(args.days), args.days, args.recent)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        show(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
