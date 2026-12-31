# FAM — Frontend: how the app is wired

| | |
|---|---|
| **Status** | Official documentation, v2 |
| **As of** | 2026-12-13 (reflects `PROBLEMS.md` through §888) |
| **Audience** | A new engineer learning how the web client works and how it talks to the backend |
| **Companion docs** | [`BACKEND.md`](BACKEND.md), [`DATA.md`](DATA.md), `CLAUDE.md` (and `docs/claude/`), `SHARING.md`, `WAITLIST.md`, `ACCOUNTS.md`, `MYFAM.md`, `IOS_APP.md` |

Every number below is labelled. *code* means a constant, named, in the file
given (names, not line numbers: `static/index.html` grows by thousands of
lines a month). *measured* means a result recorded in `PROBLEMS.md`, or a
count taken on the date given. *estimate* shows its working. Where this
document and the code disagree, the code wins: fix this document.

The diagrams are Mermaid. They render on GitHub and in the published HTML
version of these docs.

---

## 1. What the frontend is

FAM's web client is **one HTML file with no build step**. There is no
framework, no bundler and no module system. Markup, CSS and JavaScript sit in
`static/index.html`, and every button is an inline `onclick` that names a
global function. The iPhone app (`ios/`) is a separate, native client of the
same API (`ios-native-client`); this document is about the web.

| File | Lines (measured 2026-12-13, `wc -l`) | What it is |
|---|---:|---|
| `static/index.html` | 38,387 | The whole app: CSS first, then the markup (35 screens), then one script. |
| `static/fam-audio.js` | 1,313 | `window.FamAudio`, the streaming player. **It is the spec for audio on any client** (`audio-no-browser`). The share page and the waitlist page load it too. |
| `static/sw.js` | 88 | The service worker. It keeps the app shell for offline opens and shows push notifications. |
| `static/listen.html` | 363 | The template for a shared episode's landing page at `/s/<id>`. The server fills in its head. |
| `static/playlist.html` | 476 | The page a shared playlist link (`/m/<id>`) shows to anyone the app is not open to (§768). |
| `static/waitlist.html` | 2,394 | The website: served at `/` for everyone (§701, §719), and at `/waitlist` and `/waitlist/me`. |
| `admin_ui/*.html` | — | Admin page shells (§18). |
| `static/manifest.webmanifest`, `icon.svg`, `icon-*.png`, `apple-touch-icon.png`, `favicon.ico` | — | The installable-app metadata. The icon is the double chevron on the "Refined Gold" tile (§888). `tools/make_icons.py` renders every PNG, and both iOS apps' 1024 App Store artwork, from `icon.svg`. |
| `static/reference-ui.html`, `app.js`, `style.css` | — | The original minimal test player, kept for debugging (`README.md`). It is not part of the app. |
| `static/landing/`, `static/house/`, `static/team/` | — | Pictures for the website and the house episodes. |

FastAPI mounts `static/` at `/` (`app.mount`, the last line of `app.py`'s
setup). Page routes and the session middleware come before that mount:

| Path | Served by | What it is |
|---|---|---|
| `/` | the middleware rewrites it to `/waitlist` | **The website, for everybody** (§701, §719). Only a link that carries something for the app (`/?person=`, `/?mix=`, `/?billing=`, `/?listen=`) is sent on to `/app` (`app._front_door`). |
| `/app` | the static mount's `index.html` | **The web app** (`app.APP_PATH`). |
| `/demo` | the same `index.html`, on its own cookie | The table demo (§847, §851). Without a demo it goes to `/admin/demo`. |
| `/s/{share_id}` | `app.share_open` | One shared episode. `listen.html` is rendered with a server-side head. |
| `/m/{mix_id}` | `app.open_shared_mix` | A shared playlist: the app on that playlist for someone it is open to, else `playlist.html`, which plays its episodes (§741, §768). |
| `/j/{token}` | `app.open_mix_invite` | A joint-playlist invite: `/app?join=<token>` (`openLinkedJoin`). |
| `/@{handle}` | `app.open_profile_link` | A profile's link (§669): `/app?person=<handle>`. |
| `/v/{version}/…` | `app.web_release` | A kept older web release (see §19) |
| `/waitlist`, `/waitlist/me` | `static/waitlist.html` | The website and its status page |
| `/claim/{code}`, `/reset`, `/terms`, `/privacy`, `/support` | `app.py` | The free-month claim link, password reset, and the legal pages |
| `/admin` and nine more | `admin_ui/*.html` | Admin page shells. They return 404 when no admin is configured. |

```mermaid
flowchart LR
  subgraph Browser
    IDX["index.html<br/>markup, CSS, script"]
    FA["fam-audio.js<br/>FamAudio"]
    SW["sw.js<br/>shell cache + push"]
    IDB[("IndexedDB<br/>fam-offline")]
    LS[("localStorage<br/>fam.prefs, famLastFeed, famLast…,<br/>famSignedIn, famStoriesSeen")]
  end
  subgraph Server["FastAPI app.py"]
    MW["middleware:<br/>version_prefix → client_version →<br/>carry_the_session (+ demo door, waitlist gate, / → website)"]
    API["/api/… routes the app calls"]
    AUD["/api/audio<br/>PCM or Opus stream, or a signed R2 link"]
  end
  IDX -- "fetch (wrapper adds X-FAM-Client, X-FAM-TZ)" --> MW --> API
  FA -- "GET /api/audio?q&minutes&fmt=pcm|opus…" --> MW --> AUD
  AUD -- "X-Sample-Rate, X-FAM-Cache,<br/>X-FAM-Episode, X-FAM-Keepable + audio" --> FA
  FA -- "whole episode, if keepable" --> IDB
  IDX --> LS
  SW -. "offline: cached /app, /fam-audio.js" .-> IDX
```

---

## 2. Read this first: the names on screen are not the names in code

**The two personalised tabs swapped names on screen (§185, §725), and the
code kept the old ones.** This is the most common source of confusion for
anyone new to the code (`names-swapped`). The tab bar reads **dailyFAM ·
myFAM · (search) · Messages · yourFAM**, lower-case first letters as shown.

| What the listener sees | Screen id | `data-tab` | Opened by | History `surface` key | Endpoints |
|---|---|---|---|---|---|
| **dailyFAM** (first tab): rails, Made for you, Trending, … | `screen-myfam` | `myfam` | `openMyFamTab()` | `myfam` | `/api/myfam`, `/api/circle`, `/api/godeeper`, `/api/live/now` |
| **myFAM** (second tab): **Explore** and **Playlists** (§691) | `screen-playfam` | `playfam` | `openPlayFAM(tab)` | `dailyfam` | `/api/categories…`, `/api/explore/live`, `/api/mixes…`, `/api/topics` |

So in code, **"myfam" means the rails screen, which the listener knows as
dailyFAM**. **"playfam", "mix" and the `dailyfam` history surface mean the
myFAM screen, whose Playlists tab holds the mixes**, and a mix is shown as a
"playlist" (§725). `daily_edition.py` (the 05:00 Eastern write-ahead of every
active mix's episodes) belongs to the mixes.

A few more cases that follow from this:

- A tile tapped on the rails screen plays with `source: "DailyFAM"`
  (`startBankTopic`), and `historySurface` files it under `myfam`.
- A mix plays with `source: "myFAM"`, and `historySurface` maps that source
  to `dailyfam`.
- The history screen's tabs are ordered by surface key, so they read
  All / dailyFAM / myFAM / searchFAM.
- CLAUDE.md and the backend docs use the code names. When a rule says
  "myFAM's rails", it means the screen labelled dailyFAM.

The code names were kept because renaming them would change every stored
history row and every installed client's contract, and the listener would
see no difference. **Do not rename them.**

Two other aliases:

- **VIBE! is `echo` in code.** `/api/vibe` and `/api/echo` are one handler.
  The DOM keeps `data-echo`, `toggleEcho` and `setEchoed` (`op-social-live`).
  This client calls only `/api/vibe`. Older contracts still name `/api/echo`.
- **The profile tab is "yourFAM"** on screen and `screen-profile` /
  `openProfile()` in code.

---

## 3. Boot: from page load to the first screen

The last lines of the script run the boot:

```
showSplash(0);              // hold the splash open until released
paintLengthControls(); paintVoiceMic(); syncWake();
refreshAuth().then(bootToFirstScreen, bootToFirstScreen)
  .then(openLinkedMix).then(openLinkedPerson).then(openNotificationLink)
  .then(openLinkedJoin).then(checkTerms)
  .then(checkActivation)
  .then(startSurveyChecks, startSurveyChecks);
```

```mermaid
sequenceDiagram
  autonumber
  participant P as index.html (at /app)
  participant S as Server
  P->>P: splash shown, held (showSplash(0))
  P->>S: GET /api/health (status line, demo/staging ribbon)
  P->>S: GET /api/auth/me
  Note over S: carry_the_session: no fam_session cookie →<br/>mint a session id, Set-Cookie (HttpOnly)
  S-->>P: {authenticated, status, password_needed, …}
  alt signed out (and not offline-and-was-signed-in)
    P->>P: Onboarding.boot(): the door's opening (§735)
  else signed in
    P->>P: bootToFirstScreen → routeFirstScreen()
    alt offline and this device was signed in
      P->>P: setOffline(true), openMyFamTab() from the kept copies
    else on the waitlist
      P->>P: openWaitlistScreen() (screen-waitlist)
    else no password yet (let in off the waitlist)
      P->>P: openPasswordFirst() (screen-password-first)
    else entry unfinished
      P->>P: afterAccount / startEntry
    else
      P->>S: GET /api/myfam, /api/circle, /api/godeeper (openMyFamTab)
      P->>S: GET /api/notifications?bootstrap=1, then every 3 s
      P->>P: Tour.offerOnce()
    end
    P->>P: FAM intro plays over the chosen screen (§201)
  end
  P->>P: openLinkedMix / Person / Join: ?mix= ?person= ?join=
  P->>P: checkTerms (§228), checkActivation (§414), surveys (§560)
```

### 3.1 The splash and the FAM intro

- **The splash** (`#splashScreen`) is held open with `showSplash(0)` until
  `/api/auth/me` answers. Whether someone is signed in is held in an
  HttpOnly cookie that the script cannot read, so the page must ask.
- **The FAM intro** (`beginEntryHandoff` / `playEntryHandoff`) runs on the
  Web Animations API, every time a signed-in listener opens the app, and
  again when sign-in hands over to dailyFAM. Four beats lasting about 1.8 s
  (code: the last slide starts at 1320 ms and runs 480 ms):
  1. The wordmark appears.
  2. F and M fold into the A, which is the double chevron.
  3. The chevron "charges" from copper to yellow, from
     `FAM_INTRO_CHARGE_MS = 700` (code).
  4. The panel slides off to the left.

  The screen underneath is switched **before** the first frame, and the
  overlay has `pointer-events:none`, so nothing waits on the animation.
  Reduced motion, or a browser without `Element.animate`, skips it.

### 3.2 The two doors, sign-up and the waitlist

- **Signed out, the app opens on the door** (`Onboarding`, `screen-ob`,
  §735, `two-doors`). Flow 01, for a fresh download: the promise, topics,
  free ears and alerts, then the account and "Who are you?". Flow 06, for an
  invite link: the inviter, the account and "Who are you?", then their
  topics already picked. A third arrangement, "member", runs the same steps
  for an account that exists but never finished the first run. One shell:
  header and dock stay put, the stage between them moves. **"Continue as
  guest" stays withdrawn until FAM is public** (§197).
- Log In uses the in-app form (`screen-auth`, `POST /api/auth/login`). A
  join made in the app while the waitlist runs is waitlisted, and lands on
  `screen-waitlist` (its place in line), not the website (§743).
- **The server enforces the waitlist, not the page.** With `WAITLIST=1`, any
  API call from a listener who is not `active` gets a 403 with
  `X-FAM-Waitlist: /waitlist` (or `/waitlist/me`) (`app._waitlist_refusal`).
  The `fetch` wrapper opens `screen-waitlist` on `/waitlist/me`. App pages
  (`/app`, `/index.html`) get a 302. Shared episodes, shared playlists and the
  sign-up samples are let through for exactly their own audio
  (`_shared_episode_request`, `_shared_mix_request`,
  `_welcome_sample_request`).
- An account let in off the waitlist with no password is asked for one
  first (`screen-password-first`, §606). Then Terms (`#termsOverlay`, §228)
  and the activation step (`#activationOverlay`, §414) if owed.
- **The entry screens** (`screen-identity`, `screen-intro`,
  `screen-location`, `screen-ob`) run once. A settings row reopens one as an
  editor, never as the first run again (`identityMode` / `introMode`,
  `op-profile-hub`).
- **The tour** (`Tour.offerOnce`, §594, `tour`) is offered once, and from
  Settings → Take the tour.

### 3.3 Identity, the session cookie and the request headers

- **The browser never names the listener.** The server reads the listener
  from the `fam_session` HttpOnly cookie (`accounts.COOKIE_NAME`). If there
  is no cookie, the server mints one in `carry_the_session`. `?user=` is
  ignored, and the page never requests or reads a bearer token
  (`listener-id-server`). A native client sends the same token as
  `Authorization: Bearer`.
- **Every `/api/` call carries two headers**, added by one wrapper around
  `window.fetch` at the top of the script:

| Header | Value | Why |
|---|---|---|
| `X-FAM-Client` | `FAM_CLIENT`, `"web/live"` (code). `tools/cut_release.py` stamps a kept release with its version. | The server checks it against `releases/registry.json`. A `retired` client gets 426, and a `deprecated` one gets `X-FAM-Client-Status: deprecated` (`app.client_version`); `clientStatusSeen` toasts once, or sends a retired page to `/`. |
| `X-FAM-TZ` | `listenerZone()`: a zone pinned in Settings (`fam.prefs.time_zone`), else `Intl…resolvedOptions().timeZone` | The listener's clock (§186, `listener-clock`). The zone is not part of the cache key. |

  On `/demo` it also sets `X-FAM-Demo: 1`. **Screen reads are timed**: a GET
  in `TIMED_READS` waits `READ_TIMEOUT_MS = 8000` (code) for a first byte,
  then is asked once more (§762); a 429 `pace` refusal is waited out (at most
  5 s) and asked once more (§800). Audio, searches and writes are never
  retried.

`fam-audio.js` uses the same `window.fetch`, so `/api/audio` carries both
headers too. The share page names itself `web/share`.

The API also answers at `/api/v1/...` (`app.version_prefix`). The web app
uses the unprefixed `/api/...`. The iPhone app uses `/api/v1`.

---

## 4. The screen system and the navigation stack

### 4.1 Screens

A screen is a `<section class="screen" id="screen-NAME">` inside
`.phone > .frame`. Exactly one screen has `.active` at a time.
`showScreen(name)` works like this:

1. It finds `screen-NAME` **before** deactivating anything. A bad name logs
   an error and shows a toast; it never leaves a blank app.
2. A listener on the waitlist is shown `screen-waitlist` whatever was asked.
3. It moves `.active` to that screen, calls `placeNowBar(screen)`, and runs
   the screen transition (`Motion.screen`, rule `motion`).
4. It stops a welcome sample when the listener leaves the welcome screen,
   and loads the samples on `welcome`.
5. On `home` it loads trending searches. On `myfam` it files away tiles
   already half heard (`leaveHeardTiles`, §837).

A desktop browser shows the phone frame with a status line (`#audioMode`)
above it. On a phone the frame fills the screen.

### 4.2 The stack

```
var stack = ["home"];
setTab(root)   → stack = [root]; showScreen(root); updateTabs(root)
navigate(id)   → stack.push(id); showScreen(id)
goBack()       → stack.pop(); showScreen(top || "home")
```

- **Tabs reset the stack.** The five tabs are dailyFAM (`myfam`), myFAM
  (`playfam`), search (`home`, centre, no label), Messages (`messages`) and
  yourFAM (`profile`). **Each tab screen has its own copy of the tab bar** in
  its markup, with `.active` set on the right tab. The mini player is moved
  in above whichever copy is showing.
- **Leaving the player never stops it** (`transport`). `setTab` and `goBack`
  call `stopUnlessMinimised()`, which keeps playing only when
  `audioOwner === "player"`. The other owners (`"playall"`, `"welcome"`)
  stop when the listener leaves.
- **There is no Explore reel and no Explore tab of its own**
  (`explore-reel`). Explore is the first tab *inside* myFAM (§691).
- **The player is pushed, not tabbed.** `onGenerationStarted` calls
  `navigate("player")` when the first audio arrives. The down arrow
  (`minimizePlayer`) pops it without stopping playback.
- **The entry screens are not on the stack** (`intro-not-on-stack`).
  Welcome, auth, identity, intro, location and the door are shown with
  `showScreen`, never `navigate`. Anything opened over them returns by name
  (`authReturn`, `identityMode`, `introMode`), not by `goBack()`.

### 4.3 Things that are not screens

These sit over the active screen. They are never on the stack, and Back does
not close them.

| Element | What it is | Opened by |
|---|---|---|
| `#famLoading` | **The one loading screen** for every wait (§6.4) | `generate()` |
| `#voiceSearch` | The voice search sheet, drawn over search | `openVoiceSearch()` |
| `#readingOverlay` | "Which one do you mean?": the readings of an ambiguous question, asked before anything is searched | the search's send |
| `#nowBar` | The mini player. It is one element, moved between screens. | `showNowBar()` / `placeNowBar()` |
| `#modalOverlay` | A generic one-field modal | `showModal({title, placeholder, onConfirm})` |
| `#sheetOverlay` / `#sheetCard` | A generic action sheet (the ⋯ menus, length, speed, voice, the queue) | `showActionSheet(items)` |
| `#goDeeperOverlay` | **The Go Deeper sheet**: the suggestion as a yellow lead tile (`#goDeeperSuggestion`), a box and a 1-5 minute length. Also what opens when an episode ends (§886) | `openGoDeeper()`, `openGoDeeperOn()`, `maybeOfferNextUp()` |
| `#shareOverlay` | Share: targets, contacts, story card, Copy link | `openShareModal()` |
| `#sourcesOverlay` | The episode's sources | `openSources()` |
| `#vibeComposer` | VIBE!'s story editor: layout, caption, stickers, @tags (`vibe-caption`) | `toggleEcho()` → `openVibeComposer()` |
| `#storyOverlay` | A friend's vibes as stories, with reply / heart / share (`story-reply`) and, on your own, who viewed it (`story-views`) | `openStory()` |
| `#friendsListenedOverlay` | Who of your friends listened (§394) | `openFriendsListened()` |
| `#guestGateOverlay` | "Create a free account to hear this one" | `showGuestGate()` |
| `#limitOverlay` | "You've reached your limit" | `showLimitReached(quota)` |
| `#plansOverlay` | Plans | `openPlans()` |
| `#followerOverlay` | "X started following you" with Follow back | `showFollowerPopup()` |
| `#photoOverlay` | Avatar crop | `openPhotoEditor()` |
| `#qrOverlay` | Your QR code for the `/@handle` link (§670) | — |
| `#termsOverlay`, `#activationOverlay`, `#aiConsentOverlay` | Terms (§228), the activation step (§414), consent before a listener's words reach the AI (`consent.py`) | `checkTerms`, `checkActivation`, `answerAiConsent` |
| `#surveyOverlay` | The day-3 check-in and two-week wrap-up (`surveys.py`, §560) | `startSurveyChecks` |
| `#gcOverlay`, `#speedLengthOverlay`, `#mixDoneOverlay`, `#newChatOverlay` | Generate config, speed (only, §693), playlist finished, new chat | — |
| `#obSheet`, `#demoSheet` | The door's sheet; the table demo's exit | — |
| `#notifBanner` | A drop-down banner for messages and follows | `queueNotification()` |
| `#feedbackOverlay` | Report a problem. It posts to `/api/feedback` with the screen, build and viewport, the episode's key on a player screen, and `FamAudio.playbackLog()` (§685) | the player's ⋯ → Report a problem |
| `#toast` | A message that disappears after 2.2 s (code, `toast()`: `setTimeout(…, 2200)`) | `toast(msg)` |
| `#famHandoff` | The FAM intro panel | §3.1 |

---

## 5. Every screen, what it shows and what it calls

The 35 screens in the markup (measured 2026-12-13,
`grep -o 'id="screen-[a-z0-9-]*"' static/index.html | sort -u`). The endpoints
were read from the `fetch` calls in each screen's functions. `/api/event`
(taste signals) and `/api/audio` (through `FamAudio`) are called from many
places and are listed only where they are central.

| Screen id | Shown as | What it shows | Endpoints | Key functions |
|---|---|---|---|---|
| `ob` | The door (§735) | The promise, topics, free ears, alerts, the account, "Who are you?" | `/api/follow/tree`, `/api/auth/signup`, `/api/auth/login`, `/api/push…`, `/api/invite/…` | `Onboarding.door`, `Onboarding.boot` |
| `welcome` | Old front door | Today's three most-played episodes, rotating (§181) | `/api/welcome`, `/api/audio?cached_only=true` | `loadWelcomeSamples`, `playWelcomeSample` |
| `auth` | Sign up / Log in | Email or phone and password; reset | `/api/auth/login`, `/api/auth/signup`, `/api/auth/reset/…` | `openAuth`, `submitAuthForm`, `afterAccount` |
| `password-first` | Set a password | Asked of an account let in off the waitlist with none (§606) | `/api/auth/password/set` | `openPasswordFirst` |
| `waitlist` | Your place in line | Place, invite link, ambassador code, log out (§743) | `/api/waitlist/me`, `/api/ambassador`, `/api/account` | `openWaitlistScreen` |
| `identity` | "Who you are" | Name, handle, photo, location fields, account rows | `/api/me`, `/api/preferences` | `openIdentity`, `saveIdentity`, `saveIdentityInterests` |
| `intro` | Interests | The interest catalogue with search, plus typed interests | `/api/preferences`, `/api/follow/tree` | `renderIntro`, `loadIntroCatalog`, `savePreferences`, `finishIntro` |
| `location` | Where you are | City / region / country | `/api/preferences`, `/api/places/suggest` | `saveLocation` |
| `home` | **searchFAM** | Search bar; Length, Voice and Private bubbles; trending searches; the bookshelf (episode library, top left) | `/api/searches/trending`, `/api/spell`, `/api/attach`, `/api/voices`, `/api/voices/choice`, `/api/event`, `/api/audio`, `/api/progress` | `runSearch`, `sendSearch`, `runTrendSearch`, `openVoiceSearch`, `openAttachMenu`, `tapPrivateLock` |
| `myfamsearch` | The episode library | The A-Z catalogue of others' cached episodes, lettered; typing shows the closest; rows say the day made (`dailyfam-catalogue`) | `/api/myfam/catalog`, `/api/myfam/search` | `openMyFamSearch`, `runMyFamSearch`, `playMyFamSearch` |
| `myfam` | **dailyFAM** (rails) | Friends' faces (vibes first), the free-month card, Your playlists (four, §998), Your teams and stocks strip, then Made for you and Trending | `/api/myfam`, `/api/circle`, `/api/mixes`, `/api/live/now`, `/api/saved` | `openMyFamTab`, `loadMyFamFeed`, `renderMyFamFeed`, `startBankTopic` |
| `matchup` | A game's matchup page (§865) | The two sides, records and the betting line, one play button, season leaders and team stats | `/api/live/matchup` | `openMatchup` |
| `stock` | A stock's page (§887) | Price and the day's move, a month's closes, the day's range and figures, one play button, "Market data powered by Tiingo." | `/api/live/stock` | `openStock` |
| `section` | A rail in full | Kept for installed clients; nothing on a rail opens it since §803 | `/api/myfam/section` | `openSection`, `loadSectionPage`, `refreshSection` |
| `playfam` | **myFAM**: Playlists \| Explore (§1000) | Playlists: live Sports and Markets rails, your playlists, + New playlist, public-playlist search. Explore: one dropdown (Most Played, What your friends are listening to, every category), its first ten numbered | `/api/categories`, `/api/categories/episodes`, `/api/explore/ranked`, `/api/categories/mine`, `/api/explore/live`, `/api/mixes`, `/api/topics`, `/api/mixes/sample`, `/api/mixes/public`, `/api/mixes/fresh` | `openPlayFAM`, `showPlayfamTab`, `loadMyCategories`, `loadCategoryEpisodes`, `loadLiveRails`, `loadMixes`, `renderMixList`, `openDailySearch` |
| `livesearch` | Search teams / stock prices (§731) | Opened beside Explore's Sports and Markets headings | `/api/teams/search`, `/api/markets/search`, `/api/follow` | `runLiveSearch`, `setLiveFollow` |
| `mixdetail` | One playlist | Its topics in order (drag to reorder), public/private, share, invite, play | `/api/mixes/<id>` (PATCH, DELETE), `/api/mixes/<id>/share`, `/api/mixes/<id>/invite` | `openMix`, `renderMixBody`, `moveMixTopic`, `playMix` |
| `addtopics` | Add topics (the 11.7 packet) | Search and (+): a topic is in the playlist at once; anything typed is a topic, named short by the server (`topic_title.py`) | `/api/topics`, `/api/mixes/<id>` | `openAddTopics`, `renderAddTopics`, `addTypedTopicToMix` |
| `publicmix` | Someone else's playlist | Its topics, (+) to copy it | `/api/mixes/public/<id>`, `/api/mixes/<id>/add` (POST, DELETE) | `openPublicMix`, `addMixFrom`, `removeMixCopy` |
| `newmix` | New playlist | Name and cover | `/api/mixes` (POST) | `openNewMix`, `confirmNewMix` |
| `player` | The full player | §7 | `/api/audio`, `/api/progress`, `/api/next`, `/api/sources`, `/api/transcript`, `/api/episode/card`, `/api/saved`, `/api/vibe`, `/api/history`, `/api/listened`, `/api/share`, `/api/episode/topic` | `populatePlayer`, `speakText`, `setPlayState`, `openPlayerMenu` |
| `playall` | Album "Play All" | A segmented player for the legacy demo albums | as player | `startPlayAll` (see §21) |
| `detail` | Album | The legacy demo albums in `BRANCHES` | none | `renderBranch` (see §21) |
| `explorenew` | Explore New | The whole bank, ranked (`rank_might_like`); reachable, not a rail | `/api/explorenew` | `openExploreNew`, `playExploreNew` |
| `messages` | Messages tab | Conversations, including group chats | `/api/messages`, `/api/messages/groups` | `openMessages`, `renderThreadList`, `startGroupChat` |
| `thread` | A conversation | Messages, shared episodes, typing dots | `/api/messages/thread`, `/api/messages`, `/api/messages/typing`, `/api/person` | `openThread`, `loadThread`, `pollThread`, `sendThreadMessage` |
| `profile` | **yourFAM** | Identity, friends row, interests line, Saved for Later, vibes grid, Listening / Rankings tabs (§727); a door to sign-up for guests | `/api/profile`, `/api/profile/stats`, `/api/messages`, `/api/waitlist/me` | `openProfile`, `loadProfile`, `renderProfile`, `renderProfileGate` |
| `vibeposts` | Vibes as posts (§547) | A person's vibes, opened at the one tapped; replies below | `/api/vibe/posts`, `/api/vibe/replies/…` | `loadVibePosts` |
| `friends` | Friends | Friends \| Following tabs, people search, contacts, Suggested for you, "Invite new users +" (`find-friends`) | `/api/friends`, `/api/friends/seen`, `/api/friends/follow`, `/api/friends/contacts`, `/api/friends/suggested`, `/api/people` | `openFriends`, `loadFriends`, `searchPeople`, `followPerson` |
| `person` | A friend's profile | Only what they published (`op-friend-profile`) | `/api/person`, `/api/friends`, `/api/person/qr` | `openPersonProfile`, `loadPersonProfile`, `renderFriendProfile` |
| `topic` | One interest | Episodes and tiles under that interest; generates nothing | `/api/interest` | `openTopic`, `loadTopic` |
| `myvibe` | My Vibes | Your vibes, in folders | `/api/vibes`, `/api/vibe` (DELETE), `/api/vibes/file` | `openMyVibe`, `unvibe` |
| `saved` | Save for Later | Saved episodes in folders | `/api/saved`, `/api/saved/<id>`, `/api/saved/folders…` | `openSaved`, `loadSaved`, `playSaved` |
| `history` | Listening history | All / dailyFAM / myFAM / searchFAM tabs; replays exactly the heard episode | `/api/history` | `openHistory`, `loadHistory`, `playHistory` |
| `settings` | Settings | Every changeable thing (§13) | `/api/plans`, `/api/preferences`, `/api/push/prefs`, `/api/consent`, `/api/blocks`, `/api/auth/password`, `/api/auth/logout`, `/api/account` | `openSettings`, `renderSettings` |

---

## 6. The search flow

### 6.1 The search page (`screen-home`)

- **One bar, shaped like Google's** (`search-bar`). `#searchInput` is a
  textarea. The mic (`#voiceMicBtn`) and attach (`#attachBtn`) sit inside the
  bar on the right; while something is typed, the go arrow (`#searchGoBtn`)
  takes the mic's slot (§643). Enter also sends.
- **The Length, Voice and Private bubbles** sit under the bar
  (`#lengthBubble`, `#voiceBubble`, `#privateBubble`). Length and Voice never
  print the current choice; the menus tick it.
  - Length offers 1, 1.5, 2, 3, 4 and 5 minutes (code, `SEARCH_LENGTHS`,
    read by `openLengthMenu`; §219).
  - The length goes back to `DEFAULT_LENGTH_MINUTES = 1.5` (code) every
    time the app comes back into view (`visibilitychange`). The playing
    episode keeps its own length.
  - Voice lists `/api/voices`. Choosing one posts `/api/voices/choice`.
  - **Only searchFAM picks a voice and a length** (`op-voice-bank`, §693).
    The player offers speed only. Every other surface is spoken in the voice
    the server keeps for that episode, at `BROWSE_MINUTES = 1.5` (code).
- **Private search** (`private-search`, §282, §285, §690): a lock and its
  word. It stays on until turned off, is the same switch as Settings →
  Private search, and is kept with the account's preferences
  (`private_search`; on the device for a guest). The first tap on a device
  explains it and turns it on only on a yes (`privateExplained`). While on,
  searches and Go Deepers stay out of the library, history and friends'
  pages; the server honours the stored value whatever a client sends.
- **Trending searches** (`loadTrendSearches`, `trending-searches`).
  - The page asks `/api/searches/trending` when it opens or the box gets
    focus, at most once every `TREND_REFETCH_MS = 60000` (code).
  - It shows at most `TREND_SHOWN = 5` (code), and only while the box is
    empty and nothing is attached.
  - The server returns only questions searched in the last 2 h whose
    episodes are still current, so a tap is a cache hit.
- **The bookshelf** (`#myfamSearchBtn`, top left, the 10.12 packet) opens the
  episode library (`screen-myfamsearch`).
- **Attachments** (`sendAttachment`).
  - A file (read with `FileReader` and sent as base64) or a link goes to
    `POST /api/attach` **when it is added, never at send time**.
  - A failure stays on screen as a failed chip with a sentence.
  - Only ids are sent with the search (`&attach=id,id`). An attached episode
    is never cached, queued or replayed (`op-attachments`).
- **Autocorrect at send** (`runSearch` → `acCorrectQuestion`,
  `autocorrect-at-send`).
  - Every word is spell-checked through `POST /api/spell`. Words already
    asked about come from `AC_CACHE` and cost nothing.
  - The send waits at most `AC_SEND_WAIT_MS = 700` ms (code) for words the
    cache has not seen.
  - The *title* always takes the corrections. The *query* keeps any word
    the listener put back with one backspace.
  - Words are also checked one at a time as they are finished. This is a
    spell-check request, **not** episode prefetch, which stays removed
    (`no-typing-prefetch`).

### 6.2 Voice search (§151, §158, §159, §165)

- It uses the browser's `SpeechRecognition` (or `webkitSpeechRecognition`)
  with interim results. **If the browser has no recogniser, no mic is
  shown** (`paintVoiceMic`, `no-dead-controls`).
- `openVoiceSearch()` shows `#voiceSearch`. The words appear in `#vsWords`,
  which is `contenteditable`, so the heard words can be corrected in place;
  Search now sends the corrected words (§165).
- The animated lines are driven by speech events, not a timer and not a
  second `getUserMedia` stream. On iOS Safari a second stream would stop the
  recogniser.
- **Stopping speech starts a countdown, never a silent search** (§159).
  - After `VOICE_SILENCE_MS = 1600` ms (code) with nothing new heard,
    **Search now** appears and fills over `VOICE_AUTO_SEND_MS = 5000` ms
    (code).
  - The X beside it cancels the automatic search but leaves the button
    pressable.
  - The countdown stops when the app goes to the background.
- `sendVoiceSearch()` puts the words in `#searchInput` and calls
  `runSearch()`. **The server sees a spoken search as a typed one.**
- **"Hey FAM" / "what's up FAM"** (§158) is opt-in per device, under
  Settings → Say "Hey FAM" to search.
  - A second continuous recogniser matches `WAKE_PHRASE` (code) and opens
    voice search with whatever followed the phrase.
  - `syncWake` keeps it off while voice search is open, while the page is
    hidden, during the loading screen and while an episode plays.

### 6.3 The tap: from the key press to the first audio

`sendSearch` builds a client-side topic `TOPICS["_custom"]` with a
provisional title from `deriveTitleFromPrompt`, the prompt,
`surface:"search"` and any attachment ids. It records a `search` event and
calls `generate("_custom")`. An ambiguous question may first be answered
with `#readingOverlay` ("Which one do you mean?").

`generate` then:

1. Returns early when the same request is already waiting for its first
   audio (`episodeSignature` = prompt | minutes | voice | parent | reading).
   One tap sends one request.
2. Shows `#famLoading` and starts the five steps (`startGenSteps`), unless
   the topic carries a `loader` variant (§6.4).
3. Arms the give-up timer: `GEN_QUIET_MS = 45000` (code) of **silence from
   the server**; every step the server checks off moves it, and once the
   script is with the voice it becomes the voice's own limit
   (`holdGenTimeout`, §497).
4. Calls `populatePlayer`, which fills the player behind the loading screen
   and calls `speakText`.

`speakText` then works out minutes and surface, calls `trackGenSteps` (which
starts polling `/api/progress`), and calls `FamAudio.play(...)` with the
handlers `startGate`, `onFirstAudio`, `onEnd` and `onError`.

```mermaid
sequenceDiagram
  autonumber
  participant K as Listener
  participant UI as index.html
  participant FA as FamAudio (fam-audio.js)
  participant API as app.py
  participant PL as pipeline (EI → research → writer → voice)
  K->>UI: Enter / go arrow
  UI->>API: POST /api/spell (unseen words only, waits ≤700 ms)
  API-->>UI: corrections → {query, title}
  UI->>API: POST /api/event {kind:"search"} (fire and forget)
  UI->>UI: generate("_custom"): loading screen, five steps, 45 s quiet limit
  UI->>FA: FamAudio.play(q, minutes, handlers, context, voice, {surface:"search", attach, private})
  FA->>API: GET /api/audio?q&minutes&fmt=opus|pcm&voice&surface=search[&attach]
  Note over API: session cookie → listener, X-FAM-TZ → clock,<br/>X-FAM-Client → registry, limits
  API->>PL: stream (cache get → EI brief → research → writer → TTS)
  loop every 700 ms (250 ms for the first step) until audio
    UI->>API: GET /api/progress?q&minutes&surface
    API-->>UI: {steps:{contextualized, retrieved, verified, written}}
  end
  PL-->>API: first audio, held until 1.5 s preroll is buffered
  API-->>FA: 200, X-Sample-Rate, X-FAM-Cache, X-FAM-Episode, X-FAM-Keepable, audio chunks
  FA->>UI: startGate(begin, {cache})
  alt cache = "hit" (a replay)
    UI->>FA: begin() at once, all five steps drawn done
  else written now
    UI->>UI: first step ≥ 0.5 s, others ≥ 2 s on screen, audio held
    UI->>FA: begin() 400 ms after the fifth check
  end
  FA->>UI: onFirstAudio
  UI->>UI: hide loading (≥450 ms shown), navigate("player"), showNowBar
  UI->>API: POST /api/history (heard → listening history)
  UI->>API: GET /api/next (title + thread), GET /api/sources
```

**Is this a product rule?** Yes. The spec is that audio starts within about
a second of a question (`one-sentence-spec`). For **search only**, the owner
amended it (`spec-amended-for-search`): EI and research run before the first
word, and the wait is shown honestly (`search-no-cover`). The other surfaces
build their briefs and scripts before the tap.

### 6.4 The loading screen: five steps from the server's marks (§148)

`#famLoading` is **the only loading screen**. Each screen used to have its
own overlay, and search's overlay id did not exist, so a search showed
nothing at all.

**Two forms.** A search (and anything else written on the tap) shows the
five steps. A dailyFAM tile (`loader: "daily"`) and a playlist's episode
(`loader: "glide"`) pass `free` to `startGenSteps`: the server's marks are
still read (they move the give-up time), but nothing is drawn from them and
**the audio is never held** (§509, `browse-loaders`). A dailyFAM tile's
loader draws its picture at once - the tile's own, else a game's two logos,
else FAM's chevron - replaced by the player's picture when it lands; never
an empty frame (§886).

| Step on screen | Checked when | Source |
|---|---|---|
| Contextualizing your search | `steps.contextualized` | the EI brief is ready (`brief_ready`) |
| Retrieving your information | `steps.retrieved` | the research and live lookups answered (`evidence_ready`) |
| Verifying the relevance | `steps.verified` | the writer's first token (`claude_first_token`) |
| Finalizing your script | `steps.written` | the first sentence went to the voice (`first_sentence`) |
| Generating the audio | the first audio chunk arrives in the browser | client |

| Constant (code, `static/index.html`) | Value |
|---|---:|
| `GEN_STEP_MIN_MS`: minimum time steps 2-5 are on screen | 2000 ms |
| `GEN_STEP_FIRST_MIN_MS`: minimum for the first step (§263) | 500 ms |
| `GEN_STEP_POLL_MS`: `/api/progress` poll interval | 700 ms |
| `GEN_STEP_FIRST_POLL_MS`: poll interval until the first step lands | 250 ms |
| `GEN_STEP_LAST_BEAT_MS`: pause after the fifth check before audio starts | 400 ms |
| `GEN_MIN_VISIBLE_MS`: minimum time the loading screen is visible once shown | 450 ms |
| `GEN_QUIET_MS`: give up after this long with no word from the server | 45,000 ms |

- **The audio is held** until the fifth check lands. `FamAudio` keeps
  filling its buffer but schedules nothing (`startGate`). So the shortest a
  written search can start is about 8.9 s after the loading screen opens
  (estimate from the floors: 0.5 s + 4 × 2 s + 0.4 s), a cost §148 accepted.
- **A replay is never held.** If `X-FAM-Cache: hit`, all five steps are drawn
  done at once and playback starts.
- No seconds are counted under the steps (§232). A machine that cannot write
  says so under them (`genStatusNote`).
- If `/api/progress` never answers (another worker, or an attachment), the
  arriving audio checks every remaining step.
- **The X** (`cancelGeneration`) aborts the request. The abandoned stream is
  the server's signal to stop writing. The question goes back in the bar it
  was sent from (§646), and no skip is recorded.
- **Note:** `/api/progress` has two meanings. `GET` returns the loading
  steps. `POST` saves a resume position (`noteResume`, §7.6).

`preview/loading-screen.html` is the screen extracted and held still
(`SEE_THE_LOADING_SCREEN.md`).

---

## 7. The player

### 7.1 Layout: modelled on Spotify (`player-layout`, §190, §192, §193, §519, §690)

`screen-player`, from top to bottom:

- **Top row:** the app's back arrow, the double chevron (`#playerDown`,
  `minimizePlayer`, which minimises and never stops, §690), the yellow
  **GO DEEPER** pill (`openGoDeeper('player')`), and ⋯ (`openPlayerMenu`).
- **Stage** (`#playerStage`): the episode's 4:3 picture (`#playerBg`),
  centred between GO DEEPER and the title, with friends who listened
  (`#playerFriends`), who watched your vibe of it (`#playerSeen`, §808) and
  a sports episode's team logos (`#playerLogos`, §822). On the right,
  **share, VIBE! and save** are stacked (`#playerSide`).
- **Captions** (`#ccPanel`): drawn on the picture, turned on from the CC
  pill, off per episode (§519).
- **Title row:** `#p-title`, and the sources cluster `#srcPanel` where
  Spotify's green button is. Where Spotify names the artist there is
  nothing: `#p-src` is kept but hidden.
- **Progress:** a draggable bar (clamped to the audio that has arrived) and
  times.
- **Transport:** five equal slots - the playlist's previous
  (`#mixPrevBtn`), −15, play/pause, +15, and next (`#mixSkipBtn`), the last
  shown only when a playlist or the queue has a next episode.
- **Bottom row:** the speed pill (`openSpeedLengthModal`, speed only, §693),
  CC (`toggleCC`) and the queue (`openQueue`).

**The picture is never missing.** The page uses the tile's own `thumb` if
there is one, else `GET /api/episode/card?q&title`, which borrows a picture
from the category tree (`pick_for_player`). When the card says it borrowed
(`fallback`), the page asks again once the writer's title lands
(`refreshPlayerCard`). The same response gives `searcher` (an `@handle`)
only if that listener set `searches_public`.

**The ⋯ menu** (`openPlayerMenu`) offers:

- a header (title over searcher)
- Share
- VIBE! / Take back your VIBE!
- Save / Remove
- Closed captions · On/Off
- Add to playlist (a myFAM playlist: `/api/episode/topic` then `/api/mixes`)
- Remove from this playlist (only while that playlist is playing)
- Add to Queue
- Go to Queue
- Report a problem (`#feedbackOverlay`)
- Report (moderation, `/api/report`; `app-review-safety`)

**There is no "exclude from taste" and no "not interested"** on the player
(`no-not-interested`: "Not interested" lives only in a tile's ⋯).

**Nothing on the player generates an episode except a button**
(`player-no-autogen`). There is no length control on the player (§693).

### 7.2 One transport, three players

Three controls drive the same `FamAudio`:

- the full player
- play-all (`#screen-playall`)
- the mini bar

**`setPlayState(playing)` is the only thing that moves the audio.** It
redraws every control, pauses or resumes `FamAudio`, re-arms the wake word,
and on a pause sends the resume position (`transport`). `markPlaying()`
redraws without touching the audio, for when something new starts.

**Adding another player means adding one line to `setPlayState`.**

- **±15 s** call `skipAudio(±15)` → `FamAudio.skip`.
- **The bar** (`makeScrubbable`) seeks with `FamAudio.seek`. It is clamped
  by `FamAudio.seekLimit()`: everything that has arrived, less
  `TAIL_MARGIN = 2.0` s while the episode is still streaming (code,
  `fam-audio.js`).
- Both gestures stay (`transport`).

### 7.3 The mini bar (`#nowBar`)

`#nowBar` is **one element** that `placeNowBar(screen)` moves to sit just
above the active screen's tab bar.

- It is hidden on screens with no tab bar.
- It shows the player's picture with the sides cropped (§193).
- Tapping it reopens the player (`openNowPlaying`). Its play button pauses
  through `setPlayState`; its heart saves (`#nowHeart`); in a playlist it
  has next (`#nowNext`).
- **It has no VIBE! button** (`op-social-live`).
- **Its X stops the episode and takes the bar down** (§250). It is the only
  control besides the player's own that stops audio.

### 7.4 Captions, sources, title

- **Captions:** while captions are on, `fetchCaptions` polls
  `/api/transcript` (`live-captions`). The server publishes each sentence as
  it is voiced, keyed on the cache key, with measured `starts`, and never
  generates. `captionIndexNow` picks the sentence from `FamAudio.position()`.
- **Title** (`title-from-content`): the player opens on a provisional title
  (`deriveTitleFromPrompt`). `fetchEpisodeThread` (`GET /api/next`) swaps in
  the brief's title while the episode is written, then the writer's
  `<<TITLE:>>`. A topic marked `titleOverridden` (a bank tile, a listener's
  own title) is never replaced. The same call returns the `<<NEXT:>>` line
  that Go Deeper offers.
- **Sources:** `GET /api/sources` once the episode exists. The strip draws
  each publisher's mark locally and makes no network request. Real favicons
  load only inside the sources popup, with no referrer.

### 7.5 Share, VIBE!, save

- **Share** (`openShareModal`): `/api/share` makes a `/s/<id>` link. The
  sheet offers targets, a person (`/api/friends` → `/api/messages`), Copy
  link (the bare link, §833) and a story card built as SVG, converted to PNG
  (`svgToPngBlob`) and handed to the share sheet (`share-link`).
- **VIBE!** (`toggleEcho`): the first tap opens the story editor
  (`#vibeComposer`, `vibe-caption`); the vibe is posted from there with its
  layout. Tapping again sends `DELETE /api/vibe?q&minutes`. The state comes
  from the server, because the episode may have been vibed elsewhere.
- **Save for later** (`saveForLater`): a pointer and a toggle on
  `/api/saved` (`save-pointer`). The control opens dark, then
  `refreshSavedState` corrects it from the server.

### 7.6 Go Deeper, the end of an episode, the queue, resume

- **Go Deeper** (`openGoDeeper`; `next-is-prediction`):
  - It shows the episode's `<<NEXT:>>` line, if there is one, as the lead
    tile (`#goDeeperSuggestion`: the line in the heading face, the yellow GO
    DEEPER pill, a yellow border, §884). There is no title-built fallback
    chip (§807): that line or none. Then a box and a 1-5 minute length,
    which starts at the length of the episode it follows.
  - **Opening it never stops the episode.** An episode that ends under it
    starts nothing (`goDeeperIsOpen()` short-circuits `onEnd`).
  - Confirming calls `startFollowUp(text, baseKey, minutes)`. This creates a
    new topic with `parentTopic` set to the base episode, so the writer is
    told what was already heard.
  - On a shared episode or a playlist's, `openGoDeeperOn` uses that episode
    as the base and reads its suggestion with `/api/next?…&cached_only=true`.
- **The end of an episode: one sheet** (`maybeOfferNextUp`,
  `post-episode-grid`, §886). On the full player (and play-all) an ended
  episode opens **the Go Deeper sheet** - not a separate grid - with the
  episode check (`surveys.py`) on it. Never for a guest's sample tile, never
  offline, never over a Go Deeper already open. **Nothing on it starts by
  itself** (§686): every way down waits for a tap; Cancel, the X or a tap
  outside closes it, and it stays until left (§694). A playlist and the queue
  still play through first. `/api/nextup` and the old grid's endpoint stay
  for installed clients.
- **The queue** (§190, `queue`): `QUEUE` is client state for this visit
  only and is never stored.
  - Add to Queue is in the player's ⋯ and a dailyFAM tile's ⋯.
  - The queue fixes each entry's surface, length and parent **when the entry
    is added**, so it plays as the episode it was.
  - A full-player episode that ends with something queued plays the next
    entry. A myFAM playlist plays through first, and survives a Go Deeper.
  - An attachment cannot be queued.
- **Resume** (`noteResume`; `pick-up-rail`):
  - For an account only, the player posts `{query, minutes, seconds,
    duration}` to `/api/progress` every `RESUME_EVERY_MS = 15000` (code)
    while playing, and at once on pause, stop and end.
  - `duration` is the real length once the whole episode has arrived, so
    "under 60% heard" is measured against the real length.
  - "Finished" is 85% heard (`FINISHED_SHARE = 0.85`, code), which sends a
    `complete` event.

---

## 8. Audio streaming in the browser (`fam-audio.js`)

**There is no audio file on a first play** (`no-audio-files`). The server
streams 16-bit mono PCM - or, to a browser that decodes Opus, Opus packets
(§242) - over a chunked response. The browser reads it with the Fetch streams
API and plays it on a Web Audio clock. There is no `<audio>` `src` and no
Blob URL. A *replay* may arrive as a signed link to its Ogg Opus file in R2
(`link=1`, §252), which `oggOpus` turns into the same packets; if that link
fails, the player asks again with `link_failed=1` and is streamed.

### 8.1 The request

```
GET /api/audio?q=<question>&minutes=<n>&fmt=opus|pcm[&link=1]
    [&context=<parent/follow-up>]   [&voice=<id>  &voice_picked=1   search only]
    [&topic_id=<bank tile>]         [&cached_only=true  library, samples, playlists' kept]
    [&attach=<ids>]                 [&surface=search|myfam|dailyfam|other|share]
    [&mix=<id>] [&playlist=<id>&day=<date>]   [&private=1] [&own=1]
    [&episode=<id>   history replay, §173]    [&heard=…] [&reading=…|&ask_reading=1]
    [&reconnect=1    a stream asked again by its episode id, §685]
```

The listener is never a parameter. The cookie rides along. `FamAudio.play`
builds this from its sixth argument (`topicId`, `cachedOnly`, `attach`,
`own`, `private`, `surface`, `mix`, `playlist`, `day`, `voicePicked`,
`heard`, `episode`, `askReading`, `reading`).

### 8.2 Response headers the player reads

| Header | Read as | Used for |
|---|---|---|
| `X-Sample-Rate` | `sampleRate`, default 22050 (code, `fam-audio.js`); production voices are 24 kHz (`REMOTE_VOICE_SAMPLE_RATE = 24000`, `config.py`) | The Web Audio buffer rate |
| `X-FAM-Cache` | `hit`, `miss` or `off` | `startGate` info. A `hit` skips the five steps (§148). |
| `X-FAM-Episode` | `FamAudio.episode()` | The listening history stores it, so a row replays **this** episode with `?episode=` and never writes (§173, `heard-is-kept`). A broken stream is asked again by it (§685). |
| `X-FAM-Keepable` | `"1"` only for a production voice, a real script, no attachment | `FamAudio.whole()` returns samples for the offline shelf only when this is set (§161) |

The server also sends measurement headers (`X-Preroll-Seconds`,
`X-First-PCM-Seconds`, `X-Stage-Seconds`, `X-Episode-Marks`). The player
ignores them. `tools/preroll_sweep.py` and `tools/pod_episode.py` read them.
CORS exposes the headers the player needs (`expose_headers` in `app.py`).

**Preroll is on the server.** `/api/audio` buffers `PREROLL_SECONDS = 1.5`
s of audio before it sends headers (code, `config.preroll_seconds`). At
150 wpm (`TARGET_WPM`) that is 3.75 words (estimate: 150 / 60 × 1.5), so a
normal opening sentence meets it on the first chunk.

### 8.3 How it plays

- **Every sample is kept.** Samples are stored in a growing `Int16Array`,
  about 2.9 MB per minute at 24 kHz (estimate: 24,000 × 2 bytes × 60). A
  cursor drives playback, so seek, skip and speed all work on audio that is
  still arriving. A 16-bit sample split across two chunks is carried over as
  an odd byte.
- **Scheduling** (code, `fam-audio.js`).
  - A ticker runs every 80 ms. It keeps `LOOKAHEAD = 0.35` s scheduled in
    `SLICE = 0.25` s pieces.
  - When the page is hidden, it queues up to `LOOKAHEAD_HIDDEN = 30` s in
    `SLICE_HIDDEN = 1.0` s slices, because background timers are throttled.
- **The lock screen.** It sets `navigator.audioSession.type = "playback"`
  where that exists. Elsewhere it loops a silent WAV in a media element, so
  iOS keeps audio going behind the lock screen.
- **The start gate.** If `handlers.startGate` is set, the first chunk is
  buffered and nothing plays until the caller runs `begin()` (§6.4).
- **Errors.**
  - A non-2xx response becomes an `Error` with `status`, `refusedBy` (from
    the body's `refused_by`) and `quota`.
  - A request that never reached the server is marked `network = true`, so
    the caller can try the offline shelf (§16).
  - A stream that breaks part-way is asked again by its episode id, or what
    arrived plays out before saying so (§685, `tools/smoke_reconnect.py`).
- **Speed without pitch** (`speed-pitch`). `setRate` accepts 0.5-3× (code,
  `setRate`). The menu offers 0.5, 0.8, 1, 1.2, 1.5 and 2× (code,
  `SPEED_OPTIONS`, `index.html`); the default is 1×.
  - Above or below 1×, samples are time-stretched with **WSOLA**: 1024-sample
    Hann frames (`FRAME`), a 512 hop (`HOP`), a ±160-sample search
    (`SEEK_RADIUS`) (code, `fam-audio.js`). Speed changes without the voice
    changing pitch.
  - At exactly 1× the stretcher is bypassed.
  - "Keep the voice's pitch" in Settings (`setPitchLock`) can switch it off
    per device.
  - `tools/check_stretch.js` verifies both properties in `./dev.sh check`
    and CI.

### 8.4 Public surface

| Call | Notes |
|---|---|
| `play(query, minutes, handlers, context, voice, opts)` | Streams. `opts` as in §8.1. |
| `playStored(samples, rate, handlers)` | Plays from the device (the offline shelf). Same cursor and scheduler. |
| `fetchAll(url, onProgress)` | Downloads without playing |
| `pause` / `resume` / `stop` / `isPaused` | |
| `skip(s)` / `seek(s)` / `seekLimit()` | Relative and absolute seeks, clamped |
| `setRate(x)` / `getRate()` / `setPitchLock(b)` / `isPitchLocked()` | |
| `position()` / `duration()` (audio received so far) / `isActive()` / `isComplete()` | |
| `whole()` | The whole episode, only when streamed fully **and** keepable |
| `stream()` / `episode()` | Which play is current, and its `X-FAM-Episode` |
| `playbackLog()` | What playback did, timestamped (§685); sent with Report a problem |

---

## 9. The dailyFAM rails screen (code: `myfam`)

`openMyFamTab()` calls `loadMyFamFeed()` and then `setTab("myfam")`.

- **The feed:** `GET /api/myfam?minutes=1.5[&interests=…]`
  (`myfamLengthMinutes = BROWSE_MINUTES = 1.5`, code; the server holds every
  browse episode to its own `config.BROWSE_MINUTES`).
  - The server returns `sections`, each with `key`, `topics` and
    `empty_reason`, and `taste_source`; for a guest, `sample` with
    `sample_note`.
  - **Nothing on the page-load path waits for the server**
    (`tile-title-angle`). The page draws the copy it kept
    (`famLastFeed`, `famLastCircle`, `famLastPickUp`, §762), else a skeleton.
- **Rail headings** come from `SECTION_TITLE`:

| Section key | Heading |
|---|---|
| `from_history` | "Made for you, Monday evening" (`madeForTitle`). It reads "Start here, …" while `taste_source` is `startup` or `sample`. |
| `world_trending` | Trending |
| `most_played` | Most played episodes today |
| `followers` | What your friends are listening to (ends in "Find new friends") |
| `missed` | What you missed last week |

- **Every rail shows eight and scrolls sideways; there is no View more**
  (§803, `topics.SECTION_SIZE = 8`). Only Made for you is topped up to its
  floor (`topics.RAIL_MINIMUM`); the other rails never invent a tile
  (`bank-for-guests`).
- **Above the rails:**
  - **Search friends**, top right (§692, `openFriendSearch`).
  - The friends' faces row (`/api/circle`), vibes first
    (`friends-vibes-first`), fetched alongside the feed and never waited on.
  - The free-month card (`#freeMonthCard`, `free-month`).
  - **Your teams and stocks**: the followed games and prices as cards
    (`teamStripHTML`), refreshed from memory with `/api/live/now`.
  - **The shortcut grid** (`#homeMixes`, §998, §1037, §1038, `home-playlists`,
    `your-categories`): chips (All, Playlists, Categories) with today's date at
    their right, then small tiles. All is the four playlists most played in 30
    days, filled from the newest made, then What your friends are listening to
    (§1040), then three categories (four beside an odd number of playlists):
    the followed with a star, then the main ones.
    Playlists is up to eight and See all playlists; Categories up to eight and
    Explore. A playlist's tile opens it and never plays it; a category's opens
    Explore on it (`openHomeCategory`), over this page, with a « back.
    (iPhone: `HomeGrid.swift`, §1040.) Pick up where you left off is
    gone from here: an unfinished episode carries on from Recently listened
    (`pick-up-rail`).
  - **The search bar** (`#homeSearch`, §1039, `search-bar`): a door to
    searchFAM that holds no text (`openHomeSearch`, and `openHomeVoice` for
    its mic), on both clients.
- **A card is the episode's picture, its subject and its title, no
  description** (§1027, `card-hook-startup`); a game adds its line.
  - A `ready` mark shows when the episode is already written.
  - Long titles step the font size down (`seedTitleHTML`) instead of
    clamping (§203).
  - Each card has a save button and a ⋯ menu (`openTileMenu`): Add to
    Queue, and **Not interested** (`not_interested`, the only place it
    lives, §499). There is no "Because you follow" line (§886) and no
    "Follow X?" anywhere (`follow-topics`).
- **A game or price card** opens its page: a game its matchup page
  (`screen-matchup`, §865), a price its stock page (`screen-stock`, §887),
  through `askLiveCard`. Anything else live without a page asks first with
  a one-button sheet (§833). Nothing is written until the play button is
  pressed (`player-no-autogen`).
- **Empty rails say why** (`empty_reason`). They are never padded. A guest
  sees a `sample-note` at the top with Sign up.
- **Tapping a tile** calls `startBankTopic`.
  - A guest's tile with `playable === false` goes to the guest gate
    **before** the GPU is involved.
  - Offline, a tile not on the device toasts.
  - Otherwise it generates with `prompt: t.query` (never the display title),
    `bankTopicId` and `loader: "daily"`, at `BROWSE_MINUTES`.
  - A played tile leaves the rails once half of it is heard (§837).

---

## 10. The myFAM screen: Playlists | Explore (code: `playfam`; §1000)

`openPlayFAM()` shows the screen, always on **Playlists**; `showPlayfamTab`
turns to **Explore**, as a swipe does. The ids keep the old names
(`#pfTabCats`, `#pfTabMixes`, `#catPanel`, `#mixesPane`).

### 10.1 Explore, and the live rails (`explore-live-rails`, `your-categories`)

- **Live rails** (`#liveRails`, §726), on top of Playlists since §1000: Sports above Markets, each the
  listener's followed teams or stocks first, then popular ones, each with
  its own + to follow (`setLiveFollow` → `/api/follow`). Drawn from
  `/api/explore/live`; hidden when neither holds anything. Finals are drawn
  too (§803). A search beside each heading opens `screen-livesearch`.
- **One dropdown** (`#explorePick`): Most Played, What your friends are
  listening to, then every category. Picking one draws its list in place
  (`#catPanel`); there is no separate category page.
- **The cards**: most heard over seven days (`ranked-lists`), the first ten
  numbered (`/api/explore/ranked`, `/api/categories/episodes`).
  **Cached episodes only**; a category plays in
  the player (`explore-reel`).

### 10.2 Playlists (code: mixes)

- **`loadMixes()`** fetches `/api/mixes` together with the topic bank
  (`/api/topics?ranked=1`), drawing the copy it kept (`famLastMixes`) first.
  - A 401 is not a failure: a guest gets `renderMixesLocked` plus a sample
    playlist (`/api/mixes/sample`).
  - **+ New playlist** (`#newMixBtn`) stays **hidden until `/api/mixes` says
    the listener has an account** (`showNewMixButton`).
- **A playlist holds subjects and topic ids, never audio.** Subjects look
  like `f:nfl` or `f:nfl~Eagles` (a narrowed focus). A topic's day is its
  top five stories in about 90 s (`mix-top-five`, §877). A playlist unplayed
  for 48 h goes dormant (`mix-dormancy`).
  - **A playlist is made by naming it** (`mix-made-by-naming`), then filled
    on its page: **Add topics** (`screen-addtopics`) is search and (+), in at
    once, no Save. Edit topics removes with an X; dragging reorders
    (`moveMixTopic`).
  - Edits are `PATCH /api/mixes/<id>` (`topic_ids`, `public`, name, cover).
  - Joint playlists: an invite (`/api/mixes/<id>/invite`, `/j/<token>`);
    members edit topics only (`joint-mixes`).
- **Public playlists:** new ones are public by default. Copies start private.
  - The search bar under your playlists lists others' public ones
    (`/api/mixes/public?q=`).
  - (+) copies one (`POST /api/mixes/<id>/add`). Tapping Added again removes
    it (`DELETE`).
  - Share makes a `/m/<id>` link (`POST /api/mixes/<id>/share`, admin-shared
    only, `playlist-link`).
- **The daily reminder** is per person, not per playlist (`mix-listen-time`,
  §562): Settings → Notifications → Daily reminder, at their time or a
  learnt one, through `/api/push/prefs`. The push arrives at `sw.js`, which
  posts `open-url` to an open app window, or opens the URL the push carries
  (default `/app`).
- **Playing a playlist** (`playMix`, `startMixQueue`, `advanceMix`) plays the
  topics best first on the full player (`loader: "glide"`). `source:
  "myFAM"` puts it in history as `dailyfam`. Its episodes are written ahead
  by the 05:00 Eastern edition, so a tap is usually a replay.

### 10.3 The (old) Explore reel

The swiping exploreFAM reel - its screen, pill, comments sheet, ✕/✓ and
stats - is **gone from the web app** (`explore-reel`). `/api/explore`,
`/api/comments…` and `/api/episode/stats` stay for old clients
(`old-clients`). `/api/rate` is still called, by a story's heart
(`likeStory`). There is no dislike anywhere.

---

## 11. Matchup and stock pages (§865, §867, §887)

- **A game card's tap** (dailyFAM's strip, Explore's Sports rail) opens
  `screen-matchup` (`openMatchup`): the two sides with records and the
  betting line, **one play button**, then season leaders and team stats
  (baseball: the starting pitchers, §866). Everything is read from server
  memory through `/api/live/matchup`, never from a provider on the tap
  (`sweep-on-demand`).
- **A price card's tap** opens `screen-stock` (`openStock`): ticker and name,
  the price and day's move as the card says them, a month of daily closes as
  a line with its high and low, the day's range, Open / Prev close / High /
  Low / Volume / Change, one button ("Hear what moved …", which is
  `startBankTopic` on the card's own tile), and "Market data powered by
  Tiingo." (`tiingo-credit`). `/api/live/stock?symbol=` reads memory only and
  says `why` ("off", "pending") when there is no chart yet.
- Nothing is written before the button is pressed (`player-no-autogen`).

---

## 12. Social: friends, profiles, messages, vibes

- **Follows are asymmetric. A friend is a mutual follow, worked out on the
  server and never stored** (`op-follow-graph`). An unreturned follow is a
  friend request (§747).
  - The page calls `/api/friends`, `/api/friends/follow` (POST and DELETE),
    `/api/friends/contacts` (matched, never kept), `/api/friends/suggested`
    and `/api/people?q=`.
  - Opening Friends calls `/api/friends/seen`, which clears the badge.
- **New followers are announced once.** `checkNewFollowers` →
  `#followerOverlay` → `POST /api/friends/announced`. A newcomer from your
  contacts is announced once as "just joined" (`/api/friends/joined`, §669).
- **A friend's profile** (`screen-person`) uses `/api/person?handle=…`. It
  returns only what that person published, with no ids
  (`op-friend-profile`); vibes and interests are friends only (`locked`).
- **Messages** is a tab (§181).
  - The list comes from `GET /api/messages`. A conversation comes from
    `GET /api/messages/thread?with=<id>`. While the thread screen is open,
    the page polls every `THREAD_POLL_MS = 2000` ms (code) with
    `&since=<cursor>`.
  - **The cursor is a row id (`d.head`), never a timestamp, and belongs to
    the client** (`op-social-live`).
  - Sending draws the message at once (optimistic), and the poll removes
    the duplicate by message id.
  - Typing dots come from `/api/messages/typing`.
  - **Group chats** are one row per message to a `g:` thread
    (`/api/messages/groups`, `group-chats`).
  - An episode can be sent into a thread (`sendEpisodeToThread`) and played
    from there (`playSharedEpisode`). A story reply or like arrives as a
    message carrying the episode (`story-reply`).
- **Drop-down notifications:**
  - `pollNotifications` calls `/api/notifications?since=<cursor>` every
    `NOTIF_POLL_MS = 3000` ms (code), only while the page is visible.
  - **The first call is `?bootstrap=1` and announces nothing.** It only
    sets the cursor.
  - Each banner shows for `NOTIF_SHOW_MS = 3000` ms (code).
  - The unread count shows on every copy of the Messages tab
    (`[data-msg-badge]`).
- **Vibes** (`echo` in code): VIBE! appears on every real player and never
  on the mini bar.
  - VIBE! is a story editor (`#vibeComposer`): a layout, never an image.
    (+) on your own face posts a note with no episode (`vibe-posts`).
  - A friend's vibes play as stories (`#storyOverlay`, `openStory`); holding
    pauses; a swipe goes to the next friend's. Seeing an item records a view
    (`/api/story/view`); on your own story the bottom left shows who viewed
    it (`/api/story/viewers`, §803).
  - A vibe tapped on a profile's grid opens `screen-vibeposts`.
  - Your own vibes are under My Vibes (`/api/vibes`, folders via
    `/api/vibes/file`). A vibe is deleted whole.

---

## 13. yourFAM, Settings, plans and limits

- **yourFAM** (`screen-profile`) reads `/api/profile` and
  `/api/profile/stats`. For a guest it is a door: `renderProfileGate` draws
  `gateActions()`.
  - Interests are **one line that scrolls sideways**, under Edit profile /
    Saved for Later; labels that open nothing. Edit profile holds the top
    five, ranked by taste.
  - Listening / Rankings tabs (§727), the vibes grid, the friends row,
    Find new friends and the invite link (`/api/waitlist/me`).
- **Settings** (`renderSettings`) gathers everything the listener can
  change. Each row is an editor:
  - **Private mode** first (§638): plays and searches shown to nobody;
    vibes still reach followers (`private-mode`)
  - You: Name and handle, Profile picture, Where you are, Date of birth and
    Gender (§414), Time zone (pins `X-FAM-TZ`)
  - Appearance: Dark mode
  - Listening: Topics you follow, Listening history, My Vibes, Save for
    Later, Default speed, Keep the voice's pitch, Voice for your searches
  - Notifications (account only, §562): Daily reminder, Big stories, Your
    teams' final scores
  - Say "Hey FAM" to search (only where speech recognition exists)
  - Privacy and safety: Send my questions to AI (`consent.py`), Count me in
    FAM's totals, Blocked people, Terms, Privacy policy, Help and support,
    Take the tour
  - Account settings: Subscription, Private search, Show my name on episodes
    I searched (`searches_public`), FAM Ambassador code, Signed in as,
    password, Log out, Delete account (`DELETE /api/account`)
  - Sign up / Log in for guests
- **Plans** (`openPlans` → `/api/plans`): the listener's current plan and
  every tier's limits, worded with the server's numbers. Checkout is built
  (Stripe on the web, `/api/billing/checkout`; Student needs a verified .edu
  address first; `web-billing`) but **offered only when the server says
  `checkout: true`**; otherwise choosing a plan toasts "Subscriptions aren't
  on sale yet" (`choosePlan`).
- **Gates.**
  - **`gateActions()` is the one pair of Sign up / Log in buttons** behind
    every account gate (`account-gates-kept`). `openAuth` records where it
    was opened from and returns there.
  - A guest's tap on an episode that has not been made goes to
    `#guestGateOverlay`. The server refuses with `refused_by: "account"`
    (403), or the page knows up front from `playable === false`.
- **Limits.** Quotas are **off** (`ENFORCE_QUOTAS=0`, the code default and
  production's value, §519, `tiers-off`). When on:
  - `/api/audio` answers 429 with `X-FAM-Quota` and
    `X-FAM-Refused-By: quota`. The exception handler copies both into the
    body, so `FamAudio` gets `err.quota`.
  - `onGenerationFailed` → `showLimitReached(quota)` shows the server's own
    `title` and `message` (`refusal-wording`). The bar is drawn only if
    `limit` and `used` are real numbers. The reset time is shown **in the
    listener's clock** (`resetWhen`).
  - A `pace` refusal (429 `X-FAM-Refused-By: pace`) is a toast.

---

## 14. How the frontend reads server state instead of inventing it

These patterns repeat across the code. Keep them when adding a screen.

| Rule | Where it shows |
|---|---|
| **Failures look like failures** (`failures-visible`) | A feed, section, catalogue or list that fails to load says so, often with Try again, or shows the copy it kept. It never shows an empty state that claims "nothing here". |
| **No placeholder pretends to be data** | `planLabel()` shows "—" until `/api/plans` answers. Save and VIBE! start dark and are corrected from the server. The limit bar is hidden without real numbers. |
| **A control with nothing behind it is not drawn** (`no-dead-controls`) | The mic is hidden without speech recognition. + New playlist is hidden until there is an account. Next is hidden with no queue or playlist. The door draws no Apple / Google pills on the web. |
| **The server's words** | Limit titles and messages, `empty_reason`, `sample_note`, plan notes, consent and activation copy, and the waitlist redirect target all come from the server. |
| **Server marks, not timers** | The five loading steps (§6.4). |
| **Nothing personal is sent as an id** | No `user=`. A friend is looked up by handle. |
| **Late answers are dropped** | Request sequence counters (`mfsReq`, `sectionState.req`, `PLAYER_CARD.key`, `speakSeq`, `matchupReq`, `stockReq`, `catReq`, `FamAudio.stream()`) discard a response for a screen or episode the listener has already left. |
| **Health is read, not assumed** | `/api/health` at boot sets the demo, staging or key-rejected status line (`#audioMode`), the env ribbon, and `genStatusNote` on the loading screen. |

---

## 15. Client-side storage

| Store | Key | What | Cleared |
|---|---|---|---|
| Cookie (HttpOnly, set by the server) | `fam_session` (and a demo's own cookie on `/demo`) | The session token. The script cannot read it. | On log out (server) |
| `localStorage` | `fam.prefs` | Per-device preferences: entry state, time zone pin, wake word, pitch lock, speed and similar | — |
| `localStorage` | `fam.theme`, `fam.captions`, `fam.freeMonthClosed` | Dark mode, captions, the free-month card closed | — |
| `localStorage` | `famLastFeed`, `famLastCircle`, `famLastPickUp`, `famLastMixes`, `famLastExplore`, `famLastInbox`, `famLastProfile`, `famLastStats.` | The last copy of each screen, drawn on the first frame and offline (§762) | On log out |
| `localStorage` | `famSignedIn` | Whether this device was signed in, for opening offline | On log out |
| `localStorage` | `famStoriesSeen` | Which friends' stories were watched | On log out |
| IndexedDB | `fam-offline` (`meta`, `audio`) | Whole episodes as PCM (§16) | On log out |
| Cache Storage | `fam-shell-v2` | `/app`, `/fam-audio.js` | When the service worker version changes |
| Memory | `QUEUE`, `TOPICS`, `AC_CACHE`, … | Per visit | On reload |

Everything that must persist or be shared lives on the server.
`forgetOfflineCopies()` empties the device on log out and also unsubscribes
push.

---

## 16. Offline (§161, §770)

- **`OfflineShelf`** is IndexedDB `fam-offline`. It is keyed `normalised
  query | minutes | normalised context` and holds the PCM plus its sample
  rate.
  - Limits: `MAX_EPISODES = 40` and `MAX_BYTES = 250 MB` (code). The least
    recently played episodes are evicted first.
  - **An episode is kept automatically**, with no download button. Once
    `FamAudio.isComplete()` and the server marked the stream `X-FAM-Keepable`,
    `speakText`'s `keepWhenWhole` watcher stores `FamAudio.whole()`. A
    placeholder tone and attachments are never kept.
- **Offline detection** combines `navigator.onLine` with failed requests
  (`setOffline`).
  - Offline is a card with a way back (§770): `#offlineBar` on dailyFAM, with
    Retry (`retryOnline`) and what is on the device (`openOnDevice`).
  - Offline, dailyFAM draws `famLastFeed`. Cards not on the device are faded
    (`not-offline`) and say so when tapped.
  - An audio request that fails with `network` plays from the shelf
    (`playFromDevice` → `FamAudio.playStored`).
- **`sw.js`** caches only the shell (`SHELL = "fam-shell-v2"`: `/app` and
  `/fam-audio.js`), network first.
  - Online, every request goes to the server as normal.
  - It never touches `/api/` or audio.
  - It is registered only on https, localhost or 127.0.0.1, so previews run
    without it.
  - It also handles `push` and `notificationclick`.

---

## 17. Share pages, playlist links and the website

- **`/s/<id>` (one shared episode, `share-link`).**
  - `app.share_open` loads `static/listen.html` once, then
    `sharing.render_landing` writes the head on the server: Open Graph tags
    with an absolute card image (wide for Facebook, `link-picture`), and the
    share payload as JSON for the script.
  - The page plays exactly that episode: `FamAudio.play(question, minutes,
    …, {surface:"share"})`. The waitlist gate lets that request through only
    for a shared `(q, minutes)` with nothing attached
    (`_shared_episode_request`).
  - Every other control is a `data-door`. "Want to hear more? Create your
    own episodes on FAM" is always drawn and links to `/waitlist` (§319).
  - The page counts opens through `POST /api/share/<id>/open`.
  - A dead link returns a 404 page that says so; it does not redirect.
  - Its smoke run is `tools/smoke_landing.py`, built by
    `preview/build_share_preview.py`.
- **`/m/<id>`** (a shared playlist): the app on that playlist, live, for
  someone it is open to (`openLinkedMix`, with its (+)); anyone else gets
  `playlist.html`, the edition the link was shared on (`?d=`), whose written
  episodes play there (§741, §768).
- **The website** (`static/waitlist.html`) is `/` for everybody, and
  `/waitlist` and `/waitlist/me` (§701, §719):
  - "What FAM is" sections, the three rotating sign-up samples
    (`/api/welcome`, played with `fam-audio.js` as replays), and the join
    form (`POST /api/waitlist/join`, email, phone optional, §791).
  - The status page shows the place in line, an invite link to move up the
    list, and Edit your profile.
  - A join from `/waitlist` always starts the account waitlisted.

---

## 18. Admin pages

All are shells with no data in their HTML. Every number is fetched from
`/api/admin/...`, and those endpoints check the admin credential on every
call (`_require_admin`). Each page signs in through `POST /api/admin/login`.
Each is served `no-store` and `noindex`, and returns 404 when no admin is
configured.

| Page | File | What it is |
|---|---|---|
| `/admin` (tracker) | `admin_ui/tracker.html` (+ `claude_prompt.js`, `keith_alerts.js`) | The live tracker, Ask the database, outside services per day, the voice bank and trials, pronunciations, feedback and episode quality (`/admin/quality` redirects to `#quality`), the category candidates |
| `/admin/thumbnails` | `admin_ui/thumbnails.html` | Tile pictures to decide on; Replace and Add (§813) |
| `/admin/episode-logos` | `admin_ui/episode_logos.html` | Team logos to approve, reject or block (§819) |
| `/admin/waitlist` | `admin_ui/waitlist.html` | The waitlist: grant, the cutoff, the outbox |
| `/admin/signup` | `admin_ui/signup.html` (+ `signup_frame.js`) | Every sign-up step on the real pages (§722) |
| `/admin/push` | `admin_ui/push.html` | Big stories and the one send-to-everybody button (§562) |
| `/admin/groups` | `admin_ui/groups.html` | Community outreach |
| `/admin/ads` | `admin_ui/ads.html` | Clips for FAM's ads: paste, check, shortlist (§1006) |
| `/admin/ambassadors` | `admin_ui/ambassadors.html` | Ambassador codes (§648) |
| `/admin/demo` | `admin_ui/demo.html` | Start a table demo at `/demo` (§847) |

---

## 19. Versioned web releases and installed clients (§172)

- **`tools/cut_release.py --platform web`** does three things:
  1. It records every `/api/` path the client names, and the JSON shape of
     each bare GET, in `releases/contracts/web-<version>.json`.
  2. It copies `index.html` and `fam-audio.js` into `releases/web/<version>/`,
     stamped with `FAM_CLIENT = "web/<version>"` and with the service worker
     removed.
  3. It adds an entry to `releases/registry.json`.
- **Kept releases today** (read from `releases/registry.json`, 2026-12-13):
  `web 2026.09.29` (`supported`) and `ios 1.0.0` (`supported`, build 25,
  2026-12-11).
- **`/v/<version>/`** serves the archive against the current server. Only
  files in its manifest are served, a retired release gets a 410, and
  responses are `Cache-Control: no-cache`.
- **CI replays each contract** against every later commit
  (`tests/test_client_contracts.py`). Fix a break by keeping the old field,
  never by editing the contract (`old-clients`). This is why `/api/explore`,
  `/api/nextup`, `/api/myfam/section` and `/api/comments` stay.
- **`X-FAM-Client`** tells the server which release is calling. `retired`
  gets 426 with `update_url`. `deprecated` gets `X-FAM-Client-Status`.
  `/api/client-status` answers the same question for a native app at launch.

---

## 20. Testing and previews

**What `./dev.sh check` runs for the frontend, in order:**

| Step | Tool | What it catches |
|---|---|---|
| Interface parses | `tools/check_js.py` | A syntax error in any inline `<script>` (with `node --check`, or a bracket balance when node is missing), and **any top-level name declared twice** (`js-dup-names`). |
| Interface is styled | `tools/check_css.py` | Every class the markup or script puts in the DOM must have a CSS rule (`css-deletion`). Classes used only as JS hooks are listed in `HOOKS`. |
| Speed leaves the voice alone | `node tools/check_stretch.js` | WSOLA keeps pitch and duration |
| Phone preview | `preview/build_preview.py` | The **fixture** preview: `preview/fam-preview.html`, and `fam-artifact.html` |
| | `preview/build_live_preview.py` | The **live-DB** preview: `preview/fam-live.html` and `fam-live-artifact.html` |
| | `preview/build_share_preview.py`, `tools/build_loading_demo.py` | The share landing preview and the loading-screen demo |
| Smoke | `tools/smoke_preview.py` | Runs against **both** `fam-preview.html` and `fam-live.html` in headless Chromium |
| | `tools/smoke_landing.py` | The share landing page |
| | `tools/smoke_opus.py`, `tools/smoke_activation.py`, `tools/smoke_reconnect.py` | Opus through `FamAudio` against a zero-spend server (§242); the activation step (§414); a broken stream (§685) |

- **The fixture build** replaces every `fetch` with canned JSON baked in at
  build time.
- **The live-DB build** replaces only that layer with a small API on the
  Artifact `db` capability. State persists and is shared by everyone who
  opens the page.
  - The session token lives in `localStorage`, because a published page has
    no cookie of its own.
  - `/api/audio` is silence of the right length in both builds.
  - The live build is republished to the bookmarked URL as part of every
    change (`ship-loop`).
- **Both shims set `window.FAM_PREVIEW = true`**. Under a browser driver
  every play is a replay unless `window.famPreviewWrites` is set. That flag
  is how the smoke run walks the five steps.
- **The previews are good for layout and flow, and useless for writing
  quality or latency** (`preview-fixtures`). Nothing in them calls Claude or
  a voice.
- **The smoke run has 117 checks** (measured 2026-12-13,
  `grep -c '^        check(' tools/smoke_preview.py`); the landing run has 15
  (same pattern on `tools/smoke_landing.py`). **A smoke check is an
  interface contract. Add one when you add a screen or control.** `dev.sh`
  exits non-zero when any browser check fails.
- **`tools/shots.py before|after|--compare`** photographs the surfaces in its
  `SURFACES` list (21, measured 2026-12-13) from `fam-artifact.html`, so you
  can show a refactor did not change anything visible. The player's scrubber
  moves by itself, so compare against two captures of the same build.
- **pytest covers the interface by reading its source.** Many packet tests
  (`tests/test_implementations_*.py`, `tests/test_packet_*.py`,
  `test_interface_181.py`, `test_entry_handoff.py`) assert on the markup and
  script text of `static/index.html`.

---

## 21. Oddities a newcomer will meet

1. **Legacy demo albums.** `TOPICS` (hand-written demo topics), `BRANCHES`,
   `screen-detail`, `renderBranch` and the `screen-playall` segmented player
   are from the original prototype. **Nothing navigates to `detail`**: no
   `navigate("detail")` exists, and `renderBranch` runs only from
   `refreshTopicList` and `promoteRecoTopic`, which are themselves called
   only from inside that screen. So `playall` is reachable only through it.
   `TOPICS` is also the runtime registry for every played episode
   (`_custom`, `bank_…`, `queue_…`, `deeper_…`, `hist_…`, `xn_…`). Do not
   delete it. *Still true 2026-12-13.*
2. **Screens nothing on a rail opens.** `screen-section` (View more,
   removed §803) is still in the markup for installed clients'
   `/api/myfam/section`; `openSection` is called by nothing in the app. The
   signed-out boot opens the door (`screen-ob`, §735), not `screen-welcome`,
   which is still in the markup. *Checked 2026-12-13.*
3. **The offline shelf keeps *streamed-complete* episodes, not *heard*
   ones.** The code stores an episode once the whole stream has arrived and
   is keepable, listened to or not.
4. **`/api/progress` serves two unrelated jobs**: GET returns the loading
   steps, POST saves a resume position (§6.4). Renaming it would break
   installed clients (`old-clients`).

---

## Appendix: API endpoint → frontend callers

What `static/index.html` calls, by path (read from its `fetch` calls,
2026-12-13). `/api/audio` is called only from `fam-audio.js`.

| Endpoint | Called from |
|---|---|
| `/api/health` | boot status line |
| `/api/auth/me`, `/login`, `/signup`, `/logout`, `/password`, `/password/set`, `/reset…` | `refreshAuth`, `submitAuthForm`, `logOut`, the password screens |
| `/api/account` | `confirmDeleteAccount`, the waitlist screen |
| `/api/me`, `/api/me/qr` | `saveIdentity`, `saveAvatar`, the QR sheet |
| `/api/preferences` | `loadPrefChoices`, `savePreferences`, `saveIdentityInterests`, private search and mode |
| `/api/profile`, `/api/profile/stats` | `loadProfile`, `loadProfileStats` |
| `/api/welcome` | `loadWelcomeSamples` |
| `/api/audio` | `FamAudio.play` (search, tiles, playlists, history, queue, library, samples) |
| `/api/progress` | the loading steps (GET), `noteResume` (POST) |
| `/api/spell` | `acAsk`, `acCorrectQuestion` |
| `/api/attach` | `sendAttachment`, `removeAttachment` |
| `/api/searches/trending` | `loadTrendSearches` |
| `/api/voices`, `/api/voices/choice` | `paintVoiceControls`, `voiceItem` |
| `/api/event` | `recordFamEvent` |
| `/api/next` | `fetchEpisodeThread`, `openGoDeeperOn` |
| `/api/sources` | `fetchEpisodeSources` |
| `/api/transcript` | `fetchCaptions` |
| `/api/episode/card` | `askPlayerCard`, the loaders |
| `/api/episode/topic` | `openAddToMix` |
| `/api/history` | `noteListen`, `retitleListen`, `loadHistory` |
| `/api/listened` | who of your friends listened |
| `/api/myfam`, `/section`, `/catalog`, `/search` | `loadMyFamFeed`, `loadSectionPage`, `loadMyFamCatalog`, `runMyFamSearch` |
| `/api/circle` | `loadMyFamCircle` |
| `/api/godeeper`, `/dismiss` | `loadGoDeeper`, `dismissGoDeeper` |
| `/api/live/now`, `/api/live/matchup`, `/api/live/stock` | `refreshLiveNow`, `openMatchup`, `openStock` |
| `/api/explore/live`, `/api/teams/search`, `/api/markets/search` | `loadLiveRails`, `runLiveSearch` |
| `/api/categories`, `/episodes`, `/mine` | `loadMyCategories`, `loadCategoryEpisodes`, `toggleFollowCategory` |
| `/api/follow`, `/follow/tree`, `/follow/popular`, `/follow/preview`, `/follow/remove`, `/follow/mix` | following topics, the door's topics step |
| `/api/topics` | `loadMixes`, Add topics |
| `/api/mixes…` (incl. `/public`, `/sample`, `/fresh`, `/recommended`, `/join`, `/<id>/add`, `/<id>/share`) | the playlist screens |
| `/api/push`, `/api/push/subscribe`, `/api/push/prefs` | `loadPushState`, `subscribeToPush`, the Notifications rows |
| `/api/explorenew` | `loadExploreNew` |
| `/api/rate` | a story's heart (`likeStory`) |
| `/api/vibe`, `/api/vibes`, `/api/vibes/file`, `/api/vibe/posts`, `/api/vibe/replies/…`, `/api/vibe/story/…` | `toggleEcho`, the story editor, `unvibe`, `loadMyVibe`, `fileInFolder`, `loadVibePosts` |
| `/api/story/view`, `/viewers`, `/episode-viewers`, `/note` | stories and who viewed them |
| `/api/saved…`, `/api/saved/folders…` | the Save for Later functions |
| `/api/share` | `loadShareTargets` |
| `/api/friends…`, `/api/people`, `/api/person`, `/api/person/qr` | the friends and profile functions |
| `/api/messages`, `/thread`, `/typing`, `/groups` | the messages functions |
| `/api/notifications` | `startNotificationPolling`, `pollNotifications` |
| `/api/interest` | `loadTopic` |
| `/api/plans`, `/api/billing/…` | `loadPlan`, `openPlans`, `choosePlan`, student verification, the FAM plan invite |
| `/api/free-month/claim` | `claimFreeMonth` |
| `/api/waitlist/me`, `/api/waitlist/join`, `/api/ambassador` | `loadInviteLink`, the waitlist screen |
| `/api/invite`, `/api/invite/…` | the invite door (flow 06) |
| `/api/consent`, `/api/activation` | Terms, AI consent, the activation step |
| `/api/report`, `/api/block`, `/api/blocks` | Report and block (`moderation.py`) |
| `/api/surveys/offer`, `/answer`, `/dismiss` | the optional surveys |
| `/api/places/suggest` | the location field |
| `/api/feedback` | Report a problem |
| `/api/demo/exit` | ending a table demo |
