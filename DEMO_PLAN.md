# The table demo - plan for this branch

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
- [ ] `accounts.py`: a demo account is an account row with **no credentials**
      (no email, phone, password or provider identity), `status` active,
      marked `demo_at`. Nothing can sign in to it.
- [ ] `POST /api/admin/demo/start` (admin only): wipes the demo this device
      held, makes a new one, follows the three topics, makes a **private**
      playlist of them, records the consents, starts the playlist's
      episodes writing, and sets the app's session to it.
- [ ] `POST /api/demo/exit` (the demo session + PIN): erases it with
      `erase_listener` and drops the session.
- [ ] A sweep erases demo accounts idle for `DEMO_IDLE_HOURS` (2).
- [ ] `/api/auth/me` says `demo: true`, so both clients draw the shell.
- [ ] Past every first-run screen: waitlist, Terms, activation
      (birth date), identity step, tour, the AI consent prompt.
- [ ] Invisible: not in friend search or suggestions, waitlist counts,
      demographic totals, pushes, the watcher's subjects, the event log
      (so no crowd rail, Trending searches or history learns from it).
- [ ] `/api/health` reports how many demo sessions exist.

### B. Search in the demo (the heard episode)
- [ ] Typed and voice search, length and voice bubbles, the five loading
      steps, the player, captions and Go Deeper all work on a demo session.
- [ ] A search keeps the GPU ahead of background voicing (already so;
      verify).
- [ ] Rehearsal on production: a fresh topic, searched from a demo session
      on a phone, timed to the first word.

### C. Made for you for the three topics
- [ ] Real tiles first (watcher events, live stories naming the topic).
- [ ] Where nothing real is held, **one title-and-direction tile per
      followed topic, demo sessions only** - an ordinary tile that writes on
      tap (`no-dead-controls`), not a dead one. Narrows §720 for the demo
      alone.
- [ ] The demo spends **no GNews**.

### D. The admin page
- [ ] `/admin/demo`: "FAM Demo", three boxes, Enter starts. Each box offers
      the follow search's matches as it is typed, so a team or company
      resolves to its subject; anything else is followed as typed.
- [ ] The exit PIN is set here (`DEMO_EXIT_PIN`, or typed per day).
- [ ] A link to it on `/admin`.
- [ ] After Start: the web route goes to `/app`; the iPhone route shows a
      `fam://demo?code=...` hand-off (a button, and a QR for a second
      device).

### E. Web app: the simplified shell
- [ ] With `demo: true`: tabs are DailyFAM · myFAM · Search. DailyFAM shows
      Made for you and Trending only; myFAM shows the playlist and the
      scores/stocks cards. Messages, YourFAM, Explore, friends, vibes,
      share and the sign-up doors are hidden.
- [ ] An exit control (PIN) that wipes and returns to `/admin/demo`.
- [ ] Works full-screen from the home screen.

### F. iOS app (the route for the table)
- [ ] `fam://` URL scheme; `fam://demo?code=` exchanged at
      `POST /api/demo/claim` for the demo session's bearer token (one use,
      short-lived), kept apart from the owner's own sign-in so exiting
      restores it.
- [ ] The same simplified shell and exit control.
- [ ] CI builds it unsigned. **The owner archives and uploads to TestFlight
      from Xcode** - this cannot be done from here.

### G. GNews: Trending first (separate from the demo)
- [ ] One daily allowance; Trending's two editions are reserved out of it
      before anything else may ask.
- [ ] The watcher draws only from what is left and is refused first.
- [ ] `/api/health` shows the reserve and who spent what.
- [ ] Needs from the owner: the GNews plan's real requests-per-day.
- [ ] Narrows `rule:watcher` (§712): its own log entry and rule line.

### H. Ship
- [ ] Tests for A, C, D, G; smoke checks for the shell.
- [ ] `PROBLEMS.md` section, `PROBLEMS_INDEX.md`, rule markers in
      `docs/claude/`, lines in `CLAUDE.md`, `.env.example` for new settings.
- [ ] `./dev.sh check`, rebuild and republish the preview.
- [ ] Push the branch. Merge to `Main` and the hand deploy are the owner's.

## What limits it (told to the owner)

- A never-asked search waits before the first word: estimated 15-40 s,
  shown by the loading steps. Unmeasured until the rehearsal.
- One always-on voice worker unless RunPod's Active workers is raised.
- The native route depends on a TestFlight build made tonight.
- Staging spends nothing, so the real path is only testable on production.

## Order of work

A -> D -> E -> B/C -> F -> G -> H. The web route is complete and testable
before any Swift is written.
