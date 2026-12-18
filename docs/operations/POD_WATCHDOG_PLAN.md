# Proposal: FAM replaces a dead voice pod by itself

| | |
|---|---|
| **Status** | **Built, off** (§889, `POD_WATCHDOG=0`). The owner said build it on 2026-12-18. Not yet tried against RunPod |
| **Written** | 2026-12-18, before the §784 hybrid is switched on with an RTX 3090 pod |
| **Reverses** | §118 and `[voice-address-discovered]`: "FAM never starts, stops or pays for a worker". Only the owner can agree to that |
| **Saves** | the owner's time and the listeners' cold starts when the pod's machine dies; no money per day |
| **Size** | one session of code, tested with fakes; about 15 minutes in the RunPod console and on Render |

## The problem in one paragraph

With the hybrid on, the always-on voice is one pod. Most of what used to take
the old pod "down entirely" is fixed (§112: it re-registers its new address;
§117: it is reached on direct TCP, not Cloudflare; §318: alerts and email),
and the serverless endpoint now catches every chunk the pod cannot take. What
is left is the case the hybrid plan calls a hand step: **the pod's machine
dies, or RunPod retires it.** Until the owner redeploys it, every episode runs
on the endpoint at Active workers 0 - flex prices, and about a **73 s cold
start** in front of the first word whenever no worker is warm. If that
happens at night, it lasts until morning.

## What is proposed

A **pod watchdog** inside the app's existing voice supervisor (the beat that
already checks the voice every 60 s). Off by default (`POD_WATCHDOG=0`).
When it is on and the pod has been gone long enough, it does in this order:

1. **Bridges the gap** - raises the endpoint's Active workers to **1**, so
   listeners get a warm worker instead of cold starts while the pod is
   replaced. Set back to **0** once the new pod is verified.
2. **Replaces the pod** - deploys a new pod from the owner's saved template
   (`POD_TEMPLATE_ID`), On-Demand, Secure Cloud, trying the GPUs in
   `POD_GPU_TYPES` in order (default: RTX 3090, then RTX 4090).
3. **Waits for it to prove itself** - the new pod registers itself (§112) and
   is verified with a real call like any other rung. Only then:
4. **Terminates the old pod**, and emails the owner what it did, with the
   reason, the new card, its price and the new pod's id.

Every step is a row on /admin. The owner can still do all of it by hand.

### When it acts - and when it must not

A false alarm here costs money and replaces a healthy card, so "gone" needs
**two independent witnesses**, both for `POD_WATCHDOG_MINUTES` (10):

- the pod lane has not answered a real call (§793's *unanswered* beats count,
  so a slow RunPod API is not "down"); **and**
- RunPod's own API says the pod is not `RUNNING`, has no GPU, or no longer
  exists - **or** the endpoint is answering normally from the same server,
  which proves Render's own network is fine and the fault is the pod's.

If the two disagree (pod unreachable, RunPod says it is running, endpoint
also unreachable) it is Render's network, not the pod: it does nothing and
says so.

### The limits, enforced in code

- **At most one replacement in `POD_WATCHDOG_COOLDOWN` (6 h)**, and never
  more than **two** pods named `fam-voice*` on the account at once (the old
  one and its replacement). A third is refused, not created.
- **Never on staging** (`spend_guard.py`): it has no key, and the module
  refuses to load there.
- **Fails closed.** If RunPod's API refuses, answers in a shape it does not
  recognise, or no listed GPU has capacity, it does nothing more, leaves the
  endpoint at Active 1, and emails "could not replace the pod: <reason>".
- **The bridge is bounded**: if no pod is verified within
  `POD_BRIDGE_HOURS` (12), Active workers goes back to 0 and the owner is
  emailed - a stuck replacement must not quietly cost $14 a day.
- **Kill switch**: `POD_WATCHDOG=0` on Render, effective at the next beat.

## The voice on a new pod - the problem this depends on

A worker refuses to speak without the reference recording and its rights
record on its own disk (`ChatterboxEngine.diagnose`), and those are copied
onto a pod by hand today. A pod made by a watchdog has to get them by itself.
Two ways:

| | **A. The pod asks the app for it** (recommended) | B. A network volume |
|---|---|---|
| How | At boot, a worker with no reference asks `GET /api/voice/reference` on `FAM_APP_URL`, authenticated with `VOICE_REGISTRY_TOKEN`, and writes the recording plus the **minimal** rights record (the three answers, no identity - the same record `tools/pack_for_pod.py` writes) | The pod mounts a RunPod network volume that holds the files, as the endpoint's does |
| Where the voice lives | the app's database, beside the voice bank (`VOICE_BANK_DB`) - the bank already ships its voices to workers this way (§147), so this is that path for one more recording | a RunPod volume |
| Ties the pod to a region | no | **yes** - one data center, so a 3090 must be free *there* |
| Checked | the fingerprint (`VOICE_REFERENCE_FINGERPRINT`, §176) on both sides; a different recording is refused as today | the same |
| Cost | a small endpoint and a boot step, with tests | none in code; the region tie is the cost |

**A** also removes the hand copy from the plan you are about to follow, for
every pod after the first.

## Optional second step: the pod follows `Main`

Today the endpoint rebuilds itself from `Main`; the pod does not, and a voice
change merged without updating the pod leaves two versions of the voice
speaking (§784 names this gap). With `BUILD_VOICE_IMAGE=true` the image is
built on every voice change; the watchdog would then see the pod reporting an
older `commit` than the newest image and do the same swap - new pod on the
new image, verify, terminate the old. Same limits. **Proposed separately**,
because it moves a pod while it is healthy.

## What the owner is agreeing to

1. **FAM spends money on GPUs by itself**, inside the limits above: at most
   one replacement pod per 6 hours (about $0.50/h for a 3090) and at most
   12 hours of one warm endpoint worker ($0.58/h) per incident.
2. **Render holds a RunPod key that can create and delete pods.** Today's
   key only needs to read. A leak of Render's environment could rent GPUs;
   keep RunPod's auto top-up at a modest amount as the outer limit.
3. **The rule changes**, in writing: a `> **Current:**` note at
   `[voice-address-discovered]`, a line in CLAUDE.md, and the §783 test that
   reads `runpod_endpoint.py` for mutations stays - the writes live only in
   the new module, so one file is where FAM can spend.

## The code (one session; tests need no key or GPU)

| Piece | Where | What |
|---|---|---|
| The switch and limits | `config.py`, `.env.example` | `POD_WATCHDOG`, `POD_WATCHDOG_MINUTES`, `POD_WATCHDOG_COOLDOWN`, `POD_BRIDGE_HOURS`, `POD_TEMPLATE_ID`, `POD_GPU_TYPES` |
| The decision and the RunPod calls | new `pod_watchdog.py` | the only module that writes to RunPod: create pod, terminate pod, set the endpoint's Active workers. Pure decision function, tested on its own |
| The beat | `voice_control.supervise_once` | calls the watchdog after its own checks |
| The voice for a new pod (A) | `app.py`, `voice_worker/start.py` | `GET /api/voice/reference`; the worker fetches it at boot only when it has none |
| Visible | `/admin`, `/api/health` → `tts.remote.watchdog`, email | every action, its reason, and what it cost |
| Docs and rules | this file, `REMOTE_VOICE.md`, `docs/claude/constraints.md`, CLAUDE.md, PROBLEMS.md | |

Tests: a dead pod is replaced once and the old one terminated only after the
new one is verified; one witness alone does nothing; a second replacement
inside the cooldown is refused; a third pod is never created; no capacity
fails closed and emails; the bridge is lowered after 12 h; `POD_WATCHDOG=0`
writes nothing; staging cannot load the module.

## The console and Render (the owner, once; ~15 minutes)

0. **Keep the voice on the app**, from the Mac, once:
   `FAM_APP_URL=https://familiarize.net VOICE_REGISTRY_TOKEN=<Render's> python tools/upload_reference.py`.
   Every pod after that fetches it at boot - no `runpodctl`.

1. **Save the pod as a template** (the setup already says to) and name the
   pod `fam-voice`. Copy the template id. The watchdog only ever counts,
   makes or ends pods whose name starts with `fam-voice`.
2. RunPod → Settings → **API Keys**: a key with write access to pods and
   endpoints, for Render only.
3. Render → `fam` → Environment: `POD_WATCHDOG=1`, `POD_TEMPLATE_ID=<id>`,
   `POD_GPU_TYPES=NVIDIA GeForce RTX 3090,NVIDIA GeForce RTX 4090`, and the
   new key as `RUNPOD_API_KEY`.
4. **Test it once, on purpose:** terminate the pod in the console, and watch
   /admin: about 10 minutes later the endpoint goes warm and a new pod is
   made; when it answers, the endpoint goes back to 0.

**Rollback:** `POD_WATCHDOG=0`. Nothing else changes.

## What is not known yet

- **How often a pod's machine actually dies.** RunPod does not publish it,
  and none of the earlier outages (§112, §117, §318) were this. If it never
  happens, this is insurance that is never used.
- **RunPod's create-pod and terminate calls** are written from RunPod's v2
  API reference (v1 was retired on 2026-11-15) and have not been called from FAM; the first real use
  should be a deliberate test (kill the pod by hand, watch it replaced).
- **How long a replacement takes.** Estimated 15-25 minutes: 10 to decide,
  then pulling a ~10 GB image on a new machine, loading the model and the
  voice. The endpoint bridge covers it.

## Recommendation

Switch on the hybrid by hand first, as planned, and watch /admin for a few
weeks. Build this (with **A**) when either the pod has died once, or before
you rely on the voice when nobody is awake to fix it - for example, before
launch. Build the second step (following `Main`) only if a pod is found
speaking an old version.
