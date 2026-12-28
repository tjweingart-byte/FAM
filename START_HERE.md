# Run the demo

Two ways to look at this. They answer different questions, and only the second
one can tell you anything about the writing.

## 1. The interface, right now, no install

The published live preview, on any browser or phone:
<https://claude.ai/code/artifact/c8bd86aa-e61e-4262-a1c8-b9c8d8d6645e>

Or build the fixture preview yourself and open the file:

```sh
python preview/build_preview.py      # writes preview/fam-preview.html (gitignored)
```

Every tab, tap, swipe and control is the real interface code
(`static/index.html`) running against fixtures.

It has **no model and no audio behind it**. Use it for layout, flow and
interaction. It cannot tell you whether an episode is any good.

## 2. The product, generating real episodes

Needs: Python 3.10+ (the floor `start.sh` checks; CI runs 3.12), an Anthropic
API key, and about two minutes. For the real voice, a GPU (below).

### Set up once per machine, not once per copy

```sh
python setup_key.py       # paste the key once; checked, then stored
python verify_voice.py    # says whether this machine has a voice
```

Both write to `~/.fam/` - **outside the project folder**. That is the point:
every new copy of the app finds them already there, so you never paste the key
again. `python setup_key.py --show` says which file the key came from and
whether Claude still accepts it.

The key is never written into the source. Source gets committed, and a key in a
commit has to be rotated - it stays in the history after the line is deleted.

`setup_key.py` refuses to store a key Claude rejects, so "bad key" is answered
while you are setting it up rather than mid-episode.

### Then, every time

```sh
./demo.sh
```

That is the whole thing. On a machine with nothing installed it offers to
create a `.venv` and install into it, and to take your API key. It checks
whether this machine has a voice but installs none: Chatterbox needs a GPU and
`pip install -r requirements-chatterbox.txt`. Then it starts the server:

```
  On this machine   http://localhost:8000/app
  On your phone     http://192.168.1.24:8000/app   (same wifi)
```

Open the phone address. Same wifi, real generation, real audio. The app is at
`/app`; the bare address is the website (§701).

### It will stop rather than pretend

Two things make a demo look like it works when it does not, and both are
checked before the server starts:

* **No API key** - every episode becomes the same built-in sample script. It
  reads fine. It tells you nothing about the model.
* **No voice** - playback is a placeholder tone.

`./demo.sh --anyway` starts regardless, if you only want to see the interface.

### The crowd rows need seeding, once

```sh
python tools/seed_demo.py
```

Some of the app shows only what *other listeners* have already made and
played, and refuses to generate it: **Most played episodes today** on
dailyFAM holds plays only, the episode library (the bookshelf on search) lists
others' cached episodes, and myFAM's Explore cards are the Trending edition
then today's most played. On a fresh install those are empty, and tapping will
never fill them. Seeding writes eight real episodes into the shared cache and
records other listeners having played them. Eight model calls, no audio.
`--dry-run` shows what it would do and spends nothing.

`./demo.sh` offers this when it sees an empty cache.

## Where to press

The tab bar reads **dailyFAM · myFAM · search · Messages · yourFAM**. The first
two names are swapped from the code's (`myfam` is the dailyFAM tab, `playfam`
the myFAM tab, §185, §725).

| tab | what it does | what it proves |
|---|---|---|
| **search** (centre) | type or speak a question, pick a length (1-5 min) and a voice | the writing. This is the one to judge |
| **dailyFAM** | tap a tile on a rail | same pipeline, question from the shared inventory; a tile already written starts at once |
| **myFAM** | Playlists (Sports and Markets rails, then named mixes of followed subjects) and Explore (one dropdown: Most Played, friends' listens, every category) | a playlist holds topics, never audio - different episodes each day |
| **Messages** | conversations and episodes sent between friends | needs a second account |
| **yourFAM** | your profile: what the event log holds | nothing invented. Thin until you have played a few |

exploreFAM, the old swiping reel, is gone from the app (`explore-reel`).

**Listen to the last two sentences of any episode.** They should land on the
most concrete thing in the piece and stop - no hook, no rhetorical question, no
"to sum up". That rule was rewritten and has not been checked against real
output in the production voice.

After an episode, the **Go Deeper** sheet offers the follow-up the model
predicted while writing (`<<NEXT:>>`), as its yellow lead tile. That line is
never spoken, and nothing starts until you tap (§686, §886).

## If something is wrong

```sh
./dev.sh check                   # tests, interface checks, browser smoke tests
python tools/demo_preflight.py   # what this machine will actually do
python diagnose_api.py           # explains connection failures
python write.py "a question" --minutes 3   # a script, printed, no audio
```
