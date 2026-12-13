# The history archive on MongoDB Atlas — setting it up

*As of 2026-12-13 (PROBLEMS.md §1-§888). Production is on Atlas
(`ARCHIVE_BACKEND=atlas`), with Sonic's read-only user set (audited 12.10,
§844). Atlas also keeps the matchup pages' figures (§876, below).*

PROBLEMS.md §308. The code is `history_archive.py`; the agent that will fill
it is described in `docs/FAM_AGENTS.md` (Consuela, the housekeeper).

## What it does today

- **After every episode is written and cached**, its articles go into the
  archive's `intake` collection: URL, title, outlet, grade, publish date and
  the passages the search returned. The episode's list of article links goes
  into `episode_sources`, for a sources view on the episode screen later.
  Private searches and attached documents are never archived.
- **Beside every search**, the archive's `facts` are searched by meaning
  (Atlas Vector Search). Anything relevant that was published before the
  search's recency window is added to the writer's packet as dated **earlier
  reporting**, never as a current state. The search never waits for this for
  more than half a second.
- **`facts` is filled by Consuela, the housekeeper agent** (§399-§402), only
  while `HOUSEKEEPER=1` (code default 0) and, beyond a dry run, once
  `HOUSEKEEPER_DRY_RUN=0` (code default 1): she digests `intake` into key
  sentences and figures chosen by number, dedupes them and folds plain
  sentences into one link per article after 90 days. Until she writes, the
  recall finds nothing and the intake keeps every article (at most
  `ARCHIVE_INTAKE_MAX` = 500,000), so nothing is lost. The live providers'
  data each cached episode used is written in code
  (`history_archive.after_episode`, §313) whatever she does.
- **Filed by node** (§396): facts, intake records and live readings carry
  Nando's node id when he filed the episode. `live_series` holds every
  reading of a live score or price, one per subject, metric and moment,
  written by the sports and markets sweeps only while Consuela may run and
  only from approved providers (BALLDONTLIE, Tiingo; §396-§397). `python tools/archive_setup.py`
  creates their indexes and, on an archive set up before §396, updates the
  vector index to filter by `node_id` (Atlas rebuilds it; the search keeps
  working meanwhile).

Without Atlas, the same thing runs on a local file (`archive.db`,
`ARCHIVE_DB`). Production is on Atlas. Staging always uses its own file and
never reaches Atlas (`spend_guard` forces `ARCHIVE_BACKEND=sqlite`).

## The matchup pages' figures (§876)

The second thing kept on Atlas, beside the archive: collection `matchup` in
the archive's database (`ARCHIVE_DB_NAME`), written through the same
`MONGODB_URI` (`matchup_store.py`). One document per figure - a team's
season figures, a game's teams, baseball's starters, a team's NFL defence, a
league's standings - each with `expires`; the store creates its own TTL index
on `expires` and an index on `(kind, pair)` the first time it connects, so
`tools/archive_setup.py` needs no step for it. Figures live 36 hours
(`matchup.MAX_AGE`), the NFL's season sums 200 days. Written behind memory in
batches, read back at boot and for a page memory does not hold; never asked
by a page of the provider. On only where the archive is on Atlas and
`MATCHUP_STORE=1` (the default; staging forces 0). `/api/health` →
`matchup.store` says backend, written, restored and errors.

## What you do, once

### 1. Create the cluster

1. Sign in at <https://cloud.mongodb.com> and create a project (e.g. `FAM`).
2. **Create a cluster:** choose **Flex**, provider **AWS**, region
   **Oregon (us-west-2)**. That is beside Render's default region, which keeps
   each lookup to a few milliseconds of network. Name it e.g. `fam-archive`.
3. Move to **M10** (dedicated) at about 1,000 monthly listeners, or when
   Atlas reports the cluster near its limits (PROBLEMS.md §307 has the
   projections). The move is a button in Atlas; nothing in FAM changes.

### 2. Make a database user

**Security → Database Access → Add New Database User**: password
authentication, a generated password, the built-in role **Read and write to
any database** (or a custom role limited to the `fam` database). Keep the
password for step 4.

### 3. Let Render reach it

**Security → Network Access → Add IP Address.** Render's outbound addresses
for the `fam` service are under **Settings → Outbound IP addresses** in the
Render dashboard (paid services only). Add each one.

`0.0.0.0/0` (anywhere) also works, but only the password then protects the
database. Use it only if Render's plan has no fixed addresses, and with a
long generated password.

### 4. Copy the connection string

**Database → Connect → Drivers → Python.** It looks like:

    mongodb+srv://<user>:<password>@fam-archive.xxxxx.mongodb.net/?retryWrites=true&w=majority&appName=fam-archive

Put the password in. This string is the credential: it never goes into a
file in the repository.

### 5. Create the index and prove it works (from your computer)

```bash
pip install -r requirements-archive.txt
MONGODB_URI='mongodb+srv://...' python tools/archive_setup.py
```

Better: put `MONGODB_URI` in `~/.fam/env` or your secrets manager
(`FAM_SECRETS`, see CREDENTIALS.md) instead of typing it in the shell.

The tool connects and times the round trip, then creates the indexes,
including the vector index `facts_vector`; it waits up to ten minutes for
that index to build the first time. Then it writes a probe fact, finds it
again through the same vector search the app uses, and deletes it. It ends
with **Everything answered** and exits 0 only if every step worked. If your
computer's address isn't in Network Access, add it for this step.

### 6. Turn it on in Render

On the **fam** service's **Environment** page:

| Key | Value |
|---|---|
| `MONGODB_URI` | the string from step 4 |
| `ARCHIVE_BACKEND` | `atlas` |

Save, and let it redeploy. Then open `https://<your app>/api/health` and
look at `archive`. It should say `"enabled": true, "backend": "atlas"`.
After a few episodes, `intake_articles` and `episodes_linked` should be
climbing, with `errors` at 0.

If `enabled` is false, `reason` says why, in one sentence: a setting is
missing or wrong, most often `MONGODB_URI`. `enabled` checks the settings and
sends nothing, so an address Atlas refused (step 3) or a wrong password shows
differently: `enabled` stays true while `errors` climbs, `last_error` names
the failure, and `backing_off` is true.

### 7. A second, read-only user for Sonic (§403)

Sonic, the retriever agent, reads the archive and must never be able to
write it, so he connects as his own user rather than the one above.

1. **Security → Database Access → Add New Database User**: password
   authentication, a generated password, and under **Database User
   Privileges → Specific Privileges** the built-in role **`read`** on the
   database **`fam`** (the `ARCHIVE_DB_NAME`) - nothing else.
2. Copy its connection string as in step 4, with this user's password.
3. On the **fam** service's **Environment** page add `MONGODB_READ_URI`
   with that string (or put it in `FAM_SECRETS`). Never reuse the
   `MONGODB_URI` value here.

`/api/health` → `archive` → `retriever` → `connection` then says
`atlas read-only user`. Without it Sonic does not run on Atlas and the
recall is the one described above, whatever `RETRIEVER` says.

## Settings

All of them are in `.env.example`, with the defaults that `config.py` uses:
`ARCHIVE` (1), `ARCHIVE_BACKEND` (`sqlite`), `ARCHIVE_DB_NAME` (`fam`),
`ARCHIVE_TIMEOUT_SECONDS` (2), `ARCHIVE_RECALL` (1), `ARCHIVE_GRACE_SECONDS`
(0.5), `ARCHIVE_RECALL_LIMIT` (6), `ARCHIVE_MIN_SIMILARITY` (0.45),
`ARCHIVE_INTAKE_MAX` (500,000) and `MATCHUP_STORE` (1); `MONGODB_URI` and
`MONGODB_READ_URI` are credentials, never in a file.

## What it costs

- Flex is $8–30 a month; M10 is from $60 a month (MongoDB's pages, read
  2026-11-06, §484), not re-checked 2026-12-13; check MongoDB's pricing page.
  Keith's usage monitor reads the cluster's own size and status hourly
  through Atlas's Admin API (§483).
- FAM sends a handful of small writes per episode and one vector search per
  search, and the matchup store writes a game when it is new or changes and
  otherwise at most hourly (§876): an estimate of traffic far inside either
  tier's limits, not measured.
- Atlas bills for the cluster, not per request.

## If something goes wrong

- Every failure is counted on `/api/health` > `archive` (`errors`,
  `last_error`) and listed on `/admin`'s errors.
- After a failure the archive backs off for a minute
  (`history_archive.FAILURE_BACKOFF_SECONDS` = 60).
- An unreachable Atlas costs an episode nothing: the episode is written
  exactly as it would be without the archive.
- `ARCHIVE=0` turns the archive off entirely. `ARCHIVE_RECALL=0` keeps the
  writing but stops adding history to packets.
