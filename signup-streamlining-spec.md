# Signup streamlining: sign-in to first listen

Dec 17, 2026 · audited at `Main` f18aa20 (PR #559, Dec 16) · companion to `beta-invite-onboarding-spec.md`

**Revision 2 (Dec 17):** the owner signed off D12, D13 and D15 ("Yes" to each). D14 was then the one decision still open (decided Dec 18, Revision 8).

**Revision 10 (Dec 18):** the owner: "Build Phase 6". Built (§962); see its "Built" note. The release dates are marked by the admin on `/admin/waitlist`, since builds reach people from another branch. No iPhone build needed.

**Revision 9 (Dec 18):** the owner: "Build Phase 5". Built (§961); see its "Built" note. The web keeps the browser's date input (no wheels of its own) and carries the tick into the door's dock while the door hosts the form. Swift not compiled here.

**Revision 8 (Dec 18):** the owner: "D14 yes, build Phase 4". Built (§960); see its "Built" note. One change from the plan: a let-in link opened by an account that is not empty signs in as it always has instead of being refused; "Find my account" is where the refusal is said. Swift not compiled here.

**Revision 7 (Dec 18):** the owner: "Build Phase 3". Built (§959); see its "Built" note. D19 was built with it, as phase 3's box asks.

**Revision 6 (Dec 18):** the owner: the build is compiled on another branch, so this one is made ready to merge into it. Main had taken §951-955 for other work, so this plan's log entries are now §956 (phase 0), §957 (phase 1) and §958 (phase 2), everywhere they are cited. Main merged in; see "Into a TestFlight build" under Phase 2.

**Revision 5 (Dec 18):** the owner: bundle phases 1 and 2 into one TestFlight build (no build 30 for phase 1 alone), re-check phase 1 first (one fix, §957), then "Build Phase 2". Phase 2 built (§958); see its "Built" note. Swift not compiled here.

**Revision 4 (Dec 18):** the owner said "Build Phase 1". Built as proposed below (§957), with the two review questions taken at their defaults: `.password` stays inside the first run, and an account let straight in may see the card before the Terms card. One change from the proposal: `beginEntry` does not call `checkActivation` itself. It clears the gate *before* setting `entry = nil`, and `entry`'s `didSet` already runs the check on that change, so a second call would only start a second, concurrent read. Swift parsed by eye, not compiled; the phone checks are the owner's.

**Revision 3 (Dec 18):** Phase 0 done by reading `Main` (still f18aa20, so the line numbers hold). F1 is confirmed by reading, F7 is confirmed in code with its production check written but not run. See "Phase 0 results" and "Phase 1 proposal: the first-run gate" after the findings. Phase 1 waits for review of that proposal.

## Summary

**Asked (owner, Dec 17, with a TestFlight screenshot of "Who are you?", Step 2 of 3):** the signup is still clunky once you are in the app. The birthday is asked in two places. Steps should go back and forward by a swipe or by buttons in the top corners. Someone who signed up with Apple got an account under a random `@...appleid...` address. Do a full dive and make it seamless.

**Found.** The first run on the iPhone is two shells stitched together, with cards that open on top of it. Four things cause most of the pain:

1. The date of birth has two askers (the "Who are you?" field and the activation card) and nothing stops both from showing.
2. "Who are you?" has no back, no forward and a hard-coded "Step 2 of 3"; no first-run screen can be swiped.
3. Sign in with Apple drops the person's name, stores Apple's relay address as if it were their email, and shows it raw.
4. Continue with Apple, the biggest button on the first screen, makes a second account for anybody who already joined with an email.

**Four rules shape the fix:**

- **Ask once.** Every answer has one screen that asks for it. A card never repeats a field a step already holds.
- **One shell.** Every first-run screen has the same header: back top left, step marks in the middle, forward top right, and the same two swipes.
- **An Apple account is a whole account.** It has the person's name, a private email that is labelled as one, mail that reaches it, and it is never a second account for somebody FAM already knows.
- **Nothing on top of a step.** What is owed during the first run (Terms, date of birth) is part of a step, not a card over it.

A let-in member signing in with Apple goes from up to four things to get through before topics (the Apple sheet, the Terms card, sometimes the activation card, then "Who are you?" asking the date again) to two: the Apple sheet, and "Who are you?" with a name already in it.

## Scope and limits

- **In scope:** the iPhone app from its first screen to the first listen, and the server where the app needs something from it. Web parity is noted per phase; the web is not redesigned here.
- **Read, not run.** Everything below comes from reading the code at f18aa20. Nothing was compiled or tried on a phone, and the TestFlight build in the screenshot may be older or newer than that commit. Line numbers are for that commit and will drift. Phase 0 exists to confirm the two findings that are inferences (F1, F7) before code changes.
- **Not reopened.** The Dec 16 decisions in `beta-invite-onboarding-spec.md` stand: a friend's invite puts somebody in line, passwords stay, "Who are you?" before any audio, topics before the first listen, the first brief waits for a tap, free ears and alerts after the first listen, Terms and date of birth before the first audio. This plan changes *where on screen* the Terms and the date are asked, never whether or when.
- **`CLAUDE.md` wins.** Where this file and `CLAUDE.md` or `docs/claude/*.md` disagree, flag it and ask; do not choose.

## Findings

Confidence is stated for each. "Confirmed" means the code says so plainly. "Inferred" means the code allows it and it fits the report, but it needs a phone or production data to prove.

### F1. The date of birth can be asked twice (confirmed by reading, Dec 18; not yet seen on a phone)

§950 moved the date of birth onto "Who are you?" so the activation card would not be shown as well. Both are still wired, and one path shows both:

1. `AppModel.open()` (`AppModel.swift:725`) asks who this is in a child task and waits for it (775-780).
2. `askWho` calls `arrive(who)`, which sets `stage = .ready` (1417), then `noteActivation(who)` (813), which sets `activationOwed` and starts `checkActivation()` in a new task (1288-1293).
3. `checkActivation()` (1298) passes its guard, because `entry` is still `nil`: `beginEntry` has not run yet. It suspends on `you.loadActivation()`.
4. `open()` resumes and calls `beginEntry(handoff: false)` (790) for a phone that has not finished the first run. That sets `entry = .checking`, then `.identity` (`YourFAM.swift:492, 517`). `IdentityView.fill()` sees `needed == true` and shows its date field (`ProfileEdit.swift:895-905`).
5. `loadActivation()` returns in the first task. Nothing re-tests the guard. `owedActivation = found` (1303) opens `ActivationCard(owed: true)` over the root (`FAMApp.swift:197`): "A few things before you start", with date of birth, place and gender.
6. Answering the card does not clear `IdentityView.birthOwed`, which is `@State` copied once in `fill()`. "Who are you?" still demands a date.

Who meets it: an account that is let in and already signed in on a phone whose first run is not finished, at a cold launch. That is the usual tester: joined in the app, waited, was let in, opened the app again. The place is asked twice on the same path.

The web does not have this shape: its `checkActivation` tests `inFirstRun()` synchronously and holds the card (`static/index.html:13057`).

The sign-in paths (`afterSignIn`, 1013) call `beginEntry` straight after `refreshWho` with no suspension between, so by reading they do not race, but they depend on task ordering rather than on a rule.

**Phase 0 (Dec 18): why the cold launch loses the race.** `AppModel` is `@MainActor` (`AppModel.swift:11`), so every task above runs on one serial executor. `noteActivation` enqueues `checkActivation`'s task *before* `askWho` returns, and `open()` can only resume after `ask` finishes, so the `checkActivation` job is already queued ahead of `open()`'s continuation. It runs first, finds `entry == nil` (nothing has set it yet on this path) and suspends on the network. `open()` then runs `beginEntry`, which sets `.checking` and later `.identity`. When `loadActivation()` returns, line 1303 sets `owedActivation` with no second look. Swift does not promise FIFO order on the main actor, but both jobs have the same priority and in practice run in the order they were enqueued, which is why this is called confirmed rather than inferred. On the sign-in paths the order is reversed: `beginEntry` sets `.checking` synchronously before its first `await`, so the queued `checkActivation` fails its guard and returns early, **leaving `activationOwed` true**. The `entry` `didSet` (`AppModel.swift:264`) then runs `checkActivation` again when the run reaches `.welcome`. By then "Who are you?" has saved the date and `POST /api/activation` has recorded the counting consent (`app.py:4488`), so `needed` is false and no card opens. Today's backstop works, but only because the first try failed.

`IdentityView.fill()` is a third reader. It awaits the profile and preferences before it asks `/api/activation`, so it can read the answer before or after the card's own read. Either way `birthOwed` is a copy and does not change when the card is answered (step 6 above).

**The place is asked twice on the same path.** The card fills its place from `activation.location` (`SettingsView.swift:879`), which was read before "Who are you?" saved anything, so the card's place is empty and whichever screen saves last wins.

**The web.** `checkActivation` tests `inFirstRun()` before its `await` but not after (`static/index.html:13057-13062`). No path was found that enters a first-run screen while that read is in flight, but it is the same shape, and D2 applies there too.

### F2. No back, no forward, no swipe (confirmed)

- `DoorShell` (`Door.swift:427`) has a header with a back chevron top left (hidden when `back == nil`), step bars, and Skip top right (483-518).
- "Who are you?" is not in that shell. `IdentityView(.firstRun)` draws `StepMarks(step: 2)` (`ProfileEdit.swift:453`) and has no back and no forward.
- The signed-in topics step is built with `back: nil` (`Door.swift:2128`), so there is no way back to "Who are you?".
- The welcome screen (`FirstBriefView`, `FirstListen.swift:82`) has no back.
- No screen swipes. Steps are switched by a `switch` inside a `ZStack` (`Door.swift:648-667`, `FAMApp.swift:172-191`), not a navigation stack, so iOS's edge swipe does not exist, and there is no drag gesture in `Door.swift`.
- There is no way out of the first run. Sign out exists only on the waitlist page (`FrontDoor.swift:627`). Somebody signed in to the wrong account is stuck on a required form.

### F3. The step count is wrong on two of three runs (confirmed)

`StepMarks.count` is fixed at 3 (`YouParts.swift:473`) and "Who are you?" always says step 2. The real runs are `DoorModel.steps` (`Door.swift:243-249`):

| Run | Steps | "Who are you?" says | Should say |
| --- | --- | --- | --- |
| fresh | topics, account, profile | Step 2 of 3 | 3 of 3 |
| invite | account, profile, topics | Step 2 of 3 | 2 of 3 |
| member (let in) | profile, topics | Step 2 of 3 | 1 of 2 |

A let-in member sees "Step 2 of 3" on their first screen, then "STEP 2 OF 2" on the next.

### F4. Apple's relay address is stored and shown as the person's email (confirmed)

When somebody picks Hide My Email on Apple's sheet, Apple gives FAM a forwarding address ending `@privaterelay.appleid.com`. That is Apple working as designed, and FAM must keep offering it.

- The server knows: `VerifiedIdentity.is_private_relay` (`oauth.py:138`), and `/api/auth/provider` returns `private_relay` (`app.py:3714`).
- No client reads it: there is no `privateRelay` or `private_relay` anywhere in `ios/` or `static/`.
- The address is saved as `accounts.email` (`accounts.py:1611-1616`) and drawn raw as "Signed in as" (`SettingsView.swift:228`, `ProfileEdit.swift:854`) and in the admin lists.

### F5. Sign in with Apple throws the person's name away (confirmed)

- The app asks Apple for the name: `request.requestedScopes = [.fullName, .email]` (`ProviderSignIn.swift:46`).
- `finishApple` reads only `identityToken` and `authorizationCode` (90-97). `credential.fullName` is never read.
- `ProviderRequest` has no name field (`app.py:3219-3243`). The server takes `display_name` from the token's `name` claim (`oauth.py:332`), which Apple's identity token does not carry: Apple hands the name to the app, on the credential, on the first authorization only.
- The web invite page does the same: it asks for `scope: "name email"` and ignores `res.user` (`static/invite.html:394-406`).

So an Apple account starts with no name. With F4, the admin sees an account with a random address and nobody's name on it, and "Who are you?" opens empty for the one group who should have had nothing to type.

### F6. Mail to a relay address only arrives if FAM is registered with Apple (confirmed as a requirement; state unknown)

`APP_STORE.md` (Part A, step 8) lists registering the sending domain and address with Apple's private email relay as an owner task. Until that is done, Apple drops FAM's mail to every relay address without a bounce. For those accounts that is the let-in email, the reminder (§924) and password reset codes. The iPhone has no notifications yet, so the let-in email is the only way such a person learns they are in. The repo cannot show whether the registration was done.

### F7. Continue with Apple makes a second account for someone FAM already knows (confirmed in code, Dec 18; the production check is written below and has not been run)

Since §922 the first and biggest button on the app's first screen is Continue with Apple (`Door.swift:800`). `Accounts.sign_in_with` (`accounts.py:1561-1619`) reaches an account by `(provider, subject)` only. An Apple ID it has not seen always makes a new account:

- with the relay address, if the person hides their email;
- with **no** email at all, if they share an address another account already holds (`"" if taken else email`, line 1615).

Either way a tester who joined the waitlist by email, or was already let in, and who opens the app and taps the biggest button, lands in a new `waitlisted` account and sees a place in line. This is §744's trap ("Get Started makes a second account") moved to a different button. The beta spec already notes "Apple and Google ... only work for an account that joined with them."

This is the likeliest story behind the account "under a random email". Phase 0 checks it against production: does the same person also have an email-joined account?

**Phase 0 (Dec 18).** `sign_in_with` at f18aa20 is as described. Case 1 looks up `(provider, subject)` only. Case 3 inserts `"" if taken else email` and `status` from `_new_status` (waitlisted while the waitlist runs). There is no other route by address. One detail helps the production check: `_link` stores the address Apple asserted on `identities.email` even when `accounts.email` was left empty because another account held it. So `identities.email` matching another account's `accounts.email` is direct evidence of a second account for one person (query Q4). Run against a scratch store (Dec 18), an Apple sign-in carrying the address of an existing email account made a second, `active` account with an empty email, and Q4 found the pair as "same address Apple asserted". All four queries also ran through `admin_tracker.run_query`'s read-only sandbox there.

### F8. The Terms open as a card on top of "Who are you?" (confirmed)

`afterSignIn` (1013-1018) runs `beginEntry`, which returns as soon as `entry` is `.identity`, then `checkTerms`, which sets `termsOwed`. `TermsLayer` (`FrontDoor.swift:459`) draws over everything. An Apple or let-in account never ticked the Terms, so its first sight of "Who are you?" is a modal covering it.

### F9. "Who are you?" asks for the most important answer at the bottom (confirmed from the code and the screenshot)

- The avatar is drawn twice: in the "How friends will see you" card (`idCard`, `ProfileEdit.swift:397-441`) and again in the photo row under it. Together they take about a third of the screen.
- The date of birth, the only field that can delete an account, sits at the fold; its counting notice is cut off by the Next button; the place and the ambassador code are below that.
- The date picker is `.compact` and starts at today (`ProfileEdit.swift:357, 736-740`). A 60-year-old pages a calendar back sixty years unless they know to tap the month title. This matters most for the 45 to 65 audience.
- `fill()` focuses the name field 80 ms after the screen opens even when a name is already there (924-927), so the keyboard covers the form.

## Phase 0 results (Dec 18)

Done by reading `Main` at f18aa20 (unchanged since the spec was written). Nothing was compiled, run on a phone, or run against production.

### F1 and F7

- **F1: confirmed by reading.** Which paths can show both askers of the date of birth:

  | Path | Both askers? | Why |
  | --- | --- | --- |
  | Cold launch, signed in, let in, first run not finished on this phone (`fam.entryDone` unset) | **Yes** | `checkActivation` is queued before `open()` resumes and passes its guard while `entry` is still `nil` (see F1). |
  | Cold launch, first run finished on this phone | No | `beginEntry` is not called; the card is the only asker, which is right (D1). |
  | Log in, Apple, Google, link sign-in, join, reset (`afterSignIn`, `joinWaitlist`) | No, by ordering | `beginEntry` sets `.checking` before its first `await`, so the queued check fails. It leaves `activationOwed` true for the `.welcome` backstop. |
  | "Set a password" (`passwordSet`) on an unfinished phone | No, by ordering | The same as the sign-in paths. |
  | Waitlisted account at launch | No | `stage == .waiting`; the server says `needed` is false while `waitlisted`. |

  The fault is the cold-launch row, which is the usual tester's path (joined, waited, let in, opened the app again).
- **F7: confirmed in code.** Whether it caused the report depends on production data: run Q4 below.
- **TestFlight build.** The repo cannot say which build testers have installed. What it does show: `ios/FAM/project.yml` is at build 29, `releases/registry.json` lists 1.0.0 build 29 at commit 0dd7058 ("Merge the one-tap let-in work into build 29 (§950, §949)"), and that commit contains §950 and §922. The screenshot shows the date of birth on "Who are you?", which only §950 put there, so the tester was on build 29 or a later dev build. Owner to confirm in App Store Connect.

### Other fields asked twice, first screen to first listen

| Field | Where | Asked twice? |
| --- | --- | --- |
| Date of birth | "Who are you?" and the activation card | Yes, F1 path. Fixed by Phase 1. |
| Place | "Who are you?" and the activation card | **Yes, F1 path.** The card's place is empty because nothing is saved yet, and the last save wins. Phase 1's gate fixes this too. |
| Gender | Activation card only | No. Note for the owner: once the card is held during the first run (D1), gender is not asked anywhere from first screen to first listen, only in Settings › Your details. That is already true on every path except F1 since §950, so D1 changes nothing intended. |
| Ambassador code | Waitlist status page card, then "Who are you?" | Offered twice, not answered twice: the field is hidden once the account is an ambassador (`ProfileEdit.swift:465`). D16 puts it behind a link. |
| Terms | Card (`TermsLayer`) | Once. D15 moves it onto "Who are you?". |
| Name | "Who are you?" | Once. Apple's name is thrown away (F5), so it is typed when it did not need to be. That is a missed prefill, not a re-ask. |
| Email, password, phone | Join or log in | Once each. |
| Topics | One topics step per run (`DoorModel.steps`) | Once. |

### Production queries (read-only; for the owner to run)

Paste each into the SQL box on `/admin` (the tracker, `POST /api/admin/tracker/ask` with `sql`). It runs every statement read-only: stores attached `mode=ro`, `query_only`, and an authorizer that allows only `SELECT` (`admin_tracker.py`). Provider subjects and password hashes read as NULL there. Table names are the tracker's aliases, as its own recipes use them.

Q1. Accounts on a relay address:

```sql
SELECT COUNT(*) AS relay_accounts
FROM accounts.accounts
WHERE lower(email) LIKE '%@privaterelay.appleid.com'
```

Q2. Apple accounts with no display name:

```sql
SELECT COUNT(DISTINCT a.user_id) AS apple_no_name
FROM accounts.accounts a
JOIN accounts.identities i ON i.user_id = a.user_id AND i.provider = 'apple'
WHERE a.display_name = ''
```

Q3. Apple accounts with no email (Apple shared an address another account already held, F7's second bullet):

```sql
SELECT COUNT(DISTINCT a.user_id) AS apple_no_email
FROM accounts.accounts a
JOIN accounts.identities i ON i.user_id = a.user_id AND i.provider = 'apple'
WHERE a.email = ''
```

Q4. Likely second accounts: each Apple-made account next to an older account that plausibly belongs to the same person. "Same address Apple asserted" is near-certain; the others are leads to check by hand.

```sql
SELECT a.user_id AS apple_account, a.status AS apple_status, a.created AS apple_created,
       b.user_id AS older_account, b.email AS older_email, b.status AS older_status,
       CASE
         WHEN i.email != '' AND lower(i.email) = lower(b.email) THEN 'same address Apple asserted'
         WHEN pa.name != '' AND lower(pa.name) = lower(pb.name) THEN 'same profile name'
         WHEN a.display_name != '' AND lower(a.display_name) = lower(b.display_name) THEN 'same display name'
         ELSE 'same inviter, within a day'
       END AS why
FROM accounts.identities i
JOIN accounts.accounts a ON a.user_id = i.user_id
JOIN accounts.accounts b ON b.user_id != a.user_id AND b.created < a.created
LEFT JOIN social.people pa ON pa.user_id = a.user_id
LEFT JOIN social.people pb ON pb.user_id = b.user_id
WHERE i.provider = 'apple'
  AND ((i.email != '' AND lower(i.email) = lower(b.email))
       OR (pa.name != '' AND lower(pa.name) = lower(pb.name))
       OR (a.display_name != '' AND lower(a.display_name) = lower(b.display_name))
       OR (a.referred_by != '' AND a.referred_by = b.referred_by
           AND abs(a.created - b.created) < 86400))
ORDER BY a.created DESC
LIMIT 200
```

The spec's "same @handle" test is dropped: handles are unique (`social.people_handle`), so two accounts never share one. Write the four answers here when they are run; change nothing in production.

### Still open from Phase 0

- [ ] Owner: run Q1 to Q4 and paste the counts and the Q4 candidates here.
- [ ] Owner: say which TestFlight build the testers have.
- [ ] Owner: was the relay registration (`APP_STORE.md` Part A step 8) done?
- [ ] Owner, if a phone and a staging account are free: cold-launch a let-in account that has not finished its first run and record whether the card opens over "Who are you?".

## Phase 1 proposal: the first-run gate (for review; not built)

### Call sites today (f18aa20)

| Function | Called from | Notes |
| --- | --- | --- |
| `noteActivation(_:)` (`AppModel.swift:1288`) | `askWho` (813), `refreshWho` (1038), `askActivation` (1285) | `askActivation` has no callers in `ios/`. Each call starts a new `checkActivation` task. |
| `checkActivation()` (1298) | `noteActivation` (1292), `entry`'s `didSet` on reaching `nil` or `.welcome` (265) | The guard is read once, before `await you.loadActivation()`. |
| `beginEntry(handoff:)` (`YourFAM.swift:481`) | `open()` (790), `joinWaitlist` (1006), `afterSignIn` (1016), `passwordSet` (1031) | `afterSignIn` is reached from 935, 976, 985, 991, 1085, 1311, 1340, 1361 (every log-in, provider, link and reset). |
| `owedActivation` read | `FAMApp.swift:197` (the card), `Tour.swift:218`, `AppModel.swift:2424` | |
| `IdentityView.birthOwed` | set once in `fill()` (`ProfileEdit.swift:895`) | A copy; never cleared. |

### The gate

One stored flag and one derived property on `AppModel`:

```swift
/// Set synchronously before anything can ask whether the date is owed, on a
/// phone that is about to decide its first run; cleared when `beginEntry`
/// decides (D2). Never read on its own: use `inFirstRun`.
private var firstRunPending = false

/// The first run is pending or under way on this phone: the activation
/// card is held (D1). `.welcome` is outside it, so the card stays the
/// backstop before the first brief (the owner, Dec 16).
var inFirstRun: Bool {
    if firstRunPending { return true }
    switch entry {
    case .checking, .identity, .interests, .password: return true
    case .welcome, nil: return false
    }
}
```

The same shape as the web's `inFirstRun()`, which reads the screen rather than a flag.

**Set (synchronously, before any `await` that could let `checkActivation` run):**

1. `open()`: after the `api.token != nil` guard and before `ask` is created, `firstRunPending = !UserDefaults.standard.bool(forKey: Self.entryKey)`. This closes F1.
2. `afterSignIn`: `firstRunPending = true` before `await refreshWho()`. Every sign-in calls `beginEntry`, which decides.
3. `joinWaitlist`: the same, before `await refreshWho()`.
4. `passwordSet`: `firstRunPending = !entryKey` before `await refreshWho()`.

**Cleared:**

1. `beginEntry`, at every exit: `stage != .ready`, demo, preferences unreadable, `introDone`, and when it sets `.identity` or `.interests` (`entry` carries it from there). On the three exits that set `entry = nil`, it then calls `await checkActivation()`, so an account that finished its first run before §411 and has no date still gets the card once (Phase 1's third box).
2. `open()`: when `ask` returns false, or `stage != .ready` after it (signed out, waitlisted, offline), or `entryKey` is set and `beginEntry` is not called.
3. `forgetEverything()` (sign-out, deletion), beside `activationOwed = false`.

**`checkActivation` (D2):**

```swift
func checkActivation() async {
    guard mayShowActivation else { return }
    guard let found = await you.loadActivation() else { return }
    // Anything could have happened during the read: test again (D2).
    guard mayShowActivation else { return }
    activationOwed = false
    if found.needed == true { owedActivation = found }
}

private var mayShowActivation: Bool {
    activationOwed && stage == .ready && !inFirstRun && owedActivation == nil
        && listener?.passwordNeeded != true
}
```

`activationOwed` is left true when the guard fails, as today, so the `.welcome` and `nil` `didSet` still re-checks.

**A card already open when the run starts** (the fourth box): in `entry`'s `didSet`, if `inFirstRun && owedActivation != nil`, set `owedActivation = nil` and `activationOwed = true`.

**`IdentityView` reads the date live** (the fifth and sixth boxes). `birthOwed` stops being `@State` and becomes `!editing && model.dateOwed`, where:

```swift
/// Whether the date of birth is still owed: `/api/activation`'s answer once
/// read (fresh after every save), else `/api/auth/me`'s.
var dateOwed: Bool {
    if let a = you.activation { return a.needed == true }
    return listener?.activationNeeded == true
}
```

`saveBirth` already calls `you.loadActivation()` after a save (`ProfileEdit.swift:800`), so the field goes when it is answered, anywhere. `beginEntry` (`YourFAM.swift:517`) and `fill()` (895) read `dateOwed` instead of `listener?.activationNeeded`. `Listener` stays immutable. `birthHelp` and `birthNotice` stay as `@State` filled from the same read. The notice's words come from the server, unchanged (D17).

**The place** (the seventh box). With the gate, the card cannot open during the first run, so the F1 double place goes with it. After the first run the card fills from the saved place, as today.

**The web** (the eighth box). Add the re-test after `loadActivation()` in `checkActivation`, and a test in the existing activation suite, if there is none, that it holds during a first-run screen.

**Tests** (`tests/test_ios_app_contract.py`, contract checks on the Swift source): the flag is assigned in `open()` before `askWho`'s task is created; `checkActivation` tests `mayShowActivation` after `await you.loadActivation()`; `IdentityView` has no `@State` named `birthOwed`; `beginEntry` reads `dateOwed`. `tests/test_activation_411.py`: a `POST /api/activation` carrying only `birth_date` leaves `needed` false.

**Questions for review**

1. `.password` is counted as inside the first run, as the web's `screen-password-first` is. `beginEntry` never sets it since §950, so this changes nothing today. Keep it?
2. Calling `checkActivation` from `beginEntry`'s straight-in exits changes `open()`'s order for a finished account from "Terms, then card" to "card, then Terms" in a rare case (an account with `introDone` on a phone without `fam.entryDone`). The two are separate layers and both open. Acceptable, or should the card wait for `checkTerms`?

## The flow, today and after

A let-in member signing in with Apple, the commonest path once Apple is the first button:

| | Today | After |
| --- | --- | --- |
| 1 | Continue with Apple | Continue with Apple |
| 2 | Terms card over the next screen | "Who are you?": name from Apple already in it, one date of birth, place, the Terms tick. Header: step 1 of 2 |
| 3 | Sometimes the activation card: date of birth, place, gender | Topics: step 2 of 2, back to "Who are you?" |
| 4 | "Who are you?": name typed, date of birth again, place again. "Step 2 of 3", no back | Welcome, one play button, back to topics |
| 5 | Topics: "STEP 2 OF 2", no back | |
| 6 | Welcome, one play button, no back | |

Somebody who joined by email and taps Continue with Apple: today a second account and a place in line; after, their own account (shared email) or one line that finds it (hidden email).

## Decisions and why

Each carries its reason so a later change is deliberate. Three decisions that change a written rule or a signed-off screen were put to the owner and signed off on Dec 17: D12, D13 and D15. They are marked **Decided** and are no longer open. D14 was signed off on Dec 18 ("D14 yes").

| # | Decision | Why |
| --- | --- | --- |
| D1 | During the first run, "Who are you?" is the only place the date of birth is asked. The activation card is for an account past its first run that still owes it. | §950 already decided this ("one screen, not 'A few things before you start'"); the code has no rule enforcing it, only task ordering (F1). |
| D2 | The rule is enforced by state, not timing: a first run that is pending or under way on this phone blocks the card, and the guard is tested again after every `await`. | A guard read before a network call says nothing about the moment after it. |
| D3 | One header for every first-run screen, driven by `DoorModel.steps`: back top left, marks and count in the middle, forward top right. `StepMarks`' fixed "of 3" leaves the first run. | Two shells are why the count is wrong and why "Who are you?" has no back (F2, F3). One list of steps cannot disagree with itself. |
| D4 | Forward is the step's own primary action by another route: it runs the same checks and the same save as the big button. It is shown only when the step may go on; otherwise Skip where the step allows one; otherwise nothing. | A forward that skipped validation would let somebody past a required date of birth. Hidden rather than greyed follows `no-dead-controls`. |
| D5 | The big button at the bottom stays. | The corners are small targets; the 45 to 65 audience needs the large one. The corners and the swipe are for moving around, the button for going on. |
| D6 | Swipes begin at the screen's edges: from the left edge for back, from the right edge for forward. | A whole-screen swipe would fight the topic tray's sideways scroll, the place suggestions, the date wheels and the photo editor's pan. An edge swipe is also what iOS has taught everybody. |
| D7 | Back skips a step that committed something that cannot be undone (making the account, the Apple sign-in). On the first signed-in step, back is hidden and a line at the foot says who is signed in with "Not you? Log out". | Going "back" to an account form for an account that exists is a dead end. The log-out line is the missing way out (F2) and the safety net for F7. |
| D8 | Going back shows what was saved, and going on saves again only what changed. A date of birth already saved is not asked again. | Back must never cost anybody their answers or re-ask the one field with consequences. |
| D9 | The app sends Apple's name with the sign-in, in a new optional `full_name` field. The server uses it only for a new account or an empty `display_name`, cleaned as a typed name is, and never overwrites. | Apple gives the name once, to the app (F5). It is the person's own typed-equivalent, so it gets the trust of a typed name and no more. Additive, so installed builds keep working (`old-clients`). |
| D10 | A relay address is kept as the way to reach the account and is never drawn as "your email". Clients show "Apple · private email"; the admin shows the address with an "Apple relay" tag beside the name and @handle. | The address is real and needed for mail, but it identifies nobody to the person or to an admin (F4). `oauth.py`'s own note says it "must never be presented as 'your email address' without qualification". |
| D11 | Hide My Email keeps working and nobody is asked for a "real" email during sign-up. | It is the point of the Apple button, and an extra field is the opposite of this plan. Reaching them is solved by the relay registration (F6), not by asking again. |
| D12 **Decided (owner, Dec 17): yes** | An Apple sign-in whose address is verified by Apple, is not a relay address, and equals the address of an existing account **whose only way in is the emailed link** (no password, no Apple or Google) signs in to that account and attaches Apple to it. | It removes the second account for everybody who shares their email (F7). It narrows a written rule: `sign_in_with` says an address is "never a key" because a provider could assert somebody else's. Here the bar does not drop: such an account can already be entered by whoever reads that mailbox (the one-tap link, §950), and Apple has verified the same mailbox. An account with a password is left alone: its owner logs in and links Apple in Settings, which exists. Google is left out until asked for. |
| D13 **Decided (owner, Dec 17): yes** | For a hidden email, one line on the waitlist page and at the foot of the first signed-in step: "Already joined with an email? Find my account". They type the address; FAM mails the existing one-tap link; opening it while signed in as the new, empty Apple account moves Apple onto the old account and deletes the empty one. | Nothing can match a relay address to a person, so the person has to say. A line costs a new user nothing; an interstitial would cost every new user a tap. The move happens only when the new account is empty, so nothing of anybody's is ever merged or lost. |
| D14 **Decided (owner, Dec 18): yes** | One line under the first screen's buttons: "Joined with your email? Log in with email." | Prevention is cheaper than recovery, and §744 showed that the biggest button gets pressed. |
| D15 **Decided (owner, Dec 17): yes** | During the first run, owed Terms are a tick on "Who are you?" above Next, with the same sentence and links. The Terms card stays for everything else (new Terms for an existing account). | The card is the first thing a new account sees, over the form (F8). The tick keeps "Terms ticked at sign-up" (`app-review-safety`) and "before the first audio" (owner, Dec 16); it changes the wording of `two-doors` ("owed Terms and date-of-birth cards come before it"), so the rule text moves in the same commit. |
| D16 | "Who are you?" draws the avatar once: the card's face is the photo control. Field order: name, @handle, date of birth, place. The ambassador code sits behind "Have an ambassador code?". | It brings the required date above the fold and removes a duplicate (F9). The code is for a few people and should not push a required field down for everyone. |
| D17 | The counting notice under the date of birth keeps its words exactly. Only its position and spacing may change. | The owner approved that wording (§410, §411), and finishing the step records a yes to being counted *because the screen showed the notice*. Shortening it is a privacy decision, not a layout one. |
| D18 | The date of birth is picked on wheels (month, day, year) that open on a year in the middle of the audience's range, and stays "not set" until the person confirms. | A calendar that opens on today is the slowest way to enter a birth year (F9). "Not set until confirmed" keeps today's rule that an untouched picker is not an answer. |
| D19 | The name field takes focus only when it is empty. | A keyboard over a form that is already filled hides the fields that are not. |

## Implementation plan

One phase per branch, each reviewed before the next begins, as the beta spec ran. Phases 1 and 2 need no server change. Every phase is cleared to build once the one before it is reviewed; D14 was decided on Dec 18. Order is by harm first, then size.

Order: Phase 0 Confirm → 1 One birthday → 2 One shell → 3 Apple accounts → 4 No second accounts → 5 Fewer interruptions → 6 Measure.

### Phase 0: Confirm (no code changes)

- [x] Reproduce F1 or rule it out (by reading, Dec 18; the phone check is still the owner's). Read the paths again at the current `Main`; say which launches and sign-ins can show both askers. If a phone and a staging account are to hand (owner), cold-launch a let-in account that has not finished its first run and record what opens.
- [x] List every other field asked in two places on the path from first screen to first listen (the place is one on the F1 path). Add what is found to this file.
- [ ] From production, read-only (`admin_tracker.py` has recipes for accounts): how many accounts have a relay address; how many Apple accounts have an empty `display_name`; how many Apple accounts have an empty email; and for each, whether an email-joined account plausibly belongs to the same person (same @handle or name, or made on the same day by the same inviter). Report counts and the candidates, change nothing.
- [ ] State which TestFlight build the testers have and whether it contains §950 and §922.
- [ ] Owner: confirm whether the relay registration in `APP_STORE.md` Part A step 8 was done (see "Outside the repo").

Done when F1 and F7 are each marked confirmed or corrected in this file, and the counts are written down.

### Phase 1: One birthday

- [x] Add a first-run gate the app sets synchronously, before `askWho` can start `checkActivation`: true from launch on a phone that has not finished the first run (`entryKey` unset), and through `.checking`, `.identity` and `.interests`. `checkActivation` refuses while it is set. The welcome screen keeps today's behaviour as a backstop: if a date is somehow still owed there, the card opens before the first brief (owner, Dec 16: "keep them before audio").
- [x] `checkActivation` tests its whole guard again after `await you.loadActivation()` and only then sets `owedActivation`.
- [x] When `beginEntry` lets an account straight in (`entry = nil`: `intro_done`, or preferences unreadable), it clears the gate and calls `checkActivation`, so an old account that owes the step is still asked once, by the card.
- [x] If the card is somehow open when `entry` becomes `.identity`, close it and leave the step owed.
- [x] `IdentityView` reads whether the date is owed from `you.activation` live, not from a copy made in `fill()`. A date answered anywhere makes the field go and unblocks Next.
- [x] After `saveBirth` succeeds, the app's copy of `activation_needed` is refreshed, so `beginEntry` and `fill()` never route on a stale `true`.
- [x] The place: on any path where the card does open, it is filled from the saved place (it already reads `activation.location`); confirm no path asks for a place the account already has.
- [x] Check the web again against D1 and D2. By reading it already holds the card (`inFirstRun()`); add a test if it has none.

Tests: `tests/test_ios_app_contract.py` gains checks that `checkActivation` re-tests after its `await`, that the gate is set in `open()` before `askWho`, and that `IdentityView` does not copy `needed` once. `tests/test_activation_411.py` already covers the server; add a case that a `POST /api/activation` carrying only `birth_date` leaves `needed` false (consent recorded).

Built (§957): the gate is `firstRunPending` plus `inFirstRun` on `AppModel`; `checkActivation` tests `may()` before and after its read; "Who are you?" opens the date field only on `/api/activation`'s answer (`you.activation?.needed`), with its help and counting notice read from the same answer, so a failed read never shows the field without the notice (D17; found re-reviewing, Dec 18); `beginEntry` routes on `model.dateOwed` (`saveBirth`'s re-read is the refresh; `Listener` stays immutable); the web re-tests `inFirstRun()` after `loadActivation()`. Tests: `tests/test_ios_app_contract.py::test_the_first_run_holds_the_activation_card_by_state_957`, two new cases in `tests/test_activation_411.py`; the pinned strings in `test_entry_phase2.py`, `test_build29_ios.py` and `test_ios_app_contract.py` changed on purpose.

Not yet done (owner, on a phone): Done when, on a phone: a let-in account cold-launched before its first run is finished sees one date field and no card; killing the app on "Who are you?" and reopening still shows one; an account that finished its first run before §411 and has no date still gets the card once; an under-13 date still asks to confirm and deletes on yes.

### Phase 2: One shell, back and forward

- [x] Lift `DoorShell`'s header into one view used by every first-run screen: `DoorTopicsStep`, `DoorAccountStep`, `IdentityView(.firstRun)` and `FirstBriefView`. It reads the run from `DoorModel.steps`, so the bars and "STEP n OF m" are right for fresh, invite and member (F3). `StepMarks` stays only where it is still used outside the first run; confirm `InterestsView`'s first-run mode is unreached before touching it, and do not delete it in this phase.
- [x] Top left: back, per the table below. Top right: forward when the step may go on (D4), else Skip where the step has one today, else nothing.
- [x] Edge swipes (D6): from the leading edge runs back, from the trailing edge runs forward, under the same conditions as the buttons. Off while a sheet, alert or the photo editor is up and while a save is in flight. They must not take the topic tray's sideways scroll, the place suggestions, or the date wheels.
- [x] Motion: back is today's push reversed (in from the leading edge); Reduce Motion fades, as `DoorFront.push` does. A fast double tap or swipe never moves twice (`DoorFront.go`'s 0.3 s guard, shared).
- [x] Accessibility: the buttons are the labelled path ("Back", "Next"); VoiceOver's escape gesture runs back; the header's step label stays one element. Larger text never squeezes the header (`large-text`): heights are floors.
- [x] `DoorSignedIn` gives its topics step a real `back`, to "Who are you?". Returning there shows the saved name, @handle, photo and place; the date field is gone because it is no longer owed (D8).
- [x] The welcome screen gets back, to topics. `DoorModel.arrive` has already saved the topics and `intro_done`, and reset the run; going back reloads the saved picks the way `DoorSignedIn.begin()` does for a member. Quitting on the welcome screen and reopening goes straight in, as today.
- [x] First signed-in step (D7): no back; a line at the foot, "Signed in as <name or 'Apple · private email' or the address>. Not you? Log out", using the existing `model.signOut()` and its confirm.
- [x] Update `two-doors` in `docs/claude/product.md` and its line in `CLAUDE.md` in the same commit.
- [x] Web: the door's shell (`#screen-ob`) already has back. Add the forward control under D4 there; no swipe on the web. Note any gap in `ios/FAM/PARITY.md`.

What back and forward do, by screen:

| Screen | Back | Forward |
| --- | --- | --- |
| Promise / inviter page | none | none (its buttons are the choices) |
| Topics, signed out (fresh) | promise | account, as Continue does |
| Account | topics (fresh) or the inviter page (invite), as today | none: creating the account is the big button's alone |
| "Who are you?" | hidden: it is the first signed-in step on every run today (D7); the log-out line stands in | topics or welcome, once the name, @handle, any owed date and any owed Terms tick are there |
| Topics, signed in | "Who are you?" | welcome, as Continue does |
| Welcome | topics | none: Play is the only action (owner, Dec 16) |

Tests: contract checks that all four screens build the shared header; that no first-run screen passes `back: nil` where the table gives one; that the count comes from `door.steps`. These pinned strings change on purpose and their tests are edited in the same commit: `DoorTopicsStep(door: door, back: nil, next: { arrive() })` in `test_the_iphone_asks_free_ears_after_the_first_listen_950` (`tests/test_ios_app_contract.py`), and `StepMarks(step: 2)` in `tests/test_build10_find_friends_ios.py` (line 85 at f18aa20). `tests/test_follow_ios_700.py` pins `StepMarks(step: 3)` on `InterestsView`, which this phase leaves alone.

Built (§958): `Views/FirstRun.swift` holds `FirstRunHeader`, `FirstRunSwipes` (18 pt edge strips under the header; off while saving), `FirstRunPace` (the shared 0.3 s guard) and `FirstRunSignedInAs`; `DoorShell`, "Who are you?" and the welcome screen draw the header; `DoorModel.steps(for:)` is the one list, and `signedInSteps` makes "Who are you?" count a let-in member's run (1 of 2) before `DoorSignedIn` has reset the flow. Three refinements of the table, for review:
- **Welcome's back goes to the run's last step**, which is the topics for invite and member runs but "Who are you?" for a fresh download (its topics came before its account, so its last step is the profile). Going back reads the saved topics again (`DoorModel.returning`), and a run whose saved list was read now *replaces* it on the way forward (`arrive`: `if memberRead`), so a pick taken out on the way back stays out.
- **Moving between screens that are separate stages** ("Who are you?" ↔ signed-in topics ↔ welcome) is instant both ways, as going forward is today; the slide, reversed for back, is inside the door (`DoorFront.slide`).
- **D8's "saves again only what changed"**: going on from "Who are you?" a second time sends the name, handle and place again. The values are the same, so nothing changes on the server; the date of birth is not sent again (its field is gone once answered).
- The log-out line's confirm says "You can sign in again from the first screen." (new words; the waitlist page's own warning stays for an account in line with no password).

Done when, on a phone, every screen from topics to welcome can be left backward and re-entered forward by button and by edge swipe, with nothing lost and nothing asked twice; the count is right on all three runs; and the tray still scrolls sideways under a thumb.

### Into a TestFlight build (phases 1 and 2)

The owner compiles builds on other branches, so phases 1 and 2 ship by merging this branch into the one that cuts the build. What that branch needs to know:

- **Merge, don't cherry-pick**: `claude/gracious-mendel-blpbuo` has Main merged into it (Main at d69c1f6, the lock-screen picture, §955), so it merges cleanly into anything built on Main. The Swift, web and tests merged with no conflicts into each open branch tried on Dec 18; only `PROBLEMS.md`, `PROBLEMS_INDEX.md` and the two generated preview files conflict. For those: keep both sets of log sections in number order, run `python3 tools/problems_index.py`, and rebuild the preview (`python preview/build_live_preview.py`).
- **The build number is not raised here**: `project.yml` stays at 29, so the build branch sets it.
- **No API change**: phases 1 and 2 call only endpoints build 29 already calls (`/api/activation`, `/api/preferences`, `/api/auth/me`, sign-out), so `releases/contracts/ios-1.0.0.json` and `releases/registry.json` need no recut for them.
- **One new Swift file**: `ios/FAM/FAM/Views/FirstRun.swift`. XcodeGen adds files by folder, so regenerating the project picks it up; a hand-kept `.xcodeproj` would need it added.
- **Not compiled here**: no Swift compiler in this environment. The first compile is the build branch's. The new Swift uses only APIs the app already uses elsewhere (`accessibilityAction(.escape)` in `Tour.swift`, `DragGesture`, `ViewModifier`).
- **On a phone, before testers** (the done lines of phases 1 and 2, gathered):
  1. A let-in account that owes its date of birth, cold-launched: the date is asked once, on "Who are you?", with the counting notice under it; no card over it, and none again on the welcome screen.
  2. The step count on all three runs: a fresh download (topics 1 of 3, account 2 of 3, "Who are you?" 3 of 3), an invite (1-3 of 3) and a let-in member ("Who are you?" 1 of 2, topics 2 of 2).
  3. Every screen from topics to the welcome screen left backward and re-entered forward, by the header's buttons and by an edge swipe; nothing typed or picked is lost, and nothing answered is asked again.
  4. The topic tray still scrolls sideways under a thumb, and nothing at the very edge of "Who are you?" stops answering a tap while forward shows.
  5. VoiceOver: the header reads "Back", "Step n of m", "Next"; the two-finger scrub goes back on the door and the welcome screen, and closes Edit profile and the free-ears sheet.
  6. "Not you? Log out" signs out after its confirm; an Apple private-relay account reads "Apple · private email".

### Phase 3: Apple accounts are whole

- [x] Server: `ProviderRequest.full_name` (optional, bounded, default ""). In `auth_provider`, pass it as the display name when the token carries none; `sign_in_with` uses it for a new account, and for an existing one only where `display_name` is empty (D9).
- [x] iPhone: `finishApple` formats `credential.fullName` (given and family name) and sends it; `FAMAPI.signIn(provider:)` gains the field.
- [x] Web invite page: send `res.user.name` (first and last) as `full_name` when Apple includes it.
- [x] "Who are you?" opens with that name in the field (it already reads `you.account?.displayName`); with D19 the keyboard stays down.
- [x] Server: an `email_private_relay` boolean on `/api/auth/me`, `/api/account` and the admin's account rows. Prefer the token's own `is_private_email` claim when present, stored at sign-in; fall back to the address's suffix for accounts made before this.
- [x] Clients (D10): "Signed in as" in Settings and Edit profile, and the new log-out line, say "Apple · private email" for such an account. Admin lists show the tag, the name and the @handle.
- [x] Mail (F6): the admin's mail or health panel says how many accounts sit on a relay address and whether a let-in notice is queued to one, so a silent drop has somewhere to be noticed (`failures-visible`). Code cannot verify the registration itself.
- [x] `ACCOUNTS.md` and `APP_STORE.md` say what changed.

Built (§959): `oauth.VerifiedIdentity.private_email` reads Apple's `is_private_email` (`_claim_true`, as `email_verified` is read); `identities.private_email` keeps it beside the address it describes; `AccountStore.email_private_relay` and `relay_user_ids` answer the flag (the claim, else the suffix). `sign_in_with` takes `private_email`, and its name now also fills an existing account with none (`_fill_display_name`, cases 1 and 2), never over one. `email_private_relay` is on `/api/auth/me`, `/api/account` and the provider sign-in's answer. The waitlist admin's rows and the funnel's carry `relay` (an "Apple relay" tag beside the name and @handle), and its notices `relay`: accounts on a relay address, their let-in emails and reminders waiting, and sent (not delivered). Three notes the plan did not cover:
- The name also fills an *existing* account with no name, by any provider and on linking from Settings, as D9's wording reads ("an empty `display_name`"); a Google token's own name does the same.
- Settings' sign-in methods list draws no address, so nothing there needed changing; the web's `#passwordFirstEmail` (Set your password, §606) keeps the raw address, because only an email-joined account sees it.
- No route was added, so no contract recut for this phase alone; the build branch recuts if its audit says so.

Note for testers already signed up: Apple sends a name on the first authorization only, so it will not send theirs again unless they stop using Sign in with Apple for FAM in their iPhone's Apple Account settings and sign in afresh. Their names come from "Who are you?" as today. Nothing here backfills.

Tests: `tests/test_oauth.py` and `tests/test_account_management.py` (name used for a new account, never overwrites, cleaned; the relay flag on `/api/auth/me` and `/api/account`); `test_provider_sign_in_sends_what_the_server_reads` gains `full_name`; a release contract is added, not edited (`old-clients`).

Done when a new Apple sign-up on a phone lands on "Who are you?" with its name filled in, Settings never shows a `privaterelay` string, and the admin can tell who a relay account is.

### Phase 4: No second accounts (D12, D13 and D14 decided)

- [x] D12: in `sign_in_with`, before case 3 makes an account, look for the narrow match (Apple, verified, not relay, an account with that address whose only way in is the emailed link). On a match, link and sign in to it. Rewrite the docstring's rule to say exactly what the exception is and why. `ACCOUNTS.md` likewise.
- [x] D13, the API first (`api-before-screen`): one endpoint that takes an address from a signed-in, empty, provider-made account and mails that address's existing one-tap link, answering the same sentence whether or not the address is known; and the link's handler (`POST /api/auth/link`), when opened by such a session, moves the provider identity and its kept Apple refresh token onto the older account, deletes the empty one, and signs the phone in to the older account. Rate-limited as `_email_sign_in_link` is.
- [x] "Empty" is defined in one place and tested: no plays, no topics chosen, no follows or friends beyond the referral's own, no messages, no purchase, no @handle chosen by hand. Anything else is refused with a sentence and the help contact; nothing is merged.
- [x] iPhone and web: the "Already joined with an email? Find my account" line on the waitlist status page and at the foot of the first signed-in step, shown only to an account made by Apple or Google.
- [x] D14: the one line under the first screen's buttons. *Owner, Dec 18:* yes.
- [x] Admin: a read-only list of likely second accounts from Phase 0's query, for the owner to sort out by hand. No automatic clean-up of existing accounts.

Tests: `tests/test_account_management.py` and `tests/test_waitlist.py`: the narrow match links, and each near-miss does not (password set, another provider linked, relay address, unverified address, Google); the move happens only for an empty account, carries the refresh token, and the old session is ended; the address endpoint says the same thing for a known and an unknown address; deletion of the moved account still revokes Apple.

Done when a tester who joined by email and taps Continue with Apple ends up in their own account with their email shared, and can reach it in under a minute with it hidden.

**Built (§960, Dec 18).** D12 in `sign_in_with` (`email_verified`, `link_only`); "empty" is `app._account_empty_reason`; `POST /api/auth/find-account` (one sentence, five an hour per account); the move in `/api/auth/link` and `/claim/<code>` (`_move_onto`: identities and their Apple token moved, the empty account erased, `moved: true`); `joined_with_provider` on `/api/auth/me` and the provider sign-in; the line on both clients' waitlist page and "Who are you?"; D14 under the inviter page's button and as Log in with email's caption on the plain first screen; `/api/admin/second-accounts` drawn on the waitlist admin. Changed from the plan: a link opened by an account that is not empty signs in to the link's account as before (§950) and moves nothing, rather than refusing. For the build branch: one new route (`/api/auth/find-account`) the next build calls, so the release contract is recut there. On a phone: the "Done when" line above.

### Phase 5: Fewer interruptions (D15 decided)

- [x] D15: while `entry != nil` and Terms are owed, "Who are you?" draws the tick row (the existing `TermsSentence`) above Next; Next refuses without it the way it refuses a missing name; the tick is recorded through the existing accept call with the owed version. `TermsLayer` holds while the first run is under way and opens as today otherwise.
- [x] D16: one avatar; the order name, @handle, date of birth, place; the ambassador code behind its link, opening the same field and the same `saveAmbassador`.
- [ ] D17, D18: the date on wheels in a small sheet, as `MomentTimeSheet` does for a time; the help line and the counting notice directly under the field, words unchanged, and visible without scrolling on the smallest supported phone at default text size.
- [x] D19: focus the name only when empty.
- [x] Web: the same order and the Terms tick on `#screen-identity`, or a note in `PARITY.md` saying why not.

Tests: contract checks for the tick's presence and that Next sends the accept before leaving the step; the notice's words equal the server's (`/api/activation` `counting.notice`), never a literal in the app; shots at the smallest phone and at the largest text size (`tools/shots.py` for the web; the phone is the owner's).

Done when a new account goes from the Apple sheet to topics through exactly one screen, with nothing opening over it.

**Built (§961).** As the boxes say, on iOS and the web: the tick above Next, held Terms card, Terms read before the run is decided, one avatar, name/@handle/date/place, the code behind its link, `BirthWheelSheet`. Tests: `tests/test_first_run_961.py`. The phone's shots and the "done when" walk are the owner's.

**Review (§961).** D17's box is open again: the wheels and the words under the field are built, but "visible without scrolling on the smallest phone" is not met. Measured on the web at 375x667 (the smallest phone iOS 17 runs on) with the date and the Terms owed and the server's own words, the counting notice ended about 85 px under the top of the dock (the first measure, 50 px, used a placeholder notice half the real one's length). The owner: "Hide lede when date owed" - done on both clients; it now ends 35 px under the dock. The iPhone's dock is taller (the tick, Next, "Signed in as", Find my account), so it is very likely further short there. The owner then: "Drop the card's label". The label goes while the date is owed, and the card is a little shorter then (68 px floor, 9 px padding, smaller gaps around it), on both clients. On the web at 375x667 the notice now ends 3 px above the dock. Not measured on the iPhone (no simulator here; the owner's check), whose dock is taller.

### Phase 6: Measure

- [x] `invites.FirstRun` gains two stamps, profile saved and topics saved, so the admin's funnel (§924) shows where inside the app people stop, between first open and first listen.
- [x] Compare the share of let-in accounts reaching a first listen, and the median time from first open to first listen, before and after each phase.
- [ ] The five over-the-shoulder sessions already owed (beta spec, phase 3) are run on the new flow.

**Built (§962).** `profile_saved` (`/api/me`) and `topics_saved` (`/api/preferences` with topics, or the run's end with none picked - fixed in review) join `invites.FIRST_RUN_STEPS`, set once, from any client, counted over accounts let in since `steps_since`; the funnel shows both as columns. "Before and after each release" on `/admin/waitlist`: mark a release with a name and a day; each window is the accounts let in while it was the newest, with the share reaching each step, the share reaching a first listen and the medians (first open, and let in, to first listen). The sessions are the owner's. Tests: `tests/test_first_run_measure_962.py`.

## Rules this plan touches

Read each rule's full text before changing what it covers (`grep -n 'rule:ID' docs/claude/*.md`).

| Rule | How |
| --- | --- |
| `two-doors` | The shared header, the counts, back and forward (phase 2); Terms as a tick (phase 5). Text updated in the same commits. |
| `app-review-safety` | Terms still ticked before the first audio; the place it is ticked moves (D15). |
| `no-dead-controls` | Forward and back are hidden when they would do nothing, never greyed. |
| `old-clients` | Only additive fields (`full_name`, `email_private_relay`); installed builds keep the card and the old sign-in body. |
| `api-before-screen` | Phase 4's endpoints before either client's line. |
| `listener-id-server` | The account to move to comes from the emailed code and the session, never from a parameter. |
| `failures-visible` | Relay mail counts in the admin (phase 3). |
| `large-text` | The new header and "Who are you?" at the largest text size. |
| `waitlist-gate` | Unchanged: a linked or recovered account keeps its own status; nothing here lets anybody in. |

The usual loop applies to every phase: `./dev.sh check`, a `PROBLEMS.md` section (the next free number after §950), the index regenerated, the preview republished, Swift parsed but not compiled here and said so.

## Outside the repo (owner)

- **Apple Developer > Services > Sign in with Apple for Email Communication:** register the domain and the exact address in `MAIL_FROM`, with SPF and DKIM passing. Until then every relay account is unreachable by email (F6). This is the single change with the most effect on Apple sign-ups and needs no code.
- **A real phone** for phases 1, 2 and 5: the Swift is not compiled in CI.
- **Existing second accounts:** decide per person from the admin list (phase 4); nothing is merged automatically.

## Risks and checks

| Risk | Check |
| --- | --- |
| F1's cause is something else, and phase 1 fixes a race nobody hit. | Phase 0 reproduces before code; D1 and D2 are right whatever the trigger, because one asker enforced by state covers every path. |
| The gate hides the card from an old account that truly owes it. | `beginEntry` clears the gate and calls `checkActivation` whenever it lets an account straight in; a test covers the pre-§411 account. |
| Edge swipes steal scrolls or fire by accident. | Edges only, horizontal only, off under sheets; tested by hand on the tray, the place list and the wheels. If it cannot be made reliable, ship the buttons and leave the swipe out rather than ship a flaky one. |
| Going back from the welcome screen loses or doubles topics. | Reload from saved preferences; saving the same list twice is the same list; a test on `arrive` called twice. |
| D12 lets somebody into an account that is not theirs. | Apple-verified, non-relay, link-only accounts only; every near-miss has a test that it does **not** link. |
| D13's move deletes something that mattered. | Only an account that passes the one "empty" test; refused otherwise. |
| Terms as a tick weakens the record of consent. | The same accept call, the same version, the same sentence and links; only the container changes. |
| The name Apple sends is used where it should not be. | New account or empty name only; cleaned like a typed name; never overwrites. |

## Moving this into Claude Code

1. Commit this file at the repo root as `signup-streamlining-spec.md`, beside `beta-invite-onboarding-spec.md`.
2. Keep the reason next to every decision; update this file in the same commit as any behaviour change.
3. Start with the prompt below.

```text
Read CLAUDE.md, then signup-streamlining-spec.md in full, before changing anything.
The spec was written from a reading of Main at f18aa20; line numbers will have moved.

Task 1 (no code changes): do Phase 0. Re-trace F1 and F7 against the current Main and
mark each "confirmed" or "corrected" in the spec, with the paths that can show both
date-of-birth askers. List any other field asked twice between the first screen and
the first listen. Write the read-only production queries for the counts in Phase 0
and say how to run them; do not run anything against production yourself.

Task 2: propose the first-run gate for Phase 1 (where it is set and cleared, and every
call site of checkActivation, noteActivation and beginEntry), then stop and wait for
review.

Rules: one phase per branch, pushed to the session's branch, no pull request unasked.
Do not start a phase until the one before it is reviewed. The owner decided D12, D13
and D15 on Dec 17 (yes to each): build them as written, and do not re-ask. D14 was
decided yes on Dec 18. Where the spec conflicts with the
code or with a rule in CLAUDE.md or docs/claude/, flag it and ask instead of choosing.
Tests that pin a Swift string this plan changes are edited in the same commit, on
purpose, naming the new PROBLEMS.md section. Only additive API fields (old-clients).
The counting notice's words do not change (D17). End every change with ./dev.sh check.
```

## Open questions

- [x] D12: link an Apple sign-in to a link-only account with the same Apple-verified address? *Owner, Dec 17:* yes.
- [x] D13: "Already joined with an email? Find my account" on the waitlist page and the first signed-in step? *Owner, Dec 17:* yes.
- [x] D14: one line under the first screen's buttons pointing email joiners to Log in with email? *Owner, Dec 18:* yes.
- [x] D15: Terms as a tick on "Who are you?" during the first run instead of a card? *Owner, Dec 17:* yes.
- [ ] Has FAM's sending address been registered with Apple's private email relay?
- [ ] Should back from "Who are you?" on a fresh download reach the topics picked before the account, or is hiding back there enough? (Default in this plan: hidden; only matters once the waitlist is off.)
- [ ] Top right, when a step is both complete and skippable: forward replaces Skip. Is that right, or should Skip move under the big button? (Default: forward replaces it.)
