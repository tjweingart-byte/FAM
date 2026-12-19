# Kept audio in Cloudflare R2

*As of 2026-12-13 (PROBLEMS.md §1-§888). Production runs with
`AUDIO_STORE=r2`; its stores are in Postgres (§339), where kept audio would
otherwise be database storage.*

PROBLEMS.md §237. Kept audio is packed as Opus at 24 kbps and, with
`AUDIO_STORE=r2`, lives in a Cloudflare R2 bucket - **and only there**
(§293): `scripts.db` keeps each object's name, sentences and length, never
the bytes. An upload is tried three times; one that still fails keeps
nothing, shows on /admin, and the episode is voiced again on its next play.
Until `AUDIO_STORE` is set, everything stays in `scripts.db` as before,
still packed as Opus.

**Pictures share the bucket** (§330, `image_store.py`): profile and group
photos, mix covers and category pictures under `images/`, which no
lifecycle rule touches - FAM deletes one when no row names it. The rows keep
`/api/image/...` paths; what was inline moves at boot, on fam-worker
(`app._move_images_to_bucket`, 200 a batch; `tools/images_to_r2.py` counts
what is left). Since §800 a picture is not sent through the server:
`/api/image/...` and `/api/thumb/...` answer with a redirect to a signed R2
link and R2 sends the bytes (`image_store.link`; `PICTURE_LINKS=0` sends
bytes as before).

## What is kept, and for how long

| Audio | Where | How long |
|---|---|---|
| Every episode, first week | `recent/` (Standard) | 7 days (`AUDIO_RECENT_DAYS`); the bucket deletes it at 8 as a backstop (`deploy/r2-lifecycle.json`, `maxAge` 691,200 s) |
| Saved, shared or vibed, after a week | `kept/` (Infrequent Access after a day there) | Until nobody holds it, checked by the hourly sweep (`app._sweep_audio_forever`, on fam-worker, §795) |
| Everything else, after a week | - | Deleted |

The script is not affected: a script lives by its own rules, and a kept
episode's script is pinned for as long as its audio is kept.

## Setting it up (once)

1. **Create the bucket**, near the Render service (Oregon by default):

       npx wrangler r2 bucket create fam-audio --location wnam

2. **Apply the lifecycle rules** (these replace any rules already on it):

       npx wrangler r2 bucket lifecycle set fam-audio --file deploy/r2-lifecycle.json
       npx wrangler r2 bucket lifecycle list fam-audio

3. **Make an API token** in the Cloudflare dashboard: R2 → Manage R2 API
   tokens → Create, permission *Object Read & Write*, scoped to `fam-audio`
   only. Keep the access key id and secret; the account id is on the R2
   overview page.

4. **Verify from your machine** before the service sees it:

       pip install -r requirements.txt
       AUDIO_STORE=r2 AUDIO_BUCKET=fam-audio R2_ACCOUNT_ID=<id> \
       R2_ACCESS_KEY_ID=<key> R2_SECRET_ACCESS_KEY=<secret> \
       python tools/verify_audio_store.py

   It writes, reads, copies to Infrequent Access, and deletes a real object,
   timing each step. Every line must say `ok`.

5. **Turn it on for production only.** In the Render dashboard for `fam`
   (never `fam-staging`), set `AUDIO_STORE=r2`, `AUDIO_BUCKET=fam-audio`,
   `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` (or the two
   keys through `FAM_SECRETS`). Redeploy.

6. **Let browsers read it (§252).** In the Cloudflare dashboard: R2 →
   `fam-audio` → Settings → CORS Policy → Add CORS policy, and paste
   `deploy/r2-cors.json` with `AllowedOrigins` listing every address the app
   is opened at (`https://fam.onrender.com`, `https://familiarize.net` and
   its `www.` form), each exactly as the address bar shows it - no trailing
   slash. Native apps are not browsers and need no entry. Without
   it every replay still plays - the player streams it instead - but each
   one is counted as a fallback and costs Render bandwidth.

7. **Check `/api/health` → `audio`**: `store: r2`, `codec: opus`,
   `check.ok: true`, and after an hour a `sweep` with an `at`. Existing audio
   is uploaded 200 rows per hourly sweep (`sweep.uploaded`,
   `cache._upload_strays`). After a few
   replays, `links.issued` grows and `links.fallbacks` stays near 0; if
   fallbacks match issued, the CORS policy is missing an address.

## Replays read straight from the bucket (§252)

A first play streams through the server as it is voiced. A **replay** -
any play of an episode whose audio is already kept - is answered with a
link to its file in R2, signed for `AUDIO_LINK_SECONDS` (300), and the
player reads the file itself: R2 charges nothing to send it, where Render charges $0.15 a GB (Render's list price as first
written here, not re-checked 2026-12-13). Sign-up, plan limits, the play and the ledger are all
applied before the link is made. `AUDIO_LINKS=0` turns it off. Older
installed clients never ask for a link and keep streaming.

A browser that cannot decode an Opus stream but can decode the whole file
(Safari, mostly; §294) asks with `fmt=pcm&link=1` and is given the same
link. `/api/health` → `audio.links.pcm_replays` counts the replays still
streamed as PCM through the server: on an iPhone, replay a kept episode -
`issued` should rise and `pcm_replays` should not.

## Turning it off

`AUDIO_STORE=` (empty) stops new uploads, and new audio is kept in
`scripts.db` again; rows whose only copy is in the bucket (every row since
§293) are voiced again on their next play. `AUDIO_CODEC=zlib` restores §132's packing for new audio; Opus rows
already written keep playing.

## What it costs

An **estimate**. Opus at 24 kbps (`AUDIO_OPUS_BITRATE` = 24,000, code) is
24,000 / 8 = 3,000 bytes a second, 0.18 MB a minute, so 0.36 MB per
two-minute episode. 10,000 new episodes a day kept a week is 10,000 × 7 ×
0.36 MB ≈ 25 GB in `recent/`; at R2 Standard's $0.015 per GB a month that is
25 × 0.015 ≈ $0.38 a month, with uploads and reads inside R2's free
operations at that volume. Browse episodes are now shorter - keyed at 1.5
minutes and measured at 67 s on average (§882) - so at 0.2 MB each the same
10,000 a day is about 14 GB and $0.21. Reading back out is free - by the
server or, for a replay, by the listener's device (§252) - except that
Infrequent Access (`kept/`) charges $0.01 per GB read. Kept audio costs $0.01
per GB a month, with a 30-day minimum per object. These are Cloudflare's list
prices as first written here (§237), not re-checked 2026-12-13; check R2's
pricing page.
