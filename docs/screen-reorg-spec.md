# FAM screen reorganization: implementation spec

**Date:** 2026-12-23
**Product owner:** Brady Weingart (reviews and merges each phase)
**Build owners:** TJ Weingart and Ian Solomon
**Source:** FAM Recap call, 2026-12-23, plus Brady's written layout decisions the same day

This is a living spec. Every change carries a "Why" line. If you (Claude Code) find yourself about to undo or soften one of these changes, read its "Why" first and stop to ask instead.

---

## 1. How to use this spec

1. Work one phase at a time, in order. Do not start a phase until the previous one is merged.
2. Phase 0 is a read-only audit. It ends with a report and a hard stop. No app code changes in Phase 0.
3. Every phase ends with a hard stop: open a PR, post the phase report (section 9), and wait for Brady.
4. This spec was written without access to the codebase. It names screens and features the way the team does, not the way the code does. **Never invent file, component, route or table names.** Use the mapping you produce in Phase 0.
5. If the code contradicts this spec (a row does not exist, a component is shared with something out of scope, a data source is missing), stop and report. Do not guess and do not build a workaround.
6. Section 4 lists decisions still open. Each has a default. Build to the default, and list every default you relied on in the phase report so Brady can confirm or change it.

### Branching

- Create one long-lived integration branch off the main branch (suggested name `redesign/screen-reorg`; follow the repo's naming convention if it has one).
- Each phase is its own branch off the integration branch, merged back by PR.
- Nothing reaches the main branch until Phase 4 is accepted. Why: Phase 1 removes rows from DailyFAM whose content only returns in Phase 3 (inside Explore). Shipping phases individually would leave users with a half-finished app.
- If TJ prefers a feature flag over an integration branch, use the flag instead. Do not use both.

---

## 2. Goals and non-goals

### Goals

- Make DailyFAM a simpler home screen built around the user's own playlists.
- Give Explore real value: ranked top-10 lists instead of filler.
- Put playlists and Explore side by side inside myFAM.
- Make search reachable from the first screen.

Why (from the call): the team agreed the app can be overwhelming for less tech-savvy users, and that Explore "lacks sufficient value" today. A numbered top 10 lets someone who opens the app only occasionally catch up quickly.

### Non-goals (do not build, do not touch)

- Episode generation, scripts, voices, pacing, episode length, titles. Separate branches are active on these.
- The audio player and the queue.
- Onboarding, waitlist, beta join flow.
- The categories tree itself. Read the category list from wherever the app defines it; do not edit it.
- The search screen's own layout. Only the entry point changes.
- Bottom navigation. Do not add, remove or reorder tabs (see D9).
- Transition audio clips between playlist episodes (discussed on the call, deferred).
- Browser share-to-FAM (proposed on the call, not agreed).
- News sourcing and story weighting.
- The myFAM Feed concept (parked, see D5).
- Any "Play all" button on the new lists.

---

## 3. Target layout

Labels below are user-facing text. Match rows in the code by meaning, since the code's names for them may differ.

### 3.1 DailyFAM (home)

| Area | Target |
|---|---|
| Header, top right | A search button. It replaces the Library button that is there today. Tapping it opens the existing search screen. |
| Top section | "Your playlists": the user's top 4 playlists in a 2x2 square. A "See all playlists" button sits at the top right of this section and opens the myFAM Playlists page. |
| Removed rows | "Pick up where you left off", "What your friends are listening to", "What you missed last week", "Most played episodes today". |
| Everything else | Unchanged. Rows not named above stay in their current order beneath the top-4 square. |

Why:
- Top 4 playlists first: on the call the team agreed the landing page should stay focused on the user's playlists.
- Friends and most-played leave home because they now live in Explore as ranked lists (3.3). Showing them in both places would bring back the clutter this change removes.
- "Pick up where you left off" and "What you missed last week" are removed by Brady's decision to cut home down.
- Search replaces Library in the header because "See all playlists" and the myFAM tab now cover the route to playlists, and search had no entry point on the first screen.

### 3.2 myFAM

myFAM becomes two pages, side by side:

| Page | Position | Content |
|---|---|---|
| Playlists | First (left). myFAM opens here. | Scores and stocks at the top, then the user's playlists. |
| Explore | Second (right). | The Explore page described in 3.3. |

Switching: a two-option toggle at the top of myFAM ("Playlists", "Explore"), and a horizontal swipe does the same thing (D7).

This replaces the current Mixes / Categories toggle (D6). Categories are now reached through the Explore dropdown.

Why: Explore is back after being cut in November 2026, but in a new form and a new place. It was cut because it was an afterthought with filler content. Do not restore the old Explore screen, its old content, or its old position.

### 3.3 Explore

One dropdown menu at the top of the page chooses which list is shown. One list is visible at a time.

Dropdown options, in this order:

1. **Trending**: the top 10 trending stories in the app.
2. **What your friends are listening to**: the top 10 stories ranked by the user's friends' listens.
3. **Every category**, one option each: that category's top 10 stories.

Every list is numbered 1 to 10. Tapping a row plays that story in the existing audio player.

Explore opens on Trending (D8).

Why a dropdown: Brady specified it. It keeps one clear list on screen instead of many stacked rows, which fits the goal of a less overwhelming app.

---

## 4. Open decisions and the defaults to build

Build to the default. List each default you relied on in the phase report.

| ID | Question | Default to build | Blocks |
|---|---|---|---|
| D1 | Scores and stocks: on the call they sat under the top playlist on DailyFAM; Brady's written layout puts them at the top of the myFAM Playlists page. Both places or one? | Add them to the top of myFAM Playlists. Do not add or remove any scores/stocks module on DailyFAM. Report what DailyFAM shows today. | Phase 3 |
| D2 | What does the top-4 square show for a user with fewer than 4 playlists? | 1 to 3 playlists: show them, plus one "Create playlist" tile in the next slot. 0 playlists: one full-width "Create your first playlist" card in place of the square. Never show empty placeholder tiles. | Phase 1 |
| D3 | What do the Explore lists show when fewer than 10 items qualify? | Show the shorter list, numbered from 1. Never pad with unranked or invented items. See 6.4 for per-list empty states. | Phase 2, 3 |
| D4 | With Library and "Pick up where you left off" both off DailyFAM, where do saved and in-progress episodes live? | Do not delete the Library screen or any resume/saved data. If the audit shows Library holds anything other than playlists, add a single "Saved episodes" link at the top of the myFAM Playlists page, under scores and stocks, opening the existing Library screen. Flag this in the Phase 0 report. | Phase 1, 3 |
| D5 | Is the myFAM Feed concept parked? | Yes. Build nothing for it. Leave any existing Feed code alone. | none |
| D6 | Does the Playlists / Explore toggle replace the Mixes / Categories toggle? What happens to the current Categories page? | Yes, it replaces it. Unlink the Categories page from navigation but do not delete its code until Brady confirms. | Phase 3 |
| D7 | Toggle, swipe, or both for the two myFAM pages? | Both. | Phase 3 |
| D8 | Which Explore list shows first? | Trending, on every fresh app launch. Within a session, keep the user's last selection. | Phase 3 |
| D9 | Is there still an old Explore tab, screen or route in the app? | Report it in Phase 0. Default: remove the old entry point in Phase 3 so there is exactly one Explore. Do not change the bottom tab bar without Brady's confirmation. | Phase 3 |
| D10 | Label: "playlists" or "mixes"? | Use "Playlists" for the DailyFAM section, the "See all playlists" button, and the myFAM page and toggle. Do not rename code identifiers or database fields. Report every other user-facing "Mix" / "Mixes" string and leave it unchanged until Brady confirms an app-wide rename. | Phase 1, 3 |
| D11 | What does "top 4 playlists" mean? | Most played by this user in the trailing 30 days. Ties broken by most recently played. If the user has played nothing in 30 days, fall back to most recently created. | Phase 1 |
| D12 | What does tapping a top-4 tile do? | Opens that playlist's page, the same destination as tapping it in the playlists list. It does not start playback. | Phase 1 |
| D13 | Ranking window and counting rule for Explore. | Trailing 7 days. One listen per user per story (replays do not count twice). Use the app's existing definition of a listen; do not invent a new event. Window length is a single config constant. | Phase 2 |
| D14 | What is a "story" for ranking: a shared episode, or a per-user generated episode? | Determine in Phase 0. Rank the unit that many users can listen to. If episodes are generated per user, rank by the shared story or topic key behind them and report how you resolved "play this story" for the tapping user. Stop and ask if no shared key exists. | Phase 2 |

---

## 5. Phase 0: audit and mapping (no code changes)

**Goal:** map this spec's plain-language names onto the real code, and surface anything that changes the plan.

**Deliverable:** one file, `docs/screen-reorg-audit.md` (or the repo's docs location), plus the phase report.

The audit must answer:

1. **Stack and structure.** Framework, navigation library, state management, where screens live, how the backend is called.
2. **Navigation today.** Bottom tabs in order. Header buttons on DailyFAM. Every route into Library, Search, myFAM, and any Explore screen or leftover Explore code (D9).
3. **DailyFAM today.** Every row and section in display order, with its user-facing label, component, and data source. Mark the four rows to be removed. Note whether a scores or stocks module is on DailyFAM (D1).
4. **Data sources to keep.** For "What your friends are listening to" and "Most played episodes today": the endpoint, query or function that feeds each one, any privacy rules it applies, and whether it can serve a 7-day top 10. These feed Explore in Phase 2. **They must not be deleted in Phase 1.**
5. **myFAM today.** The current toggle and both of its pages. What the Categories page does.
6. **Library today.** Everything it contains. Is it only playlists, or also saved episodes, history, in-progress episodes (D4)?
7. **Playlists.** Where they are stored, what the app calls them in the UI ("Mix", "Playlist", both), and whether per-playlist play counts or play timestamps exist (D10, D11).
8. **Scores and stocks.** Which components render them today, where, and what data they need.
9. **Listens.** The existing listen event or record: what triggers it, what it stores, whether it links user, story and time (D13).
10. **Story identity.** Are episodes shared across users or generated per user? Is there a shared story or topic key (D14)?
11. **Categories.** Where the canonical category list comes from, how many top-level categories exist, and whether another branch is changing it.
12. **Friends.** How the friend graph is stored and queried, and any setting that hides a user's listening activity.
13. **Conventions.** Test setup, lint rules, analytics system, design tokens and shared components (list rows, cards, dropdowns, toggles).
14. **Conflicts.** Any open branches touching the same files (episode quality, bake-off, titles, queue, categories tree).

**Acceptance:**
- The audit file exists and answers all 14 items with file paths.
- A mapping table: each spec item in section 3 to the files that will change.
- A list of anything that blocks or changes a later phase.
- No app code changed.

**STOP. Post the report. Wait for Brady.**

---

## 6. Phase 1: DailyFAM

**Goal:** the home screen in 3.1.

### 6.1 Tasks

1. Remove the four rows from DailyFAM: "Pick up where you left off", "What your friends are listening to", "What you missed last week", "Most played episodes today".
   - Remove the UI and its screen-level wiring only.
   - Keep the backend data sources for the friends and most-played rows (Phase 2 reuses them).
   - Do not delete resume or saved-episode data (D4).
2. Replace the Library button in the DailyFAM header with a search button that opens the existing search screen. Use the app's existing search icon. Do not change the search screen.
3. Add the "Your playlists" section at the top of DailyFAM:
   - 2x2 square of the user's top 4 playlists (D11).
   - Each tile shows the playlist's name and its existing artwork or cover treatment. Tapping opens the playlist (D12).
   - "See all playlists" at the top right of the section, opening the myFAM Playlists page. Until Phase 3 lands, point it at the current playlists list.
   - Fewer than 4 playlists: follow D2.
4. Leave every other DailyFAM row in its current order beneath the new section.
5. Apply D10 to the strings this phase touches.

### 6.2 States

- Loading: placeholder tiles in the square, matching the app's existing loading style.
- Error loading playlists: hide the square's tiles, keep the section title and "See all playlists", show the app's standard inline error.
- Long playlist names: truncate with an ellipsis, maximum two lines.

### 6.3 Acceptance

- None of the four removed rows appears on DailyFAM for any account state.
- The header shows search where Library was, and it opens search.
- A user with 4 or more playlists sees exactly 4 tiles, ordered by D11.
- Users with 0, 1, 2 and 3 playlists see the D2 behavior.
- "See all playlists" opens the playlists list.
- The backend sources for friends and most-played still exist and still return data.
- Tap targets are at least 44x44 points and the section respects the system text-size setting.
- Tests follow the repo's conventions, including one for the top-4 ordering rule (ties, no recent plays, fewer than 4).

### 6.4 Brady's check (in the app)

- Open the app. The first thing on screen is your playlists in a square.
- The four rows are gone. Scroll the whole page to be sure.
- Tap the search button at the top right. Search opens.
- Tap "See all playlists". Your playlists list opens.
- Log in as a brand-new account. You see a "Create your first playlist" card, not an empty square.

**STOP. Open the PR into the integration branch. Post the report. Wait for Brady.**

---

## 7. Phase 2: Explore rankings (data only, no UI)

**Goal:** three ranked lists the Explore page can read. No user-facing change in this phase.

### 7.1 The three lists

| List | Ranks | Scope |
|---|---|---|
| Trending | Stories by listens across all users | Whole app |
| Friends | Stories by listens from the requesting user's friends | Per user |
| Category | Stories by listens across all users, within one category | One list per top-level category |

Rules for all three (D13, D14):
- Trailing 7-day window, set by one config constant.
- One listen per user per story.
- Return at most 10, each with its rank (1 to 10) and whatever the existing story row needs to render and play.
- Tie-break: more total listens first, then the more recent story.
- Return fewer than 10 when fewer qualify. Never pad (D3).
- Exclude stories that are retired, deleted or otherwise unplayable.

Additional rules:
- **Friends:** reuse the data source and privacy rules behind the old "What your friends are listening to" row. If a user has hidden their listening activity, their listens do not count. Never return which friend listened unless the old row already did.
- **Trending:** reuse or extend the source behind the old "Most played episodes today" row where practical.
- **Category:** read categories from the app's canonical list. Do not hardcode category names.

### 7.2 Thin data

At beta scale many lists will be short. This is expected and must not look broken.

- Trending fallback: if fewer than 5 stories qualify, fill the remaining places (up to 10) from the day's biggest stories, using whatever source DailyFAM already uses for its lead stories. Mark filled items in the response so the UI and analytics can tell them apart. If no such source exists, skip the fallback and report it.
- Friends and Category: no fallback. Return the short or empty list.

### 7.3 Performance

- Rankings may be cached. Suggested refresh: hourly for Trending and Category, on request with a short cache for Friends. Follow existing caching patterns in the repo.
- Do not add a new database, queue or scheduled-job system without flagging it first.

### 7.4 Acceptance

- Three callable sources exist (endpoints or functions, matching how the app fetches data today).
- Tests cover: window boundaries, one-listen-per-user, tie-breaks, fewer than 10, zero results, hidden-activity privacy, the Trending fallback, and a user with no friends.
- No UI changed.
- The report states, in one line each, how D13 and D14 were resolved in this codebase.

### 7.5 Brady's check

- No visible change in the app. Ask Claude Code to print the current Trending top 10 and your own Friends top 10, and check they look right against what you know people have been listening to.

**STOP. Open the PR. Post the report. Wait for Brady.**

---

## 8. Phase 3: myFAM pages and the Explore UI

**Goal:** the myFAM layout in 3.2 and the Explore page in 3.3.

### 8.1 Tasks

1. Replace the current myFAM toggle with "Playlists" and "Explore" (D6). myFAM opens on Playlists. Add horizontal swipe between the two pages (D7).
2. Playlists page:
   - Scores and stocks at the top, reusing the existing components (D1). If no reusable components exist, stop and report.
   - The "Saved episodes" link, only if D4's condition is met.
   - The user's playlists below, using the existing playlists list.
3. Point DailyFAM's "See all playlists" at the myFAM Playlists page.
4. Explore page:
   - A dropdown at the top showing the current selection. Options in order: Trending, What your friends are listening to, then each top-level category in the app's existing category order (alphabetical if there is none).
   - Below it, the selected list: rows numbered 1 to 10, reusing the existing story or episode row with a rank number added at the left.
   - Tapping a row plays it in the existing audio player.
   - Opens on Trending (D8).
5. Unlink the old Categories page (D6) and the old Explore entry point if one exists (D9). Do not delete their code in this phase.
6. Apply D10 to the strings this phase touches.

### 8.2 States

| Situation | What the user sees |
|---|---|
| List loading | Placeholder rows in the app's loading style. The dropdown stays usable. |
| List error | Standard inline error with a retry. |
| Fewer than 10 items | The shorter list, numbered from 1. No explanation needed. |
| Trending empty | "Nothing trending yet. Check back soon." |
| Friends list, user has no friends | "Add friends to see what they're listening to." with a button to the existing find-friends screen. |
| Friends list, friends but no listens this week | "Your friends haven't listened to anything this week." |
| Category empty | "No top stories in [category] this week." |
| Long dropdown | Scrollable. Trending and Friends stay pinned at the top of the menu. |

Copy above is a starting point. Brady may reword it.

### 8.3 Acceptance

- myFAM shows exactly two pages, Playlists then Explore, switchable by toggle and by swipe.
- Scores and stocks appear at the top of Playlists.
- The Explore dropdown lists Trending, Friends, then every top-level category, with nothing hardcoded.
- Each selection shows at most 10 numbered rows, and tapping a row plays it.
- Every state in 8.2 is reachable and matches.
- There is exactly one way into Explore.
- Tap targets are at least 44x44 points. The dropdown and rows work with the system text-size setting and with a screen reader (rank is read aloud, for example "Number 3").
- Analytics, if the app has an analytics system: dropdown selection, row play with list name and rank, toggle switch, "See all playlists" tap, header search tap. If there is no analytics system, skip this and say so.

### 8.4 Brady's check

- Open myFAM. You land on Playlists, with scores and stocks on top.
- Swipe left. Explore appears. Tap the toggle to go back.
- In Explore, open the dropdown. Trending is first, friends second, then all categories.
- Pick three different options. Each shows a numbered list, and tapping number 1 plays.
- From DailyFAM, tap "See all playlists". You land on myFAM Playlists.
- Log in as an account with no friends. The friends list shows the add-friends prompt.

**STOP. Open the PR. Post the report. Wait for Brady.**

---

## 9. Phase 4: cleanup, QA and release prep

**Goal:** leave nothing half-removed, then get the integration branch ready for main.

### 9.1 Tasks

1. With Brady's confirmation on D6 and D9, delete the code that Phases 1 and 3 unlinked: the four DailyFAM row components, the old Categories page, any old Explore screen. Delete only what nothing else imports.
2. Remove dead routes, deep links and navigation entries pointing at removed screens. Redirect any still-valid deep links to their nearest new destination and list them in the report.
3. Apply the app-wide label change if Brady confirmed one (D10).
4. Full pass on small and large phones, light and dark mode if the app supports both, largest system text size, and an account in each state: new, 1 to 3 playlists, 4 or more playlists, no friends, many friends.
5. Rebase the integration branch on main and resolve conflicts with the episode-quality, titles, queue and categories branches. Report every conflict and how it was resolved.
6. Write a one-page summary of what changed, screen by screen, for the outside-feedback round the team agreed to run.

### 9.2 Acceptance

- No unused components, routes or strings remain from the removed features.
- The full test suite passes on the rebased integration branch.
- Every "Brady's check" from Phases 1 and 3 still passes.
- The change summary exists.

**STOP. Post the report. Brady and TJ decide when the integration branch merges to main.**

---

## 10. Phase report format

Post this at the end of every phase.

```
PHASE [n] REPORT
Status: complete / blocked
Branch and PR:
What changed (plain language, 3 to 6 bullets):
Files touched:
Defaults relied on (decision IDs from section 4):
Anything that differed from the spec, and what I did:
Questions for Brady:
How to verify (steps in the app):
Tests added and result:
```

---

## 11. Decision log

Update this table whenever Brady confirms or changes a decision. Do not edit section 4's defaults silently; record the change here with the date.

| Date | ID | Decision | Decided by |
|---|---|---|---|
| 2026-12-23 | n/a | DailyFAM removes four rows, adds top-4 playlists square and header search | Brady |
| 2026-12-23 | n/a | myFAM is Playlists (scores and stocks on top) then Explore | Brady |
| 2026-12-23 | n/a | Explore is a dropdown of numbered top-10 lists: Trending, Friends, every category | Brady |
| 2026-12-24 | Phase 1 | The DailyFAM header keeps **Search friends**; no search button replaces it (6.1 task 2 is dropped) | The owner |
| 2026-12-24 | D11 | Count playlist plays; the backup when fewer than 4 have been played is how recently each was made | The owner |
| 2026-12-24 | 3.1 | Friends' stories stay at the top, above "Your playlists" | The owner |
| 2026-12-24 | 3.3 | Explore's listens list is called **"Most Played"**, not "Trending" | The owner |
| 2026-12-24 | 3.3 | Today's Explore stays. Its top 10 are numbered; the ones after are still there, not numbered | The owner |
| 2026-12-24 | D4 | No "Saved episodes" link. An unfinished episode is carried on from Recently listened in yourFAM (built in Phase 1, where Pick up goes) | The owner |
| 2026-12-24 | D13 | Resolved: seven days (`topics.RANKED_WINDOW`), on the app's existing listen (30 seconds, or 30% of a shorter episode, or a finish), one per listener per story | Built in Phase 2 |
| 2026-12-24 | D14 | Resolved: a story is a shared kept episode, known by its question; a tap replays that exact episode by its id | Built in Phase 2 |
| 2026-12-24 | 7.2 | The news fallback is **not** built. It follows from the two answers above: a list called "Most Played" cannot number stories nobody played, and the unnumbered cards after the ten already carry the day's news first | Built in Phase 2; the owner said to go on to Phase 3 when asked about leaving short lists short |
| 2026-12-24 | D1 | The scores and stocks are moved, not copied, from Explore to the top of Playlists; DailyFAM's own strip is as it was | Default, built in Phase 3 |
| 2026-12-24 | D6 | The toggle is Playlists, then Explore. Explore's dropdown takes the place of the category chips; its cards, Add to playlist, Play all and Follow stay, by "Todays explore stays". The old route and screen are left for Phase 4 | Default, built in Phase 3; the owner to confirm |
| 2026-12-24 | D6, D9 | Confirmed: the dropdown takes the category chips' place, and the unlinked code is deleted ("start phase 4", asked whether to delete it) | The owner |
| 2026-12-24 | D10 | Already so: "playlist" is the word on every screen of both apps since PROBLEMS.md §725. Code and routes still say "mix" | Checked again in Phase 4 |
| 2026-12-24 | D7, D8 | Toggle and swipe. Explore opens on Most Played at each launch and keeps the pick until the app is closed | Default, built in Phase 3 |
