# Product: where FAM is going and what an episode is

> Moved verbatim from `CLAUDE.md` (2026-09-28, PROBLEMS.md §168). `CLAUDE.md`
> keeps one line per rule and loads every session; this file keeps the
> reasoning and history and is read on demand. Each rule starts at a
> `<!-- rule:ID -->` marker, and `CLAUDE.md` cites the same ID in brackets -
> `grep -n 'rule:ID' docs/claude/*.md` jumps to it.
> `tests/test_claude_md.py` fails if the two sets of IDs ever disagree.

<!-- rule:social-information -->
## What FAM is, above all else

**FAM is social information, not social media.** *(The owner, 04/10,
PROBLEMS.md §199, "above all else".)* The problem it answers is not access -
the information is all out there - but that keeping up with it takes work
(searching, reading articles, scrolling feeds, an hour-long podcast for the
ten minutes you care about), so people accept they will miss things and then
stand on the outside of the next morning's conversation. Having access to
information and actually knowing something are two different things. FAM
turns the things a listener cares about into personalized audio stories, when
they want them and for however long they have, so they spend less time trying
to keep up and more time being part of the conversation - and have one more
thing to connect with someone over. It is not about consuming more
information: it makes the information already around us easier to
understand, remember and bring back into the real world. The origin: a
podcast company deciding which stories became episodes, and the question of
why a listener should wait for someone else to decide. Copy, onboarding and
features should be judged against this frame; the waitlist page's "What is
FAM" section tells it in full (`static/waitlist.html`).

> **Current:** the owner's clearest statement of the frame is **the FAM
> Doctrine** (§246, `docs/doctrine/`): three problems - what you know is
> shaped by what you're shown; information is built for eyes, not ears; the
> interests of the people around you are invisible - compound into one,
> **information isolation**, and social information is its cure. The
> waitlist's "What is FAM" told the doctrine in its own words until §698;
> the homepage now states each problem in a line with its answer under it
> (the owner, 11.26: the long telling "is wordy and doesn't pop enough").
> Still judge copy against the doctrine.

<!-- rule:three-surfaces -->
> **Current (PROBLEMS.md §1045, the owner's landing page plan, `docs/dailyfam-landing-plan.md`):** the order below stands, but on the web "Your playlists" is now **the shortcut grid**: chips with today's date, then small tiles. The followed categories share it since §1046 (`rule:your-categories`), and a door to searchFAM stands between it and the strip since §1047 (`rule:search-bar`). Both clients since §1048, which also makes the rails' headings 17 (20 before) and their cards 160 wide (176, §831) on DailyFAM: "That is good, make the heading font smaller and the tiles all shrunk down a little".
> **Current (PROBLEMS.md §998, the owner's screen reorganization):** DailyFAM (`screen-myfam`) is, top to bottom: the friends' stories, **Your playlists** (`rule:home-playlists`), the followed teams' and stocks' strip, Made for you, Trending. "What you missed last week", "Most played episodes today", the friends' rail and Pick up are off the page on both clients.
> **Current (PROBLEMS.md §499, the owner's 11.3 packet):** Explore is out of the app: "it is a complete afterthought and not one of the main value adds of the platform. It just doesn't add anything and operates completely differently from the rest of the platform." The surfaces are searchFAM, myFAM and DailyFAM. Everything below about Explore's feeds is history; `/api/explore?feed=` still answers an installed client (`old-clients`).
> **Current (PROBLEMS.md §255, the owner 10.12):** Explore deals what a dropdown under its wordmark picks - Made for you, Trending (that rail's already-cached tiles, in its order), Most recent (every surface's cached episodes, newest first), What people are searching (other listeners' *searched* episodes, the old feed and the default) or Explore (the whole cached catalogue, shuffled). Made for you, Trending and Most recent run out into the shuffled catalogue. Every feed is `/api/explore?feed=`, the shared cache only, `cached_only`, never your own; "searched only" now holds for What people are searching alone.
## Where this is going

Three surfaces, all backed by generated audio:

1. **searchFAM** — ask anything, hear a briefing of a chosen length. *Working
   today.* This is the only surface that fully works.
   *Since §151 it can be asked by voice*: a mic under the box opens a screen
   that shows the words as they are heard. *Since §159, at the owner's
   direction*, stopping brings up a centred **Search now** that fills over
   five seconds and searches when full, with an X beside it that stops the
   count - speech ending starts a visible, refusable countdown, never a
   silent search. *Since §165 the heard words are editable in place* -
   tapping them stops the microphone and the count, and Search now sends the
   corrected words. Since §158 saying "hey FAM"
   or "what's up FAM" opens that screen from any tab (off until turned on in
   Settings, since it keeps the microphone open).
   > **Current:** the mic sits on the box's own line beside attach, the same
   > size *(§182, 10.1 packet)*.
2. **myFAM** — a browse page of trending / recommended / for-you episodes.
   Tapping a tile generates and plays that episode. *Finished (§102): four
   rails over two shared inventories - the evergreen bank and a live story
   pool refreshed in the background once for everybody. A fifth rail, **What
   you missed last week**, replaced the weekly recap popup.*
2b. **DailyFAM** (was playFAM) — named daily mixes. A mix holds topic ids or
   questions the listener typed, never audio, so it is fresh every morning.
   *Since §137 it **follows subjects**: catalogue entries (`f:nfl`), each
   optionally narrowed to one specific (`f:nfl~Eagles`), each specific its
   own briefing, and every play asks for that day's edition by date
   (`mixes.daily_prompt`). A mix has a name screen, a square cover and
   recommended subjects under it. Since §140 it is also where **other
   listeners' public mixes** are found - a search bar by mix name, topic or
   owner - and a (+) on anybody else's mix adds a copy to your own; a mix
   is shared whole from its ⋯ menu.* **Since §143 every DailyFAM episode is
   written in the background before it is tapped**: a daily edition
   (`daily_edition.py`, 05:00 Eastern) writes one episode per distinct
   subject across every mix, with EI on each, and a mix saved between
   editions is written at once. *A typed subject may be a kind of thing
   ("founders lesson of the day") rather than news, and each edition is told
   its earlier editions' titles so it is a new one (§149).* The server owns the date and the length a
   tap sends (`/api/mixes` serves `prompt` and `minutes`), so a tap is a
   cache hit.
3. **explore** (was dailyFAM) — a vertical feed of episodes *other listeners
   have already generated*. It never writes a script: cards come from the
   shared cache and playing one sends `cached_only`, which the pipeline
   refuses to satisfy by generating. **And other listeners' only** — the cache
   records who first generated each entry (`scripts.author`, stamped from
   `_listener(request)`) and `recent(exclude_author=...)` keeps a listener's
   own episodes off their own feed. See the settled constraint below for why
   that id is nowhere near the cache key. **And searched episodes only**
   *(§147)*: `scripts.origin` records which surface wrote each entry, and a
   myFAM tile, a DailyFAM edition, a Trending episode or a warmed guess is
   never on Explore.

   > **Current:** since §181 Explore is not on the tab bar. Since §203 (the
   > 10.5 packet) the "What users are searching" rail is gone: Explore is
   > reached from the exploreFAM pill beside Made for you and on search's
   > top right; Messages has its tab.

<!-- rule:interface-181 -->
> **Current (PROBLEMS.md §255, recorded in §969):** the bookshelf that opens the A-Z of others' cached episodes left myFAM's header for search's top left (`#myfamSearchBtn` on `screen-home`; iOS `SearchView`). Messages is still a tab, and the player's (+) still adds the episode's topic to a mix.
> **Current (PROBLEMS.md §735):** the app's sign-up no longer rotates the three samples: its front door is the two doors (`two-doors`), whose Round 2 design has none. The samples still play on the website's landing and status pages (rule `waitlist-gate`), and `/api/welcome` is unchanged; the old `#screen-welcome` is left in the markup for the owner to decide on.
**The 9.30 interface packet (§181), at the owner's direction.** The sign-up
screen says "Listen to anything you want to know about" and rotates today's
three most-played episodes, kept audio only (`/api/welcome`), each playable
there. myFAM's header button is **search within myFAM**: what is typed finds
the cached episodes other listeners made that are most like it
(`/api/myfam/search`, `cache.rank_similar`, replay only); the "Search FAM"
bar is gone from myFAM. Messages is a tab, in Explore's old place, and
carries the unread count. Explore is the "What users are searching" rail
under Made for you (> **Current:** §203 removed the rail; the exploreFAM
pill beside Made for you replaced it, see [explore-reel]). The player's (+) (top right; sources moved top left)
adds the episode's **topic** - a followed subject from
`topics.episode_subject`, else its title typed - to a DailyFAM mix, or to a
new one (`/api/episode/topic`).

myFAM and dailyFAM are **personalised**, driven by a per-user model that updates
as they interact with the app.

<!-- rule:two-doors -->
> **Current (PROBLEMS.md §959, signup-streamlining-spec.md phase 2, D3-D8), on the iPhone:** **one header on every first-run screen** (`FirstRunHeader`: the door's topics and account, "Who are you?", the signed-in topics, the welcome screen): back top left, the run's bars and "STEP n OF m" in the middle - counted from `DoorModel`'s list of steps, so a let-in member's "Who are you?" says 1 of 2, not 2 of 3 - and top right **forward** when the step may go on (the big button by another route: the same checks, the same save; it takes Skip's place), else Skip where the step has one, else nothing; never greyed (`no-dead-controls`). The big button stays (D5). **Edge swipes** run back (leading) and forward (trailing) under the same conditions, from 18 pt strips under the header so the tray, the place list and the wheels keep their drags; off while a save is in flight. Back never returns to a step that made something (the account, a sign-in): "Who are you?" is the first signed-in step on every run and has **no back**, and its foot says who is signed in with **"Not you? Log out"**. The signed-in topics go back to "Who are you?" (its saved answers shown; a date of birth once answered is not asked again); the welcome screen goes back to the run's last step (the topics, which are read again from what was saved; "Who are you?" for a fresh download). Back is the push reversed; Reduce Motion fades; a double tap or swipe never moves twice (`FirstRunPace`). The web's door gains forward (`#obFwd`), no swipe.
> **Current (PROBLEMS.md §922, the owner 12.16, beta-invite-onboarding-spec.md phase 2), on the iPhone:** the promise page's first button is **Continue with Apple**, with **Log in with email** under it (the password stays, the owner 12.16); Get Started and I Have an Invite are links beneath them, no longer the biggest button (§744's second account). **Free ears are no step of any flow** (fresh: topics, account, Who are you?; invite: account, Who are you?, topics; member: Who are you?, topics): after the topics comes a **welcome screen** (`EntryStep.welcome`, `FirstBriefView`) with the inviter, a friend already (`/api/entry/welcome` connects a pair the claim left unjoined, never one either side has unfollowed), and **one play button** for the first brief - the inviter's latest kept listen, or the day's top story when they are in private mode or have none (the owner 12.16) - which waits for the tap (§686). Owed Terms and date-of-birth cards come before it. "When do you have a free ear?" follows the **first episode heard** (85%), once the player is closed (`FreeEarsSheet`), and the tour after it. An account in line with no inviter is offered an **invite code screen** once (`InviteCodeScreen`, `/api/waitlist/invite`), the waitlist as the other choice. The web's door is unchanged by this note: its free ears and alerts are still steps before the account.
> **Current (PROBLEMS.md §919, the owner 12.16, beta-invite-onboarding-spec.md phase 1):** **Sign in with Apple is offered on the web, on the invite page only** (`/invite/<code>`, `static/invite.html`), narrowing "no Apple or Google on the web" below: the owner chose "Add Apple on web". It is drawn only when the website's Services ID is set (`APPLE_WEB_SERVICES_ID`), is one of `APPLE_CLIENT_IDS`, and the verifier can run (`app._apple_web`) - never a button that fails when pressed. Google stays off the web, and the app's own door (`/app`) is unchanged. An invite link is now that page (`app._invite_link`), gate on or off: claiming there puts the person in line while the waitlist runs (a friend's invite never lets anyone in, the owner 12.16) and is the app's own sign-up once it is off; `/app?invite=` and `/waitlist?referralCode=` links already sent still work.
> **Current (PROBLEMS.md §896, docs/picker-icons.md):** in the topics picker every subject wears a drawing of its own, **chosen by the server** (`subject_icons.py`; `/api/follow/tree` carries `icon` on each entry): its own name (every heading of both vocabularies named by hand), whole-word patterns (on Sports a sport's words only - a team's nickname is not its subject), else its parent's (a company its industry, a country its continent's map), else its tab's. A test walks both trees. Drawings are one set (Lucide, ISC, and FAM's own at the same 1.6 stroke; regions a lens on Natural Earth's map); each tab tints its boxes (> **Current (§897):** no box and no tint - a drawing is grey until picked and drawn in the FAM gradient, copper to rose to violet, once picked; no dot; a team's logo and the Sports circles keep their colours in both states); rows on a tab carry no tab label; where some rows open, the rest keep the arrow's room so the + stands in one column (the arrow only where there is something under it); the + is a ring, copper with a tick when picked, and pops unless motion is reduced. Both clients.
> **Current (PROBLEMS.md §926, docs/icon-audit.md):** the category audit. `subject_icons.NAMED` is the one place a category's drawing is chosen, and every category and subtopic of both fixed trees (seed and production) and the onboarding catalogue is named there; only the children of `HOLDS_NAMED_THINGS` headings (teams, companies, places) inherit, after their logo. The catalogue's `icon` equals it (a test) and `/api/follow/tree` carries it as `icons`, so the door no longer guesses a catalogue label from its word list (Technology was the news card). The grid (`apps`) is no category's; the card (`news`) only News's. Siblings differ but for a commented allowlist. Selection rules sit at `NAMED`; the guard is `tests/test_icon_assignments.py`. 126 more Lucide glyphs vendored, same stroke.
**Two doors (§735, the owner's Round 2 deck and its motion spec).** The app
signed out opens on flow 01, a fresh download: an opening (the wordmark,
"Serving you curiosity"), the promise (Get Started, I Have an Invite, Log In),
then four steps - **pick topics** (one list with tabs and a search; each pick
flies into the tray), **free ears** (the moments they listen; the daily
reminder goes at the first), **alerts** (a lock screen drawn from their
picks; only where this browser can be told), **the account** (email, a
password, a phone if they like, the Terms - the app's own sign-up, the owner
12.2) and **Who are you?** (name, @handle, photo, place: the Edit profile
form, lent to the step) - into dailyFAM. An invite link (`/app?invite=`)
opens flow 06: the inviter, the account, Who are you?, their topics already
picked, free ears, alerts. An account that never finished the first run gets
Who are you? (unless it is set up) and the steps from topics on. One shell
(`Onboarding`, `#screen-ob`): the header and dock never move, only the
stage. The account and the profile have no Skip, so nobody reaches dailyFAM
without an account and a name. Nothing is drawn that would have nothing behind
it: no texted code, no Apple or Google on the web, no count of friends, no notification of a
kind FAM does not send, no "popular" list that fewer than three accounts
follow. While the waitlist runs, joining stays the website's (`waitlist-gate`).
> **Current (PROBLEMS.md §743):** joining stays **in the app** while the
> waitlist runs: the door is the account step alone, an invite's code is
> its referral, and the account in line sees its place on the app's own
> waitlist screen (`waitlist-gate`).

<!-- rule:matchup-page -->
> **Current (PROBLEMS.md §1026, the owner's December packet: "This is how it should be displayed for all sports when you click on 'hear story' from the score page"):** its play button has one wait for every sport: the two logos on the card, "Home vs Away" in full and in that order, "Getting your episode ready"; no picture, painting, rail name or friends. A side with no logo is its short name.

**A game card opens its matchup page (§865, the owner 12.11.26, picking
option 9 of the deck of ten: "This should have the teams records, the odds
and the betting line of the game, and it should have player stats
underneath", with screenshots of a basketball, football, soccer and hockey
game page).** A tap on a game card - Explore's Sports rail or DailyFAM's
teams strip - opens `screen-matchup`, not the "Hear an episode about..."
sheet; a price card still asks with the sheet. The page: both sides (away
left, home right, as the card draws them) with logo, abbreviation and the
league table's record; the time, or the score once it starts; the betting
line, Polymarket's spread, favourite's chance and total, **only while the
game has not started** (`rule:forecast-beside`); one play button whose words
follow the game's phase ("Hear the preview", "Hear the game so far", "Hear
how it ended") - the old sheet's question, so nothing is written before it
is pressed; then, per sport, season leaders (basketball: points, rebounds,
assists per game; football: passing, rushing, receiving yards; hockey:
points, goals, assists, each with ESPN's sub-line - "8 G, 32 A", "7 PPG,
108 S", "17 PPA, 2 +/-" - from the leader's own season line, §912), soccer's top three scorers and assisters, and team
stats drawn as bars. **The figures are read on the sports sweep's clock,
never by the page** (`rule:sweep-on-demand`): `matchup.refresh` beside the
odds, each team at most every six hours, inside the minute's listener
reserve; `/api/live/matchup` reads memory only. A row neither side has is
left out, a side without a figure shows a blank, and figures older than 36
hours are withheld. Nothing on the page is evidence for an episode.
> **Current (PROBLEMS.md §866, the owner 12.11.26):** baseball's page leads
> with **the game's starting pitchers**, each with his ERA and won-lost
> record (BALLDONTLIE's `lineups`, which name a probable pitcher one to two
> hours before the first pitch: asked only before the game, at most every
> 30 minutes until both are named), then the batting average, home run,
> ERA and RBI leaders (average and ERA only among qualifiers), then team
> stats.
> **Current (PROBLEMS.md §871, the owner 12.11.26):** NFL sacks and
> tackles (summed per game, shown only once every finished game is in)
> and hockey's goaltenders table.
> **Current (PROBLEMS.md §893, the owner 12.14.26):** hockey's leaders
> and goaltenders are summed from the box scores once every finished game
> is in, and a game under way or over leads with **the starting goalies**,
> each with his season save percentage and games played; nothing names a
> starter before the puck drops.

> **Current (PROBLEMS.md §913, the owner 12.14.26: "The sports tiles are
> far too big. They should be much thinner, and when the game is live it
> should replace the start Time with just 'Q2: 10:53' ... the score
> shouldn't change the size of the tiles", then "Build option 4" of six):**
> **the game card itself is logos with a centre clock**, one height (64)
> and width (240) in every state on both clients, no line drawn empty: each side's logo with its short name under it,
> and between them one big line - the start time, then the score - over
> one small line - the live clock in coral, or Final; never "Today" (a
> later day is said beside the time). A card without prices draws its
> logos and score larger in the same height. The
> clock is `card.clock`, shortened once on the server
> (`balldontlie_scores.short_clock`: the part of the game first, "Q2
> 10:53", "H1 14:58", "End P2", "Half"); `detail` stays for installed
> clients. Google's "DAL vs SEA" top line and the league left the card's
> face. Before kickoff Polymarket's prices are on it (the owner: "The
> moneyline for each team should be under the logo, and in the middle ...
> the over/under for the game and the spread"): each side's moneyline
> under its name (`game_odds.moneyline`, converted from Polymarket's
> chance), the spread and total under the day, "POLYMARKET" under those;
> every line held empty in other states. A reading past 15 minutes keeps only
> its period ("Q2").

> **Current (PROBLEMS.md §887, the owner 12.13.26: "Build option 2" of the
> deck of ten for the price card's popup, "It looks terrible right now"):**
> **a price card opens its stock page** (`screen-stock`, iOS `StockView`),
> not the sheet: ticker, name, price and the day's move as the card says
> them; a month of daily closes as a line, ending at the shown price; the
> day's range; open, previous close, high, low, volume; one button, "Hear
> what moved <name>" - nothing is written before it is pressed; Tiingo's
> credit. The day's figures ride the markets sweep's one IEX request; the
> closes are read **inside that sweep**, once a day per followed company,
> at most `STOCK_HISTORY_PER_SWEEP` (8) a sweep under the shared ration
> (`rule:sweep-on-demand`); `/api/live/stock` reads memory only, and a
> chart not read yet says it comes with the next markets read. "A price
> card still asks with the sheet" above is history.

> **Current (PROBLEMS.md §892, the owner 12.14.26: "Build option 1" of six -
> "choose to see the last day, week, month, or 6 months", "drag along the
> stock chart ... see the price at a given time", "price on the left and
> time on the right"):** the chart has **1D / 1W / 1M / 6M pills**, a price
> axis on the left and times along the bottom; dragging moves a dot whose
> bubble says the time and price, and the header becomes the price at the
> dot with its move from the range's start (the day's from the previous
> close). A range the server has not read is not offered. The closes request
> now reaches six months (`tiingo.HISTORY_DAYS`, the same one request); the
> day and week come from **one IEX request a company for a week of
> five-minute bars** (`tiingo.intraday_prices`), read inside the sweep only
> when the sweep's own price is more than a quarter hour past the line
> (`live_sources.intraday_due`) - about five a trading day per followed
> company, none at weekends - and counted in the same
> `STOCK_HISTORY_PER_SWEEP` cap and ration. The day and week are offered
> only while the line reaches the session of the price shown. `closes`
> stays the month for older clients; `ranges` is new. §887's "an intraday
> line was considered and refused" is history.

<!-- rule:tour -->
**A tour, once, after sign-up (§594, the owner's ask: "walk them through all of
the features, flow smoothly, and be skippable at any time").** `Tour` in
`static/index.html`. `finishIntro` marks it owed (`tour: "owed"` on the device,
so a reload before it begins still gets it) and it starts once the screen is
clear: the sign-in hand-off has played, no Terms, activation step or sheet is
up, and a tab root is showing.
> **Current (PROBLEMS.md §1000):** the two myFAM cards are Playlists, then Explore, as the pages now stand.
> **Current (PROBLEMS.md §608, the owner 11.14: "this seems long"):** seven
> cards, one sentence each - a welcome (the logo), dailyFAM's rails, friends'
> vibes (passed over when there are none), searchFAM's bar (mic and attach
> named in it), myFAM's Mixes tab, its Categories tab, and the yourFAM tab
> (Messages named in it), whose button is "Start listening". The player card
> (a drawing, since nothing plays yet), Length/Voice/Private, the episode
> library and the closing "You're all set" are gone; the library at the
> owner's word ("do categories instead").

A spotlight round each real control and a card saying what it is. What it keeps to:
* **Skip on every card** and Escape; a skip is remembered exactly like a finish
  (`tour: "done"` here, `tour_done` on the account via `/api/preferences`), so
  it never comes back by itself. Settings' "Take the tour" starts it over.
* **Never on top of something else**: a sheet or modal opening part-way pauses
  it, and it comes back on the same step.
* **Motion** (rule `motion`): the screen is switched first, the hole glides in
  380 ms, the card swaps in 220 ms; reduced motion jumps and fades only.
* It moves between tab roots only, so a minimised episode keeps playing.
* **Existing accounts get it once too** (§595, the owner's word: "show it to
  existing users once too"): `Tour.offerOnce`, on opening the app or signing
  in, asks `/api/preferences` once per device and offers it while
  `tour_done` is false; the account's "done" is then kept on the device.
`tools/smoke_preview.py` drives it; `tests/test_tour_594.py` holds the flag.
* **The iPhone app has the same tour** (§605, `ios/FAM/FAM/Tour.swift`): the
  same steps and words, the same flag, owed/offered/forgotten the same
  way; its differences are listed in `ios/FAM/PARITY.md`, and
  `tests/test_ios_app_contract.py` pins its steps to the web's `STEPS`.

<!-- rule:explore-reel -->
> **Current (PROBLEMS.md §499, the owner's 11.3 packet): exploreFAM is out of the app entirely.** The reel screen, its pill on search's top right and beside Made for you, search's right-to-left swipe, the feed dropdown, "Interested?", the reel's Go Deeper and the comments sheet are all deleted from `static/index.html`, with their script and styles. A category, which opened the reel since §253, plays in the ordinary player (`your-categories`). The server keeps `/api/explore`, the comment endpoints and their tables, because a phone that has not updated still calls them (`old-clients`); nothing in the current page reaches them. "No dislike anywhere" still holds. Bringing any of it back is the owner's call.

> **Current (PROBLEMS.md §363, the owner 10.31):** the feed dropdown's first choice is **All** - every other feed (Made for you, Trending, What people are searching, Most recent, the catalogue) in one shuffled deal, an equal share of each, one card per episode (`app._explore_all_entries`); still the shared cache only.

> **Current (PROBLEMS.md §255):** the back arrow top left is the Home logo (DailyFAM's house), and the feed dropdown sits under the wordmark (see `three-surfaces`).
**Explore is a reel, with comments (§203, the 10.5 packet), at the owner's
direction.** The episode's picture fills the page (`/api/episode/card`,
the player's); its title sits bottom left where a reel puts the account;
like, comment, vibe (FAM's repost), share and save run down the right;
the player's ⋯ is top right; **there is no dislike anywhere in the app**
(the owner, after §203 - `/api/rate` still takes -1 from installed clients);
captions slide up from the bottom. The ±15 and the draggable bar stay
(`transport`), small. **Comments** are keyed `(query, minutes)` like vibes
and thumbs, so everyone who hears an episode reads one thread: read by
anyone, written and liked only with an account (`account-gates-kept`);
replies one level deep, filed under the top comment; slurs removed as in
an episode (`content_filter.scrub`), swearing kept; no `user_id` in a
response (`mine` says it); account deletion takes them, their replies and
likes. Its way in is the exploreFAM pill - wordmark and arrow - on
search's top right and level with Made for you.

<!-- rule:private-search -->
> **Current (PROBLEMS.md §690, the owner's 11.24 packet):** "Make 'private search' more understandable. We know what it means, but someone who doesn't might not know." The button is a lock **with the word "Private" on it** - the owner the same day, told the lock had been left bare: "add the word Private on the lock too", reversing §637's wordless button (its unrepainted page and missing paragraph stand). **The first time it is tapped on a device, a sheet says what closing it does** - not saved to your history, never shown to friends or other listeners, doesn't change what FAM recommends, on until the lock is tapped again - and only its own row, "Turn on Private search", turns it on (`tapPrivateLock`, `fam.privateExplained` on the device; the iPhone's `SearchView.tapPrivateLock`). After that the lock is one tap either way, with the toast; turning it off never asks, and Settings' switch is unchanged.
> **Current (PROBLEMS.md §637, the owner's 11.16 notes):** "less aggressive and extreme. Just a simple lock button." **Private is a lock**: a round button beside Length and Voice, an open padlock while off, closed and copper while on. The search page **no longer goes charcoal**, nothing falls like a blind (§298), and the paragraph under the bubbles is gone; a toast says what it does. Everything about what private *means* - on until off, Go Deeper included, no play, history or author - is unchanged. "Goes charcoal" below is superseded.
> **Current (PROBLEMS.md §285, the 10.16 packet):** Private search stays on until it is turned off - one switch, the bubble on searchFAM and a row in Settings, kept as the account's `private_search` preference (on the device for a guest) - and it covers **every search and Go Deeper** the listener starts. A Go Deeper (`surface=other` with a `context`, no `topic_id`; `app._may_be_private`) may be private as a search may; a bank tile never is. The server honours the stored preference whether or not the client sends `private=1`. "Turns itself off" and "search only" below are superseded.
**Private search is incognito for one search** *(PROBLEMS.md §282, the
owner's 10.15 packet)*. A **Private** bubble beside Length and Voice turns it
on; the search page goes charcoal in either theme; the search it is sent with
carries `private=1` and it turns itself off. The server records no play
(`/api/audio` skips `EVENTS`), and what it writes is stamped
`cache.PRIVATE_ORIGIN` with no author, so `recent` lists it nowhere -
no exploreFAM, no rail, no A to Z, no trending search, and no friends rail can
name whose it was. The client sends no event, position or history row while it
plays. The episode is still kept, so its own replay, captions and title work;
the same question asked in the open is an ordinary episode. Search only:
`private` on any other surface is ignored.

<!-- rule:story-views -->
**Your story says who has watched it** *(PROBLEMS.md §803, the owner 12.7:
"Add a way to see who has viewed my story"; "This should be in the bottom left
corner")*. Drawing an item of a friend's story sends `/api/story/view` (`kind`
vibe or note, its id) once a session; the server counts each person once per
item, never the poster, never a guest, and only somebody who may see it (the
like's test for a vibe; reachable, followed, not apart for a note). On your own
story the bottom left shows the latest three faces and "Seen by N"; a tap opens
the list (`/api/story/viewers`, the poster's only - anyone else gets 404 - by
name, handle and picture, never an id, without the people you are apart from).
A view goes with the item and with either account (`social.forget`). iOS
draws the same button under the card in `StoryViewer` and the same list
(`StoryWatchersSheet`, §805). The player shows the same, on iOS (§806)
and the web (§808), for the episode playing when you have vibed it: an eye, faces and "Seen by N" under
the friends who listened, opening that list (`/api/story/episode-viewers`,
your own vibe only, nothing drawn until somebody has watched it, §806).

<!-- rule:story-reply -->
**A friend's vibe has Instagram's reply row** *(PROBLEMS.md §282, the owner's
10.15 packet)*: **Send message...**, a heart and a paper plane under Play
episode, never on your own story. A reply is one message to them carrying the
episode (`kind: "episode"` with `text`), so it lands in Messages with the vibe
it answers ("replied to your vibe"); a like is the same message with a heart,
sent once per story on the device, plus the episode's own like (`/api/rate`) as
taste; the plane opens VIBE! on that episode, with its picture, for your own
story. Typing holds the story.

<!-- rule:vibe-caption -->
> **Current (PROBLEMS.md §838, the owner's 12.9 recording of Instagram):** typing is Instagram's. A tap on the story (the empty canvas, the picture or the words) or **Aa** dims the story and writes the words in the middle of it, live, in their face and size; the size slider stays on the left, the faces sit just above the keyboard, the tools, X and Your story step aside for **Done**. Done, Return or a tap on the dimmed story puts the words on the story, where they are dragged and pinched as before. A tap that is putting away an open tool or a selected sticker does only that; a drag never types. **No caption box at the bottom** - "Tap to type" stands at the top until the story has words. A note works the same, its empty words saying "Tap to type, or Speak".
> **Current (PROBLEMS.md §499, the owner's 11.3 packet):** a vibe is deleted whole. Pressing and holding a vibe on your own YourFAM grid (or right-clicking it) opens a sheet with **Remove vibe from profile**; your own story's ⋯ says **Delete vibe** where it said "Remove from your story". Both are `DELETE /api/vibe` (`social.unecho`): the row goes, so the grid, the story and My Vibe all lose it, and its folder is cleared. The owner: "If I want it deleted, I should be able to completely delete it." A note's "Remove from your story" is unchanged. `/api/vibe/story/{id}` (story only) stays for installed clients.
**A vibe can carry a caption (§203).** Tapping VIBE! opens a sheet with an
optional line (`social.MAX_CAPTION`, cut not refused, slurs removed); the
story that vibe plays as draws it under the title. Stored on the echo row,
replaced when the same episode is vibed again.

> **Current:** §213 (the 10.6 packet) replaced the sheet with a story editor,
> Instagram's shape at the owner's direction. The picture is framed (card,
> rounded, circle, full) and pinched to size; the caption takes a face and a
> size and is dragged into place; stickers come from a fixed set; @ tags
> people in the poster's graph and sends each one the episode. All of it is a
> layout beside the row (`social.clean_style`, every field clamped, the
> picture a path on this server, never a remote address) that the viewer
> draws with the same `storyCanvasHTML`. "Your story" goes to everybody who
> follows, "Close Friends" only to the list chosen in Settings
> (`close_friends`), and a close-friends vibe is kept out of every read
> another listener makes (`SocialStore._visible`). No music, no colour, no
> "more". The X goes back to the episode and posts nothing. Holding a story
> pauses it until the finger lifts. Your own story rings your picture on
> YourFAM, and its ⋯ menu adds "Remove from your story", which takes it off
> the story and leaves the vibe on the profile.
>
> **Current (§250):** Close Friends is gone from the app at the owner's
> direction: the composer posts to "Your story" only, and Settings no longer
> lists close friends. The server keeps `/api/close-friends` and the
> `audience` field, and still keeps a close-friends vibe private, for an
> installed client that offers it (`old-clients`). A caption is as wide as
> its words up to 86% of the canvas (`width:max-content`) and breaks only
> between words.
>
> **Current (PROBLEMS.md §297, the Birthday packet):** a story need not be
> an episode. The (+) on your own face - first on DailyFAM's row, and on
> your picture on YourFAM - opens the same editor as a **note**: the canvas
> is a background picked from a fixed set of colours and gradients
> (`social.NOTE_BACKGROUNDS`, named, never a colour from the client), the
> text is your own words (up to `social.MAX_NOTE`, slurs removed), typed or
> spoken into the box with Speak (the phone's speech recognition, offered
> only where it exists), plus stickers. "No colour" stays true of a vibe;
> colour is a note's whole canvas. A note is its own row (`notes`), never an
> echo, since every reader of `echoes` means an episode; it is up 24 hours,
> read beside the vibes only by a client that asks (`notes=1` on
> `/api/circle` and `/api/profile`, so an installed client never draws one
> as an episode), takes an account, is reported as `note`, and is erased
> with the account. In the viewer it has no Play, no share-to-your-story and
> no episode menu; a reply or heart is a text message quoting it.

<!-- rule:vibe-posts -->
> **Current (PROBLEMS.md §727):** your own page has no vibe grid any more (it carries the Listening / Rankings tabs), so "your own grid" below - the tap that opens posts and the hold that deletes - is gone; a friend's grid still opens posts, and your own vibe is deleted from My Vibe's X or the story's menu.
**A vibe tapped on a YourFAM grid opens as posts** *(PROBLEMS.md §547, the
owner's "Vibes as Posts", option C of two rounds of ten and six)*. Only
from the two grids - your own and a friend's; a story, My Vibe's list and
everything else still play the episode as before, and pressing and holding
a tile on your own grid still offers delete (§499). The screen is that
person's vibes newest first (`GET /api/vibe/posts`, `?handle=` for a
friend), opened at the tile tapped. Each post: face and handle, **"Vibed"
and the day** on the catalogue's calendar (`episodeDayLabel`), the
picture with **the line** across it, a small player with the line marked
in gold and a chip that plays from it, heart / reply / send / save, then
likes and the friends who heard it, the title, the caption, the top reply
and "View all n replies".

- **The line** is one sentence the poster picks from the episode's own
  captions in VIBE!'s **Line** tool - never typed - with where it starts
  (measured, §127, else the captions' estimate). `echoes.line` and
  `line_at`; omitted on a vibe it keeps the row's (installed clients, a
  re-vibe that picked nothing); cut to `social.MAX_LINE`, slurs out, time
  clamped. A vibe without one shows no strip.
- **It plays where it sits**: a tap is the ordinary `generate` (so every
  replay and quota rule holds) marked `inPlace`, which keeps the full player
  from opening over the posts; the post's bar is painted by the one progress
  clock and its button by `setPlayState` (`transport`). The line chip
  seeks the playing episode, or starts it with `pendingResumeSeek`.
- **Likes** are per post, not per episode (`vibe_likes`, an account's).
- **Replies are public to whoever may see the vibe** - the owner, or anyone
  who may open their profile and is not kept out of a close-friends vibe.
  They are comments filed under the vibe (`comments.echo_id`; 0 is an
  episode's own thread, which never shows them), so posting takes an
  account and not a suspended one, likes, report (`comment`) and delete are
  the comment code under their own paths (`/api/vibe/replies/{id}`, never
  the `/api/comments` the app left in §499); the poster may also delete any
  reply on their own post.
  Deleting a vibe or an account takes its likes and replies.
- **Who heard it** is the player's faces (§543), friends only and a friend's
  own search only if their searches are public.

<!-- rule:group-chats -->
**Group chats (§213).** Pick two or more people you follow under the
Messages (+) and start typing. A group is the one thread whose id is
allocated (`g:` and a token) rather than derived from two people. A message
to it is **one row** whose recipient is the group, never one copy per
member. Every "addressed to me" read also asks "a group I am in, from
somebody else, since I joined". Members are only people in the creator's
graph. Leaving is said in the group, and stops its messages at once.
Responses name members and carry no listener ids.

> **Current (PROBLEMS.md §251):** a group has a photo. Anybody in it sets or
> removes it from the paperclip in the chat's header (the library, the
> camera or a file) or the ⋯ menu; it is a `data:` URL like a profile
> picture, cleaned by `social.clean_avatar`, through the photo check, and
> said in the group ("changed the group photo"). A reviewer's *removed* on a
> reported group takes the photo down.

<!-- rule:names-swapped -->
> **Current (PROBLEMS.md §725, the owner 12.1: "remove the word mix and mixes and replace it with playlist/playlists ... throughout the whole app"):** a listener never reads or hears "mix": every listener-facing word - web, iPhone, the server's sentences, pushes, emails, the share page, the website, the legal pages, admin - says **playlist** / **playlists** ("New playlist", "Add topics to playlist", "That playlist is already in your myFAM."). As with the swap below, only what is read changed: `mixes.py`, `/api/mixes`, `f:` ids, `data-mix`, `mix-*` classes, JSON fields, stored values and these docs keep "mix", because every installed client reads those names (`[old-clients]`). A new listener-facing string says playlist.
> **Current (PROBLEMS.md §519):** the tab bar spells them as the wordmarks do - **dailyFAM**, **myFAM**, **yourFAM** - lower-case first letter; the other listener-facing sentences are unchanged.
**The listener sees myFAM and DailyFAM with their names swapped (§185), at
the owner's direction.** The rails screen (the first tab, `screen-myfam`) is
labelled **DailyFAM**; the mixes screen (`screen-playfam`) is labelled
**myFAM** - the tab labels, wordmarks, history tabs, toasts, sheets and the
server's listener-facing sentences ("That mix is already in your myFAM.").
Only what a listener reads changed: ids, routes, `data-tab`/`data-hist`
values, history `surface` keys, function and module names, and these docs
keep the old names, so "myFAM" in code and in `docs/claude/` still means the
rails and "DailyFAM" the mixes. A new listener-facing string uses the
swapped names.

<!-- rule:decouple-script-audio -->
## The architectural consequence that matters most

> **Current (PROBLEMS.md §783, the owner's go-ahead on "move every browse tap
> voiced live to voicing ahead"):** voicing ahead also takes prefetch's
> scripts (origin `prefetch`, written while `PREFETCH_LEVEL=script`), after
> every edition's script has audio - an edition's card is on a page, a
> prefetched script is a guess at a tap. Same rules: the always-on worker's
> idle time only, a listener first. The prefetcher itself still writes text
> only. How each tap was voiced (kept audio, a ready script voiced while
> they waited, written and voiced) is counted per surface on /admin.

> **Current (PROBLEMS.md §610, at the owner's direction, 11.14):** "prefetch
> warms text, never audio" no longer holds for what the editions write ahead.
> The owner's reasoning: myFAM's and DailyFAM's scripts are already written
> before the tap, voicing them costs nothing extra on the always-on worker
> (§578), and an always-on worker that is not working is wasted money. So
> `voice_ahead.py` voices them in the worker's idle time - current scripts
> whose cache origin is `myfam`, `dailyfam`, `trending`, `startup` or `push`,
> newest first, in the voice a tap would draw - and keeps the audio under the
> row a tap reads, so the tap is a replay. **A listener always comes first**:
> no background chunk starts while any listener's episode is in progress or
> for `VOICE_AHEAD_QUIET_SECONDS` after, and one that does queues behind every
> listener at the worker (`NO_DEADLINE`, §609). **Only the always-on worker
> may voice ahead; nothing that costs extra may** (the owner, 11.14). On
> RunPod, before every background chunk, RunPod itself is asked - never only
> `REMOTE_VOICE_ACTIVE_WORKERS` - and anything it cannot confirm is a no:
> the endpoint's `workersMin` is at least 1, nothing is queued or in progress,
> and no worker is alive beyond the always-on ones, so the job can only land
> on an idle always-on worker. A pod or an in-process card is billed by the
> hour and voices ahead unasked; a pay-per-second endpoint never does. Search is unchanged, and the prefetcher still warms text only.

Today every episode is generated **on demand**. There used to be a fast-model
"cold open" covering that wait; it is gone (PROBLEMS.md §55). Nothing is spoken
until the real episode is.

**On the browse surfaces, that whole problem is avoidable.** myFAM and dailyFAM
know what the listener might tap *before* they tap it. So:

> **Decouple script generation from speech synthesis in time.**
> The script is the expensive part (~$0.03, several seconds, cacheable text).
> The audio is nearly free (~330x realtime, milliseconds).
>
> *(Amended by §132: nearly free per episode, but not per replay once the
> voice is a rented GPU - so the audio of a cached episode is now kept beside
> its script and played from there. Prefetch still warms scripts and briefs,
> never audio: a speculative guess should still cost only text.)*
> Pre-generate *scripts* for likely-next episodes; synthesise audio on tap.

That yields instant playback with no wait at all, and wastes only cheap
text when a prediction is wrong — not audio compute or bandwidth. The existing
script cache (`cache.py`) is already the right place to put pre-generated
scripts; it stores scripts, not audio, for exactly this reason.

<!-- rule:match-at-write-time -->
> **Current (PROBLEMS.md §690, the owner's 11.24 packet):** **an edition's prompt is only ever itself.** The words a mix sends for a subject on a day (`mixes.daily_prompt`) are one sentence FAM composed around a subject and a whole date; two subjects' prompts on one day share every number and all but one word (Basketball and Baseball score 0.95), and the near match played baseball's episode to a listener who tapped NBA whenever the NBA one was not current. `cache.comparable` now refuses any pair in which either side carries a whole date (`cache.is_edition_prompt`) unless their words are the same set - which is the exact key. A miss there is written, as any miss is.
> **Current (PROBLEMS.md §168):** `CACHE_VECTOR` is **on** by default since §107 - "Off by default" below is stale (see [dec-embedding]).

The same "do it before the listener is waiting" logic is why matching happens
at write time too: `CACHE_VECTOR` embeds a question once when its script is
stored and compares locally on the next lookup, instead of `CACHE_SEMANTIC_KEY`'s
model call in front of every request. Off by default, and PROBLEMS.md §68 says
plainly what it is and is not currently buying.

<!-- rule:latency-start-earlier -->
Corollary: **latency is answered by starting earlier, never by filling the
gap.** The cold open tried to fill it and was removed. Prefetch on the browse
surfaces; on search, keep the work small enough that there is no gap to fill.

<!-- rule:browse-loaders -->
**DailyFAM and a mix have their own loading screens** *(PROBLEMS.md §509, the
owner's pick from a six-option page, 11.9).*

> **Current (§886, the owner's 12.13.26 packet: "Consistently display a
> thumbnail on the DailyFAM loading screen"):** the developing frame is
> never empty. The tile's picture; else a game's two logos, else FAM's
> double chevron (the 12.1.26 stand-in for a picture not yet here), shown
> at once and replaced by the player's own picture when `/api/episode/card`
> answers - now asked on the iPhone too (`adoptPicture`). An image that
> fails leaves the chevron. Only a photo flies into the player.

> **Current (§592, the owner's 11.13 pick from a second deck):** a DailyFAM
> tile no longer shows the tuning dial. Its picture comes into focus from a
> soft grey blur, a light sweeping across it (option 1, Picture Develop); when
> friends have listened (the tile's own faces, mutual friends only) the
> picture is sharp and up to three faces land on its corner with a line
> naming them, "Maya, Jordan and 4 others listened" (option 3, Friends
> Gather). Then the tile's title and "Getting your episode ready". A story
> opened from a notification has no tile: it develops onto the player's
> picture (`/api/episode/card`) and never gathers faces. The loader is
> `daily`; everything below about holding nothing still holds.

A DailyFAM tile tapped showed a tuning dial: the needle swept the categories
of the rail the tile came from, overshot and settled on the tile's own, named
in full under it ("Tuning in to Technology"), with the tile's title and
"Getting your episode ready". A myFAM mix's episode shows the mix gliding along: its episodes in order, the
ones before marked Played (its audio started) or Skipped, this one slid to the
middle, "2 of 5" in the header. Neither shows the five steps - those stay search's and
Go Deeper's (§148, `search-no-cover`) - and **neither holds the audio**: the
server's marks are still polled, only to move the give-up time (§497), and the
screen goes the moment audio arrives, wherever the needle has got to (§292).
Chosen by `loader` on the topic (`dial` in `startBankTopic`, `glide` in
`playMixItem`); drawn by `paintLoadingVariant` from what is already on the
listener's screen, never invented. Both show the FAM mark above them,
larger than search's (§542, the owner's direction). Each card of the glide is
the episode's picture (the item's `picture`, the player's own) over the topic
the listener chose, and the line under the row names that topic - never
today's episode title, which the player and the mix's rows use (§591, the
owner's direction).

<!-- rule:search-no-cover -->
**On search that once meant two calls at once, and no longer does**
*(PROBLEMS.md §56, reversed by §108).* A question that needed today's facts
started a from-knowledge call that began speaking immediately and a researched
call that was still reading, and handed over mid-episode. It covered the wait
with an answer rather than with filler, which is more than the cold open ever
managed - and the half a listener heard **first** was the half that had been
given no brief, no evidence and no idea what the episode was about. Heard on a
real machine that is a confusing opening in front of a good episode, which is
exactly what came back from listening.

So the whole mechanism is deleted. **On search, the wait is now in front of
the first word and is honest about it**: the brief, the retrieval and the
writer's own planning all happen before anything is spoken. *(Since §148 the
loading screen shows that wait as five steps - contextualizing, retrieving,
verifying, finalizing, generating the audio - each checked off when the
server's marks say it finished, each on screen for at least two seconds, and
the audio held until the fifth. A replay skips them.)* Starting earlier
is still the answer to latency - it is just that on search there is nothing
left to start earlier than the tap, which is why the browse surfaces, where
there is, matter more than they did.

> **Current:** the first step is held 0.5 s, not two, and polled every
> 250 ms until it lands (§263, owner's direction) - still checked only on the
> server's mark. The other four keep two seconds.

<!-- rule:one-sentence-spec -->
## The one-sentence spec

**Type a question, and within about a second audio starts giving the answer.**
Everything else is negotiable; this is not. Any change that puts seconds in
front of the first word is wrong, however clever the thing filling those
seconds is.

<!-- rule:spec-amended-for-search -->
> **Amended for search, deliberately and at the owner's explicit direction**
> *(PROBLEMS.md §82).* Episode intelligence runs one model call between the
> typed question and the search, so **searchFAM now starts a few seconds after
> the tap rather than half a second after it.** This was decided with the trade
> stated in both directions and chosen anyway: the writing is the product, and
> a fast episode about the wrong thing is worth less than a slower one about
> the right thing. What follows below is still true of everything else, and the
> rest of this section is the reasoning that made the amendment a decision
> rather than a drift.
>
> **The amendment is for search only.** myFAM and DailyFAM must pay none of it
> — there, what someone might tap is known before they tap it, so the brief and
> the script are built ahead of the tap and the wait is zero. That is the same
> "start earlier" argument this file has always made, and EI is the thing that
> makes prefetching worth more than it used to be: a pre-built brief is the
> expensive half. **Explore never pays it either** — it replays finished
> episodes and generates nothing.
>
> `EPISODE_INTELLIGENCE=0` restores the old latency exactly, and with it the
> old behaviour: the raw query goes to the search, with no structure, no why-now and
> no temporal cautions.
>
> **Current (PROBLEMS.md §270, the owner's call):** the brief's third part
> plans the piece before retrieval (`EI_OUTLINE=1`) - a shape stating no fact,
> made beside the other two parts and never holding a searched brief more than
> `EI_OUTLINE_GRACE_SECONDS` after them. Still nothing is *written* before
> retrieval finishes: the plan is never spoken and the writer opens from the
> evidence.
>
> **Amended again, on the same terms and at the same direction**
> *(PROBLEMS.md §108).* Every guardrail that traded the opening's quality for
> time to first audio is gone: nothing is written before the retrieval
> finishes, on either backend, and the writing call reasons before its
> first token rather than starting to talk and deciding as it goes. **So
> search now waits for the whole picture, and says so while it waits.**
> *(The thinking budget for that went back from `EFFORT=high` to `low` at the
> owner's direction in §129 - the hidden thinking is expected to be the largest
> wait on search, not yet measured. The order is unchanged: brief and evidence first, no tools.)* The thing that was bought with those seconds was an opening written
> by a model that had been told nothing, in front of an episode that was fine
> - and a listener judges the product on the first ten seconds. Again: the
> writing is the product.
>
> **This amendment is also for search only**, for exactly the reason above -
> a browse tap's brief is warmed before the finger lands, and Explore
> generates nothing.

What that rules out, learned the hard way: any form of preamble used to
disguise a wait, and any text spoken before the material it is about has
arrived. Both were tried; the cold open (§55) filled the wait with nothing and
the from-knowledge cover (§108) filled it with the wrong thing.

Measured before §82 and §108 put research and planning in front of the first
word: **0.5s to first audio, no gaps.** Nobody has measured it since, and it
is now several seconds by construction.

<!-- rule:slow-is-scheduling -->
**A slow answer is a scheduling choice, not a property of the work.** The wait
only exists if generation starts when the button is pressed - measured, starting
earlier turned an 18.30s wait into 0.12s.

<!-- rule:no-typing-prefetch -->
Prefetch-on-typing-pause was built to exploit that and then **removed** at the
user's request; it is not in the code. The same reasoning still applies to the
browse surfaces, where what someone might tap is known well before they tap it,
and where a speculative script is far more likely to be used than one triggered
by a keystroke pause. That is where to spend it.

<!-- rule:myfam-warms-briefs -->
> **Current (PROBLEMS.md §706):** the note below is reversed: the rails edition is off by default, so the rails wait for the tap again and the brief warmed on a draw is what is paid ahead.
> **Current (PROBLEMS.md §359):** the rails no longer wait for a tap to be written. The rails edition (`rails_edition.py`, rule `rails-edition` below) writes every story the pool holds, whole, at 05:00 and 17:00 Eastern; the draw-scheduled cycle below still warms briefs, and finds a written story already cached.
**The framework for spending it there is now built, and myFAM now drives it**
*(PROBLEMS.md §83 for the framework, §105 for the driving).* Drawing the page
schedules a cycle - never awaited - and what it warms is the **brief**: the one
model call episode intelligence puts between a tap and its retrieval, paid
before the finger lands instead of in front of the first word. So the amendment
above is honoured where it said it would be: search pays EI, myFAM does not.
Warming whole *scripts* is a separate level and stays opt-in, because a
speculative brief costs a fraction of a cent and a speculative episode costs an
episode. See the settled constraint below.

<!-- rule:rails-edition -->
> **Current (PROBLEMS.md §706, the owner 11.30):** **off by default** (`RAILS_EDITION=0`). "Now that the number of episodes in dailyfam is increasing, we want to revert to the old system on dailyfam of having a title and direction but not writing the whole script. Writing the whole script for that many episodes would get far too expensive and the title and direction works perfectly." A rail tile is a title and an angle and its script is written on the tap; drawing the page still warms briefs (`rule:myfam-warms-briefs`). Everything below describes what `RAILS_EDITION=1` does. Untouched: the mixes' edition for playlists played in 48 hours, Trending's ten and the Start here write-ahead.
> **Current (PROBLEMS.md §718):** the hold below bridges **one** gap between editions, never a chain: a sports story already past its own shelf life (on the shelf only by an earlier hold, `stories.only_held`) is neither held again nor written again. Re-held at every edition, written games never left the pool, and since held stories count against the sports cap, five of them shut out every new game.
> **Current (PROBLEMS.md §568):** "No ceiling by default" below is still true of the rails edition's own ceilings, and they still apply per edition. On top of them, `AHEAD_DAILY_DOLLARS` (0 = none) is one daily budget the rails edition shares with the mixes' edition and prefetch (`ahead_budget.py`); whichever ceiling comes first stops it, and /admin says which.
**The rails edition** *(PROBLEMS.md §359, at the owner's direction).* The
rails (myFAM in code, "DailyFAM" on the listener's screen) are written whole
before anybody taps, so a rail tap pays only for the voice:

- **Twice a day**, at `RAILS_EDITION_HOURS` (05:00 and 17:00) on
  `DAILY_EDITION_TIMEZONE`'s clock, one episode per story the live pool
  **holds** (`stories.Pool.held` - what Made for you ranks, not just the
  forty it offers), at `BROWSE_MINUTES`, into the shared cache under the
  key a tap computes. The loop is the mixes' edition's
  (`daily_edition.run_slot`): the claim, EI, the live lookup, the batch.
- **Per story, never per listener**: the key holds no listener, so the bill
  is bounded by the pool (`stories.POOL_STORE`), whatever the audience.
- **No ceiling** by default (`RAILS_EDITION_MAX_EPISODES` /
  `_MAX_DOLLARS` = 0, settable). `EDITION_CONCURRENCY` (6) writes at once.
- **A sports story it wrote stays on the shelf** until the next rails
  edition plus the grace hour (`stories.hold_until`, `HELD_FOR_EDITION`):
  eight hours ended before the next edition with its episode still current.
  Other domains already outlive the gap and are untouched. Holds are kept
  apart (`_HELD`) and re-applied by every refresh; a held story fades on its
  domain's half-life, so it stays offered without getting louder.
- **A game in progress** is written, keeps its title, hook and category on
  the tile, and is current `EDITION_IN_PROGRESS_SECONDS` (30 min); a tap
  after that writes a new one (rule `ttl-from-evidence`). Nothing stretches
  that window: an edition writer that finds it current leaves it alone
  (`daily_edition._IN_PROGRESS`).
- Not written ahead: a heard story's "what's new" follow-up (its words are
  the listener's history) and a story that arrives between editions - the
  tap writes those until the next edition. `RAILS_EDITION=0` turns it off.

## What makes a FAM episode different

<!-- rule:satisfy-first -->
**First, it satisfies the thing that brought them.** Someone searched, or tapped
a tile, or decided to keep listening in dailyFAM — each of those is a want, and
the episode's first duty is to meet it. They should finish knowing what they came
to find out, well enough to say it back in their own words. **Satisfied first,
curious second.** Everything below is about how that answer arrives and is worth
nothing without it.

That ordering is load-bearing, not a pleasantry: the curiosity is what makes
someone want another episode, but the satisfaction is what makes them believe
another episode is worth having. Get them the wrong way round and the second one
never gets tapped.

<!-- rule:never-withhold -->
The failure this rules out, which the ending rules could otherwise produce:
**the episode must never withhold.** Withholding is not momentum, it is a bait
and switch, and a listener spots it instantly. Close the question they came
with, completely — and then stop.

<!-- rule:story-not-decoration -->
**And it is a story; that is the product.** Not a briefing with storytelling
added — the narrative is how the information arrives. A listener asking about a
simple concept or a routine update should find themselves pulled along without
noticing why.

The distinction that matters, because getting it wrong is what produces the two
failure modes seen so far:

* **Narrative as structure** (right): facts arrive in an order that opens a
  question and closes it. Because / therefore / but. Invisible.
* **Storytelling as decoration** (wrong): "picture this", scene-setting,
  atmosphere. This is what makes a listener think *get to the point*.

<!-- rule:speak-from-inside -->
> **Current (PROBLEMS.md §836, the owner):** a browse episode (myFAM, DailyFAM, Trending, Start here, push) opens with one sentence saying what it is about today and closes with two saying what it adds up to - never a retelling of the beats (`rule:content-driven-length`). Search and Go Deeper keep this rule unchanged.
The aim is **annexation**: not inviting the listener in, but absorbing them
before they decide to come, so that leaving takes a deliberate act. Two
mechanics carry it:

* **Speak from inside.** No orienting, no justifying the topic. Begin as though
  continuing a conversation they were already in.
* **Land it and stop.** The last line is the most concrete thing in the piece,
  and then it ends, mid-stride. No summary, no recap, no "so, to sum up" — each
  hands the listener their coat.

<!-- rule:endings-do-not-tease -->
> **Current (PROBLEMS.md §1011):** `STORY_FRAME` (off) gives every writer but the top
> five one close of two sentences that pays off the lede: a callback is wanted, a
> recap still is not. "What to watch" only as a dated thing the material states. No
> open question at the end, on any surface: this rule is unchanged.
> **Current (PROBLEMS.md §836, the owner):** a browse episode (myFAM, DailyFAM, Trending, Start here, push) opens with one sentence saying what it is about today and closes with two saying what it adds up to - never a retelling of the beats (`rule:content-driven-length`). Search and Go Deeper keep this rule unchanged.
**Endings do not tease. (Reversed — this used to say the opposite.)** The rule
was once "endings widen, they do not conclude": leave one named thread standing
and end pointed at it. On paper that is momentum. Heard back to back it is a
hook at the end of every single episode, which is a tease, and it was asked for
to be removed twice. So: no dangling hook, no "but that raises another
question", no rhetorical question at the end, no forecasting. Anything genuinely
unresolved is said *inside* the piece — plainly, as unresolved, and then the
piece carries on.

<!-- rule:every-sentence-informs -->
The guard: every sentence must carry information. Atmosphere alone is cut. The
point should be arriving continuously, from the first line, inside the story.

<!-- rule:title-from-content -->
> **Current (PROBLEMS.md §914, the owner over "The Sports Story Dominating Monday's Headlines", an episode about a slalom):** a title must **name something its script says** (`episode_title.names_its_story`): at least one of its words beyond request words ("story", "headlines", "dominating", day names; `REQUEST_WORDS`) is said in the script, allowing an ending. C3P0's title, the writer's and the brief's are each held to it at store (a C3P0 title that names nothing is replaced there, though the live track showed it); with none left, shelves show `shown`. Scripts under `MIN_SCRIPT_WORDS` are not judged. This is the code half of the supervisor's comparison below.
> **Current (PROBLEMS.md §759, the owner: "a bug that can't happen"):** no shelf titles an episode from its request by hand. `episode_title.shown(title, query)` is the one fallback: a prompt FAM composed (`mixes.daily_prompt`) is shown as its subject, a question is one line (80 characters, cut at a word). At write time `episode_title.settle` refuses a writer's title that is the request handed back and gives a script that ended without a title the brief's; `episode_title.line` drops a summary that only repeats the title. Still no call for a title.
> **Current (PROBLEMS.md §375, decided by the owner 2026-10-28, item 1):** when C3P0 works on an episode (`AGENTS=1`, `CONTEXTUALIZER=1`), **his title is the episode's title**: written in the brief's search half, which is his call (no extra call, no added wait), held in code (`contextualizer.checked`, §376): no result in it (a score, or a verb saying how something ended, "who won" being a question), the brief's own `clean_title` (never the question handed back, no trailing "?", at most 80 characters) and three to eight words - a title that fails any of these is refused, the brief then has none, the player keeps its derived title and the writer's `<<TITLE:>>` names the episode as before, published on the live track before the first word, and never replaced by the writer's `<<TITLE:>>` (`ScriptNotes.c3p0_title`). With C3P0 off, or when his call did not answer, the writer names the episode exactly as below. What still holds whoever titles it: a listener's or bank tile's own title (`titleOverridden`) is never replaced, and a tile claims no result. Not built yet: the script supervisor (Mclovin, Phase 3) comparing the title with the finished script and C3P0 retitling on a mismatch.
> **Current (PROBLEMS.md §189):** a *live story* tile (Trending or the pool) is not protected the way a bank tile is: once its episode is cached and current, every later listener sees the episode's title and summary on the card and in the player, and its picture, facet word and logged tags come from the episode's category read through `app._episode_category` (`app._name_written_tiles`) - Nando's node when he filed it, else the writer's `<<CATEGORY:>>` line (§377). The first listener of an unwritten story still hears it under the composer's title.

**An episode is titled by what it turned out to be about.** *(§104.)* It used
to be the typed question, so somebody who asked `what happened with the fed
yesterday` got an episode called *What Happened With The Fed Yesterday* -
their own words handed back with capital letters, which tells them nothing
they did not just type. The model writes a `<<TITLE: ...>>` line beside the
`<<NEXT:>>` one, stripped before synthesis and never spoken, so it **costs no
second call and no latency**: naming an episode with its own model call would
be the expensive half of an episode spent on a label.
It is only known once the script is finished, which is after the first word is
playing - so the player opens on a title *derived* from the question (small
words kept small, so it reads as a title rather than a transcript of a search
box) and swaps the real one in when `/api/next` answers. A title the listener
set, or a bank tile's own, is never replaced: `titleOverridden` marks both. It
is cached in its own column beside the script for the same reason `thread` is
- a replayed episode has no `notes`, so an Explore card would otherwise carry
whoever-asked-first's wording - and a re-write keeps the title it has.

<!-- rule:next-is-prediction -->
> **Current (PROBLEMS.md §906, the owner: "Extend the fill"):** the after-store call also writes a **missing one-line summary**. `go_deeper.fill_after_store` takes the summary that was stored (`summary=`, every writer path passes it; None means a caller that does not say, never filled) and asks for what is missing - the way down, the summary, or both in **one** call. The summary is told the writer's own wording and cap (`startup.MAX_CARD_LINE`), cleaned by `extract_summary` and checked by `episode_title.line`, and stored by `ScriptCache.set_summary` only while the row holds that script and has no summary, so the writer's own line is never written over. The title is still never filled.
> **Current (PROBLEMS.md §807, the owner: Go Deeper's prompt "is very similar to the first prompt, uses the same sources, and mostly just recycles old information"; "Do 1, 2, 3 and 4"):** **every Go Deeper offers the way down or nothing.** The title-built stand-in ("What's the bigger story behind <title>?", the "else one from the title" below) is gone from the web and the iPhone - it asked for the episode just heard; with no line the sheet is the box alone and What's next has no Go Deeper lead. A script stored without a NEXT line gets one filled in **after the store** by one small call (`go_deeper.py`, `GO_DEEPER_FILL`): shown the script and title, never the listener's words, held to the writer's own checks (`script_generator.settle_ways_down`), stored only while the row holds that script and no thread (`ScriptCache.set_ways_down`); nothing waits on it, and reading stays free. The lines are sentence-case headlines, capitals only on names. A follow-up's search leaves the parent's articles out when `research.SEEN_DROP_AT` (3) new ones were found, and keeps them last otherwise; its brief and C3P0's search half are shown the parent's script and told the way down usually lives in background and older coverage.
> **Current (PROBLEMS.md §710, the owner: "We want a go deeper episode to be a more specific topic attached to the original topic (kind of like going down a rabbit hole) but that provides new interesting information"):** the `<<NEXT:>>` line is no longer the *likeliest* follow-up but **the way down, not the way across**: one specific thing the episode touched only in passing - a person, a mechanism, a precedent, a number, a place - narrower than the episode, never broader, never the same subject again. The paragraph below that says "not the most obscure follow-up, the most likely one" is superseded. Beside it the writer names two or three more such loose ends on a `<<THREADS: a | b>>` line, stored in their own cache column (`threads`), returned by `/api/next` as `threads` and offered by Go Deeper under the lead chip; one that circles back is dropped, and a thread takes the lead when the NEXT line circled back. A follow-up's search puts the articles its parent was written from last (`research.put_seen_last`, from the parent's stored provenance as `EpisodePlan.heard_sources`, never in the key) - last, never dropped, so availability is unchanged. And `script_generator.RetellGuard` drops a follow-up sentence of six or more content words, three quarters of which are in one parent sentence; drops are a notice on /admin, a follow-up that was mostly retold is another, and one that was nothing but retelling is spoken rather than silence. `tools/go_deeper_eval.py` measures all of it. Both lines name only what the script named: one naming a person, place or code the script, the request and the briefing followed never did is dropped in code (`script_generator.names_unsaid`; the eval's Panama episode offered "John Stevens's sanitation campaign" without having mentioned him). A writer call that ends `ok` without its TITLE or NEXT line is a notice on /admin ("ended without its closing lines"); a baseline on `Main` showed that predates §710.
> **Current (PROBLEMS.md §693, a tester's report):** a `<<NEXT:>>` line that only leads back to the episode's own request, or to the briefing it follows, is dropped in code (`script_generator.circles_back`) and the follow-up's writer is told its line "leads somewhere neither briefing has been". And a follow-up is no longer written from its parent's *title* alone: `app._heard_before` reads the parent's script from the cache (by the id the player sends as `heard=`, else from the listener's history by title) into `EpisodePlan.heard`, which the brief and the writer are shown - never in the cache key, like `covered`.
> **Current (PROBLEMS.md §186):** opening Go Deeper no longer stops the episode playing (the player's or an Explore card's). If it ends while the sheet is up, the sound stops and the sheet stays: no album advance, no What's next countdown, no next Explore card, until a prompt is sent, the suggestion taken, or the sheet closed.

**Go Deeper did not lose its suggestion — it stopped coming from the script.**
The model still writes a trailing `<<NEXT: ...>>` line, stripped before
synthesis and never spoken, but it is now a *prediction* rather than a promise:
having heard this episode, what would this listener most likely ask next, read
off what was actually covered. The likeliest follow-up, not the most obscure
one. The pipeline stores it beside the script, `GET /api/next` returns it for
free, and Go Deeper offers it as a one-tap chip — so the suggestion is waiting
afterwards for anyone who wants it, and costs nothing to anyone who does not.
The script is explicitly barred from gesturing at it.

Note what this costs, so it is a known trade rather than a surprise: the
browse surfaces no longer get their "the ending of one is the entry to the
next" pull for free. dailyFAM's infinite swipe and myFAM's tiles now have to
earn the next tap on their own, which is what the predicted follow-up and the
prefetch plan are for.

<!-- rule:post-episode-grid -->
> **Current (PROBLEMS.md §886, the owner's 12.13.26 packet: "There should not be two different popups for the go deeper button and when the episode ends. It should look like the second one [Go Deeper], with the addition of just the top left go deeper tile from the first picture"):** **the grid is gone.** An episode that ends on the full player opens the Go Deeper sheet (`maybeOfferNextUp` -> `openGoDeeper`; iOS `endedIntoGoDeeper`), and the sheet's suggestion is drawn as the grid's lead tile was - the `<<NEXT:>>` line, then the yellow GO DEEPER pill, a yellow border - on both entry points. No album tile, no ranked three, no "Back to" or search box of its own (the sheet's box is the follow-up); the episode check rides on the sheet. Still nothing starts by itself (§686); still not over an open Go Deeper, off the full player, offline, for a guest's sample, or while a playlist or the Queue plays through. `/api/nextup` is kept for installed clients. Everything below is history.
> **Current (PROBLEMS.md §884, the owner's 12.12 note):** the lead tile, when it is Go Deeper's, draws the player's yellow GO DEEPER pill in place of its small label, with a yellow border; a tap anywhere on it still plays the follow-up.
> **Current (PROBLEMS.md §694, the owner's 11.25 packet, "I still want that screen to display after the episode. Just without it counting down"):** the grid is shown after every episode that ends on the full player - with one tile as well as four (only none shows nothing), and after a story played from Explore, whose tap no longer queues the page behind it. It leaves only when the listener leaves it: a tile, its search, Back, or a tap outside the card; a new-follower popup waits for it rather than closing it. Still nothing starts by itself (§686); still not over an open Go Deeper, off the full player, for a guest's sample, or while a playlist or the listener's own queue plays through.
> **Current (PROBLEMS.md §686, at the owner's direction):** nothing on the grid starts by itself - no countdown, no timer bar, on the web and the iPhone. The auto-started lead was a Go Deeper follow-up, written and voiced for nobody if the phone was down, and it ended on the same grid, so an unattended player chained new episodes indefinitely. Every tile, the lead included, waits for a tap; the §656 swap (the counted Go Deeper moved off the countdown tile) went with the countdown. The 15-second history below stays as history.
> **Current (PROBLEMS.md §190):** an episode on the full player that ends with something in the listener's queue plays the first of it at once instead of the grid; a myFAM playlist still plays through first.
> **Current (PROBLEMS.md §178):** the lead tile - the one the countdown is on - is always Go Deeper's own suggestion (the `<<NEXT:>>` line, else the title-built follow-up) and plays as a Go Deeper follow-up at the episode's length; the album's next episode, when there is one, is second; the ranking fills the rest. A search box sits above "Back to myFAM": touching it stops the countdown for that card, and what is typed plays as a follow-up on the episode that ended.

**Part of that is now paid back after the episode rather than inside it**
(PROBLEMS.md §70). When one finishes on the player, four recommendations appear
in a grid and the first starts itself in fifteen seconds - it was five, which
is long enough to notice a card and not long enough to read four titles and
choose, so the thing meant to offer a choice was making it. The countdown tile
is **the most likely next listen** and says so: the album's next episode when
one is playing (inside an album that is not a recommendation, it is the thing
the listener already chose), then the predicted `<<NEXT:>>` follow-up, which
answers exactly this question off what was actually covered, then the ranking's
own first pick - so the pull is there without a word of it being spoken, and
declining it is one tap. The tiles are the *feed's* ranking
(`topics.rank_next_up`), not a second one, so the popup and the shelves cannot
give a listener two different answers to the same question - and the ranking
draws on **both inventories now, like Made for you**. It was bank-only, so
somebody who had just heard about today's news was offered four standing
explainers, because the one place today's stories live was not in its
candidate list. It deliberately
does not fire on Explore or Explore New, which are already continuous.

<!-- rule:one-category -->
> **Current (PROBLEMS.md §751, the owner's 12.3 audit):** **one episode, one picture.** A question asked with no length or id (a mix's, profile's or catalogue's picture) is pictured by its written episode at any length, browse length first (`app._written_category_any`), never by its words. The player opened from a tile sends the tile's picture (`shown`) and `/api/episode/card` answers `keeps` (`thumbnails.on_branch`): the tile's picture stays while it is on the written episode's branch (§742), and is given up when it is not. The writer's words no phrase places are embedded when the episode is stored (`category_audit._embed_now`), so the first read after it is placed; nothing is added before the first word. Each card answer decides afresh, so a provisional (brief's) category never drops the tile's picture for good. What was served is counted by surface - own, borrowed, none, placed, overruled, kept or switched - in `picture_fit` (categories.db, emptied by a wipe); `python tools/categories_report.py --pictures`.

> **Current (PROBLEMS.md §501):** on every path written ahead of the tap - prefetch at either level, both editions - Nando's own call is made where the brief is built (`understand`) and kept on it as `Brief.category_pick`, so a myFAM tap that takes a warmed brief files his decision; the audit counts his filings per write path (`nando.by_origin`).

> **Current (PROBLEMS.md §371-§375, decided item 5):** when Nando works on an episode (`AGENTS=1`, `CATEGORIZER=1`) he files it under one node at the request when a solid source or a model's pick places it (§379), and confirms it after the writer, and that node is stored with the episode (`category_node`) and read **first** by `app._episode_category`; the writer's `<<CATEGORY:>>` words below are the reader's fallback - for an episode Nando did not file (nothing is stored for it, §391), or a node the tree no longer holds. With Nando off, everything below is exactly as written.

**One episode, one category, everywhere it is read.** *(PROBLEMS.md §209, at
the owner's direction.)* An episode was categorised by three things that never
consulted each other - the keyword map (`topics.tags_for_text`), the composer
(from headlines, before research, §188) and the writer (`<<CATEGORY:>>`, after
research, §189) - and the writer's, the best informed, reached only a written
tile's picture and the logged tags, and missed even those for a search at any
length but two minutes. Now:

* **The writer's category is read through one function**,
  `app._episode_category(key)`: the words stored as written (so a tree that
  grows later still places an older episode) and resolved against the tree
  as it is now. The tile, the player's picture (`pick_for_player(category=)`),
  the ranking and the logged tags all read it.
* **An event names the episode it is about** - its length and its
  `X-FAM-Episode` id (`/api/event` `minutes`/`episode`); an older client is
  looked up at the browse length as before. **A play is logged when its
  audio is served, as always, and an episode being written re-files that
  same row once it is stored** (`EventStore.retag`, from the stream's
  `finally`), so its first play is filed under its category, not the
  question's keywords. Only when that exact episode was stored: a listener
  who left first keeps the keyword tags.
* **A written live story is ranked as what it turned out to be about**
  (`topics.set_written_category`, `topics_from_stories`): its category
  replaces the composer's, and a news story's tags are corrected by it
  (`refine_tags`), and an overruled composer node is dropped with what only
  it implied; a game or market keeps its provider's tags (§187). This
  reverses §189's "ranking still reads the composed tags".
* **The writer is shown the names its question's branches use**
  (`stories.writer_vocabulary`, `WRITER_VOCABULARY_LINES`): the nodes the
  question names, deepest first with their paths and children, then its
  facets' first-level lines - built per facet, memoised per tree. In the
  user turn, never the cached system prompt; the most specific true name,
  or its own words if none is specific enough.
* **The words are scrubbed and need a letter**; a re-write with **new words**
  and no category clears the old one (it described the old script); a
  re-write that said the same thing keeps it.
* **Every written episode logs what each categoriser said** (the
  `category_audit` table in `categories.db`, `category_audit.note` on all
  four write paths); `python tools/categories_report.py --audit` gives how
  often the writer's category is placed and agrees with the composer and the
  keywords. A log; nothing ranks on it; a wipe of the tree empties it.
* **A tree node matches only as a phrase, in order** (`CategoryStore.match`):
  "hurricanes hitting the Carolina coast" is no longer `carolina hurricanes`.
  Short words and digits are skipped inside a run. `LEFT_TO_GROW` still
  stands - a team named like weather still matches the weather in order
  ("Miami heat wave") - and is now a narrower problem.

<!-- rule:category-gate -->
> **Current (PROBLEMS.md §826, the owner 2026-12-09):** nothing grows the tree on its own (`CATEGORIES_GROW=0`). What this rule mints is noted as a candidate instead, screened by code and an agent, and added only by the owner - see `tree-candidates`. `CATEGORIES_GROW=1` restores what is written here.

- **A grown category is checked before the tree treats it as needed**
  *(PROBLEMS.md §779, the owner 12.4: "a way to double check or audit a new
  category creation to make sure it is actually a necessary category, and
  not a word that happened to popup in multiple searches").*
  `category_gate.py`. (1) **Probation**: a node grown from searches, the
  writer's words or a story, minted since the gate existed, is *held* -
  filed under and ranked as before, but **not painted**
  (`thumbnails.wanted`) - until a verdict keeps it. (2) **Code first**: a
  plural or reordering of another node's words is a merge with no model
  (`duplicate_of`). (3) **The auditor**: one batched call a sweep
  (`CATEGORIES_GATE_BATCH`, the placer's model and settings) sees each
  candidate's path, siblings, kept-episode count and the writer's titles -
  never a listener's question - and answers keep, merge, reject or unsure.
  **The auditor removes nothing.** Keep makes a node live; anything else
  stays held and waits on /admin ("New categories waiting for you"), where
  the owner's answer is their own edit (`category_review.apply`: episodes
  move with it §600, the phrase never grows back §585). The owner's answer
  is kept beside each verdict and `report` counts agreement - the auditor
  may act alone only once that number says so, which is a later decision.
  **The existing tree is audited at the same pace**, new nodes first; a
  node already live is held only by a verdict against it, never by the
  lack of one. **No key or `CATEGORIES_GATE=0` holds nothing unjudged** (a
  layer that adds quality must not subtract availability). The seed, the
  owner's nodes and owner-placed nodes are never judged. A wipe empties
  the verdicts (`CategoryStore.clear`).

<!-- rule:category-gaps -->
> **Current (PROBLEMS.md §826, the owner 2026-12-09):** nothing grows the tree on its own (`CATEGORIES_GROW=0`). What this rule mints is noted as a candidate instead, screened by code and an agent, and added only by the owner - see `tree-candidates`. `CATEGORIES_GROW=1` restores what is written here.

> **Current (PROBLEMS.md §751, the owner's 12.3 audit):** a **confident** writer's category - two or more words with a facet its question points at - is minted after **one** episode (`WRITER_MIN_EPISODES_CONFIDENT`); a lone word still waits for two. "Two or more different questions" below is narrowed to that. The seed gained the storms under extreme weather (tropical storms, heat waves, winter storms; never "hurricanes", the hockey team), rock climbing, and aliases for the subjects the audit found unplaced (crypto, Fed policy words, mortgages, movies, streaming services, spaceflight, iPhones, GLP-1 drugs, concert tours, tankers).

**Where the phrases run out** *(PROBLEMS.md §235, at the owner's direction).*
Two tiles showed what the tree still could not place: "Iran's Pressure
Campaign in the Strait of Hormuz" wore a generic desert (its node was the
seeded `iran`, and a scene may not name a country), and "Fair Haven, New
Jersey's River Road Food Scene" wore WORLD's globe (no phrase matched, so it
fell to a facet). Four changes, none of which moves the §209 rules above:

* **The writer's category grows the tree.** The audit already held every
  written episode's `<<CATEGORY:>>` words. `categories.writer_subjects` reads
  them each sweep, and words the exact reader still cannot place, given on
  **two or more different questions** (`WRITER_MIN_EPISODES`), are minted
  like a live story's subject (`SOURCE_WRITER`), under the facet their
  questions pointed at, then placed by the model with everything else.
  Short words go (`writer_phrase`: "Strait of Hormuz" is `strait hormuz`,
  which still matches the words as written). Because the words are stored
  as written, every older episode that named it is placed from then on.
* **The nearest node by meaning, beneath the phrases** (`category_near`).
  Only when no phrase matches: `resolve_category(near=True)` for a written
  episode's category, and `thumbnails.pick` before it falls to a facet. The
  local sentence model `taste_vectors` uses; a node's own name, at
  `NEAR_COSINE` 0.45 (the right node scored 0.47 and up on every example,
  the best wrong one 0.39). No model is "" - the answer before. Nothing
  is embedded on a request: an unseen text is queued and placed next read. **The sweep
  and the audit read exactly** (`near=False`), so the tree grows the words
  only meaning could place, and the audit still measures the tree.
* **A local branch** (`category_seed.LOCAL_NODES`): `local news` (town
  council, local schools, school board, local elections, zoning) under
  world, `food scene` and `local restaurants` under food culture, local
  events, local business, high school sports - each under the facet it is
  about. When the brief names a town (§194) the writer is offered these
  lines first (`writer_vocabulary(town=)`).
* **Scenes paint geography, never a name.** The scene writer still names no
  country, and now paints a place's real terrain, coastline, waterways and
  architecture ("a narrow strait ... crowded with oil tankers"), and a local
  subject as an ordinary present-day town - a main street, a town hall, a
  school - never a globe or the view from space. Pictures already painted
  keep theirs until regenerated (`tools/thumbnails.py`).

<!-- rule:tree-review -->
> **Current (PROBLEMS.md §826, the owner 2026-12-09):** nothing grows the tree on its own (`CATEGORIES_GROW=0`). What this rule mints is noted as a candidate instead, screened by code and an agent, and added only by the owner - see `tree-candidates`. `CATEGORIES_GROW=1` restores what is written here.

> **Current (PROBLEMS.md §600):** **an edit carries its episodes.** Accepting a remove, merge or rename moves every episode Nando filed under the node: a merged or renamed phrase's to the node it became, a removed one's unfiled (read by the writer's words, §371, then re-filed by Nando, §428) - `category_review.refile`, run by `/api/admin/categories/edit` and once at boot for edits accepted before. Keith reads a node the owner took out, whose episodes were all filed before the edit, as the tree moving - never "Nando may still be filing"; a filing after the edit still is.

> **Current (PROBLEMS.md §599):** the first reviewed tree showed what grows junk - 188 of the 216 nodes grown from searches were junk or duplicates, most of them lone everyday words ("company", "development"). The placer now answers `not_subjects` beside its paths; a node **grown from searches** it names is taken out (`CategoryStore.decline`) and never minted from searches again (`category_declined`, emptied by a wipe - it is derived from listening). A story's subject, the writer's words, the seed and the owner's nodes are never declined. **A lone searched word is minted only when the placer will be asked** (`promote(single_words=)`, `_placer_ready`): with no key it waits. The download carries `examples`, up to three titles filed at each node, so the reviewer sees what a category holds.

**The tree goes out to another reader and comes back as edits** *(PROBLEMS.md
§585, at the owner's direction)*, the pronunciation round trip (§549) for
categories. /admin's Categories page downloads every node as a CSV (path,
parent, source, episodes filed there and below, listeners, any edit already
made) with a fixed prompt (`category_review.PROMPT`) for a Claude chat on high
effort, which returns `action,node,target,confidence,reason` rows: move,
remove, merge, rename, add.

* **An upload changes nothing.** It is read into proposals checked against the
  tree as it stands (a loop, a missing node, a parent that is not a facet or
  node is refused in words); an admin accepts each, or the high-confidence
  ones together.
* **An accepted edit is the owner's and nothing that grows the tree undoes
  it** (`category_owner` table, `CategoryStore.owner_*`): a removed or merged
  phrase is refused by `mint` whatever its source - the sweep, the writer's
  words, the seed at every boot; the placer never moves a node the owner
  placed; an owner's node is never pruned; `apply_owner` re-applies adds and
  placements after the seed, so a wipe keeps them (they are decisions, not
  derived from listening).
* **A merged phrase reads as the node it went into**, like a seed alias, so
  episodes whose words named it still land there. An episode Nando filed at
  a removed node falls back as for any node the tree no longer holds.
* "Forget" on an edit lets a removed phrase grow again and the placer move a
  node again; it never changes the tree back.

<!-- rule:tree-candidates -->
**Nothing grows the tree on its own; an agent screens, the owner decides**
*(PROBLEMS.md §826, the owner 2026-12-09: "There's a lot of redundancy,
nobody checks the changes (an agent should do this) ... the category that
it is put into has to make more sense ... It should also be checked that
the category isn't already there but just worded a little differently or
plural versus nonplural"; "The agent should screen each one, but after the
screening we should have the final say"; "I don't want new thumbnails made
for every new node").* The handoff in `docs/fam-categories-handoff/`
(SPEC, OPERATING-RULES) is the plan this starts; its stage 3 - migrating
the data to the reviewed tree - waits on the owner.

* **One resolver** (`category_resolve.resolve`, `CATEGORIES_RESOLVER`):
  key, alias, then **variant** - the same name as a plural, a UK spelling,
  another order, glue words out - and, only when it names one node, the
  same with a filler word dropped ("industry", "policy", "news";
  `category_normalization.json`); a name with two readings (`giants`) is
  never settled; nearest by meaning only when asked. It never creates a
  node and says which step matched (`category_audit.writer_step`).
  `stories.resolve_category` - every reader of a written category - runs
  it before the phrase match. `CategoryStore.variants_of` is the index.
* **Candidates, not nodes** (`CATEGORIES_GROW=0`): the sweep, the writer's
  words and the story pool's subjects are noted in `category_candidates`
  with their evidence (people who searched, episodes the writer filed under
  the words and their keys) instead of minted; the placer is not asked.
  Derived from listening, so a wipe empties it. A story's subject is
  `SOURCE_STORY` (it was mislabelled `search` and declinable).
* **The screen** (`category_screen.py`): code first - a variant or alias of
  a node is proposed as **another name** for it with no model, a subject
  never offered alone is not a topic. Then one batched agent call a sweep
  (`CATEGORIES_SCREEN`, the placer's model) **shown the real tree** - the
  whole branch of each top-level category the candidates point at, the
  first level of the rest, each candidate's nearest nodes by meaning - which
  must choose an **existing** parent, give the runner-up it rejected, a
  display name and a kind, or say alias / not a topic / wait. Code holds
  the answer to the rules: an unknown parent, deeper than
  `CATEGORIES_MAX_DEPTH`, a lone child (not a place), a person or a company
  outside the seven, a name that is itself a variant of a node (-> alias),
  or evidence below `CANDIDATE_MIN_EPISODES` and `CANDIDATE_MIN_PEOPLE`
  within `CANDIDATE_WINDOW_DAYS` -> **wait**. Only the phrase, counts and
  the writer's titles reach the model, never a question.
* **The owner's final say** (/admin "Proposed categories",
  `/api/admin/categories/candidates`): another name for a category
  (`owner_alias`), add under a parent (`owner_add`, the phrase then an
  alias if the name differs), or not a category (`owner_refuse`, never
  proposed or grown again). Each is the owner's own edit (§585). Their
  answer is kept beside the proposal; `report` counts agreement. **The
  agent never changes the tree.**
* **The owner's uploads are held to the same check**: an add or rename to
  a variant of a node already there is refused in words.
* **Health** (`category_health.check`, /admin "Tree health"): blocking -
  two names for one subject, an alias that is a node, a missing parent,
  too deep, stored depth wrong, a never-alone subject as a node; reports -
  a filler-word likeness, a lone child, a top-level category too wide,
  dormant, candidates waiting 30 days. The seed fails only the never-alone
  check (`eating disorders`, `sexual abuse`), which the migration fixes.
* **No first picture for a node that has none** (`THUMBNAILS_NEW_NODES=0`):
  it borrows the nearest painted one above it, as tiles already do; a node
  named by hand is still painted. Broad nodes' extra pictures (§778) are
  unchanged.

> **Current (PROBLEMS.md §827, the owner 2026-12-09):** stage 3 is built - see `tree-reviewed`. The owner runs it from /admin.

<!-- rule:candidate-queue -->
**Only what makes sense to add reaches the owner** *(PROBLEMS.md §829, the
owner 2026-12-09, on /admin's Proposed categories at 363 waiting: "This
proposed categories is in a terrible format and lets in way to many
categories. These should be screened and should only show up if they
actually make sense to add to the tree.")*

* `category_screen.queue` returns as `candidates` only a **new category the
  agent placed** that `settle` left as `add` - an existing parent, not too
  deep, no lone child, no person or company, no twin - and that still
  clears the evidence bar. Each is a card: its name, where it would sit,
  the agent's reason in full, up to three of the writer's titles, the
  evidence; one decision (Add it / Not a category / Somewhere else).
* Everything else is **screened out** and folded: counts of not-topics,
  thin evidence and those the agent has not seen, and a list of the
  **agent's** other names (Accept / Never). Code's variants are counted,
  not listed: the resolver already reads them as their node. An agent's add
  whose evidence has aged below the bar counts as waiting. A waiting
  candidate comes back when its evidence grows (`pending` rescreens it).
* Nothing is applied by the agent: the screened-out stay proposals; the
  owner's answer is still their own edit (`tree-candidates`).
* The agent is told the bar for `add` is high: a narrower slice, an angle
  or one story inside a category that exists is an alias of it.

<!-- rule:tree-reviewed -->
> **Current (PROBLEMS.md §834, the owner 2026-12-09):** the owner's names need only a letter, not a word `words_of` keeps (`bp`, `3m`, `s p 500`); a display name may carry accents and "+" (`label_spellings`); a seed alias shadowed by an owner's node is not a health failure. New nodes come in add-only batches (`category_additions.py`), run from /admin "Add new categories" (Preview, then Run with `add`) or `tools/add_category_nodes.py`, with their short forms as the owner's other names; stage 3's run leaves the owner's later additions alone. **Text matching** (`CategoryStore.match`): accents are folded and a closing "+" reads "plus" (`categories.fold`, in `normalise` too); a display name the tree spells differently is another name for its node ("McDonald's"); a name of short words only is found by its display name as written, case and all ("BP", "AT&T", never "high bp"); a name with an everyday second reading (`category_context.json`: Target, Shell, Ford, SEC, F1 teams, clubs that are cities) files a text only beside a cue word or its parent's name. The resolver is not gated.

**The reviewed tree is the owner's, moved in by one run they start**
*(PROBLEMS.md §827, the owner 2026-12-09: "Once 1 and 2 are done build
stage three"; on the 18 reviewed names the old rules refused - "US
politics", "Formula 1", "Elections", "Music" - the app's rules change, not
the names).*

* **The owner's names** (`SOURCE_OWNER`) may hold a short word or a number
  and may be one of the fixed tags' slugs (`elections`, `energy`,
  `commodities`, `space`, `sleep`, `sports business`, `music`): the
  category *is* the tag, one key in `taste`. They still need one word
  `words_of` keeps, which indexes them; `match` checks the rest in order
  ("tell us about politics" is not `us politics`). **Nothing grown may**:
  the sweep, the writer and stories keep the old rules. A top-level
  category is never a node. `energy` is the one whose places differ - the
  tag's heading is science, the tree's business - and both stand.
* **Display names** (`set_label`, `category_labels`) are the owner's and
  survive a wipe (`apply_owner`).
* **`category_migration.py`**: the handoff's eleven categories folded to
  the eight (World's topics under `world`, News & Politics a topic under
  it; Entertainment, Lifestyle, Arts & Culture topics under `culture`);
  every step an owner edit (§585) - add, place, fold (`merged`: an alias
  and a soft delete), remove; episodes moved before their node folds; a
  guessed name (`needs_review`) moves but is `removed`, not an alias,
  listed for the owner; the alias table loaded as merged phrases; follows
  remapped, one kept where two met; a donor's picture renamed, none
  painted; then SPEC 9's checks. `plan` writes nothing; a second run
  changes nothing; it refuses while a category has no map row.
* **/admin "Move to the reviewed tree"**: Preview, then Run with the word
  `migrate`, in the background. Never run from code or a deploy.

<!-- rule:no-inverted-pyramid -->
Note this **replaced an earlier rule** that said to open with the answer
immediately. That was news-writing — the inverted pyramid — and it is the
opposite of story structure. The opening should be concrete and open a question,
not state the conclusion.

> **Current (PROBLEMS.md §930, decision D3a):** reversed. Every episode is
> the four-part frame of `rule:structured-scripts` - the lede says what
> happened, in particulars; the nut graf says why it matters now; then the
> body; then the close. A lede that hides what happened for suspense is a
> delay. "Do not state your conclusion" argued with that frame on every
> episode and is gone from the prompt. One contract (`episode_contract.py`,
> `rule:one-contract`) checks the frame, the ending and the voice's text for
> every writer and every format.

<!-- rule:one-contract -->
> **Current (PROBLEMS.md §1041):** with `BODY_BEATS` on (**off** until the owner has
> compared the two) the contract also counts whether the body follows from itself -
> `beat_rules.CODES` - and never holds a top five to it. The owner, 2026-12-31:
> "Loosen the body only": there, no short sentence is asked for and long ones may run;
> the lede, nut graf and close keep "one per part". The one revision may join two
> sentences and never with a cause the script did not have.
> **Current (PROBLEMS.md §1012):** the one revision ahead of the tap sends back
> only the sentences it changes, by number (`REWRITE_EDITS`, on since 2026-12-31;
> the owner: "Turn it on"), and code puts them in (`script_edits.py`). An edit
> the script is no better for is left out, and so is one that drops a figure and
> keeps what it counted, takes the score out of the lede or is half a sentence.
> `0` asks for the whole script again, which is not shown the live state.
> **Current (PROBLEMS.md §1011):** with `STORY_FRAME` on (**off** until the owner has
> compared the two) the contract also counts how an episode opens and lands -
> `frame_rules.CODES` - and a close is held against one earlier sentence at a time,
> because a callback is made of the story's own words and a recap says one again.
> A missing turn is counted, never asked to be filled ([depth-not-words]).
> **Current (PROBLEMS.md §980):** with `WRITE_FOR_EAR` on (the default since §981), the
> contract also counts the rhythm the voice needs - `ear_rules.CODES`: the
> average sentence, three long ones running, a short one in every part, one
> figure to a sentence, one question, no dashes, no labels - and the one
> revision ahead of the tap is asked to fix them. Nothing is rewritten or
> dropped for them at a tap.
**One contract for every script** (§930): `episode_contract.check` is the
only place a finished script's shape is judged - lede, nut graf, close
present; the close not a question, recap or tease; no sentence over the
kind's limit; nothing the voice cannot say. The JSON reader, the tagged
reader, the prose writer and the audits call it; none keeps its own copy.

## The problem that matters most right now

<!-- rule:writing-is-the-problem -->
**The scripts are not good enough.** Not the voice - the writing. That is the
product, and it had received almost no attention next to the plumbing.

The prompt was the cause. It told the model that hitting a word count was "the
most important requirement", asked for "a one-line hook (about 146 words)", and
imposed the same five beats on every topic - so for a golf recap it had to
invent something to fill "the main debate or open question". Padding and
invention were being requested. Both prompts have been rewritten around what
makes a briefing worth hearing; that rewrite is untested against real output.

The endings were then rewritten again (PROBLEMS.md §48) to stop teasing the
next episode. **Also untested against real output** - it was written without an
API key, so nobody has yet heard an episode that ends under the new rules. This
is the first thing to check.

<!-- rule:write-py-loop -->
`python write.py "<query>" --minutes 3` prints a script in seconds without
generating audio. That is the loop for improving this, and it is a judgement
call rather than an engineering one.

<!-- rule:inputs-not-prompt -->
**And a second cause has since been found and fixed, which was never a prompt
problem at all** *(PROBLEMS.md §82).* Three of the four complaints about
quality came from what the prompt was *given*, not from what it said: the
question was searched verbatim, so `Nvidia` returned a company explainer on a
day the company had done something; the evidence packet carried no dates, so an
episode was asked to choose between "last night" and "two days ago" with
nothing to choose on; and duration was a word count, so more minutes bought
more words on the same material. **No amount of prompt work would have fixed
any of those.** `episode_intelligence.py` decides what to search for before the search
is called, `research.build_packet` now dates and grades every source, and
`DEPTH_BANDS` says what each band of minutes is *for*.

<!-- rule:third-cause-opening -->
**And a third cause, which was the largest of the three and was also not the
prompt** *(PROBLEMS.md §108).* The reported failure was specific: the first
couple of sentences make no sense as a response to what was typed, and the
rest of the episode is almost perfect. That shape is two texts written under
two conditions, and FAM was producing exactly that - a from-knowledge cover
half with no brief and no evidence, speaking while the researched half read.
**Everything that traded the opening for time to first audio is now gone**:
the cover, the search tool on the writing call, and the EI skip on
unresearched episodes (`EFFORT=low` went too, and came back in §129 at the
owner's direction). Nothing is written until the writer holds the
brief and the evidence, and the prompt asks it to decide the whole piece
before it opens. Unheard - there is no key here - and it is the first thing
to listen for.

<!-- rule:brief-above-script -->
**`write.py` now prints the brief above the script, and that split is the
point.** A weak episode is either a weak brief or a weak script written from a
good one, and those have fixes in different files. Read the EI block first.
`--no-ei` runs the pre-EI path for comparison, and `tools/ei_eval.py` is the
twenty-prompt milestone.

<!-- rule:examples-lever -->
> **Current (PROBLEMS.md §1041):** with `BODY_BEATS` on (off by default) the three
> structured examples have their middle told in beats (`examples/beats/`).
> **Current (PROBLEMS.md §1011):** with `STORY_FRAME` on (off by default) the writer is
> shown `examples/frame/`, the ear examples with new openings and closes.
> **Current (PROBLEMS.md §980):** with `WRITE_FOR_EAR` on, the writer is shown
> `examples/ear/` instead: the same facts in the voice's rhythm. Off, nothing
> loads them. Off until the owner prefers the scripts
> (`tools/length_eval.py --arms ear`).
> **Current (PROBLEMS.md §625-§630):** still twelve examples and no pairs. A three-minute comparison and six before-and-after pairs were written, adopted, **measured, and taken back out**: on 44 held-out questions nothing improved and the grader marked storytelling lower (-0.41 [-0.77, -0.05]). They are in `examples/candidates/`, unloaded. **A candidate that passes the gates is not yet a gain: run `tools/editor_eval.py --compare` before it is adopted.**
> **Current (PROBLEMS.md §286, §287):** twelve examples - one each at 1, 4 and 5 minutes and nine at 2 minutes across the facets, three of them from the owner's own listening - each shown with its minutes beside its words, so the writer sees what a length holds and a range of subjects.
**`examples/` is the strongest lever on the writing, and it now holds one.**
Briefings dropped in there are shown to the model as the house voice. Rules
describe a style loosely; examples are matched closely, so two or three good
ones move the output more than any amount of further prompt wording. Prefer
adding an example over adding another rule. Nobody has written one yet, so the
strongest available lever on the remaining problem is untouched — and unlike
the rest of this list it needs taste rather than a key.

<!-- rule:episode-quality -->
> **Current (PROBLEMS.md §948, Phase 6 of `docs/EPISODE_QUALITY_PLAN.md`):** a listening sheet sits beside the 1-5 scores - twelve kept episodes, four per surface, the same six yes / no questions (opened on the subject, could repeat it, heard the parts, ended on purpose, every word right, clean), kept as `listen_*` labels (yes 5, no 1) and never among `METRICS`: the grader is still calibrated on the six metrics alone. /admin's Listening sheet card plays each as a replay; `tools/script_audit.py --weekly` (or that card's Weekly audit button) is the week's Markdown for PROBLEMS.md.
> **Current (PROBLEMS.md §711):** a code score is read against the house examples' own score on the same measure (`house_benchmark`, the page's first row), not against 1.00; code storytelling only checks the ending, so it is shown as an "ending check" and never moves Overall - only a trusted grade of it does; the report gives the same means by origin, story shape, writer and effort, and length.
**Episode quality is measured, by category, three ways** *(PROBLEMS.md §309,
at the owner's direction: "properly categorize episode quality based on their
category/subcategory in the tree ... information quality, story flow,
information depth, repetition of information, the quality of the hook and
storytelling ... real ways to measure the quality of these and act on
them").* `episode_quality.py` keeps one row per written episode, written
beside `category_audit.note` at every place a script is cached, and scores
those six:

* **in code, on every episode, for nothing** - proxies, said as proxies, each
  with the sentences that cost it points;
* **by a model grader, after the script, never in front of a listener** - a
  stronger model than the writer, a described 1-5 scale, a quote from the
  script behind every score or the score is dropped; `QUALITY_GRADE` is
  `off` until the owner sets a budget (`ahead`, `all`), capped by
  `QUALITY_GRADE_DAILY`, never on staging;
* **by listening** - how far each account got (`/api/progress` carries the
  episode id): an exit in the first twenty seconds is the hook's measure, 85%
  heard the story's.

What does not move: **a grade is not trusted until it agrees with the
owner's own scores** (`CALIBRATION_MIN` episodes within one point), and until
then it is shown, marked, and nothing ranks on it; **every measure is checked
against listening** - one that does not predict how much was heard is
reworded, not optimised; **an episode is placed against the tree as it is
when the report is read** ([one-category]), rolls up into every ancestor,
is not ranked below `QUALITY_MIN_EPISODES` (the page points to its nearest
ancestor with enough), and is held to
its own heading, never the whole product. `/admin`'s Episode quality page
(beside Feedback since §310), `tools/quality_report.py`, and `write.py` / `tools/ei_eval.py --script` print
the same measures. Nothing here changes what is written; it is how a change
to the writer is judged.

<!-- rule:trending-searches -->
> **Current (PROBLEMS.md §192):** five are shown (`TREND_SHOWN`), in a smaller bubble, so all five fit on the screen.
> **Current (PROBLEMS.md §190):** shown under the search page's two bubbles whenever the box is empty and nothing is attached (not only on focus), as one full-width bubble per search, and ranked by how many listeners searched the question in the last two hours (`TRENDING_SEARCHES_WINDOW`, distinct listeners, plays break ties) - a question nobody searched in that window is not offered. Still current episodes only, still cache-only.
- **Trending searches** *(§182, at the owner's direction)*: focusing the empty
  search box draws five to ten other listeners' searches whose episodes are
  still **current** (`/api/searches/trending`: searched episodes only, most
  played first, one per question, no explicit episode), so a tap lands on an
  episode already written. It reads the cache and nothing else - it never
  generates, and an empty list is drawn as nothing. A chip shows the
  episode's title (or the question through the speller) and sends the
  question at the length its episode was written for.

<!-- rule:autocorrect-at-send -->
> **Current (PROBLEMS.md §247, the owner 10.10):** Go Deeper's typed box and What's next's search box are corrected at send the same way (`acCorrectQuestion`), with the keyboard's own correction on; a swap is no longer taken outright when another fix is `SWAP_OUTWEIGHED` times as common ("supr" is "super", not "spur"). **What the speller cannot fix, EI does**: a word nearly the name of something real is that thing ("general automics" is General Atomics) - EI resolves the subject and searches the real name, never the typo; the gate counts a respelling (`_respelled`) as the same subject, so the correction is no longer reverted to the typo; the writer is told never to report the misspelling as a thing that does not exist.
- **A search is corrected as a whole when it is sent** *(§182)*. The
  word-by-word pass (§142) only saw a word once something followed it, so
  the last word of every search was never corrected. `runSearch` asks
  `/api/spell` for every word not already answered (waiting at most
  `AC_SEND_WAIT_MS`; a pause pre-asks the word being typed - a spell lookup,
  never a prefetch). The question keeps a word the listener put back; the
  **title never shows a misspelling** - it takes every correction, EI and the
  writer are told to spell titles correctly, and a title made from a
  question goes through `autocorrect.correct_text`.

<!-- rule:search-bar -->
> **Current (PROBLEMS.md §1047, the owner's landing page plan):** DailyFAM carries **a door to this bar** under its grid: the same words, read from this box's placeholder, and a mic. It holds no text. A tap opens searchFAM with the caret here; its mic opens searchFAM listening, the way "hey FAM" does. Attach, Length, Voice, Private and trending searches stay here only. With words or a file already in this box, its mic opens the box instead, as there is no mic here then (§643). Both clients since §1048.
> **Current (PROBLEMS.md §643, the owner's pick of 11.16, bar-focus-go: C):** the go arrow **takes the mic's place** - one slot, the two crossing on the icon swap - while something is typed or attached, and the mic is back when the box is empty; attach never moves. "The mic and attach on its right" below holds for an empty box.
> **Current (PROBLEMS.md §637, the owner 11.16):** the third bubble is a **lock with no word on it** (`private-search`); the page keeps its colours while it is on. "Charcoal" below is superseded.
> **Current (PROBLEMS.md §305, the owner 10.23):** the length a search opens on, and returns to every time somebody comes back into the app, is **one minute**, not two (`DEFAULT_LENGTH_MINUTES`); the Length bubble still offers 1-5, and the Voice bubble is unchanged. Where the text below says two minutes, read one.

> **Current (PROBLEMS.md §332, the owner 10.28):** the standard length is **a minute and a half** (`DEFAULT_LENGTH_MINUTES` and `DEFAULT_MINUTES` 1.5): "2 minutes feels too long and 1 minute feels too short". The Length bubble and Go Deeper offer 1, 1.5, 2, 3, 4 and 5. Where the text says one or two minutes, read 1.5.
> **Current (PROBLEMS.md §510, the owner 11.9, "Rock Lead Theory"):** a named subject outranks the category **only on the category's own facet** - a grown `lead` node under science drew a golf episode "in the lead" as a lump of metal.
> **Current (PROBLEMS.md §282, the owner 10.15):** a third bubble, **Private**, is searchFAM's incognito for one search (`private-search`); while it is on the search page is charcoal in either theme.
> **Current (PROBLEMS.md §219):** the Length menu offers **1, 2, 3, 4 and 5 minutes** (`SEARCH_LENGTHS`); the server still accepts up to ten, so no installed client is refused.
- **The search page is Google's shape** *(PROBLEMS.md §190, the owner's 10.1
  packet with a Google screenshot)*: one rounded bar holding the question,
  with the mic and attach on its right and the go arrow only once something
  is typed or attached; under it two bubbles, **Length** and **Voice**, which
  open their menus and **never print the current choice** (the menus tick
  it); under those, trending searches (`trending-searches`). **The length is
  two minutes again every time somebody comes back into the app** - the page
  loading, or returning from the background (`DEFAULT_LENGTH_MINUTES`,
  `visibilitychange`); a length is chosen for one search, not kept.

<!-- rule:player-layout -->
> **Current (PROBLEMS.md §804, the owner 12.7: "use the aerospace picture for SpaceX episodes"):** an episode whose words name SpaceX or Starship wears the approved `aerospace` picture on its tile and in the player, ahead of its category and the tree (`thumbnails.NAMED_PICTURES`, whole words, checked first in `pick`). While that picture is not approved the ordinary choice stands. A name joins that table only at the owner's direction.
> **Current (PROBLEMS.md §778, the owner 12.4: "limited to the most searched topics ... don't keep making more"):** **only the most searched broad nodes hold several pictures.** §507's "each facet and each node directly under one" is superseded: the sweep paints `node#2`... only for the `THUMBNAILS_BROAD_NODES` (10) nodes directly under a facet with the most kept searches filed at or beneath them, and for the facets themselves (a facet counts every search under it, so it is not ranked against them), each with at least `THUMBNAILS_BROAD_MIN_SEARCHES` (3) (`thumbnails.most_searched_broad`; `app._searched_nodes` supplies the count). With no count - a tool offline, an unreadable cache - no extra is painted. Extras already painted stay and are worn; none is deleted.
> **Current (PROBLEMS.md §771, the owner 12.4: "go with 1, and use it everywhere"):** **a house episode may carry its own picture** (`HouseEpisode.picture`, a file in `static/house/`), and "What Is FAM" does: the owner's pick of five drawn options, headlines funnelling through the chevron into one voice (a drawn graphic with FAM's mark in it, kept by him over a painted scene, §772). It outranks the category's picture on every surface because `app._player_picture` asks `house_episodes.picture_for` first - the player, the homepage's phone and list, a shared link's drawn previews, a playlist page, the catalogue and profile rows. It is served at `/api/thumb/house.<name>?v=<crc>` so every check that takes only an `/api/thumb/` path (a vibe, a feedback report, a share page, the iPhone) takes it unchanged; `house.` is a row no category has. Only at the length the house words are kept at, or with no length given: the same question at another length is a researched episode (§766) and wears its category's picture. A missing file falls back to that picture. A second house picture is a field on its episode and a file, nothing else. §772 gave the website's other two their own the same way, and those are paintings in the app's style (a father and son fishing off a dock; a woman walking a dog above a town) after the owner refused flat graphics for them as "too simple".

> **Current (PROBLEMS.md §751):** §282's named subject outranks the category's picture only when it is **deeper than the category** and the words name nothing **under the category itself** - a sibling topic ("stadium dates" -> live touring beside pop music) or a deeper node beside words that confirm the category no longer takes the picture. A broad node's pictures are chosen by the **scene that shares most content words with the question** (`thumbnails.scene_words`), the hash only among equals - no model, so the choice never changes once a vector arrives. The player gives up a tile's picture when the written episode is on another branch (`keeps`, see `one-category`).

> **Current (PROBLEMS.md §742, the owner 12.2: "Repeat thumbnail on the same screen should never happen"):** **no picture twice on one screen.** Every response that draws a screen of tiles - the rails page (guest and account, every section and View more's continent groups as one screen), View more, Explore New - passes its tiles through `thumbnails.spread` once they are final: a tile whose picture another already wears takes another of its node's pictures, else one of a painted node above it (marked borrowed), else **no picture** - never one from another branch (§507). Each picture stays with the first tile on its own node's picture that wears it, else the first borrower; the tiles that move are then served in screen order around every picture still held, so none blanks a tile above it. One question twice is one episode and may share. View more's head is held by the client, which sends its pictures (`taken`), so its page is given none of them. Long lists (Explore's category rows, the A to Z catalogue, search's rows) repeat no closer than `LIST_PICTURE_WINDOW` (12) rows. The player opened from a tile keeps the tile's picture (`fromTile`), so this reaches it - and View more never overwrites the rail's copy of a tile (`myFamTopics`), since a picture is chosen per screen; a vibe or share card drawn later still wears the episode's own. **A tagged tile reads its words inside its own facets** (`thumbnails._within_facets`): with no category, a node the words name on another facet's branch is another sense of the words - §510's rule for a category - unless nothing under the tile's facets is named. **A watcher tile's category is its subject's node** (`watch._subject_node`) unless the words name something beneath it (a follow of the NFL whose event is an Eagles signing wears the Eagles, read inside the facet): "Luka Doncic ... retiring in Los Angeles" for a Lakers follower and a Dodgers lockout story both wore a city node's picture under WORLD, because the city tied the team on depth and won on its name.
> **Current (PROBLEMS.md §690, the owner's 11.24 packet):** the button top left is the app's **back arrow, the double chevron («)** - "Change to back arrow double chevon" - where the Home logo was (§255). It does exactly what it did: minimises, never stops. "Home logo" below is superseded.
> **Current (PROBLEMS.md §637, the owner's 11.16 notes):** **captions are off at the start of every episode** - "even if you listen to it with close captions before I want to reset every time to be off" - so nothing is remembered on the device (§519's `fam.captions` is removed where it was written). On, they show **everything said so far**, the spoken sentences dimmed above the one being read, in a box that scrolls: it follows the voice until the listener scrolls back, and follows again once they return to the newest line. Nothing ahead of the voice is drawn. "Remembered on the device" and "one sentence at a time" below are superseded.
> **Current (PROBLEMS.md §519, the owner's 11.9 packet):** **closed captions are a labelled CC pill** beside the queue (one tap, on or off, and the choice is remembered on the device for the next episode); on, they are read **over the picture** - one sentence at a time (§127) in large type on a dark card, a copy button and an X in its corner, a swipe down closes it - never a sheet at the bottom, which hid the transport. **The transport** is five slots (four that shrink with the screen, a 74px middle one), play dead centre in the middle one, the ±15 and next glyphs bare (no outlined circles) with the 15 readable inside its arrow; the first slot is empty to balance the next button. Share, vibe and save sit 24px higher, clear of the sources pill. The tab labels read **dailyFAM / myFAM / yourFAM** (lower-case first letter, as the wordmarks).
> **Current (PROBLEMS.md §507, the owner 11.9, "this rock is everywhere"):** a picture is **borrowed, never hashed**: past the episode's branch and the facets its category and words fall under (strongest first - the category's facet, then the facet of the deepest node the words name, then a named sport, then keyword count; never alphabetical), an episode nothing places has **no picture**, reversing §193's "never missing" and §214's "every tile" for that case. **A broad node holds several pictures** - each facet and each node directly under one, `THUMBNAILS_BROAD_PICTURES` (4) - as rows `node#2`, `node#3` beside the node's own; the sweep paints them after every node has its first, telling the scene writer what the others show. An episode wears one of its node's pictures chosen by a hash of its words (`thumbnails.choose_picture`), so it is random across episodes and the same on its tile, player, vibe and share card.
> **Current (PROBLEMS.md §363, the owner 10.31):** when the words name several subjects and the deepest is unpainted, the borrowed picture is the **most specific** painted one any of them reaches (a painted team beats another subject's league); an episode's category still walks its own branch first (§209).

> **Current (PROBLEMS.md §282, the owner 10.15):** a picture follows the category **unless the words name a specific subject on another branch** - a league, team or person at `thumbnails.SUBJECT_DEPTH` or deeper (`_named_subject`): a Seahawks odds episode filed under sports betting wore the betting node's poker chips. Then the subject's picture (or its branch's, borrowed) is drawn, on the tile, the player and the vibe alike; the category is still the episode's for everything else (`one-category`). Words naming only a facet or a sport never outrank it (§209's boxing case).
> **Current (PROBLEMS.md §255, the owner 10.12):** the down arrow top left is the **Home logo** - DailyFAM's tab glyph, the house - doing exactly what the arrow did: it minimises and never stops.
> **Current (PROBLEMS.md §247, the owner 10.10):** a searched or Go Deeper episode's picture **follows its category, not the typed words**: EI's brief names a `category` before the first word, put on the live track beside its title (`live_captions.publish_category`), and the writer's replaces it; `/api/episode/card` draws from the written category, else the track's (`app._playing_category`), and says `placed`. The player asks again as each title lands and lets a placed picture replace a word match - never the picture of the tile that opened it.
> **Current (PROBLEMS.md §214, the owner 07/10):** rail tiles borrow too: `topics.Topic._thumb` draws through `thumbnails.pick_for_tile` - its own node's picture, else one borrowed in the player's order, marked `thumb_borrowed` - so every episode on the interface has a picture while any is approved. The unpainted node is still painted first. Where the text below says a rail shows the drawing, read "borrows".
> **Current (PROBLEMS.md §193):** the picture is centred in the space between GO DEEPER and the title, not pinned to the top under the arrow. **Every episode has one**: `/api/episode/card` answers from `thumbnails.pick_for_player`, which borrows - the nearest painted ancestor, the words' facet, else one approved facet picture chosen by a hash of the words - where a rail would show the drawing (9.30 #7 is about many tiles wearing one picture; the player shows one episode). A borrowed picture (`fallback`) is asked for again when the writer's title lands. The mini player shows the same picture, its whole height with the sides cropped.
> **Current (PROBLEMS.md §192):** GO DEEPER is at the top where "Now playing" was (nothing says now playing), a fifth shorter; the picture is its own 4:3 shape at the top, never stretched over the whole screen; share, vibe and save stand one above another on the right above the transport, and the ⋯ menu offers vibe and save too; the queue stays bottom right.
- **The player is Spotify's layout** *(PROBLEMS.md §190, the owner's, with
  Spotify screenshots)*: a down arrow top left (the old X, top right) that
  minimises and never stops (§142); the three dots top right open the menu;
  the episode's picture is behind the title (`/api/episode/card`'s `thumb`, a
  tile's own picture first); the title, with **nothing** where Spotify names
  the artist; the sources where Spotify's green button is, right of the
  title; the transport (±15s stays, `transport`), the next button when a
  playlist or the queue has a next; **GO DEEPER** where Spotify's mood chip
  is, bigger, in its pill; share and the queue bottom right; the closed
  captions in a sheet at the bottom, shut until slid or tapped up (open is
  on). **The menu** is Spotify's, with the owner's changes: a header of the
  title over the searcher, Share, Closed captions · On/Off, Add to playlist
  (a myFAM mix, `/api/episode/topic` as the old (+) did), Remove from this
  playlist (only while a myFAM playlist plays), Add to Queue, Go to Queue.
  Spotify's "Exclude from your taste profile" is **not** offered - it is the
  "not interested" control `no-not-interested` (§171) rules out, so it waits
  on the owner. **The searcher** is a handle only when that listener turned on
  `searches_public` (Settings, off by default) and is not the one listening;
  the response carries no id.

<!-- rule:dailyfam-catalogue -->
> **Current (PROBLEMS.md §499, the owner's 11.3 packet):** beside each row's length and plays, the day the episode was made: "Today", "Yesterday", "2 days ago" … "6 days ago", then the date ("Oct 28", the year added once it is not this one). Counted in calendar days on the listener's device (`episodeDayLabel`), from the server's `sourced_age_seconds` - an age, never a clock reading. Search results draw the same line.
> **Current (PROBLEMS.md §255):** the bookshelf that opens it is on search's top left, no longer in DailyFAM's header.
- **Search DailyFAM opens on an A to Z catalogue** *(PROBLEMS.md §193, the
  owner's sketch)*: before anything is typed, the screen behind myFAM's
  header button lists every cached episode other listeners made
  (`/api/myfam/catalog`: the same rows and rules as `/api/myfam/search` -
  your own left out, archived never, replay only), alphabetically by title
  under a sticky letter per run; case and leading punctuation ignored,
  anything not starting with a letter under "#" at the end; one row per
  title, the most played. Typing swaps it for the closest matches
  (`rank_similar`, unchanged); clearing the box brings it back.

<!-- rule:explore-live-rails -->
> **Current (PROBLEMS.md §1000, the owner's screen reorganization, phase 3):** the two rails, their searches, the sport filter and the Tiingo credit sit at the top of myFAM's **Playlists** page, above "Your playlists", and are off Explore. The same component, moved whole; the name `explore/live` stays. They step aside while the public playlists are being searched. DailyFAM's strip is untouched.
> **Current (PROBLEMS.md §859, the owner 12.10: "the final score should only show at the front of the list if the team is one of the users favorites teams, if not it should slide to the back of the games list"):** under All, a final none of whose sides is a team the listener starred or a school they chose is at the **back** of the Sports rail, after the games to come (`topics._finals_last`; a game theirs only through a followed league counts as anybody's). Their own teams' finals keep their place after what is live. §803's "after what is live and before what is to come" below is history for everybody else's finals.
> **Current (PROBLEMS.md §853, the owner 12.10: "it should show every teams next game within the week(only one per team, unless 1 team hasn't played yet and the other has) in chronological order, with the users favorited teams showing first even if they are playing later"):** a picked sport or league is no longer its day. The rail is **each team's next game** in the pick (`topics.next_games`): under way or starting in the next `WEEK_HOURS` (seven days), soonest first, kept only while it is the first game listed for at least one of its sides - so a team shows twice only when its later game is the next one of a team not yet listed. The listener's own teams' games lead whatever their day (`_rails_out`'s stable sort). **No finals under a pick** - a finished game is nobody's next; All keeps §803's finals. A game to come carries `card.starts_at` (epoch seconds) and both clients say its day from it; `starts_utc` stays for old clients (`rule:old-clients`). The empty line is "No <pick> games this week." The pill drops a grid of leagues - All sports, then the twelve most popular first, three same-sized squares a row with FAM's lettering (no league logos are held) and the name under each on up to two lines, scrolling inside itself; no sport step. The pick's label is sized first in its row on the phone, so it is whole while there is room (`large-text` still holds). §839's "every game on those leagues' cards today" below is history.
> **Current (PROBLEMS.md §839, the owner 12.9: "pick a sport and league to show for sports. American Football-->NCAA should then just show all of the college football games that day and nothing else. It should default to all every time someone opens the app"):** a pill beside the Sports heading (All on every open, held in the page, never stored) opens a sheet of sports, then a sport's leagues (a sport with one league picks it). A pick sends `leagues=` (keys of `topics.SPORT_FILTER_LEAGUES`) to `/api/explore/live`, and the Sports rail is then **every** game on those leagues' cards today (`followed_games(..., every_game_in=)`: live, final in `FOLLOWED_FINAL_HOURS`, to come in `LATER_HOURS`) - no `major_game` gate, no popularity, no cap - their own teams' first. Markets is untouched.
> **Current (PROBLEMS.md §803, the owner 12.7: "Display final scores too. Not just upcoming games"):** after a listener's own games and the popular ones under way, the Sports rail shows how the major leagues' games ended in the last `FOLLOWED_FINAL_HOURS` (the scoreboard's final, never a model's), latest first, taken in turn across `LATER_LEAGUES`, at most `FINALS_PER_RAIL` (8) - then the games to come. `topics._later_today(..., final=True)`.
> **Current (PROBLEMS.md §769, the owner's 12.3.26 II packet):** the team search answers with **every** team when nothing is typed (it was the first 200 by name, so the NBA ended at Brooklyn), and its top row is the server's: NFL, NBA, MLB, NHL, NCAAF, NCAAM, NCAAW, then the rest (`app.TEAM_SEARCH_LEAGUES`). A league opens on a row that **follows the whole league** (`topics.followed_leagues`, `LEAGUE_FOLLOWS`): every game on its card is then the listener's own, a college league's only with a side in a major conference or the week's Top 25 (`_league_game`). A college sport has a second row: **Top 25** (the AP poll as the sweep read it, in order, each team with its game on today's card; not drawn when no poll is held) and the SEC, Big Ten, Big 12 and ACC. `league` on a row is kept for installed clients; `groups` and `conference` are what the new screens read.
> **Current (PROBLEMS.md §746):** soccer clubs, WNBA teams and every college side are followable - a star on their card, found by the team search with their league - and their games are the listener's own, a club matched by any of its names (`followable_teams.same_team`), a school by the name chosen.
> **Current (PROBLEMS.md §739, the owner 12.2: "The Lakers (a team I follow) are playing today and it's not being displayed"):** a listener's own games are `topics.followed_games` - the pool's tiles, then the sweep's day cards in any league (live, final in the last `FOLLOWED_FINAL_HOURS`, or starting within `LATER_HOURS`), ahead of every cap; the sweep asks tomorrow's UTC date too, since a US evening game starts past UTC midnight. A card with no story held taps `game-<league>-<id>`, answered from their own games only. A card prints only the server's `why`: never "Popular" on a game no follower count put there.
> **Current (PROBLEMS.md §731, the owner's 12.01 packet):** Markets holds `MARKETS_RAIL_SIZE` (20) prices - theirs, the big movers, then the rest of the sweep's fresh prices ("Watchlist") - and Sports adds up to `LATER_PER_RAIL` games starting in the next `LATER_HOURS` in the NFL, NBA, NHL, CFB, NCAAB and MLB ("Later today · NBA"), from the held pool then the sweep's day cards. Every followable card, theirs too, has a **star** in its bottom right that stays: a check once followed, and pressed again it unfollows (`/api/follow/remove`), both under the five-second Undo. Both headings are always drawn, each with a search on its right: teams from the tree's seed (`/api/teams/search`, no network), stocks from Tiingo's search with prices (`/api/markets/search`) - the one request a listener's typing makes, kept a day per query and capped at `MARKET_SEARCH_DAILY` a day. "Neither rail draws when it holds nothing", "only what's live" and the + below are history.
- **Explore's live rails** *(PROBLEMS.md §726, the owner 12.1: "build B, but
  take away the big yellow plus in the top right"; "sports on a rail above
  markets")*: at the top of Explore, above the chips, a **Sports** rail
  above a **Markets** rail (`topics.score_rails`, `/api/explore/live`).
  Each is the listener's followed teams or companies first (the cards of
  DailyFAM's strip, §720), then at most `POPULAR_PER_RAIL` popular ones:
  games **under way** ranked by how many FAM listeners follow either team
  (`app._team_followers`), and the sweep's prices that moved past
  `STORIES_MARKET_MOVE_PERCENT`. A popular card is outlined, says why
  ("Popular", "Big mover") and has its own + - offered only where following
  moves something (a seeded team, a company, never an index) - which follows
  after a five-second Undo. **No + for the rail.** Read from memory only;
  nothing asks an outside service; no stale score or price; Tiingo credited
  under Markets.

<!-- rule:your-categories -->
> **Current (PROBLEMS.md §1046, the owner's landing page plan: "so people have a way to be directed to that page. If they tap on a category here it should direct them to that page"):** **a category tile on DailyFAM is a second way into Explore** and opens it with that category picked, reversing §1000's "nothing else opens Explore". myFAM goes over DailyFAM then, not in its place: a « at the left of its header, there only on that arrival, and the drag from the left edge go back to where the page was. Arriving by the tab still opens on Playlists, with no «. The tiles are the followed categories in the order kept, each with its star, then the main ones not followed, in the server's order, with none; `/api/categories` names each one's drawing (`icon`). **What your friends are listening to is one of those tiles too** (§1048, the owner: "add a what your friends are listening to as one of the top 8 things that redirects them to the explore page that has that"), first after the playlists, for everybody. Nothing else opens Explore. Both clients since §1048.
> **Current (PROBLEMS.md §1001):** the chips' code, the Explore New screen and the old category list are deleted from both apps. `/api/categories/episodes`, `/api/explorenew`, `/api/explore` and `/api/godeeper` stay for installed ones (`rule:old-clients`).
> **Current (PROBLEMS.md §1000, the owner's screen reorganization, phase 3):** the screen that shows "myFAM" is two pages, **Playlists | Explore**, by the toggle or a **sideways swipe**, and every arrival opens on Playlists (reversing §691's Explore first). A swipe that starts on a row that scrolls sideways, in a field or at the screen's edge is that thing's own. **Explore is one dropdown over one list**: Most Played, What your friends are listening to, then every main category in the server's order - nothing named in either app - and the first two stay put while the rest scroll. It opens on Most Played at each launch and keeps the pick until the app is closed. The list is `rule:ranked-lists`: ten numbered cards, then "More stories" without numbers; a tap anywhere on a card plays it. The chips, and All with them, are gone; the cards, Add to playlist, and Play all and Follow inside a category stay ("Todays explore stays"). A quiet list says why in one line, and the friends' one offers Find friends when there are none. One way in: nothing else opens Explore. `/api/categories/episodes` still answers installed apps.
> **Current (PROBLEMS.md §720, the owner 11.29: "Some don't have any descriptions"):** an Explore card's line is the episode's stored summary, else its own first sentence (`app._opening_line`, cut at a word past `OPENING_HOOK_CHARS`), never composed.
> **Current (PROBLEMS.md §694, the owner's 11.25 packet):** (1) **The chip row is All and the main categories, always** - the facets in the server's order, the same row whether or not one is picked; the one picked is lit, a followed one keeps its star in place, and All or the lit chip again goes back. The X, the level below, the followed sub-categories and More are gone from the row. (2) **A card plays that story alone**, by the id of the kept episode (`episode` on each row, `cache.episode_id`, replayed as the history replays one), so What's next follows it; Play all still queues the category. (3) **Explore's shelf is wider than today** for `sort=trending` only: today's episodes and those of the previous `EXPLORE_PAST_DAYS` that are still current (`ttl_for`'s word, never a keyword), ordered by `_explore_order` - the Trending edition first, then the page dealt in turn from its strands (`EXPLORE_LEADING`: the major leagues lead Sport), `EXPLORE_FRESH_RUN` of today's then one from before. `popular`, `az` and `recent` are today's only, unchanged. (4) **A Go Deeper's episode is never a card** (`_is_follow_up`, read off the stored bucket). (5) The card says the day it was made (`episodeDayLabel`, the catalogue's) and its play is a round play button with no wordmark. Still cached only, replay only, screened per viewer; nothing here writes or asks a model.
> **Current (PROBLEMS.md §691, the owner's 11.24 mock, "it should look exactly like this"):** the screen that shows "myFAM" is **Explore | Playlists**. **Explore** is the Categories tab under a new name and in first place, and the tab an arrival opens on (reversing §550's "opens on Mixes"; a tab whose dot says a playlist is new this morning still opens on Playlists). It is the chip row - **All** (on), the followed with a star, the facets, More - over **cards**: a story's picture beside its category ("SPORT · NBA"), its title, its one line (the episode's stored summary, `hook`), then **FAM** (plays it, replay only, the rest of the page queued after it) and **Add to playlist** (`openAddToMix`, the player's sheet). **All** is `/api/categories/episodes?id=all&sort=trending`: every category at once, the Trending edition's stories first in the edition's order (`_trending_keys`: the edition in memory matched to today's cache by key - never a write, a model call or the network), then the rest by popularity, at most `EXPLORE_ALL_LIMIT`. A chip opens that category in place as before (X, the category, the level below), drawn as the same cards under Play all and Follow, trending first there too; the hero picture and the list of category rows (§550's landing) are gone. Still cached only, today's only, screened per viewer. This is not exploreFAM's reel (`[explore-reel]`), which stays out of the app; `popular` is unchanged for installed clients.
> **Current (PROBLEMS.md §550, the owner 11.11, "two tabs: Mixes | Categories", like Groups | Messages):** the screen that shows "myFAM" is two tabs under the wordmark. **Mixes** is Create new mix, the search and the mix cards; **Categories** is the chip row without **All** (followed with a star, the facets, More) over a list of rows - "Your categories" with today's count, then the rest of the facets with what is under them. A chip or a row opens the category in place as below; its X goes back to that list. Every arrival on the screen opens on Mixes. Everything §500 says about a category's panel stands.
> **Current (PROBLEMS.md §500, the owner chose option 2 of the categories deck):** categories are **a row of filter chips** at the top of the screen that shows "myFAM", above the mixes: **All** (the page as it was), the categories this listener follows with a star, the facets not followed, and **More** (finds any node in the tree by a word it starts with, as the grid's search did). A chip filters the page **in place** - `#catPanel` replaces `#mixesPane`, no screen is opened: today's most played in that category as a picture ("Most played in Sport today", tapped it plays), **Play all N · M min** and **Follow**, then the rest as rows with their pictures. Inside a category the row becomes an X (back to All), the category, and the categories one level below that have something today; tapping one narrows, tapping it again widens. The grid under the mixes, the category screen, its sorts (A to Z, most recent), its title search and Shuffle play are gone; the order is most popular. `/api/categories/episodes` now sends each row's `thumb` (`_picture_episodes`, as the catalogue). Everything else below stands: cached only, replay-only taps, following kept for an account and never a taste signal, screened per viewer.
> **Current (PROBLEMS.md §499, the owner's 11.3 packet):** with exploreFAM gone, a category no longer opens a reel. A tap plays that episode in the player, replay only (`cachedOnly`, as the catalogue plays one), and queues the rest of the page after it in the page's order; Shuffle play does the same from a shuffled copy (`playCategoryList`, the ordinary queue of §190). "You're all caught up" went with the reel. The owner asked for the categories section and page to be redesigned: five options are in a deck for them to choose from, and none is built.
> **Current (PROBLEMS.md §255, the owner 10.12):** a category's reel does not go round: past its last card, "You're all caught up - Explore a different category?" offers four other categories (followed first, then facets; never this one or its heading), each of which opens and shuffles. Shuffle play is smaller. An episode filed by its words is filed under its deepest match and that branch only - never every facet its words touched - so Shuffle play holds only that category.
- **Your categories** *(PROBLEMS.md §229, at the owner's direction)*: under
  the mixes on the screen that shows "myFAM", the categories a listener
  follows - any of the eight facets or any node of the category tree
  ("NFL", three levels down), kept on `preferences.categories` for an
  account, validated against the tree, at most `MAX_CATEGORIES`; following
  one writes no event and is never a taste signal. "Browse all" opens the
  facets and a search over every node (`/api/categories`). A category's
  page lists **every episode made today** (the listener's day,
  `listener_clock`) filed under it or anything below it, filed through
  `_episode_category` (§209) and, for an episode the writer never
  categorised, by its words (`tags_for_text`). **Cached only**: the rows
  are `cache.recent` - searched, played, and the edition and warmed episodes
  nobody has tapped yet, which wait under the key a tap asks for - and a
  tap is `cachedOnly`; nothing on these screens can cause an episode to be
  written. Sorted on the server (`/api/categories/episodes`): **most
  popular** = plays plus the mixes following that exact question
  (`daily_edition.subjects`), **A to Z** in the catalogue's order, **most
  recent** made first; `q` keeps titles holding every typed word, whole or
  begun; "narrow it down" chips are the level below that has something
  today. Screened per viewer as every shelf of other people's episodes is
  (`_visible_episodes`, §222: nothing taken down, reported by them, or from
  somebody blocked or suspended), then one row per title, the most popular;
  who wrote an episode never leaves the server.

> **Current:** §253 (the owner's sketch) draws the eight facets as a grid
> under the mixes, with the search, in place of the followed list and its
> "Browse all" screen; followed categories lead the grid with a star. A
> category's page has **Shuffle play**, and a tap or a shuffle opens
> exploreFAM's reel over that category's episodes (`openCategoryReel`,
> `reelFeed`), its back arrow returning to the page; replay only.

<!-- rule:queue -->
> **Current (PROBLEMS.md §519, the owner's 11.9 packet):** **Go Deeper on a myFAM playlist's episode is a detour, never the end of the playlist**: the follow-up carries `mixDetour` (the playlist episode it left), plays with the playlist waiting behind it, and when it ends, is skipped or fails, the playlist carries on with its next episode (a Go Deeper on the follow-up is the same detour). The queue sheet is laid out with room: a "Queue" heading, rows inset from the edge with a picture (or place in line), a title over what the row is.
- **The queue** *(PROBLEMS.md §190)*: Add to Queue from the player's menu or a
  DailyFAM tile's three dots (top right, beside save; the same menu less what
  needs a playing episode); Go to Queue lists Now playing, the playlist's
  rest, then the queue, each removable or playable. It is client state for
  this visit, never stored - a "next", not a shelf. A full-player episode
  that ends with something queued plays it at once; the next button skips to
  it; a myFAM playlist plays through first.

  > **Current:** queueing - and saving, vibing, adding to a mix, sending -
  > is confirmed by Spotify's bar (§291, the 10.8 packet): full width above
  > the mini player or the tabs, the words left, **Open** / **View** /
  > **Undo** right (`snack()`); errors stay toasts.

  > **Current (PROBLEMS.md §954, the owner's queue reorder and swipe plan):**
  > the queue moves by hand, on both clients. Each queued row has a
  > three-line **handle** in place of the x: dragged (no long press), the
  > row lifts and follows the finger, the others move aside by their
  > measured heights (180ms), the list scrolls near an edge (60pt), and
  > the drop settles (200ms). **Swipe left** on a queued row removes it -
  > 100pt or a flick past 800pt/s, decided at release, the red fills the
  > row, holds and folds away; a shorter one springs back - and the
  > "Removed from Queue · Undo" bar stays (against the plan's "no undo",
  > because Undo was already promised). **Swipe right** on an episode row
  > in a vertical list - the A to Z catalogue, Save for Later, the
  > listening history; never a tile in a sideways shelf - queues it: gray,
  > gold (`deeper`) past 105pt with a tick, stopping at 118pt, then
  > "Added to Queue · Open". A swipe starts only after 12pt sideways
  > with under 8pt up or down, never from the left edge (the back swipe's),
  > one gesture at a time, and a tap just after one does nothing. Each
  > entry has its own id, so two copies of one episode are two rows. A
  > listener's pick goes after the last one they queued and ahead of a
  > category's or a rail's Play all. A tile already queued offers
  > **Remove from Queue** in its three dots. Without a gesture (VoiceOver,
  > a keyboard) the rows carry Move up / Move down / Remove from queue /
  > Add to queue, and a first few opens show "Drag ≡ to reorder · Swipe
  > left to remove". Reduce Motion keeps the changes and drops the motion.


<!-- rule:two-packets -->
**The writer reads two packets in one: today's search, and FAM's archive
added into it** *(PROBLEMS.md §311, §313, at the owner's direction).* The
pipeline the owner drew: search → EI (contextualise: the category,
subcategory and context of the search; write the inputs for every source)
→ the plugins (search ladder, live facts, forecast, local) for packet one,
*what is happening now*, and the history archive (MongoDB, §308) for packet
two, *what came before* → consolidated for the writer → the writer.

- EI's contextualising is `Brief.category_path`, placed in code against the
  category tree (`episode_intelligence.place_category`) - no call, no wait,
  never the model's.
- **Packet two is `history_archive.py`** (§308): its recall runs beside the
  search and its facts are **added into the search results** as dated
  sources marked as earlier reporting from FAM's archive, so the writer has
  as much material as there is. The `history.py` seam of §311 is retired.
- **Sports and market data are kept and recalled** (§313): scores and prices
  are the archive's most valuable material. Each cached episode's live
  provider data - a final result, a market state at its time, a player's
  report; never a game mid-play, a prediction market or the weather - is
  written as archive facts in code; so is everything the sports and markets
  sweeps see (§315): each final game once, each watchlist symbol's latest
  price per trading day, with no request of their own. The recall reaches
  sports, markets and outcome-dependent questions; weather and a town's
  news keep their own ladders. A recalled provider fact is credited on the
  sources panel by the provider's name (§317).
- **An empty search gets no archive, for now** (§316): a default, not a
  rule. Whether the archive may answer an empty search is the
  contextualizer's decision (`docs/FAM_AGENTS.md`, agent 4), made when the
  agents are built.
- **An old figure never passes for today's**: `ScoreGuard` lets a score
  through only from the scoreboard or in a sentence about the past;
  `FigureGuard` lets an archived figure vouch only for a sentence that says
  when it was true (`figure_guard._DATED`); the writer is told an archived
  result is never the outcome asked for, and that the archive is history,
  never how things stand now.
