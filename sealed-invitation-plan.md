# FAM invite: The Sealed Invitation

Implementation plan for Claude Code

**Version:** 1.6, 2026-12-31
**Owner:** Brady
**Status:** Phases 1 to 4 merged. Phase 5: everything that can be checked without a phone has passed (section 12.12). Waiting for Brady: the phone checks in 12.12, and two weeks of real use after the envelope is live before the numbers are compared.

---

## 0. How to use this file

You are Claude Code working in the FAM repository. This plan was written without access to that repository, so everything it says about the existing code is an assumption until you check it.

Rules for working from this plan:

1. **Start with Phase 0 and stop when it is done.** Phase 0 is read-only. Report what you found and wait for Brady before changing anything.
2. **Stop at the end of every phase** and show Brady what the phase's "Show Brady" line asks for. Do not roll two phases together.
3. **Every decision here has a "Why".** If a decision looks wrong once you see the code, say so and propose the change. Do not quietly do something different.
4. **Do not redesign.** The object, the order of events, the timings and the wording in sections 4 to 6 are decided. Colors and fonts are the exception: the values in this file are placeholders and must be replaced with FAM's real brand values from the codebase.
5. **The FAM logo is used exactly as supplied.** Find the existing logo asset in the repository. Never redraw it, recolor it, or substitute lettering for it. If you cannot find it, stop and ask.
6. **Keep this file current.** Append your Phase 0 findings to section 12, mark decisions in section 11 as they are made, and add a line to the change log for every edit.

---

## 1. Decision record

**Chosen:** The Sealed Invitation. An envelope addressed by hand to the friend, closed with a wax seal that carries the FAM logo. On the landing page the seal breaks, the flap opens, and a card slides out reading "{FirstName}, your spot is saved." The page then forwards itself to the App Store or the waitlist.

**Change from the walkthrough video:** the video's seal shows a letter "F". The real seal shows the FAM logo.

**How we got here.** Brady recorded another app's invite flow as a reference (section 3). Ten concepts were storyboarded as videos across two rounds. Brady preferred the "personal object with your name on it" family and picked the envelope from it. The other nine are listed in Appendix B for context only. Do not build them.

**Why this one.** An envelope with your name on it is understood by everyone at any age, which matters because FAM's marketing leans toward people 45 to 65. The reveal has a beginning, a middle and an end. The seal is a natural, prominent home for the logo.

**Known trade-offs, accepted.**

- It has more steps than the other objects, so the timing in section 6 is tight on purpose. Do not add steps.
- It does not say "audio". The card copy and the store screenshot carry that.

---

## 2. Goal and how we will know it worked

When someone shares FAM, the person receiving it should feel personally invited and arrive at the App Store or the waitlist signup without having to decide anything.

Measures (all need the events in section 7.8):

- Of people who open an invite link, the share who are forwarded and then join. Compared against today's plain link, measured in Phase 1 before any animation ships.
- Invites sent per active sender per week.
- Share of senders who send a second invite within 7 days of their first friend joining.

---

## 3. What the reference does

Source: Brady's screen recording of the Frenzy invite flow, 27 December 2026.

| Moment | What happens |
|---|---|
| In Messages | A tall preview card shows the recipient's own name and photo, a drawn "accept" button, and the title "{Sender} got you in". |
| 0.0 to 0.6 s after tapping | A ring bursts. A ticket with the recipient's name floats in. "{Sender} invited you" fades in. |
| 0.7 to 2.4 s | A button that already reads "Opening in App Store…" fills left to right. |
| 2.4 to 3.0 s | The page dims and the App Store opens. The visitor never tapped. No system prompt appeared in the recording. |
| On returning to the page | The button has become a plain "open in app store" button. |
| App Store | The first screenshot shows the same ticket. |

The five things it gets right are the requirements for our build:

1. **Personal before the tap.** The recipient's name is in the message preview.
2. **One object on every surface.** Preview, landing page and store screenshot show the same thing.
3. **No decisions.** The page forwards itself and shows that it is doing so.
4. **Fast.** About three seconds from tap to store.
5. **A fallback.** A plain button if the forward does not happen or the visitor comes back.

Do not reuse the reference's ticket, colors or wording.

---

## 4. The experience, surface by surface

Example used throughout: Brady invites TJ.

### 4.1 Sender, inside FAM

1. Brady taps the invite button.
2. A sheet asks who it is for. He types a first name. Picking from contacts is an optional shortcut (decision 11.2).
3. The sealing animation plays (section 6.2, about 1.1 s): a card with "TJ," drops into an open envelope, the flap closes, the seal stamps down with the FAM logo, the envelope flies up and away.
4. The phone's own share sheet opens with the invite link and nothing else.

**Why first name only.** It is all the preview needs, and asking for contacts access at the moment someone is doing a friend a favor is a common place to lose them.

**Why link only, no pre-written text.** Messaging apps show the large preview card when a link stands alone. Text in the same message can be split away from the preview [C5].

**Why the animation plays before the share sheet.** It is the sender's reward and it covers the short wait while the invite and its preview image are created.

### 4.2 Message preview

- **Image:** the sealed envelope, front on, "for TJ" in handwriting, the wax seal with the FAM logo, and a drawn pill button reading "Open".
- **Title:** "Brady sent you an invitation"
- **Site name:** "FAM"

**Why a drawn button is acceptable.** The reference does it and it tells an unfamiliar audience that the card can be tapped. The whole card is tappable anyway.

**Not allowed in the image:** fake notification badges, countdowns, "expires in" lines, or anything else that is not true. **Why:** FAM's audience includes people who are wary of apps. An invite that exaggerates costs more trust than it earns.

### 4.3 Landing page

Full timeline in section 6.1. In order: the envelope arrives, the seal is pressed and bursts, the flap opens, the card slides up and comes forward while the envelope falls away, "Brady sent this to you" appears, the button appears already filling, and when it is full the page forwards.

The card reads:

> FAM · EARLY ACCESS
> **TJ,**
> **your spot is saved.**
> Saved for you by Brady

### 4.4 Destination

- **Live mode:** the App Store page for FAM, preferably a custom product page whose first screenshot is the open envelope and card (section 7.9).
- **Waitlist mode:** FAM's waitlist signup, with the invite already attached so TJ does not type a code.

### 4.5 Sender payoff

When TJ joins, Brady gets a push notification: "TJ opened your invitation and joined FAM." The next time Brady opens FAM, a small version of the envelope opens next to TJ's name in Your FAM.

**Why:** the sender's reward is what produces the second invite. The reference recording does not show one. Ours has it.

### 4.6 All wording in one place

Use these strings exactly. `{First}` is the friend's first name, `{Sender}` is the sender's first name.

| Where | Live mode | Waitlist mode |
|---|---|---|
| Invite button in app | Invite a friend | Invite a friend |
| Sheet title | Who's it for? | Who's it for? |
| Envelope address | for {First} | for {First} |
| Preview title | {Sender} sent you an invitation | {Sender} sent you an invitation |
| Preview button (drawn) | Open | Open |
| Card, small line | FAM · EARLY ACCESS | FAM · EARLY ACCESS |
| Card, name line | {First}, | {First}, |
| Card, main line | your spot is saved. | your spot is saved. |
| Card, foot line | Saved for you by {Sender} | Saved for you by {Sender} |
| Under the card | {Sender} sent this to you | {Sender} sent this to you |
| Button while filling | Opening the App Store… | Saving your spot… |
| Button as fallback | Open in the App Store | Claim your spot |
| No-name fallback, card | Your spot is saved. | Your spot is saved. |
| Push to sender | {First} opened your invitation and joined FAM. | {First} opened your invitation and joined the list. |
| Store screenshot headline | OPEN YOURS | n/a |

---

## 5. The object

All measurements are relative to an envelope 280 units wide and 190 units tall. Scale the whole object together. Appendix A has working markup with these exact numbers.

### 5.1 Layers, back to front

| # | Layer | Notes |
|---|---|---|
| 1 | Envelope back | Rounded rectangle, the darkest paper tone. |
| 2 | Flap, once open | Same triangle as layer 6. It drops to this position at the halfway point of opening, so the card passes in front of it. |
| 3 | Card, while inside | 244 by 166, inset 18 from the left and 12 from the top. |
| 4 | Envelope front | Three triangles (left, right, bottom) in slightly different paper tones so the folds read. The bottom triangle carries the address. |
| 6 | Flap, while closed | Triangle from the two top corners to a point 60% of the way down the center. Hinged on the top edge. |
| 7 | Wax seal | Circle 54 across, centered on the tip of the flap. |
| 8 | Card, once out | The same card, raised above everything when it comes forward. |

### 5.2 The wax seal and the FAM logo

- The seal is a wax-colored circle with a soft highlight at the upper left and a slightly darker ring inside the edge.
- **The FAM logo sits in the center of the seal, at about 64% of the seal's width, using the exact logo file from the repository.**
- Do not recolor, outline, emboss, crop or redraw the logo. Do not replace it with a letter.
- If the logo is hard to read at this size in the message preview, make the seal larger (up to 72 across) before considering anything else.
- If the logo's own colors clash with the wax color, change the wax color, not the logo. Bring it to Brady (decision 11.4).
- Preload the logo so the seal never appears empty for a frame.

**Why so strict:** Brady has asked that the logo always be the exact supplied file.

### 5.3 Handwriting

- "for {First}" on the envelope is set in a handwriting font. Appendix A names Caveat, which has an open license, as a stand-in. Use FAM's own if one exists.
- Dark brown ink on the paper, never pure black.
- In the app and in the preview image it is fully written. On the landing page it is already written when the envelope arrives.

### 5.4 Colors and type

Appendix A uses placeholder values (cream paper, orange-red wax, near-black background with a warm glow). Replace them with FAM brand tokens. Keep three relationships whatever the palette:

- The paper is the lightest thing on the page.
- The wax is the most saturated thing on the page.
- The background is dark, with a soft warm glow behind the envelope.

### 5.5 Long names and missing names

- Default to the first name as typed, trimmed, up to 20 characters.
- The card's name line shrinks to fit, from 44 down to 24 units. Below that, use the no-name card: "Your spot is saved."
- The envelope address shrinks the same way and falls back to "for you".
- Strip links and anything that is not a letter, space, hyphen or apostrophe. Run the basic profanity check the codebase already uses, if any. **Why:** the name appears on a public page and in a public image that carries FAM's logo.

---

## 6. Motion

### 6.1 Landing page timeline

Times are milliseconds from first paint. These are the real target timings. The walkthrough video was slowed down and should not be used for timing.

| Start | Length | What | From → to | Easing |
|---|---|---|---|---|
| 0 | 450 | Envelope arrives | 440 below, rotated 30°, half size, transparent → in place, rotated −3°, full size | Ease out with a slight overshoot |
| 500 | 150 | Seal is pressed | Scale 1 → 0.85 | Ease in |
| 650 | 250 | Seal bursts | Scale 0.85 → 1.75, opaque → gone | Ease out |
| 650 | 850 | Ring | Scale 0.3 → 2.6, opaque → gone | Ease out |
| 800 | 850 | Second ring | Scale 0.3 → 2.6, opaque → gone | Ease out |
| 700 | 850 | Twelve dots | From the seal outward 150 to 230 units, 30° apart, opaque → gone | Ease out |
| 750 | 400 | Flap opens | Rotates 0° → 180° about its top edge. Moves behind the card at the halfway point. | Ease in and out |
| 1100 | 450 | Card slides up | Up 142 units | Fast start, soft stop |
| 1550 | 450 | Card comes forward | Up 142 → up 18, scale 1 → 1.2, raised above all layers | Ease in and out |
| 1500 | 500 | Envelope falls away | Down 46 units, opaque → gone | Ease in and out |
| 1700 | 300 | "{Sender} sent this to you" | Up 12 units, transparent → opaque | Ease out |
| 1900 | 200 | Button appears | Up 12 units, transparent → opaque | Ease out |
| 2100 | 1200 | Button fills | Left to right, 0 → 100% | Ease in and out |
| 3300 | | **Forward** | Go to the destination | |

After 2000 the card may float very slowly (4 units up and down over 4 seconds). Nothing else moves once the button starts filling.

**Why 3.3 seconds.** The reference forwards at about 2.4. The envelope needs a little longer for the reveal to read. Past about 3.5 it starts to feel like waiting.

### 6.2 Sender-side timeline (in the app)

The reverse of the landing page, about 1.1 seconds.

| Start | Length | What |
|---|---|---|
| 0 | 250 | Open envelope rises into view with the card standing out of it, the friend's name on the card |
| 250 | 250 | Card slides down into the envelope |
| 450 | 200 | Flap closes |
| 650 | 150 | Seal stamps on: scale 2.4 → 1 with the FAM logo. Light haptic tap on phones that support it. |
| 700 | 400 | Envelope flies up and off the top of the screen, shrinking slightly |
| 1100 | | Share sheet opens |

Start creating the invite and its preview image the moment the name is confirmed, in parallel with this animation.

### 6.3 Reduced motion

For people who have "reduce motion" switched on: skip the envelope entirely. Show the card in its final position with a 300 ms fade, then the line and the button. The button still fills and still forwards. Same rule in the app: fade from the name sheet to a sealed envelope, then open the share sheet.

### 6.4 Coming back to the page

If the visitor returns (back button or switching apps), do not replay. Show the final card, the line, and the plain fallback button.

### 6.5 Rules

- Animate only position, scale, rotation and opacity. **Why:** these stay smooth on older phones.
- No animation library on the landing page unless Phase 0 finds one already loaded there. **Why:** the page must start moving within about 300 ms on mobile data.
- The envelope must be visible in the first painted frame. Do not wait for fonts or images other than the logo.
- Sound: none. **Why:** browsers block sound without a tap and many people open messages in public.

---

## 7. Engineering

### 7.1 Invite record

One per invite: an unguessable token, the sender, the friend's cleaned first name, the mode (live or waitlist), a status (created, opened, forwarded, joined), and timestamps for each status.

Limit how many invites one person can create per hour. **Why:** each one generates an image and a public page.

### 7.2 Invite link

`https://{domain}/i/{token}`. Nothing else in the address: no names, no user IDs. Mark these pages as not to be indexed by search engines. **Why:** the link sits in message threads and can be forwarded.

### 7.3 Preview image and tags

- One image per invite, generated when the invite is created, stored at a stable public address. **Why:** short-lived signed image addresses have been reported not to display in Messages [C3], and the sender's phone fetches the preview at the moment the link is pasted [C4].
- Set the title, image, image width and height, and site name tags. Messages has been reported to show the title, image and site name and to ignore the description [C2].
- Serve the same tags to every visitor, phone or computer [C1].
- Keep the image file under 300 KB. WhatsApp's own documentation says under 600 KB, at least 300 wide, and no wider than 4 to 1 [C4]; site owners commonly report previews failing above roughly 300 KB.
- Still image only. Animated images are reported not to work in Messages previews [C5].
- Apple's guidance suggests avoiding text in preview images [C1]. We include the friend's name anyway because it is the whole point. Keep the text to the name and the one-word button, and keep it large.
- **Shape of the image is not settled.** Reports on which sizes Messages shows large have changed between iOS versions. In Phase 1, test a square image (1200 by 1200) and a tall one (1200 by 1500) on real phones and keep whichever shows largest in Messages without being cropped in WhatsApp.

### 7.4 Landing page

- One page that reads the invite by token and renders the names into the markup on the server. **Why:** the first painted frame must already be personal.
- Start from Appendix A.
- Unknown, used or expired token: show the no-name version. Never an error page.
- Opened on a computer: show the final card and a QR code to continue on a phone. No forward.
- Works with scripts switched off: the button is a real link from the start.
- Decorative pieces (rings, dots, envelope parts) are hidden from screen readers. The card is announced as "Invitation for {First} from {Sender}. Your spot is saved."
- Button at least 44 points tall. Body text at least 16.

### 7.5 Forwarding

- When the fill finishes, send the browser to the destination once.
- The button is a normal link to the same destination the whole time.
- If the visitor is still on the page 1.2 seconds later, switch to the fallback button.
- **This must be tested on real iPhones.** In the reference recording (December 2026) the App Store opened with no prompt. Older write-ups describe Safari showing a confirmation prompt when a page sends someone to the App Store without a tap [C7][C8]. Whatever the current behavior is, the fallback button covers it.
- If the page is not visible when the fill finishes, do not forward. Show the fallback.

### 7.6 Knowing who invited whom after install

The App Store does not pass the invite through to the app. Pick one in Phase 0 based on how sign-up works today:

1. **Match at sign-up.** Only possible if the sender picked a contact. Store a one-way scrambled form of the phone number or email with the invite and match it when the new person signs up. Nothing for the new person to do.
2. **Invite code.** Show a short code on the card and ask for it once during onboarding. Simple and reliable. One extra step.
3. **A deferred deep link service.** Most seamless. Adds a paid dependency.

Recommended starting point: option 2 if senders type a first name, option 1 if they pick a contact. FAM already has a separate onboarding path for people arriving from an invite. Attach to that.

In waitlist mode none of this is needed: the signup form is on FAM's own site and receives the token directly.

### 7.7 Sender payoff

When an invite's status becomes "joined": send the push in 4.6, and flag the invite so the app plays the small envelope-opening animation next to the friend's name the next time the sender opens Your FAM. Play it once.

### 7.8 Events

Record each with the invite token and the mode: invite created, share sheet opened, share completed, landing page opened, animation finished, forwarded, fallback button tapped, joined.

The message apps do not report when a preview is seen, so "landing page opened" is the first signal from the recipient.

### 7.9 App Store page

Apple lets an app have up to 70 custom product pages, each with its own screenshots and its own address, and each must be approved before it is visible [C6]. Create one for invites whose first screenshot is the open envelope and card with the headline "OPEN YOURS", and forward live-mode invites to that page's address. **Why:** people arriving from an invite see the same object a third time, while people arriving from ads or search still see the general screenshots.

This is done in App Store Connect by a person, not in code. Claude Code's part is to export the screenshot artwork at the required sizes and make the destination address configurable.

---

## 8. Phases

### Phase 0: Find out what exists (read-only)

Answer and write into section 12:

1. Where sharing and inviting happen in the app today and exactly what is sent.
2. What the waitlist does today: signup, place in line, any referral logic, whether Your FAM exists for waitlisted people.
3. What the app is built with, what serves the website, and where a landing page and an image-making endpoint would live.
4. How people sign up (phone, email, Apple, Google). This decides 7.6.
5. What link preview tags the site has today.
6. Whether push notifications are set up.
7. Any animation approach already used in the app and on the site.
8. Where the FAM logo file lives, in which formats, and where the brand colors and fonts are defined.
9. Whether the invite-specific onboarding path exists in code and how it is entered.

**Show Brady:** the findings, anything in this plan that turned out to be wrong, and a proposed file-by-file change list for Phase 1.
**Then stop.**

### Phase 1: Plumbing with a still page

Build 7.1 to 7.5 and 7.8 with no animation: the landing page shows the final card, the line and the forwarding button.

Done when:

- Creating an invite for "TJ" returns a link within one second.
- Pasting that link into Messages on a real iPhone shows a preview with TJ's name and the FAM-logo seal.
- Opening it shows the card with both names and forwards to the destination.
- Coming back to the page shows the fallback button.
- A bad token shows the no-name version.
- Every event in 7.8 is recorded.

**Show Brady:** a screen recording from a real phone of the preview arriving and the page forwarding, plus the two preview image shapes side by side.
**Then stop.** This phase alone delivers the personal preview and the self-forwarding page, and starts the baseline numbers.

### Phase 2: The landing animation

Port Appendix A onto the Phase 1 page. Replace placeholder colors and fonts with brand values. Put the real logo in the seal.

Done when:

- Each row of the table in 6.1 starts within 50 ms of its listed time on a mid-range phone.
- It stays smooth on the oldest iPhone and the mid-range Android phone in the test list (section 9).
- Reduced motion (6.3), return visits (6.4) and long names (5.5) behave as written.
- The seal shows the exact logo file and is never empty on first paint.

**Show Brady:** a screen recording at real speed on a real phone, and still frames at 0.7, 1.0, 1.5 and 2.5 seconds.
**Then stop.**

### Phase 3: The sender side

Build 4.1 and 6.2 in the app.

Done when the sealing animation plays in about 1.1 seconds, the share sheet opens with the link alone, and the invite and image are ready by the time the sheet appears.

**Show Brady:** a screen recording of sending an invite from the app.
**Then stop.**

### Phase 4: Payoff, store page, waitlist mode

Build 7.6, 7.7 and the waitlist destination. Export the screenshot artwork for 7.9.

**Show Brady:** a recording of the full loop on two phones: send, receive, join, sender is notified.
**Then stop.**

### Phase 5: Check and measure

Run the test list in section 9. Fix what fails. Then compare the numbers in section 2 against the Phase 1 baseline after two weeks of real use.

---

## 9. Test list

Real devices, not simulators, for anything involving message previews or the App Store.

| Check | Where |
|---|---|
| Preview shows name, seal with logo, title | Messages on iPhone; WhatsApp on iPhone and Android; Google Messages on Android |
| Preview image not cropped badly | Same three |
| Landing animation at real speed | Current iPhone, an iPhone at least four years old, a mid-range Android phone |
| Forward to the App Store with no tap | Safari on iPhone, opened from Messages and from WhatsApp |
| Forward inside in-app browsers | Opened from Instagram and Facebook, which use their own browser |
| Fallback button after returning | All of the above |
| Reduced motion | iPhone and Android with the setting on |
| Long name, one-letter name, name with accent, name with apostrophe | Landing page and preview image |
| Bad, used and expired tokens | Landing page |
| Opened on a computer | Chrome and Safari |
| Scripts switched off | Any browser |
| Slow connection (throttled to slow 3G) | Envelope visible in the first painted frame |
| Screen reader | VoiceOver reads the card sentence and the button |

---

## 10. Risks

| Risk | What we do about it |
|---|---|
| iPhone asks for confirmation before opening the App Store, or ignores the forward | The fallback button is always present. Test in Phase 1 before any animation work. |
| Messages shows a small preview, not a large one | Test two image shapes in Phase 1. |
| The animation feels long | 3.3 seconds is the ceiling. If testing says it drags, shorten the fill first, then the gap before the seal press. Never add steps. |
| The logo is unreadable at seal size in the preview | Enlarge the seal (5.2). |
| Someone makes an invite with an offensive name | Name cleaning and rate limit (5.5, 7.1). |
| In-app browsers block the forward | Fallback button. Recorded as its own event so we can see how often. |
| The store page does not match | Custom product page (7.9). Until it is approved, forward to the normal page. |

---

## 11. Decisions still needed from Brady

1. ~~Which concept.~~ **Decided: The Sealed Invitation, FAM logo on the seal.**
2. ~~Sender types a first name, picks from contacts, or both.~~ **Decided 2026-12-30: types a first name.** No contacts.
3. How the app learns who invited whom after install (7.6). Plan assumes: decide after Phase 0. _Phase 0: claiming on the page covers waitlist mode; a code for live mode. See 12.3._ **Decided 2026-12-30: that.**
4. **Decided 2026-12-30: the gold FAM wordmark on dark wine wax, seal at 72.** Wax color, if the logo's colors clash with orange-red wax. _Phase 0: they do. Also which of the two logos. See 12.5._
5. **Decided 2026-12-30: `familiarize.net`.** The real domain for invite links. _Phase 0: `familiarize.net`, which every FAM link already uses._
6. Whether "FAM · EARLY ACCESS" on the card stays after FAM is open to everyone, and what replaces it.
7. **Decided 2026-12-30: the sender hears in the app first; the push follows once the iPhone app has notifications.** Whether the push in 4.5 should name the friend (it uses the first name the sender typed). _Phase 0: no phone can receive a push yet. See 12.3._
8. **Decided 2026-12-30: yes, the same page.** _Added in Phase 0:_ in waitlist mode, claim on the same page instead of forwarding to another one. See 12.3.

---

## 12. Phase 0 findings

Written 2026-12-30 by Claude Code. Read-only: no product code was changed. "Checked" means it was read in the code or seen on production (`familiarize.net`) that day. The Appendix A tests ran in Chromium in a scratch folder, never on a phone.

### 12.1 What matters most

1. **An invite page is already live, and it does a different job.** `/invite/<code>` (`static/invite.html`, PROBLEMS.md §919, decided 12.16, two weeks before this plan) says "{Name} saved you a spot", plays a sample, and has the person claim a place **on the page**, before any install. That is how FAM knows who invited them. This plan forwards people away instead.
2. **Only waitlist mode can ship today.** On production the waitlist is on and there is no App Store address (`APP_STORE_URL` is unset; `APP_STORE.md` says the app has not been submitted for review). Live mode can be built, but not tested or used.
3. **No phone can receive the "TJ joined" push.** Production has no web push keys, and the iPhone app has no notifications at all.
4. **Every invite link today is the sender's, not the friend's.** One code per member, reused for everybody. The friend's name is new data.
5. **An invite in Messages has no picture today.** The page sends a title and description only.

### 12.2 The nine questions

**1. Where inviting happens and what is sent.**

| Where | What is sent |
|---|---|
| Friends page, "Invite new users" (web `inviteFriends`, iPhone `FriendsView`) | "Come listen with me on FAM — I'm @handle." and the link |
| "Invite" circle in the friends row (web and iPhone) | The same |
| Waitlist status screen, "Share your link" (`static/waitlist.html`, web app, iPhone `FrontDoor`) | "Come get early access to FAM with me." and the link |

The link is `https://familiarize.net/invite/<8-character code>` (`app._invite_link`). None of them asks who it is for. "Invite collaborators" (playlists) and "Invite someone to your FAM plan" (billing) are separate features and stay as they are.

**2. The waitlist.** Joining takes an email, plus a phone number if they want. The account is real, with status `waitlisted`. A friend's invite puts somebody **in line and never lets them in** (decided 12.16); only an admin or an ambassador code does. The inviter is stored once (`accounts.referred_by`), the two become friends at once, and the inviter moves up the line. "Your FAM" exists for waitlisted people on the status page. Viral Loops is told about joins.

**3. What it is built with.** One Python (FastAPI) server serves the API, the website and the web app, with plain HTML and JavaScript and no framework. The iPhone app is native SwiftUI, build 31, on TestFlight. The landing page belongs beside `static/invite.html`. The preview image belongs in `link_preview.py`, which already draws shared episodes' previews (1200 x 1200 JPEG, kept under 280 KB) with the wordmark and FAM's own fonts.

**4. Sign-up.** Waitlist: email. Otherwise email and password, with Apple and Google on the iPhone. Apple on the web is built for the invite page, but production has it off.

**5. Link preview tags.** Shared episodes and playlists have full ones, with images. The invite page has a title, description and address: no image, site name, or noindex.

**6. Push.** Web push is built, but production reports "no VAPID keys". The iPhone app has no push, and the server cannot send to one. FAM also limits what it pushes (rule `mix-listen-time`), so this would be a new kind.

**7. Animation.** No library anywhere, so the plan's "no library" holds. The web uses CSS plus a small `Motion` helper with named timings; the iPhone uses SwiftUI. Reduced motion is respected in both. The iPhone app already uses the light haptic tap (`Door.swift`).

**8. Logo, colours, fonts.** There are two logos, not one:
- **App icon:** `static/icon.svg` (also 192, 512 and 1024 px PNGs), gold double chevron on a dark tile.
- **Wordmark:** F, chevron, M. **It has no file.** It is drawn as inline SVG in each page, as `FAMLetters` on the iPhone and in `link_preview.py`.

Colours are at the top of `static/index.html`: ink `#18151F`, paper `#F4EFE4`, page `#1E1B27`, copper `#E0B563`, coral `#E2694F`. Fonts are Bricolage Grotesque (headings), Geist (body) and Geist Mono (labels). FAM has no handwriting font, so Caveat would be new.

**9. The invite onboarding path.** It exists. The iPhone app opens it from `/app?invite=<code>` or a typed code; after sign-up the welcome screen shows the inviter, already a friend, and one play button (`/api/entry/welcome`, §922).

### 12.3 Where the plan does not fit

| Plan | What is true | Proposal |
|---|---|---|
| 4.4, 7.5: always forward away | In waitlist mode the signup form **is** the invite page. Forwarding would load a second page to show the same form. | The button fills, then the card gives way to the email field on the same page. Live mode forwards to the App Store as written. |
| 7.6: pick a way to match after install | Claiming on the page already does it in waitlist mode. In live mode, forwarding straight to the store loses the inviter. | Keep claiming on the page. For live mode use option 2 (a code); the app already has an "I Have an Invite" box. |
| 7.6 option 1: store scrambled contacts | FAM promises that contacts are matched and never kept (rule `find-friends`). | Drop option 1. |
| 7.2: `/i/{token}` | `/invite/<code>` links are already out, and installed apps ask for them. | Add `/i/<token>` for named invites. Old links keep working and show the no-name card. |
| 4.6: "{Sender} sent you an invitation" | Somebody on the waitlist joined with an email alone and may have no name, and they can send invites. FAM also stores one full name, not a first name. | Use the first word of their name. With none: "You've been sent an invitation", "Your spot is saved.", and no "by" line. |
| 4.5, 7.7: push to the sender | See 12.1, item 3. | Show it in the app next time they open it. Add the push when the iPhone app has notifications. |
| 6.2: 1.1 s of animation before the share sheet | FAM's `motion` rule says motion never holds anything up. On the web, Safari refuses a share sheet opened too long after the tap. | Record this as an approved exception. On the web, end on a "Share" button if the sheet is refused. |
| 5.5: "profanity check the codebase uses" | FAM removes slurs only and leaves swearing in, by your rule (`slurs-only`). | Use the same filter. A swear word would then appear on an image with FAM's logo. |
| 5.5: letters only | Neither Caveat nor FAM's fonts can draw every alphabet. | If the font cannot draw the name, use "for you". |
| 7.4: body text at least 16 | The live invite page starts at 19, with 60-point buttons, for the 45 to 65 audience. | Keep 19 and 60. |
| 5.4: dark page | Web pages are light by default (rule `typefaces`). | Follow the plan; note the exception. |
| Section 2: baseline from Phase 1 | Opened, claimed and install-tapped are already recorded per visit and shown on `/admin/waitlist`. | Read today's numbers before Phase 1 ships. |

The live page also has things the plan does not mention, and all of them should stay: the sample episode, "Open in Safari" inside Instagram and similar apps, the QR code on computers, the place in line after claiming, and the let-in email's link back to the page.

### 12.4 Appendix A, run

- **Works:** the forward fired 3.3 s after opening.
- **Back button traps the visitor.** Served as FAM serves this page (never cached), pressing Back replayed the whole animation and forwarded again. The page must remember in the tab that it has played. This breaks 6.4 as written.
- **Tight on small phones.** At 375 x 553 (roughly an iPhone SE inside Safari) the button sits on the bottom edge, squeezed from 54 to 44, and the page cannot scroll. Larger phone text would push it off (rule `large-text`).
- **Two drawing faults:** the flap's corners poke past the envelope's rounded top, and "for TJ" touches the seal.
- **The fallback label is fixed** to "Open in the App Store"; waitlist mode needs "Claim your spot".

### 12.5 The logo on the wax (decision 11.4)

Both logos were tried at 64% of the seal, in orange-red and dark wine wax, at 54 and 72 across. The gold wordmark nearly disappears on orange-red and reads clearly on wine. The app icon reads on both, but looks like an app button stuck on the wax, and tells somebody new nothing.
**Proposal: the wordmark on dark wine wax, seal at 72.** The wine is a placeholder, not an existing FAM colour.

### 12.6 Proposed Phase 1 changes, file by file

| File | Change |
|---|---|
| `invites.py` | The named invite: token, sender, cleaned first name, mode, a time for each status, an hourly limit. New steps on each visit: animation finished, forwarded, fallback tapped. Account deletion removes the names. |
| `app.py` | Make an invite (open to waitlisted members too), `/i/<token>`, its image at a fixed address, the new events. Image, site name and noindex on both invite pages. A claim marks the invite joined. |
| `link_preview.py` | Draw the sealed envelope, square and tall. |
| `static/invite.html` | The still card, the line, the filling button, then the existing claim step. Plays once per tab. |
| `ios/FAM/FAM/Fonts/` | Caveat and its licence (the server reads its fonts from here). |
| `config.py`, `.env.example` | The hourly limit and a separate App Store address for invites (7.9). |
| `pages/privacy.html` | Say that a friend's first name is stored when a member types it. |
| `static/index.html`, `static/waitlist.html` | A plain "Who's it for?" box, so named invites can be made and tested before Phase 3. |
| `releases/`, `tests/`, `docs/claude/`, `CLAUDE.md`, `PROBLEMS.md` | Tests, the rule for named invites, the log. Nothing removed for installed apps. |

The iPhone app is untouched until Phase 3, which needs a new build uploaded.

### 12.7 Not checked

Anything on a real phone: how large Messages draws either image shape, whether iOS asks before opening the App Store, and Safari's share sheet timing. Phase 1's "Show Brady" recording needs your phone.

### 12.8 Phase 1, as built

| Done when | Result |
|---|---|
| A link for "TJ" within one second | Yes, tested. |
| Messages shows TJ's name and the seal | The picture and tags are served. **Needs a real iPhone.** |
| The page shows both names and forwards | Yes, in Chromium. **The App Store hand-over needs a real iPhone.** |
| Coming back shows the fallback button | Yes, and it never forwards twice in one tab. |
| A bad token shows the no-name version | Yes. |
| Every event in 7.8 is recorded | Yes, counted on `/admin/waitlist`. |

To compare the two shapes on a phone, send the same invite twice: once as it is (square) and once with `?shape=tall` on the end.

Differences from the plan, all small:

- A tap while the button is still filling moves on at once and counts as "forwarded".
- An invite somebody has joined by still shows its name to that person, and is nameless to anybody else.
- "Animation finished" is stamped when the button has filled, until Phase 2 gives it an animation.
- On the web, "Who's it for?" can be left blank in the app to share your own link with a group.
- An invite made while the waitlist runs forwards to the App Store once FAM is open. Its mode says when it was made.
- Browsers do not say when a share sheet opens, only how it ended, so "share sheet opened" is stamped as it closes.
- In live mode nothing yet tells FAM who invited whom after install. That is Phase 4 (7.6).

### 12.9 Phase 2, as built

| Done when | Result |
|---|---|
| Each row of 6.1 within 50 ms of its time | Yes in Chromium with the processor slowed 4 times: all within 15 ms, 60 frames a second, worst frame about 20 ms. Slowed 6 times, or on a slow connection, the start is 40 to 130 ms after the background paints, with every piece still in step. **A real phone has not been tried.** |
| Smooth on the oldest iPhone and the mid-range Android | **Needs the phones.** Safari has not been tried at all: only Chromium runs here. |
| Reduced motion, return visits, long names | Yes, checked in a browser. |
| The seal shows the exact logo, never empty | Yes: the wordmark's own drawing, inside the page. |

Differences from the plan, all small:

- **The card rises 164 units, not 142,** so its foot is clear of the envelope before it comes in front. At 142 its corners jumped through the paper.
- **The card straightens as it comes forward.** The envelope rests at 3 degrees; words are read level, and it is the same card people see when they come back.
- **The flap has two sides** instead of changing colour and layer halfway, which kept older phones from animating it smoothly.
- **The address is a small picture** of the same handwriting as the message preview, so no font is waited for.
- **The seal is 72 units** (decision 4), not the 54 of table 5.1.
- **No floating card** after it lands. The plan allows it; nothing people are reading should move.
- **A computer shows the finished card**, as 7.4 says; it does not play the opening.
- **Larger phone text** makes the card taller than its envelope, so it is packed smaller and grows as it comes out.
- "Animation finished" is now stamped when the card has landed and the button starts to fill.

### 12.10 Phase 3, as built

| Done when | Result |
|---|---|
| The sealing plays in about 1.1 seconds | Yes, by its own times: sealed at 0.8 s, gone at 1.1 s. |
| The share sheet opens with the link alone | Yes, filmed on a simulator. |
| The invite and image are ready by then | Yes. Both are made while the envelope is closing; on a slow connection the sealed envelope waits for them. |

Differences from the plan, all small:

- **The name can be left blank.** Then it shares the member's own link, as before, with no envelope.
- **The Friends page's button still reads "Invite new users +"**, its settled wording; the sheet's own button reads "Invite a friend".
- **A Cancel button** appears if the link is slow to come.
- **Every place that invites one friend uses it:** the Friends page, the friends row, and the waitlist page's Your FAM.

Not tried: a real phone, the light tap when the seal lands, and Messages.

### 12.11 Phase 4, as built

| What the phase asks for | Result |
|---|---|
| 7.6, live mode | A six-letter code on the card, typed at the app's "I Have an Invite". A pasted link works there too. |
| 7.6, waitlist mode | They claim on the invite page itself, so there is nothing to type. |
| 7.7, the sender hears | In the app and on the waitlist page: "TJ opened your invitation and joined the list." (or "FAM"), and the small envelope opens beside TJ in Your FAM, once. |
| 7.9, artwork | `tools/invite_store_art.py` makes it at Apple's two iPhone sizes. The address is the setting `APP_STORE_INVITE_URL`. |

Differences from the plan:

- **No push notification yet.** Decision 7: no iPhone build can receive one.
- **The envelope waits until it is on the screen**, because Your FAM is below the fold on the waitlist page. The sentence is also said at the top.
- **The landing page's opening now starts with the first frame anybody sees.** The film showed Safari, still starting up, blank for seconds while the envelope opened unseen (Phase 2's page, fixed here).
- **The words say "joined the list" while the waitlist runs**, because "joined FAM" would not be true yet.

For Brady, in App Store Connect: make the custom product page, with this artwork first and real screenshots of the app after it (Apple asks that screenshots show the app in use), then put its address in `APP_STORE_INVITE_URL`.

### 12.12 Phase 5, so far

Run without a phone:

| Section 9 | Result |
|---|---|
| Long, one-letter, accented, apostrophe names | Pass, page and picture. Chinese and Arabic names are on the card; the envelope says "for you", because the handwriting has no such letters. |
| Bad and used tokens | Pass: the no-name card. Invites do not expire. |
| Opened on a computer | Pass in Chrome's engine. Safari's engine is run on GitHub. |
| Scripts switched off | Pass. |
| Slow 3G | The background paints first and the envelope follows about 0.07 seconds later, not in the very first frame. The finished card never flashes before it. |
| Screen reader | The card's sentence and the button are what a screen reader is given. **VoiceOver itself needs a phone.** |
| Reduced motion | Pass, emulated. |
| In-app browsers | With Instagram's identity the page moves on once, then shows the button. **Whether Instagram lets the App Store open needs a phone.** |
| Preview | The live site serves the right tags and pictures of 53 and 58 KB. **How each app shows them needs phones.** |

For Brady, on real phones:

| Do this | It passes if |
|---|---|
| Send an invite to an iPhone in Messages, then the same link with `?shape=tall` on the end | Both show the name and the seal. Say which shows larger. |
| Send the same two in WhatsApp (iPhone and Android) and Google Messages (Android) | The name and the seal are not cut off |
| Tap one from Messages, and one from WhatsApp | The envelope opens smoothly in about 3 seconds and moves on by itself |
| Come back to the page | The plain button, and it does not move you on again |
| Open one inside Instagram and one inside Facebook | It moves on, or the button works |
| Try an iPhone four or more years old, and a mid-range Android | Still smooth |
| Turn on Reduce Motion and open one | The card, with no envelope |
| Turn on VoiceOver and open one | It reads "Invitation for ... Your spot is saved.", then the button |
| Once build 32 is out, send one from the app | A light tap as the seal lands, then the share sheet |

The App Store lines wait until FAM is open: while the waitlist runs, the page moves on to "Claim your spot".

The numbers of section 2 are on `/admin/waitlist`, under Invitations, with the date from which they can be compared. The card standing still (Phase 1) has been live since 2026-12-31, so if the envelope follows it within days, the comparison is mostly against the page before Phase 1.

---

## 13. Change log

- 2026-12-30, v0.1: first draft with five options.
- 2026-12-30, v0.2: narrowed to the "personal object" family, five more options.
- 2026-12-30, v1.0: The Sealed Invitation chosen, FAM logo on the seal. Rewritten as a build plan with real-speed timings, tested reference markup, platform facts with sources, phases with stop points.
- 2026-12-30, v1.1: Phase 0 findings written into section 12 by Claude Code, notes added to decisions 3, 4, 5 and 7, decision 8 added. Nothing decided was changed.
- 2026-12-31, v1.2: Phase 1 built. Decisions 2, 4, 5, 7 and 8 recorded as Brady approved them on 12-30. Section 12.8 added.
- 2026-12-31, v1.3: Phase 2 built. Section 12.9 added.
- 2026-12-31, v1.4: Phase 3 built. Section 12.10 added.
- 2026-12-31, v1.5: Phase 4 built. Section 12.11 added, decision 3 recorded.
- 2026-12-31, v1.6: Phase 5 begun. Section 12.12 added.

---

## Appendix A. Reference markup for the landing page

This is a working single-file version of section 6.1 at real speed. It was run in Chrome and checked frame by frame at 250, 620, 800, 1000, 1350, 1750, 2600 and 3400 ms, and with reduced motion on. It has not been run on a phone or in Safari.

Treat it as the specification for structure, layering and timing. It is not production code:

- Colors and fonts are placeholders.
- `REPLACE_WITH_FAM_LOGO_PATH` must point to the real logo file.
- The three `data-` values on `<main>` are filled in by the server per invite.
- With `data-dest` empty the page does not forward, which is useful while developing.

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Brady sent you an invitation</title>
<!-- REFERENCE ONLY. Real build: server fills the three data-* values below per invite,
     swaps placeholder colors for FAM brand tokens, and points .seal img at the real FAM logo file. -->
<style>
  :root{
    --bg:#0F1117; --glow:#4a2320; --paper:#F8F0DF; --paper-2:#EEE1C4; --paper-3:#E9DBBC; --paper-4:#F5EBD5;
    --back:#D8C6A2; --ink:#1c1410; --wax-1:#FF8259; --wax-2:#C9351A; --accent:#FF7448; --text:#F5F1E8;
    /* timeline, milliseconds from first paint */
    --t-in:0ms;        --d-in:450ms;
    --t-press:500ms;   --d-press:150ms;
    --t-pop:650ms;     --d-pop:250ms;
    --t-burst:650ms;   --d-burst:850ms;
    --t-flap:750ms;    --d-flap:400ms;
    --t-card:1100ms;   --d-card:900ms;   /* rise 450ms, then come forward 450ms */
    --t-drop:1500ms;   --d-drop:500ms;
    --t-line:1700ms;   --d-line:300ms;
    --t-cta:1900ms;    --d-cta:200ms;
    --t-fill:2100ms;   --d-fill:1200ms;  /* forward fires at t-fill + d-fill = 3300ms */
  }
  *{box-sizing:border-box;margin:0}
  html,body{height:100%}
  body{background:radial-gradient(520px 430px at 50% 35%,var(--glow) 0%,#1a1218 56%,var(--bg) 100%) var(--bg);
       color:var(--text);font-family:system-ui,-apple-system,"Segoe UI",sans-serif;overflow:hidden}
  main{position:relative;height:100%;max-width:430px;margin:0 auto;display:flex;flex-direction:column;align-items:center}
  .stage{position:relative;width:280px;height:190px;margin-top:max(190px,26vh);perspective:900px}

  /* ---- envelope ---- */
  .env{position:absolute;inset:0;filter:drop-shadow(0 16px 36px rgba(255,170,110,.45));
       animation:env-in var(--d-in) cubic-bezier(.2,1.25,.35,1) var(--t-in) both}
  .back,.front,.flap{position:absolute;inset:0}
  .back{border-radius:8px;background:var(--back);z-index:1;animation:drop var(--d-drop) ease-in-out var(--t-drop) both}
  .flap{clip-path:polygon(0 0,100% 0,50% 60%);transform-origin:50% 0;background:var(--paper);z-index:6;
        animation:flap var(--d-flap) ease-in-out var(--t-flap) both, fade var(--d-drop) ease-in-out var(--t-drop) both}
  .front{z-index:4;border-radius:8px;overflow:hidden;animation:drop var(--d-drop) ease-in-out var(--t-drop) both}
  .front i{position:absolute;inset:0}
  .front .l{background:var(--paper-2);clip-path:polygon(0 0,50% 56%,0 100%)}
  .front .r{background:var(--paper-3);clip-path:polygon(100% 0,50% 56%,100% 100%)}
  .front .b{background:var(--paper-4);clip-path:polygon(0 100%,50% 50%,100% 100%)}
  .front .addr{position:absolute;left:0;right:0;top:136px;text-align:center;color:#3b2a20;
               font:600 26px/1 "Caveat","Segoe Script","Bradley Hand",cursive}

  /* ---- the card (becomes the hero) ---- */
  .card{position:absolute;left:18px;top:12px;width:244px;height:166px;border-radius:8px;z-index:3;color:var(--ink);
        background:linear-gradient(160deg,#FFFDF7,#FBF0DA);box-shadow:0 2px 10px rgba(0,0,0,.3);text-align:center;
        animation:card var(--d-card) linear var(--t-card) both}
  .card .k{margin-top:15px;font-size:9px;letter-spacing:.26em;font-weight:700;color:#C9451F}
  .card .n{margin-top:4px;font-size:44px;font-weight:900;line-height:1.1;white-space:nowrap}
  .card .t{margin-top:6px;font-size:19px;font-weight:700}
  .card .f{margin-top:12px;font-size:12px;color:rgba(30,20,15,.6)}

  /* ---- wax seal with the FAM logo ---- */
  .seal{position:absolute;left:113px;top:86px;width:54px;height:54px;border-radius:50%;z-index:7;
        background:radial-gradient(circle at 35% 30%,var(--wax-1),var(--wax-2));
        box-shadow:0 3px 8px rgba(80,10,0,.45),inset 0 0 0 4px rgba(120,20,5,.35);
        display:flex;align-items:center;justify-content:center;
        animation:seal-press var(--d-press) ease-in var(--t-press) both, seal-pop var(--d-pop) ease-out var(--t-pop) forwards}
  .seal img{width:64%;height:64%;object-fit:contain}   /* the exact FAM logo file, unaltered */

  /* ---- burst when the seal breaks ---- */
  .ring{position:absolute;left:40px;top:13px;width:200px;height:200px;border-radius:50%;border:2px solid rgba(255,225,200,.9);
        opacity:0;animation:ring var(--d-burst) ease-out var(--t-burst) both}
  .ring.two{border:1.5px solid rgba(255,116,72,.8);animation-delay:calc(var(--t-burst) + 150ms)}
  .dot{position:absolute;left:136px;top:109px;width:8px;height:8px;border-radius:50%;background:#FFD9B8;opacity:0;
       animation:dot var(--d-burst) ease-out calc(var(--t-burst) + 50ms) both}
  .dot:nth-child(3n){background:var(--accent)}

  /* ---- sender line and forwarding button ---- */
  .line{margin-top:118px;font-size:15px;animation:rise var(--d-line) ease-out var(--t-line) both}
  .line b{font-weight:700}
  .cta{position:relative;margin-top:26px;width:300px;height:54px;border-radius:27px;overflow:hidden;
       background:rgba(255,255,255,.16);display:flex;align-items:center;justify-content:center;
       color:#fff;font-weight:700;font-size:16px;text-decoration:none;
       animation:rise var(--d-cta) ease-out var(--t-cta) both}
  .cta .fill{position:absolute;left:0;top:0;bottom:0;width:100%;background:var(--text);transform-origin:0 50%;transform:scaleX(0);
             animation:fill var(--d-fill) ease-in-out var(--t-fill) forwards}
  .cta span{position:relative;mix-blend-mode:difference}
  .cta.manual .fill{animation:none;transform:scaleX(1)}

  @keyframes env-in{from{transform:translateY(440px) rotate(30deg) scale(.5);opacity:0}15%{opacity:1}to{transform:translateY(0) rotate(-3deg) scale(1);opacity:1}}
  @keyframes seal-press{to{transform:scale(.85)}}
  @keyframes seal-pop{from{transform:scale(.85);opacity:1}to{transform:scale(1.75);opacity:0}}
  @keyframes ring{from{transform:scale(.3);opacity:1}to{transform:scale(2.6);opacity:0}}
  @keyframes dot{from{transform:rotate(var(--a)) translateX(0);opacity:1}to{transform:rotate(var(--a)) translateX(var(--r));opacity:0}}
  @keyframes flap{0%{transform:perspective(700px) rotateX(0);z-index:6;background:var(--paper)}
                  50%{z-index:6;background:var(--paper)}51%{z-index:2;background:#E0D0B0}
                  100%{transform:perspective(700px) rotateX(180deg);z-index:2;background:#E0D0B0}}
  @keyframes card{0%{transform:translateY(0) scale(1);z-index:3;animation-timing-function:cubic-bezier(.2,.8,.2,1)}
                  50%{transform:translateY(-142px) scale(1);z-index:8;animation-timing-function:cubic-bezier(.65,0,.35,1)}
                  100%{transform:translateY(-18px) scale(1.2);z-index:8}}
  @keyframes drop{to{transform:translateY(46px);opacity:0}}
  @keyframes fade{to{opacity:0}}
  @keyframes rise{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}
  @keyframes fill{to{transform:scaleX(1)}}
  @keyframes appear{from{opacity:0}to{opacity:1}}

  /* People who switch on "reduce motion" get the finished state with a short fade. Same forward. */
  @media (prefers-reduced-motion:reduce){
    .env,.card{animation:appear 300ms ease-out both}
    .line,.cta{animation:rise 300ms ease-out both}
    .card{transform:translateY(-18px) scale(1.2);z-index:8}
    .back,.front,.flap,.seal,.ring,.dot{display:none}
    .cta .fill{animation:fill var(--d-fill) linear 400ms forwards}
  }
</style>
</head>
<body>
<!-- data-first-name: the friend's first name as the sender typed it
     data-sender: the sender's first name
     data-dest: App Store link (live mode) or waitlist signup link (waitlist mode). Empty = no automatic forward. -->
<main id="invite" data-first-name="TJ" data-sender="Brady" data-dest="">
  <div class="stage">
    <div class="ring"></div><div class="ring two"></div>
    <div id="dots"></div>
    <div class="env">
      <div class="back"></div>
      <div class="flap"></div>
      <div class="card">
        <div class="k">FAM · EARLY ACCESS</div>
        <div class="n"><span data-bind="first-name">TJ</span>,</div>
        <div class="t">your spot is saved.</div>
        <div class="f">Saved for you by <span data-bind="sender">Brady</span></div>
      </div>
      <div class="front"><i class="l"></i><i class="r"></i><i class="b"></i>
        <div class="addr">for <span data-bind="first-name">TJ</span></div></div>
      <div class="seal"><img src="REPLACE_WITH_FAM_LOGO_PATH" alt="FAM"></div>
    </div>
  </div>
  <p class="line"><b data-bind="sender">Brady</b> sent this to you</p>
  <a class="cta" id="cta" href="#"><i class="fill"></i><span id="cta-label">Opening the App Store…</span></a>
</main>
<script>
(function(){
  var root=document.getElementById('invite'),cta=document.getElementById('cta'),label=document.getElementById('cta-label');
  var dest=root.dataset.dest,forwarded=false;
  document.querySelectorAll('[data-bind="first-name"]').forEach(function(e){e.textContent=root.dataset.firstName});
  document.querySelectorAll('[data-bind="sender"]').forEach(function(e){e.textContent=root.dataset.sender});
  // particles: 12 dots, 30 degrees apart, three distances
  var dots=document.getElementById('dots');
  for(var i=0;i<12;i++){var d=document.createElement('i');d.className='dot';d.style.setProperty('--a',(i*30+17)+'deg');d.style.setProperty('--r',(150+(i%4)*26)+'px');dots.appendChild(d)}
  // long names: shrink the name to fit the card, never below 24px
  var n=document.querySelector('.card .n'),size=44;while(n.scrollWidth>220&&size>24){size-=2;n.style.fontSize=size+'px'}
  if(dest)cta.href=dest;                       // the button is a real link from the first frame
  function manual(){cta.classList.add('manual');label.textContent='Open in the App Store';}
  // forward once, when the fill finishes
  cta.querySelector('.fill').addEventListener('animationend',function(){
    if(forwarded||!dest||document.hidden)return manual();
    forwarded=true;window.location.href=dest;
    setTimeout(manual,1200);                   // if the visitor is still here, show the plain button
  });
  // coming back to the page (back button or app switch): plain button, no replay
  window.addEventListener('pageshow',function(e){if(e.persisted||forwarded)manual()});
  document.addEventListener('visibilitychange',function(){if(!document.hidden&&forwarded)manual()});
})();
</script>
</body>
</html>
```

---

## Appendix B. Concepts considered and not chosen

For context only. Do not build.

| # | Name | One line |
|---|---|---|
| 1 | The Pass | A pass with the friend's name spins in. Closest to the reference. |
| 2 | The Voice Invite | FAM voices a short invite the friend plays on the page. |
| 3 | Skip the Line | The friend's waitlist number rolls from the back to the front. |
| 4 | The Saved Seat | The sender's friends in a circle with one open seat. |
| 5 | First Listen | The invite is an episode with a 15-second preview. |
| 6 | The Mixtape | A cassette labeled by hand with the friend's name. |
| 7 | The Backstage Pass | A pass swings in on a lanyard. |
| 8 | **The Sealed Invitation** | **Chosen.** |
| 9 | The Founding Coin | A coin flips and lands name side up. |
| 10 | Name in Lights | A marquee lights up with the friend's name. |

---

## Appendix C. Sources for platform facts

Checked 30 December 2026. Platform behavior changes, so re-check anything a decision depends on.

- [C1] Apple, "Best Practices for Link Previews in Messages": https://developer.apple.com/library/archive/technotes/tn2444/_index.html
- [C2] Apple Developer Forums, report that Messages shows the image, title and site name and ignores the description: https://developer.apple.com/forums/thread/816095
- [C3] Apple Developer Forums, report that short-lived signed image addresses do not display in Messages: https://developer.apple.com/forums/thread/749723
- [C4] WhatsApp, "Link Previews" (image under 600 KB, 300 or more wide, 4 to 1 or less; preview fetched on behalf of the sender): https://developers.facebook.com/documentation/business-messaging/whatsapp/link-previews/
- [C5] Branch, testing notes on Messages previews (text in the same message is split from the preview; animated images do not work): https://www.branch.io/?p=6426
- [C6] Apple, App Store Connect Help, "Configure multiple product page versions" (up to 70 custom product pages, each with its own address, approval required): https://developer.apple.com/help/app-store-connect/create-custom-product-pages/configure-multiple-product-page-versions
- [C7] Branch, "The Problem With Safari App Redirects on iOS 10.3": https://www.branch.io/resources/blog/the-problem-with-safari-app-redirects/
- [C8] Smashing Magazine, "The iOS 10.3 Security Alert Is Killing App Store Downloads": https://www.smashingmagazine.com/2017/08/fixing-ios-security-alert
