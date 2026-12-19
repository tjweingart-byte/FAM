# Seeing the loading screen

Three ways, in the order of how little they need from you. As of 2026-12-13
(through PROBLEMS.md §888).

**Which taps show it.** The five-step screen is **search's** wait (searchFAM, a
Go Deeper, anything written on the tap). A dailyFAM tile and a myFAM
playlist's episode use the same `#famLoading` element in a different form:
the tile's own picture (or a game's two logos, else FAM's chevron, §886) and a
playlist's glide. They draw nothing from the steps and never hold the audio
(§509, `browse-loaders`).

## 1. Look at it - no install, no key, no server

Open **`preview/loading-screen.html`** in any browser, on a laptop or a phone.
It is one self-contained file; double-clicking it is enough. It is rebuilt by
`python tools/build_loading_demo.py` (and by `./dev.sh`).

The screen is held still so it can be judged, with a button for each step
a written episode walks through (PROBLEMS.md §148) and the two notices a
machine that cannot write shows:

| Button | When the app shows it |
|---|---|
| Contextualizing … Generating audio | One per step. Each circle is checked off when the server says that step finished. Steps two to five are on screen for at least 2 s each (code, `GEN_STEP_MIN_MS = 2000` in `static/index.html`); the first only 0.5 s (`GEN_STEP_FIRST_MIN_MS = 500`, §263), so it checks off as soon as the brief is done |
| No API key | Demo mode - the canned script is playing |
| Key rejected | The key was refused at startup; nothing can be written |

**Play a real-looking wait** walks all five with uneven step times, the way a
real episode does. The audio is held until the fifth check, then starts
0.4 s later (code, `GEN_STEP_LAST_BEAT_MS = 400`).

**Show a cache hit (450 ms)** plays the shortest wait the app can produce:
a replay has nothing to write, so it shows all five done at once and starts
(code, `GEN_MIN_VISIBLE_MS = 450`, the floor added after the smoke test
measured a 3 ms flash; anything faster read as a glitch rather than as speed).

This page is *extracted* from `static/index.html` at build time - markup, CSS,
palette and fonts - so it cannot drift from what ships. `tests/test_loading_demo.py`
fails if it does.

## 2. See it in the app, on fixtures - no key

    pip install -r requirements.txt
    python preview/build_preview.py
    open preview/fam-preview.html          # or just double-click it

Search something. The preview answers from fixtures, so every play there is a
replay and the screen is gone in under a second: all five done, held to the
450 ms floor. Good for checking it appears; useless for looking at.

Same thing on your phone, already built:
<https://claude.ai/code/artifact/c8bd86aa-e61e-4262-a1c8-b9c8d8d6645e>

## 3. See it doing its job - needs a key

This is the only one that shows a real wait, because the wait is real.

    pip install -r requirements.txt
    python setup_key.py                    # stored in ~/.fam/env, once, for good
    pip install -r requirements-chatterbox.txt   # GPU only; without it, a tone
    ./run.sh

Then <http://localhost:8000/app> (the bare address is the website, §701), and:

* Search anything new - *"how does a heat pump work"* or *"latest on the
  Fed"*. Every episode is researched (`SEARCH_MODE=always`), so both walk the
  five steps from the server's own marks (`/api/progress`): the brief,
  retrieval, the writer's first token, the first sentence to the voice, the
  first audio. Expect several seconds; the shortest a written episode can
  start is about 8.9 s (estimate from the code floors: 0.5 s for the first
  step + 4 x 2 s for the other four + the 0.4 s beat; `advanceGenSteps`).
* Search the same thing again. It is a replay: all five drawn done, the 450 ms
  floor, then audio.
* Tap a dailyFAM tile. No steps: the tile's picture develops while it
  loads, and the audio is never held.

There is no swiping Explore reel any more (`explore-reel`); a category card on
myFAM's Explore tab plays in the player.
