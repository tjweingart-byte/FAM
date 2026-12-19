# Accounts, tiers and the public API

> **As of 2026-12-13 (PROBLEMS.md §1-§888).** Since the first version: tiers
> are built and **off** (`ENFORCE_QUOTAS=0`, `rule:tiers-off`); paid plans
> are sold by Stripe on the web and Apple in-app purchase on the iPhone
> (§656, §657, `rule:web-billing`); FAM sends email (`mail.py`, §244) and
> texts (`sms.py`, Twilio, §587); while `WAITLIST=1` the app is closed to
> anyone not `active` (`WAITLIST.md`); an Ambassador code gives a free
> unlimited plan (§648).

What an identity is, how somebody gets one, what each tier allows, and how a
client that is not this server's own web page talks to it. `accounts.py`,
`entitlements.py`, `quotas.py` and `oauth.py` are the code; this is the why.

Read `CLAUDE.md` first for the constraints this sits inside - particularly
**an account gates what is kept, never what is heard**, which decides more of
the shape below than anything else here.

## The one idea

> An **identity** is a session. An **account** is credentials attached to one.
> A **tier** is what that account is allowed to spend.

Every request resolves a session. If there is no session the server mints one,
and that listener is anonymous and can do everything: search, myFAM, DailyFAM,
Explore, Go Deeper, the whole audio path. Signing up *attaches* a way of
proving who they are to the id they already have, so nothing is migrated.

**What an anonymous listener does is not remembered** (PROBLEMS.md §127, at
the owner's direction). Everything the algorithm learns belongs to an account,
so a guest's plays, impressions and events are accepted and dropped
(`app._remembers`), their chosen interests live in page memory only, and
"Pick up where you left off" is a server table keyed on the account. Signing
up therefore starts the account's history; it does not adopt what that device
had been doing.

That is why there is no login screen in front of the product, and it is why
the tier system below applies to anonymous listeners too. They are on `free`.
*(Narrowed since: the app opens on sign-up and "Continue as guest" is
withdrawn until FAM is public (§197); a guest's browse page is the evergreen
bank and a guest tap plays only kept audio - anything that would need the
voice answers 403 and opens sign-up, before the GPU (`rule:bank-for-guests`);
and while `WAITLIST=1` nobody who is not `active` gets in at all.)*

### The one screen a guest does not get (§114)

The **Profile tab** (called **YourFAM** since §133), at the owner's direction. It used to draw the whole page
for somebody with no account - name, counts, shelves, vibes - with a note at
the bottom offering one. Everything on it was true, which is why it lasted,
and it is still the wrong screen: a profile is the one page that is *about*
having an account, so drawing a full one for a guest invites them to furnish
a room the app is about to say is not theirs. It is a door now, and it makes
no request for a profile it is not going to draw.

Nothing else moved behind the gate. Search, myFAM, DailyFAM's episodes,
Explore, Go Deeper and the whole audio path still work with nothing signed
in, which is the paragraph above and is unchanged.

The front door's second option says **"Continue as guest"** rather than "Skip
for now". The two setup steps behind it still say "Skip for now" and that is
right there - a step you skip comes back. This one does not: it is a way of
using the app, and somebody who takes it is a guest for as long as they like.
Since §197 the button is withdrawn until FAM is public (the guest rules stay,
so it comes back as one line), and while `WAITLIST=1` the whole app is closed
to anyone whose account is not `active` (§183, `WAITLIST.md`).

### And every gate opens the same screen

DailyFAM, messages, Settings and the profile all used to open
`createAccount()` / `signIn()` in the web app: two chained modals asking for
an address and then a password. That form **cannot offer a phone number,
Google or Apple** - three of the four ways in below - so a listener who
reached an account from a gate was being shown a different, smaller product
than one who reached it from the front door.

`gateActions()` is the one pair of buttons now, and it opens the real screen,
which already knew how to return to where it was opened from. The makeshift
pair is **deleted rather than left unused**: a second sign-up form left
standing is one somebody wires a new gate to by accident.

## Four ways in, one account

| Provider | What proves it | Verified? |
|---|---|---|
| `email` | password (scrypt) | the address is **not** verified at sign-up (mail is sent for reset, let-in and Student checks only) |
| `phone` | password (scrypt) | the number is **not** verified (SMS is sent only for the waitlist's let-in text) |
| `google` | a signed identity token | yes, fully |
| `apple` | a signed identity token | yes, fully |

**An email sign-up takes a number as well.** Both land on one account row, so
either one logs in later - and the sign-up screen asks for both, formats the
number as it is typed, and picks the country code from a select rather than
having it typed, because the server stores exactly one form (E.164) and
refuses to guess a country. This used to be an *exclusive* choice: filling in
the number the form itself offered came back as "send either an email address
or a phone number, not both", which is a rule about how the server stores
things told to somebody who was answering the fields in front of them.
Logging in is still one identifier, because two would be two lookups with
nothing to do when they disagree.

**Passwords are at least 8 characters** (`accounts.MIN_PASSWORD`), down from 10.

One person can have several. `identities` is a separate table keyed on
`(provider, subject)`, which matters most for Apple: **Apple sends an email
address on the first authorization only.** An account keyed on email would
therefore create a *second* account on that person's second sign-in and strand
everything they had. It is the single most common way this gets built wrong.

Two consequences worth stating plainly:

* **An account may have no email and no phone at all.** Sign in with Apple,
  decline to share the address, and that is a complete, valid account. Anything
  that treats "has an email" as "is signed in" is wrong - `Listener` carries an
  explicit `has_account` for exactly this.
* **An Apple address may be a private relay.** It forwards today and its owner
  can switch it off tomorrow, so nothing may promise to reach somebody there.
  The provider endpoint returns `private_relay` so the interface can say so.
  Since §960 the account says so too: `email_private_relay` on
  `/api/auth/me`, `/api/account` and the provider sign-in's answer, from
  Apple's own `is_private_email` claim (kept on `identities.private_email`
  at sign-in) or, for accounts made before, the address's suffix. Clients
  draw such an address as "Apple · private email", never as "your email";
  the waitlist admin tags it "Apple relay" beside the name and @handle, and
  counts the relay accounts and their let-in mail (Part A step 8 of
  `APP_STORE.md` is what makes that mail arrive).
* **Apple's name comes once, to the app, never in the token.** The app and
  the web's Apple page send it as `full_name` on `/api/auth/provider`
  (§960). It names a new account, or one with no name yet - cleaned as a
  typed name is, and never over a name somebody chose. A tester who signed
  in with Apple before this will not be sent it again unless they stop
  using Sign in with Apple for FAM in their Apple Account settings and sign
  in afresh; "Who are you?" asks them, as before.
* **An address is never a key - with one exception (§961, D12, the owner's
  yes).** Continue with Apple, with an address Apple says it verified, that
  is not a relay, and that belongs to an account whose only way in is the
  emailed one-tap link (no password, no Google or Apple, not a demo; a
  waitlisted account counts), signs in to that account and adds Apple to it.
  The bar does not drop: whoever reads that mailbox can already open the
  account with the link (§950), and Apple verified the same mailbox. An
  account with a password is left alone (log in, then link Apple in
  Settings), and Google is not matched.
* **A hidden address cannot be matched, so the person says (§961, D13).**
  An account made by Apple or Google, with no password, is offered
  "Already joined with an email? Find my account" (`joined_with_provider`
  on `/api/auth/me`): `POST /api/auth/find-account` mails that address's
  own one-tap link, answering the same sentence whether or not the address
  has an account (five asks an hour per account). Opening the link on that
  phone, or in that browser, moves the Apple or Google identity - its kept
  refresh token with it - onto the link's account, deletes the new one
  (`erase_listener`; nothing left on it to revoke) and signs in to the
  older account (`moved: true`). Only an **empty** account moves
  (`app._account_empty_reason`: no plays, topics, friends or messages
  beyond the inviter, plan, @handle, saves, vibes or playlists); anything
  else is refused with a sentence and the help address, and nothing is
  merged. `/api/admin/second-accounts` lists likely second accounts for the
  owner to sort out by hand.

### After the credentials: who they are

Sign-up is followed by one step for a **name, a username and a picture**, and
then the interests. The order is deliberate: a name and a handle are about
*them* and take a moment, and the interests are the last thing before the app,
so asking for interests first would put a form between somebody and the
episode they came for.

It is asked **only after signing up**. A handle is how other people find
somebody, which is worth nothing without an account to find, and "Skip for
now" on the account step is one decision about setup rather than two.

The same screen is the **Edit profile** editor, reached from the pill on the
profile — `identityMode` decides whether there is an X, what the docked button
says, and where saving goes, exactly as `introMode` does for the interests
screen. As an editor it also carries **Change password** and **which interests
are shared**, stored as the hidden set (`SHARING.md` has why that direction).

What it replaces: two chained modals asking for a name and then a handle, with
no way back between them, no picture at all, and placeholders reading "e.g.
Ian Solomon" and "iansolomon" — a real-looking name and handle offered to
every listener in the app.

### What is deliberately not verified, and say so out loud

Neither the email nor the phone number is verified. Until §244 the app had
no route to deliver a message to either; it now sends email (password reset,
the waitlist's let-in notice, a Student plan's `.edu` code) and, since §587,
one SMS - the let-in text, through Twilio (`sms.py`). That means:

* **A phone number is an identifier, not a second factor.** Sign-up proves
  possession of a password and nothing else.
* **Password reset exists for email accounts only** (§244, below). A
  forgotten password on a phone-only account is still a lost account.

Both are honest gaps - an SMS reset is the missing piece for the second - and
the sign-up screen has to say so rather than letting someone find out the hard way.
Sign in with Google or Apple has no such gap, which is a real argument for
making them the prominent options in the app.

### Password reset (§244)

"Forgot password?" on the log-in screen, in two steps:
`POST /api/auth/reset/start {email}` emails a 6-digit code, and
`POST /api/auth/reset/finish {email, code, new}` sets the password and signs
that device in. `GET /api/auth/reset` says whether this server can send; the
control is drawn only when it can.

What stops somebody resetting another person's password is **where the code
goes**: only to the address already on the account, so the attacker needs
the inbox, not just the address. Around that:

* the code is from `secrets`, stored only as a hash keyed on the account,
  lives 15 minutes, and is spent after 5 wrong tries or one right one;
* 5 codes per account per hour, none within a minute of the last - asking
  again cannot multiply the guesses (25 in a million at most an hour);
* the start answer is identical for an address with no account, mail goes
  out on its own thread so the timing is identical too, and every bad code
  (wrong, expired, spent, no such account) gets one sentence;
* a reset ends every session, like a password change, and emails the owner
  "Your FAM password was changed";
* `_rate_limit` paces both endpoints per session, which a client that
  keeps no cookie is not held to (§620); what bounds a reset is the
  per-account count above.

Delivery is `mail.py`: plain SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`,
`SMTP_PASSWORD` through `credentials`, `MAIL_FROM`), so Resend, Postmark, SES
or Gmail is a dashboard choice. Failures are logged and counted in
`/api/health` (`mail`). Staging never sends.

### Wrong passwords are counted against the address (§620)

`_rate_limit` paces a client by its session, and a sign-in has no client to
pace: a request with no cookie is minted a fresh session, so a script that
never sends one was never refused. Wrong passwords are therefore counted
against the **address being tried**, whoever sends them (`app._auth_attempt`):
five tries are free, the fifth starts a one-minute wait and each try after it
doubles the wait, up to fifteen minutes. An hour without a try forgets the
count; the right password clears it. The app's sign-in, `/api/admin/login`
and the waitlist form's admin preview share one count.

Two properties worth keeping:

* **The lock says nothing about who is registered** - an address with no
  account locks the same way, with the same sentence.
* **A lock is something a stranger can cause**, so a request already
  signed in to that account passes it, and "Forgot password?" signs a
  browser in and is bounded by its own code. **That is a way round for an
  email account where mail is configured, and not for everybody**: a
  phone-only account has no reset, so somebody who keeps trying its number
  (four requests an hour) keeps a *new* device out of it. Telling that
  person from the owner needs the listener's real address from the proxy,
  which is the open item in PROBLEMS.md §620.
* An account with an email and a number has a count on each.

Both cookies are `Secure` whenever the listener's side was https, read from
`X-Forwarded-Proto` behind Render's router (`_over_https`), and an account's
old address is emailed when its email is changed.

### Verifying a provider token

The app gets an identity token from the platform SDK and posts it to
`POST /api/auth/provider`. The server checks the **signature** against the
provider's published keys, the **issuer**, the **audience** (our client ids),
the **expiry** and the **nonce**. There is no code exchange and no client
secret, because a native app needs neither - which removes the most common way
this is built wrong, a client secret shipped inside the app.

**A token is either verified or refused; there is no third branch.** Not
"decode it without checking if the library is missing", not "trust it in
development". A JWT is a plain base64 envelope: anyone can write one saying
they are anybody. So when `PyJWT` is absent, or its crypto backend is broken,
or no audience is configured, that provider is **unavailable** - `/api/health`
says which and why, and a sign-in attempt gets a 503 naming the fix. It never
degrades into accepting something it could not check.

That is the one place in this codebase where the usual "announce the fallback"
rule is not enough, because the quiet version hands over every account.

## Tiers

**Built, and off**: with `ENFORCE_QUOTAS=0` (the default) nobody is refused
anything; admins are `unlimited` (`rule:tiers-off`). The table is what
`entitlements._build_tiers` would enforce (§656):

| | `free` | `plus` (Student, Single, FAM plan, the free month) | `unlimited` |
|---|---|---|---|
| Asks (search or Go Deeper) | 1 / week (`FREE_ASKS_PER_WEEK`) | no ceiling | no ceiling |
| Episodes (DailyFAM tiles and the rest) | no ceiling (`FREE_EPISODES_PER_DAY`) | no ceiling | no ceiling |
| Explore replays | no ceiling (`FREE_EXPLORE_PER_DAY`) | no ceiling | no ceiling |
| Playlists (`mixes`) | none of your own; half of anyone's a day (`billing.mix_allowance`) | yes | yes |
| Longest episode | 10 min (`FREE_MAX_MINUTES`) | 10 min | 10 min |

*Until §656 the table was free 5 episodes a day and 25 Explore replays a
day, plus 150 episodes a week.* The numbers are env-tunable and they are
**placeholders in the honest sense**: numbers to start a free beta with, not
numbers anybody has measured. `python tools/usage_report.py` prints the median
and the p99 cost per listener, and on the one measured run the worst listener
cost 68x the median. The first real setting of these should come from that
report rather than from taste.

Three decisions inside that table:

* **Episodes and Explore replays are counted separately**, because they cost
  differently. An episode may write a script - a Claude call, ~$0.03 when
  this was written (an estimate; `FINANCIAL.md` has the current per-episode
  figure) - and
  always synthesises audio. A replay provably *cannot* write one: the pipeline
  refuses. One combined allowance would price the cheapest surface as if it
  were the most expensive.
* **Free is capped per day and Plus per week.** A daily cap tells the listener
  enjoying it most to come back tomorrow. That is acceptable for a free tier
  and it is the wrong way to treat somebody who is paying for a Sunday
  afternoon of listening.
* **A cache hit still counts.** The listener heard an episode and the GPU
  produced it; only the model call was saved. An early version refunded
  whenever no Claude call had happened, which meant the limit worked on a cold
  server and quietly stopped working as the cache warmed - the worst possible
  way for a spending control to fail.

### Features, and why every tier had all of them

`entitlements.FEATURES` is a registry of capabilities, each naming the lowest
tier that has it. **Every feature was available on every tier** until §656,
which moved exactly one: `mixes` (making, editing or copying a playlist of
your own) is `plus`. The test below now lists it in `TAKEN_FROM_FREE`. The
reasoning that follows is why the starting state was empty.

Every listener who has ever used FAM has had all of it. Shipping a tier system
that silently takes things away is the "quietly worse than intended" failure
this project has lost the most time to, with the twist that here the listener
notices and is right. So the *mechanism* ships on and the *policy* ships empty:
moving a feature behind a tier is one line, and
`tests/test_entitlements.py::test_every_feature_is_available_on_every_tier_today`
fails when somebody does it - not to prevent it, but to make it a decision
somebody made and wrote down.

Each feature carries a note arguing for or against gating it. The strongest
candidates, written while the reasoning is fresh: **live research** (the web search is
billed per call and is the one per-episode cost that is not the model) and
**API access** (it is the feature that lets somebody else's software spend the
GPU). The worst candidate is **Explore New** - gating discovery makes the free
tier a smaller world rather than a cheaper one.

### Payment: Stripe on the web, Apple on the iPhone (§656, §657, §658)

> **Current:** `billing.py` sells Student (a verified `.edu` address, §658),
> Single and the FAM plan (up to four people) through Stripe Checkout on the
> web, and the iPhone sells the same three through StoreKit 2
> (`apple_iap.py`, §657). All three are tier `plus`. Stripe's signed
> webhook and Apple's signed transactions and server notifications are the
> only things that set a paid plan; both write one `subscriptions` row
> (`source` "stripe" | "apple"). **Prices live in Stripe and App Store
> Connect**, never here (`rule:web-billing`). The history below is why it
> waited.

No receipts, no subscription lifecycle, no App Store server notifications, no
proration. `ACCOUNTS.set_plan` moves an account between tiers and that is all;
what decides *when* to call it does not exist.

That is deliberate sequencing rather than an omission. The enforcement path can
be finished, tested and trusted before any money moves, and when a payment
provider is chosen it plugs into one function instead of into every endpoint.
The ledger is already per-listener, so entitlement becomes a lookup rather than
a rebuild.

`/api/plans` deliberately carries **no prices**. A price here and a price in
App Store Connect are two places for one fact, the wrong one is always the one
the listener is reading, and only the store's own product metadata can be right
per country.

## Quotas: how the counting works

Calendar windows in UTC - a day is a UTC day, a week a UTC ISO week. Rolling
windows are fairer but cannot answer "when do I get more?" with a time somebody
can plan around, and a ceiling nobody can see the end of reads as a fault
rather than a limit. The cost of that choice, stated so it is a known trade: a
listener in California gets their reset in the late afternoon. Every verdict
carries `resets_at` so the interface can say when in their own clock.

A spend is **reserved first**, atomically, and refunded if the episode never
happened. Check-then-generate double-spends under concurrency: two requests see
the same count and both pass, and the second one has already cost a Claude
call by the time anybody notices.

A refusal is a **429** carrying the whole verdict in `X-FAM-Quota` - what the
limit was, what is left, when it resets, which tier. 402 would be the pedantic
status for "you have run out of allowance", but it means "payment required" in
a way nothing has ever agreed on, and 429 is what a client library already
knows to back off from.

### What quotas cannot do, and it matters

An anonymous listener is a session cookie, and a cookie can be thrown away.
Somebody who wants more than the free tier allows can clear it and start again.
The id is server-minted so it cannot be *forged*, but it can be *abandoned*.

That is a direct consequence of the settled constraint that an account gates
what is kept and never what is heard; the alternative is a login in front of
the first word. So the free quota is **a budget shaped like a limit, not a
security control**. If the beta shows it being routinely walked around, the
answers are device attestation or requiring an account to generate - both
product decisions, neither of which belongs in a counter.

## Deleting an account

`DELETE /api/account`, and it is a real feature rather than paperwork: App
Store guideline 5.1.1(v) requires any app offering account creation to offer
in-app deletion. `erase_listener` walks every store, and each store owns its
own `forget()` - a central deleter reaching into six databases by table name is
one that silently stops covering the seventh.

| | what happens |
|---|---|
| events, mixes, vibes (`echoes`), profile, preferences, attachments, quota counters | deleted |
| credentials, identities, sessions | deleted |
| **Sign in with Apple** | **revoked with Apple** before the identity goes (`apple_tokens.py`, §301), from the refresh token kept when the app sent its `authorization_code`; off the request, and the deletion never waits on it |
| **cost ledger** | **anonymised, not deleted** |
| **shared script cache** | **untouched, and needs no decision** |

The last two are the interesting ones.

**The ledger is anonymised.** What the GPU and the model cost in June is a fact
about the business, not personal data about a listener, and a ledger with holes
cannot be reconciled against a provider invoice - which is the entire job it
was built for. So the link to the person goes and the amount stays, joining the
existing bucket that already holds every session-less request. The rule that
falls out of this: nothing that could re-identify those rows may be added to
that table.

**The cache needs no decision at all.** It holds no `user_id` - it never has -
so a script written for this listener is already unattributed. Other listeners'
Explore feeds do not develop holes because somebody left. (An earlier note in
`IOS_APP.md` framed this as a decision to be made; it turned out to be already
made by the schema, which is the better outcome.)

Deletion does not ask for a password, on purpose: an account created with Sign
in with Apple has none, and a confirmation step only some accounts can satisfy
is a deletion route only some accounts have. Holding the session is the proof.
Afterwards the session is dropped, the next request mints a fresh anonymous
listener, and the app keeps working.

## The public API

Everything is reachable at `/api/v1/...` as well as at `/api/...`. The prefix
is a **rewrite**, not a second set of routes, because two registrations of one
endpoint are two places for a decorator to drift - and the drift would show up
as a native client quietly getting different behaviour from the web one.

Why a version at all: an app on somebody's phone cannot be redeployed with the
server. The day an endpoint has to change shape, `/api/v2` can carry the new
one while `/api/v1` keeps the promise made to every copy already installed.
Without a prefix that day forces a choice between breaking installed apps and
never changing the API.

### Two carriers, one session

The web client uses the HttpOnly cookie and cannot read it, which is what makes
an XSS unable to walk off with somebody's identity. A native client asks for
`want_token: true` on sign-up or login, stores the returned token in the
Keychain, and sends it as `Authorization: Bearer`.

**The settled rule is untouched: the id still never comes from the client.** A
bearer token is the same server-minted, high-entropy, revocable,
never-stored-in-the-clear string the cookie carries. Only the envelope changes.

A browser must never ask for the token - reading it in script is precisely what
HttpOnly exists to prevent - which is why it is an explicit opt-in rather than
something every response carries. When both are sent the cookie wins.

### CORS

Off unless `API_ORIGINS` names an origin, and never `*`: these requests carry
credentials, and a browser refuses a wildcard together with credentials - so a
wildcard would look permissive, not work, and hide the real fix. A native app
is not a browser, sends no `Origin`, and needs nothing here.

### The endpoints this added

    POST   /api/auth/signup           email or phone, + want_token
    POST   /api/auth/login            email or phone, + want_token
    POST   /api/auth/provider         a verified Google or Apple identity token
    POST   /api/auth/find-account     mail an address its one-tap link (§961)
    POST   /api/auth/password/set     a first password, for a provider account
    GET    /api/auth/reset            whether this server can email a reset code
    POST   /api/auth/reset/start      email a 6-digit code to the account's address
    POST   /api/auth/reset/finish     the code + a new password; signs this device in
    GET    /api/account               settings: identities, sessions, tier, usage
    POST   /api/account               change name, email, phone
    DELETE /api/account               erase everything (5.1.1(v))
    POST   /api/account/signout-everywhere
    DELETE /api/account/identity?provider=…
    GET    /api/entitlements          this listener's tier, limits and what is left
    GET    /api/plans                 every tier and feature, for a pricing screen

`/api/health` gained `api`, `oauth` and `quotas` blocks: the version prefix,
whether each provider can actually complete a sign-in and why not, and whether
limits are being enforced. All three follow **verify, do not inspect**
(PROBLEMS.md §52) - a server with limits switched off looks identical from the
outside to one with them on, and that is exactly the thing worth being able to
ask.

## What to do next

1. **Set the limits from the report, not from taste.** `usage_report.py`
   already prints what a listener costs. Until that happens the numbers above
   are guesses that happen to be running.
2. **Decide which features the free tier does not get** - and change exactly
   one line per decision, plus the test that guards it.
3. *Done (§656, §657):* payment - Stripe on the web, StoreKit 2 on the
   iPhone, server notifications into `set_plan`.
4. **Verification.** Email and SMS delivery now exist (§244, §587); what is
   still missing is using them to verify an address or number at sign-up,
   and a reset for a phone-only account.
