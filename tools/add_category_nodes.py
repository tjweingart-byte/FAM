"""Add a batch of new category nodes, add-only (PROBLEMS.md §830).

    python tools/add_category_nodes.py                 # dry run: what it would do
    python tools/add_category_nodes.py --apply         # add them
    python tools/add_category_nodes.py --apply --db /path/categories.db

The batch defaults to every file in `category_additions.BATCHES`. The tree
is the one `CATEGORIES_DB` names (or `DATABASE_URL`'s Postgres), as the app
opens it. Run it on staging first; production by hand. A running server
picks the new nodes up within ten minutes (`_reload_categories_forever`),
or at its next boot.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories  # noqa: E402
import category_additions as A  # noqa: E402
import category_health  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv", nargs="*", help="batch files (default: every batch)")
    ap.add_argument("--db", help="the categories database (default: as the app opens it)")
    ap.add_argument("--apply", action="store_true", help="write; without it, a dry run")
    args = ap.parse_args(argv)
    files = args.csv or [os.path.join(A.DATA, b) for b in A.BATCHES]
    rows = [r for f in files for r in A.load(f)]
    store = categories.CategoryStore(args.db)
    print(f"tree: {store.path}")
    p = A.plan(store, rows)
    print(json.dumps({k: v for k, v in p.items() if k != "_add"}, indent=2))
    if p["stops"]:
        print("refused: fix the rows above first", file=sys.stderr)
        return 2
    if not args.apply:
        print("dry run - nothing written; --apply to add")
        return 0
    report = A.run(store, rows)
    print(json.dumps(report, indent=2))
    health = category_health.check(store)
    failing = {c["name"]: c["found"] for c in health["checks"]
               if c["blocking"] and not c["ok"]}
    print("tree health, blocking:", json.dumps(failing, indent=2) if failing else "none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
