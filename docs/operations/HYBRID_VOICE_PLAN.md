# Plan: a pod for the steady voice, the endpoint for the busy moments

| | |
|---|---|
| **Status** | **Built, off** (§784, `REMOTE_VOICE_HYBRID=0`; nothing in PROBLEMS.md up to §888 switches it on). The owner said yes on 2026-12-05; it is switched on the day a $0.25-0.28/h pod has capacity |
| **Written** | 2026-12-05, after §783. Checked against the code 2026-12-13 |
| **Saves** | about **$7-8 a day ($216-238 a month)** for each always-on card: 24 h × ($0.58 - $0.28 to $0.25), at the prices the console showed on 12.5 (list prices, not re-checked 2026-12-13) |
| **Size** | one session of code; about an hour in the RunPod console and on Render |

## The idea in one paragraph

Since §578 the endpoint `FAM` keeps one **always-on worker**, billed by the
hour at the endpoint's price ($0.58/h for the 16 GB class, ~$14 a day).
The same card rented as a **pod** is $0.25/h (~$6 a day). An always-on card
is busy or idle either way, so for that card the endpoint's premium buys
almost nothing: per-second billing, scaling and a queue only matter for
the *extra* workers. So: run the always-on card as a **pod**, set the
endpoint's Active workers to **0**, and keep the endpoint only for
**overflow** - chunks the pod cannot take in time, billed per second, as
flex workers are today.

**The saving does not depend on traffic.** It comes from swapping the card
you already pay for around the clock, not from using less GPU. Traffic only
decides how many always-on cards you need (`/admin` → *The voice GPU, hours
worked a day*).

## What the owner is agreeing to

1. **It narrows §318 and the standing instruction** ("nothing about the
   voice should need doing by hand", `docs/operations/05_RUNPOD.md`). A pod
   is not rebuilt from `Main` by itself and is not replaced when its machine
   dies. FAM fails over to the endpoint the moment the pod stops answering
   and emails you (both exist today), but bringing the pod back - and
   updating its image after a voice change - is a hand step. Expect a few
   times a year.
2. **The pod is reached over plain HTTP** on its direct TCP port
   (`VOICE_ALLOW_PLAIN_HTTP=1`, §117): RunPod's HTTPS proxy is behind
   Cloudflare and refuses Render with a 403. The worker still requires its
   bearer token; the text of each sentence travels unencrypted between Render
   and RunPod.
3. **While the pod is down, every chunk goes to the endpoint at flex prices
   with cold starts**, until it is back. FAM will not raise the endpoint's
   Active workers for you (it never writes to RunPod, §118); if an outage
   will last, set Active workers to 1 in the console by hand.

## How FAM would route a chunk

Two lanes, one voice: the **pod** (base) and the **endpoint** (overflow).
Same image build, same weights (baked since §783), same reference
recording, checked by `VOICE_REFERENCE_FINGERPRINT` on both - failing over
is still not falling back.

For each chunk, in order:

1. **Background chunks** (voiced ahead, §610; held episodes finished after
   the listener left, §614) go to the **pod only**, and wait for it. They
   never cost an endpoint second.
2. **A listener's chunk takes the pod if it is free.** The pod serves one
   chunk at a time, earliest deadline first (§609's gate, unchanged).
3. **Otherwise it overflows to the endpoint only when that is faster**:
   - the endpoint has an **idle** worker right now (its `/health`, a free
     read, believed for 5 s) and the pod's queue would make this chunk wait
     more than `HYBRID_OVERFLOW_SECONDS` (default 1 s); or
   - no worker is idle, but the pod's queue is longer than a **cold start**
     (the median `delayTime` of recent slow starts in `gpu_busy`, ~73 s
     before §783's baked weights). Usually that means: wait for the pod.
4. **The pod does not answer** → the existing failover: the chunk is retried
   on the endpoint, the pod is demoted, the supervisor alerts and emails.

No wake jobs while the pod is healthy (today's wake on app open, §329, would
otherwise boot an endpoint worker nobody needs). They resume when the pod
is down.

## The code (one session; tests need no key or GPU)

| Piece | Where | What |
|---|---|---|
| The switch | `config.py`, `.env.example` | `REMOTE_VOICE_HYBRID` (default 0), `HYBRID_OVERFLOW_SECONDS` (1.0) |
| Two lanes held at once | `voice_control.py` | `base()` = the pod rungs (pinned, registered, pod by name); `overflow()` = the serverless rung. The supervisor verifies both each beat. Today it holds one address and only fails over |
| The routing | new `voice_lanes.py` | the decision above, one function, given the pod's queue, the endpoint's idle count and the cold-start estimate; every overflow recorded with its reason |
| Synth | `remote_voice.py` | `synth` asks `voice_lanes` which endpoint; the pod lane has its own one-at-a-time gate; `wake()` sends nothing while the pod is healthy |
| Voicing ahead | `voice_ahead.py` | `always_on` true because of the pod; its chunks pinned to the pod lane; the RunPod idle check skipped (it guards the endpoint, which no longer voices ahead) |
| Worker counts | `runpod_endpoint.py` | unchanged: with Active 0, flex = Max workers, read from the console |
| The panel | `gpu_busy.py`, `admin_ui/tracker.html` | a `lane` column: pod hours vs endpoint hours per day, overflows and why, and the advice: "the pod was busy 20 h a day for listeners - a second pod" |
| Health | `/api/health` → `tts.remote.lanes` | both addresses, which is held, the last overflow and its reason |
| Same voice on both | `remote_voice._refuse_other_voice` | as built: every reply from either lane names the recording it cloned, and one that names another is refused (§333). A comparison of the two workers' `weights_revision` was not built - the endpoint's free health read does not carry it |
| Docs and rules | `REMOTE_VOICE.md`, `docs/operations/05_RUNPOD.md`, a Current note at `[voice-address-discovered]`, PROBLEMS.md | |

Tests: a free pod takes a listener's chunk; a busy pod overflows only to an
idle endpoint worker or past the cold-start estimate; background never
overflows; a pod failure fails over and alerts; no wake while the pod is up;
mismatched weights refused; `REMOTE_VOICE_HYBRID=0` is today's behaviour
exactly.

## The console and Render (the owner, once; ~1 hour)

In this order, so the voice never has fewer cards than it has now.

**1. An image a pod can pull.** The endpoint's image is built inside RunPod
and a pod cannot use it. In GitHub → Actions → *voice-worker* → **Run
workflow** builds `Dockerfile.voice` (with the baked weights) and pushes
`ghcr.io/tjweingart-byte/fam/fam-voice:<commit>`. The package is private, so
in RunPod → Settings → **Container Registry Auth**, add `ghcr.io` with your
GitHub user and a token that has `read:packages`.

**2. The pod.** Pods → Deploy:
- **GPU: RTX A4500** (or RTX 4000 Ada), **On-Demand**, not Spot. Any region
  with capacity, nearest Render's (Oregon) first: a pod needs **no network
  volume** now that the weights are in the image, so it is not tied to
  EU-RO-1.
- **Image:** the GHCR tag from step 1, with the registry credential.
- **Volume disk** (the pod's own, at `/workspace`): 5 GB. **Container disk**:
  30 GB.
- **Expose TCP port** `8002`. **Environment**: `PORT=8002`,
  `FAM_VOICES_DIR=/workspace`, `REMOTE_VOICE_TOKEN=<long random>`,
  `VOICE_REGISTRY_TOKEN=<the same value as Render's>`,
  `FAM_APP_URL=<the app's URL>`.
- When it runs, copy the voice onto its own disk once (the rights record
  never goes into an image):
  `scp -P <port> reference_3.wav reference_3.rights.json root@<ip>:/workspace/`
  then restart the pod.

**3. Render** (`FAM` → Environment): `REMOTE_VOICE_HYBRID=1`,
`VOICE_ALLOW_PLAIN_HTTP=1`, `REMOTE_VOICE_TOKEN=<the pod's>` (the last two
were already on `FAM` on 12.7). Keep `RUNPOD_ENDPOINT_ID`. **Save and
deploy** (production deploys by hand, §762). Add `REMOTE_VOICE_HYBRID` to
`render-worker.yaml` in the same change, or `fam-worker` will not see it
(04_RENDER.md, the note on `fam-worker`). Check `/api/health` → `tts.remote.lanes`: the
pod is `base`, verified; the endpoint is `overflow`. Play a new episode;
`/admin` shows it on the pod lane.

**4. Only then, the endpoint:** Edit Endpoint → **Active workers 0**, Max
workers 2, idle timeout ~30 s, FlashBoot on. FAM reads this within a minute
(§783). From here the always-on card is the pod.

**Rollback**, any time: endpoint Active workers 1 first; then Render
`REMOTE_VOICE_HYBRID=0` on `FAM`; then terminate the pod. Nothing else
changes.

## Watching it

- `/admin` → GPU hours: the **endpoint lane's** hours are what overflow costs
  (flex price). A few hours a day is expected; if listeners keep the endpoint
  busy most of the day, a second pod is cheaper.
- The pod's machine failing shows as failover rows on /admin and an email;
  redeploy the pod (step 2) and copy the voice again.
- After a merge that changes the voice (generation settings, weights), the
  endpoint rebuilds by itself but the pod does not: rerun step 1, change the
  pod's image tag, and FAM refuses the mismatch until both agree.

## What was checked, and what is not known yet

- **The price is real.** RunPod's billing, Nov 22 - Dec 4: Serverless
  $13.75-14.00 every day, which is $0.58 x 24 for the one always-on worker
  and almost nothing for flex. A pod at $0.28/h is $6.72 a day: about $7 a
  day, ~$216 a month (30 days), saved; $7.92 a day at $0.25/h.
- **Capacity is the blocker.** On 2026-12-05, RTX 4000 Ada, A4500, A4000 and
  A5000 pods were out of capacity in North America, Europe, Asia and
  Oceania (one 4000 Ada showed under "Any region" earlier that day and was
  gone an hour later). Render is in Oregon: a North American pod first,
  Europe second (the endpoint's volume is already in Europe, so a European
  pod is no slower than today). A 3090 in Europe at $0.50/h saves ~$2 a
  day - not worth the hand work.
- Whether a pod is Community or Secure Cloud: choose Secure.
- What the endpoint's queue costs each chunk today: `/admin`'s start-wait
  column measures it from this branch's deploy; that is what a direct pod
  saves on every chunk.
