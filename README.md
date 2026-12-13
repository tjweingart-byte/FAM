# FAM: search → audio story

Ask a question, pick a length from 1 to 5 minutes, and hear the answer as a
short audio story. **New to the project? Start with `docs/ONBOARDING.md`.**
`CLAUDE.md` holds the current rules; `PROBLEMS.md` is the engineering log
(§1-§888 as of 2026-12-13).

Every episode is researched before a word is written (`SEARCH_MODE=always`):
episode intelligence decides what to look for, the research ladder
(`research.ladder()`: Perplexity, then Parallel, then GDELT where it is on) and
the live providers bring back dated evidence, and only then does Claude write.
There is no model web search (deleted, `PROBLEMS.md` §135) and no
from-knowledge cover to fill the wait (deleted, §108). A search's wait is shown
honestly in front of the first word; dailyFAM and myFAM pay none of it
because their briefs and scripts are built before the tap. `search=0` still
exists for development tools; production does not use it.

**No audio file on a first play.** The samples go from the speech engine to
the player over a single streaming HTTP response (raw PCM, or Opus where the
browser decodes it, §242). Finished episodes keep their audio as Opus at
24 kbps (code, `AUDIO_OPUS_BITRATE = 24000`), in an R2 bucket in production
(§237), and a replay may be a signed link to it (§252, `no-audio-files`).

## Quick start

```sh
pip install -r requirements.txt
pip install playwright        # the browser smoke runs skip themselves without it
./dev.sh                      # tests, checks, previews, then serve with a LAN URL
```

The app is at <http://localhost:8000/app>; the bare address is the website
(§701). See `DEVELOPMENT.md` for the previews, CI and deployment, and
`START_HERE.md` for a demo.

To write real episodes:

```bash
python setup_key.py                   # the Anthropic key, once per machine (~/.fam/env)
./run.sh                              # http://localhost:8000/app
```

That runs everything except the voice. FAM's only voice is **Chatterbox**,
which needs a GPU and a multi-gigabyte torch stack, so it is installed
separately:

```bash
pip install -r requirements-chatterbox.txt
python verify_voice.py                # reports whether this machine can speak
```

Without it `/api/health` reports `tts.interim: true` and playback is a
placeholder tone — **not a lower-quality voice**. There is no second engine:
Piper held that slot and was removed, because an engine that can speak is an
engine that can be selected, and an app that quietly sounds worse than intended
is the failure this project has lost the most time to. See
`RUNPOD_PRODUCTION.md`.

## Just want to check the audio path works?

Run it with **no API key at all**. The server starts in demo mode: a built-in
sample script stands in for Claude, and everything downstream — the
streaming, the pacing, the playback — is the real thing.

```bash
pip install -r requirements.txt
python3 -m uvicorn app:app --port 8000     # no .env needed
```

Open <http://localhost:8000/app>, search for anything, and choose a length
with the Length bubble. `/api/health` reports `"mode": "demo"` so nothing is
mistaken for real output. Without a GPU voice you hear the placeholder tone.

## How it works

```
query + minutes
      │
      ├─ plan_episode()      minutes → word budget + section outline
      │
      ├─ EI brief → research (Perplexity / Parallel / GDELT / live providers)
      │
      ├─ Claude writer (streaming, no tools) ──→ sentences, as they are written
      │                                                │
      │                                PaceController re-plans the speaking
      │                                rate before every chunk
      │                                                │
      ├─ Chatterbox (remote GPU worker in production) ─→ 16-bit PCM
      │
      └─ StreamingResponse ──→ fetch streams ──→ Web Audio ──→ speakers
```

**Duration is a ceiling, never padded** (`duration-ceiling`). A word budget
and a per-sentence pacing controller (`audio_utils.PaceController`) aim at the
length; an over-long script is cut at a sentence boundary. The old top-up call
that padded a short script is off by default (`ALLOW_TOPUPS=0`, code,
`config.py`): an episode that ends when it runs out of substance is better
than one stretched to the slider. Browse episodes have a structured shape
under a hard cap (`structured-scripts`); search keeps its chosen time
(`selected-length-holds`).

The drift table that used to sit here (1, 3 and 10 minutes landing within
0.68 s) was measured in §2 with espeak and top-ups on; it describes neither
today's voice nor today's ceiling rule, and has not been re-measured.

## Files

| File | Purpose |
|---|---|
| `app.py` | FastAPI server, every route, the streaming endpoint |
| `pipeline.py` | Joins writer → voice → socket; owns `key_for` / `bucket_for`, the only cache key |
| `script_generator.py` | Duration → word budget, the research ladder's walk, streaming Claude calls |
| `episode_intelligence.py` | EI: the brief that decides what to search for |
| `research.py` | The research ladder (`research.ladder()`) |
| `live_facts.py` | Scores, prices and results from providers, never from a model |
| `tts.py` | Chatterbox (production) plus development engines, all raw PCM |
| `remote_voice.py`, `voice_control.py` | The remote GPU voice and how its address is discovered |
| `audio_utils.py` | Live WAV header, silence, the pacing controller |
| `cache.py` | Shared script cache: key normalisation, TTL policy, kept audio |
| `demo_script.py` | Built-in sample script used when there are no credentials |
| `voice_store.py` | Resolves the one shared voice folder every entry point uses |
| `verify_voice.py` | Proves the voice works on this machine, and how fast |
| `write.py` | Print a brief and a script as text, to judge the writing |
| `examples/` | Sample scripts that teach the writer the house voice |
| `compare_models.py` | Generate one query on several models and compare cost, speed and text |
| `anthropic_client.py` | Builds the Anthropic client; pins the HTTP version |
| `diagnose_api.py` | Reports why the API is unreachable when it is |
| `config.py`, `.env.example` | Every setting, overridable by environment variable; the two must agree |
| `static/index.html` | The whole web app, markup, CSS and script in one file (`docs/FRONTEND.md`) |
| `static/fam-audio.js` | `FamAudio`, the streaming player; the spec for audio on any client |
| `static/reference-ui.html` | The original minimal test interface, kept for debugging |
| `ios/` | The native iPhone client of the same API |
| `tests/` | 564 test files, no API key or speech engine needed (measured 2026-12-13) |
| `PROBLEMS.md` | Every problem hit while building this, and its solution |

## Caching worth knowing about

**There is no fast opener.** An earlier version started a second, unresearched
model call to speak while research ran; it wrote the worst ten seconds of every
episode and was deleted in §108. Latency is answered by starting earlier
(prefetching briefs for likely taps, writing editions ahead), never by filling
the gap.

**Shared cache (on by default).** Different people asking the same thing
reuse one script — a cache hit costs zero model tokens. A cached episode also
keeps its audio (Opus, production voice only, whole episodes only; the hot
copy beside the row is capped by `AUDIO_CACHE_MAX_MB`, unset meaning 512 MB on
disk and 128 MB in Postgres, code, `cache.audio_ceiling_mb`), so a replay does
not go back to the GPU.

Keys are normalised (case, punctuation, word order, filler words,
`cache.normalize_query`), so "Give me a recap of week 5 of the NFL season" and
"Week 5, NFL season — recap" share an entry. Matching also happens by meaning:
`CACHE_VECTOR` embeds each entry once at store and is on by default (§107).
`CACHE_SEMANTIC_KEY=1` (off by default) has a small model
(`CANONICAL_KEY_MODEL`, default `claude-haiku-4-5`) canonicalise the topic
first, at the cost of a model call in front of every request.

Two safeguards: queries containing possessives or contact details are never
shared or stored, and freshness comes from the evidence, not the words. Every
episode is kept a week (`CACHE_LIFE_SECONDS`, from when it was sourced); it is
served to a *new* request only while it is current, per `cache.ttl_for`, which
reads live status and what the script was built on (§89, §143,
`ttl-from-evidence`).

## API (the core routes)

`app.py` has 358 routes (decorators `@app.get`, `post`, `put`, `patch`, `delete`, `api_route`; measured 2026-12-13); `docs/BACKEND.md` lists them. The
ones the audio path rests on:

| Endpoint | Description |
|---|---|
| `GET /api/health` | Build, model, voice, storage, credentials, every feed's state |
| `GET /api/voices` | Voices this server can speak in, best first, and the one this listener's searches use |
| `POST /api/script` | `{query, minutes}` → the script as JSON, no audio |
| `GET /api/audio?q=…&minutes=N&fmt=pcm\|wav\|opus` | The episode, streamed live (a replay may answer with a signed link, `link=1`) |
| `GET /api/next?q=…&minutes=N` | The title and the `<<NEXT:>>` line Go Deeper offers |
| `GET /api/myfam?minutes=N` | The ranked dailyFAM rails over the evergreen bank and the live story pool. No model call, and no path to one |
| `POST /api/event` | Record a search, completion or skip, for ranking |
| `GET /api/topics` | The shared topic bank, for the playlist picker |
| `GET/POST /api/mixes`, `PATCH/DELETE /api/mixes/{id}` | Playlists (code: mixes), shown to listeners under "myFAM" (§185, §725) |

`/api/myfam/section` (a rail at full length) and `/api/explore` (the old reel)
are kept only for installed clients (`old-clients`); nothing in the current
web app opens them.

`/api/audio` also takes `voice=` (an id from `/api/voices`, searchFAM only),
`context=` (the topic a follow-up is deepening), `surface=`, `episode=` (replay
exactly the heard episode, §173) and more; `static/fam-audio.js` builds the
full request.

`fmt=wav` streams a WAV with an unknown-length header, so it works directly as
an `<audio src>`. `fmt=pcm` sends bare samples for the built-in player, which
starts sooner; `fmt=opus` sends Opus packets to a browser that decodes them.

## Tests

```bash
python -m pytest tests/ -q -n auto --dist loadfile   # needs pytest-xdist; no API key required
./dev.sh check                                       # everything CI runs, and the loading demo
```

Measured 2026-12-13: 564 test files, 8,513 `def test_` functions, 10,157
collected tests. Claude is replaced by a scripted generator and speech by a
duration-accurate tone (`tests-no-key`).

## Voices

`GET /api/voices` reports what the machine can actually speak, best first.
**Only searchFAM picks a voice** (`op-voice-bank`, §693): the Voice bubble
under the search bar, or Settings → Voice for your searches. The player has no
voice picker. Every other episode is spoken in a voice drawn from the bank
and kept with it.

**Voices are installed once per user, not once per copy of the project.** They
live in `~/.fam/voices` (or `FAM_VOICES_DIR`), outside any project folder, so
unzipping a new version of the app finds them already there.

First time only:

```bash
pip install -r requirements.txt
pip install -r requirements-chatterbox.txt   # torch; GPU machines only
python verify_voice.py                       # proves it works, and how fast
```

Chatterbox downloads its own weights on first load and clones a **reference
recording** you provide at `~/.fam/voices/reference_3.wav`, with a rights
record beside it (`reference_3.rights.json`) clearing consent, commercial use
and synthetic voice. No record, no synthesis — a cloned voice is somebody's
voice. In production the voice runs on a RunPod GPU worker
(`VOICE_BACKEND=remote`, `REMOTE_VOICE.md`).

| Engine | What it is | When it speaks |
|---|---|---|
| **Chatterbox** | The production voice | Wherever the machine (or the remote worker) has a GPU and a cleared reference recording |
| `debug` tone | Not a voice | Everywhere else — announced as such, never mistakable for FAM |
| macOS `say`, espeak-ng | Development only | Only via `TTS_ENGINE=`, never in production and never in the picker |

There is deliberately nothing between those first two rows. Piper used to sit
there and was removed entirely — engine, config, package and dependency.

Voice is deliberately **not** part of the script cache key: it changes the
audio, not the words, so another voice reuses the cached script and costs no
model call. Kept audio is keyed on the voice.

## Choosing a model

Defaults in `config.py` (code): the writer is `WRITER_MODEL`, default
`claude-haiku-5-5`; the brief and other small calls use `SMALL_MODEL`
(`claude-haiku-5-5`); `MODEL` (default `claude-sonnet-5`, also set in
`render.yaml`) is for the composer, placer, thumbnails and the quality grader
(`small-calls-haiku`). Measure a change rather than take anyone's word:

```bash
python compare_models.py "recap of week 5 of the NFL season" --minutes 3
```

It reports time to first word, total time, how close each model landed to the
word budget, and real token cost from the API's own usage figures, then prints
the scripts so you can read them against each other.

## Configuration

See `.env.example`, which must agree with `config.py`
(`tests/test_env_example.py`). Notable knobs: `WRITER_MODEL`, `MODEL`,
`SEARCH_MODE`, `RESEARCH_BACKEND` (default `perplexity`), `TTS_ENGINE`,
`TARGET_WPM` (150) and `RATE_LIMIT_SECONDS` (3.0).

## Demo mode vs live mode

With no `ANTHROPIC_API_KEY`, the server runs in **demo mode**: every episode
is the same built-in sample script describing how the audio pipeline works. It
does *not* answer your search. This is deliberate — it makes the audio half
testable before any key exists — but it is easy to mistake for a broken
engine, so the app labels it in three places: the status line above the phone
frame, a "not your episode" badge on the player, and the loading screen's note.

To get real episodes:

```bash
python setup_key.py        # stores the key in ~/.fam/env, checked first
./run.sh
```

Then `/api/health` reports `"mode": "live"` and the status line names the
model and the voice. A key is never written into the source
(`credentials-fetched`); precedence is env > `FAM_SECRETS` > `.env` >
`~/.fam/env`.

## Troubleshooting

**`APIConnectionError` / 502 from `/api/audio`.** Run `python diagnose_api.py`.
It prints the HTTP configuration in force, the proxy and certificate
environment, and the full cause chain behind the error, which the SDK otherwise
hides. The client is pinned to HTTP/1.1 (`ANTHROPIC_HTTP2=0`) because some
proxies break HTTP/2 to the API; `/api/health` reports which version is in use.

**"It generates an episode but I can't hear anything."** Almost always the
server failing while the browser still gets a valid-looking response. Check
`curl localhost:8000/api/health`: `api_key_configured: false` means no
credentials, and `tts.selected: "debug"` means no voice (you hear a quiet
tone — `python verify_voice.py` says why). Both surface in the interface
rather than playing silence. See `PROBLEMS.md` §12.

## Known limitations

See `PROBLEMS.md` §10 and `docs/claude/open-problems.md`. In short: a machine
without a GPU has no voice at all (a placeholder tone, announced as one), and
nobody has yet heard an episode in the production voice end to end
(`op-voice`).
