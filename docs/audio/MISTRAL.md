# Switching FAM's voice to Mistral

Built 31 December 2026 (PROBLEMS.md §1010), switched off. The code is
`mistral_voice.py`; the rule is `op-voice` in `docs/claude/open-problems.md`.

## The order

Settings are on the `FAM` service in Render, under Environment. Those marked
**both** go on `fam-worker` too: it writes and voices episodes with its own
settings. /admin/voices says in words when something here is missing.

| Step | Setting | What it does |
|---|---|---|
| 1 | `MISTRAL_API_KEY` (**both**) | Nothing by itself. |
| 2 | `MISTRAL_VOICE=1` | An admin can hear any of the 18 in `mistral_voice.VOICES` on their own plays. |
| 3 | `MISTRAL_VOICES` (**both**) | Leave it unset: the app offers the owner's ten (`mistral_voice.LISTENERS_HEAR`), and Howard reads when none is picked. Naming some (`howard,jane-confident`) offers those instead, the first in Howard's place. |
| 4 | `MISTRAL_NOTICE=1` | /privacy and the AI notice name Mistral, and everybody is asked to agree again. Give it a few days. |
| 5 | `MISTRAL_LISTENERS=1` (**both**) | Mistral reads to everybody. |

**Back again:** `MISTRAL_LISTENERS=0` on both, while RunPod is still set up. What
was made meanwhile still plays.

**Leaving RunPod:** first its always-on worker to 0 (in RunPod, and
`REMOTE_VOICE_ACTIVE_WORKERS=0` here), so it costs only when it is used; it then takes
about a minute to wake. Later copy `reference_3.wav` and `reference_3.rights.json` off
its volume, take RunPod out of the code and both blueprints, deploy, and only then
delete the endpoint and the volume. Do not delete `RUNPOD_ENDPOINT_ID` in Render by
hand first: `fam-worker`'s blueprint takes it from `FAM` and fails without it, and while
it names a deleted endpoint FAM still counts on a backup it no longer has. From then
there is no backup: when Mistral fails, an episode stops and says so.

## The limits

| Setting | Unset | |
|---|---|---|
| `MISTRAL_LISTENER_DOLLARS` | 25 | A day's reading, counted by each service for itself. Past it, FAM's own voice reads. |
| `MISTRAL_AHEAD_DOLLARS` | 1 | A day's episodes voiced before anyone asks, heard or not: about 35. 0 voices none. |
| `MISTRAL_PRIVATE` | 0 | 1 also sends private searches and attached files. |
| `MISTRAL_CONCURRENCY` | 8 | Pieces asked for at once. |

## Private searches and attached files

Mistral's 3.1 voice is a public preview: what it is sent may be kept and learnt
from, and there is no way to opt out. So these two keep FAM's own voice. Once
RunPod is gone they are refused, in words, until the owner chooses: send them too
(`MISTRAL_PRIVATE=1`, which changes the wording below and asks everybody again), or
Mistral agrees in writing not to keep them.

## The wording, for the owner to approve

It is in `consent.py` (`MISTRAL_SENTENCE`) and `app.py` (`MISTRAL_PRIVACY`), and nobody
sees it before `MISTRAL_NOTICE=1`.

- **Before a first search, added to what FAM asks now:** "Mistral reads the finished
  episode aloud, and may keep its words and use them to improve its services, but
  is never sent a private search or a file."
- **Privacy policy, in the short version:** "The finished episode is read aloud by
  Mistral, which may keep its words and use them to improve its services, but is
  never sent a private search or a file."
- **Privacy policy, in the table of companies:** "Mistral: The words of an episode, to
  turn into speech. It may keep them and use them to improve its services, but is
  never sent a private search or a file. Never your name or account."
