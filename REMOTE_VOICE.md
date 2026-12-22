# The voice on a rented card, and the app where it is cheap

Chatterbox needs a GPU. The rest of FAM — Claude, the cache, the SQLite
stores (every one opened through `paths.data_path`; see `docs/DATA.md`), the
interface — needs a web server. Running both on the same machine
means paying GPU prices for the 99% of the time nothing is being synthesised,
which `DEPLOY.md` names as the constraint to plan around:

> **Chatterbox runs in-process**, so every replica needs a GPU, and a GPU left
> running is the expensive kind.

This splits them. The app runs on Render; the voice runs on RunPod; between
them is one JSON contract. **The audio is unchanged** — same weights, same
`reference_3.wav`, same six generation settings (`tts.CHATTERBOX_GENERATION`;
exaggeration 0.7 and cfg weight 0.35 since §854) — because the worker imports
the real `ChatterboxEngine` rather than reimplementing it. What changes is
where the card is and what it costs.

    Render (CPU, always on)              RunPod (GPU)
    ┌───────────────────────────┐        ┌──────────────────────────┐
    │ app.py                    │        │ voice_worker/            │
    │  Claude, cache, DBs,      │ ─────▶ │  synth.py                │
    │  player, /api/audio       │  HTTP  │   └ ChatterboxEngine     │
    │ remote_voice.py           │ ◀───── │  network volume:         │
    │  RemoteChatterboxEngine   │  PCM   │   weights + reference_3  │
    └───────────────────────────┘        └──────────────────────────┘

## Two ways to rent the same card

One worker image serves both. Moving between them is **two environment
variables on the app** — never a rebuild, never a code change.

| | `REMOTE_VOICE_TRANSPORT=runpod` | `REMOTE_VOICE_TRANSPORT=http` |
|---|---|---|
| What it is | RunPod Serverless | An always-on RunPod pod |
| Billing | per second of execution | per hour, speaking or not |
| Cold start | yes, when scaled to zero | never |
| Cheaper below | ~4 hours of audio a day | above that |
| Also set | `RUNPOD_ENDPOINT_ID`, `RUNPOD_API_KEY` | `REMOTE_VOICE_URL`, `REMOTE_VOICE_TOKEN` |

And a third position that needs no worker at all: **`VOICE_BACKEND=chatterbox`**,
which is the default and is the in-process card `Dockerfile.gpu` deploys.
Nothing in this document removes that path — it is the destination, and this is
the detour taken while the volume does not justify a full-time GPU.

## The current setup: Serverless, built from GitHub (§318)

> The owner's direction on 10.26, after three days of a healthy pod the app
> could not find: **nothing about the voice is checked or changed by hand**,
> including when RunPod changes something. A Serverless endpoint has a
> permanent id, so there is no address to discover; RunPod builds the image
> from this repository, so there is nothing to rebuild; and the app emails
> the owner when the voice goes down. The pod sections below are history and
> the fallback.

**Once, in the RunPod console** (done on 10.27; about 20 minutes, most of
it the first build). The endpoint is `FAM`, id `g65qlmwz4sc02u`, on the
network volume `safe_peach_goat_volume` (EU-RO-1).

1. **Connect GitHub.** Settings → Connections → GitHub → Connect; give RunPod
   access to this repository.
2. **A network volume for the voice.** A volume ties workers to its data
   center, so it should be one that lists several 24 GB GPUs.
3. **The voice on it.** `reference_3.wav` and `reference_3.rights.json` sit
   at the top of the volume (`/workspace/` on a pod attached to it). On
   10.27 they were copied there from the pod's `/state/voices/`, and
   `sha256sum` matched the recording listeners had been hearing
   (`f5db4e3e…bb7c`). To put them on a new volume: attach it to any cheap
   pod and copy them across with `runpodctl send` / `runpodctl receive`.
   The rights record must clear all three fields (step 2 of the pod setup
   below); without it the worker refuses to speak, by design.
4. **The endpoint.** Serverless → Get started (New Endpoint once one exists)
   → Deploy from a GitHub repository → this repository, branch `Main`,
   Dockerfile path `Dockerfile.voice`, **Queue** (not Load balancer: the
   worker is `handler.py`, called through `/runsync`).

   | Setting | Value | Why |
   |---|---|---|
   | GPUs | **Previous generation**: 16 GB RTX A4500 and RTX 4000 Ada; 24 GB RTX A5000 and RTX 3090 (§651). Not 24 GB PRO (RTX 4090), RTX 2000 Ada, RTX A4000 or L4 | "Latest generation" needs a CUDA 12.8 image; this one is CUDA 12.4 with torch 2.6. The 4090 is the card Chatterbox was measured on, and at $1.34/h as an active worker it was most of a $40 day; the A4500 is about 60% of its memory bandwidth, still well above realtime, at $0.58/h. The 2000 Ada, A4000 and L4 are left out as too slow |
   | Network volume | the one from step 2 | the voice and the weights |
   | Active workers | **1** since 11.18 (§651; still one on 12.10, §847) | billed around the clock: $0.58/h × 24 ≈ $14 a day, which RunPod's bill showed (§784), ≈ $420 a month (× 730 h; list price of 11.18, not re-checked 2026-12-13). It removes the cold start for one listener at a time. Was 0 when this endpoint was made |
   | Max workers | **2** (§651; was 4) | the one always-on worker plus one flex worker, billed only while busy. FAM reads both numbers from here (§783) |
   | Idle timeout | **5 s** as last recorded (§651); ~30 s advised for flex workers (§783) | applies to flex workers only; the always-on worker never idles out. Was 180 s while every worker was flex (§329) |
   | FlashBoot | on | shorter cold starts |
   | Execution timeout | 600 s | the first job downloads the weights |
   | Container disk | 20 GB or more | the image is large |
   | Env `FAM_VOICES_DIR` | `/runpod-volume` | Serverless mounts the volume at `/runpod-volume`; the files are at its top |
   | Env `HF_HOME` | `/runpod-volume/hf` | the weights, downloaded once and kept. Since §783 the image carries its own copy and `voice_worker/start.py` points `HF_HOME` there when every file is present; this setting is then the fallback (`VOICE_WEIGHTS=volume` uses it on purpose) |

   The mode needs no variable: the image sees `RUNPOD_ENDPOINT_ID` and runs
   the handler. Deploy, and watch the **Builds** tab (10-20 minutes the first
   time).
5. **Test it there.** Endpoint → Requests, with the box holding only
   `{"input": {"warm": true}}`: on 10.27 it answered `"ready": true`,
   `"detail": "cuda, cloning reference_3.wav"` and the same
   `reference_sha256`, after a 73 s cold start. Then
   `{"input": {"text": "Testing the FAM voice."}}` answered with 1.92 s of
   24 kHz audio in 0.8 s from a warm worker.

**Once, on Render** (the `fam` service, `FAM` in the dashboard → Environment):

- Set `RUNPOD_ENDPOINT_ID` to the id and `REMOTE_VOICE_TRANSPORT=runpod`.
  `RUNPOD_API_KEY` is already there. Optionally pin the recording with
  `VOICE_REFERENCE_FINGERPRINT=f5db4e3e5c3801acd42e7fab7a4832b37fcd2bd5c784f420dc73e55ab902bb7c`
  (§176), so a wrong file on a future volume is refused rather than heard.
- Delete `REMOTE_VOICE_URL` and `RUNPOD_POD`: the ladder tries them before
  the endpoint, so while they are set the pod still speaks.
- After the redeploy, `/api/health` → `tts.remote.reachable.state` is `ok`
  and `tts.control.held.rung` is `serverless`. Play a new episode.
- **Rollback**, if it is not: put `REMOTE_VOICE_URL` back (the pod is
  untouched). Once Serverless has run a day, terminate the pod.

**After that, nothing.** RunPod rebuilds the endpoint from `Main` on every
push and rolls its workers to the new build (Builds tab; seen on 10.27). A
failed build leaves the old workers serving, and any earlier build can be
rolled back to from the same tab. The endpoint id never changes, so Render
is never edited again, and if the voice does go down the app emails
`SUPPORT_EMAIL` within minutes, daily while it lasts, and when it is back.

## Once, ever

### 1. Build and push the worker image

    docker build -f Dockerfile.voice -t <registry>/fam-voice:1 .
    docker push <registry>/fam-voice:1

### 2. Create a RunPod network volume, and put the voice on it

In the RunPod console: **Storage → Network Volume**, 20 GB is plenty, in the
region you will run workers in. Then attach it to any cheap pod once and copy
two files into it:

    scp reference_3.wav         root@<pod>:/state/voices/
    scp reference_3.rights.json root@<pod>:/state/voices/

The rights record must clear three fields, each `"yes"`:

    {"consent": "yes", "commercial_use": "yes", "synthetic_voice_cleared": "yes"}

The engine refuses to speak without both files, which is why a worker that
"has the image" still cannot talk. A cloned voice is somebody's voice, and that
stays true on rented hardware — which is also why neither file is in the image.

The volume mounts at `/state`, so the same tree does double duty: `/state/hf`
takes the Chatterbox weights on first use. **That download is most of a cold
start**, and paying it once on a volume rather than once per worker is what
makes serverless viable at all.

### 3. Create the endpoint

**Serverless → New Endpoint**, pointing at `<registry>/fam-voice:1`.

| Setting | Value | Why |
|---|---|---|
| GPU | 24 GB class (A5000, 4090, L4) | what Chatterbox was measured on |
| Network volume | the one from step 2 | weights and the voice |
| Active workers | 0 | the whole point; nothing idle is billed |
| Max workers | 1–2 | one card serves one generation at a time |
| Idle timeout | 180s | long enough that browsing before a tap, and a second episode, are warm (§329) |
| FlashBoot | on | it is what makes a warm start ~instant |
| Env | nothing | the image sees `RUNPOD_ENDPOINT_ID` and runs the handler |

Copy the **endpoint id**.

> **Current (§783):** FAM now reads Active and Max workers from the
> endpoint itself every minute, so the two settings below are only a floor
> for when RunPod cannot be read ("Scaling is the console's job", below).
> Production's `FAM` service had neither set on 12.7.

*With an active (always-on) worker:* set `REMOTE_VOICE_ACTIVE_WORKERS` on
the server to the console's Active workers (§578). FAM then sends no wake
jobs and never has more chunks in flight than active workers - otherwise
every queued chunk boots a flex worker beside the active one, billed for its
boot and idle timeout, which made one active worker cost ~$40 a day. Max
workers 1-2 and a short idle timeout (~5 s) keep any flex worker cheap.

*Letting a busy moment start flex workers (§613):* set
`REMOTE_VOICE_FLEX_WORKERS` to the console's Max workers less its Active
workers. Up to active + flex chunks are then in flight; the ones past the
active worker queue at RunPod and start a flex worker, billed per second for
its boot, the chunk and the idle timeout. Keep FlashBoot on (a cold flex
worker takes ~73 s, §329) and an idle timeout of ~30 s so one stays warm
through a busy stretch. Still no wake jobs.

*For an always-on pod instead:* deploy the same image as a Pod, set
`REMOTE_VOICE_TOKEN=<a long random string>` (the mode is derived),
expose port 8001, and use the proxy URL RunPod gives you as
`REMOTE_VOICE_URL`.

**Two things about that pod are the whole of what goes wrong** (PROBLEMS.md
§78), and neither is visible from the app's side:

* **The mode used to be a variable, and forgetting it is what broke this.**
  The image defaulted to `serverless`, which runs `handler.py` and opens *no
  port at all* - so the proxy URL answered 404 on every path, including
  `/health`, and the app's log read exactly like a worker with a missing
  route. `voice_worker/start.py` now derives it: `RUNPOD_ENDPOINT_ID` means a
  Serverless worker, `RUNPOD_POD_ID` alone means a pod and a port, and
  `VOICE_WORKER_MODE` overrides both. **An image built before that change
  still needs `VOICE_WORKER_MODE=http` on a pod**, and the first line of the
  pod's log now says which half is running and why.
* **The port in the proxy URL must be the port the worker listens on.** The
  container serves `${PORT:-8001}`, so a pod exposing 8002 needs `PORT=8002`
  in its environment as well. `https://<pod>-8002.proxy.runpod.net` with
  uvicorn on 8001 is a 404 from RunPod's proxy, not from the worker.

## The address is found, not typed

Everything above is the *once, ever* setup. What made this a day of work each
time was not the setup - it was that every later change on RunPod needed a
human to put two systems back into agreement:

    pod migrates -> its address changes -> Render still points at the old one
    -> 404 mid-episode -> read logs, edit a dashboard, redeploy

`voice_control.py` removes the humans from all but the first arrow. It walks a
**ladder** - one definition, in `voice_control.ladder()`, which the runtime,
`/api/health`, the startup log and `tools/voice_doctor.py` all read rather than
keeping copies of:

| | Rung | What it is | Survives |
|---|---|---|---|
| 1 | `pinned` | `REMOTE_VOICE_URL` | nothing - it is a fact written down twice |
| 2 | `registered` | a worker that said where it is | a pod being replaced |
| 3 | `runpod-pod` | pods on the account, matched by **name**, resolved through RunPod's API | a pod being recreated, and a worker that cannot reach us |
| 4 | `serverless` | `RUNPOD_ENDPOINT_ID` | everything; it is cold, not absent |

A rung is used because a real call to it came back correct - a worker's
`/health`, or RunPod's own endpoint health - and that answer is held for
`VOICE_VERIFY_TTL`, so **the synth path pays nothing** on a healthy deployment.
`supervise_forever()` re-checks on a timer, so a pod that died at 3am is known
at 3am and the switch has already happened by the time somebody asks for an
episode.

**Failing over is not falling back.** Every rung is the same `Dockerfile.voice`
image, the same weights and the same `reference_3.wav`; a candidate whose
`/health` reports a sample rate this app has not already written into the
stream header is *refused* rather than used. The same recording is no longer assumed
(PROBLEMS.md §176): each worker reports the `reference_sha256` it clones, its
`weights_revision` and its `chatterbox_version`, and with
`VOICE_REFERENCE_FINGERPRINT` set (the value `tools/pack_for_pod.py` prints) a worker
holding any other recording is refused too - set it on the pod as well and the
worker fails its own boot check instead of speaking in another voice. What moves is the address. When no
rung can speak the episode fails with the reason attached, exactly as before -
and every switch is recorded, on `/api/health` and in the log, because §109's
rule holds here too: never fall back silently.

### The rung that makes a replaced pod free: the worker registers itself

Only the pod can know where it is. RunPod puts its id in `RUNPOD_POD_ID` inside
the container and fronts each exposed port at
`https://<pod id>-<port>.proxy.runpod.net`, so the address is derivable there
and guessable nowhere else. Three variables on the pod, and it introduces
itself on boot and every minute after:

    FAM_APP_URL=https://<your Render service>
    VOICE_REGISTRY_TOKEN=<the same long random string the app has>
    PUBLIC_WORKER_URL=<only off RunPod>

and one on the app:

    VOICE_REGISTRY_TOKEN=<the same string>

**Unset means registration is refused, not open.** An endpoint that accepts
"the voice is at this URL" from anybody redirects every script FAM writes to a
machine of their choosing, and it would look exactly like the feature working.
A registration is also only ever a *claim*: it makes a candidate, and the
candidate is verified with a real call before a listener is sent to it.

A registration expires (`VOICE_REGISTRY_TTL`, five missed heartbeats), which is
what makes a pod that was destroyed stop being offered without anything having
to notice that it died.

### The proxy URL is a browser address, not an API one

**Read this before anything else if the pod is healthy and the app cannot
reach it.** `https://<pod>-<port>.proxy.runpod.net` is fronted by Cloudflare.
It serves a person opening it in a tab and it **refuses server-to-server
requests from datacentre ranges with a 403**, so the same `/health` can be
200 in your browser and 403 from Render with nothing wrong on either machine
(PROBLEMS.md §117). The app says so in as many words now rather than
reporting the worker's own 403:

    HTTP 403 from https://<pod>-8002.proxy.runpod.net. This is the proxy edge
    in front of the pod, not the worker: RunPod fronts a pod's HTTP port with
    Cloudflare, which serves a browser and refuses a server.

The way out is the pod's **direct TCP address**, which nothing fronts. Three
steps, and the third is the one that keeps it true across a migration:

1. On the pod, expose the worker's port (8001, or whatever `VOICE_WORKER_PORT`
   says) as a **TCP** port as well as an HTTP one. RunPod maps it to a public
   IP and a port of its choosing and publishes both inside the container as
   `RUNPOD_PUBLIC_IP` and `RUNPOD_TCP_PORT_<port>`.
2. On the app, set **`VOICE_ALLOW_PLAIN_HTTP=1`**. A raw TCP port has no
   certificate, so the bearer token and the script cross it in clear. That is
   a real cost and it is why this is a variable rather than a default: decide
   it, do not discover it. `REMOTE_VOICE_TOKEN` still has to match, and the
   address is still verified with a real call before anybody is sent to it.
   `/api/health` reports `plain_http` as `allowed` or `refused`.
3. Do **not** paste the address into `REMOTE_VOICE_URL`. It changes on every
   pod, which is the whole of §112. Let it be found: either the worker
   announces it (`FAM_APP_URL` + `VOICE_REGISTRY_TOKEN` on the pod), or the
   app asks RunPod for it (`RUNPOD_POD` + `RUNPOD_API_KEY`). Both produce the
   direct address in preference to the proxy, and both keep working when the
   pod is replaced.

The proxy stays on the ladder underneath it. Failing over is not falling
back: it is the same worker image, and a pod whose TCP port is firewalled
must still be reachable.

### On a pod that runs more than the voice, say which port is the voice

**Read this if the app is probing a proxy URL and getting a 404.** A 404 from
`https://<pod>-<port>.proxy.runpod.net/health` on such a pod usually does not
mean the worker is broken. It means the address reached **something else the
pod runs**, because the proxy fronts one private port and FAM was looking at
the wrong one (PROBLEMS.md §120).

This project's own pod is the case: FAM on 8001, Chatterbox on 8002. So

    VOICE_WORKER_PORT=8002      # on the app

and the discovery rungs look for 8002 in both the pod's HTTP ports and its
TCP mappings. Unset, it defaults to 8001 — right for a pod running only the
worker, and the app's own port on a pod running both. FAM will not substitute
another port for the one you name: a configured port the pod does not expose
over HTTP yields no candidate and a line in the log saying so, rather than an
address that answers and is not the voice.

Both discovery rungs need it, and neither can find it out: only the worker
knows which port it bound. **A worker that registers itself does not need this
setting at all** — it announces the port it is actually listening on. Set
`FAM_APP_URL` and `VOICE_REGISTRY_TOKEN` on the pod and the question goes
away.

### The port a worker announces is the port it is listening on

`register.port()` reads `VOICE_WORKER_PORT`, then the `--port` the process was
started with, then `PORT`, then 8001. `PORT` alone was wrong the moment a
container ran more than the worker: this project's pod runs the app on 8001
and the voice on 8002, so the worker announced the *app's* address and the
app health-checked a web service looking for a voice. The pod's boot log now
prints both the port it serves and the address it will announce, so the
question is answered from RunPod's console without a probe.

### Or, with nothing on the pod at all

    RUNPOD_POD=fam-voice          # the pod's NAME, not its id
    RUNPOD_API_KEY=...            # already set for the serverless transport

FAM asks RunPod where that pod is and builds the proxy URL itself. Matched on
name because a pod that is destroyed and recreated from the same template keeps
its name and loses its id - and a pod that is *stopped* is reported as such
rather than skipped in silence. That note used to disambiguate a schedule from
a fault; since the schedule was removed (§118) it does something simpler and
more useful: nothing stops this pod on purpose any more, so a pod found and
not running is **always** something to act on.

### One command when something is wrong

    python tools/voice_doctor.py            # the whole chain, on one screen
    python tools/voice_doctor.py --speak    # and make it produce real audio
    python tools/voice_doctor.py --json     # for a script or a CI step

It asks every question in the chain, in order - what this app is configured to
do, how it will look for a worker, what that search finds, whether each
candidate is really there, which build is answering, and whether it can
actually speak - and prints the fix beside each failure. Exit 0 speaking, 1
found but unable, 2 nothing found, 3 not configured for a remote voice.

The line it exists to print is this one:

    ! REMOTE_VOICE_URL names https://old-8001.proxy.runpod.net, but the worker
      that is announcing itself is at https://new-8001.proxy.runpod.net

### There is no schedule; the pod runs continuously

There was one - `.github/workflows/runpod-schedule.yml`, starting the pod at
08:00 and stopping it at 23:00 - and it is **deleted**, at the owner's
direction (§118). Nothing in this repository now starts, stops or resizes a
pod. The voice is expected to be up at all times, and that is a decision
about cost, not an accident: a GPU billed by the hour is billed for the
hours nobody is listening too.

Deleted rather than disabled, on the reasoning this project has paid for
three times (Piper, the cold open, the makeshift sign-up form): a workflow
left in place with its schedule commented out is one somebody re-enables by
accident, and the failure - the voice going away at 23:00 for reasons nobody
remembers - is the kind that costs a day.

What this buys back, beyond the hours: **`EXITED` now means something.** While
the schedule existed, a stopped pod was ambiguous between a clock and a
fault, which is why the ladder records one rather than skipping it. With no
schedule, a pod that is found and not running is always a fault - RunPod
evicted it, the account ran out, or somebody stopped it by hand - and the
note that names it is a diagnosis rather than a disambiguation.

### Hearing it back (§325)

A request may carry `"hear": true`. The worker then also runs a phoneme
recogniser (`voice_worker/hearing.py`, `facebook/wav2vec2-lv-60-espeak-cv-ft`,
Apache-2.0) over the audio it just made and answers `heard` (IPA, a space
between phones) beside the audio, or `heard_error` saying why it could not.
Only /admin's round trip sends it; an episode's chunks never do, and the
recogniser is not loaded until the first request that does. Its weights
(~1.2 GB) download once into `HF_HOME` - on Serverless the network volume,
inside the 600 s execution timeout - and stay resident, ~1.3 GB of the card.
`VOICE_HEARING_MODEL` on the endpoint swaps in another CTC-over-IPA model.
A worker built before this ignores the field; the app says "rebuild" rather
than guessing. Nothing to set on Render.

### And the image builds itself

`.github/workflows/voice-worker.yml` checks that the two halves still agree
about the contract on every push that touches the worker, and builds and
pushes `Dockerfile.voice` to GHCR tagged with the commit. The build is opt-in
(`BUILD_VOICE_IMAGE=true`, or one click in the Actions tab) because a CUDA
image is ~10 GB.

It deliberately does **not** deploy. A workflow that can replace the running
voice on a push is a workflow that can take the voice down on a typo.

## When it answers 404

    POST https://<pod>-8002.proxy.runpod.net/synth -> 404 Not Found
    remote voice synth returned HTTP 404

A 404 means nothing was home at that address, and it cannot say which half of
the address was wrong. One command answers it, from anywhere that can reach the
pod:

    REMOTE_VOICE_TOKEN=... python tools/probe_remote_voice.py \
        --url https://<pod>-<port>.proxy.runpod.net

It asks `/health`, prints **every route the running image serves** from
`/openapi.json` - which is the authority on the route name, not this repo,
since the image may be a different version of it - and then makes it speak.
Exit 0 only when real audio came back. The three outcomes:

| What it prints | What is wrong | Fix |
|---|---|---|
| `POST /synth 200: ... bytes` | nothing; the voice works | - |
| routes listed, but no `/synth` | the image serves a different route | rebuild from `Dockerfile.voice`; the app retries at the route the worker names, at the cost of one extra request per chunk |
| `Nothing at ... is a FAM voice worker` | wrong port, or an old image running the serverless handler | set `PORT` to the exposed port; rebuild from `Dockerfile.voice`, or set `VOICE_WORKER_MODE=http` on the pod |

The pod's own log now names both facts at boot, so the same question can be
answered from RunPod's console without a probe:

    voice_worker serving on port 8001: GET /health, POST /synth, ...

### 4. Point Render at it

`render.yaml` already declares these; set the two `sync: false` values in the
Render dashboard (**Environment**):

    VOICE_BACKEND=remote
    REMOTE_VOICE_TRANSPORT=runpod
    RUNPOD_ENDPOINT_ID=<from step 3>
    RUNPOD_API_KEY=<a RunPod API key>
    REMOTE_VOICE_SAMPLE_RATE=24000

And, so that this is the last time an address is typed anywhere:

    RUNPOD_POD=<the pod's name>      # or VOICE_REGISTRY_TOKEN, or both
    VOICE_REGISTRY_TOKEN=<a long random string, also set on the pod>

`RUNPOD_API_KEY` goes through the same credential chain as everything else, so
`FAM_SECRETS` works instead and is better: rotating the key stops being an edit
to a dashboard. See `CREDENTIALS.md`.

Saving the settings deploys the service. (Production no longer redeploys on
push: since §762 it is deployed by hand, Render → `FAM` → Manual Deploy.
`fam-worker` copies these settings from `FAM` through `render-worker.yaml`;
a voice setting added to `FAM` must be added there too.)

## Before you trust it

    python tools/demo_preflight.py     # names which of the four are missing
    python verify_voice.py             # actually synthesises

`verify_voice.py` is the one that matters, because it performs the real action
rather than confirming a variable is set — the distinction PROBLEMS.md §52 is
about. From the Render service, `GET /api/health` reports the same thing:

    "tts": {
      "backend": "remote",
      "selected": "remote",
      "interim": false,
      "remote": {
        "configured": true,
        "transport": "runpod",
        "endpoint": "https://api.runpod.ai/v2/<id>",
        "reachable": {"state": "ok", "latency_seconds": 2.1}
      }
    }

**`configured` and `reachable` are different questions and are reported
separately.** `configured: true, reachable: unknown` means nothing has ever
actually spoken; `reachable: failed` carries the reason. A health check that
only read configuration would answer the cheaper question and say OK.

And `configured` means **a rung of the ladder is configured**, not that an
address was typed into this environment. A deployment whose only setting is
`VOICE_REGISTRY_TOKEN` is a configured deployment, and `interim` is `false`
on it: the app has a way to find a worker, and whether one is answering is
the `reachable` half. That was not true until PROBLEMS.md §119 — the engine
asked whether an address was *set*, so the shape this page documents served a
placeholder tone however healthy the pod was.

### If the app says no worker could be found

    voice supervisor: no voice worker could be found. Configured rungs:
    registered.

That sentence means the ladder was walked and nothing answered. Read the log
for the line above it, because **a worker that is turned away now says so on
this side too**:

    voice worker registration refused from http://69.30.85.x:41234:
      ... is not https; ... VOICE_ALLOW_PLAIN_HTTP=1 permits it deliberately
    voice worker registration refused: the bearer token presented does not
      match this app's VOICE_REGISTRY_TOKEN.

Either line means the pod is alive and talking to the right service, and the
fix is one variable. **No such line, repeating every supervisor interval,
means nothing is knocking at all** — the pod is not running, or it has no
`FAM_APP_URL`, or that URL is not this service. One pass finding nothing
immediately after a redeploy is normal and not a fault: the registry is on
the disk like every other database, and a live pod re-registers on its next
heartbeat.

## Faster on the same card (§446)

`chatterbox_speed.py` runs the same voice settings and the same seeded draws
through a loop without the work Chatterbox 0.1.7's own loop throws away
(every layer's attention maps on every token, which forces eager attention,
and a CPU wait after every token). It is **off** until a card has measured it.
To try it:

1. On a Pod with the same image and the voice volume (as for `verify_voice.py`):

        python tools/bench_voice_speed.py --save /workspace/speed
        CHATTERBOX_FAST=1 python verify_voice.py --fingerprint

   The bench reports whether each sentence drew identical speech tokens, the
   speed-up on the token stage and the whole chunk's realtime factor, and
   writes stock/fast pairs to listen to. Then `--bf16` and `--compile`.
2. If the fingerprint passes and the pairs sound the same, set on the
   **endpoint** (Manage → Edit Endpoint → Environment variables), not on Render:
   `CHATTERBOX_FAST=1`; with `--compile` measured too, `CHATTERBOX_COMPILE=1`
   and `TORCHINDUCTOR_CACHE_DIR=/runpod-volume/inductor` (so a cold worker
   loads the compiled code instead of compiling for 20-60 s); with `--bf16`
   listened to, `CHATTERBOX_BF16=1`.
3. Each worker reports its path under `speed` in its identity, so a change in
   the voice can be traced to the workers that had it on. Then measure the
   realtime factor again and set `SYNTHESIS_REALTIME_FACTOR` on Render.

## Scaling is the console's job (§783)

FAM reads the endpoint's **Active workers** (`workersMin`) and **Max
workers** (`workersMax`) from RunPod every voice supervisor beat (60 s),
with the key it already holds. While that read is believed, they replace
`REMOTE_VOICE_ACTIVE_WORKERS` and `REMOTE_VOICE_FLEX_WORKERS`: chunks in
flight are Max workers, capped by `REMOTE_VOICE_CONCURRENCY` (4). So to scale
the voice, change the console and nothing else; FAM follows within a minute.
If RunPod cannot be read for ten minutes the two settings are used again, so
keep them roughly right as a floor. `/api/health` → `tts.remote.workers`
says which one is in force and names any disagreement;
`REMOTE_VOICE_WORKERS_FROM_RUNPOD=0` goes back to the settings. FAM never
writes to the endpoint (§118).

When to change the console is on `/admin` → **The voice GPU, hours worked a
day**: hours the card worked for listeners and in the background, cards busy
on average, the peak at once, start waits and slow starts, and one sentence
on the always-on workers. Add one when listeners need about 16 hours a day
more than the always-on workers give (past that an always-on worker is
cheaper than flex for the same work); background voicing never counts
towards one, because it only uses an always-on worker nobody needed.

## A pod for the steady voice, the endpoint for overflow (§784)

Built, **off** (`REMOTE_VOICE_HYBRID=0`). An always-on worker on the
endpoint is billed at the endpoint's hourly price ($0.58/h for the 16 GB
class, ~$14 a day, which is what RunPod's billing showed); the same card as a
pod is $0.25-0.28/h. With the switch on, the pod the ladder finds (pinned
`REMOTE_VOICE_URL` or registered) is the always-on card and the endpoint,
set to **Active workers 0**, only takes a listener's chunk when the pod is
busy and either an endpoint worker is idle and the pod is more than
`HYBRID_OVERFLOW_SECONDS` (1 s) away, or the pod's queue is longer than a
cold start (measured from recent slow starts, else
`HYBRID_COLD_START_SECONDS`, 73). Background voicing (§610, §614) never
leaves the pod; no wake job is sent while the pod is up; a pod that fails
is the ordinary failover, so the endpoint carries everything until the pod
is back. `/api/health` → `tts.remote.lanes` and `/admin`'s GPU panel (pod
hours, endpoint hours, overflows) show it working.

The steps, in order, and the rollback are in
`docs/operations/HYBRID_VOICE_PLAN.md`. Do not set the endpoint to Active 0
before the pod is verified on `/api/health`. On 2026-12-05 no RTX 4000 Ada,
A4500, A4000 or A5000 pod had capacity in any region; the switch waits for
one.

## Flex workers that start fast (§783)

A flex worker is only worth having if it starts in seconds; a chunk waiting
on a ~73 s cold boot (§329) is a listener hearing silence. Three things, the
first two in the console:

1. **FlashBoot on** (Edit Endpoint). RunPod keeps a recently stopped worker's
   state and restores it rather than booting it from nothing; the worker
   already loads the model and speaks a warm-up line before taking a job
   (`voice_worker/handler.py`), so a restored worker is ready at once.
2. **Idle timeout ~30 s** for flex workers, so one stays up through a busy
   stretch without billing minutes after it. (The always-on worker has no
   idle timeout.)
3. **The weights are in the image.** `Dockerfile.voice` downloads the five
   Chatterbox files and the hearing model at build time
   (`voice_worker/weights.py --bake /opt/hf`), and the worker reads them from
   local disk with `HF_HUB_OFFLINE=1`: no question to Hugging Face and no
   ~3 GB read over the network volume on a boot. It also pins them - every
   worker from one build speaks with the same files. The **volume is still
   needed** for the reference recordings and their rights records, which
   never go into an image. The worker's identity says `weights_from: image`
   (or `volume`, with the reason in the first lines of its log).
   `VOICE_WEIGHTS=volume` on the endpoint reads the volume's copy as before;
   building with `--build-arg BAKE_WEIGHTS=0` makes the old image.
   `--build-arg VOICE_TRANSCRIBER=openai/whisper-small.en` adds the words
   recogniser the take gate reads (§978, about 1 GB); without it the gate
   judges sound alone. For RunPod's own build, change the ARG's default.

   **The first build after this is a change of weights**, if `main` has
   moved since the volume's copy was downloaded. Before the first listener
   hears it, on a pod with the new image: `python verify_voice.py
   --fingerprint`, and compare the worker's `weights_revision` with the old
   one on `/api/health`. To keep exactly the old files, build with
   `--build-arg WEIGHTS_REVISION=<the old weights_revision>`.

   The image is ~4 GB larger. The first worker on a host after a new build
   pulls it (minutes, as before - "A fresh build" below); after that the
   host has it cached.

## The cold start, and what is done about it

A serverless worker at zero pays container boot plus a ~10s model load before
its first word. That is exactly the wait the one-sentence spec refuses.

It is answered the way CLAUDE.md says to answer latency — **by starting
earlier, not by filling the gap**. When a request arrives, `app.py` fires
`remote_voice.wake()`: a throwaway job that boots a worker and loads the model,
sent *before Claude has written a word*. The script takes several seconds to
write, and the worker boots during them.

A browse tile's script is written before the tap, so that wake has nothing
to hide behind there. The same wake is therefore also sent when the app opens
(`/api/auth/me`, for an account that may play, never a guest; PROBLEMS.md
§329), which is the earliest a listener is known to be here, and again when
it returns to the foreground (`POST /api/voice/wake`).

The wake is a hint, not a mechanism. It never raises, never blocks, and never
delays a request; a miss costs only the cold start it was trying to hide. It
also will not stampede — a worker that is already booting does not boot faster
for being asked twice.

If measurement says the wake is not covering it, in order of preference:

1. **Raise the idle timeout.** The cheapest fix by far: it only bills while a
   worker is up, and a listener who plays two episodes gets the second warm.
   Raised from 60 s to 180 s with the wake on open (PROBLEMS.md §329).
2. **One active worker.** This is a pod wearing a different hat — it is
   billed continuously — so price it as one. In place around the clock since
   11.18 (§651); the hybrid plan (§784, below) is the cheaper way to keep it.
3. **Switch to `REMOTE_VOICE_TRANSPORT=http`.** At that point you are paying
   for an always-on card and should compare against `Dockerfile.gpu` directly.

Since §497 the app waits for a cold worker instead of giving up at 45 s: once
the script is handed over it waits `REMOTE_VOICE_TIMEOUT` (from
`/api/progress`'s `voice_wait`). Every episode request sends its own wake, and
a chunk nobody will hear is cancelled (`/cancel/{id}`), so an abandoned
attempt no longer runs in front of the retry.

### When episodes stall at "Generating the audio"

What to check in the RunPod console (runpod.io → **Serverless** → the FAM
voice endpoint), in this order:

1. **Active workers and idle timeout.** Endpoint → **Manage** → **Edit
   Endpoint**. With an always-on worker (Active workers 1, §651) a single
   listener never meets a cold start, and the idle timeout only decides how
   long a flex worker stays up after an overlap: 5 s as last recorded,
   ~30 s advised (§783). With Active workers 0 it should read **180**
   seconds (§329): at 5 (RunPod's default), the worker the app-open wake
   boots shuts down seconds after it loads, and almost every episode meets a
   cold one. Save; it takes effect for the next worker.
2. **Whether jobs wait for a worker.** Endpoint → **Requests**. Open a
   recent job: *Delay Time* is time in the queue (the cold start), *Execution
   Time* is the speaking. A delay of 60-90 s means a normal cold start; several
   minutes means no worker could start (step 3). Jobs marked **CANCELLED**
   are ones the app dropped because nobody was waiting any more (§497).
3. **GPU supply.** Endpoint → **Workers**. Workers shown as *Throttled*, or
   none starting while jobs are queued, mean no card of the chosen types is
   free in the network volume's data center - the volume pins every worker
   there. Edit Endpoint → *GPU Configuration*: more than one GPU type should
   be ticked - the owner's set is 16 GB RTX A4500 and RTX 4000 Ada, 24 GB RTX
   A5000 and RTX 3090 (§651), not the RTX 4090 ($1.34/h on 11.18). Worker
   priority is Availability, so the ticked cards are a set, not an order.
   Storage → the network volume shows which data center it is in; a volume
   in a busier one is the longer fix.
4. **A fresh build.** Endpoint → **Builds**. RunPod rebuilds the image on
   every push to `Main`; the first worker after a new build pulls the whole
   image, which is minutes, not 73 s. Several stalls right after a merge are
   this, and they stop once one worker has booted on the new build.
5. **FlashBoot and max workers.** Edit Endpoint: *FlashBoot* **on**; *Max
   Workers* **2** as last recorded (§651; one card speaks one chunk at a
   time, and the app sends at most Max workers chunks at once, capped by
   `REMOTE_VOICE_CONCURRENCY`, 4). `/api/health` → `tts.remote.workers`
   shows the numbers FAM read (`runpod_min`, `runpod_max`).
6. **Execution timeout.** Edit Endpoint → *Execution Timeout* **600** s, so
   a first job that downloads the weights is not killed.

Then, on FAM's side, `/api/health` → `tts.remote.reachable` should be `ok`
and `tts.control.held.rung` `serverless`; `/admin` lists any voice failures.

## How it sounds: the settings, and the notes it sometimes sings

**Expression.** Exaggeration and cfg weight are two of the six numbers in
`tts.CHATTERBOX_GENERATION`, held by the worker: 0.7 and 0.35 since 12.10
(§854), after Lively (0.75 / 0.3, §812) was "a little too excited". Every
voice and category reads at them. `/admin` → **How much feeling** is a
listening trial within `tts.GENERATION_BOUNDS`; an episode never asks for
other values. `VOICE_REGISTER` (§792, a livelier reading for sport and
entertainment) stays off. A change reaches listeners when RunPod rebuilds
from `Main`; then `python verify_voice.py --fingerprint` and /admin's
**Hear every name**. Kept audio plays as it was voiced.

**A sung note after the words** (§856, §879). Chatterbox 0.1.7 has nothing
that ends its speech when the words are done, and sometimes runs on into a
held, high vowel. `squeal.py` finds the longest run of voiced, nearly pure
tone (`TONAL` 0.9) at least `PITCH_RATIO` (1.7) times the chunk's own
speaking pitch and `MIN_SECONDS` (0.2 s) long, including a note broken by
short gaps (a strict core of `CORE_SECONDS`, 0.08 s, grown through frames at
least `LOOSE`, 0.6, tonal, across breaks up to `GAP_SECONDS`, 0.1 s; §879).
`ChatterboxEngine._retake_if_squealed` takes such a chunk again from a
second seed and keeps the cleaner take; if both sing, the note is replaced
by silence of the same length, so nothing is said in its place and the
captions stay measured. One retake at most; it never raises.
`CHATTERBOX_SQUEAL_RETAKE=0`, on the endpoint, turns it off. Each catch is
logged on the worker (`sang a held note`); an HTTP worker's `/health` also
counts `squeal_retakes` and `squeals_silenced` (a Serverless worker has no
`/health` to read, so its log is the record). A written sound - a line that
is only "Hmm." - is a different fault, removed before the voice by
`script_generator.drop_sounds` on the server (§879).

The thresholds come from two phone recordings, not the worker's own output
(§856): watch the log after a rebuild. If notes keep coming at 0.7 / 0.35,
the settings are what to revisit with the owner, not the thresholds.

## What this does *not* do

**No fallback, ever.** A remote voice that fails raises with the reason
attached — it never becomes a local engine, a different voice, or silence. That
is PROBLEMS.md §61's second guard, re-added by hand as it said to. When nothing
can speak the honest states are still exactly two: Chatterbox speaks, or a
placeholder tone plays and everything says so.

**It is never the default.** `VOICE_BACKEND` defaults to `chatterbox` and
nothing auto-detects. Merely having a RunPod key in the environment does not
make a rented GPU what every listener gets — §61's first guard, which is how
WellSaid silently became the default voice on every machine without Piper.

**Nothing here starts, stops, resizes or pays for a pod.** `RUNPOD_PRODUCTION.md`
said that and it is now true without exception: the one workflow that started
and stopped one is deleted (§118), and the pod runs continuously. What *is*
automatic is the **address**: FAM finds the worker wherever RunPod put it,
verifies it before using it, and switches when it stops answering. Which
machine exists, and what it costs, is still a decision somebody makes - and
with no schedule, that decision is now made once in RunPod's console rather
than twice a day by a clock.

**Bandwidth is unchanged and still the thing that bites at scale**: 2.88 MB/min
per listener of 16-bit mono PCM at Chatterbox's 24,000 Hz (24,000 × 2 × 60
bytes; the 2.65 once written here was 22,050 Hz). Opus is the fix and is
compatible with the no-audio-files rule — compression is fine, writing a
*file* is not. Kept audio is already Opus at 24 kbps (`[no-audio-files]`).

## Going back to a single GPU box

Unset `VOICE_BACKEND` (or set it to `chatterbox`) and deploy `Dockerfile.gpu`
as `DEPLOY.md` describes. That is the whole procedure. Nothing about the
in-process path was removed, deprecated or altered to make room for this:
`Dockerfile.gpu`, `RUNPOD_PRODUCTION.md`, `tools/pack_for_pod.py`,
`tools/pod_production_test.sh`, `requirements-chatterbox.txt` and
`ChatterboxEngine` itself are all untouched, and
`tests/test_remote_voice.py::test_the_remote_voice_is_not_reachable_without_being_asked_for`
fails if the default ever drifts away from them.

This is a deliberate exception to the project's usual habit of deleting a thing
rather than switching it off. That rule exists for things that should not come
back — the cold open, Piper, WellSaid. A card of your own is where this is
going, so here the knob **is** the point.
