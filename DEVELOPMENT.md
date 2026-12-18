# The loop

The goal is one command here, and one tap on your phone. As of 2026-12-13
(through PROBLEMS.md §888).

## Every change

```sh
./dev.sh
```

Rebuilds the algorithm documents if they are stale, runs the test suite,
checks the interface parses and is styled, checks speed leaves the voice
alone, builds both phone previews, the share landing page and the
loading-screen demo, drives them in a real browser, then serves the app and
prints **the address to open on your phone** — same wifi, real audio, real
generation. The app is at `/app`; the bare address is the website (§701).

Counts, measured 2026-12-13: 564 test files (`ls tests/test_*.py | wc -l`),
8,513 test functions (`grep -c 'def test_' tests/*.py`, summed) which
parametrize into 10,157 collected tests (`pytest --collect-only -q`), and 117
smoke behaviours (`grep -c '^        check(' tools/smoke_preview.py`). The tests
run on every core when `pytest-xdist` is installed; §797 measured the suite at
6 min 4 s on four cores (9,291 passed then). Not re-timed 2026-12-13.

```
  On this machine   http://localhost:8000/app
  On your phone     http://192.168.1.24:8000/app   (same wifi)
```

Two shorter forms:

```sh
./dev.sh check     # tests + checks + previews + browser smoke runs, no server
./dev.sh preview   # rebuild the previews and run the smoke runs, no tests
```

## Showing the product (`./demo.sh`)

`./dev.sh` is the development loop. `./demo.sh` is the product, running, with
every tab able to play a real episode:

```sh
./demo.sh
```

It checks what this machine will actually do *before* starting the server —
whether there is an API key (without one every episode is the same canned
sample), whether a real voice model is installed (without one playback is a
placeholder tone), and whether the shared cache has anything in it. It refuses
to start quietly broken; `./demo.sh --anyway` overrides that when you only want
to look at the interface.

Then it offers to seed, and prints where to press on each tab and what that
proves. (That printed tour still describes the old explore reel and tab
names; `START_HERE.md` has the current one.)

### Seeding, and why a demo needs it

```sh
python tools/seed_demo.py --dry-run   # what it would write, spends nothing
python tools/seed_demo.py             # 8 real episodes, 8 model calls, no audio
```

**The crowd rows cannot fill themselves.** "Most played episodes today" on
dailyFAM holds plays only, the episode library (the bookshelf on search,
`/api/myfam/catalog`) lists other listeners' cached episodes, and myFAM's
Explore cards are the Trending edition then today's most played. None of
them generates anything, so on a fresh database they are empty however often
you open them. (The old swiping Explore reel is gone from the app,
`explore-reel`.)

The seeder writes that history. It generates real scripts into the shared
cache (8 by default, `--episodes`; at `BROWSE_MINUTES`), records other
listeners (`demo_data.LISTENERS`) having played them at plausible times across
the last few days, and adds vibes. It costs one model call per episode and no
speech synthesis at all. Since §132 a played episode keeps its audio, but
synthesis needs the GPU voice (Chatterbox measured about 4.6x realtime on an
RTX 4090, §75; ~2.5-3x estimated on the 16 GB cards production uses, §651), so a seeded episode is voiced the first time somebody plays it
and kept from then on.

It **refuses to run without an API key**. The server happily falls back to a
canned script, and a cache seeded with that looks exactly like a cache of real
episodes until you press play, which is worse than an empty row.

After seeding, "Most played episodes today" ranks immediately. "What your
friends are listening to" stays empty until you follow somebody (it reads the
follow graph and is empty rather than strangers), and "Trending" is unaffected
by the seed: since §139 it is its own GNews edition, ten stories written at
05:00 and 17:00 Eastern, and it stays empty until `GNEWS_KEY` is set and an
edition has run (`MYFAM.md`). Both are the feature working rather than a seed
that failed, and both say which on the page.

`tools/wipe_demo_data.py` removes exactly what the seeder wrote, and never
accounts, credentials or metering (`wipe-derived`).

## Three ways to look at it, and what each one proves

| | Opens on a phone | Real scripts & audio | Needs |
|---|---|---|---|
| **Preview artifact** | anywhere, one tap | no — fixtures and silence | nothing |
| **`./dev.sh`** | same wifi only | yes | this machine running |
| **`./demo.sh`** | same wifi only | yes, every tab | this machine + API key |
| **Hosted deploy** | anywhere | yes | a host + API key |

The preview is the interface running for real against fake data: taps, swipes,
transport controls, the topic picker, playlists and the Go Deeper sheet are
all live code.
What it cannot tell you is anything about writing quality or time-to-first-audio
— those need the server.

And a fourth, for the browse page specifically:

```sh
python tools/stories_report.py --dry   # sweep the live sources, spend nothing
python tools/stories_report.py         # one model call; print the tiles
```

dailyFAM's Made for you (where a story names something followed) and the
live sports and markets cards are filled from a live story pool rather than
from the topic bank (`MYFAM.md`; Trending is its own GNews edition, never the
pool). Nothing about it is visible in the preview, which
has no server and therefore no pool — the rails fall back and say why, which is
also what a deployment with no live source shows. This is how you see the real
thing without opening the app, and `--dry` is the version that costs nothing.

And a fifth, for the one part of the product that lives on somebody else's
hardware:

```sh
python tools/voice_doctor.py           # the whole voice chain, on one screen
python tools/voice_doctor.py --speak   # and make it produce real audio
```

The voice runs on a rented GPU whose address RunPod can change without telling
anybody, and the symptom of a stale address is a 404 in the middle of an
episode that reads exactly like a missing route. This asks every question in
the chain - what this app is configured to do, how it will look for a worker,
what that search finds, whether each candidate is really there, which build is
answering, and whether it can speak - and prints the fix beside each failure.
It answers in seconds what used to be found by bisecting four consoles
(`REMOTE_VOICE.md`, PROBLEMS.md §112). Off a deployment with `VOICE_BACKEND`
unset it says so and stops, which is the honest answer rather than a wall of
red.

## Preview builds

```sh
python preview/build_preview.py        # the fixture preview
python preview/build_live_preview.py   # the live-database preview (the published one)
```

Four files, all gitignored because they are build output:

- `preview/fam-preview.html` — the fixture build as a complete page. Open it
  from anywhere, email it to yourself. No server, no install, no network.
- `preview/fam-artifact.html` — the same page minus the outer document tags.
  `tools/shots.py` photographs this one.
- `preview/fam-live.html` and `preview/fam-live-artifact.html` — the app
  against a small API on the Artifact `db` capability, so state persists and is
  shared. The second is what is **republished to the same URL on every change**
  (`ship-loop`): <https://claude.ai/code/artifact/c8bd86aa-e61e-4262-a1c8-b9c8d8d6645e>,
  with `capabilities: {"db": {}, "downloads": true}` (`db` alone revokes
  `downloads`).

Fixtures are built by importing `topics.py` and `mixes.py`, not by copying
them, so a preview cannot drift from the real bank.
`preview/build_share_preview.py` builds the share landing page
(`preview/fam-share-landing.html`) and `tools/build_loading_demo.py` the
loading-screen demo (`SEE_THE_LOADING_SCREEN.md`).

## Hosted deploy (the only part that needs your account)

```sh
# 1. Check the image builds (this repo has no other build step)
docker build -t fam .
docker run --rm -p 8000:8000 fam      # no key: demo mode; then open localhost:8000/app

# 2. Deploy from the Blueprint:
render blueprint launch          # or: point Render at the repo in the dashboard
```

`render.yaml` defines two web services, `fam` (branch `Main`) and `fam-staging`
(branch `staging`), and `render-worker.yaml` the background worker
`fam-worker` (§795). They share nothing (`staging-flow`). Set the keys in the
Render dashboard or through `FAM_SECRETS` — never in the repo
(`credentials-fetched`).

- **`fam-staging` deploys itself** on every merge into `staging`
  (`autoDeploy: true`) and spends nothing whatever it is given
  (`zero-spend-staging`, `STAGING.md`).
- **`fam` is deployed by hand** (`autoDeploy: false`, §762): Render -> fam ->
  Manual Deploy -> "Deploy latest commit". A merge into `Main` is not a
  release.

**Where the data lives matters.** Production keeps its stores in Postgres
(`DATABASE_URL`, §339, `POSTGRES.md`) and kept audio and pictures in R2;
staging keeps them on its `/data` disk. A service created by hand in the
dashboard gets neither, and every deploy then erases its accounts.
`/api/health`'s `storage` block says which stores a redeploy would erase
(`storage-durability`); `python tools/storage_doctor.py --url <host>` exits 1
when one would be.

## What runs in CI

`.github/workflows/ci.yml`, on every push and pull request, on Python 3.12
(`python-version: "3.12"`; this container runs 3.13, so reproduce a
3.12-only failure in 3.12, `ci-python`):

1. `pytest tests/ -n auto --dist loadfile` — no API key, no speech engine
   needed
2. `tools/check_js.py` — the interface is one large HTML file with inline
   script, and a stray brace there is invisible to pytest and fatal on a
   phone. It also fails on a top-level name declared twice (`js-dup-names`)
3. `node tools/check_stretch.js` — speed changes leave the voice's pitch alone
4. `tools/check_css.py` — the same file's styles. Fails when a class is used
   with no rule behind it, or when an element with `hidden` wears a class that
   forces it visible. Deleting a block of CSS breaks nothing that fails; it
   just makes the page wrong, which is how a lost stylesheet reached a phone
   twice
5. `preview/build_preview.py`, `preview/build_live_preview.py`,
   `preview/build_share_preview.py` — every preview must build
6. The browser smoke runs, in headless Chromium: `tools/smoke_preview.py`
   against both the fixture and the live preview (117 behaviours each,
   measured 2026-12-13), `tools/smoke_landing.py` (the share page, 15
   behaviours), `tools/smoke_opus.py` (Opus through `FamAudio` against a
   zero-spend server, §242), `tools/smoke_activation.py` (§414) and
   `tools/smoke_reconnect.py` (a stream that breaks part-way, §685)

The built previews are attached to each run for 30 days
(`retention-days: 30`). A second job, `postgres`, runs the suite with every
store in Postgres (§243). A check added to `dev.sh` must be added to `ci.yml`
by hand (`landing-smoke`). Check CI on `Main` before starting work
(`ci-green-first`).

The browser runs earn their place: all three bugs of the old Explore reel —
the infinite auto-advance, the demo-mode cache, the play button that resumed
instead of pausing — were invisible to the Python tests and obvious in a
browser.


## Proving a change did not move anything (`tools/shots.py`)

Everything above asks whether the app *works*. None of it can see a page that
looks wrong. `tools/shots.py` is the missing half: it photographs every
surface in its `SURFACES` list (21, measured 2026-12-13) from
`preview/fam-artifact.html`, so a refactor can be shown to change nothing.

    python tools/shots.py before
    # make the change, then rebuild:
    python preview/build_preview.py
    python tools/shots.py after
    python tools/shots.py --compare before after

This is what made it safe to delete 8.5 KB of unreferenced CSS: eight surfaces
came back byte-identical.

Some surfaces move on their own — the player's scrubber advances, and rails
fed by the clock change — so a difference there is not by itself a
regression. Settle it by capturing the *same* build twice: if the unchanged
build produces the same difference, it is the clock, not the change.

It is deliberately not in CI, for that reason.
