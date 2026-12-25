# Screen reorganization: Phase 0 audit

**Date:** 2026-12-23. **Code read:** `Main` at `a1e9e02`. **Spec:** "FAM screen
reorganization: implementation spec" (2026-12-23). No app code changed.

Line numbers are for that commit and will drift. "§n" is a section of
`PROBLEMS.md`; `[id]` is a rule in `CLAUDE.md` (full text in `docs/claude/`).

**How it was checked.** Read from the code, for the web app and the iPhone app.
The web screens were also opened in a browser on the fixture preview (signed
out), and the server was run on empty databases with a new account. Not
checked: production data, and the iPhone app running (there is no Mac here).

---

## 1. What the spec has wrong about today's app

The spec describes the app roughly as it was in mid-November. These are the
points where it and the code disagree. Section 5 says what each one blocks.

| # | The spec says | The app today |
|---|---|---|
| C1 | DailyFAM's header has a Library button, top right | It has **Search friends** (a magnifying glass), added 11.24 (§692). The bookshelf left this header on 10.12 (§255) and is on the **Search** tab, top left |
| C2 | Search has no entry point on the first screen | Search is the large **centre button of the tab bar**, on every tab, DailyFAM included |
| C3 | myFAM's toggle is Mixes / Categories | It is **Explore / Playlists** since 11.24 (§691), Explore first. myFAM opens on Explore, unless the tab's dot says a playlist is new this morning |
| C4 | Explore was cut in November | The full-screen swipe version was (§499, 11.08). A **new Explore came back on 11.24** as myFAM's first page and is live on web and iPhone |
| C5 | Library may hold playlists or saved episodes | It holds neither. It is an A to Z of **episodes other listeners made**. Saved episodes and history are separate screens reached from yourFAM |
| C6 | Scores and stocks may or may not be on DailyFAM | They are in **two** places: a strip on DailyFAM and two rails on Explore |
| C7 | "Trending" ranks listens in the app | DailyFAM already has a rail called **Trending**, and it means world news, not FAM listens. The spec leaves that rail on home, so the app would have two different "Trending"s |
| C8 | Playlists may be called "mixes" on screen | Every listener-facing word is already "playlist" (§725, 12.01) |
| C9 | A brand-new account has no playlists | Sign-up turns the topics somebody picks into a first playlist, **"My topics"** (§696). Only somebody who picked none has zero |

---

## 2. The 14 answers

### 2.1 Stack and structure

There are **two clients to change**, and each phase has to be built twice.

- **Web:** one file, `static/index.html` (40,367 lines): plain HTML, CSS and
  JavaScript, no framework. A screen is `<section class="screen" id="screen-…">`.
  Navigation is `setTab`, `navigate` and `showScreen`; state is top-level
  variables, with some copies in `localStorage`.
- **iPhone:** SwiftUI in `ios/FAM/FAM/`. Tabs are `MainTabs` (`FAMApp.swift:303`),
  screens are in `Views/`, state is `AppModel.swift`, `Mixes.swift`, `Social.swift`.
  It is kept in step with the web by hand; `ios/FAM/PARITY.md` tracks it.
- **Backend:** FastAPI, `app.py`. Ranking is `topics.py`, playlists `mixes.py`,
  friends `social.py`, episodes `cache.py`. Both clients call `/api/…` over HTTP.
- **Names are swapped in code** `[names-swapped]`. This is the easiest mistake to
  make in this work:

| On screen | Web id | iPhone view | API |
|---|---|---|---|
| dailyFAM (home) | `screen-myfam` | `DailyView.swift` | `/api/myfam` |
| myFAM | `screen-playfam` | `MyFAMView.swift` | `/api/mixes`, `/api/categories/…` |
| Search | `screen-home` | `SearchView.swift` | |
| Library (A to Z) | `screen-myfamsearch` | `CatalogView.swift` | `/api/myfam/catalog` |
| Playlist | "mix" everywhere | "mix" everywhere | `/api/mixes` |

### 2.2 Navigation today

- **Tab bar:** dailyFAM, myFAM, Search (centre, no label), Messages, yourFAM.
  The app opens on dailyFAM.
- **DailyFAM header:** the wordmark, and Search friends (`#dailyFriendSearchBtn`,
  `index.html:6847`; `DailyView.swift`). Nothing else.
- **Into Search:** the centre tab; voice search and "hey FAM" also land there.
- **Into Library:** the bookshelf on Search only (`#myfamSearchBtn`,
  `index.html:6755`; `SearchView.swift:245`).
- **Into myFAM:** the tab; the playlists count on yourFAM; the morning
  notification (`/?mixes=1`); playlist links (`/m/…`, `/j/…`); Back from a playlist;
  the tour. All web routes go through `openPlayFAM` (`index.html:18909`) or
  `showPlayfamTab` (`:19328`).
- **Explore (D9).** The live one is myFAM's first page. Leftovers:
  - `screen-explorenew` / `openExploreNew` (`index.html:39559`): nothing in the app
    opens it. The iPhone never had it.
  - `/api/explore` and `/api/explorenew`: no current screen calls the first. Both
    must keep answering, because older installed clients may `[old-clients]`.

### 2.3 DailyFAM today, top to bottom

Web: `index.html:6833`, rails drawn by `renderMyFamFeed` (`:24597`). iPhone:
`DailyView.swift`.

| # | On screen | Drawn by (web / iPhone) | Data | Spec |
|---|---|---|---|---|
| 1 | No-connection card, when offline | `#offlineBar` / `OfflineBar` | on device | keep |
| 2 | **Friends' story faces** | `#myfamCircle` / `FacesRow` | `/api/circle` | keep (Q3) |
| 3 | **Pick up where you left off** | `#goDeeperBlock` / `PickUpBlock` | `/api/godeeper` | **remove** |
| 4 | **Your teams and stocks** (scores and prices) | `teamStripHTML` `:23377` / `TeamStrip` in `FollowParts.swift:277` | `teams`, `quotes` in `/api/myfam` | keep (D1) |
| 5 | Made for you ("Start here" for a new listener) | rail `from_history` / `RailRow` | `/api/myfam` | keep |
| 6 | Trending (world news) | rail `world_trending` | `/api/myfam` | keep (Q4) |
| 7 | **What you missed last week** | rail `missed` | `/api/myfam` | **remove** |
| 8 | **Most played episodes today** | rail `most_played` | `/api/myfam` | **remove** |
| 9 | **What your friends are listening to**, ending in "Find new friends" | rail `followers` | `/api/myfam` | **remove** |

All five rails are one list from the server (`topics.SECTIONS`, `topics.py:2368`),
eight cards each. Rows 2 to 4 draw nothing when they have nothing to show.

### 2.4 Data sources to keep

| Row | Function | Window today | Privacy today |
|---|---|---|---|
| Friends | `topics.rank_friends` (`topics.py:7668`) | 14 days | **Friends only** (each follows the other). Anybody in private mode is left out (`app._listening_shown`). The rail does not name who; the faces on a card do |
| Most played | `topics.rank_most_played` (`topics.py:6868`) | 24 hours | No names, only episodes |

Both can serve a 7-day top 10. The shared read behind them already covers 14 days
(`CROWD_SPAN`), so no new store is needed. The windows are constants today, so
Phase 2 adds a parameter. Two details:

- Both leave out what the listener has already heard. A ranked list should show
  everybody the same order, so Explore calls them without that filter.
- `rank_most_played` also picks the sample episodes on the sign-up and waitlist
  pages (`app._rank_welcome`). Its 24-hour behaviour must not change for them.

**Hiding the rows is not free on the server.** The rails share tiles and never
repeat one, and "What you missed" chooses *before* Made for you
(`topics.FILL_ORDER`, `topics.py:2356`). If the clients simply stop drawing the
rows, the best tiles they claimed vanish from home. Phase 1 needs the new clients
to tell the server which rails they draw. Installed clients must still get all five.

### 2.5 myFAM today

- **Explore** (first): Sports rail and Markets rail (`/api/explore/live`), a row of
  category chips (All plus the 8), then up to 60 story cards for the chip chosen
  (`/api/categories/episodes?sort=trending`), each with play and Add to playlist.
  A chosen category also has Play all and Follow.
  Web `drawCategoryPanel` (`:19668`); iPhone `CategoryViews.swift`.
- **Playlists** (second): the listener's playlists, "+ New playlist", then a search
  of other people's public playlists. Web `renderMixList` (`:19137`), iPhone
  `MyFAMView.swift`.
- **There is no separate Categories page.** It became Explore (§691). So D6's
  "unlink the Categories page" and D9's "remove the old Explore" are the same act:
  replacing what is on Explore now.
- **No swipe** between the two pages today.

### 2.6 Library today (D4)

Library (`/api/myfam/catalog`, `app.py:15274`) is episodes *other listeners* made,
A to Z, with a search. No playlists, saved episodes, history or in-progress
episodes. The rest live here:

| What | Where |
|---|---|
| Saved episodes | "Saved for Later" on yourFAM, and in Settings (`screen-saved`, `/api/saved`) |
| Two weeks of listening | "Listening history" in Settings (`screen-history`, `/api/history`) |
| **Part-heard episodes** | **Only "Pick up where you left off"** (`/api/godeeper`, table `progress` in `saved.py`), for 24 hours |

So D4's condition is literally met (Library holds something other than playlists),
but its default would put a link called "Saved episodes" on a list of strangers'
episodes. See Q6. Removing "Pick up" also removes the only place that offers to
carry on a half-heard episode: replaying it from history starts at the beginning.
The data stays.

### 2.7 Playlists (D10, D11)

- **Stored** in table `mixes` (`mixes.py:737`), members of shared ones in
  `mix_members`. `/api/mixes` (`app.py:11007`) lists them oldest first, then joined.
- **Called** "playlist" everywhere on screen. A search of both clients' visible
  strings and the server's error messages found no leftover "mix".
- **Artwork:** the listener's own cover, else today's lead picture, else a folder.
  Web `coverOf`, iPhone `MixArt`. A top-4 tile can reuse them.
- **Play counts: none.** The only record is `mixes.played_at`, the *last* time an
  episode of it was played, by any member of a shared playlist. Listens and history
  do not say which playlist they came from. **D11 cannot be built from what exists**
  (Q2).
- **Making a playlist is a paid feature** when plans are enforced
  (`entitlements.py:336`). D2's "Create playlist" tile should open the existing New
  playlist screen, so the existing refusal still applies.

### 2.8 Scores and stocks (D1)

| Where | Component | Shows |
|---|---|---|
| DailyFAM, row 4 | `teamStripHTML` / `TeamStrip` | Only teams and stocks the listener follows. Absent if none |
| Explore, top | `drawLiveRails` (`:23660`) / `ExploreLiveRails` (`LiveCards.swift:714`) | Sports then Markets: the listener's own first, then popular ones to follow, with a league picker and a search |

Both are reusable. Building D1's default means moving Explore's two rails to the
top of Playlists and leaving DailyFAM's strip alone. Both read memory only and cost
nothing per view `[sweep-on-demand]`. The line "Market data powered by Tiingo" must
move with them `[tiingo-credit]`.

### 2.9 Listens (D13)

- A **play** is written when audio starts (`events`, `app.py:19269`): who, the
  question, when.
- A **listen** is stricter `[heard-not-tapped]`: 30 seconds, or 30% of a shorter
  episode, or a finish, checked against the server's clock
  (`topics.counts_as_heard`, `topics.py:287`; table `heard_listens`).
- It links user, episode and time, and is already counted once per person, people
  before repeat plays (`_by_listens`). That is D13's rule.
- Not counted: guests, and private searches.
- Small difference: today's last tie-break is the most recent *listen*, and the
  spec wants the most recent *story*.

### 2.10 Story identity (D14)

**Episodes are shared, so there is no blocker.** One cached episode serves every
listener who asks the same question, and rankings already group by that question
(`topics._norm_question`). Every kept episode has an id (`cache.episode_id`), so
"play this story" is a replay of that exact episode. Limits:

- Two differently worded questions about one event are two entries.
- Go Deeper follow-ups and episodes from an attached file are not shared, and stay
  out. The "Trending in X" topic in a playlist is picked per listener (§914).
- A story is playable while it is kept, **normally 7 days** from its research, the
  same length as the window. Day-7 listens can point at an episode already gone.
- The friends and most-played functions only find episodes kept at the 1.5-minute
  browse length. A search made at 3 minutes would not rank unless Phase 2 looks
  the episode up at any length.

### 2.11 Categories

- **Source:** the 8 top-level categories are `topics.TAG_LABELS` (`topics.py:733`),
  served in that order by `/api/categories` (`app.py:15928`): Sport, Business,
  Money & markets, Technology, Science, Health & mind, Culture, World. Below them
  are 681 subcategories on a fresh install, more in production.
- With "top-level" read as those 8, the dropdown has 10 options.
- Every kept episode is filed under one category and everything above it
  (`app._filed_under`), so a top 10 per category needs no new filing.
- `/api/categories/episodes` is **not** the spec's ranking: it counts all plays ever
  plus playlist follows, not listeners in 7 days.
- No open branch changes the tree.

### 2.12 Friends

- Table `follows` (`social.py:452`). A **friend** is somebody who follows you back,
  worked out on read (`social.friends`). A one-way follow is a friend request.
- **Hidden activity:** private mode in Settings (`preferences.private_mode`),
  already respected by the friends row. Blocking somebody ends the follow both
  ways, so they leave the friends list too.
- **Find friends:** `openFriends` (`index.html:29309`) / the Friends screen.

### 2.13 Conventions

- **Tests:** `./dev.sh check` runs about 630 pytest files, script and style checks,
  and browser smoke tests. About 25 test and tool files name the parts this work changes.
  iOS compiles on every push (`.github/workflows/ios.yml`).
- **Design:** colours, type and motion are shared variables (`:root` in
  `index.html`; `Theme.swift`, `Motion.swift`). There is **no shared dropdown**
  component; the closest are the action sheet and Explore's league picker.
- **Tap size:** the web header button is 34 px, below the spec's 44. The iPhone's
  is 44.
- **Analytics:** none, and `pages/privacy.html` says so. `/api/event` is the taste
  log and changes what people are recommended, so it must not carry button taps.
  By the spec's own rule, analytics is skipped.
- **The tour** names Explore and "Your playlists" in the old order, on both clients.
- **Rules to amend.** This project keeps the owner's earlier decisions as rules, and
  each phase must record its change beside the ones it reverses: `[your-categories]`,
  `[explore-live-rails]`, `[three-surfaces]`, `[pick-up-rail]`, `[missed-rail]`,
  `[friends-vibes-first]`, `[two-crowd-rows]`, `[mfy-topics]` ("no new rails, ever").

### 2.14 Conflicts with open branches

| Branch | Touches |
|---|---|
| `claude/dazzling-shannon-71epd1` ([PR 573](https://github.com/tjweingart-byte/fam/pull/573), voice packets 5 and 6) | 4 lines of `app.py`, the writer. Low risk |
| `claude/modest-ride-z446j2` (voice quality, not merged) | Docs and the built preview only |

573 is the only open PR. Every other branch from the last week is already in `Main`.
The likely conflict is `static/index.html` with whatever starts next.

---

## 3. Mapping: spec to files

| Spec item | Web (`static/index.html`) | iPhone (`ios/FAM/FAM/`) | Server |
|---|---|---|---|
| 3.1 header search | `#dailyFriendSearchBtn` | `Views/DailyView.swift` | none |
| 3.1 top-4 square | new block in `#screen-myfam`; reuses `coverOf`, `openMix`, `openNewMix` | `Views/DailyView.swift`; reuses `MixArt`, `MixRoute` | `mixes.py`, `app.py` (order, play log) |
| 3.1 "See all playlists" | `openPlayFAM("mixes")` | `Views/DailyView.swift`, `FAMApp.swift` | none |
| 3.1 remove 4 rows | `renderMyFamFeed`, `#goDeeperBlock`, `loadGoDeeper` | `Views/DailyView.swift`, `AppModel.swift` | `topics.py` and `app.py` (which rails are drawn) |
| 3.2 Playlists first, swipe | `.pf-tabs`, `openPlayFAM`, `showPlayfamTab`, the tour | `Views/MyFAMView.swift`, `Views/CategoryViews.swift`, `Tour.swift` | none |
| 3.2 scores and stocks | `#liveRails`, `drawLiveRails` | `Views/LiveCards.swift`, `Views/MyFAMView.swift` | none (`/api/explore/live`) |
| 3.3 Explore dropdown and lists | replaces `#catChips` and `#catPanel` | `Views/CategoryViews.swift` | new read endpoint in `app.py`, rankings in `topics.py` |

Also in every phase: tests, `PARITY.md`, `PROBLEMS.md`, the rules in 2.13, and the
built preview.

---

## 4. Section 4's decisions, after the audit

| ID | Result |
|---|---|
| D1 | Default works. DailyFAM keeps its strip; Explore's rails move to Playlists |
| D2 | Default works. A new account usually has 1 playlist, so it sees that and a "Create playlist" tile |
| D3 | Default works |
| D4 | **Default does not fit.** Q6 |
| D5 | Already true. There is no myFAM Feed screen or link |
| D6 | Already true in name. The real change is replacing today's Explore. Q5 |
| D7 | Possible, but the scores rows scroll sideways too. A swipe that starts on one must move the row, not the page |
| D8 | Default works. The league picker already resets on each launch |
| D9 | Reported in 2.2. No tab bar change needed |
| D10 | Already done across the app |
| D11 | **Cannot be built as written.** Q2 |
| D12 | Default works (`openMix`) |
| D13 | Default works on the existing listen. Window constant to add |
| D14 | Resolved: rank by the shared question, replay the kept episode by its id |

---

## 5. What blocks or changes a later phase

**Blocks Phase 1**

- **Q1. Which button does header search replace?** There is no Library button to
  replace. Following the spec removes Search friends, which the owner asked for on
  11.24, and adds a second way into a Search that is already the centre button on the
  same screen. The "Find new friends" button also leaves home with the friends row,
  so home would have no way to find friends.
  *Recommendation: leave the header as it is.*
- **Q2. What orders the top 4 until play counts exist?**
  *Recommendation: start recording each playlist play in Phase 1, and order by most
  recently played until there are 30 days of counts.*
- **Q3. Do the friends' story faces stay above the square?** The spec says playlists
  come first and other rows go beneath, which moves the faces down. The faces have
  been first by the owner's direction (`[friends-vibes-first]`).
  *Recommendation: follow the spec, playlists first.*

**Blocks Phase 2**

- **Q4. What does "Trending" mean?** Explore's would be FAM's own listens; the rail
  staying on DailyFAM is world news. The spec's fallback would also mix news into a
  list ranked by listens, against `[two-crowd-rows]`.
  *Recommendation: call Explore's list "Most played on FAM", keep "Trending" for the
  news, and show a short list rather than fill it.*

**Blocks Phase 3**

- **Q5. Is today's Explore meant to go?** The new page removes the All feed, the rest
  of the up to 60 cards per category, following a category, Play all, and Add to
  playlist on each card. It was built from the owner's own mock a month ago.
  *Recommendation: go ahead with the spec, once this is confirmed as intended.*
- **Q6. The "Saved episodes" link.**
  *Recommendation: do not build it. Saved for Later is already on yourFAM. Decide
  separately whether half-heard episodes need a new home.*

**Changes how the work ships**

- **Both clients.** Brady's checks happen in an app, so each phase needs an iPhone
  build from the integration branch as well as the web.
- **Branches.** The repo already runs feature branch, then `staging`, then `Main`
  (`[staging-flow]`). `redesign/screen-reorg` would branch from `Main` and go through
  `staging` once, after Phase 4. *TJ to confirm.*
- **Installed apps.** iPhone 1.0.0 is a supported release. Every field it reads must
  stay, including all five rails.
- **The spec itself is not in the repo.** Later sessions start from a fresh copy, so
  it should be committed beside this file before Phase 1.
