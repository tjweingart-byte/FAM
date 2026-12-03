# The stores in Postgres (option B)

PROBLEMS.md §243. Every store opens through `db.connect(path)`. With no
`DATABASE_URL` that is exactly `sqlite3.connect(path)`, as it always was;
with one, each store is a schema in Postgres, and its SQLite is translated
as it runs (`db.translate`). Nothing about a store's code changes between
the two.

Why: a Render service with a disk runs as one instance, and every store was a
SQLite file on that disk. Postgres is what lets FAM run on more than one
machine, and it brings back zero-downtime deploys (a disk forces a brief
outage on each one).

## What is where

| | SQLite (no `DATABASE_URL`) | Postgres (`DATABASE_URL` set) |
|---|---|---|
| A store | `/data/<name>.db` | schema `<name>_<8 hex of the directory>` |
| Connections | one per store per thread | one pool per process, shared by every store (`DATABASE_MAX_CONNECTIONS`, 20) |
| Writes | one writer per file | one writer per store, by an advisory lock held to commit |
| Kept audio | with a bucket, none - the row names the object in R2 (§293); with none, a column in `scripts.db` under 512 MB (`AUDIO_CACHE_MAX_MB`) | with a bucket, none (§293); the object is in R2 either way |
| `/api/health` → `database` | `{"backend": "sqlite", "size_mb": ..., "largest": [...]}` (§252) | `{"backend": "postgres", "private": true, "size_mb": ..., "largest": [...], ...}`, measured by Postgres at most every five minutes |
| `/api/health` → `storage` | measured per file (`st_dev`) | `persistence: "database"` for every store |

The schema is named from the path the server opens (`data_path`), so the
Dockerfile's `/data/messages.db` is always `messages_<hash of "/data">`.

## Staging (zero spend)

Staging may reach its own database and nothing else - the owner's amendment
to `zero-spend-staging`. `db.connect` refuses a `DATABASE_URL` whose host is
not a private or loopback address, and the network guard allows exactly that
host and port. So staging's `DATABASE_URL` must be its own database's
**internal** URL, wired by the blueprint (`fromDatabase`), never typed.

To turn it on for staging, in `render.yaml`:

```yaml
databases:
  - name: fam-staging-db
    plan: basic-256mb        # or basic-1gb; staging only needs to work
    postgresMajorVersion: "16"

# and on the fam-staging service:
      - key: DATABASE_URL
        fromDatabase:
          name: fam-staging-db
          property: connectionString
```

Staging's disk has its own test accounts, so the server refuses to start on
an empty staging database (§254, below). Either copy them first, from
`fam-staging`'s Shell, exactly as production does (steps 3-4), or set
`DATABASE_ALLOW_EMPTY=1` on `fam-staging` to start it clean on purpose.

Then check `/api/health` → `database.backend` is `postgres` and
`environment.database_allowed` is `true`, and run the load test (`LOAD_TESTING.md`).

## Connections

Each FAM process keeps at most `DATABASE_MAX_CONNECTIONS` (20) open, and
closes idle ones beyond 8. An idle connection is also closed after
`DATABASE_IDLE_SECONDS` (300), since each is a Postgres
process holding memory whether or not it is busy (§574). Background work -
editions, sweeps, Keith's rounds, anything not answering a request - holds at
most `DATABASE_BACKGROUND_CONNECTIONS` (4) at once, so it never fills the pool a
listener's request draws from. Connections are named `fam` on the server;
`/api/health` -> `database.pool` and Keith's Render monitor show who holds
what. The database can also close idle sessions itself
(`idle_session_timeout`, below). Keep `instances x DATABASE_MAX_CONNECTIONS` (plus a
few for the shell and the copy tool) under the plan's limit: Render's plans
allow from about 100 connections upward - check the plan page before
raising either number.

A statement is cancelled by the database when it runs too long (§760):
`DATABASE_STATEMENT_SECONDS` (15) for a request somebody sent,
`DATABASE_BACKGROUND_STATEMENT_SECONDS` (300) for everything else; 0 is no
limit. The store that asked logs "could not read" and answers as it does for
any failed read. Both are in `/api/health` -> `database.pool`.

### The database's own safety net (§574)

Postgres can close a session that has sat idle too long, whatever the client
does. Set it once, from `fam-db`'s PSQL command (Render -> fam-db -> Connect):

```sql
ALTER ROLE CURRENT_USER SET idle_session_timeout = '15min';
```

It applies to new connections from then on (FAM's are replaced within
minutes). Keep it **longer** than `DATABASE_IDLE_SECONDS` (5 min), so FAM
hangs up first and the server only catches what leaked. Check it with
`SHOW idle_session_timeout;` from a fresh connection; undo it with
`ALTER ROLE CURRENT_USER RESET idle_session_timeout;`. See who holds what:

```sql
SELECT application_name, state, count(*) FROM pg_stat_activity
WHERE datname = current_database() GROUP BY 1, 2 ORDER BY 3 DESC;
```

## Production: the switch-over

Do this in a quiet hour. It takes a maintenance window of roughly ten to
thirty minutes, depending on the size of `/data`.

1. **Create the database** (Render dashboard or the blueprint, *without*
   wiring `DATABASE_URL` to `fam` yet): Postgres 16, **the same region as
   `fam`**. Basic-1gb ($19) is enough today; Pro-4gb ($55/mo plus $0.30/GB)
   is what the cost analysis recommends for ~100k listeners. Copy its
   **Internal Database URL** (Connect menu); it is used twice below.
2. **Stop listeners writing**: turn on **Maintenance Mode** for `fam`
   (service Settings). Visitors get a maintenance page, but the instance
   keeps running, so its shell and its disk stay reachable. (Suspending the
   service would also stop writes, but a suspended service has no shell.)
   Background jobs - editions, the GDELT copy, prefetch - may still write a
   little; everything they hold is rebuilt from outside, so a few minutes'
   gap there costs nothing.
3. **Dry run**, in `fam`'s Render **Shell** - reads `/data` only and says
   what it would copy:

       python tools/sqlite_to_postgres.py --from /data --database-url "<internal URL>"

4. **Copy** - one transaction per store, counts checked table by table,
   self-numbering ids moved past their maximum:

       python tools/sqlite_to_postgres.py --from /data --database-url "<internal URL>" --yes

   It stops and names the store on any mismatch; nothing has changed for
   listeners at that point, so turn Maintenance Mode off and look. If an
   earlier attempt - or the server itself, pointed at the database too soon -
   left rows there, it refuses those tables; add `--replace` to empty them
   first. **The last line must start with `copied`** before step 5.
5. **Wire it**: set `DATABASE_URL` on `fam` to the internal URL (the
   dashboard, or `fromDatabase` in `render.yaml`). Saving it redeploys.
   **If step 4 did not happen, the deploy fails** (§254): the server finds
   accounts on the disk and none in Postgres, refuses to start, and says so
   in the deploy log - it never serves an app whose accounts seem gone.
6. **Turn Maintenance Mode off, then check** (the maintenance page hides the
   app from you too): `/api/health` →
   `database.backend: postgres`, `database.reachable: true`, `storage.note`
   says every store is in Postgres; sign in, open myFAM, play a kept
   episode, send a message, check the admin dashboard's counts against the
   copy's totals.

**Going back**: unset `DATABASE_URL` and redeploy. The SQLite files on the
disk are exactly as they were at step 2; anything written to Postgres after
step 5 is not in them.

Keep the disk until the switch has run for a while. After that, removing it
is what allows a second instance - but read the next section first.

## Not yet done

* **More than one instance.** Postgres removes the disk's one-instance
  limit, but eight pieces of state still live in each process's memory: the
  story pool and its clocks, the sports sweep's cards and clocks, prefetch's ledgers,
  the spend limiter, live captions and search progress, the typing
  indicator, the DailyFAM in-flight guard, and the background jobs, which
  would run once per process. Until they are shared (step A in the cost
  analysis), run **one** instance, on Postgres or not.
* **The admin question box** is off on Postgres: SQLite's authorizer is what
  keeps a question read-only and hides password hashes and tokens, and
  Postgres has no such hook. The dashboard and the schema work. The fix is a
  read-only role with column grants.
* **Per-request queries.** A Postgres query costs ~0.3-1 ms over the network
  against ~0.05 ms for a local file. myFAM still asks one query per candidate
  tile; batch those before production carries real traffic, and run the load
  test against staging on Postgres first.

## Keeping it small (§761)

- `/api/health` -> `database.tables` lists the fifteen biggest tables with
  their megabytes, rows and dead rows; `database.tidy` says when the hourly
  expiry last ran and what each store gave up.
- GDELT's copy is not here: it is a file on the web machine
  (`GDELT_EXPORT_LOCAL=1`). The first boot after that change drops the old
  schema.
- Deleting rows does not shrink a table on disk. To hand the space back:

      DATABASE_URL='<External URL>' python tools/db_compact.py         # the plan
      DATABASE_URL='<External URL>' python tools/db_compact.py --yes   # do it

  It rewrites one table at a time, smallest first, and each needs free disk
  as large as itself while it is rewritten. Run it when few are listening.
