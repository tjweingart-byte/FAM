# Beta onboarding: invite link to signed up

Dec 15, 2026 · @Ian

## Summary

The ideal FAM invite takes five moves from link to listening: tap the link, claim the spot, install, open, listen. One FAM page guides the whole way, and nothing is typed.

Three rules shape the flow:

- **One page guides the whole way.** Every invite opens a FAM page that says who invited you, plays a sample brief, and shows the next button.
- **Identity once, up front.** "Claim my spot" with Apple on that page creates the account and attaches the invite. The app recognises the person on first open.
- **Audio before setup.** A brief plays as soon as the app opens. Topics and alerts come after.

Today's path takes about eight steps across three other apps, loses the invite at install, and asks for an account before any audio. Apple's two installs stay while FAM is in TestFlight, and become one App Store button at launch.

The plan assumes iPhone testers joining through TestFlight. The current-flow section is a reconstruction, confirmed in phase 0.

## The ideal flow

A tester goes from the link to audio in five moves, and every screen has one obvious button.

1. **Tap the invite link.** A FAM page opens with "\[Inviter\] saved you a spot", one line on what FAM is, and a play button on a sample brief.
2. **Claim my spot.** One button, Continue with Apple, and one confirmation. The account now exists with the invite attached. An emailed code is the alternative.
3. **Install.** The page becomes two numbered buttons, "1. Get TestFlight" and "2. Install FAM", with the line "Come back here after step 1". At launch this is one App Store button.
4. **Open FAM.** Apple's sign-in appears at once and takes one confirmation. The first screen shows the inviter, already connected as a friend.
5. **Listen.** A ready-made brief plays straight away: the inviter's latest listen, or the day's top story. The topic picker, "When do you have a free ear?" and the alerts prompt follow the first listen.

Two cases sit outside the main path:

- **Stalled after claiming.** One reminder goes out a day later, to the address from step 2.
- **Arrived without claiming.** Someone who reaches the app another way, such as a forwarded TestFlight link, signs in and sees one screen: enter an invite code or join the waitlist.

|  | Today (assumed) | Ideal |
| --- | --- | --- |
| Guidance | None after the first tap | One FAM page from link to install |
| First audio | After installs, setup and account | On the page, then the moment the app opens |
| Typing | Email and password | None |
| FAM screens before audio | Setup screens and an account form | One welcome screen |
| Invite on first open | Unknown to the app | Attached to the account |
| A stalled tester | Invisible | Recorded and reminded once |

## Decisions and why

Seven decisions define the flow, and each carries its reason so that a later change is deliberate.

| Decision | Why |
| --- | --- |
| Every invite is a FAM link, never a bare TestFlight link | FAM controls the first screen, and the same link keeps working when the install moves to the App Store. |
| The account is created on the page, before install | An install wipes whatever the link carried. An account made first is the one carry-over that needs no typing and no guessing, and it gives an address for the reminder. |
| Sign-in is Apple first, emailed code second, no passwords | Every TestFlight tester already has an Apple Account. Apple issues the same user ID to a team's apps and websites, so the page and the app see one person ([Apple developer forums](https://developer.apple.com/forums/thread/762023)). |
| The page plays a sample brief | Hearing FAM is the reason to finish two installs. |
| The first brief in the app is ready-made | There is nothing to wait for and nothing to generate. The inviter's latest listen makes the first minute social. |
| Topics, listening time and alerts come after the first listen | Each is an easier decision once the person knows what a brief is. |
| One fallback: an invite code screen | It covers anyone who skips the page, and it is the gate that stops a forwarded TestFlight link from bypassing the waitlist. |

Two of these differ from FAM's current onboarding direction and need sign-off: the first listen comes before the topic picker, and the alerts prompt comes after the first listen. "Account before first listen" still holds; the account moves earlier, onto the page.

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

A new tester completes about eight steps in five places before hearing a brief, and has to return to the original message halfway through.

The assumed path, with the place each step happens:

1. **Message:** taps the invite link.
2. **Safari:** lands on Apple's TestFlight web page.
3. **App Store:** installs TestFlight.
4. **Message:** goes back to find the link. Likely stall point: TestFlight opens empty and the invite is still in the message.
5. **TestFlight:** taps Accept, then Install.
6. **FAM:** setup screens. FAM opens with no record of who sent the invite.
7. **FAM:** creates an account. Likely stall point: the account comes before any audio.
8. **FAM:** hears the first brief. This is the goal.

The path leaves the invite twice: once to install TestFlight, and again when FAM opens without knowing who sent it.

Apple fixes the middle of this path. A tester must install TestFlight, tap the link on the same device, tap Accept, then tap Install ([Apple's tester guide](https://testflight.apple.com/)). FAM controls everything before the first tap and everything after FAM opens.

The flow above rests on these assumptions, each to be confirmed in the phase 0 audit:

- Testers are on iPhone and join through TestFlight.
- The link people receive is a raw TestFlight link, with no FAM page in front of it.
- Sign-up asks for a typed email and password.
- The app has no record of the invite when it first opens.
- Onboarding runs the splash, the social hero, the topic picker, "When do you have a free ear?" and the alerts screen, then requires an account before the first listen.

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

Launch timing sets the scope. If the App Store release is under two weeks away, phase 1 ships with the App Store button from the start and the items marked beta only are skipped.

### Phase 0: Confirm and prepare

The plan rests on an assumed flow until this phase replaces it with the real one.

- [ ] Audit the invite, sign-up and onboarding code, and rewrite the Current flow section from what it does.
- [ ] Record one full run on a phone that has never had TestFlight.
- [ ] Take the baseline from existing counts: invites sent, TestFlight installs, accounts created, first listens.
- [ ] Write the invite message: who is inviting, what FAM is, and "two quick steps".
- [ ] Rewrite the TestFlight beta description and "What to Test" text in plain language (beta only).
- [ ] Use one TestFlight public link with a tester cap (beta only).
- [ ] Set up one help contact that a person answers.

Done when the real flow is written down and the next invites go out with the new message.

### Phase 1: The invite page

The page replaces the bare TestFlight link and stays in place after launch.

- [ ] Invite record: code, inviter, claimed account, furthest step, timestamps.
- [ ] Invite link route that opens the page with the inviter's name and photo.
- [ ] Sample brief player.
- [ ] "Claim my spot": Sign in with Apple on the web, with an emailed code as the alternative. It creates the account and attaches the invite.
- [ ] Install panel: two numbered buttons, remembered progress and the "come back here" line (beta only). One config value switches it to a single App Store button.
- [ ] Other devices: "Open in Safari" inside in-app browsers, a QR code on desktop, and "iPhone only for now" with the waitlist on Android.
- [ ] Large type, large buttons, one action on screen at a time.
- [ ] Events: opened, claimed, install tapped.

Done when a first-time tester gets from the link to TestFlight's Accept screen alone, and the claimed account exists.

### Phase 2: First open in the app

This phase makes the app recognise the person and play audio before asking for anything.

- [ ] Offer Sign in with Apple the moment the app opens, with an emailed code as the alternative. Remove any password step.
- [ ] Look up the claimed invite for the signed-in account and connect the inviter as a friend.
- [ ] Welcome screen with the inviter, then the first brief plays: the inviter's latest listen, or the day's top story.
- [ ] Topic picker, "When do you have a free ear?" and the alerts prompt after the first listen.
- [ ] Invite code screen for accounts with no claimed invite, with the waitlist as the other choice.
- [ ] Events: first open, first listen started, first listen completed.

Done when a claimed tester hears audio after one confirmation, with nothing typed.

### Phase 3: Recovery and launch

This phase catches the people who still stall and moves the same flow to the App Store.

- [ ] One reminder email, a day after claiming, to anyone who has not opened the app.
- [ ] Furthest step per invite, shown in the waitlist admin.
- [ ] Launch switch: flip the config value to the App Store button.
- [ ] Five over-the-shoulder sessions with people aged 45 to 65, compared with the baseline.

Done when the switch moves every invite link to the App Store with no other change.

## Measurement

The headline measure is the share of opened invites that reach a first listen, with the median time between the two. Targets are set once phase 0 gives a baseline.

| Event | Fires when | Logged by |
| --- | --- | --- |
| `invite_opened` | The page loads, with device and browser type | Web |
| `invite_claimed` | The account exists with the invite attached | Backend |
| `install_tapped` | The install button is tapped (step 2 during the beta) | Web |
| `app_first_open` | The claimed account signs in inside FAM | App |
| `first_listen_started` | The first brief begins | App |
| `first_listen_completed` | The first brief plays to the end | App |

FAM cannot log inside TestFlight, between `install_tapped` and `app_first_open`. App Store Connect's public-link counts of views and installs cover that gap ([Apple](https://developer.apple.com/testflight/)).

## Risks and checks

Six things could undo the flow, and each has a check in the plan.

| Risk | Check |
| --- | --- |
| Sign in with Apple on the web misbehaves outside Safari. Developers report embedded browsers falling back to a typed Apple login form ([Apple developer forums](https://developer.apple.com/forums/thread/740376)). | The page sends in-app browsers to Safari before the claim button appears. Phase 1 tests the claim in Safari, Instagram and Gmail on a real phone. |
| The page and the app see two different people. | Apple gives one user ID per developer team across apps and websites. The web sign-in and the app stay in the same team, verified with a test account before anything is built on it. |
| The TestFlight public link is forwarded to people with no invite. | The app gates on a claimed invite or a code, and the public link carries a tester cap. |
| A TestFlight build stops working 90 days after upload ([Apple](https://testflight.apple.com/)). | A fresh build goes up before the 90-day mark while the beta runs. |
| Beta-only work is thrown away at launch. | Three items are beta only: the TestFlight text, the two-step panel and the tester cap. Everything else carries over. |
| The ready-made first brief misses the person's interests. | The topic picker follows straight after, and first-listen completion is tracked. |

## Moving this into Claude Code

This file is a living spec for the FAM repo, and Claude Code's first job is the phase 0 audit, with no code changes.

1. Commit this file to the repo as `beta-invite-onboarding-spec.md`, for example beside `myfam-go-deeper-spec.md`.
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

- [ ] Is the beta iPhone-only, and does it go out by TestFlight public link or by emailed invites?
- [ ] What does a tester receive today, and from whom? A copy of the message helps.
- [ ] How do people sign up today, and does the app know who invited them?
- [ ] How close is the App Store launch? Under two weeks means skipping the beta-only items.
- [ ] Sign-off on two changes to the onboarding direction: first listen before the topic picker, and alerts after the first listen.
- [ ] Is there a FAM website and codebase where the invite page can live, such as the waitlist page?
- [ ] Can a brief be played publicly on a web page, and can a new tester be shown the inviter's latest listen?

## Sources

- [Testing Apps with TestFlight](https://testflight.apple.com/), Apple: tester steps, what the invitation shows, the orange dot, the 90-day build limit.
- [Beta testing made simple with TestFlight](https://developer.apple.com/testflight/), Apple: public links, tester limits, public-link metrics.
- [Sign In with Apple; same account on multiple apps?](https://developer.apple.com/forums/thread/762023), Apple developer forums: one user ID across a team's apps and websites.
- [iOS 17.1 breaks Sign-In with Apple (JavaScript) within WKWebView](https://developer.apple.com/forums/thread/740376), Apple developer forums: embedded-browser behaviour.
- [Deferred Deeplink for Onboarding](https://www.airbridge.io/en/blog/deferred-deeplink-for-onboarding), Airbridge: why link context is lost at install and how it is restored.
