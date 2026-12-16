# Beta onboarding: invite link to signed up

Dec 15, 2026 · @Ian

## Summary

The ideal FAM invite takes five moves from link to listening: tap the link, claim a place in line, install once let in, open, listen. One FAM page guides the whole way, and someone who uses Apple types only their profile (name, @handle, place); anyone else also types an email and a password, as today (owner, Dec 16). A friend's invite puts somebody in line; it never lets them in (owner, Dec 16).

Three rules shape the flow:

- **One page guides the whole way.** Every invite opens a FAM page that says who invited you, plays a sample brief, and shows the next button.
- **Identity once, up front.** "Claim my spot" with Apple on that page creates the account in the waitlist line with the invite attached. The app recognises the person on first open.
- **Audio before setup, after a name.** "Who are you?" comes first (owner, Dec 16), then the topic picker (owner, Dec 16), then a brief is ready to play with one tap; nothing starts itself (owner, Dec 16). Listening time and alerts come after.

Today's path (audited Dec 16) takes about twelve steps in five places, sends the tester back to their email twice, opens the app on a page whose biggest button makes a second account, and asks for a typed password and a profile before any audio. Apple's two installs stay while FAM is in TestFlight, and become one App Store button at launch.

The plan assumes iPhone testers joining through TestFlight. The current-flow section was rewritten from the code in the phase 0 audit (Dec 16), which found that today's testers are let in from the waitlist by an admin and already have an account before they install; see its conflicts list before phase 1.

## The ideal flow

A tester goes from the link to audio in five moves, and every screen has one obvious button.

1. **Tap the invite link.** A FAM page opens with "\[Inviter\] saved you a spot", one line on what FAM is, and a play button on a sample brief.
2. **Claim my spot.** One button, Continue with Apple, and one confirmation. The account now exists in the waitlist line, with the inviter recorded and the two already friends. The alternative is an email address alone, as the waitlist takes today; the password is set later, on first open. The page then shows their place in line.
3. **Install, once let in.** An admin grant or an ambassador code lets them in, as today. The let-in email links back to this same page rather than to a raw TestFlight link, and the page now shows one App Store button. The App Store launch is under two weeks away (owner, Dec 16), so the two-step TestFlight panel is not built.
4. **Open FAM.** Apple's sign-in appears at once and takes one confirmation; someone who joined by email logs in and sets their password, as today. Then "Who are you?" (name, @handle, place), which stays before any audio (owner, Dec 16). The Terms, date-of-birth and AI-consent cards, where still owed, also stay before the first audio (owner, Dec 16). The welcome screen after them shows the inviter, already connected as a friend.
5. **Listen.** After the profile, the welcome screen offers a ready-made brief behind one large play button. It waits for the tap (owner, Dec 16): the inviter's latest listen, or the day's top story if the inviter is in private mode (owner, Dec 16). The topic picker comes before it, straight after the profile (owner, Dec 16). "When do you have a free ear?" and the alerts prompt follow the first listen.

Two cases sit outside the main path:

- **Stalled after being let in.** One reminder goes out a day after access is granted, to the address from step 2, if the app has not been opened. Waiting in line is not a stall.
- **Arrived without claiming.** Someone who reaches the app another way, such as a forwarded TestFlight link, signs in and lands in the line, as today: the waitlist screen, where an invite code records the inviter and an ambassador code lets them in.

|  | Today (assumed) | Ideal |
| --- | --- | --- |
| Guidance | None after the first tap | One FAM page from link to install |
| First audio | After installs, setup and account | On the page, then the moment the app opens |
| Typing | Email and password | The profile only with Apple; email, password and profile otherwise |
| FAM screens before audio | Setup screens and an account form | Who are you?, any owed Terms, date-of-birth and AI-consent cards, and one welcome screen |
| Invite on first open | Unknown to the app | Attached to the account |
| A stalled tester | Invisible | Recorded and reminded once |

## Decisions and why

Nine decisions define the flow, and each carries its reason so that a later change is deliberate.

| Decision | Why |
| --- | --- |
| A friend's invite puts somebody in line, never lets them in (owner, Dec 16) | Who gets in stays the waitlist's decision (`waitlist-gate`): an admin grant or an ambassador code. The invite still records the inviter, makes the two friends and moves the inviter up the line. |
| Every invite is a FAM link, never a bare TestFlight link | FAM controls the first screen, and the same link keeps working when the install moves to the App Store. |
| The account is created on the page, before install | It joins the line there. An install wipes whatever the link carried. An account made first is the one carry-over that needs no typing and no guessing, and it gives an address for the reminder. |
| Sign-in is Apple first, email and password second; passwords stay (owner, Dec 16) | Passwords stay so that nothing changes for accounts that already have one, and the email path keeps the sign-in it has today; no emailed-code sign-in is built. Apple comes first because every TestFlight tester already has an Apple Account. Apple issues the same user ID to a team's apps and websites, so the page and the app see one person ([Apple developer forums](https://developer.apple.com/forums/thread/762023)). |
| The page plays a sample brief | Hearing FAM is the reason to finish two installs. |
| The first brief in the app is ready-made | There is nothing to wait for and nothing to generate. The inviter's latest listen makes the first minute social. |
| The first brief waits for a tap (owner, Dec 16) | Nothing in FAM starts audio by itself (`post-episode-grid`, §686), and a sound the person did not ask for is a surprise on a phone. One large play button is the welcome screen's only action. |
| Topics come before the first listen (owner, Dec 16); listening time and alerts after it | Topics are what FAM is built from, and picking them first matches today's order. Listening time and alerts are easier decisions once the person knows what a brief is. |
| One fallback: the waitlist screen's invite code box | It covers anyone who skips the page. The gate that stops a forwarded TestFlight link from bypassing the waitlist is the waitlist itself: any new account is `waitlisted` while `WAITLIST=1`. |

One of these differs from FAM's current onboarding direction, and is signed off: the alerts prompt comes after the first listen (owner, Dec 16). The topic picker stays before the first listen (owner, Dec 16). "Account before first listen" still holds; the account moves earlier, onto the page.

## Set aside on purpose

These were considered and left out to keep the build small. Each can return if the funnel shows a need.

- **Google sign-in.** An iPhone-only beta is covered by Apple. Google returns with Android.
- **Matching by email, and a "Who invited you?" picker.** One fallback is enough.
- **A deferred deep-link service.** It matches an install back to an earlier tap ([Airbridge](https://www.airbridge.io/en/blog/deferred-deeplink-for-onboarding)). A claimed account needs no matching.
- **Topic picking on the web page.** It lengthens the page before the person has heard anything.
- **A screen recording of the install steps.** Two labelled buttons come first. A video is added only if tests show confusion.
- **"Text me the link" on desktop.** A QR code does the same job with no messaging provider.
- **Generating the first brief during setup.** A ready-made brief is instant and costs nothing.
- **A separate beta welcome screen.** One line on the welcome screen explains the orange dot.
- **Detailed logging of today's flow.** The baseline comes from counts FAM already has.
- **An App Clip, and a browser version of FAM.** Both add a new surface to build and maintain.

## Current flow

Audited from the code on Dec 16, 2026 (phase 0, task 1). A beta tester today is somebody an admin let off the waitlist, not somebody a friend invited. From the website to the first audio takes about twelve steps in five places, and the person goes back to their email twice.

### The path a beta tester takes today

The place each step happens is in bold. File references are to this repo.

1. **Website** (`/`, `static/waitlist.html`): joins the waitlist with an email address alone, and a phone number if they want. This creates the real account, `status = 'waitlisted'`, with no password (`app.py` `/api/waitlist/join`). If they came by a friend's link (`/waitlist?referralCode=`), the inviter is recorded once in `accounts.referred_by`, and the two become friends right away (`_waitlist_after_signup`). The page plays up to three kept sample episodes (`/api/welcome`). Joining in the iOS app works the same way (`AuthView`, "Join the waitlist").
2. **Waiting:** the status page shows their place in line, the samples, an ambassador-code box and "Move up the list". A friend's invite only joins the line and moves the inviter up. It never lets anyone in.
3. **Admin:** an admin grants access (`POST /api/admin/waitlist/grant`). Granting sets `status = 'active'` and `access_granted_at`, and queues the let-in email and, if there is a phone number, a text (`waitlist.py` `grant`, `_queue_notice`). An ambassador code lets someone in without a grant, and sends no email.
4. **Mail:** "You're off the FAM waitlist - you're in!" (`waitlist_notify.py`) has three drawn steps: **Get TestFlight** (the App Store), **Join the FAM beta** (the raw `TESTFLIGHT_URL`; "Accept, then Install"), and **Open FAM and log in** ("tap Log In at the top right - not Get Started"). After them comes a separate **Claim my free month** button (`/claim/<code>`). The text message carries only the claim link and says nothing about TestFlight. With `TESTFLIGHT_URL` unset, the email has no iPhone steps at all, and production had it unset on Dec 3 (§744).
5. **App Store:** installs TestFlight.
6. **Mail:** goes back to the email and taps Join the FAM beta. *Stall point:* TestFlight opens empty until this is done.
7. **TestFlight:** taps Accept, then Install.
8. **FAM:** a silent wordmark animation of about 1.8 s, then the promise page, "Never left out of the conversation.", with three buttons: Get Started, I Have an Invite and Log In (`Door.swift` `PromisePage`). *Stall point:* Get Started makes a second account. A tester did exactly that (§744), which is why the email says "not Get Started".
9. **FAM:** the Log In form. They type the email and leave the password empty, which is allowed for a let-in account with no password (`app.py` `signed_in_by_email`). Apple and Google are offered too, but only work for an account that joined with them.
10. **FAM:** "Set your password" (`PasswordFirstView`). This is a typed password, at least 8 characters.
11. **FAM:** "Who are you?": name, @handle and place, with no Skip. Then the topic picker and "When do you have a free ear?" (`YourFAM.swift` `beginEntry`; the member flow). The iPhone app has no alerts step and never asks for notification permission (`Door.swift`).
12. **FAM:** DailyFAM opens. Up to three things come on top of it, in turn: the Terms card if still owed, the date-of-birth card (`/api/activation`) and a seven-card tour. Nothing plays by itself. The first audio is a tap on a "Start here" tile, and an AI-consent card can come before it.

The invite is not lost on this path: the account, the inviter and the friendship exist before TestFlight is installed, and Log In finds them. What is lost is guidance. After step 4, FAM says nothing until the app opens, and the app opens on a page whose biggest button is the wrong one.

The web app (`/app`) is open to a let-in tester too. The email offers it to anyone not on an iPhone, which covers Android.

### The friend-invite path, built and not used during the beta

`/app?invite=<code>` opens flow 06 (§735) on the web and, through a universal link, on the iPhone: "\<Name\> saved you a seat", then the account (email and password), Who are you?, topics with the inviter's picks already chosen, and free ears. Only a not-waitlisted sign-up gets it. While `WAITLIST=1`, `_invite_link` hands out `/waitlist?referralCode=` instead, and the invite becomes a referral on a waitlist join.

On a phone without FAM installed, the universal link opens the web page. There is no deferred deep link, and `/claim/*` is not a universal link. So an invite survives an install only if the person types the code into "I Have an Invite" (`InviteCodeSheet`).

### Assumptions checked

| Assumption in this spec | What the code does | Verdict |
| --- | --- | --- |
| Testers are on iPhone and join through TestFlight | iPhone through the public TestFlight link in the let-in email. The web app is open to the same testers, and is the way in on Android. | Partly right |
| The link people receive is a raw TestFlight link, with no FAM page in front | A FAM email comes first, with three drawn steps and two links: TestFlight and the free month. The TestFlight link inside it is raw, and no FAM page sits between the tap and TestFlight. | Partly right |
| Sign-up asks for a typed email and password | Joining takes the email alone. The typed password comes on first open, as "Set your password". The iPhone app offers Apple and Google; the web has neither, by rule (`two-doors`). An emailed code exists only for password reset. | Wrong in its timing |
| The app has no record of the invite when it first opens | On the real path, the account already holds the inviter (`referred_by`) and the friendship, and Log In finds them. The friend-invite link on a fresh install does lose the invite. | Wrong for the beta path, right for friend links |
| Splash, social hero, topic picker, free ear, alerts, then an account before the first listen | For a let-in tester: promise page, Log In, set password, Who are you?, topics, free ears, then Terms, date of birth and the tour. The iPhone app has no alerts step. An account does come before any listen in the app, and nothing plays until a tile is tapped. | Wrong in its order, right about audio |
| (Unstated) The tester was invited by a friend | During the beta, only an admin grant or an ambassador code lets someone in. A friend's invite joins the line. | Wrong |

### Other findings from the audit

- **Apple and Google sign-ups drop the inviter when the account is not waitlisted.** `/api/auth/provider` calls only `_waitlist_after_signup`, which returns at once for an active account. Email sign-up also calls `_invite_after_signup` (`app.py` around 3484 and 3605). This is harmless while `WAITLIST=1`, and a bug once it is off. Not fixed here, because phase 0 changes no code.
- **An invite's friendship loses where it came from.** `_invite_after_signup` follows with `via="invite"`, but `"invite"` is not in `social.FOLLOW_VIA`, so it is stored as `""`.
- **Two links compete in the let-in email.** "Join the FAM beta" and "Claim my free month" are both buttons. The claim link signs a browser in (for an account with no password), not the app.
- **The Terms step drifted from the docs.** `APP_STORE.md` (line 162) and `ios/FAM/README.md` say an iOS sign-up must tick the Terms. The iOS waitlist join sends no `accept_terms`, provider sign-in sends `false`, and the Terms come later as a card.
- **No funnel event is logged today** beyond share-link opens. The `events` table holds taste signals (`play`, `complete` and the like) and drops a guest's events.

### Where this spec conflicts with the code or a settled rule

These need the owner's call before phase 1. All six have been decided (owner, Dec 16).

1. **Who lets a tester in.** *Decided (owner, Dec 16): a friend's invite puts people in line, not lets them in.* The ideal flow and phase 1 are updated: the claim joins the line, and the install panel appears once the account is let in.
2. **Sign-in without passwords.** *Decided (owner, Dec 16): keep passwords.* The email path keeps "Set your password" (`PasswordFirstView`, §606); no emailed-code sign-in is built. *Also decided (owner, Dec 16): add Apple on the web.* The invite page offers Sign in with Apple. This changes the `two-doors` rule, which keeps Apple and Google off the web: phase 1 updates its text in `docs/claude/product.md` and its line in `CLAUDE.md` in the same commit that adds the button. It also needs a Services ID in the Apple Developer account, added to `APPLE_CLIENT_IDS`, which already allows "any web client id". Google stays off the web.
3. **Steps before the first audio.** *Decided (owner, Dec 16): profile first.* "Who are you?" stays before any audio, as the `two-doors` rule requires; the ideal flow is updated. *Also decided (owner, Dec 16): keep them before audio.* The Terms, date-of-birth and AI-consent cards (`app-review-safety`) stay before the first brief wherever they are owed. It also conflicts with the date-of-birth activation step, the Terms card and the AI-consent card that can come before a play (`app-review-safety`).
4. **The inviter's latest listen.** *Decided (owner, Dec 16): the day's top story if the inviter is in private mode.* `private-mode` shows a private listener's plays to nobody, so a private inviter's listen is never offered.
5. **Alerts after the first listen.** *Decided (owner, Dec 16): alerts after the listen.* On the web, the alerts step leaves setup and follows the first listen. The iPhone app has no alerts step or notification permission yet ("a later version"); when it gets one, it follows the first listen too.
6. **A brief that plays by itself.** *Decided (owner, Dec 16): wait for a tap.* The first brief is one tap away on the welcome screen and never starts itself, in line with `post-episode-grid` (§686).


## Friction analysis

Three problems cause most of the pain: the trip back to the link after installing TestFlight, the lost invite, and the account wall before any audio. Severity is a judgment from the flow's shape until the funnel is measured.

| Where | What goes wrong | Severity |
| --- | --- | --- |
| Back to the link | After TestFlight installs, the App Store's Open button launches TestFlight with nothing in it. The person has to find the original message and tap the link a second time, and nothing tells them so. | High |
| First open of FAM | The invite does not survive the install: the store has no record of what was tapped ([Airbridge](https://www.airbridge.io/en/blog/deferred-deeplink-for-onboarding)). The app cannot name the inviter, connect the friend, or choose the invite onboarding flow. | High |
| Account creation | An account is required before the first listen. A typed email, a password and a verification email mean a keyboard, a rule to satisfy and one more app switch. | High |
| First page after the tap | Apple's TestFlight page carries no FAM explanation. Someone who has never heard of TestFlight sees a request to install a different app. | High |
| Wrong device or browser | A link opened on a computer, on an Android phone, or inside Instagram's or Gmail's built-in browser dead-ends or fails to hand off to TestFlight. | Medium |
| Inside TestFlight | Terms, a notification prompt and two buttons in a row (Accept, then Install) sit between the person and FAM, all in beta jargon. | Medium |
| Setup before value | Several setup screens come before the account and the first brief. Each is a decision made before hearing what FAM sounds like. | Medium |
| Invisible stalls | Nobody knows who tapped the link and stopped, so nobody can help or remind them. | Medium |
| Three identities | The waitlist email, the Apple Account email and the sign-up email can all differ. That breaks matching a tester to their waitlist place and the friends they invited. | Medium |
| Beta trimmings in FAM | The orange dot beside the app name and the screenshot feedback prompt come from TestFlight, and can read as something being wrong. | Low |

Each of these weighs more for FAM's main marketing audience of 45 to 65-year-olds, who are less practised with install flows and less likely to retry after a dead end.

## Implementation plan

The work runs in four phases, and phase 0 needs no product code.

Order: Phase 0 Prepare → Phase 1 Invite page → Phase 2 First open → Phase 3 Recover and launch. Each phase starts once the one before it is reviewed.

Phase 1 carries the most weight: the page, the claim and the launch switch are one piece of web work.

Launch timing sets the scope. The App Store release is under two weeks away (owner, Dec 16), so phase 1 ships with the App Store button from the start and the items marked beta only are skipped.

### Phase 0: Confirm and prepare

The plan rests on an assumed flow until this phase replaces it with the real one.

- [x] Audit the invite, sign-up and onboarding code, and rewrite the Current flow section from what it does. (Dec 16)
- [ ] Record one full run on a phone that has never had TestFlight.
- [ ] Take the baseline from existing counts: invites sent, TestFlight installs, accounts created, first listens.
- [ ] Write the invite message: who is inviting, what FAM is, and "two quick steps".
- [ ] ~~Rewrite the TestFlight beta description and "What to Test" text in plain language (beta only).~~ Skipped: launch under two weeks.
- [ ] ~~Use one TestFlight public link with a tester cap (beta only).~~ Skipped: launch under two weeks.
- [ ] Set up one help contact that a person answers.

Done when the real flow is written down and the next invites go out with the new message.

### Phase 1: The invite page

The page replaces the bare TestFlight link and stays in place after launch.

- [x] Invite record: code, inviter, claimed account, furthest step, timestamps. (`invites.py`, one row per visit, §919)
- [x] Invite link route that opens the page with the inviter's name and photo. (`/invite/<code>`; `_invite_link` now points here)
- [x] Sample brief player. (the front door's `/api/welcome` sample, a replay of kept audio)
- [x] Amend the `two-doors` rule (`docs/claude/product.md`, `CLAUDE.md`) for Sign in with Apple on the web, in the same commit as the button.
- [x] "Claim my spot": Sign in with Apple on the web, with an email address alone as the alternative (password set on first open, as today). It creates a waitlisted account with the invite attached (`WAITLIST.join`), then shows the place in line. With the waitlist off it is the app's own sign-up: email, password and Terms.
- [x] Install panel, shown only to a let-in account: one App Store button (`APP_STORE_URL`, which the server already reads). The two-step TestFlight version is skipped: launch under two weeks.
- [x] The let-in email's install step links to this page instead of the raw `TESTFLIGHT_URL`, once `APP_STORE_URL` is set; until then the email is unchanged.
- [x] Other devices: "Open in Safari" inside in-app browsers, a QR code on desktop, and "iPhone only for now" on Android. Android still claims a place in line, and once let in is offered the web app.
- [x] Large type, large buttons, one action on screen at a time. (19px type, 60px buttons)
- [x] Events: opened, claimed, install tapped.

Done when a first-time tester gets from the link into the line alone, with the inviter attached, and, once let in, from the let-in email to the App Store's Get button alone. Built (§919); confirmed only on a real phone against a deployment, with the Services ID registered for the Apple button.

### Phase 2: First open in the app

This phase makes the app recognise the person and play audio before asking for anything.

- [x] Offer Sign in with Apple the moment the app opens, with Log In by email and password as the alternative. The password step stays for email accounts. (`PromisePage`: Continue with Apple, then Log in with email; Get Started and I Have an Invite become links, §922)
- [x] Look up the claimed invite for the signed-in account and connect the inviter as a friend. (`POST /api/entry/welcome`; a pair either side has unfollowed is left alone)
- [x] After "Who are you?", a welcome screen with the inviter and one play button; a tap plays the first brief: the inviter's latest listen, or the day's top story when the inviter is in private mode. (`FirstBriefView`. The inviter's own searches count only if they made searches public, as the player's faces do. The top story is the first kept episode on Trending, else today's most played; with neither, the button says "Start listening" and opens the app.)
- [x] The topic picker after "Who are you?" and before the first brief, as today. "When do you have a free ear?" and the alerts prompt after the first listen. (Free ears left every flow's steps and are asked once an episode is heard to 85% and the player is closed, `FreeEarsSheet`; the tour waits behind them. The iPhone has no alerts prompt to move. The web's door is unchanged: its free ears and alerts are still steps before the account.)
- [x] Invite code screen for accounts with no claimed invite, with the waitlist as the other choice. (`InviteCodeScreen`, once per account on the phone, for an account in line whose `invited` is false; `POST /api/waitlist/invite`. It never lets anybody in.)
- [x] Events: first open, first listen started, first listen completed. (`invites.FirstRun`, one row per account: see the measurement section.)

Done when a tester who joined with Apple reaches the first brief after one confirmation, "Who are you?" and any owed cards, typing nothing else, and one who joined by email after logging in and setting a password as well. Built (§922); the topic picker also comes before the brief, as decided. Confirmed only on a phone: the Swift was written without a compiler, and the Apple button signs in an invite-page account only once the website's Services ID is grouped with the app's App ID.

### Phase 3: Recovery and launch

This phase catches the people who still stall and moves the same flow to the App Store.

- [x] One reminder email, a day after being let in, to anyone who has not opened the app. (`app._queue_reminders`, every five minutes with the let-in notices; sent by the same outbox, `notify_reminder`, once per account ever. Only to an account that was sent the let-in email, let in one to seven days ago, and with no sign of it since: no app open, no listen anywhere, no sign-in, no visit; never to a suspended or demo account. Asked again just before it is sent. Email only: the let-in text is the one text an account gets. §923)
- [x] Furthest step per invite, shown in the waitlist admin. (The Invite funnel on `/admin/waitlist`, from `GET /api/admin/waitlist/funnel`: each let-in account's steps from invite opened to listen finished, and unclaimed invite visits behind a checkbox; the headline - let-in accounts reaching a first listen, and the median time - over those let in since the stamps began, and beside it the baseline from accounts let in before, read from their first play in `events`. §923)
- [x] Found on the way: the let-in email still told iPhone users to tap "Log In at the top right", which phase 2 removed. Its iPhone steps now name Continue with Apple and Log in with email, with a drawing of that screen; the web's step is unchanged. (§923)
- [ ] ~~Launch switch: flip the config value to the App Store button.~~ Not needed: phase 1 ships with the App Store button.
- [ ] Five over-the-shoulder sessions with people aged 45 to 65, compared with the baseline.

Done when the reminder and the admin view are live, and the five sessions are compared with the baseline. Built (§923); the five sessions, and phase 0's recorded run, baseline and help contact, are the owner's.

## Measurement

The headline measure is the share of let-in accounts that reach a first listen, with the median time between the two; opened invites to claims is measured separately, since time in line is the waitlist's choice, not friction. Targets are set once phase 0 gives a baseline.

| Event | Fires when | Logged by |
| --- | --- | --- |
| `invite_opened` | The page loads, with device and browser type | Web |
| `invite_claimed` | The account exists in the line with the invite attached | Backend |
| `access_granted` | An admin grant or ambassador code lets the account in (`access_granted_at`, already stored) | Backend |
| `install_tapped` | The App Store button is tapped | Web |
| `app_first_open` | The claimed account signs in inside FAM | App |
| `first_listen_started` | The first brief begins | App |
| `first_listen_completed` | The first brief plays to the end | App |

FAM cannot log inside TestFlight, between `install_tapped` and `app_first_open`. App Store Connect's public-link counts of views and installs cover that gap ([Apple](https://developer.apple.com/testflight/)).

## Measurement: where each event would be logged

Proposed in phase 0, task 2. Shown on `/admin/waitlist` since phase 3 (§923). Built in phases 1 and 2: the invite page's steps per visit (`invites.InviteVisits`, §919), the app's per account (`invites.FirstRun`, §922). `app_first_open` is stamped by `/api/auth/me` from the iPhone app (`X-FAM-Client: ios/...`) rather than `/api/client/launch`, which is sent before a fresh install has signed in. `first_listen_started` is stamped with the play row; `first_listen_completed` with the first `complete` event.

**Recommendation:** keep the funnel out of the `events` table. Its kinds are taste signals that the ranker reads, and `_remembers` drops a guest's events, while an invite opener is a guest. Instead, the phase 1 invite record carries one timestamp per step, plus the device and browser for the open. A new store opened through `data_path(...)` and `db.connect`, as `storage-durability` requires, holds it. The furthest step is then just the latest timestamp that is set.

| Event | Where it would be written | Proxy available today, for the baseline |
| --- | --- | --- |
| `invite_opened` | The invite page posts `POST /api/invite/{code}/open` from its own script, the way `/s/` pages post `/api/share/{id}/open`, so crawlers are not counted. | None for a friend's link. For the let-in email: `notify_email` rows sent in `waitlist_outbox`. |
| `invite_claimed` | Backend, in the claim handler, where the account and invite are joined. That is where `_waitlist_after_signup` and `_invite_after_signup` run now. | `accounts.created` with `referred_by` set. For the let-in path: `access_granted_at`. `free_month_earned_at` shows who tapped the email's claim link. |
| `access_granted` | Already stored: `accounts.access_granted_at`, set by `Waitlist.grant` and the ambassador code. The invite record copies it. | Present today. |
| `install_tapped` | The invite page posts `POST /api/invite/{code}/step` when "Install FAM" is tapped. | App Store Connect's public-link views and installs. |
| `app_first_open` | Backend, stamped once per account by `/api/client/launch` (`app.py:9298`). The iPhone app already calls it with a token on every launch; today it is kept only in memory. | None that persists. |
| `first_listen_started` | Already logged: the first `play` row for the account in `events`, written as the stream starts (`app.py` around 18324). The funnel copies its time onto the invite record. | The first `play` per account. Corrected in phase 2: plays in private mode *are* recorded as play rows (private mode shows them to nobody); only a private search's play is not. The stamp follows the play row, so it records nothing the row does not, and names no episode. |
| `first_listen_completed` | Already logged: the first `complete` row. The iPhone app sends it at 85% heard (`NowPlaying.swift`), which is FAM's existing meaning of finished (`op-friend-profile`). It is proposed instead of "to the end". | The first `complete` per account. |

The baseline for phase 0 comes from the counts above over the beta so far: grants, let-in emails sent, free months claimed, accounts with a first play and with a first complete, and App Store Connect's installs. The time from `access_granted_at` to the first `play` is the nearest thing today to the headline measure. That needs production data, and `admin_tracker.py` already has recipes for accounts and plays.

## Risks and checks

Six things could undo the flow, and each has a check in the plan.

| Risk | Check |
| --- | --- |
| Sign in with Apple on the web misbehaves outside Safari. Developers report embedded browsers falling back to a typed Apple login form ([Apple developer forums](https://developer.apple.com/forums/thread/740376)). | The page sends in-app browsers to Safari before the claim button appears. Phase 1 tests the claim in Safari, Instagram and Gmail on a real phone. |
| The page and the app see two different people. | Apple gives one user ID per developer team across apps and websites. The web sign-in and the app stay in the same team, verified with a test account before anything is built on it. |
| The TestFlight public link is forwarded to people with no invite. | Every new account is waitlisted while `WAITLIST=1`, whatever invite it has, and the public link carries a tester cap. |
| A TestFlight build stops working 90 days after upload ([Apple](https://testflight.apple.com/)). | A fresh build goes up before the 90-day mark while the beta runs; with launch under two weeks away, only the current testers depend on it. |
| Beta-only work is thrown away at launch. | Launch is under two weeks away (owner, Dec 16), so the three beta-only items (the TestFlight text, the two-step panel and the tester cap) are not built. |
| The ready-made first brief misses the person's interests. | Their topics are picked just before it, so the rails behind the welcome screen already fit them, and first-listen completion is tracked. |

## Moving this into Claude Code

This file is a living spec for the FAM repo, and Claude Code's first job is the phase 0 audit, with no code changes.

1. Commit this file to the repo as `beta-invite-onboarding-spec.md` (done: at the repo root).
2. Keep the reason next to every decision. A spec that explains why prevents a later session from quietly reversing a choice.
3. Start Claude Code with the kickoff prompt below.
4. Run one phase per branch and pull request, each reviewed before the next begins.
5. Update the spec in the same commit as any behaviour change, so the file always matches the app.

```text
Read beta-invite-onboarding-spec.md in full before changing anything.

Task 1 (no code changes): audit the current path from invite link to first listen.
Trace how invites and beta links are created, the sign-up and sign-in code, and the
onboarding screens in order. Rewrite the spec's "Current flow" section from what the
code does, and list every assumption in the spec that turned out to be wrong.

Task 2: propose where each funnel event in "Measurement" should be logged.
Then stop and wait for review.

Rules: one phase per branch and pull request. Do not start a later phase until the
earlier one is reviewed. Where the spec conflicts with the code, flag it and ask
instead of choosing. Update the spec in the same commit as any behaviour change.
```

Some work sits outside the repo, and Claude Code cannot do it:

- App Store Connect: the TestFlight beta description, "What to Test" text and public link.
- Apple Developer account: enabling Sign in with Apple for the web page as well as the app.
- Domain setup for the short invite link.
- An email provider for the reminder.

## Open questions

Seven answers settle the plan, and the phase 0 audit can supply the technical ones.

- [x] Is the beta iPhone-only, and does it go out by TestFlight public link or by emailed invites? *Audit:* an emailed let-in notice carrying the public link (`TESTFLIGHT_URL`); the web app is open to the same testers, so not iPhone-only.
- [x] What does a tester receive today, and from whom? *Audit:* the automatic let-in email (and a text) sent when an admin grants access; see Current flow, step 4.
- [x] How do people sign up today, and does the app know who invited them? *Audit:* email alone on the waitlist, password set on first open; yes, `referred_by` and the friendship exist before install.
- [x] How close is the App Store launch? *Owner, Dec 16:* under two weeks, so the beta-only items are skipped.
- [x] The first listen before the topic picker? *Owner, Dec 16:* no, topics before the listen. Alerts after the first listen: signed off.
- [x] Does a friend's claimed invite let a tester in, or put them in line? *Owner, Dec 16:* it puts them in line.
- [x] Keep passwords, or sign in by Apple and emailed code only? *Owner, Dec 16:* keep passwords.
- [x] Audio before or after "Who are you?"? *Owner, Dec 16:* profile first.
- [x] Should the first brief play by itself? *Owner, Dec 16:* no, it waits for a tap.
- [x] What plays first if the inviter is in private mode? *Owner, Dec 16:* the day's top story.
- [x] Do the Terms, date-of-birth and AI-consent cards stay before the first audio? *Owner, Dec 16:* yes.
- [x] Sign in with Apple on the web invite page? *Owner, Dec 16:* add it; the `two-doors` rule is amended in phase 1.
- [x] Alerts after the first listen, on the web? *Owner, Dec 16:* yes.
- [x] Is there a FAM website and codebase where the invite page can live, such as the waitlist page? *Audit:* yes - `static/waitlist.html` at `/` already reads a referral code and plays samples; `/app?invite=` is flow 06.
- [x] Can a brief be played publicly on a web page, and can a new tester be shown the inviter's latest listen? *Audit:* kept samples (`/api/welcome`) and shared episodes already play for anyone; the inviter's latest listen only when they are not in private mode (conflict 4).

## Sources

- [Testing Apps with TestFlight](https://testflight.apple.com/), Apple: tester steps, what the invitation shows, the orange dot, the 90-day build limit.
- [Beta testing made simple with TestFlight](https://developer.apple.com/testflight/), Apple: public links, tester limits, public-link metrics.
- [Sign In with Apple; same account on multiple apps?](https://developer.apple.com/forums/thread/762023), Apple developer forums: one user ID across a team's apps and websites.
- [iOS 17.1 breaks Sign-In with Apple (JavaScript) within WKWebView](https://developer.apple.com/forums/thread/740376), Apple developer forums: embedded-browser behaviour.
- [Deferred Deeplink for Onboarding](https://www.airbridge.io/en/blog/deferred-deeplink-for-onboarding), Airbridge: why link context is lost at install and how it is restored.
