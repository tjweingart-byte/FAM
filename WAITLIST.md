# FAM Waitlist

> **As of 2026-12-13 (PROBLEMS.md §1-§888).** Last material changes: the
> join takes an optional phone number (§791); an Ambassador code lets a
> waitlisted account in at once (§649); a shared playlist plays for anyone
> (§741, §768); letting somebody in emails and texts a claim link (§587,
> §720, §744); every account's free month runs from launch (§656).

The pre-launch waitlist: a real FAM account, `status = 'waitlisted'`, and a
server-side gate that keeps the app closed to anybody who is not `active`.
The build spec the owner wrote is kept verbatim below. **Decisions** records
every place the build answers a question the spec left open or differs from
it, with the reason, so a later session does not quietly undo one. Update this
section when a decision changes, including why.

## How it works

* **Switch:** `WAITLIST=1` (production, set in the Render dashboard, not in
  `render.yaml`) closes the app. Launch is `WAITLIST=0`. Off, the app is
  exactly what it was, and every new account starts `active`.
* **Accounts:** `accounts.db` gains `status` (default `active`, so every
  existing account is backfilled active), `referred_by`, `referral_code`,
  `vl_referral_code`, `vl_participant_id`, `waitlist_joined_at`,
  `access_granted_at` - added the way every column in this repo is, by
  `ALTER TABLE` at startup (`accounts.py`). While the gate is on, every route
  that creates an account (email, phone, Google, Apple) writes `waitlisted`
  in the `INSERT` itself (`AccountStore.new_account_status`).
* **The gate** (`app._waitlist_refusal`, inside the session middleware):
  since §743 a waitlisted account asking for `/app` or `/index.html` is
  served the web app, which shows its own waitlist screen (place, Ambassador
  code, invite link, Log out, Delete account); a kept release (`/v/*`) sends it to
  `/app`, and a playlist link (`/m/*`) is the playlist's own page (§741). The bare address `/` is the website for everybody (§719). A guest
  at `/app` is served the app's front door - Get Started, Sign Up and an
  invite all make the account **in the app** (§743; before it, Sign Up
  went to `/waitlist`), and its Log In signs a member in and shows anyone
  still in line their place there - except a referral link
  (`/?referralCode=x`), which goes to `/waitlist` with the query string kept. An admin typing an email that already has an account
  into the join form is signed in and shown the admin preview (§233). Any `/api/*` call answers 403 with
  `X-FAM-Waitlist`, except `app.WAITLIST_OPEN_PREFIXES` (`/api/auth/*`,
  `/api/waitlist/*`, `/api/admin/*`, `/api/thumb/*`, `/api/image/*`,
  `/api/logo/*`, `/api/team-logo/*`) and `WAITLIST_OPEN_PATHS`
  (`/api/health`, `/api/alive`, `/api/voice/register`, `/api/client-status`,
  `/api/me`, `/api/preferences`, `/api/welcome`, `/api/account`,
  `/api/ambassador`, the Stripe and Apple billing notifications, and
  `/api/demo/claim`, §847),
  any request carrying an admin credential or from an admin account (an
  admin is never in line, PROBLEMS.md §216), a shared episode's own two
  calls (decision 10), a shared playlist's replays (`_shared_mix_request`,
  §741), and the landing page's samples: `/api/audio` for exactly one of today's three sign-up
  samples as a replay (`_welcome_sample_request`, PROBLEMS.md §190). The
  status page (`/waitlist/me`) plays the same samples, above the place card
  (§302), through the same door - a guest or a waitlisted account alike.
* **One browser, many accounts** (§190): joining from a browser that already
  holds an account's session makes a new account on a fresh listener id and
  moves the browser onto it; the earlier account still signs in.
* **Pages:** `static/waitlist.html` (landing at `/waitlist`, status at
  `/waitlist/me`) and `admin_ui/waitlist.html` (`/admin/waitlist`).
* **API:** `POST /api/waitlist/join`, `GET /api/waitlist/me`,
  `GET /api/admin/waitlist`, `POST /api/admin/waitlist/grant`
  (`{"user_ids": [...]}` or `{"top": N}`), `POST /api/admin/waitlist/cutoff`.
* **Viral Loops** (`viral_loops.py`): every call is a row in
  `waitlist_outbox`, delivered in the background and retried
  (`waitlist.RETRY_DELAYS`: 1 min, 5 min, 15 min, then hourly for as long
  as it takes). With no token, which is every
  test and every staging deploy, nothing is sent and the calls wait.

## Decisions

1. **Branch.** The spec names `feature/waitlist`; the work is on the branch the
   session assigned, and reaches `Main` through `staging` like everything
   else (`STAGING.md`).
2. **The app is closed until `active`** (the owner, 30/09). This reverses
   "an account gates what is kept, never what is heard" for as long as
   `WAITLIST=1` - see `docs/claude/constraints.md`, rule `waitlist-gate`.
   Guests are closed out too: a guest door would make the waitlist optional.
3. **Sign-up is the email and an optional phone number** (the owner, 12.7,
   PROBLEMS.md §791: "an email and an optional phone number"). The website's
   join and the app's door and Sign up show one optional phone box under
   the email, with the consent line carriers check (§596); the number is
   kept on the account and is what the let-in text is sent to. iOS's join
   still sends the email alone. Everything else is §749's:
   *§749:* **Sign-up is the email alone - no Terms box, no profile, no password**
   (the owner, 12.3, PROBLEMS.md §749): "They should only have to put their
   email in, not agree to the terms and conditions in, and not put any other
   information in. This should all come once they are off of the waitlist."
   The website, the app's door and Sign up, and iOS all join with the email
   alone; the Terms are asked on the app's first screen once let in
   (`checkTerms`) and the profile is the app's first run.
   *§606 (superseded in part):* **Sign-up is the email and the Terms box - no password** (the owner,
   13/11, PROBLEMS.md §606, reversing §571): "a user should only have to put
   their email in". Let in, the account is recognised - the browser that
   joined is still signed in, and the let-in link (`/claim/<code>`) signs a
   passwordless account in on any device - and the app's first screen is
   **You're in. Set your password** (`/api/auth/me` `password_needed`; iOS
   `PasswordFirstView`). Signing in to it by email says how it gets in
   instead of "do not match". The let-in email and text say the link sets
   the password. Once one is set, the link only claims the month.
   *§571 (superseded):* **Sign-up is the email and a password, then the Terms box, in one step**
   (the owner, 12/11, PROBLEMS.md §571, reversing §296): the password is set
   on the account as it is made. A join with no password (an installed
   client) still works as §296 made it; such an account is offered "Set a
   password so you can sign back in" on the status page and "Set a password"
   in Settings. `/admin` shows whether "Forgot password?" is on.
   *§296 (superseded):* **Sign-up is the email alone** (the owner, 21/10; it
   was email and password). No password is asked for: the account is made
   with none, signed in on the browser that joined, and another device gets
   in by "Forgot password?", which sets the first one - so SMTP must be
   configured for that way back to exist. An address that already has an
   account is refused and the sign-in opened; the email alone never signs
   anybody in. *Before §296:* **Sign-up is email and password** (the owner: Apple and Google are not
   offered until the Apple Developer Program is in place). The landing page
   asks for the email, then a password - the app's own sign-up, so the account
   is the one the app opens with. The provider route still honours
   `referral_code` for the day it is offered.
   *Reconciling with CLAUDE.md `op-identity`* (email/phone/Google/Apple): that
   rule describes what the server supports - `/api/auth/signup` takes an email
   or a phone, `/api/auth/provider` verifies Google and Apple tokens - and every
   one of those routes writes `waitlisted`. What this decision limits is the
   join itself (`/api/waitlist/join`): an email, and since §791 an optional
   phone number that is kept for the let-in text - never a way to sign in
   on its own, and no password or profile until let in (§749).
4. *(Narrowed by §587, §720, §744.)* **Viral Loops sends the welcome and
   referral email** (the owner). **FAM sends the let-in notice itself**:
   `Waitlist.grant` queues `notify_email` (if the account has an address)
   and `notify_sms` (if it has a phone) in the waitlist outbox beside Viral
   Loops' `flag`; `waitlist_notify.drain` sends them through `mail.py`
   (SMTP) and `sms.py` (Twilio), each with a `/claim/<code>` link, and with
   `TESTFLIGHT_URL` set the email carries the TestFlight steps
   (`rule:waitlist-notice`).
5. **Place in line is counted in FAM, not asked of Viral Loops.** Ordered by
   invites (accounts that joined with your code), then by join time. One
   source for the status page, the admin table and "grant the top N"; it works
   on staging, which cannot reach the vendor, and during an outage.
6. **Invite codes are FAM's own**, minted at join, so a link handed out
   before Viral Loops answered still works. Links are
   `/waitlist?referralCode=<code>` - `referralCode` is the parameter Viral
   Loops' own links use. The vendor's code for each person is stored
   separately (`vl_referral_code`) and used only to name the referrer when
   registering an invitee with it.
7. **Friendship is two follows.** FAM has no friends table: a friend is a
   mutual follow, derived. A referral writes both follows at signup, so Your
   FAM on the waitlist and Your Friends in the app are the same rows.
8. **Admin is `FAM_ADMIN_ACCOUNTS`, not an `is_admin` column.** The app
   already had admin accounts and a server-side check (404 for anybody else);
   the spec allows admin to "live elsewhere". `/admin/waitlist` signs in the
   same way `/admin` does, every load.
9. **SQLite has no row-level security**, so the visibility rules live in the
   endpoints: search (`/api/people`) never returns a waitlisted account;
   `/api/person` and follow (by handle or id) treat one as not found unless
   the two are already in each other's graph; `/api/friends` labels them
   `waitlisted` ("Still on the waitlist"); `/api/messages` refuses to send
   from or to one.
10. **Anyone can listen to a shared episode, waitlist or not** (the owner,
    01/10; this reverses the first build, which closed share links too).
    `/s/<id>` is open, and so are the two calls its page makes: counting the
    open, and `/api/audio` - but only for exactly what was shared (that
    question at that length, `surface=share`, nothing attached;
    `ShareStore.is_shared`), so the share page is not a way into the rest of
    FAM. Its "Join FAM" door goes to `/waitlist` (§319). *Mix links
    (`/m/<id>`) were closed here; since §741 and §768 a shared playlist's
    page (`static/playlist.html`) plays its written episodes for anyone,
    through the same narrow door (`_shared_mix_request`) - see `SHARING.md`.*
11. **A complete profile is a name, a handle and at least one topic.** A
    photo is offered, not required. Topics are the app's own interests
    (`/api/preferences` `interests_all`), saved the same way the app saves
    them.
12. **"Watch the video" is not drawn** - there is no video yet, and a control
    with nothing behind it is worse than none. The hero photo is a drawn dusk
    gradient until there is a licensed image (set `--hero` on `.landing`;
    the dusk is drawn on `.hero`, the sign-up screen, and inherits it).
13. **The waitlist rules end at launch, not when each row changes.** Hidden
    from discovery and no messaging apply only while `WAITLIST=1`; setting it
    to 0 lifts them for everybody, including anyone never granted, so launch
    is one switch rather than a cleanup of rows.
14. **A waitlisted account can be deleted** (Delete account on the status
    page; `/api/account` is open to them). Deleting removes it from FAM; it
    does not yet tell Viral Loops, so the address stays with the vendor until
    it is removed there by hand.
15. **One invite code credits at most `WAITLIST_REFERRALS_PER_HOUR` (20)
    invites an hour.** Nothing about a signup is verified, so without a cap a
    script with one code and made-up addresses could buy the front of the
    line. The cap is keyed on the code because it is the one thing such a
    script cannot vary (an address can be forged per request). People past
    the cap still join; they do not move the inviter up. "Grant the top N"
    is still a person's decision - look at the table before granting.
16. **Viral Loops calls are sent once and given up on when refused.** One
    drain runs at a time, so no call is sent twice; a 4xx other than 408/429
    is a refusal retrying cannot change, finished with its error kept and
    shown on the admin page.
17. **A join at `/waitlist` is always a waitlist join** (the owner, 02/10,
    PROBLEMS.md §192) - except with a right Ambassador code (§649, decision
    23). *(The rest of this decision - Sign Up sending everybody here, the
    password typed twice, "Edit your profile" - is superseded by §743 and
    §749: joins happen in the app too, and there is no password or profile
    on the waitlist.)* It used to follow `WAITLIST`, so with the switch unset
    a join made an active account and dropped the person on the app's
    sign-up screen. The gate now decides only whether the app is closed. The
    app's Sign Up sends everybody here; the form takes the password twice;
    the status page shows the exact place, the invite link and "Edit your
    profile" (date of birth, location, phone and interests added).
18. **Under the sign-up, the landing page says what FAM is** (the owner,
    03/10, PROBLEMS.md §198): what an episode is, the old way against FAM,
    Search / DailyFAM / myFAM each with real screens of the app, friends, the
    founders, and a last Join button that scrolls back to the form.
    **Since §698 the page opens on a homepage instead** - a header, the
    headline and the app in a collage; six screens behind six tabs and the
    player, each walked through one callout at a time; the mixes; three
    problems with their answers - then the video, the founders, and the
    sign-up form at the foot. The header's buttons lead to that form. Four
    of the screens are `static/landing/home/*.jpg`, photographed from the preview build by
    `python tools/landing_shots.py` (run it after `build_preview.py` whenever a
    pictured screen changes); nothing in the section plays. The pictures
    show only tiles with a painted picture (real cards cut from the app's
    screens, in `tools/landing/tiles/`), made-up friends' names and a
    cover on the Morning mix (the script's docstring says how). The founders'
    photo is `static/founders.jpg` (no metadata); without the file the frame
    holds their initials. The page ends with the copyright line. The status
    page shows the same section, moved into its own view, from "Learn more
    about FAM" (decision 20).
19. **The section tells why FAM exists** (the owner, 04/10, PROBLEMS.md §199):
    FAM is social information, not social media. The tagline under both
    wordmarks and the intro say so. Since §246 the section is the FAM
    Doctrine (`docs/doctrine/`), in its own words: the problem with how
    information reaches us, its three parts taking turns (what you're shown,
    the audio problem, the people around you), what they add up to
    (information isolation), the cure (social information), then the same
    group chat without FAM and with it, before the product.
20. *(Superseded by §749: no profile on the waitlist at all; the gear
    holds Sign out and Delete account.)* **The profile comes straight after joining; the status page has a gear
    and "Learn more about FAM"** (the owner, 07/10, PROBLEMS.md §215). Joining
    lands on `/waitlist/me?setup=1`: the profile and nothing else - the app's
    sign-up fields (name, handle, photo, location, interests) plus date of
    birth and phone - with **Skip for now** at the top right. Saving or
    skipping both go to the status page. The "Edit your profile" card is gone;
    the profile is reopened from the settings gear at the top right (which
    replaced the monogram/dot). At the top of the status page, a pill in Go
    Deeper's yellow, **Learn more about FAM →**, opens the landing page's
    "What is FAM" section in its own view, with "Back to your spot" (and its
    last button) returning to the place in line. Signing in skips setup.
    Since the 10.8 packet (PROBLEMS.md §291) **Skip for now** is greyed until
    the name and the phone number are in; pressed early it says "Please fill
    out required fields before continuing" with only an X. Skipping keeps
    what was typed: the name on the account (`display_name`, found by the
    friend search until a handle goes with it), the number, the date of birth
    (typed MM/DD/YYYY) and the place. Country and state are lists that can be
    typed into, the state's list the country's own (`static/places.json`,
    written by `tools/build_places.py`); the city stays typed.
21. *(Superseded by §656, the owner 11.18: **every account** has the free
    month, earned or not, from the admin-set launch day
    (`free_month_starts`), or from the day the account was made if that is
    later (`accounts._with_free_month`, `free_month_window`). Five friends no
    longer change what anyone gets; the counter, the dots and the stamp
    stay - `rule:free-month`.)* **Five friends earn a free month** (the owner, 13/11, PROBLEMS.md §577).
    The share card says "Share the waitlist to five friends to earn a free
    month!" and draws five dots, one per friend who joined with the link
    (`referred_by`, the invites that already order the line). The fifth
    stamps `accounts.free_month_earned_at`, once, never cleared - a friend
    deleting their account does not take it back. The month is a month of
    "plus" and runs from **the day the whole app goes live**, the same
    month for everyone, set by an admin on `/admin/waitlist`
    (`waitlist_settings.free_month_starts`, `POST
    /api/admin/waitlist/free-month`). Until then it is earned and waiting.
    It only ever raises a plan (`AccountStore._with_free_month`). While
    `ENFORCE_QUOTAS=0` every tier is unlimited, so nothing changes until the
    tiers are on.
22. **Still open (ask the owner):** what each unlock gives (the tiers are
    `WAITLIST_UNLOCKS`, default `1,3,5`); one label ("Your FAM" / "Your
    Friends") or two. (Whether completing a profile moves anyone up is moot
    since §749: there is no profile on the waitlist.)
23. **An Ambassador code is a waitlist pass** (§648, §649). An admin mints
    `FAM-XXXX-XXXX` on `/admin/ambassadors`; entered by a waitlisted account
    (the status page, iOS's `WaitlistStatusPage`, or the join form's optional
    `ambassador_code`) it lets them in at once (`app._admit_ambassador`,
    `grant` with no let-in notice) with a free unlimited plan, revocable
    (`rule:ambassadors`). A wrong code at the join still joins them, and
    says so.

## Viral Loops setup

1. Create a campaign from the pre-launch / waitlist template.
2. Set its website URL to `https://<fam-domain>/waitlist`.
3. Leave rewards to FAM for now (unlocks are counted here).
4. Turn on the emails Viral Loops should send (welcome, referral,
   access granted); FAM sends none.
5. Copy the Campaign ID into `VIRAL_LOOPS_CAMPAIGN_ID` and the API token into
   `VIRAL_LOOPS_API_TOKEN` on the `fam` service (never staging; the public
   token is not needed - nothing from Viral Loops runs in the browser).
6. No webhooks.
7. Turn on disposable-email blocking and fraud/duplicate detection.

The request shapes in `viral_loops.py` follow the v3 reference but could not
be checked against the live docs from the session that wrote them (the docs
hosts were blocked). After the keys are set, watch `/api/health`
(`waitlist.outbox_pending`) and the admin page's Viral Loops line: a
misshapen request shows there as a retried error, and nothing is lost.

---

# The build spec, as written


Living spec for the Claude Code session building the FAM pre-launch waitlist.
Branch: `feature/waitlist` (off `main`). Keep this file in the repo and update it when a decision changes, **including the reason**, so later sessions don't quietly undo decisions.

Design reference: the two waitlist mockups (landing page + "Founding FAM member" status page) and the existing YourFAM profile screen. Ian will attach them to the session.

---

## 0. First task: tell Ian what to set up in Viral Loops

Before writing any Viral Loops integration code:

1. Look through the repo: framework, auth, database, how migrations are run, how env vars and secrets are handled, and how the existing profile and friends data is modeled.
2. Read the current Viral Loops developer docs (https://developers.viral-loops.com and https://documentation.viral-loops.com) to confirm the endpoints, auth headers and referral-link format this spec assumes.
3. **Stop and send Ian a short checklist** of exactly what to create and copy from the Viral Loops dashboard. Use the list in §7 as the starting point, corrected against the docs. Include the env var names you'll read each value from.
4. Also report anything in the repo that conflicts with this spec (e.g., profiles already have a status field, or friends are stored differently than assumed). Don't guess your way around a conflict; ask.

You can build everything that doesn't depend on Viral Loops (migration, pages, admin) while waiting for the keys.

---

## 1. Core principle: one database, one account

A waitlist signup **creates a real FAM account** in the existing FAM database, with `status = 'waitlisted'`. Profile setup on the waitlist page writes to the **same profile record** the app uses.

**Why:** when someone gets access, nothing has to be transferred. Their profile, @handle and friends are already there, and granting access just changes `status` to `active`. Keeping a separate waitlist store would mean a migration step at launch, and that step is where data gets lost.

**Viral Loops is a supporting service, not the source of truth.** It handles referral links, the leaderboard/place in line, and fraud/duplicate protection. FAM's database owns identity, profiles and friendships.

---

## 2. Data model changes (one migration)

Add to the existing profiles/users table. Adapt names to the codebase's conventions.

| Field | Type | Notes |
|---|---|---|
| `status` | enum `waitlisted` \| `active` | Default `waitlisted` for new waitlist signups. **Existing users must be backfilled to `active`.** |
| `referred_by` | FK → profile id, nullable | Who invited them. Set once at signup, never changed afterward. |
| `referral_code` | string, unique | Their own invite code (from Viral Loops if it provides one, otherwise generated). |
| `vl_participant_id` | string, nullable | Viral Loops participant reference, if the API returns one. |
| `waitlist_joined_at` | timestamp | Tie-breaker for ordering. |
| `access_granted_at` | timestamp, nullable | Set when the admin grants access. |
| `is_admin` | boolean, default false | Gates `/admin`. Can live elsewhere if the app already has roles. |

`handle` must be **unique** and case-insensitive. If a unique constraint doesn't exist already, add one.

Friendships: when an invitee signs up with a valid referral code, **create a friendship between inviter and invitee right away** in the app's existing friends table/model.
**Why:** "Your FAM" on the waitlist and "Your Friends" in the app are the same people. Storing them in the real friends table means the carryover happens automatically.

Test the migration against a dev copy of the database before merging. It touches the live profiles table.

---

## 3. Public waitlist flow

### 3a. Landing page (`/waitlist`, or the root landing page if Ian prefers)
- Matches the mockup: FAM wordmark, headline, email field, "GET EARLY ACCESS", "Watch the video."
- Reads the referral code from the URL (use the param name Viral Loops' referral links actually use; confirm in the docs) and keeps it through sign-in.
- Signing up uses **the app's existing sign-in method**, so the account created here is the one they later open the app with. Don't build a separate email-only list.

### 3b. Signup handler (server-side)
1. Create or get the account with `status = 'waitlisted'`.
2. If a valid referral code is present and belongs to someone else: set `referred_by` and create the friendship. Ignore self-referrals and codes that don't exist.
3. Register the participant with Viral Loops (`POST /campaign/participant`), passing the referrer so their rank updates. Store the returned ids and codes.
4. If the Viral Loops call fails, **the signup still succeeds.** Log it and queue a retry. **Why:** a vendor outage should never lose a signup.

### 3c. Status page (`/waitlist/me`, signed in)
Matches the second mockup:
- "Ian, you're a Founding FAM Member · #4,821": place in line.
- "742 places until full access" plus a progress bar: `place − access_cutoff`, where `access_cutoff` is set in admin (§5). If the person is already inside the cutoff, show "You're in the next batch."
- "Invite someone": native share sheet with their referral link, plus copy-link.
- **Your FAM**: avatars of the friends they've brought in (their friendships), plus empty "+" slots.
- **Next unlock**: "N more people until your next unlock." Milestones come from config (e.g., 1, 3, 5 invites); ask Ian what each unlock gives.
- **Profile setup** (new; not in the mockup yet; design it to match): display name, @handle (claim it now), photo, topic chips using the same topic set as the app's profile. Writes directly to the profile record.

Get place in line from Viral Loops' rank endpoint server-side, or calculate it locally if that turns out simpler and consistent. Pick one source and use it everywhere.

**Optional, ask Ian first:** reward completing the profile (e.g., move up X spots). Only build it if Viral Loops supports a custom-event reward or it can be done cleanly on our side.

---

## 4. Visibility rules (enforce in the database/API, not just the UI)

- **Find new friends / search / public profile lookups return `active` accounts only.** Enforce this in the query or access rules (e.g., row-level security), so waitlisted profiles can't be reached by search or a direct link either.
- **Exception:** existing friendships show on both sides regardless of status. A waitlisted friend appears in the active user's Your Friends with a "Still on the waitlist" label.
- Waitlisted users can't use messaging until they're `active`.
- The waitlist page can only edit profile fields (name, handle, photo, topics). **It must never be able to write `status`, `referred_by`, place in line, `is_admin` or `access_granted_at`.** Enforce this server-side.

**Why:** Ian decided waitlisted accounts stay out of discovery until launch, and a client-side filter can be bypassed.

---

## 5. Admin (`/admin/waitlist`)

- Protected by a real server-side `is_admin` check on every request and API route. **An unlisted URL isn't protection**: this page shows every email and can grant access.
- Table: place, name, handle, email, invites (signups referred), profile completed yes/no, joined date. Sortable, searchable by email or handle.
- Actions:
  - **Grant access** to one person, or **grant the top N**. Each sets `status = 'active'`, sets `access_granted_at`, and flags the participant in Viral Loops (their flag endpoint removes them from the leaderboard without deleting them).
  - **Set `access_cutoff`**, which drives "places until full access."
- Summary numbers at the top: total waitlisted, active, signups today, % with a completed profile, top inviters.

---

## 6. Access handoff

When someone's status becomes `active`:
- They sign into the app with the same account, and their profile and friends are already there.
- Send an "You're in" email/notification (use Viral Loops or the app's email, whichever is already set up; ask Ian).
- Their friends from the waitlist appear in YourFAM → Your Friends. Terminology: the waitlist says "Your FAM" and the app says "Your Friends." Ask Ian whether to use one label for both.

---

## 7. Viral Loops setup checklist (starting point for §0; verify against current docs)

Things Ian likely needs to do in the Viral Loops dashboard:
1. Create a campaign using the **pre-launch / waitlist** template.
2. Set the campaign's website/URL to the waitlist page on FAM's domain, so referral links point there.
3. Set up **rewards/milestones** to match the "next unlock" tiers, or confirm we handle unlocks ourselves.
4. Decide whether Viral Loops sends emails (welcome, referral notifications) or FAM does. Turn off whichever isn't used, so people don't get duplicates.
5. Copy the **Campaign ID**, the **public token** (safe in the browser) and the **API token** (server-only, **never** in client code) into the env vars Claude Code specifies.
6. If using webhooks: add FAM's webhook URL and copy the signing secret, if there is one.
7. Turn on any available **fraud/duplicate protection**, such as email verification and disposable-email blocking.

Skip Viral Loops' own form widget; we use our own form and the API.

---

## 8. Done when

- [ ] Migration applied on dev; existing users are `active`; the handle is unique.
- [ ] Signup via a referral link creates the account, the friendship, and the Viral Loops participant.
- [ ] Signup still succeeds when Viral Loops is down.
- [ ] Status page shows the right place, Your FAM, unlock progress, and profile setup.
- [ ] Waitlisted accounts can't be found through search or a direct link; existing friends can still see them.
- [ ] Profile setup can't change status, place, or admin fields.
- [ ] `/admin/waitlist` rejects non-admins server-side; grant access works for one person and for the top N.
- [ ] A granted user opens the app and sees their profile and friends already there.
- [ ] Playwright screenshots of the landing, status and admin pages at mobile width, compared against the mockups.
