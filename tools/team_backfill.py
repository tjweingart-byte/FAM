"""Find the kept episodes about the wrong team, then put them right (PROBLEMS.md §1033).

    python tools/team_backfill.py                 # the list; changes nothing
    python tools/team_backfill.py --apply team_backfill.json --approve <sha256>
    python tools/team_backfill.py --apply team_backfill.json --approve <sha256> --skip 3,7

Free: no model, no provider. Run it where the episodes are, on production. The
first run prints the list and the exact command that applies it; `--skip` leaves
out the numbers given, and `--dry-run` says what applying would do. What each
heading means is in `team_backfill.py`.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="team_backfill.json")
    parser.add_argument("--show", type=int, default=0, help="print only the first N of each kind")
    parser.add_argument("--apply", default="")
    parser.add_argument("--approve", default="")
    parser.add_argument("--skip", default="", help="numbers to leave as they are: 3,7")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        skip = [int(n) for n in args.skip.replace(",", " ").split()]
    except ValueError:
        parser.error("--skip takes the numbers in the list: 3,7")

    import cache as cache_mod
    import team_backfill as backfill

    cache = cache_mod.SqliteScriptCache()
    if args.apply:
        out = backfill.apply(cache, args.apply, args.approve, skip, args.dry_run)
        if out.get("refused"):
            print(out["refused"])
            return 2
        print(("Would have: " if args.dry_run else "Done: ")
              + f"{out['retired']} taken out of service, {out['refiled']} moved, "
              f"{out['recorded']} had their teams recorded, {out['left']} left as you asked, "
              f"{len(out['skipped'])} changed since the list was made, "
              f"{len(out['failed'])} failed.")
        for item in out["skipped"] + out["failed"]:
            print(f"    {item['n']}. {item['why']}")
        return 1 if out["failed"] else 0

    proposal = backfill.propose(cache)
    digest = backfill.write_report(proposal, args.out)
    n = backfill.counts(proposal)
    print("\n".join(backfill.lines(proposal, args.show)))
    print(f"{n['scanned']} kept episodes read; {n['shared']} name a team whose name others "
          f"share: {n['passed']} are right, {n['failed']} are not.")
    print(f"  take out of service {n['retire']}, move {n['refile']}, for you to look at "
          f"{n['look']}. {n['record']} more only have their teams recorded.")
    if n["errors"]:
        print(f"  {n['errors']} could not be read; the log says why.")
    print(f"Nothing was changed. The list is {args.out} "
          f"(and {os.path.splitext(args.out)[0]}.md).")
    if proposal["changes"]:
        print("To do it:\n    python tools/team_backfill.py --apply "
              f"{args.out} --approve {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
