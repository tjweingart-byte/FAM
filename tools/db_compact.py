#!/usr/bin/env python3
"""Hand deleted rows' space back to the database's disk (§763).

Deleting rows in Postgres does not shrink a table: the space is reused by
later rows but stays on the disk, so a database that was once large stays
large on Render's storage meter. `VACUUM FULL` rewrites a table without its
dead space. It needs free disk as large as the table it rewrites, and it
locks that table while it works - so this goes smallest table first, one at
a time, and stops at the first that does not fit rather than fill the disk.

With no flag it changes nothing and prints what it would do:

    DATABASE_URL='<the External URL from the database's Connect menu>' \\
        python tools/db_compact.py

    DATABASE_URL='...' python tools/db_compact.py --yes          # do it
    DATABASE_URL='...' python tools/db_compact.py --yes --store gdelt_exports

Run it when few people are listening: a table being rewritten makes its
readers wait (the app gives up on a read after 15 seconds and says so).
"""
from __future__ import annotations

import argparse
import os
import sys

#: A table with less dead space than this is left alone: rewriting it costs
#: a lock and returns nothing worth having.
MIN_DEAD_PCT = 10.0
MIN_MB = 1.0

_TABLES = (
    "SELECT schemaname, relname, pg_total_relation_size(relid),"
    " n_live_tup, n_dead_tup FROM pg_stat_user_tables"
    " ORDER BY pg_total_relation_size(relid)")


def plan(rows, store: str = "", everything: bool = False) -> list[dict]:
    """Which tables to rewrite, smallest first. `rows` is `_TABLES`' answer."""
    out = []
    for schema, table, size, live, dead in rows:
        if store and schema != store:
            continue
        live, dead, mb = int(live or 0), int(dead or 0), int(size or 0) / 1048576
        pct = 100.0 * dead / (live + dead) if live + dead else 0.0
        if not everything and (pct < MIN_DEAD_PCT or mb < MIN_MB):
            continue
        out.append({"schema": schema, "table": table, "mb": round(mb, 1),
                    "rows": live, "dead_rows": dead, "dead_pct": round(pct, 1)})
    return out


def _quoted(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--yes", action="store_true",
                        help="rewrite the tables (without it, only print the plan)")
    parser.add_argument("--store", default="",
                        help="only this store's schema, as /api/health names it")
    parser.add_argument("--all", action="store_true",
                        help="every table, not only those with dead space")
    args = parser.parse_args(argv)
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        print("Set DATABASE_URL first (the database's External URL).", file=sys.stderr)
        return 2
    import psycopg

    with psycopg.connect(url, autocommit=True) as pg:
        before = int(pg.execute(
            "SELECT pg_database_size(current_database())").fetchone()[0])
        todo = plan(pg.execute(_TABLES).fetchall(), args.store, args.all)
        print(f"database: {before / 1048576:.1f} MB")
        if not todo:
            print("nothing to compact: no table has enough dead space.")
            return 0
        for t in todo:
            print(f"  {t['schema']}.{t['table']}: {t['mb']} MB,"
                  f" {t['dead_pct']}% dead ({t['dead_rows']} of"
                  f" {t['rows'] + t['dead_rows']} rows)")
        if not args.yes:
            print("\nnothing changed. Add --yes to rewrite these, smallest first.")
            return 0
        for t in todo:
            name = f"{_quoted(t['schema'])}.{_quoted(t['table'])}"
            try:
                pg.execute(f"VACUUM (FULL, ANALYZE) {name}")
            except Exception as exc:  # noqa: BLE001 - say which, and stop
                print(f"stopped at {name}: {str(exc).strip()[:200]}", file=sys.stderr)
                print("the tables before it were compacted; nothing is lost.",
                      file=sys.stderr)
                break
            print(f"  compacted {name}")
        after = int(pg.execute(
            "SELECT pg_database_size(current_database())").fetchone()[0])
        print(f"database: {after / 1048576:.1f} MB"
              f" ({(before - after) / 1048576:.1f} MB handed back)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
