# Getting FAM into the App Store

`IOS_APP.md` says what the app *is*. This file is how it gets **through
Apple**: the paperwork in the order Apple checks it, what the server must
have before a reviewer touches it, the answers App Store Connect will ask for
(drafted from what the code actually stores), and how to talk to Apple so
each exchange is one round, not three.

Apple's rules move. Every guideline number here was checked in October 2026
(not re-checked 2026-12-13); re-read the current [App Review Guidelines](https://developer.apple.com/app-store/review/guidelines/)
the week of the first submission.

---

## Where things stand

*As of 2026-12-31 (PROBLEMS.md through §1052).* The app is built and on
TestFlight: version 1.0.0, build 33 the latest cut (`ios/FAM/project.yml`, §1052), bundle id
`net.familiarize.fam`, iOS 17.0 and later, iPhone only. App Store Connect was
filled in with the owner in §537. Not yet submitted for App Review.

| | Item | State |
|---|---|---|
| Paperwork | Legal entity, EIN, D-U-N-S, Apple Developer (organization) | **Owner** - Part A |
| Server | In-app account deletion, 5.1.1(v) | Built (`DELETE /api/account`) |
| Server | Sign in with Apple, 4.8 | Built (`oauth.py`); needs `APPLE_CLIENT_IDS`. The production image had no PyJWT until §303, so it could never have verified a token there; it does now |
| Server | Apple sign-in **revoked** when an account is deleted or the link removed, 5.1.1(v) | Built (`apple_tokens.py`, §301); needs `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY`, and the app sending `authorization_code` |
| Server | A person is **emailed when a report arrives** (1.2's 24 hours) | Built (`moderation.ReportAlerts`, §301); needs `MODERATION_EMAIL` or `SUPPORT_EMAIL`, and mail (`SMTP_HOST`, `MAIL_FROM`) |
| Owner | Register the sending domain with **Apple's Private Email Relay**, or reset codes to "Hide My Email" addresses bounce | Part A step 8 |
| Owner | **EU trader status** (Digital Services Act) declared in App Store Connect, or leave the EU off | Part A step 6 |
| Owner | **Data providers' terms allow a commercial app** (5.2.2) | Part B, "Gaps found in October 2026" |
| Server | Bearer sessions, `/api/v1`, client versions, `426` | Built (`ACCOUNTS.md`, `STAGING.md`) |
| Server | Universal links (`/.well-known/apple-app-site-association`) | Built; needs `APPLE_TEAM_ID`, `IOS_BUNDLE_ID` |
| Server | Load test before review traffic | Built (`tools/load_test.py`) |
| Server + web | Report content and block a user, 1.2 | Built (`moderation.py`, §222); reviewer inbox on `/admin` |
| Server + web | Consent before a listener's words go to a third-party AI, 5.1.2(i) | Built (`consent.py`, §222) |
| Server | 13 and over: a date of birth asked once when an account is let in, under 13 deleted; location and gender optional (5.1.1: only the date is required) | Built: API (`activation.py`, §411), the web screen and Settings rows (§414); the iOS screen draws the same `/api/activation`. **App Privacy labels** gain date of birth and gender (linked to the user, not tracking) and possibly coarse location - update them in App Store Connect when it ships |
| Server | Terms, privacy policy, support page (`/terms`, `/privacy`, `/support`), agreed at sign-up | Built (§223); `SUPPORT_EMAIL` set; PDFs in `docs/legal/` (`tools/legal_pdfs.py`); a lawyer's read before launch |
| iOS | The consent, report and block screens | Built: `ios/FAMSafety` (§223), linked into the app by `ios/FAM/project.yml` and compiled by the iOS workflow |
| iOS + server | In-app purchase, 3.1.1 | Built (§657): StoreKit 2 in the app (`ios/FAM/FAM/Store.swift`), verified by the server (`apple_iap.py`, `/api/billing/apple`, Server Notifications v2 at `/api/billing/apple/notifications`). The owner's App Store Connect steps are in "Plans and prices" below |
| iOS | Privacy manifest, current SDK, IPv6, network resilience, accessibility, no prototype wording | Part B, "What the iOS build must have" |
| To build | APNs push for the app (today's push is Web Push, `push.py`; the app asks for none) | Only if 1.0 sends pushes |
| iOS | The iOS app itself (`IOS_APP.md` stages 2-4) | Built: build 33 the latest cut; screen-by-screen state in `ios/FAM/PARITY.md` |

The two hard rejections (1.2 and 5.1.2(i)) are built in the server and the web
client; the iOS app must draw the same menus and the same notice from the same
endpoints (Part B), and it does (`ios/FAMSafety`, in the app). The pages App
Store Connect asks for exist (`/privacy`, `/support`).

---

## Part A - Paperwork, in the order Apple checks it

Elapsed time is mostly waiting. Start step 4 the day step 1 is done.

1. **A legal entity.** An LLC or a corporation (a Delaware C-corp if you are
   also raising money). Apple refuses DBAs, trade names and sole
   proprietorships for an organization account. *Days.*
2. **An EIN** from the IRS (irs.gov, online, free). Needed for tax forms in
   App Store Connect and for the bank. *Same day.*
3. **The company's public face**: a working website on a domain the company
   owns (`familiarize.net`), and an email address **on that domain** for the
   person enrolling (e.g. `founders@familiarize.net`). Apple rejects
   enrollments from `@gmail.com` addresses and sites that do not load.
4. **A D-U-N-S number.** Use Apple's own lookup
   (developer.apple.com/enroll/duns-lookup). It finds an existing number or
   requests one, free. *Up to 5 business days; up to 30 for a brand-new
   entity.* Dun & Bradstreet may phone to verify; answer.
5. **Enroll in the Apple Developer Program as an organization**
   (developer.apple.com/programs/enroll, $99 a year). Sign in with an Apple ID
   that uses the company-domain email and has two-factor authentication on. The
   person enrolling must be able to sign contracts for the company (founder or
   officer). Apple usually phones that person to confirm; it fails if they
   cannot say they have that authority. *A few days.*
6. **In App Store Connect: Agreements, Tax and Banking.** Accept the Free Apps
   agreement now. The Paid Apps agreement, W-9 and a bank account are needed
   only when something is sold (3.1.1); do them early anyway, since bank
   verification is slow.
   **Then declare trader status** (App Store Connect > Business, the EU
   Digital Services Act). Since February 2025 an app without it is not
   offered in the EU. As a company FAM is a trader: Apali LLC's address, phone
   and email are shown on the EU listing, and Apple sends a code to the phone
   and the email to verify them - use the Part A table's values. The
   alternative is to untick every EU storefront for 1.0.
7. **Reserve the name.** Create the app record as soon as enrollment clears;
   it holds the name. "FAM" alone is very likely taken, so have the
   alternates in Part C ready.
8. **Identifiers** (Certificates, Identifiers & Profiles). Register the
   bundle id, e.g. `net.familiarize.fam`; it can never change after the first
   upload. Turn on: *Sign in with Apple*, *Associated Domains*
   (`applinks:familiarize.net`, `webcredentials:familiarize.net`), and
   *Push Notifications* only if 1.0 sends them. Background audio is set
   in Xcode, not here.

   Two more things here, both for Sign in with Apple:

   * **A key** (Keys > +, tick *Sign in with Apple*, configure it for the
     bundle id). Download the `.p8` once - Apple never shows it again - and
     note its Key ID. The server uses it to revoke a deleted account's Apple
     sign-in (`apple_tokens.py`): `APPLE_KEY_ID` and `APPLE_PRIVATE_KEY`
     below.
   * **The email relay** (Services > *Sign in with Apple for Email
     Communication*). Register the domain in `MAIL_FROM` and the address
     itself, with SPF (and DKIM) passing. Somebody who signs in with "Hide
     My Email" has an `@privaterelay.appleid.com` address, and Apple drops
     mail to it from any sender not registered here - a password-reset
     code would silently never arrive. The waitlist admin
     (`/admin/waitlist`) counts the accounts on a relay address and their
     let-in emails waiting and sent (§960); "sent" there is not "delivered"
     until this registration is done.
9. **Server settings** once 7 and 8 exist (production and staging both, each
   its own values - `render.yaml`):

   ```
   APPLE_TEAM_ID=<ten characters, Membership page>
   IOS_BUNDLE_ID=net.familiarize.fam
   APPLE_CLIENT_IDS=net.familiarize.fam      # Sign in with Apple audience
   APP_STORE_URL=https://apps.apple.com/app/id<number>   # only once live
   APPLE_KEY_ID=<ten characters, from the key>
   APPLE_PRIVATE_KEY=<the .p8 text; a credential - dashboard or FAM_SECRETS>
   SUPPORT_EMAIL=support@familiarize.net
   MODERATION_EMAIL=<whoever reads /admin>     # else SUPPORT_EMAIL is told
   ```

   `render.yaml` asks for each of these on the production service.
   `/api/health` says which are missing: `oauth`, `apple_tokens`,
   `report_alerts`.

   Check `https://familiarize.net/.well-known/apple-app-site-association`
   returns JSON with the right app id. Apple's CDN caches it for a long time,
   so set it before the first TestFlight build that uses universal links.

### The one rule that prevents most enrollment delays

**Every record says the company's name and address exactly the same way.**
Apple compares the enrollment to D-U-N-S character for character. Fill this
in once and copy from it every time:

| Field | Value (fill in) |
|---|---|
| Legal entity name, exactly as on formation documents | |
| Entity type and state | |
| Registered street address (no PO box) | |
| Company phone number | |
| D-U-N-S number | |
| EIN | |
| Website | https://familiarize.net |
| Enrolling person, title, company email | |
| Apple Team ID (after enrollment) | |

If D-U-N-S has the name or address different from the formation documents,
fix it **at Dun & Bradstreet first** (their update process takes days) and
only then enroll. Enrolling with a mismatch stalls without a clear error.

---

## Part B - What the server must have before review

### 1.2 User-generated content - built (§222)

FAM has user-generated content in at least six places: comments (§203),
messages, vibe captions, display names and handles, avatars and cover photos,
and **Explore, which replays episodes other listeners searched**. What Apple
requires, and where each now lives (`moderation.py` says why it works the way
it does):

| Apple requires | FAM |
|---|---|
| A way to **report** offensive content | **Report** in the ⋯ of a comment, a chat (person or group), a profile, a story vibe and the player (the Explore reel is gone, §499). `GET /api/report` gives the reasons, `POST /api/report` files it. The reported thing disappears for the reporter at once. |
| A way to **block** an abusive user | **Block** on a profile, a chat and a story (`POST /api/block`). Both ways: neither sees the other's comments, messages, vibes, profile or searched episodes; neither can message, follow or tag the other; any follow ends. Settings > Blocked people unblocks (`GET /api/blocks`, `DELETE /api/block`). |
| **Terms** the listener agrees to, zero tolerance | `/terms`, agreed with an unticked checkbox on both sign-up forms (clickwrap, §228); the server refuses a sign-up from the app, the waitlist or iOS without `accept_terms` and keeps which version was agreed, when and from which client. An account without a current acceptance is asked on its first screen. Template `pages/terms.html`; have a lawyer read it. |
| **Acting on reports** within 24 hours | `/admin` > **Reported content**, oldest first, with how long the oldest has waited and an OVERDUE flag past 24h. Remove (for everybody), Suspend (remove and stop the account posting; it can still listen) or Dismiss. The reporter is never shown, even there. |
| **Published contact** | `SUPPORT_EMAIL`, printed on `/terms` and returned by `/api/report`. **Set it before submitting.** |
| A **filter** | Slurs are removed from episodes, comments, captions, messages, display names, group and mix names, and refused in handles; swearing is kept and marked E, names included (§224). Profile pictures and mix covers are checked by a model for nudity, sexual content, graphic violence, hate symbols and anything sexualising a minor before anyone else sees them (`image_check.py`, on Claude Haiku 5.5, about $0.0002 a photo). |

Somebody must read `/admin` every day while the app is in review and after.
Since §301 a report emails `MODERATION_EMAIL` (else `SUPPORT_EMAIL`): at
most one email every 15 minutes, saying how many reports wait and how long
the oldest has, with the `/admin` link. It names nobody and quotes nothing -
the content stays in the inbox. It needs mail delivery (`SMTP_HOST`,
`MAIL_FROM`); `/api/health` > `report_alerts` says whether it is on.

### 5.1.2(i) Third-party AI - built (§222)

Since November 2025 an app must **say in the app** where personal data goes
to a third-party AI and **get an explicit yes before it goes**. What is sent
to Anthropic is the listener's own words - a typed or spoken search, a Go
Deeper question, an attachment - with their local date and time. Mistral, which
reads the finished episode aloud, is named in the same notice (§1010, §1014).
Built (`consent.py`):

* **The notice** - title, body naming Anthropic, what still works without it,
  and the two buttons - is the server's (`GET /api/consent`), so the web and
  the iOS app say the same thing. The web asks before a first search, Go
  Deeper question or attachment; Settings > Privacy and safety > *Send my
  questions to AI* changes the answer.
* **The answer is kept on the server** (`POST /api/consent`), versioned: a yes
  to an older wording is not a yes to a new one.
* **The server holds the app to it.** A search, Go Deeper or attachment that
  would be written by the AI, from a client that knows to ask (`web/live`, any
  `ios/...`), is refused with `403` and `X-FAM-Consent: ai` until there is a
  yes. A replay never asks: it sends nothing. myFAM, DailyFAM and Explore
  never ask: FAM wrote their questions.
* The iOS app must show the notice on that `403` and send the request again
  after **Allow**, as the web does (`onGenerationFailed`).
* The privacy policy must say the same.

### Everything else

| Guideline | What it needs | State |
|---|---|---|
| 2.1 Completeness | A demo account and a **warm, keyed, funded backend** for the whole review (`IOS_APP.md`) | Part C, "Review notes" |
| 2.1 | The demo account is `active` (waitlist) and `unlimited` (`/api/admin/waitlist/grant`, `/api/admin/plan`), so the reviewer never sees a waitlist or quota screen | Do before submitting |
| 2.3 Accurate metadata | Screenshots of the real app, no prices or features it lacks | Part C |
| 3.1.1 Payments | The app sells only through in-app purchase and never points to the web's Stripe checkout. Quota refusals (`refusal-wording`) must not say "upgrade on the web" in the iOS app | Built (§657): the app's plans sheet is StoreKit's, at Apple's `displayPrice`, with Restore purchases; no Stripe link in the Swift. Quotas are off (`ENFORCE_QUOTAS=0`, `tiers-off`) |
| 4.2 Minimum functionality | Native client, not a web view | `IOS_APP.md` |
| 4.8 Login services | Sign in with Apple beside Google | Built |
| 5.1.1(v) with 4.8 | Deleting an account **revokes its Apple sign-in** through Apple's REST API | Built (`apple_tokens.py`, §301). The app sends Apple's `authorizationCode` with the identity token to `/api/auth/provider` as `authorization_code`; the server exchanges it once for a refresh token and revokes that on deletion or unlink |
| 5.1.1 Privacy | Privacy policy link in the app and the listing; sign-up asks only what it needs; account deletion | Policy to write; deletion built |
| 5.1.1(v) | Account deletion inside the app | Built |
| 5.2 Intellectual property | FAM speaks about news it read. Expect "do you have rights to third-party content?"; the answer is that episodes are original writing and name their sources, never reproduce articles | Have the answer ready |
| Export compliance | HTTPS through the system only: `ITSAppUsesNonExemptEncryption = NO` in Info.plist, so the question is not asked per build | Set in the Xcode project |

### Gaps found in October 2026

A review of the whole app against the guidelines, and against the common
reasons reviews stall, found these beyond the table above. Server items are
built; the rest are the owner's or the iOS app's.

**Will cause a rejection or a hold if not handled**

| # | Gap | Guideline | Who / state |
|---|---|---|---|
| 1 | A deleted account's Apple sign-in must be revoked with Apple | 5.1.1(v) | **Built** (§301); set the key (Part A 8-9) |
| 2 | Mail to "Hide My Email" addresses bounces unless the domain is registered with Apple | 4.8 in practice | Owner, Part A step 8 |
| 3 | The app must ship a privacy manifest (`PrivacyInfo.xcprivacy`): saved settings (`UserDefaults`), file dates and similar "required reason" APIs, plus any SDK's own (Google Sign-In ships one) | 5.1.1 | **Built** (`ios/FAM/FAM/PrivacyInfo.xcprivacy`); its collected types must match Part C's table |
| 4 | EU trader status, or no EU storefronts | DSA | Owner, Part A step 6 |
| 5 | The data providers' plans must allow a commercial app. `PROVIDER_ROLLOUT.md` says BALLDONTLIE's and Finnhub's free plans are non-commercial; check GNews, API-Sports and Tiingo the same way. App Store Connect asks whether you have the rights to third-party content | 5.2.2 | Owner: move to commercial plans or get it in writing |
| 6 | **The voice must be up for the whole review.** With the voice down an episode is the honest placeholder tone, which a reviewer rejects as incomplete. Hear an episode in the production voice first (`IOS_APP.md` stage 0), then watch /admin/voices from submission to approval: Mistral reads everything and nothing stands behind it (§1015), so past its daily ceiling, or if it fails, an episode stops and says so | 2.1 | Owner |
| 7 | **The waitlist.** While `WAITLIST=1`, a new sign-up from a public listing waits; reviewers sometimes sign up fresh instead of using the demo account, and "betas belong in TestFlight". The waiting screen now plays the sign-up samples (§302), so a waiting person still hears FAM; the iOS app's waiting screen must do the same from `/api/welcome`. Safest is still to run the waitlist period on external TestFlight (Part E) and submit to the App Store when it is off | 2.1, 2.2 | Samples **built** (web, and the iPhone's waiting screen from `/api/welcome`, §538); TestFlight-or-App-Store is the owner's decision |
| 8 | Build with the SDK Apple currently requires (Xcode 26 / iOS 26 SDK since April 2026, as read in October 2026 and not re-checked 2026-12-13 - check "Upcoming requirements" the week you submit); review runs on an **IPv6-only** network, so the app reaches the server by hostname, never an IP literal | 2.1 | iOS app |

**High risk, cheap to fix**

| # | Gap | Guideline | Who / state |
|---|---|---|---|
| 9 | Explore replays other people's episodes and the filter is slurs-only (swearing is kept, marked E). An explicit or hateful title in front of a reviewer is a 1.2 rejection. Read Explore by hand the day you submit; consider keeping E-marked episodes out of Explore | 1.2 | Owner decision |
| 10 | Nobody was told when a report arrived | 1.2 | **Built** (§301); set `MODERATION_EMAIL` |
| 11 | "Hey FAM" listens continuously. On iOS that is the microphone held open and the orange dot lit, which is reviewed under background modes. Leave it out of 1.0, or foreground-only and opt-in. Voice search itself moves from the browser's recogniser to `SFSpeechRecognizer` (prefer on-device) | 2.5.4, 5.1.1 | **Built foreground-only and opt-in** (`WakeWord.swift`, Settings; the microphone purpose string says so); voice search on `SFSpeechRecognizer`, on the phone where it can be (`VoiceSearch.swift`) |
| 12 | Phone sign-up is not verified (`accounts.py`: the number is stored, never checked; `sms.py`, §587, only sends the let-in text), so anybody can claim any number, and a phone-only account has no reset. **Since build 19 (§791, §809) the iPhone asks for an optional phone number** on the waitlist join and the door's account, so the App Privacy answers must list it (Part C) | 5.1.1 | Owner: keep it optional, or verify it |
| 13 | Plans and prices in the iOS app only through in-app purchase; quota refusals stay neutral | 3.1.1 | **Built** (§657) |
| 14 | The demo account must show everything: `active`, `unlimited`, with friends, messages, mixes and a vibe - and a **second seeded account** with a comment, so the reviewer can test Report and Block on a real person | 2.1, 1.2 | Owner, before submitting |
| 15 | Ship **iPhone-only** for 1.0 (no iPad screenshots or iPad layout review), but make sure it does not break when run on an iPad, since reviewers sometimes do | 2.4.1 | iPhone-only is set (`TARGETED_DEVICE_FAMILY: "1"`); not yet run on an iPad |

**Worth knowing**

* **State age-verification laws** (Texas, Utah, Louisiana; Apple's *Declared
  Age Range* API is its answer). Texas's has been challenged in court - check
  where each stands at submission. The terms say 13+; the rating will likely
  be 16+ or 18+ (Part C) - keep the two consistent.
* **Prediction-market odds** (`live_facts.forecast`, Polymarket) are spoken as
  forecasts. Fine as long as the app never links to a market or invites a
  bet (5.3).
* **The name**: search for "FAM" trademarks (5.2.1) before reserving it. The
  seller on the listing will read "Apali LLC".
* **Push** (a mix's "ready" message) needs APNs, which is not built (the
  server sends Web Push only). If 1.0
  sends pushes, ask permission when it is useful, never at first launch;
  marketing pushes need their own opt-in (4.5.4).

### What the iOS build must have

The common reasons a first submission stalls, as they apply to FAM:

* **No "demo", "prototype", "beta" or "test" wording anywhere** - in the app,
  its screenshots, or the web pages the listing links to. The web app's tab
  title said "Clickable Prototype" until §301; `static/index.html` no longer
  says it anywhere (checked 2026-12-13).
* **It must not crash or stall on a real phone.** FAM's riskiest path is a
  first play that streams while it is written: Wi-Fi to cellular mid-episode,
  Airplane mode, a phone call, AirPods pulled out. Each must resume or say
  what happened, never hang (`IOS_APP.md`, "The three things iOS breaks").
  Test on a device, not the simulator, before every external build.
* **Apple's Human Interface Guidelines and accessibility.** FAM's screens
  are custom (reels, the story editor, the player): every icon-only button
  needs a VoiceOver label, text must follow Dynamic Type, contrast must hold
  in light and dark, and the system share sheet and back gestures are used
  rather than copies.
* **Category News, not Finance.** FAM speaks about markets; Finance invites
  slower review and licensing questions.
* **Metadata matches the build**: screenshots from the real app, no feature
  listed that the build lacks ("hey FAM", live scores, pushes).
* **Generative AI is reviewed closely.** Say plainly in the review notes that
  episodes are written by AI, and point at the consent notice.
* **A new developer account waits longer.** Nothing fixes that but starting
  early and going through external TestFlight first (Part E), so Apple has
  seen FAM before the full review.

---

## Part C - The answers App Store Connect asks for

### Listing (drafts, updated for build 33 - §1052)

App Store Connect does not follow this file: with build 33 its description,
review notes and any screenshot of dailyFAM or myFAM must be replaced by hand:
dailyFAM's first screen is new (§1044-§1050), the screens have moved
(§998-§1001), cards have no description line (§1027), and the invitation's line
and the voice's company are new since build 31 (§1031).

* **Name** (30 characters): `FAM by APALI` (as App Store Connect has it).
  Alternate: `FAM: Audio Stories`.
* **Subtitle** (30): `Keep up, in short audio`
* **Category**: primary **News**, secondary **Entertainment**. A News app
  needs a licence in mainland China; leave the China storefront off.
* **Keywords** (100, commas):
  `news,audio,stories,briefing,sports,daily,explainer,catch up,trending,listen,current events,mix`
* **Promotional text** (170): `Ask about anything and hear the story in a
  couple of minutes. Follow what you care about and FAM has it ready every
  morning.`
* **Description**:

  > Type a question, and FAM tells you the story in audio, researched from
  > current sources and ready in seconds.
  >
  > Keeping up takes work, so it's easy to miss the conversation. FAM turns
  > what you care about into short audio stories, so you can be part of it.
  >
  > ASK ANYTHING - Search by typing or by voice. Choose a length from one to
  > five minutes. Every episode is researched first, and its sources are shown
  > on the player. Go Deeper picks up where an episode leaves off.
  >
  > DAILYFAM - Your friends' stories, the playlists you play most, your favorite
  > categories, stories made for you, and what's trending around the world.
  > Play a whole row hands-free with Play all.
  >
  > MYFAM - Make a playlist of the subjects and teams you follow, and FAM has
  > it written for you every morning. Explore shows what is played most, what
  > your friends are listening to, and every category.
  >
  > WITH FRIENDS - Follow friends, send episodes in messages and group chats,
  > and share a vibe: a line from an episode, posted to your story. Invite
  > somebody new with an envelope addressed to them.
  >
  > YOUR FAM - Save episodes for later, finish the ones you left part way, and
  > choose light or dark.
  >
  > You can report any message, profile or vibe, and block anyone. Episodes are
  > written with AI only after you agree.

  No prices, no "best", no other apps' names, no claims of live scores until a
  provider returns them (`live-facts`).
* **Support URL**: `https://familiarize.net/support`. **Privacy policy URL**:
  `https://familiarize.net/privacy`. **Marketing URL**: `https://familiarize.net`.

### Age rating

Apple's questionnaire has 4+, 9+, 13+, 16+ and 18+, and counts AI features,
user-generated content and messaging. Answer honestly: user-generated content
**yes**, messaging **yes**, AI-generated content **yes**, unrestricted web
access **no** (FAM does not show web pages), profanity **infrequent/mild**
(swearing is kept and marked E, `slurs-only`), mature themes and realistic
violence **infrequent/mild** (news), medical information **no**. Apple
calculated **13+** from the answers given in §537 (Social Media yes, under-13
gating no), matching the terms; an under-13 date of birth already deletes the
account (§410).
Answering low and being corrected in review costs a round.

### App privacy ("nutrition labels"), from what the code stores

Tracking: **No.** FAM shows no ads, shares nothing with data brokers and
combines nothing with other companies' data. Everything below is linked to
the user and none of it is used for tracking. It must agree with
`ios/FAM/FAM/PrivacyInfo.xcprivacy` (build 4 added Customer Support, Other
Diagnostic Data and Analytics on Other User Content; it declares the fifteen
types in the table below, checked 2026-12-13).

| Apple's type | What FAM stores | Purposes |
|---|---|---|
| Contact Info: Name | display name | App functionality |
| Contact Info: Email address | account email | App functionality |
| User Content: Photos or videos | profile, cover and group photos, attached images | App functionality |
| User Content: Emails or text messages | messages and group chats | App functionality |
| User Content: Customer support | feedback reports | App functionality |
| User Content: Other | vibes and their lines, replies and likes on vibes, survey answers, attached documents and links, and a friend's first name typed for an invitation (§1008, iPhone from build 32) | App functionality, analytics |
| Search history | `events.text` for `search`, spoken searches as text | App functionality, product personalization |
| Identifiers: User ID | the server-minted listener id | App functionality |
| Usage data: Product interaction | plays, finishes, skips, picks, shares, saves, vibes, follows | Product personalization, analytics |
| Location: Coarse location | the typed town or region (never sensed, `preferences.clean_place`) | App functionality, product personalization |
| Diagnostics: Other diagnostic data | build and device string on a feedback report | App functionality |
| Other data types | date of birth and gender from the activation step (counting, can be turned off) | App functionality, analytics |
| Contact Info: Phone number | the optional phone on the waitlist join and the door's account (§791, iPhone since build 19), used for the let-in text (`sms.py`) and as a sign-in name | App functionality |
| Purchases: Purchase history | the plan, its status and period from an App Store transaction (`apple_iap.py`, `BillingStore.record_apple`, §657) | App functionality |
| Diagnostics: Performance data | the launch report (`POST /api/client/launch`, §782): each first read's timing with the listener's id, kept in memory for `/api/admin/requests` (`request_times.note_launch`) | App functionality |

These three were added to `ios/FAM/FAM/PrivacyInfo.xcprivacy` on 2026-12-13
(the manifest now declares 15 types, one per row above). **App Store
Connect's App Privacy answers are set by hand and must be given the same three
before the next submission** - this repository cannot see them.

Not collected from the app: precise location, contacts (Find your friends
sends numbers and addresses to be matched and keeps none of them, §665 -
processed for the request only, which Apple does not count as collected),
audio (speech is turned into text on the phone where it can be, else by
Apple's recogniser, and only the words are sent), health, financial and
browsing data, crash data (no crash SDK). Revisit these tables whenever a
store is added (`DATABASE.md`).

### Info.plist purpose strings

As built, in `ios/FAM/project.yml` (`info.properties`, which is where to
change them):

* `NSMicrophoneUsageDescription`: voice search, a story's Speak, and "Hey FAM"
  only if turned on, only while FAM is on screen.
* `NSSpeechRecognitionUsageDescription`: the words of a search or a story,
  on the phone where it can be; only the finished words are sent.
* `NSCameraUsageDescription`: a photo for a profile or a group chat.
* `NSContactsUsageDescription`: Find your friends, only on its tap; FAM keeps
  none of them.
* Photos: SwiftUI's `PhotosPicker` (`PHPicker` underneath), which needs no
  permission prompt.
* `UIBackgroundModes`: `audio`, and `fetch` for the DailyFAM page's refresh
  (`FeedRefresh`, §546).

### Plans and prices

What the code sells (`billing.py`, `apple_iap.py`, `entitlements.py`):

| Plan (`billing.PLANS`) | Label | App Store product id (`apple_iap.PRODUCT_ENV`, overridable by `APPLE_PRODUCT_*`) | Tier |
|---|---|---|---|
| `student` | FAM Student (a `.edu` address verified, `STUDENT_VERIFIED_SECONDS` a year) | `net.familiarize.fam.student.monthly` | `plus` |
| `single` | FAM Single | `net.familiarize.fam.single.monthly` | `plus` |
| `fam` | FAM plan (`FAM_SEATS` = 4, the payer included) | `net.familiarize.fam.famplan.monthly` | `plus` |

Every paid plan buys `plus` (`billing.PAID_TIER`), unlimited
(`entitlements`: `PLUS_*` default to unlimited); free is one search or Go
Deeper a week (`FREE_ASKS_PER_WEEK` = 1), tiles free, half a mix
(`billing.mix_allowance`). None of it is enforced while `ENFORCE_QUOTAS=0`
(`tiers-off`), and every account gets a free month from launch
(`free-month`). **Prices are not in the code**: the App Store's are set in App
Store Connect and shown at Apple's `displayPrice`; the owner's prices in §657
were $3.99 / $9.99 / $14.99 a month (student / single / FAM plan; the owner's
figures of 2026-11-18, not re-checked 2026-12-13). The owner's App Store
Connect steps (§657): three auto-renewable subscriptions in one group with the
ids above, Family Sharing off (the FAM plan's seats are FAM's), the Server
Notifications v2 URL `https://<host>/api/billing/apple/notifications` for
production and sandbox, and the Paid Apps agreement and banking (Part A
step 6).

### Review notes (template, updated for build 4)

> FAM writes a short audio story in answer to a question. Episodes are
> written with AI (Anthropic's Claude) from current sources and read aloud by
> an AI voice (Mistral's text to speech); the sources are shown on the player.
>
> Demo account: `<email>` / `<password>`. It is a full member, so it skips the
> pre-launch waitlist that new sign-ups see. A second account, `<email2>`, is
> its friend, for trying messages.
>
> To try it: on searchFAM, type a question (for example "how does a heat pump
> work"). A first play shows a short loading screen while the episode is
> written; replays start at once. DailyFAM and myFAM are written ahead of time
> and start immediately.
>
> Before the first search the app asks permission to send the question to
> Anthropic, which writes the episode. The same notice names Parallel and
> Perplexity, which find the sources, and Mistral, which reads the finished
> episode aloud. Nothing the person asks is sent without that yes.
>
> User content: messages, profiles, vibes and replies can be reported from
> their ⋯ menu, and anyone can be blocked from their profile or a chat
> (yourFAM > Settings > Blocked people undoes it). Reports reach a person
> through our moderation inbox and are acted on within 24 hours. Support:
> `<SUPPORT_EMAIL>`. Terms: `https://familiarize.net/terms`.
>
> Account deletion: yourFAM > Settings > Delete account.

Fill the bracketed parts, keep every sentence true on the day it is sent, and
keep the backend warm from submission until approval.

---

## Part D - Talking to Apple

**One person owns the Apple relationship**: the Account Holder from Part A.
Apple's team roles let others upload builds, but enrollment, agreements and
appeals go through that person.

### The channels

| For | Where |
|---|---|
| Enrollment, D-U-N-S, account, agreements | developer.apple.com/contact - choose the topic; "Request a call" is usually fastest |
| D-U-N-S records themselves | Dun & Bradstreet, via the link in Apple's lookup |
| A rejection or a reviewer's question | **App Review** in App Store Connect, on the submission (replying there keeps the thread with the build) |
| Disagreeing with a rejection | The appeal form, developer.apple.com/contact/app-store |
| A launch or fix that cannot wait | Expedited review request, same contact page; use rarely |
| Technical questions | Developer Forums, or a code-level support request (two a year come with membership) |

### How to write to them

* **Quote the guideline number** they cited and answer that guideline only.
* **Say what changed, in the build, with a screenshot or screen recording.**
  "We added a Report option to the ⋯ menu on comments (see attached)" is
  resolved in one round; "we believe the app complies" is not.
* **Ask, don't argue.** If the rejection looks wrong, ask which screen
  triggered it before appealing. Appeals are for genuine misreadings.
* **Reply within a day.** A submission waiting on you loses its place.
* Keep every exchange in `PROBLEMS.md` under the build's version, so the
  next submission starts from what Apple already asked.

### Drafts

**D-U-N-S name mismatch (enrollment support):**

> Our enrollment for `<legal name>` (D-U-N-S `<number>`) is not completing.
> Our formation documents give the legal name as `<exact name>` at
> `<address>`. We updated our D-U-N-S record on `<date>` to match. Could you
> re-check the enrollment, or tell us which field still differs?

**Answering a 1.2 rejection:**

> Thank you. Under 1.2 we have added in build `<n>`: a Report option on every
> comment, message, profile and episode; Block on every profile, which hides
> that person's comments, messages and vibes; terms of use agreed with a checkbox at
> sign-up; and our contact `<address>`, where reports are acted on within 24
> hours. A screen recording is attached.

**Expedited review (only for a real break):**

> Version `<x>` fixes a crash that stops playback for every listener on iOS
> `<y>` (`<what happens>`). The fix is limited to `<files/area>`. We'd be
> grateful for an expedited review.

---

## Part E - TestFlight

TestFlight is how builds reach testers before the App Store, and the way
to use the waitlist period. **Running since §537**: the spike went first
(`IOS_APP.md` stage 2), then the app from build 2 (§538); build 33 is the
latest (§1052). The steps below are kept as the record of how it was set up.

### What it takes

1. **Enrollment done** (Part A 1-5). Individual accounts can use TestFlight
   too, but the app would then be published under a person's name forever;
   enroll Apali LLC.
2. **A Mac with Xcode** (the current release) and the Apple ID signed in
   under Xcode > Settings > Accounts.
3. **The bundle id and the app record** (Part A 7-8). TestFlight lives on
   the app record in App Store Connect.
4. **An Xcode project** with the bundle id, signing set to *Automatically
   manage signing* with the team, a version (`1.0`) and a build number that
   goes up on every upload. Set `ITSAppUsesNonExemptEncryption = NO` in
   Info.plist now, or every build stops at the export-compliance question.
5. **Upload**: Product > Archive, then Distribute App > *App Store Connect*
   > Upload. (Or `xcodebuild archive` + `xcrun altool`/Transporter, once
   there is CI on a Mac.) Processing takes 5-30 minutes; App Store Connect
   emails when the build appears under TestFlight.

### Internal testers - no review, today

* Up to **100 people who are users on the App Store Connect team** (Users
  and Access > +, any role; they accept the email invite).
* Create an internal group, add the build, and they install it through the
  **TestFlight** app. Builds expire after 90 days.
* **No App Review.** This is where to test on real phones from the first
  spike onward: lock-screen playback, the network changes in Part B, sign-in.
* Point it at **staging** (zero spend, `STAGING.md`) for anything that is
  not about writing quality; production for listening tests.

### External testers - a light review, then up to 10,000

* Needs a **Beta App Review** on the first build of each version (usually
  a day; later builds of the same version are often not reviewed again).
  It applies the same guidelines, more lightly - so Part B's 1.2 and
  5.1.2(i) items must be in, and a demo account given.
* Fill in **Test Information**: beta description, feedback email, privacy
  policy URL (`/privacy`), and the sign-in details for the reviewer (the
  demo account, `active` and `unlimited`).
* Invite by email or by a **public link** (up to 10,000, with an optional
  cap). A public link is the natural home for the waitlist: grant a person
  (`/api/admin/waitlist/grant`) and send them the link.
* The waitlist stays server-side and works unchanged: a TestFlight tester
  who is not `active` sees the waiting screen.

### What to set on the server for the first build

`APPLE_TEAM_ID`, `IOS_BUNDLE_ID`, `APPLE_CLIENT_IDS` (the bundle id) for
Sign in with Apple and universal links; `APPLE_KEY_ID` and
`APPLE_PRIVATE_KEY` so deletion revokes. Check `/api/health` > `oauth` and
`apple_tokens` read ready, and that
`/.well-known/apple-app-site-association` names the app, before the first
build that uses either.

---

## The order, end to end

1. Part A steps 1-6 (paperwork, in parallel with the work below).
2. Hear an episode in the production voice (`IOS_APP.md` stage 0) - met, the
   owner said in §537.
3. The audio spike, then the app (`IOS_APP.md` stages 2-4) - done; build 33.
4. Link `ios/FAMSafety` into the app target and wire it (its README) - done.
5. Run `tools/load_test.py` against staging at the tester count planned for
   the beta; fix what it finds.
6. TestFlight internal (no review), then external (reviewed - Part B must be
   in). Part E has the steps.
7. Part A step 9 settings, demo account, warm backend, review notes, submit.
