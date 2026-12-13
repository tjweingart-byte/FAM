# The table demo - plan for this branch

> **As of 2026-12-13 (PROBLEMS.md §1-§888): shipped.** The engineering
> record is PROBLEMS.md §847 (the demo), §848 (GNews, Trending first), §849
> (only a search makes audio; the iPhone hand-off), §851 (`/demo` on its own
> cookie) and §852 (the whole app, dark, dummy friends); the rule is
> `rule:table-demo`. This file is the plan as it was worked, kept as a
> record; the checkboxes below are brought up to date.

The working plan for `claude/ecstatic-einstein-4qy25e`. Kept up to date as
pieces land; the engineering record goes in `PROBLEMS.md` when it ships.

## What it is

A table in downtown San Francisco. We ask a passer-by for **three topics**,
type them into `familiarize.net/admin/demo`, press Enter, and hand over the
device inside a working, simplified FAM that is theirs: Made for you is
about those topics, a playlist holds the three, and **the episode they hear
is one they search for**.

The owner's boards (12.10):

- "Store this demo on the Admin page - familiarize.net/Demo": a screen
  titled FAM Demo with three boxes.
- "The Demo is a simplified version of FAM": **DailyFAM** (Made for you,
  Trending) · **myFAM** (Playlist, scores/stocks) · **Search**.

**Superseded 12.10 (§852):** the demo is now the **whole app**, in dark
mode, with dummy friends on the dailyFAM friends row, dummy Pick up
threads, and the same dummy topic tiles; only a search still makes audio.
The "simplified shell" items below are history.

## Decisions the owner has made

| # | Decision | Said |
|---|---|---|
| 1 | Reached from the admin page, `/admin/demo` | first message |
| 2 | A dummy account with **no login**, deleted after exiting | "can it be a dummy account with no login that is deleted after exiting?" |
| 3 | Deleted at three points: the exit control, the start of the next demo on that device, a sweep of idle demo sessions | "Good, add this to the plan" |
| 4 | **GNews is limited for anything outside Trending**; Trending has enough every day. Separate from the demo | "We need to limit GNews use for anything outside of trending" |
| 5 | **The episode shown is a searched one**; search must work in the demo | "The episode we will be showing them will be a searched episode" |
| 6 | Made for you may show **dummy episodes of the topics they follow**; "they will not be heard" | same message |
| 7 | It runs in **the real app on an iPhone** (not an iPad), from a new version shipped later today; **the web route is built as well** | "We will run it on an iPhone ... Build the web route as well" |
| 8 | RunPod workers are raised by the owner for the day | "we will up that momentarily" |

Assumed, never objected to: the exit control sits behind a short PIN, so a
visitor holding the device cannot reach `/admin/demo`.

## Pieces

### A. Server: the demo session
- [x] `accounts.py`: a demo account is an account row with **no credentials**
      (no email, phone, password or provider identity), `status` active,
      marked `demo_at`. Nothing can sign in to it.
- [x] `POST /api/admin/demo/start` (admin only): wipes the demo this device
      held, makes a new one, follows the three topics, makes a **private**
      playlist of them, records the consents, starts the playlist's
      episodes writing, and sets the app's session to it.
- [x] `POST /api/demo/exit` (the demo session + PIN): erases it with
      `erase_listener` and drops the session.
- [x] A sweep erases demo accounts idle for `DEMO_IDLE_HOURS` (2).
- [x] `/api/auth/me` says `demo: true`, so both clients draw the demo
      (the whole app since §852).
- [x] Past every first-run screen: waitlist, Terms, activation
      (birth date), identity step, tour, the AI consent prompt.
- [x] Invisible: not in friend search or suggestions, waitlist counts,
      demographic totals, pushes, the watcher's subjects, the event log
      (so no crowd rail, Trending searches or history learns from it).
- [x] `/api/health` reports how many demo sessions exist.

### B. Search in the demo (the heard episode)
- [x] Search opens the player on a demo session with no consent prompt,
      sign-up wall or refusal (local server, no key: canned script, tone).
- [ ] A search keeps the GPU ahead of background voicing (already so;
      verify).
- [ ] Rehearsal on production: a fresh topic, searched from a demo session
      on a phone, timed to the first word.

### C. Made for you for the three topics
- [x] Real tiles first (watcher events, live stories naming the topic).
- [x] Where nothing real is held, **one title-and-direction tile per
      followed topic, demo sessions only** - an ordinary tile that writes on
      tap (`no-dead-controls`), not a dead one. Narrows §720 for the demo
      alone.
- [x] The demo spends **no GNews**.

### D. The admin page
- [x] `/admin/demo`: "FAM Demo", three boxes, Enter starts. What is typed
      is resolved on the server (`topics.chosen_subjects`: a team or a
      subject the tree holds becomes that subject; anything else is followed
      as typed). No suggestions while typing - not built.
- [x] The exit PIN is typed here and kept on the admin's device.
- [x] A link to it on `/admin`.
- [x] After Start: the web route goes to `/app`; the iPhone route shows a
      `fam://demo?code=...` button and a link to copy for a second device
      (no QR - not built).

### E. Web app: the simplified shell (history - since §852 the demo is the whole app)
- [x] With `demo: true`: tabs are DailyFAM · myFAM · Search. DailyFAM shows
      Made for you and Trending only; myFAM shows the playlist and the
      scores/stocks cards. Messages, YourFAM, Explore, friends, vibes,
      share and the sign-up doors are hidden.
- [x] An exit control (PIN) that wipes and returns to `/admin/demo`.
- [ ] Works full-screen from the home screen (not tried on a phone).

### F. iOS app (the route for the table)
- [x] `fam://` URL scheme (`project.yml`); `fam://demo?code=` exchanged at
      `POST /api/demo/claim` for the demo session's bearer token (one use,
      short-lived), kept apart from the owner's own sign-in (Keychain
      `session.own`) so exiting restores it (§849).
- [x] The exit control (the Demo pill and its PIN sheet); the simplified
      shell, replaced by the whole app in §852.
- [ ] CI builds it unsigned (written without a compiler; the `iOS build`
      workflow is its first compile). **The owner archives and uploads to
      TestFlight from Xcode** - this cannot be done from here.

### G. GNews: Trending first (separate from the demo)
- [x] One daily allowance; Trending's two editions are reserved out of it
      before anything else may ask.
- [x] The watcher draws only from what is left and is refused first.
- [x] `/api/health` shows the reserve and who spent what.
- [x] The plan is Essential, 1,000 a day; `render.yaml` sets
      `GNEWS_DAILY_REQUESTS=950` (a margin under it); the reserve is
      `GNEWS_TRENDING_RESERVE` = 80 (three editions of 26 requests).
- [x] Narrows `rule:watcher` (§712): its own log entry and rule line.

### H. Ship
- [x] Tests: `tests/test_table_demo_847.py`, `test_gnews_trending_first_848.py`,
      `test_demo_search_only_849.py`, `test_demo_page_851.py`,
      `test_demo_whole_app_852.py`.
- [x] `PROBLEMS.md` §847-§852, `PROBLEMS_INDEX.md`, `rule:table-demo` in
      `docs/claude/`, its line in `CLAUDE.md`.
- [x] Merged to `Main`. The hand deploy and the TestFlight build are the
      owner's.

## Changed since the plan was first written

- The owner, 12.10: "The wait is ok, but it will only be for the searched
  episode" - so **nothing is written ahead** for a demo: not the playlist,
  not the rail's tiles.
- Made for you is filled with three angles per typed topic, not one.
- `/api/demo/claim` is the hand-off for both routes (the app, and a link
  opened in a browser on a second device).

- The owner, later on 12.10 (§849): **only the search makes audio**. No tile
  or playlist generates or touches RunPod; a Trending tile plays only if its
  audio is already kept; arriving does not wake a worker. Done on the
  server, the web app and the iPhone app.
- The iPhone hand-off is written (§849), not compiled here.

- §851: in a browser the demo is `/demo`, on its own cookie; `/app` stays
  the whole app on the browser's own sign-in.

## What limits it (told to the owner)

- A never-asked search waits before the first word: estimated 15-40 s,
  shown by the loading steps. Unmeasured until the rehearsal (whether the
  rehearsal happened is not recorded in PROBLEMS.md as of §888).
- One always-on voice worker unless RunPod's Active workers is raised.
- The native route depends on a TestFlight build made tonight.
- Staging spends nothing, so the real path is only testable on production.

## Order of work

A -> D -> E -> B/C -> F -> G -> H. The web route is complete and testable
before any Swift is written.
