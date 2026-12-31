# dailyFAM landing page: the shortcut grid

Implementation plan for Claude Code

**Version:** 1.7, 2026-12-31
**Owner:** Brady
**Status:** Direction and preview approved by Brady, 2026-12-31. All six phases built, on the web and the iPhone, 2026-12-31. Not yet on `Main`.
**Mockup:** `dailyfam-landing-preview.png`, approved by Brady ("Looks perfect"); upload it with this file (two phones: the first screen, then scrolled). Sample names, scores and headlines; the fourth playlist, "Sunday reset", is a placeholder.

---

## 0. How to use this file

You are Claude Code working in the FAM repository. This plan was written after a read-only look at `Main` at commit `4a066e8` (2026-12-31). File, function and class names below come from that read. Code moves, so check each one before relying on it.

Rules for working from this plan:

1. **Start with Phase 0 and stop when it is done.** Phase 0 is read-only. Report what you found and wait for Brady before changing anything.
2. **Stop at the end of every phase** and show Brady what the phase's "Show Brady" line asks for. Do not roll two phases together.
3. **Every decision here has a "Why".** If a decision looks wrong once you are in the code, say so and propose the change. Do not quietly do something different.
4. **`CLAUDE.md` and `docs/claude/*.md` still govern.** Read the full text of every rule named in section 8 before touching what it covers. This plan reverses or narrows four of them on Brady's say; those are listed in section 8 and nowhere else. Any other conflict between this plan and a rule: stop and ask.
5. **Made for you and Trending are not redesigned.** Their headings, Play all, cards, ranking and data stay exactly as they are. Only the space around them changes (section 6).
6. **The FAM wordmark is used exactly as it is in the code.** Do not redraw or recolor it.
7. **Keep this file current.** Append Phase 0 findings to section 13, mark decisions in section 12 as they are made, and add a line to the change log for every edit.

---

## 1. Decision record

**Chosen:** Option 01 of ten, "The shortcut grid", with two changes Brady made when he picked it.

DailyFAM's first screen becomes, top to bottom: the friends' stories (smaller), a row of filter chips with today's date, one grid of eight small tiles (the listener's playlists, then categories they follow), a search bar, the teams and stocks strip, Made for you, Trending.

**Brady's words.**

- On the problem, comparing the landing page with Spotify's home side by side: "They fit a lot more information and things to click on the page, and it flows much better. We have a lot of wasted space and don't fit very much information on one screen. Two obvious things are the gaps and the size of the playlist tiles."
- On categories: "people's liked categories from the explore section should be shown (at least 3) in the landing page, so people have a way to be directed to that page. If they tap on a category here it should direct them to that page."
- On the choice: "Go with option 1, but keep the made for you and trending sections like they are today, removing a lot of the empty space between sections. Also, put a search bar between the shelves and the sports teams and stocks, similar to Spotify."

**Changes from the Option 01 mockup in the deck.**

- Made for you and Trending keep today's rail of cards. The deck drew Made for you as a list of rows; that is dropped.
- A search bar sits between the grid and the teams and stocks strip.
- The "Friends" chip is dropped. Nothing was defined for it to show.
- Category tiles use the app's real main categories and the existing followed star.
- Today's date (§1026) moves to the right end of the chip row, because the "Your playlists" heading it sat beside is gone.

**Why this one.** It is the most direct answer to the Spotify comparison. On Brady's phone today, three playlists take 36% of the screen and each tile is 153 pt tall. Spotify fits eight shortcuts in 25% of the screen with 48 pt tiles. Counting everything above the tab bar, Spotify shows 19 things to tap and dailyFAM shows 13. The grid roughly doubles that without removing anything.

**Known trade-offs, accepted.**

- Playlist artwork stops being the hero. A 52 pt thumbnail is what is left of each cover.
- The page gains one more way into search and a second way into Explore.

---

## 2. Goal and how we will know it worked

The first screen of DailyFAM should show more to tap, with less empty space, and give a listener a one-tap route from the landing page into the categories they follow.

Checks on a 402 × 874 pt phone at the default text size, signed in, with four playlists, three followed categories, and at least one team or stock:

1. Above the tab bar, with no scrolling, the screen shows: the stories row, the chip row, eight tiles, the search bar, the teams and stocks strip, and the Made for you heading with its Play all.
2. The top of the first Made for you card is visible without scrolling.
3. A tap on a category tile lands on myFAM's Explore page with that category already chosen in the drop-down.
4. Made for you and Trending look the same as before in a side-by-side screenshot, apart from their position on the page.

---

## 3. What is there today

Read from `Main` at `4a066e8`. Confirmed in Phase 0, with the corrections in 13.1.

**Names.** DailyFAM is `#screen-myfam` on the web and `DailyView` on iOS. The names are swapped in code (`names-swapped`); do not rename anything.

**Web: `static/index.html`.**

| Part | Where |
|---|---|
| Fixed header | `.myfam-header.myfam-header-fixed`: the wordmark and `#dailyFriendSearchBtn`, which opens friend search (`openFriendSearch()`), not episode search |
| Stories | `#myfamCircle`; faces are 72 px wide here through `.myfam-circle .yf-friend{ width:72px }` and 52 px everywhere else (`.yf-friend`) |
| Your playlists | `#homeMixes`, drawn by `paintHomeMixes()` from `homeMixTiles()` and `homeMixTileHTML()`; loaded by `loadHomeMixes()`; date from `todayWords()`; a tile calls `openMix(id)`; "See all playlists" calls `openPlayFAM()` |
| Playlist styles | `.hm-head`, `.hm-date`, `.hm-all`, `.hm-grid` (two columns, 11 px gap), `.hm-tile`, `.hm-art` (3:2 picture), `.hm-name`, plus `.hm-tile.make`, `.hm-tile.wait`, `.hm-err` |
| Teams and stocks | `teamStripHTML()` inside `#myfamFeed`: `.team-strip`, `.team-strip-h`, `.team-rail` |
| Rails | `.feed-section`, `.feed-head`, `.feed-title`, `.feed-playall`, `.feed-rail`, `.seed-card` (176 px wide in a rail) |
| Explore | `catData` from `/api/categories` (`facets`, `all`, `mine`, `saved`), `loadMyCategories()`, `isFollowed(id)`, `categoryLabelOf(id)`, `categoryFacetOf(id)`, `CATEGORY_TONES`, `CAT_STAR`, `pickCategory(id)`, `showPlayfamTab("categories")`, `catPage` |
| Search | `#screen-home`, `#searchBar`, `#searchInput` with the placeholder "FAMiliarize me about…", `setTab('home')`, `openVoiceSearch()` |

**Spacing today (web).**

- `.hm-head{ margin:8px 0 6px }`, with "See all playlists" at `min-height:44px`.
- `#homeMixes + #myfamFeed > .team-strip:first-child{ margin-top:22px }` and `.team-strip{ margin:0 0 16px }`.
- `.feed-section{ margin:18px 0 4px }`, `.feed-section + .feed-section{ margin-top:22px }`.
- `.feed-title{ margin:26px 0 12px }`, `.feed-playall{ margin:0 0 14px }`.

So a rail's heading sits about 44 px under whatever is above it, plus the strip's 16 px. On Brady's phone the gap above Made for you measured 51 pt, the largest on the screen.

**iOS: `ios/FAM/FAM/`.**

| Part | Where |
|---|---|
| The screen | `Views/DailyView.swift`: `DailyView`, with `FacesRow()`, `HomePlaylists()`, then `feed` |
| Your playlists | `HomePlaylists` in `DailyView.swift` |
| Rails | `RailRow` (`.padding(.top, 26)`), `RailPlayAll`, `RailHeadLayout`, `TileCard` |
| Stories | `Views/Stories.swift`: `FacesRow` |
| Teams and stocks | `Views/FollowParts.swift`: `TeamStrip` |
| Explore | `Views/CategoryViews.swift`: `CategoryState`, `ExplorePicker`; `Views/MyFAMView.swift` |
| Tabs | `FAMApp.swift`: `enum Tab { daily, myfam, search, messages, you }` |
| Tour | `Tour.swift`, including `TourFeedParts` and a `searchBar` case |
| Parity notes | `ios/FAM/PARITY.md` |

**Things that pin the current layout.** `tests/test_screen_reorg_998.py`, `tests/test_december_packet_1026.py`, `tests/test_packet_1002_second.py`, `tests/test_implementations_833.py`, `tools/smoke_preview.py`, `docs/FRONTEND.md`, `ios/FAM/PARITY.md`, and the built previews in `preview/`.

---

## 4. The new page, top to bottom

Web px and iOS pt are the same numbers. Every height is a floor, never a fixed height (`large-text`).

| # | Part | Change | Size and spacing |
|---|---|---|---|
| 1 | Header | None | As today |
| 2 | Stories | Smaller faces | 52 wide, as on yourFAM; 8 above, 0 below |
| 3 | Chip row | New | 12 above; chips look 30 tall, tap area at least 44; date at the right |
| 4 | Shortcut grid | Replaces the 2 × 2 playlist tiles | 8 above; two columns; 8 gap; tile floor 52 |
| 5 | Search bar | New | 12 above; floor 46; fully rounded |
| 6 | Teams and stocks | Spacing only | Heading 16 above, 8 below; cards as today; 0 below the strip |
| 7 | Made for you | Spacing only | Heading 20 above; 10 between heading row and cards |
| 8 | Trending | Spacing only | Heading 20 above; 10 between heading row and cards |

The offline bar, the free-month card and anything else that sits above the stories today stays where it is.

---

## 5. The parts

### 5.1 Stories

Faces go from 72 to 52 wide on DailyFAM, the size the same row already uses on yourFAM. Names stay at 11 px. Rings, the VIBE badge, the add badge and every tap stay as they are.

**Why.** The row is 130 pt of the screen before any content starts. Spotify's first tile starts at 112 pt; dailyFAM's first playlist starts at 274 pt.

### 5.2 Chip row

Three chips: **All**, **Playlists**, **Categories**. Today's date sits at the right end of the row in the type it has now (`.hm-date`).

- All is on at every open. The pick is held in the page and never stored, the way the sports filter is.
- A chip changes what the grid holds, in place. Nothing navigates.
- Where the row does not fit at a larger text size, the date wraps under the chips. It never squeezes a chip, and the month and day never part (§1026).
- Guests see the row too.

**Why.** Brady picked the option that has them. They also give "See all playlists" a home once the "Your playlists" heading is gone (5.3).

### 5.3 Shortcut grid

One grid, two columns, 8 gap.

**A tile.** Floor 52 tall, 8 corner radius, `--surface` background. A 52 square picture at the left edge, then the name: the heading face, 13 px, weight 600, two lines at most. The tile grows taller at larger text sizes; the name is never squeezed.

**Playlist tiles.**

- The same playlists as today, in the same order: the server's `top` 1 to 4 from `/api/mixes`. Reuse `homeMixTiles()`.
- The picture is the one the playlist has everywhere (`coverOf(m)`, else its colour under the folder).
- A tap opens the playlist's page (`openMix`). It never starts it. Unchanged.
- One to three playlists are drawn alone. No Create tile follows them (§1021).
- With none, or for a guest: one full-width tile, floor 52, "Create your first playlist", calling `makeHomeMix()` as today.

**Category tiles.**

- Source: the categories the listener follows, `catData.mine` from `/api/categories`, in the order kept. This is what "Follow" inside a category in Explore writes (`toggleFollowCategory()`).
- Each shows the category's label (`categoryLabelOf`), a small mono "TOP 10" under it, and the existing followed star (`CAT_STAR`) in the top right corner when followed.
- The picture is a 52 square in the category's main-category colour (`CATEGORY_TONES`). Use the category icon the app already has if there is one. Do not add new artwork. The icons and colours in the mockup are placeholders.
- A followed category that is not a main category (an older follow such as "NFL") is shown too, with its own label.

**How many, in the All view.** Up to four playlists, then four categories. If the playlist count is odd, show five categories so the grid has no hole. Eight tiles at most with four playlists. *(Decision 12 since: What your friends are listening to comes first after the playlists, then three categories, or four.)*

**At least three categories, always.** If the listener follows fewer categories than the grid needs, fill with main categories (`catData.facets`) in the server's order, skipping ones already shown. Fill-ins have no star. A guest gets the first four main categories.

**Playlists chip.** The grid holds up to eight of the listener's playlists, then a full-width "See all playlists" row that calls `openPlayFAM()`. Phase 0 must say whether `/api/mixes` already gives an order past the top four; if not, use the order myFAM's Playlists page uses.

**Categories chip.** The grid holds up to eight categories, followed first, then the remaining main categories. Then a full-width "Explore" row that opens myFAM's Explore on Most Played.

**States.**

- Waiting for the first answer: eight placeholder tiles, as `.hm-tile.wait` does for four today.
- Playlists failed to load: today's message and retry (`.hm-err`) in the playlists' place; category tiles still draw.
- Categories failed to load or have not arrived: draw the playlists alone. No error line for categories.
- Offline: whatever the page does today for playlists; category tiles from the last answer if one is held.

**Why one grid.** Two separate sections each need a heading, a link and a gap. One grid needs none, which is where the space comes from.

### 5.4 A category tap

Tapping a category tile:

1. Shows myFAM (`setTab("playfam")` on the web, `.myfam` on iOS).
2. Shows the Explore page of it.
3. Sets the drop-down to that category, so its numbered top ten is what loads (`pickCategory(id)` on the web).

- Do not call `openPlayFAM()` for this on the web: it forces the Playlists page. Do call whatever it calls that the screen needs (`showNewMixButton`, `clearMixDot`, `loadMixes`) if Explore depends on them.
- `loadMyCategories()` returns early unless `#explorePick` exists and is only asked for when myFAM opens. DailyFAM now needs `catData` as well. Ask for it beside the rails, never before them, the way `loadHomeMixes()` is.
- Back from Explore returns to DailyFAM at the scroll position it had.
- After this arrival, Explore keeps the pick until the app is closed, as it does for a pick made in the drop-down.
- A tap on a category that Explore's drop-down does not list (an older, deeper follow) still opens Explore on it. Phase 0 must confirm `pickCategory` and `/api/categories/episodes` accept such an id; if not, open its main category instead.

**Why.** Brady: "so people have a way to be directed to that page. If they tap on a category here it should direct them to that page."

### 5.5 Search bar

A single bar between the grid and the teams and stocks strip.

- Looks like searchFAM's bar at rest: a magnifier at the left, the placeholder "FAMiliarize me about…" taken from `#searchInput` so the two can never differ, a mic at the right.
- It is a door, not a second search box. A tap anywhere on it opens searchFAM (`setTab('home')`) with the caret in `#searchInput` and the keyboard up. Nothing is typed on DailyFAM.
- A tap on the mic opens searchFAM and starts voice search (`openVoiceSearch()`), with the same permission and wake-word behaviour as the mic there.
- No attach button, no Length, Voice or Private bubbles, no trending searches. Those stay on searchFAM.
- Guests: whatever the centre search tab does for a guest today.

**Why a door.** `search-bar` settles how search works in one place. A second live field would duplicate autocorrect-at-send, private search and the length rules, and would raise the keyboard over the home screen.

### 5.6 Teams and stocks

Cards, heading text, order, data and taps unchanged. Only the margins in section 4 change. When the strip is empty it draws nothing, as today, and Made for you's heading takes the 20 above it.

### 5.7 Made for you and Trending

Unchanged: the heading sentence, Play all, the rail, the cards, eight a rail, the ranking, the tour's targets. Only margins change:

- 20 above each heading (today about 44).
- 10 between the heading row and the cards (today 12 under the heading, 14 under Play all).
- 0 extra under a rail.

Scope the new margins to DailyFAM (`#screen-myfam` / `DailyView`). `.feed-section`, `.feed-title` and `RailRow` may be used on other screens, and those must not move.

---

## 6. Spacing values in one place

| Between | Today | New |
|---|---|---|
| Stories and the next part | 8 + heading row with a 44 link | 12 |
| Chip row and grid | n/a | 8 |
| Grid tiles | 11 | 8 |
| Grid and search bar | n/a | 12 |
| Search bar and strip heading | 22 (playlists to strip) | 16 |
| Strip heading and cards | 8 | 8 |
| Strip and Made for you heading | about 60 | 20 |
| Heading row and its cards | 12 to 14 | 10 |
| Rail and the next heading | about 48 | 20 |

**Why these numbers.** 8 inside a group, 12 between related parts, 16 to 20 between sections. Spotify's home uses 8 between tiles and 16 to 31 between sections.

---

## 7. Engineering notes

- **Web is one file.** A top-level name declared twice in `static/index.html` silently wins (`tools/check_js.py`). Deleting CSS has broken the app before (`tools/check_css.py`, `tools/shots.py`). Remove `.hm-*` rules only once nothing uses them, and check.
- **Nothing on the page-load path awaits.** The categories request must not delay the stories, the playlists or the rails.
- **No new endpoint is expected.** `/api/mixes` and `/api/categories` already carry what the grid needs. If Phase 0 finds otherwise, say so before adding one. Any server change must leave installed apps working (`old-clients`).
- **Redraw only on change.** `paintHomeMixes()` skips the DOM write when the HTML is the same. Keep that for the grid; a category answer arriving after the playlists must not make the playlists blink.
- **Motion.** New tiles may use the existing arrival motion if it applies cleanly. Do not add new motion.
- **Accessibility.** Each tile is a button with a label that says what it is and what it does: "Open playlist Leg day", "Open Sport in Explore". The chip row is a group of toggle buttons with `aria-pressed`. The search bar is one button labelled "Search FAM", and the mic is its own button.
- **Tour.** The first-run tour points at parts of this screen on both clients. Phase 0 lists every step that targets `#homeMixes`, the feed or search, and each phase keeps them pointing at something sensible.
- **Larger text.** Check the page at the largest accessibility text size on both clients. Tiles grow, the chip row wraps, nothing clips.

---

## 8. Rules this changes

Read each rule's full text first. For each, add a `> **Current:**` note in the `docs/claude/` file with Brady's words from section 1, update the one-line entry in `CLAUDE.md`, and log a new section in `PROBLEMS.md`. `tests/test_claude_md.py` checks IDs and budget.

| Rule | What it says now | What changes |
|---|---|---|
| `home-playlists` (§998, §1021, §1026) | Four playlists, two by two, picture and name; "See all playlists" at the top right; today's date beside the heading | Same four, as small tiles in a shared grid; "See all playlists" moves under the Playlists chip; the date moves to the chip row. "A tile opens, never plays" and "no Create tile after one to three" stand. |
| `your-categories` (§1000) | "One way in: nothing else opens Explore"; every arrival opens on Playlists | A category tile on DailyFAM is a second way in and arrives on Explore with that category picked. Arriving by the tab still opens on Playlists. |
| DailyFAM's page order (`product.md`, §998 note) | Stories, Your playlists, the strip, Made for you, Trending | Stories, chips, the grid, the search bar, the strip, Made for you, Trending. |
| `friends-vibes-first` (§297) | The faces are "big round pictures" | 52 across, with a smaller (+). The rings, your own face first and vibes first stand. *Added in Phase 1; done for the web.* |
| `search-bar` | Search lives on searchFAM | Unchanged in substance. Add that DailyFAM carries a door to it that holds no text. |

Rules that must keep holding, untouched: `large-text`, `typefaces`, `old-clients`, `tile-title-angle`, `trending-floor`, `no-not-interested`, `heard-not-tapped`, `motion`.

---

## 9. Phases

Follow `workflow.md` for every phase: `./dev.sh check`, rebuild and republish the preview to its usual URL, add to `PROBLEMS.md`, push to the session's branch, no PR unless asked.

### Phase 0. Read and report (no changes)

- Confirm every name in section 3, on both clients. Note anything that has moved.
- List each test, smoke check and doc that pins the current DailyFAM layout, and what each will need.
- Answer the open questions in 5.3 and 5.4: playlist order past the top four; whether Explore accepts a category id that is not a main category.
- Find how iOS holds followed categories and how Explore's pick is set from outside `MyFAMView`.
- List the tour steps that touch this screen.
- Say whether iOS should follow each web phase or come as one port at the end, and why.

**Show Brady:** the findings, appended to section 13, and any part of this plan you would change.

### Phase 1. Spacing only (web)

Margins from section 6 for the strip, Made for you and Trending, scoped to DailyFAM. Faces to 52. No new parts.

**Show Brady:** before and after screenshots of DailyFAM at 402 × 874, top of page and scrolled, and the same pair for one other screen that uses rails to prove it did not move.

### Phase 2. The grid, playlists only (web)

Replace the 2 × 2 tiles with small tiles. Add the chip row with All and Playlists, the date at its right, and "See all playlists" under the Playlists chip. All states from 5.3.

**Show Brady:** screenshots with 0, 1, 3 and 4 playlists, as a guest, and at the largest text size.

### Phase 3. Categories and the route into Explore (web)

Category tiles, the fill-in rule, the Categories chip, the tap from 5.4, and the rule changes for `your-categories`.

**Show Brady:** screenshots with 0, 2 and 5 followed categories; a short recording of a tap landing on Explore with the category picked, then Back.

### Phase 4. The search bar (web)

The bar from 5.5.

**Show Brady:** a screenshot of the full first screen against the mockup, and a recording of the bar and the mic each opening searchFAM.

### Phase 5. iOS

Port phases 1 to 4 to `DailyView` and its parts, matching the web value for value. Update `ios/FAM/PARITY.md`.

**Show Brady:** the same screenshots as phases 1 to 4, from the simulator, beside the web's.

### Phase 6. Close out

Rule notes and `CLAUDE.md` lines (section 8), `docs/FRONTEND.md`, tests updated or replaced, dead `.hm-*` styles removed with `tools/check_css.py` clean, previews rebuilt.

**Show Brady:** the preview URL and a one-screen summary of what changed and what did not.

---

## 10. Test list

1. Signed in, four playlists, three followed categories: eight tiles, playlists first, three stars.
2. Three playlists: three playlist tiles, five category tiles, no Create tile.
3. No playlists: the full-width "Create your first playlist" tile, then four categories.
4. No followed categories: four main categories in the server's order, no stars.
5. Guest: the Create tile opens the sign-up door; category tiles open Explore; the search bar behaves as the centre tab does for a guest.
6. Playlist tile tap opens the playlist's page and does not start audio.
7. Category tile tap opens myFAM on Explore with that category in the drop-down and its list loading. Back returns to DailyFAM at the same scroll position.
8. After that arrival, the myFAM tab still opens on Playlists the next time it is tapped from elsewhere.
9. Chips: Playlists shows only playlists plus "See all playlists"; Categories shows only categories plus "Explore"; All restores the mix. Leaving and reopening the app shows All.
10. The date is today's by the device clock, turns at midnight and on coming back to the page.
11. Search bar tap opens searchFAM with the keyboard up. Mic tap opens searchFAM listening.
12. Follow a category in Explore, return to DailyFAM: its tile is there with a star without a reload of the app.
13. Made for you and Trending: same cards, same order, same Play all behaviour as before the change.
14. Another screen that draws rails has not moved.
15. Largest text size: nothing clips or overlaps on either client.
16. Offline and failed-load states for playlists and for categories.
17. The first-run tour still completes and points at real parts of the page.
18. `./dev.sh check` passes; CI on the branch is green.

---

## 11. Risks

- **A second way into Explore** changes a rule set in December's screen reorganization (§1000). If Explore's arrival logic assumes one entrance, the Playlists/Explore toggle or its underline can end up out of step. Test 7 and 8 cover it.
- **Faces at 52** are a visible change Brady has seen only in a mockup. If it reads as too small on a phone, it is one value to put back.
- **Category pictures** have no artwork today. A flat colour and an icon can look thin next to playlist covers. If it does, raise it; do not invent pictures.
- **Shared styles.** Rails and section headings are used beyond DailyFAM. An unscoped margin change moves other screens.
- **Two clients.** The web and iOS can drift if ported weeks apart.

---

## 12. Decisions

**Settled by Brady on 2026-12-31, when he approved the preview.** Each was listed for him beside it.

1. "See all playlists" sits under the Playlists chip, not on the All view.
2. Today's date sits at the right of the chip row.
3. Stories are 52 wide.
4. No Friends chip.
5. Category tiles are the categories followed in Explore, with the star; main categories without a star fill any gap.
6. The search bar is a door to searchFAM with its placeholder; the mic starts voice search.
7. A category tile opens Explore on that category, changing "nothing else opens Explore".

**Settled by Brady on 2026-12-31, starting Phase 1** ("Start Phase 1 with all 3").

8. Back from a category: a « on myFAM's header, only when you came from a tile (Phase 3, done).
9. The (+) on your own face is the smaller one the app already has (Phase 1, done).
10. Smaller faces change `friends-vibes-first`, "big round pictures" (Phase 1, done; row added to section 8).

**Still needed from Brady.** Nothing.

**Settled by Brady on 2026-12-31, on seeing Phase 4.**

11. The rails' headings and all the tiles are a little smaller ("That is good, make the heading font smaller and the tiles all shrunk down a little"): headings 17, rail cards 160 wide, shortcut tiles 46 tall with their names at 12. This changes section 0's rule 5 for size only.
12. What your friends are listening to is one of All's eight and opens Explore on that list ("add a what your friends are listening to as one of the top 8 things that redirects them to the explore page that has that"). It takes a category's place, so three categories follow it. Not a chip: decision 4 stands.
13. iOS came as one port (Phase 5, done).
14. The header's friend-search circle is gone ("take away the magnifying glass on the top right", PROBLEMS.md §1050).

---

## 13. Phase 0 findings

*Read and measured on 2026-12-31 at `4a066e8`, still the head of `Main`. No app code was changed. "Measured" means the web page in Chromium at 402 × 874, light theme, with four sample playlists, one game and one stock. The "after" figures are section 4's spacing drawn over that page as a throwaway. Nothing was run on an iPhone or a simulator, so every iPhone figure is worked out from the Swift.*

### 13.1 Names

Every name in section 3 exists where it says, on both clients. Corrections:

- **yourFAM no longer draws the faces row** (§251; `tests/test_packet_1002_second.py` checks it). 52 is what is left of its old style, not a size anybody sees today. DailyFAM is the only screen with the row.
- **On the web, no other screen draws a rail, a rail heading or the strip.** View more went in §803, and Explore's scores use `.team-rail` alone. On iOS, `RailRow`, `TeamStrip` and `FacesRow` are used by `DailyView` only. Scoping the margins is still right, but Phase 1's "one other screen that uses rails" does not exist. myFAM's Playlists page, which shares `.team-rail`, is the nearest.
- **Section 6's "about 60" between the strip and Made for you is 44** on the web (margins collapse) and 42 on iOS by the code. The new value of 20 is unaffected.
- The VIBE badge in 5.1 has been off the row since §297; the ring says it.

### 13.2 Does it fit?

Yes, on the web. The new spacing meets checks 1 and 2 of section 2.

| Top edge of | Today | New |
|---|---|---|
| First playlist tile | 216 | 188 |
| Teams and stocks heading | 563 | 494 |
| Made for you's heading text | 688 | 595 |
| First Made for you card | 752 | 657 |
| Tab bar | 806 | 806 |

On a 402 × 874 iPhone everything starts about 60 lower, and the tab bar is about 22 higher. That puts the first card near 717 with the tab bar near 784: visible, with about 65 to spare. The mini player, when something is playing, will cover most of that.

The chip row holds the longest date ("Wednesday September 30") on one line at 402. At 393 and narrower, that date wraps under the chips and adds 22. "Thursday December 31" fits at 390.

### 13.3 The two open questions

- **Playlist order past the top four: not given by the server.** Six playlists came back with `top` 1 to 4, then 0 and 0. The order myFAM's Playlists page uses is oldest made first, but `homeMixTiles()` and iOS `homeTop` already put the unplaced ones newest first, which is the owner's backup rule in §998. *Proposed: newest first for places five to eight.*
- **Explore accepts an older, deeper follow.** `nfl` was followed, came back in `mine` with its label and main category, and answered 200 from both `/api/explore/ranked` (what Explore really asks) and `/api/categories/episodes`. An unknown id is a 404. No fallback to the main category is needed. The drop-down shows its name in the closed state but has no row for it when open.

`mine` keeps the order followed. At most 24 can be followed.

### 13.4 What the plan does not cover, and what I would change

1. **There is no Back from Explore.** myFAM is a tab: neither client has a back control on it, so 5.4's "Back returns to DailyFAM" has nothing to press. *Proposed: arriving from a tile shows the app's « at the left of myFAM's header; it, and the swipe from the left edge, return to DailyFAM. Arriving by the tab shows none.* On the web, pushing the screen this way was tried: it opened Explore on Sport and returned to DailyFAM at the position it had, though that page could only scroll 6 px, so this needs a proper check in Phase 3. **Needs Brady's yes.**
2. **The (+) badge on your own face is 30 across with its border.** On a 52 face it covers most of the lower right. 5.1 says the badge stays as it is. *Proposed: the app's smaller (+), 18 plus its border, already used on yourFAM's photo.* **Needs Brady's yes.**
3. **52 faces go against a rule section 8 does not list.** `friends-vibes-first` (§297) says "big round pictures". *Proposed: add it to section 8.* **Needs Brady's yes**, under section 0 rule 4.
4. **A category already open in Explore would not open.** `pickCategory(id)` does nothing when `id` is the list already picked; tried, and the screen stayed on Playlists. The tap must show the Explore page itself in that case. iOS needs the same care, since it reacts only to a change.
5. **The grid would jump on a cold open.** Drawing the playlists alone until categories arrive (5.3) adds two rows, 120, a moment later and pushes the page down. *Proposed: keep the last categories answer on the device, as the playlists and faces are kept (iOS already keeps it), and hold the category places as waiting tiles on a first-ever open. A failure still draws the playlists alone.*
6. **Signing out does not clear `catData` on the web.** Today that shows only as stars in a drop-down. On DailyFAM the next person on the phone would see the last one's categories. It has to be cleared with the rest. iOS already does.
7. **Category icons exist, but `/api/categories` does not name them.** `subject_icons.py` has one for each main category and most deeper ones (Sport a trophy, NFL a football), and both clients can draw them. *Proposed: add an `icon` field to `facets` and `mine`. No new endpoint; installed apps ignore the field.*
8. **The categories answer is 73 KB, uncompressed by the app**, because it lists all 681 categories; the grid needs about 8 KB of it. It is asked after the rails, so nothing waits, but every web open would now fetch it. iOS already does at launch. *Proposed: accept it, and revisit if it shows.*
9. **"TOP 10" can be more than the page has.** A category nobody listened to this week says "No top stories in Health this week." Kept as approved; worth seeing on real data in Phase 3.
10. **The mic hides where the browser or phone cannot turn speech into text**, as searchFAM's does (`no-dead-controls`). The bar's mic follows it.

Smaller confirmations: `loadMyCategories()`'s early return never bites, since `#explorePick` is always in the page. The wake word already does "show searchFAM, then open voice search" on both clients, so the mic has a path to copy. The centre search tab has no guest gate, so the bar needs none.

### 13.5 What pins today's layout

| Where | What it needs |
|---|---|
| `tests/test_implementations_833.py:52` | The 22 px strip margin, word for word. Phase 1. |
| `tests/test_december_packet_1026.py:161` | The date directly after the "Your playlists" heading. Phase 2. |
| `tests/test_screen_reorg_998.py:238-262` | Tile function, "Your playlists", "See all playlists" and iOS's 2 × 2 rows. Phase 2 for the web, 5 for iOS. |
| `tests/test_explore_pages_1000.py:34, 55` | "Exactly one way into Explore" (Phase 3) and the exact See all markup (Phase 2). |
| `tests/test_your_categories_229.py:264, 276, 330` | How categories load and are picked. Should still pass; Phase 3 adds to it. |
| `tests/test_build32_ios.py:83`, `tests/test_screen_reorg_998.py:221` | `struct HomePlaylists` by name and place. Phase 5. |
| `tests/test_packet_1002_second.py:66`, `tests/test_follow_ios_700.py:302` | The page's order. Should still pass if `#homeMixes` keeps its id. |
| `tools/smoke_preview.py:405-470` | Every state of the 2 × 2, including See all staying on a failure. Largest rewrite. Phase 2. |
| `docs/FRONTEND.md:358, 886`, `docs/ONBOARDING.md:71`, `ios/FAM/PARITY.md:127` | The page described in words. Phases 5 and 6. |
| `CLAUDE.md` | Beyond section 8: the `friends-vibes-first` line, if item 3 is agreed. |

The ten test files that matter most were run as they stand: 149 passed.

### 13.6 iOS

- **Followed categories** are on `MixesModel.categories` (`mine`), asked at launch, kept on the phone and cleared at sign-out. `follows(_:)` and `categoryLabel(_:)` read it.
- **Explore's pick can be set from outside.** `categoryState` and `playfamTab` are on the same model, and `model.tabRequest = .myfam` shows the tab.
- **Back from a playlist to DailyFAM** already exists (`mixFromDaily`), but works off that tab's pushed pages. Explore is not one, so item 1 needs its own.
- **The keyboard for the search bar** needs a small addition: the search field's focus is private to `SearchView`.
- **Face size** is written in four places in `Stories.swift`, not one: the ring, the picture, the Invite circle and the (+) badge's offset.

### 13.7 Tour

Three of the seven cards show DailyFAM: the welcome (no target), "Today's stories" (`#myfamFeed`, `.feed`) and "Your friends' vibes" (`#myfamCircle`, `.circle`). None points at `#homeMixes`. Keeping those two ids keeps the tour whole. The new bar must not reuse the id `searchBar`: the "Ask anything" card points at searchFAM's.

### 13.8 iOS timing

**One port at the end, as the plan's default says.** The grid is likely to be adjusted once Brady sees phases 2 to 4, and each adjustment would be made twice. Swift cannot be compiled or seen in this environment: CI compiles it, and Phase 5's simulator screenshots will need a CI recording job like the invite one (`ios-recording.yml`), or Brady's Mac. The cost is that the web and the iPhone differ until phase 5 lands, so phases 1 to 5 should reach `Main` together.

### 13.9 Not verified

- The mockup, `dailyfam-landing-preview.png`, did not come with the plan. Phase 4 compares against it.
- CI on `Main` at `4a066e8` was still running. The commit before it passed.
- Larger text, dark theme and real listener data were not looked at.

---

## 14. Change log

- 1.0, 2026-12-31: first version, written from Brady's choice of Option 01 with his two changes, after he approved the preview.
- 1.1, 2026-12-31: Phase 0 findings added (section 13). Section 12's open list gains the three questions they raise. No decision was changed.
- 1.2, 2026-12-31: Phase 1 built on the web. Brady settled section 12's three questions from Phase 0; `friends-vibes-first` joins section 8. The loading row, the "could not load" line and a guest's sample note, which section 6 does not list, take the strip's 16 above them.
- 1.3, 2026-12-31: Phase 1 checked by a second reader and four small things put right. Phase 2 built on the web. Choices the plan left open: playlists five to eight are newest made first (13.3); "See all playlists" stays under the Playlists chip when there are none or they could not load; four waiting tiles, not eight, until categories join in Phase 3.
- 1.4, 2026-12-31: Phase 2 checked by a second reader and four small things put right (one column before a name splits; a tile redrawn only when it differs). Phase 3 built on the web, with 13.4's items 1 and 4 to 8. Choices the plan left open: a chip's sides are 11, not 13, so the longest date stays beside three chips at 402; `clearMixDot` (5.4) is called when the Playlists page is opened from Explore, not on arriving there, because the dot says a playlist is new and Explore does not show it; Categories asks again if it could not load.
- 1.5, 2026-12-31: Phase 4 built on the web, to 5.5 as written. The mockup has still not been uploaded, so the first screen was checked against sections 2, 4 and 6 and not against the picture. The mic hides where speech cannot be read (13.4, item 10).
- 1.6, 2026-12-31: Phases 3 and 4 checked by second readers and their findings put right (PROBLEMS.md §1046, §1047). Phase 5 built: all four phases on the iPhone. Brady's two changes on seeing it are decisions 11 and 12. Choices the plan left open: the mic on the bar opens the box instead when searchFAM already holds words or a file; the friends' tile comes first after the playlists and is not under Categories.
- 1.7, 2026-12-31: Phase 5 checked by a second reader and its findings put right (PROBLEMS.md §1048). Phase 6 done (§1049): `Main` merged in, the log entries renumbered §1044 to §1048, the test list in section 10 walked, no dead styles found. Section 12's one open question stands.
- 1.8, 2026-12-31: that question answered: the circle is gone (PROBLEMS.md §1050, decision 14). The whole branch audited by an outside agent and its findings put right (§1051).

---

## Appendix A. Reference sketch (web)

A sketch of structure and class names, not code to paste. Use the app's own variables and helpers.

```html
<div id="homeMixes">
  <div class="hg-chips" role="group" aria-label="Show">
    <button class="hg-chip on" aria-pressed="true">All</button>
    <button class="hg-chip" aria-pressed="false">Playlists</button>
    <button class="hg-chip" aria-pressed="false">Categories</button>
    <span class="hm-date">Thursday December 31</span>
  </div>
  <div class="hg-grid">
    <button class="hg-tile" data-mix="…" aria-label="Open playlist Leg day">
      <span class="hg-art" style="background-image:url(…)"></span>
      <span class="hg-name">Leg day</span>
    </button>
    <button class="hg-tile is-cat" data-cat="sports" aria-label="Open Sport in Explore">
      <span class="hg-art cat-f-sports"></span>
      <span class="hg-name">Sport<small>Top 10</small></span>
      <!-- CAT_STAR when followed -->
    </button>
  </div>
  <div class="hg-search">
    <button class="hg-search-bar" aria-label="Search FAM">FAMiliarize me about…</button>
    <button class="hg-search-mic" aria-label="Search by voice"></button>
  </div>
</div>
```

```css
.hg-chips{ display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin:12px 0 0; }
.hg-chip{ min-height:44px; /* visual pill 30 tall inside */ }
.hg-grid{ display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px; margin-top:8px; }
.hg-tile{ display:flex; align-items:center; gap:10px; min-height:52px; border-radius:8px;
  background:var(--surface); overflow:hidden; text-align:left; }
.hg-art{ flex:none; width:52px; align-self:stretch; min-height:52px; background:center / cover no-repeat; }
.hg-name{ font-family:'Bricolage Grotesque', sans-serif; font-weight:600; font-size:13px; line-height:1.2;
  display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.hg-search{ margin-top:12px; min-height:46px; border-radius:999px; background:var(--surface);
  border:1px solid var(--border-strong); }
#screen-myfam .feed-section{ margin:0; }
#screen-myfam .feed-title{ margin:20px 0 10px; }
#screen-myfam .feed-playall{ margin:0 0 10px; }
#screen-myfam .team-strip{ margin:16px 0 0; }
```

## Appendix B. Options considered and not chosen

For context only. Do not build them.

02 Twin shelves (side-scrolling covers and category cards). 03 Category shelves (top three stories per followed category). 04 Number ones (the No. 1 story in each category). 05 The split board (2 × 2 covers beside a category list). 06 Talking point on top (a slim daily card, then a grid). 07 The big-type list (full-width rows). 08 Brief first (Made for you as a hero card). 09 The bento (mixed-size tiles). 10 Category rings (a second row of circles under stories).
