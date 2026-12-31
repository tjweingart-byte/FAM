"""How sure FAM is which team its episodes mean (PROBLEMS.md §1028).

    python tools/team_resolution_report.py              # the newest 2000 kept episodes
    python tools/team_resolution_report.py --show 40    # and the ones left open, with why

Read only and free. Run it where the episodes are. `resolved` is one team;
`side open` is one school or club but not which of its sides; `open` could
still be more than one. The open share is what Phase 3 would send down the
general-picture path: if it is high, the resolver needs more evidence, never
a lower bar.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def summary(rows) -> dict:
    """What `cache.team_rows` holds, counted by name mentioned."""
    out = {"episodes": 0, "episodes_open": 0, "resolved": 0, "side_open": 0, "open": 0,
           "methods": collections.Counter(), "names": collections.Counter(),
           "examples": []}
    for query, raw, origin, _at in rows:
        try:
            teams = json.loads(raw)
        except ValueError:
            continue
        out["episodes"] += 1
        undecided = []
        for team in teams:
            if team.get("status") == "resolved":
                out["resolved"] += 1
                out["methods"][team.get("method", "")] += 1
            elif team.get("club"):
                out["side_open"] += 1
            else:
                out["open"] += 1
                out["names"][team["mention"]] += 1
                undecided.append(team)
        if undecided:
            out["episodes_open"] += 1
            out["examples"].append((origin, query, undecided))
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument("--show", type=int, default=0)
    args = parser.parse_args(argv)
    import cache

    found = summary(cache.build_cache().team_rows(args.limit))
    total = found["resolved"] + found["side_open"] + found["open"]
    print(f"{found['episodes']} kept episodes name a team; "
          f"{found['episodes_open']} of them leave one open")
    if not total:
        return 0
    for name in ("resolved", "side_open", "open"):
        print(f"  {name.replace('_', ' '):10} {found[name]:5}  {found[name] / total:.0%}")
    print("  decided by: " + (", ".join(
        f"{how} {n}" for how, n in found["methods"].most_common()) or "-"))
    print("  names left open: " + (", ".join(
        f"{name} {n}" for name, n in found["names"].most_common(15)) or "-"))
    for origin, query, teams in found["examples"][:args.show]:
        print(f"\n[{origin}] {query[:140]}")
        for team in teams:
            print(f"  {team['mention']}: {team.get('possible', 0)} possible; "
                  + "; ".join(team.get("evidence", [])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
