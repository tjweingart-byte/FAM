# 7. MongoDB Atlas: the history archive, and the game pages' figures

After every episode, FAM files the news articles it used in an archive on
**MongoDB Atlas**. When someone searches, FAM looks in the archive for
earlier reporting on the subject and gives it to the writer, clearly dated.
Since 12.11 the same database also keeps the figures behind the game pages
(records, leaders, team stats), so a deploy no longer empties them
([below](#the-game-pages-figures), §876).

**If the archive breaks, episodes still work.** FAM waits for it at most
half a second beyond the rest of the research (`ARCHIVE_GRACE_SECONDS`, 0.5),
then carries on without it. So an archive problem is never an emergency. It
just makes episodes slightly less informed.

| | |
|---|---|
| Where | `https://cloud.mongodb.com` → project **FAM** → the cluster (the database server) |
| The cluster | `fam-archive`, on the **Flex** tier (§484, 11.6) |
| Two logins ("database users") | One that can **read and write**, stored on Render as `MONGODB_URI` (the archive and the game pages' figures). One that can **only read**, user `sonic`, used by the retriever agent Sonic, stored as `MONGODB_READ_URI` (added on `FAM` on 12.10, §844). |
| Which services use it | `FAM`, and `fam-worker` (which reads `MONGODB_URI` from `FAM`) |
| Staging | Never uses Atlas (`spend_guard.py` removes both settings and turns the game-page store off) |

Production was on Atlas, with no errors, on 12.10 (`archive → backend`
`atlas`, §844). **TODO(owner):** confirm the cluster's name and tier
above are still right.

---

## Task 1. Check it is working

1. Open `<production address>/api/health` in Firefox. In **Filter JSON**
   type `archive`. Choose the section named `archive` that contains
   `enabled` ([how](README.md#reading-the-health-page)).

   > **Check:**
   > - `enabled` is `true` and `backend` is `atlas` (this means it is **set
   >   up**: the settings are there);
   > - `errors` is `0` or low, and `last_error` is empty (this means it is
   >   **working**; counts restart at every deploy);
   > - `intake_articles` goes up during the day as episodes are made.
   >
   > **If `enabled` is `false`:** a setting is missing or wrong. The `reason`
   > beside it says which, in one sentence (for example `MONGODB_URI is not
   > set`). Tell the owner.
   >
   > **If `enabled` is `true` but `errors` keeps rising:** read `last_error`.
   > If it mentions a refused connection, a timeout, or an IP address, Atlas
   > is refusing Render: go to [Task 2](#task-2-atlas-refuses-the-connection).
   > If it mentions authentication or a password, the password is wrong: tell
   > the owner, or see [Task 3](#task-3-change-a-database-password).

---

## Task 2. Atlas refuses the connection

Atlas only accepts connections from a list of approved internet addresses
(IP addresses). If Render's address changes, it must be added.

1. Render → **FAM** → **Settings** (or **Connect**) → find **Outbound IP
   Addresses**. Copy each line exactly as shown, including any `/32` at the
   end. Do the same on **fam-worker**: it writes to Atlas too.
2. Atlas → **Security** (left menu) → **Network Access**.
3. Compare the lists. For each Render address that is missing: **Add IP
   Address** → paste it → **Confirm**.

   > **Check:** the new address shows **Active** within a minute or two.
   >
   > **If not:** you cannot see Network Access, or the button is grey: your
   > Atlas role does not allow it. Tell the owner.

4. Wait two minutes. Then health page → `archive`.

   > **Check:** `errors` has stopped rising, and `last_error` is empty or
   > older than your change. (`backing_off` is `false` again.)
   >
   > **If not:** `last_error` now says something else. Paste it into a
   > Claude session with the "Find out what is wrong in production" prompt
   > ([03](03_CLAUDE.md#prompts-to-copy)), or send it to the owner.

**Never add `0.0.0.0/0`** ("allow access from anywhere") without the owner.

---

## Task 3. Change a database password

Only if a password leaked, or the owner asks. Do this with nobody watching
your screen.

1. Atlas → **Security** → **Database Access**. Find the user (the
   read/write one, or the read-only one) → **Edit** → **Edit Password** →
   **Autogenerate Secure Password** → **Copy**. Do not click **Update
   User** yet.
2. In another tab: Render → **FAM** → **Environment** → **Edit**. Click the
   eye icon on `MONGODB_URI` (for the read/write user) or `MONGODB_READ_URI`
   (for the read-only one). The value looks like
   `mongodb+srv://username:OLDPASSWORD@cluster.xxxxx.mongodb.net/?…`
3. Replace **only the old password**: the text between the `:` after the
   username and the `@`. Paste the new password there. Leave everything else
   exactly as it was.
4. Back in Atlas: click **Update User**.
5. In Render, click **Save, rebuild, and deploy**.

   Between step 4 and the deploy finishing, the archive's connections fail
   and `errors` rises. That is expected: episodes still work.

6. After `Deploy live`, health page → `archive`.

   > **Check:** for the read/write user: `archive → errors` stops rising, and
   > `archive → last_error` is empty or older than your change. For the
   > read-only user: under `archive → retriever`, `last_error` is empty.
   > (`connection` there saying `atlas read-only user` only proves the
   > setting exists, not that the password works.)
   >
   > **If not:** the password may have been pasted with a character missing.
   > Repeat steps 1-5.

**Never put the same connection text in both `MONGODB_URI` and
`MONGODB_READ_URI`.**

---

<a id="the-game-pages-figures"></a>
## The game pages' figures (§876)

A game card opens a page with the teams' records, the betting line, the
leaders and team stats. FAM keeps those figures in memory and, behind
memory, in a collection called `matchup` in the same Atlas database, so a
deploy does not empty them. Each figure is deleted by Atlas itself after 36
hours (`matchup.MAX_AGE`), the NFL's season sums after 200 days.

**Check it** (production health page, filter `store`, under `matchup`):

> **Check:** `backend` is `atlas`, `errors` is `0` or low, and `written`
> rises during the day. After a deploy, `restored` is above `0`.
>
> **If `backend` is `off`:** `detail` says why in one sentence. Tell the
> owner.
>
> **If `errors` keeps rising:** read `last_error` beside it. A refused connection
> or a timeout is [Task 2](#task-2-atlas-refuses-the-connection); a password
> is [Task 3](#task-3-change-a-database-password). Meanwhile the game pages
> still work from memory: listeners notice only after the next deploy,
> when pages are briefly empty until the next sports sweep.

**Its switch:** `MATCHUP_STORE` = `0` on **FAM** keeps the figures in
memory only (as before 12.11). Use it only if the store itself is causing
errors, and tell the owner.

---

## Emergency switches

You may use these without asking. Tell the owner afterwards. Set them on
Render **FAM** → **Environment** ([how](04_RENDER.md#task-4-change-a-setting-environment-variable)).

| Set | Result |
|---|---|
| `ARCHIVE_RECALL` = `0` | Articles are still filed, but no earlier reporting is added to episodes |
| `ARCHIVE` = `0` | The archive is off completely |

When the problem is fixed, delete the setting again.

---

## Scaling

The cluster is on the small **Flex** tier: $8-30 a month by operations a
second, at most 5 GB of data and 500 connections (MongoDB's own pages, read
2026-11-06, §484; not re-checked 2026-12-13). At about 1,000 monthly
listeners (an estimate, `ARCHIVE.md`), or if Atlas emails that the cluster
is near its limits, it should move to **M10** (from $60 a month at the same
reading). The game pages' figures add well under a megabyte (227 games and
112 teams on 12.11, §876). Forward the email to the owner: it is their
decision. **Do not click any "Upgrade" button** in Atlas or its emails.

## Never

- Open **Browse Collections** (it shows the data, with delete buttons). The
  agents' memory is in there, and it cannot be rebuilt.
- Give the read-only user write rights.
