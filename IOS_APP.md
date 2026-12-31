# FAM on iOS — the building blocks

This file was written before the app existed. Its job is to record which of
FAM's settled decisions survive contact with iOS, which ones iOS breaks, and
what has to be true before a build can go to TestFlight — so that work is
app-shaped by default rather than retrofitted.

> **Status, as of 2026-12-31 (PROBLEMS.md through §1052).** The app exists:
> `ios/FAM` (XcodeGen spec `ios/FAM/project.yml`), bundle id
> `net.familiarize.fam`, version 1.0.0, build **33**
> (`CURRENT_PROJECT_VERSION`; the last full audit of Main is its own,
> §1052), iOS 17.0 and later, iPhone only, on TestFlight. Stages 1-3 and 5 below
> are built; stage 4 is the app, tracked row by row in `ios/FAM/PARITY.md`;
> stage 6 (TestFlight) is running. The App Store submission is
> `APP_STORE.md`. What stays current here is the reasoning and the standing
> rules at the end.

## What an app version is, and is not

**It is not a web view around `static/index.html`.** Two independent reasons,
either one fatal:

* Review guideline 4.2 rejects a repackaged website, and this would be one.
* More importantly, the audio would be Web Audio inside a `WKWebView`, and iOS
  suspends that `AudioContext` when the app is backgrounded or the phone is
  locked. The episode stops when the listener puts the phone in their pocket.
  That is the product failing at the exact moment it is most useful.

**It is a native client of the same HTTP API.** The server keeps doing what it
already does. What changes is that it now has two clients instead of one, and
therefore that the API — not `index.html` — is where behaviour lives.

## The three things iOS breaks

### 1. Playback stops being the browser's problem

`static/fam-audio.js` is not a file to port line by line, it is a **spec**, and
it was paid for in bugs. Keep its decisions:

* every sample retained as `Int16` in a growing buffer, because you cannot seek
  backwards through audio you threw away;
* a position cursor derived from the audio clock, not from wall time;
* `TAIL_MARGIN` — never seek within two seconds of what has arrived, or
  playback starves and further skips appear to do nothing.

What the browser was doing for free and iOS will not:

* `AVAudioSession` category `.playback`, and the `audio` background mode, or
  there is no lock-screen playback at all;
* `MPNowPlayingInfoCenter` and `MPRemoteCommandCenter` — lock screen, Control
  Centre, CarPlay, AirPods stems. The fifteen-second buttons and the drag are
  settled transport (CLAUDE.md); on a phone they are also hardware buttons.
* interruptions (a phone call) and route changes (AirPods pulled out). Neither
  exists in the browser build and both are ordinary on a phone.
* **Duration is unknown while streaming.** Now Playing wants a total; the
  episode is still being written. Report what has arrived, the same as the
  scrubber does, and update it.

The Swift side is `AVAudioEngine` + `AVAudioPlayerNode` with scheduled PCM
buffers. That is the same architecture as the Web Audio version, which is why
the port is a port and not a redesign.

### 2. Identity has to work without a browser

Today a listener is an HttpOnly cookie the server minted, and `?user=` is
ignored wherever it appears. **That invariant is not negotiable and is not the
thing iOS breaks** — a server-minted bearer token in the Keychain satisfies it
exactly as well as a cookie does. What iOS breaks is the *carrier*:
`URLSession` will hold the cookie in `HTTPCookieStorage`, but that store is
cleared by conditions the app does not control, and "the listener silently
became a different listener" is the worst possible failure for a product whose
whole personalisation model is an append-only log keyed on that id.

*Built.* `/api/auth/*` hands back a session token when the client asks with
`want_token`, and `_session_token` accepts it as `Authorization: Bearer` with
the cookie path untouched for the web. One session model, two carriers; a
browser must never ask for the token.

The rule for anything written between now and then, unchanged in spirit and
extended in wording: **take the listener from `_listener(request)`, never from
a parameter — and make sure `_listener` can be satisfied by a header.**

### 3. Bandwidth stops being a footnote

2.88 MB/min uncompressed (16-bit mono PCM at Chatterbox's 24 kHz,
`REMOTE_VOICE_SAMPLE_RATE`: 24,000 x 2 bytes x 60). A five-minute episode,
the longest a listener can pick, is about 14 MB on a cell connection, with no
file to resume from if it drops. CLAUDE.md already lists compression as
"the right answer at scale"; the app is what turns *at scale* into *now*.

The settled constraint survives intact: **no MP3, no audio files.** Opus in an
Ogg or WebM stream is still a stream — it is decoded as it arrives and nothing
is ever written to disk. That is compatible with the constraint and always was.
What is not compatible is producing a file and handing over a URL to it.

> **Since §252** (the owner's direction) a *replay* of kept audio may be
> answered with exactly that: a signed link to its Ogg Opus file in R2
> (`/api/audio?link=1`), read by the client instead of streamed through the
> server. A first play still streams as it is voiced. The app may ask for
> links once it can decode an Ogg Opus file; until then it streams.

Note the ordering this implies: compression is a *prerequisite* of the app, not
a polish item after it.

## What the App Store requires that FAM does not have

`APP_STORE.md` is the submission runbook: paperwork, the answers App Store
Connect asks for, and how to talk to Apple. This section is the why.

Verify each against the current guidelines when the submission is real — they
move — but these are the ones that apply to this app specifically, and two of
them are hard rejections rather than notes.

* ~~**In-app account deletion (5.1.1(v))**~~ — *built* (`DELETE /api/account`;
  ACCOUNTS.md). Every per-listener store is emptied, the cost ledger is
  **anonymised rather than deleted** because a ledger with holes cannot be
  reconciled against an invoice, and the shared script cache turned out to need
  no decision at all: it holds no `user_id` and never has, so a departing
  listener's scripts are already unattributed and nobody's Explore feed
  develops holes.
* **Generated and other-listener content (1.2) — hard.** FAM speaks an answer
  to an arbitrary typed question, and **Explore replays episodes other
  listeners generated** (now the Explore tab and the A-Z catalogue), with
  vibes carrying names. That is squarely the
  user-generated-content rule however the text was written. Needed: a way to
  report an episode from the player and from an Explore card, a way to block a
  listener whose echoes you keep seeing, a filter on the generation path, and a
  published contact route. Explore is the exposure surface; search alone would
  be a much smaller argument.
* **Age rating.** An app that will say arbitrary things in response to
  arbitrary questions rates conservatively. Assume 17+ unless the filter above
  is strong enough to argue otherwise.
* **A demo account and a server that is up (2.1).** Review will run against
  whatever the backend is doing that afternoon. If the GPU is cold or the key
  is unset, a reviewer hears the placeholder tone — and the placeholder tone is
  deliberately indistinguishable from a broken app, because that is what it is
  for. Reviewing FAM requires a warm, keyed, funded backend for the duration.
* **In-app purchase (3.1.1)** the moment anything is charged for. *Built*
  (§657): plans are sold on the iPhone through StoreKit 2
  (`ios/FAM/FAM/Store.swift`), checked by the server (`apple_iap.py`,
  `POST /api/v1/billing/apple`); Stripe sells them on the web
  (`billing.py`). Tiers exist but are not enforced (`ENFORCE_QUOTAS=0`,
  `tiers-off`).
* **Privacy nutrition labels, and the ledger.** The metering ledger is
  per-listener cost data, which METERING.md already calls the most sensitive
  thing the app stores after the password hashes. It gets declared.
* **Export compliance.** HTTPS only, standard exemption, but it is a question
  on every submission.

## The path, in the order it has to happen

**Stage 0 — the demo has to be true.** Open problem #1 in CLAUDE.md: nobody has
heard a FAM episode in the production voice. Everything below is scaffolding
around a product nobody has listened to. `RUNPOD_PRODUCTION.md`, then judge the
writing with `write.py`. Do not start Stage 1 until an episode has been heard
end to end and the endings are known to be good. *(Met, the owner said in
§537: the production voice had been heard many times. CLAUDE.md's `op-voice`
still lists the listening test as next.)*

**Stage 1 — the server becomes a public API rather than a localhost app.**
*Mostly built* (ACCOUNTS.md): bearer sessions beside the cookie, CORS for named
origins only, `/api/v1` so a shipped app is not broken by a server deploy, and
real per-tier quotas — `RATE_LIMIT_SECONDS=3.0` was a debounce, not a budget.
Sign-in with Google and Apple, email-or-phone accounts, settings and deletion
came with it.

What remained in this stage was **deployment, not code**: a stable host with
TLS and a name that does not change (now `https://familiarize.net`, the
build's `FAM_API_BASE`), and a GPU that is up when a phone asks.

**Stage 2 — the audio spike, and it is the go/no-go.** One throwaway Swift app
that plays one episode from the real server, from PCM over a live stream, and
keeps playing with the phone locked and the app backgrounded for ten minutes.
No screens, no login, no design. If this does not work, nothing above it
matters; if it does, everything else is ordinary app work. *Passed*
(`ios/FAMSpike`, written in §537, passed before §538).

**Stage 3 — compression.** Opus over the stream, both clients, measured against
the first word within about a second that the one-sentence spec protects. If it costs
first-word latency it is wrong and gets reverted.
*Built.* *The server and the web player do it (PROBLEMS.md §242), and the
app reads it (`ios/FAM/FAM/OpusStream.swift`):* ask for
`/api/audio?fmt=opus` and read "fam-opus v1" - u16 big-endian length then one
Opus packet, repeated, then u16 0 and a u32 big-endian length in samples -
with `X-Sample-Rate`, `X-FAM-Audio-Format: opus` and `X-FAM-Opus-Preskip`
(48 kHz samples). On iOS the packets go straight to an `AudioConverter` for
`kAudioFormatOpus`; drop the pre-skip, trim to the end marker, and the samples
are exactly what PCM would have carried. Measured on the web: first byte
unchanged (24 ms vs 25 ms locally), 12.9x fewer bytes.

**Stage 4 — the app proper.** Every screen already has an endpoint:
search → `/api/audio`, myFAM → `/api/myfam`, DailyFAM → `/api/mixes`,
Explore → `/api/categories/episodes` and `/api/explore/live` (the old
`/api/explore` reel is kept only for old clients, `explore-reel`), Go Deeper →
`/api/next` and `/api/godeeper`, profile → `/api/profile`. (Code names; the
listener sees myFAM and DailyFAM swapped, `names-swapped`.) That mapping is the reason this is a shell rather than a
rewrite, and keeping it true is the standing instruction below.

**Stage 5 — the compliance work above**, which is real feature work and not
paperwork: delete, report, block, filter. *Built on the server and the web*
(§222, `APP_STORE.md` Part B): the app draws the same menus, the same notice
and handles `X-FAM-Consent` from the same endpoints.

**Stage 6 — TestFlight.** *Running* (build 32 is the latest uploaded, §1031; build 33 is open, §1052).
Internal testers first (no review), then external
(reviewed, and the 1.2 items must be in by then). Budget the beta as GPU-hours
against tester count, because concurrency is bounded by the card, not by the
API key — CREDENTIALS.md already says so.

## What this changes about every commit from here

1. **Every feature is an API before it is a screen.** Behaviour that lives only
   in `static/index.html` is behaviour the app will not have and will have to
   be written twice. When adding to the interface, ask what a second client
   would call.
2. **Nothing new on the audio path may assume a browser.** No dependency on
   `AudioContext` semantics, on cookies riding along automatically, or on a
   relative URL.
3. **Every new listener-scoped endpoint takes its id from `_listener`**, and
   must be satisfiable by a header rather than only a cookie.
4. **`/api/audio`'s wire format now has two consumers.** A change to the
   framing, the sample rate header, or the parameter set is a change to a
   shipped app that cannot be redeployed with the server.
5. **Everything in "Constraints that are settled" still applies.** The app does
   not get to reopen no-MP3, no-filler, duration-as-ceiling, or the listener-id
   rule. Compression is the one thing that looked like an exception and is not.
6. **Every shipped build is a promise the server keeps** (STAGING.md, §172).
   The app sends `X-FAM-Client: ios/<version>+<build>` on every request and
   calls `/api/v1/...`, never bare `/api/...`. Version 1.0 must ask
   `/api/client-status` at launch and handle a `426` with an update screen.
   That screen cannot be added to builds that have already shipped. Each App
   Store submission is recorded with `tools/cut_release.py --platform ios`
   from the commit it was built from (`releases/registry.json`). The API base
   URL is a build setting (`FAM_API_BASE` in `ios/FAM/project.yml`):
   production by default, and the "FAM Staging" scheme's Staging
   configuration for `fam-staging`; the owner chooses per archive.
