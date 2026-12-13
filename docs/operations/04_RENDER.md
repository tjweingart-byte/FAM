# 4. Render: the servers and the database

Open `https://dashboard.render.com`. You will see:

| Name | What it is | Follows branch | Updates when |
|---|---|---|---|
| **FAM** (this handbook writes `fam`) | **Production.** Real listeners. | `Main` | **Only when someone presses Manual Deploy** (PROBLEMS.md §762), or a setting is saved. A merge into `Main` alone changes nothing. |
| **fam-worker** | Production's background jobs (§795): Trending, the hourly tidy, the agents' rounds, local news and weather sweeps, audio clean-up, the waitlist's outbox. Serves no listener. | `Main` | By itself, about two minutes after `fam` starts on a new version: `fam` asks Render to deploy `fam-worker` at `fam`'s own commit (§844) |
| **fam-staging** | The test copy. Cannot spend money. | `staging` | Anything is merged into `staging`, or a setting is saved |
| **the database** (`fam-db` on 12.3, §763) | Production's data: accounts, episodes, messages, mixes… | - | - |

Click a service's name to open it. The **left-hand menu** has everything you
need: **Events**, **Logs**, **Environment**, **Shell**, **Settings**.

> **Before you change anything, look at the service name at the top of the
> page.** `FAM` is production. `fam-staging` is the test copy. They look
> exactly alike.

> **Good to know:** a file in the repository called `render.yaml` describes
> `fam` and `fam-staging`, but **editing it changes nothing on Render**. Both
> were set up by hand on the website. If a Claude session tells you a setting
> is changed "by editing render.yaml", it is mistaken here: change it on the
> Render website (Task 4). Afterwards, ask Claude to update `render.yaml` to
> match, so it stays an accurate record.
>
> **`fam-worker` is different.** It was made from a second file,
> `render-worker.yaml` (a Render "Blueprint"), which lists every setting the
> worker copies from `FAM`. Render re-reads that file when `Main` changes.
> **A setting added to `FAM` is not seen by the worker until it is added to
> `render-worker.yaml` too**, and a setting renamed or deleted on `FAM` that
> the file still names makes Render's sync fail (§795: it happened with
> `RETREIVER`). Ask a Claude session to update `render-worker.yaml` whenever
> you add, rename or delete a setting on `FAM`.

---

## Task 1. Watch a deploy

A "deploy" is Render putting a new version live. On `fam-staging` it
happens on its own after every merge into `staging`. On production (`FAM`)
it happens **only when someone presses Manual Deploy** → **Deploy latest
commit** ([02 → Step 5](02_GITHUB.md#step-5-merge-into-main-deploy-production-and-check-it)).
Both also deploy after a saved setting.

1. Click the service → **Events**.

   > **Check:** the newest line says `Deploy started for <code>`. After a
   > deploy of a merge, the code matches the 7-character one GitHub showed
   > when you merged.

2. Wait up to 15 minutes. Refresh.

   > **Check:** `Deploy live for <code>`. The new version is running.
   > Listeners are not interrupted: Render starts the new version before
   > stopping the old one.
   >
   > **If not:** `Deploy failed`: see [Task 2](#a-deploy-failed). Still in
   > progress after 30 minutes: click it to watch the log, and tell the owner.

3. Open the health page of the same service (`<production address>/api/health`
   for `fam`, `<staging address>/api/health` for `fam-staging`). Filter for
   `short` and look under `build` ([how](README.md#reading-the-health-page)).

   > **Check:** the same 7 characters as in step 1.

---

<a id="a-deploy-failed"></a>
## Task 2. A deploy failed

**Listeners are not affected.** The previous version keeps running.

1. **Events** → click the `Deploy failed` line. A log opens.
2. Scroll to the bottom and read the last 20 lines.

   > **If you see** `refusing to start` or a sentence about the database
   > being empty: **stop and call the owner.** This is a safety guard that
   > protects listeners' accounts. Do not try to get round it.

3. Otherwise, try once more: top right, **Manual Deploy** → **Clear build
   cache & deploy**. This is safe. If it fails again, the old version still
   keeps serving.

   > **Check:** `Deploy live` this time.

4. Still failing? Copy the last 50 lines of the log into a new Claude
   session: `This Render deploy fails with: <paste>. Find the cause and fix
   it. Explain what was wrong for someone who does not code.` Send its fix
   through staging as usual ([02](02_GITHUB.md)).

---

<a id="roll-back-to-the-last-good-version"></a>
## Task 3. Roll back to the last good version

Use this when a deploy went live and broke production. Write down **the
time things broke** first.

> **If what broke it was a setting you changed** (not a merge), do not roll
> back. Change the setting back (Task 4). That is the fix.

1. **FAM** → **Events**.
2. Find the most recent `Deploy live` line from **before** the time things
   broke. Beside it, click **Rollback** (it may be under a **⋯** menu), then
   confirm.

   > **Check:** a new line `Rollback started`, then `Deploy live` for that
   > older code within 5 minutes.

3. Open `<production address>/api/health`, filter `short`, look under `build`.

   > **Check:** it now shows the **older** code.

4. Play an episode in the app.

   > **Check:** the app works again.
   >
   > **If not:** the deploy you rolled back to was not the cause. Do not roll
   > back further on a guess. Go to [10 → The site is down](10_RUNBOOKS.md#the-site-is-down).

5. **Now revert the change on GitHub**:
   [02 → Undoing a change](02_GITHUB.md#undoing-a-change-revert).
   **This is not optional.** A rollback only lasts until the next Manual
   Deploy, which would put the broken code straight back.
6. **Check Auto-Deploy is still Off.** **FAM** → **Settings** → find
   **Auto-Deploy**.

   > **Check:** it is **Off** (or **No**). Production deploys only by hand
   > (§762). If it is on, tell the owner; do not change it yourself.

7. **`fam-worker`.** A rollback starts `fam` on an older version, and `fam`
   then moves `fam-worker` to that version by itself, about two minutes
   later (§844). Check
   [fam-worker](#fam-worker-the-background-jobs) after 20 minutes.

**A rollback does not undo database changes.** If the bad version changed
a table, tell the owner. Do not try to fix data by hand.

---

## Task 4. Change a setting (environment variable)

Every key and setting is on the service's **Environment** page. Saving one
restarts the service: a deploy of up to 15 minutes. Production has no downtime; staging is unavailable for a minute or so.

**Production's settings live on `FAM`.** `fam-worker` copies its settings
from `FAM` (see the note at the top of this page); never edit them on
`fam-worker` itself.

1. Click the service → **Environment**.

   > **Check:** the name at the top of the page is the service you mean
   > (`FAM` = production).

2. Click **Edit**.
3. To change one, edit its value (click the eye icon to see a hidden value).
   To add one, click **Add Environment Variable** and type the **Key** (the
   name exactly as written in this handbook, capitals included) and the
   **Value**.
4. Click **Save, rebuild, and deploy** (or **Save and deploy**). **Not**
   **Save only**, which stores the change without applying it.

   > **Check:** **Events** shows a new deploy, then `Deploy live` within 15
   > minutes.

5. Check the result in the place given in the table below.
6. Write down what you changed, from what, to what, and when. Send it to
   the owner.

**Rules:**
- **On production, change one setting at a time** and check it before the
  next.
- **Never copy a value from `FAM` to `fam-staging`.** Staging must have no
  real keys.
- **Adding, renaming or deleting a setting on `FAM`?** `render-worker.yaml`
  must change with it (the note at the top of this page).
- **Never put a key anywhere but here.**

Settings you may meet:

| Setting | What it does | How to check after |
|---|---|---|
| `FAM_ADMIN_ACCOUNTS` | Who can open `/admin` (emails, comma-separated, no spaces) | Sign in at `/admin` ([01 Part B step 5](01_ACCESS.md#part-b-the-operator-checks-each-login-works-once)) |
| `FAM_ADMIN_TOKEN` | A password that scripts use to act as an admin. Never paste it anywhere. | - |
| `AUDIO_LINKS` | `0` = replays stream through Render instead of Cloudflare. An emergency switch ([06](06_CLOUDFLARE.md#emergency-switches)). | Replay something |
| `ARCHIVE`, `ARCHIVE_RECALL` | `0` = the MongoDB archive off. An emergency switch ([07](07_MONGODB.md#emergency-switches)). | health: `archive → enabled` |
| `MATCHUP_STORE` | `0` = the game pages' figures are kept in memory only, not in Atlas ([07](07_MONGODB.md#the-game-pages-figures)) | health: `matchup → store` |
| `WORKER_DEPLOY_HOOK` | `fam-worker`'s deploy address, which lets `FAM` move the worker to its own version (§844). A secret: never paste it anywhere else. | health: `worker_role → follow` |
| `FAM_ROLE` | `web` on `FAM`, `worker` on `fam-worker`. **Never change it.** With `web` and no worker running, the background jobs run nowhere. | health: `worker_role → role` |
| Agent switches (table below) | Turn an agent on (`1`) or off (`0`) | health: `agents` |
| `WAITLIST`, `ENFORCE_QUOTAS`, anything ending `_MODEL` or `_PLAN` | **Owner only.** | - |

**The agents and their switches.** The health page and `/admin` show an
agent by its **role**; this handbook usually uses its **name**:

| Name | Role (on the health page) | Switch setting |
|---|---|---|
| Netenyahu | `overlord` | `AGENTS` (turns all of them off when `0`) |
| C3P0 | `contextualizer` | `CONTEXTUALIZER` |
| Nando | `categorizer` | `CATEGORIZER` |
| Sonic | `retriever` | `RETRIEVER` |
| Shakespeare | `editor` | `EDITOR_AGENT` |
| Mclovin | `supervisor` | `SUPERVISOR` |
| Consuela | `housekeeper` | `HOUSEKEEPER` (and two report-only switches, `1` = report only: `HOUSEKEEPER_DRY_RUN` for filing facts, `HOUSEKEEPER_DEDUPE_DRY_RUN` for merging duplicates) |
| Keith Wong | `it` | `IT_AGENT` |
| Egan | `outreach` | `OUTREACH_AGENT` |
| Hermione | `pronunciation` | `PRONUNCIATION_AGENT` |

The switches are set on `FAM`; `fam-worker` reads them from there. A held
agent (it failed three times in a row) is released by the owner from
`/admin` → **Agents** (§810), not by a switch.

Switching an agent on or off is the owner's decision
([01](01_ACCESS.md#owner-only-decisions)), unless the owner has told you
in writing.

---

<a id="using-the-shell"></a>
## Task 5. Use the Shell

The Shell is a text box on the Render website that runs commands *inside*
the production server. FAM's diagnostic tools are run from here. It is the
only place in this handbook where you type a command.

1. **FAM** → **Shell**. (Not `fam-worker`: the commands below are run on
   `FAM`.)

   > **Check:** a black box appears. After a few seconds it shows a line
   > ending in `$` or `#`. That means it is ready for a command.
   >
   > **If not:** if there is no **Shell** item in the menu, your Render role
   > does not allow it. Tell the owner.

2. Copy one command from the table below, paste it into the box, and press
   Enter. Wait until the line ending in `$` or `#` comes back.

These commands only **read** (as written here, flags included):

| Command | Tells you | Healthy answer |
|---|---|---|
| `python tools/voice_doctor.py` | Whether FAM can find and reach the voice. Free and quick. | Steps 1-5 each say `ok`, and it ends `Not asking it to speak.` |
| `python tools/voice_doctor.py --speak` | The same, then makes real audio on the GPU (costs a few cents). If the always-on card is busy it can start another one, so it can take 90 seconds. | Step 6 says `ok … bytes, … s of audio at 24000 Hz` |
| `python tools/storage_doctor.py` | Whether the next deploy could wipe anything | The line `ephemeral  0` |
| `python tools/stories_report.py --dry` | Whether the news sources are answering. **Always add `--dry`**: without it, the tool writes to the live story pool. | Under **Sources**, each line starts `ok`, `off` (not set up), `wait` (not due yet) or `--` (answered, found nothing). `FAIL` or `SLOW` names a failing source. |
| `python tools/usage_report.py --days 7 --flagged` | What listeners cost over 7 days, and who is spending most | **Most expensive listeners** lists the week's top spenders. **Worth a look** covers only **the last hour**: `nobody crossed a threshold in the last hour` is the healthy answer. |

**Rules for the Shell:**
- **This is production.** A command that writes changes real data.
- **Only run commands from this handbook,** or ones a Claude session gave you
  with a clear reason. Paste the answer back into the session if you need it
  explained.
- **Never run `env`, `printenv`, or anything with `.env` in it.** They print
  every key on screen.
- **Anything with `--yes`, `--all`, `--replace`, `DROP` or `DELETE` waits
  for the owner.**
- **Never edit files** here. Edits vanish at the next deploy.

---

## Task 6. Read the logs

1. **FAM** → **Logs**. New lines appear at the bottom as they happen. Times
   are UTC. Messages from the background jobs (Trending, the agents, the
   tidy) are in **fam-worker** → **Logs** instead.
2. Use the search box at the top to filter.

| Search for | Shows |
|---|---|
| `Traceback` or `ERROR` | Failures |
| `episode timing` | How long each step of each episode took |
| `voice` | Messages about the voice |
| `held` | An agent stopped by its rule-book check ([09](09_AGENT_RULE_SIGNOFF.md)) |

Logs never show keys: FAM hides them. If you ever see one, treat it as
leaked ([10](10_RUNBOOKS.md#a-key-has-leaked)).

The important errors are also on `/admin` → menu → **Pipeline errors**,
which is easier to read.

---

## The database

All of production's data is in a Render Postgres database, `fam-db`, with
1 GB of memory and 5 GB of disk as the owner set it on 12.3 (PROBLEMS.md
§763). **TODO(owner):** confirm the name and plan. The game pages' figures
and the history archive are in MongoDB Atlas instead ([07](07_MONGODB.md)).

### Check it is healthy (daily)

1. Open `<production address>/api/health`. Filter for `reachable`, and look
   under `database` (not `databases`, and not `tts`).

   > **Check:** `true`. Under the same `database`, `backend` is `postgres`.

2. Filter for `ephemeral` (under `storage`).

   > **Check:** `[]` (empty). Anything listed would be wiped by the next
   > deploy. **Tell the owner immediately.**

3. Render → click the database (the name above) → **Info**. Look at storage
   used against the plan's size.

   > **Check:** below 80%. Above that, tell the owner (a bigger plan is
   > their decision).

4. Health page → filter for `advice` (under `database → fit`).

   > **Check:** it says `fits`. If it starts `compact` (a fifth or more of
   > what is stored is deleted rows waiting to be reclaimed) or says the
   > live data is near the plan's memory (past 80% of `DATABASE_MEMORY_MB`,
   > 1024 MB): tell the owner. (`app.py`, `FIT_DEAD_SHARE` and
   > `FIT_FULL_SHARE`, §764.)

<a id="take-a-database-backup"></a>
### Take a database backup

Do this **before merging a batch that changes a database table**
([02 → Step 4](02_GITHUB.md#step-4-open-a-pull-request-from-staging-into-main)).

**TODO(owner):** write the exact steps here: where on the database's page
(**Recovery** or **Backups**), the button for a manual export, what the plan
keeps automatically, and how many days back it can restore. **Until this is
filled in, do not merge any batch that changes a table.**

> **Check:** a new export appears in the list with today's date and time.

**Restoring a backup is always the owner's job.** A restore wipes everything
written since the backup.

### Do not

- Write to the database by hand.
- Change the number of copies a service runs (**Settings** →
  **Instances** / **Scaling**). `FAM` and `fam-worker` must each stay at
  **1**, or scheduled jobs would run twice (§764).

---

## Maintenance mode

**FAM** → **Settings** → **Maintenance Mode** shows listeners a "down for
maintenance" page. Only the owner uses it, for planned database work.

---

<a id="fam-worker-the-background-jobs"></a>
## fam-worker: the background jobs

`fam-worker` runs the jobs listed in `worker_role.WORKER_LOOPS` (§795) on a
processor of its own, so a heavy job never slows the app. It writes a
heartbeat every minute, which production's health page reads.

**It follows production by itself** (§844). About two minutes after `FAM`
starts on a new version, `FAM` checks the worker's heartbeat; if the worker
runs another version, `FAM` asks Render to deploy `fam-worker` at `FAM`'s
exact commit, using the `WORKER_DEPLOY_HOOK` setting. It asks once per
version and never retries by itself. You never deploy `fam-worker` by hand
in the normal course.

### Check it (daily)

Production health page, filter `worker_role`:

| Path | Healthy |
|---|---|
| `worker_role → role` | `web` |
| `worker_role → worker → alive` | `true` (a heartbeat in the last 5 minutes) |
| `worker_role → worker → in_step` | `true` |
| `worker_role → worker → stopped_loops` | `{}` (empty) |

> **If `alive` is `false`:** the background jobs are not running. `why`
> beside it says what the server saw. Render → **fam-worker** → **Events**
> and **Logs**: a failed deploy goes to [Task 2](#a-deploy-failed) as for
> production. Listeners can still play episodes, but Trending, the tidy and
> the agents' rounds stop until it is back. Tell the owner the same day.
>
> **If `in_step` stays `false` 30 minutes after a production deploy:** read
> `worker_role → follow`, which says what happened when `FAM` asked. Then
> Render → **fam-worker** → **Manual Deploy** → **Deploy a specific
> commit**, and give it the 7 characters from `build → short` on
> production's health page. **Never** **Deploy latest commit** here: `Main`
> may hold merges production has not deployed. Tell the owner.
>
> (Known, §844: on 12.10 a second, unexplained heartbeat on an older version
> kept `in_step` `false` after a correct worker deploy. If `fam-worker`'s
> **Events** show it live at production's commit, that is this, and it is
> harmless; tell the owner once.)
>
> **If `stopped_loops` names a job:** that job stopped with an error. Copy
> it into a Claude session with the "Find out what is wrong in production"
> prompt ([03](03_CLAUDE.md#prompts-to-copy)).
