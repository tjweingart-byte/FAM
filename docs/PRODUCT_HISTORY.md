# FAM — Product history: everything the owner has asked for, and where it stands

| | |
|---|---|
| **Status** | Official documentation, v2 |
| **As of** | 2026-12-13, covering `PROBLEMS.md` §1–§888 (rows for §209 onward sit under "Since §209" in each area, and in 2.17–2.20) |
| **Audience** | Anyone being trained on the product who needs to know every decision the owner made, what was tried and undone, and what is true today |
| **Companion docs** | `CLAUDE.md` and [`claude/`](claude/) (the settled rules), `PROBLEMS.md` and `PROBLEMS_INDEX.md` (the log), [`BACKEND.md`](BACKEND.md), [`DATA.md`](DATA.md), [`FINANCIAL.md`](FINANCIAL.md), [`SCALING_TIMELINE.md`](SCALING_TIMELINE.md), [`algorithm/ALGORITHM.md`](algorithm/ALGORITHM.md) |

---

## 1. How to read this

**`PROBLEMS.md` is the engineering log.** Every change of any size gets a
numbered section: what was reported or asked for, what was built, what was
found in review, and what is still unverified. It is about 53,500 lines and
is never rewritten, so an old section can describe something a later one
undid. `PROBLEMS_INDEX.md` lists every section with its line number; read a
section by offset rather than searching.

**A § number is a `PROBLEMS.md` section.** Three quirks:

- Two sections are numbered **64** and two **65**. In this document the second
  pair (line 3232 "A smoke pass over everything forked in today" and line 3295
  "The validated configuration and the shipping default had diverged") are
  written **§64b** and **§65b**.
- **§84–§87 do not exist.** They recorded a continuous-line illustration
  subsystem that was removed from `Main` in its entirety; the gap is kept so
  code comments citing §88 onward stay correct.
- **§342–§344, §471–§479, §689 and §852 do not exist** either: numbers taken
  and given up when branches were renumbered on merge.
- Several sections were renumbered on merge; the number in the file is the
  one that counts.

**The rules in `CLAUDE.md` are the settled version.** Each line there ends in
a rule ID such as `[transport]`; the full text and its history live in
`docs/claude/*.md` under `<!-- rule:ID -->`. Where an older sentence in those
files has been superseded, it carries a `> **Current:**` note. When this
document and a rule disagree, the rule wins (and this document is the thing
to fix). Rule IDs are given in the tables below so you can jump to them with
`grep -n 'rule:ID' docs/claude/*.md`.

**What counts as an owner request.** The log marks them with phrases such as
"at the owner's direction", "the owner's decision", "asked for", "the user's
request", "reported", "packet" (a batch of numbered asks, usually a dated PDF
or note, e.g. "the 9.30 packet") and "reversed". Early sections say "the
user"; it is the same person.

**Two naming traps.**

| What it is | Name in code, ids and these docs | Name on screen today |
|---|---|---|
| The browse page of rails (first tab) | `myfam`, `screen-myfam`, `/api/myfam` | **DailyFAM** |
| The mixes / daily playlists screen | `playfam`, `dailyfam`, `/api/mixes` | **myFAM** |

The two on-screen names were **swapped at the owner's request in §185**;
code, ids, stored history keys and documentation kept the old names, so a
listener's "DailyFAM" is a developer's myFAM. This document uses the
**code names** and says "the rails screen" and "mixes" where it helps.

Earlier renames, for reading old sections: the mixes screen was **playFAM**
until §35; the feed of other people's cached episodes was **dailyFAM** until
§34, when it became **Explore**; "echo" became **VIBE!** on screen in §95
(`echo` in code); the Profile tab became **YourFAM** in §133; a mix reads
**playlist** on screen since §725; the mixes screen is **Explore | Playlists**
since §691; exploreFAM (the reel) was removed in §499.

**Status column vocabulary.** *Current* = true today. *Changed by §N* = still
exists in a different form. *Reversed by §N* = undone. *Removed (§N)* =
deleted from the code. *Open* = decided but not built, or waiting on the
owner.

---

## 2. By area

### 2.1 Product vision, the spec, and navigation

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| "It converted the search to an MP3 file" — the problem the owner hit with an earlier build | Never materialise a file: model tokens → sentences → TTS → raw PCM → HTTP chunks → Web Audio. No encoder anywhere. | 1 | Current `[no-audio-files]`. Amended by §132 (cached episodes kept their audio), §161 (the device keeps finished episodes) and §237–§293 (kept audio is Opus 24 kbps in Cloudflare R2, `scripts.db` holds its name only); a first play still streams as voiced; still no MP3. |
| Length control ("write a 6-minute podcast" varied wildly) | Word budget, pacing controller, trim and top-up | 2–4 | Changed by §23: duration is a **ceiling**, never padded; the top-up was deleted in §921 `[duration-ceiling]`. |
| The product in one sentence | "Type a question, and within about a second audio starts giving the answer." Seconds in front of the first word are wrong. | 24 | Current `[one-sentence-spec]`; deliberately amended for **search only** by §82, §108, §129 `[spec-amended-for-search]`. |
| Make the wait go away rather than disguise it | Latency is answered by starting earlier, never by filling the gap; web search made opt-in; faster default model; preamble banned | 24, 25 | Current `[latency-start-earlier]`, `[slow-is-scheduling]`, `[no-filler]`. |
| The thesis: an episode should be a **story** (the user's idea) | Narrative as structure (because/therefore/but), never storytelling as decoration | 29 | Current `[story-not-decoration]`. |
| A demo where every page can be prompted and generate episodes, to judge writing in the app | `tools/seed_demo.py` + `demo.sh`; "listeners may be invented, episodes may not" | 50 | Current `[demo-sh]`. |
| "Would it be embedded into the code so I don't have to paste [the key] every time?" | No: the key lives in `~/.fam/env` (`setup_key.py`), later fetched by `FAM_SECRETS`; a key is never written into source | 53, 72 | Current `[fam-home-dir]`, `[credentials-fetched]`. |
| Episode intelligence before search, accepting a model call in front of the first word | First amendment to the spec, for search only; browse surfaces build briefs before the tap | 82 | Current `[spec-amended-for-search]`, `[ei-before-search]`. |
| Default episode length | Three minutes in ~20 places → `DEFAULT_MINUTES` 2 | 104 | Changed: 1 min (§305) → 1.5 min (§332); browse is structured under a 2:15 cap since §882 `[structured-scripts]`. |
| Official documentation of finances, backend and data | `docs/FINANCIAL.md`, `BACKEND.md`, `DATA.md` | 152 | Current. `SCALING_TIMELINE.md` added in §179. |
| "Above all else" (04/10): FAM is **social information, not social media** | Keeping up takes work so people miss the conversation; FAM turns what they care about into audio stories so they can be part of it | 199 | Current `[social-information]`; later copy and features are judged against it. |
| A self-updating document of the algorithm | `tools/algorithm_docs.py` writes a PDF, a PPTX and `ALGORITHM.md` from the code; a test fails when they go stale | 202 | Current `[algorithm-docs]`. |
| A complete financial breakdown of every outside service (05/10) | Published as an artifact; five fixes followed (see 2.15) | 204 | Current. |

**Navigation and the tab bar**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| A tab bar built around search | Five tabs: myFAM, DailyFAM, search (raised on a disc in the middle, no label), Explore, Messages | 36 | Changed by §38, §133, §181. |
| Messages was a detour | Profile took the fifth tab; Messages became a sheet from the myFAM header | 38 | Changed: Profile became YourFAM (§133); Messages became a tab again (§181). |
| Design packet `yourfam-tab-spec.md` | Profile tab replaced by **YourFAM** (people icon, unread badge) | 133 | Current `[op-profile-hub]`. |
| 9.30 interface packet (30/09) | **Messages is a tab where Explore was**; Explore is no longer a tab | 181 | Current `[interface-181]`. |
| Swap the names of myFAM and DailyFAM | On screen only; code keeps old names | 185 | Current `[names-swapped]`. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| 10.5 packet checked one by one (owner) | Every 10.5 change checked in a browser; what a preview cannot show listed | 210 | Current. |
| A top-right slot on every tab (09/10) | One top-right slot per tab; a smaller exploreFAM pill; no seconds under the loading steps | 232 | exploreFAM pill **removed by §499**. |
| The admin page as several pages (10.12 sketch) | `/admin` is pages behind a top-left menu | 257 | Current. |
| Larger phone text (11.3 packet) | Heights are floors; headings never share a squeezed row | 499 | Current `[large-text]`. |
| The app starts dark (after TestFlight build 3) | App dark; draws itself before the server answers | 546 | Current `[typefaces]` ("web light, app dark"); reverses §250's light-by-default for the app. |
| A tour of the app after sign-up | Tour of twelve cards (§594), once for older accounts (§595), **cut to seven cards** (§608) | 594, 595, 608 | Current `[tour]`. |
| The plan for 2027, from an interview | `docs/PLAN_2027.md`, kept in the repository at the owner's choice | 635 | Current. |
| Why CLAUDE.md is held to its budget | The core trimmed, its budget not raised | 636 | Current (core + `docs/claude/`). |
| myFAM is **Explore \| Playlists** (11.24 mock) | Two tabs on the mixes screen, Explore first: chips over one card per story | 691 | Current `[your-categories]`. |
| "Mix" is "playlist" everywhere a listener reads it | On screen only; code keeps `mix` | 725 | Current `[names-swapped]`. |
| Onboarding "Round 2" | **Two doors**: flows 01 and 06 in the app | 735 | Current `[two-doors]`. |
| The app icon (ten directions, then ten variations) | **"Refined Gold"**: the same double chevron, gold on a dark tile lit from above; `static/icon.svg` still the only source | 888 | Current. |

### 2.2 searchFAM

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Web search was making every episode wait 10–25 s | Off by default, opt-in per request | 24 | Reversed in stages: §55 the question opts in (`SEARCH_MODE=auto`); §76 every episode researched (`SEARCH_MODE=always`) after "49ers game last night" was answered from memory `[always-researched]`. |
| **Prefetch the script while the person pauses typing** (the user's own idea) | 800 ms after typing stops, write the script into the cache (18.30 s → 0.12 s) | 25, 26 | **Removed at the user's request (§27)**, deleted not disabled. Do not re-add `[no-typing-prefetch]`. §182's pause pre-asks only a spell check. |
| Searching from home "just shows the searchFAM page and the user questions whether their search was received" | One full-screen loading screen for every surface ("FAMiliarizing…", chevrons, honest status line) | 58 | Changed by §148. |
| The wait should say what it is waiting for | Honest wait: names the step, counts seconds | 55 | Changed by §148. |
| Loading screen with five steps | Contextualizing / Retrieving / Verifying / Finalizing / Generating, each checked off by a **server mark**; each on screen ≥ 2 s (the owner's floor); audio held to the fifth; a replay skips them | 148 | Current `[search-no-cover]`. |
| A way out of the loading screen | X cancels the request and returns to where the tap came from | 127 | Current. |
| Attach documents, photos and links to a search | Extracted at attach time, never on the generation path; failures are actionable sentences; an attached episode is never cached | 47, 95 | Current `[op-attachments]`. Attaching is paced by the read limit, not the generation one (§95). |
| Voice search, from a sketch | Mic → voice screen (FAM mark, moving lines, words at top); **speech ending is not a request**: a send button | 151 | Changed by §159. |
| "Hey FAM" / "what's up FAM" opens voice search | A wake-word listener, **off until switched on** in Settings, per device; never searches by itself | 158 | Current `[three-surfaces]`. |
| A Google-Maps-style "Go now" | When speech stops, **Search now** fills for 5 s then searches; an X stops the automatic send (never a silent search) | 159 | Current — **reverses §151** at the owner's direction. |
| Fix a misheard word without saying it again | Heard words editable in place; Search now sends the corrected words | 165 | Current. |
| Mic placement | 36 px button beside attach | 182 | Changed by §190 (inside the bar); go takes the mic's slot while typing (§643). |
| Search like Google (10.1.26ii, 01/10) | One rounded bar, mic and attach **inside it on the right**, go arrow only when something is typed; **Length** and **Voice** bubbles that never print the choice; length back to **2 min on every return** to the app | 190 | Current `[search-bar]`, except the default: **1.5** on every return (§332), menu 1–5 min (§219). |
| A long question should use the whole bar (10.5, 05/10) | Bar turns tall; buttons drop under the text | 203 | Current. |
| The keyboard lets typos through | Keyboard autocorrect turned on; `autocorrect.py` corrects each finished word, conservatively (never proper nouns) | 142 | Changed by §182. |
| Autocorrect that works | The **whole question is corrected at send** (waits ≤ 700 ms); titles never show a misspelling | 182 | Current `[autocorrect-at-send]`. |
| Trending searches | Up to eight chips on focus: searched, cached, current episodes, most played | 182 | Changed by §190, §192. |
| Trending searches shown always, ranked by real searching | One full-width bubble each whenever the box is empty; ranked by **distinct listeners searching it in the last 2 h**; cache only | 190 | Changed by §192: **five**, in a smaller bubble. Current `[trending-searches]`. |
| A voice choice | Search is the **only** surface where the listener picks a voice (chip / Voice bubble, Settings row) | 147 | Current `[op-voice-bank]`. |
| Explore reachable from search | Arrow "Explore?" top right plus a right-to-left swipe that peeks Explore | 195 | Changed by §203 (the exploreFAM pill); **pill and swipe removed by §499**. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| A search length that held (10.7 packet) | Length menu **1–5 min** (was 1–10); the writer was running out of evidence, not ignoring the minutes | 219 | Current `[search-bar]`; default length changed by §305/§332 (1.5 on every return). |
| The first loading step, and the playlist skip (10.14) | The first step may finish at ≥ 0.5 s; the others keep ≥ 2 s | 263 | Current `[search-no-cover]`. |
| **Private search** (10.15 packet) | A third bubble, **Private**: no play, history or author | 282 | Changed: left on till switched off, Go Deeper included (§285); a **lock** beside Length and Voice (§637); first tap explains (§690) `[private-search]`. |
| "Which one do you mean?" when a name means two things | The server asks (§426); the search screens ask (§427); the choice rides on `reading=` (§432); a cleaner sheet (§616) | 426, 427, 432, 616 | Current. |
| A search's voice (11.04) | A search plays its kept voice unless a voice was picked for that search | 447 | Current `[op-voice-bank]`. |
| Return sends | Return submits a message or search (reverses §142's "return is a new line") | 590, 616 | Current. |
| A reworded search re-voiced a cached episode | A cached episode keeps its voice | 702 | Current `[op-voice-bank]`. |
| Go takes the mic's slot while typing | The go arrow replaces the mic inside the bar while something is typed | 643 | Current `[search-bar]`. |
| Table demo: only a search makes audio | `/admin/demo` (§847) then **`/demo` on its own cookie**; `/app` stays the whole app | 847, 849, 851 | Current `[table-demo]`. |

### 2.3 The player

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Pause, speed, ±15 s skip, length change from the player, a working Go Deeper | Player keeps every sample and drives a cursor; length change regenerates | 16 | Current (transport) — see below. |
| 29/08 field notes: skipping past the written edge froze | Cursor stops 2 s short of what is written; a "written" track on the bar | 17 | Current. |
| The bar should be draggable | Drag (coarse, clamped to what is written) **and** ±15 s (precise) — both stay | 71 | Current `[transport]`. |
| Speed | Default **1x**, remembered; 0.5x and 0.8x added; time-stretched (WSOLA) so pitch never changes; bypassed at 1x | 95 | Current `[speed-pitch]`. |
| Mini bar's pause button did nothing; four players disagreed about playing | One transport: `setPlayState` alone moves audio and redraws all players | 97 | Current `[transport]`. |
| VIBE! on every player (§95) | Removed from the mini bar (the irreversible action beside open/pause/close) | 97 | Current — **reverses §95** for the mini bar. |
| Small fixes from notes | ±15 arrowheads at the side; play triangle centred by centroid; settings icon a gear (was a sun) | 97 | Current. |
| Player icons unlabelled | Labelled | 104 | Changed by §190 layout. |
| A tap on the stage generated a random topic | Removed — nothing on the player generates except a button | 104 | Current `[player-no-autogen]`. |
| Live captions showed a placeholder; sources only at the end | Real captions (`/api/transcript`, never generates); sources fetched while playing | 104, 107 | Current `[live-captions]`. |
| Captions lag | Sentence start times measured; one sentence at a time | 127 | Current; captions sit on the picture (§519) and start off every episode (§637). |
| Audio silent with the ringer switch off (iOS) | `audioSession` playback / silent `<audio>` fallback | 127 | Current; unverified on an iPhone. |
| Player X stopped the episode | X minimises; leaving or switching tab never stops a playing episode; mini bar follows every tab (`placeNowBar`) | 142 | Current; X became a down arrow in §190. |
| "Not for me" on the player while a myFAM episode plays | Added | 161 | **Removed by §162** at the owner's direction. |
| Explicit-language marker | An **E** before the title when the script swears | 171 | Current `[slurs-only]`. |
| Add the episode's topic to a mix | Player (+) top right; sources moved to top left | 181 | Changed by §190: (+) is "Add to playlist" in the ⋯ menu. |
| The player like Spotify (01/10, two screenshots) | Down arrow top left; picture behind the title; sources by the title; GO DEEPER pill; share/queue bottom right; captions in a slide-up sheet; ⋯ menu (Share, Captions, Add to playlist, Remove from this playlist, Add to / Go to Queue) | 190 | Current `[player-layout]`, refined by §192–§193. |
| Spotify's "Exclude from your taste profile" | **Not built**: it conflicts with §171's removal of "not interested" | 190 | Not built; rule `[player-layout]` says "no exclude from taste". "Not interested" returned only in a tile's ⋯ (§499). |
| Show who searched an episode | Only if that person turned on `searches_public` (new Settings row, **off by default**) | 190 | Current. |
| The 10.2 packet: player rearranged | GO DEEPER at the top where "Now playing" was; picture 4:3; share/vibe/save stacked right; ⋯ adds vibe and save | 192 | Current. |
| A searched episode played over an empty screen; the picture sat too high; the mini player showed headphones | Every episode has a picture (`pick_for_player` borrows); centred between GO DEEPER and the title; mini player shows it, sides cropped | 193 | Current `[player-layout]`. |
| A queue | Add to / Go to Queue from the player's ⋯ and a rails tile's ⋯; client state only; plays before the post-episode grid | 190 | Current `[queue]`. |
| Choppy audio in the background | Queue up to 30 s ahead while hidden | 174 | Current; unverified on a phone. |
| Offline listening | Finished episodes kept on the device (IndexedDB, ≤ 40 / 250 MB); `sw.js` keeps the shell | 161 | Current — **reverses "downloads are removed"** (§104) in a different shape. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Every tile has a picture (07/10) | `pick_for_player` borrows for any episode without one | 214 | Current `[player-layout]`. |
| A searched episode's picture (10.10) | By category; named team first | 247, 282 | Current `[player-layout]`. |
| The X stops (10.10 implementations) | The mini bar's X stops the episode | 250 | Current `[transport]`. |
| The down arrow is the Home logo (10.12) | The player's down arrow drawn as DailyFAM's glyph | 255 | Changed by §690: back is a « chevron. |
| A vibe opens in the full player; buttons readable on a dark picture; Continue plays the suggestion (10.16) | Built | 285 | Current. |
| The player's source circles | Publishers' own logos | 365 | Current `[logos]`. |
| Play all on a rail; friends' faces on the player (11.11) | Built | 543 | Current. |
| Captions on the picture (11.9) | Captions drawn over the picture | 519 | Current `[player-layout]`; off at the start of every episode (§637). |
| Swipe the player down; Report a problem on the player (11.18) | Built; the report carries the phone player's log | 652, 653 | Current. |
| An episode paused two-thirds through and did not continue | Fixed | 685 | Current. |
| Back an episode in a mix (11.11) | A back control in a playlist | 550 | Current. |
| The back chevrons (11.24) | Back is « | 690 | Current `[player-layout]`. |
| Who watched your vibe of this episode | A "seen by" list on the iPhone player (§806) and the web player (§808) | 806, 808 | Current `[story-views]`. |
| One picture twice on a screen | Never twice on one screen | 742 | Current `[player-layout]`. |
| Second pictures only for the most searched subjects | Extras chosen by searches | 778 | Current `[player-layout]`. |
| Team logos on episode pictures (12.8) | Plan (§818), data layer (§819), which episodes wear one (§820), API field (§821), player/share cards/picker (§822), a badge on a tile's own picture (§823); college schools by mascot and relegated clubs left out (§845); Approve all per league (§846) | 818–823, 845, 846 | Current `[logos]`. |

### 2.4 The rails screen (code `myfam`; on screen "DailyFAM" since §185)

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| A personal browse page | **One bank for everyone, personalised order**; four rails on four signals; rails not grids | 32 | Principle current `[op-taste-scoring]`; rails changed many times below. |
| Unfinished business first | "Go Deeper" section at the top: part-heard episodes and open threads; headings that speak ("Made for you, Monday evening") | 37 | Changed — see "Pick up where you left off" below. |
| "A little sideways from that" (exploration rail) | Removed from the page | 43 | Ranker reused as Explore New (§70), which came off the page again in §96 (`UNSHELVED`). |
| "4 threads" — what does it mean? | Internal word removed; row reads **Pick up where you left off** | 45 | Current `[pick-up-rail]`. |
| Pick up where you left off — contents | Topped up from the bank (§45) → empty until there is something, with a one-line `<<SUMMARY:>>` (§127) → **last 7 days**, part-heard plus finished episodes' Go Deeper prompts, no "similar" (§154) → **under 60% heard, last 24 hours** (§174) | 45, 127, 154, 174 | Current per §174. Each tile has a permanent **X** (§146). |
| "Trending" meant two things | `most_played` (FAM's plays) and `world_trending` (the world) are two rows, never blended | 90 | Current `[two-crowd-rows]`. |
| View more on each rail | Opens the same ranking at full length, ready-first | 95 | Changed by §165 (eight at a time, Refresh); **View more removed by §803**: eight on every rail. |
| Packet: four rails, live data, variety, zero queue | Live story pool beside the bank; **a tile is a title and an angle, scripted on tap**; one model call per refresh window for everyone; no results on tiles; shelf life and cooldown; variety caps; nothing on page load awaits; friends rail reads the follow graph (**empty rather than strangers**) | 102 | Current `[tile-title-angle]`, `[op-myfam]`. |
| Weekly recap popup (§70) | Replaced by the **What you missed last week** rail | 104 | Changed by §114 and §141. |
| What you missed — widen it (owner's direction) | Offered, or played by others this week, or in the live pool | 114 | Changed by §141. |
| What you missed — verify against stated rules | **Cached episodes other listeners played 3–7 days ago, never heard by this listener, no live-feed provenance, no top-up** | 141 | Current `[missed-rail]`. |
| Trending showed one tile | Trending reserved first (`WORLD_FLOOR`) | 114 | History since §134/§139 `[trending-floor]`. |
| The card's line said how the rail chose it | The line is the **episode's hook**; bank subtitles rewritten as hooks | 116 | Current `[card-hook-startup]`. |
| Populate the app for somebody with no account or interests | Eight time-anchored "startup" questions, one per facet, under **Start here** | 116 | Current `[card-hook-startup]`, `[op-empty-deployment]`; written ahead at every Trending slot since §174 so cards carry names. |
| The generic episodes in every first open (owner, three parts) | (1) the bank **stays** as guardrails; (2) "What FAM can't stop listening to" only real plays; (3) the bank is **for people with no account**; an account gets live + startup set | 125 | Current `[bank-for-guests]`. |
| 9.21.26 II packet (21/09) | Floors on every rail but friends | 127 | **Narrowed by §134**: only Made for you is topped up; the crowd fill removed (it invented plays). |
| 22/09 packet | **Four on every rail** (`SECTION_SIZE`; **eight since §803**); Trending is the **world's**: chosen first, by popularity and country only, never the bank; "Different picks" deleted | 134 | Current `[two-crowd-rows]`, `[trending-floor]`. |
| Trending from real stories by place | GDELT clusters by outlet count, grouped by region | 135 | Changed by §139. |
| Trending said "The live sources didn't answer in time" | Trending is an **edition**: GNews at 05:00 and 17:00 Eastern, ten stories, ten episodes written ahead; **GNews only, no fallback** (owner); **never the live pool** (owner ruled it out) | 139 | Current `[op-myfam]`. |
| Order of operations: taste → cached first → no repeats (23/09) | `ready_first` is a sort, never a filter; heard tiles are not re-offered | 136 | Current `[op-myfam]`. |
| No repeats on Trending either (owner, same day) | A heard story becomes "What's new with X since …" after 6 h of continued coverage, else the next story | 136 | Current. |
| The three crowd rails (owner verification) | Most played: cached only, by listens; friends: cached episodes friends listened to or created | 141 | Current; most played window changed by §181. |
| A guest's page should cost nothing | Guest sees the bank on every rail, a sample note, "Start here"; a guest tap plays only **kept audio** (403 → sign-up) | 154 | Current `[bank-for-guests]`. |
| No episode-length control on browse | Non-search episodes are 2 min; the header length control removed | 147 | No control still; length changed by §305, §332, §836, §882 `[structured-scripts]`. |
| Not interested and save on each card (27/09) | Both added | 161 | Not interested **removed by §171**, back only in a tile's ⋯ (§499); save stays. |
| Trending cards and View more | No place on cards; View more by **continent**, Worldwide first, no Antarctica; owner's aim of four per continent **not enforced** | 174 | Current `[op-myfam]`. |
| "Most played episodes today" | Replaces "What FAM can't stop listening to"; window 24 h | 181 | Current. |
| myFAM header button | Messages button became search ("Search myFAM") | 181 | Changed by §193 (opens on an A–Z catalogue), §203 (a **bookshelf** icon) and §255 (the library moved to search). Current `[dailyfam-catalogue]`. |
| Explore as a rail | "What users are searching" / "Start scrolling" under Made for you | 181 | **Removed by §203**; the exploreFAM pill that replaced it went in §499. |
| Find new friends from the friends rail | Pill at the end of the rail | 182 | Current. |
| Friends first | YourFAM's face row sits at the top of the rails screen | 195 | Current. |
| Whole titles on tiles (10.5) | No two-line clamp; long titles step down a size | 203 | Current. |

**Tile pictures**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Replace line icons with generated pictures, one per category branch, no logos or people | Imagen 4, scene rewritten to drop names, checker, admin review page | 160 | Model changed by §164. |
| Admin page showed nothing painted | `THUMBNAILS=1` is needed for background painting (off by design); Imagen 4 was shut down 2026-08-17 → Gemini 3.1 Flash Image with model discovery | 164 | Current. |
| The owner's look (six reference images) | **Watercolour**, small anonymous figures allowed; references sent with each request | 166 | Refined by §167, §169, §177. |
| No pale border, deeper colour, today's equipment | Full-bleed, deeper tones, modern objects | 167 | Current. |
| A failed picture cost three images; people may face the viewer | One attempt; border cropped in code; doubtful pictures **held for review**; calm expressionless faces allowed | 169 | Current. |
| Every picture the same | Scene's own light and setting; no default props | 177 | Current. |
| Every node its own picture | A tile never wears an ancestor's picture; duplicates held for review | 178 | Current on tiles; the player borrows (§193); broad nodes have several pictures, never hashed (§507); no new pictures for new nodes (§826). |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| The waitlist shows only its own pictures; every tile has one (07/10) | Built | 214 | Current. |
| A thin episode should say so (10.10) | "It is preferred for us to be honest": an episode with little to go on says so and is kept to itself | 245 | Current. |
| No refusal popup; no "that's all we found" (10.12) | Removed; a backfill holds one episode | 256 | Current. |
| The whole script before the tap (10.31) | The **rails edition** writes the rail tiles' scripts ahead; dormant mixes skipped; no ceilings | 359 | Changed by §706: a rail tile is a title and a direction, written on tap; `RAILS_EDITION=1` restores the whole script `[rails-edition]`. |
| The 10.31 notebook | Lower-case headings, more on View more, friends listened, the best picture, All | 363 | View more **removed by §803**. |
| A card shows the friends who listened, not a count; tapping the faces opens who listened | Built | 393, 394 | Current `[op-follow-graph]`. |
| A listen is something heard, not a tap | 30 s or 30% (server clock) or a finish; people before listens | 433 | Current `[heard-not-tapped]`. |
| DailyFAM's loading screen | A tuning dial (§509) → the picture develops or friends gather on it (§592) → **never an empty frame** (§886) | 509, 592, 886 | Current per §886 `[browse-loaders]`. |
| Five friends earn a free month | A friend counts when they join through the link | 577 | Current. |
| Daily notifications (11.12) | One "myFAM is ready" a day per person at a learned or chosen time, headline first; big stories to followers, everyone only once the owner approves; followed finals; quiet 22–08; backs off | 562, 563 | Current `[mix-listen-time]`; replaces §184/§448's per-mix push. |
| The free month in both apps | A card on DailyFAM that claims it | 593 | Current `[free-month]`. |
| Offline (§161's grey line) | A card with a way back | 770 | Current. |
| Made for you ranked on the chosen topics alone (11.30) | No listening, place, crowd or learned order; none chosen: Start here | 705 | Current `[mfy-chosen-only]`. |
| The rails back to a title and a direction; the watcher (11.30 board) | `watch.py` reads followed subjects' headlines; one judge call; events lead Made for you | 706, 712 | Current `[watcher]`, `[rails-edition]`. |
| Made for you inside the chosen topics | The subject one step up (`chosen_kin`), ≤ 2, after theirs | 713 | Current `[mfy-topics]`; "never another sport" added by §886. |
| A followed company's ticker in Tiingo's sweep; smaller moves for its followers | Built | 714, 715 | Current. |
| Ninety-seven hockey episodes nobody follows | Five games never left the shelf; a league swept all day; the tree shows made against heard | 717, 718 | Current. |
| Live games swept whoever is looking | Sports sweep every 15 min while a swept league's game is on | 709 | Current `[sweep-on-demand]`. |
| The 11.29 packet | TestFlight in the let-in email; Explore's missing lines; no "What's New This Week"; score cards and followed stocks | 720 | TestFlight steps **taken out again by §744**. |
| The 12.01 packet | No "ready" on tiles; twenty prices; games later today; a save star that stays; a search beside each rail | 731 | Current. |
| The 12.1 packet | Pick up that carries on; heard tiles off the rails; random college games out; followed stocks first | 734 | Current `[pick-up-rail]`. |
| The 12.2 packet | Yesterday's unplayed Made for you tiles drop; "Follow X?" stops after two unanswered visits; shorter cards; Polymarket on a game before kickoff | 747 | "Follow X?" **removed everywhere by §886** `[mfy-topics]`. |
| A followed team's game missing while a stranger's college game was "Popular" | Fixed; every team a listener can follow (nicknames, clubs, WNBA, every college) | 739, 746 | Current. |
| The score and stock tiles smaller | Smaller with nothing taken off | 767 | Current. |
| The 12.7 packet | Final scores on Explore; **eight on every rail and no View more**; who viewed your story | 803 | Current `[bank-for-guests]`, `[story-views]`. |
| "Because you follow" on every tile | Only beside what you follow | 811 | **Removed entirely by §886** `[mfy-topics]`. |
| The 12.8 packets | Whole team names, a stacked clock, team logos on score cards (TheSportsDB) | 815, 816, 830 | Current. |
| "Soccer next door to Cal Football"; Pick up's summary line | Fixed | 824 | Current; "never another sport" (§886). |
| DailyFAM's tile (12.9) | A set-size picture, then subject, title and hook on a dark card (web §831, iPhone §832) | 831, 832 | Current. |
| The 12.9 packet | "Your teams and stocks" heading; Pick up as a row; **a game or price asks before it plays**; Copy link is the link | 833 | Current. |
| A played tile leaves the rail | Files itself to yourFAM (§835), once **half of it is heard** (§837) | 835, 837 | Current. |
| A game card opens its matchup page | Records, betting line, leaders, team stats (§865); baseball's starting pitchers (§866); iPhone (§867); NFL sacks and tackles, goaltenders (§871); season stats on every game (§875); kept in Atlas (§876) | 865–876 | Current `[matchup-page]`. |
| A price card grows into its stock page | Chosen from §886's deck | 887 | Current `[matchup-page]`. |
| Stranger's finals; a game card's episode | A stranger's final goes to the back; a game card's episode written once per phase | 859 | Current `[ttl-from-evidence]`. |

### 2.5 Mixes (code `dailyfam`/`playfam`; on screen "myFAM" since §185)

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Daily playlists | A mix holds **topics, never audio**; fresh episodes each day | 33 | Current `[op-dailyfam-mixes]`. |
| Rename and allow typed topics | playFAM → DailyFAM; a mix may hold a typed question | 35 | Current; a mix is "playlist" on screen since §725. |
| Visibility | Mixes private by default | 39 | **Reversed by §153**: new mixes are **public by default**; copies start private. |
| Keeping a mix needs an account | Gated (see 2.14) | 70 | Current. |
| Two "add" buttons | Inline "New mix" removed; + top right | 70 | Current; (+) is a circled 34 px button since §184. |
| Suggested topics in id order | Ranked by taste (`rank_bank`), a sort not a filter, includes played | 104 | Current. |
| Privacy switch meant public | Fixed meaning | 104 | Changed by §153: "on" is Public. |
| Typed topic could not be added | Duplicate function name fixed (§111); bank taken before the 401 branch; new-mix (+) hidden until `/api/mixes` answers (§123) | 111, 123 | Current `[js-dup-names]`, `[op-dailyfam-mixes]`. |
| Play all played one episode | A mix is a **queue**: every item in order, ends "You have finished listening to your <name> playlist for today" | 134 | Current. |
| Prototype handoff `dailyfam-mixes-handoff` v118 | Mixes **follow subjects** (`f:nfl`, `f:nfl~Eagles`); naming screen with cover photo; "Anything specific?" up to three specifics; recommended topics; daily prompt built on the server | 137 | Current `[three-surfaces]`. |
| Starter mixes | Follow subjects | 138 | Removed from the page by §184 (still sent to old clients). |
| 9.23 packet | Share a mix (public only, `/m/<id>`); search other people's public mixes; (+) adds a **copy** | 140 | Current; the (+) on an added copy removes it (§145). |
| DailyFAM episodes paid the full wait (owner's direction) | A **05:00 Eastern edition** writes every followed subject ahead; the server owns the date and length a tap sends | 143 | Current `[three-surfaces]`. |
| "Founders lesson of the day" was searched as a blog name | A typed topic is worded as a kind of thing; earlier editions are named so each day is new | 149 | Current. |
| A sample for guests | An example playlist from four bank topics | 154 | Current. |
| No suggested mixes; a listen time | Empty mixes screen has no suggestions; each mix has a **listen time**, when its "ready" push is sent (own zone, only once the edition is written); never changes when episodes are written | 184 | Changed by §448 (spread over 15 min) and **§562: one "myFAM is ready" a day per person**, not per mix `[mix-listen-time]`. |
| 10.5 packet | Drag topics into order; Edit topics stacks what is chosen at the top | 203 | Current. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Categories under the mixes; a category that plays (10.12 sketch) | Followed categories on top with a star; a category opened a reel | 253 | Changed: reel removed (§499); filter chips (§500); Explore \| Playlists (§691). |
| A mix is made by naming it (11.7 packet) | Spotify's playlist page; short names for long topics; **joint mixes** (members edit topics only) | 498 | Current `[mix-made-by-naming]`, `[mix-topic-title]`, `[joint-mixes]`. |
| A mix survives Go Deeper (11.9) | Go Deeper is a detour; the mix resumes the interrupted episode (§536) | 519, 536 | Current `[queue]`. |
| Mix cards; what changed since you last listened | A card is its picture, name and an arrow (§544); R5 on the card, Q5 inside (§545) | 544, 545 | Current. |
| A vibe holds the playlist; Mixes \| Categories; the morning dot (11.11) | Built | 550 | Tabs became Explore \| Playlists (§691). |
| A mix's rows named by today's episode | Not by the topic | 570 | Current. |
| A mix's loading screen | The episode's picture and the topic, never the title (§591); a glide (§509) | 509, 591 | Current `[browse-loaders]`. |
| Mixes best first | Today's order best first, stacked-deck card | 616 | Current `[mix-made-by-naming]`. |
| Edit topics (11.16) | The mix's menu; X removes a topic | 637 | Current. |
| Dormant mixes | Not written after 48 h unplayed | 359 | Current `[mix-dormancy]`. |
| A shared playlist's link | Live for an account, one kept episode for anyone (§741); **admin-only sharing**, page option 2 (§752); "Want to hear more?" (§758); plays in the browser, story is its link card (§768) | 741, 752, 758, 768 | Current `[playlist-link]`. |
| A playlist topic's day | Its **top five**, in a minute and a half | 877 | Current `[mix-top-five]`. |

### 2.6 Explore

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| A surface for other listeners' episodes | dailyFAM became **Explore**; it **never generates** (`cached_only`, enforced in the pipeline) | 34 | Current `[three-surfaces]`. |
| Reels | One episode a screen, shuffled deal | 35 | **Removed by §499**. |
| Explore New | Exploration ranking as its own surface | 70 | Off the page since §96 (`UNSHELVED`); endpoint kept. |
| Explore showed people their own episodes | `scripts.author` excludes your own | 95 | Current `[authorship-provenance]`. |
| Real play count; like / dislike | `scripts.plays`; `/api/rate` | 134 | Dislike **removed everywhere by §203** (still accepted from old clients). |
| Explore was partly browse tiles (owner) | **Searches only** (`scripts.origin`) | 147 | The reel went in §499; today's Explore (inside myFAM, §691) shows trending and live rails. |
| Go Deeper on Explore | Pill under the words | 170 | Removed with the reel (§499). |
| Not a tab | A rail on the rails screen | 181 | Changed by §195/§203; Explore is now the first tab of myFAM (§691) `[your-categories]`. |
| 10.2 packet | Whole page turns; **"Interested?"** — ✕ records a skip, ✓ a pick (no hiding) | 195 | **Removed with the reel (§499)**. |
| Explore as an Instagram-style reel with comments (10.5) | Picture behind; title bottom left; like / comment / vibe / share / save down the right; player's ⋯; ±15 and bar kept; captions slide up; **comments** keyed `(query, minutes)`, read by anyone, written with an account, one level of replies, slurs scrubbed | 203 | **Removed from the app by §499**; `/api/explore` and comment endpoints kept for old clients `[explore-reel]`. |
| The exploreFAM pill | On search and beside Made for you | 203 | **Removed by §499**. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Your categories (08/10 mockups) | Follow a category, scroll what was made in it today | 229 | Changed by §253, §500, §691. |
| exploreFAM feeds; the library on search (10.12) | A feed dropdown; the bookshelf moved to search | 255 | exploreFAM **removed by §499**. |
| Explore names the wait in front of a card | Built | 364 | Removed with exploreFAM (§499). |
| **exploreFAM out** (11.3: "a complete afterthought") | Reel, pill and swipe deleted; a category plays in the player; `/api/explore` and comments kept for old clients | 499 | Current `[explore-reel]`; reverses §203. |
| Categories as filter chips (option 2) | Built | 500 | Current `[your-categories]`. |
| Explore highlights trending stories (11.24) | Explore inside myFAM, trending first, chips, cache only | 691, 694 | Current `[explore-live-rails]`. |
| Explore's live rails | Sports above Markets, theirs then popular, a + on each popular card | 726 | Current. |
| Explore's Sports rail picks a sport, then a league | A sport opens to what is under it, never followed whole (§841); a picked league is each team's next game within the week (§853); the picker wears the leagues' logos (§870) | 839, 841, 853, 870 | Current. |
| A playlist topic drawn as a headline | Fixed; a candidate one-line wording tried and not adopted | 759, 760 | Current. |

### 2.7 Go Deeper and the post-episode grid

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| A working Go Deeper | Follow-up carries the parent topic as context (part of the cache key) | 16, 17 | Current. |
| A follow-up the listener does not have to compose | `<<NEXT: …>>` line written by the model, never spoken, offered as a chip | 30 | Meaning changed by §48. |
| Remove the tease (asked twice) | `<<NEXT:>>` is a **prediction** of the likeliest follow-up; the script never gestures at it | 48 | Current `[next-is-prediction]`. |
| What plays next (interface packet) | Four tiles in a grid, first auto-starts (5 s); feed's own ranking (`rank_next_up`); album next, then NEXT; not on Explore / Explore New | 70 | Changed by §178; **nothing starts itself since §686**; one Go Deeper sheet since §886 `[post-episode-grid]`. |
| What algorithm picks the four tiles, and could it be better | Subtags and impression fatigue (see 2.12) | 80 | Current. |
| Popup was bank-only | Draws on the live pool too | 104 | Current. |
| Go Deeper everywhere, with a length | Every Go Deeper shows a suggestion (NEXT, else one built from the title), a box, and **1–5 min** | 170 | Current `[next-is-prediction]`. |
| 9.30 packet | The lead tile is Go Deeper's own suggestion, played as its follow-up; album second; a search box above "Back" stops the countdown | 178 | Lead tile current (yellow pill, §884); no countdown since §686; the grid is now the Go Deeper sheet (§886) `[post-episode-grid]`. |
| GO DEEPER styling | Yellow pill, capitals | 182 | Current. |
| Go Deeper stopped the episode | Opening it never stops the episode; one ending under it starts nothing | 186 | Current. |
| A queue | A queued episode plays instead of the grid | 190 | Current `[queue]`. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Nothing starts itself | "It keeps playing indefinitely": What's next starts nothing | 686 | Current `[post-episode-grid]`; reverses the auto-start of §70/§178. |
| An X on the Go Deeper popup | Built | 687 | Current. |
| What's next back after an episode (11.25) | The screen stays till left | 694 | Current `[post-episode-grid]`. |
| Go Deeper goes down, not across | A narrower `<<NEXT:>>`, more threads, 3+ new articles, no retelling | 710 | Current `[next-is-prediction]`. |
| Go Deeper offered the episode just heard | Missing lines filled after the store; the title-built chip gone | 807 | Current. |
| Suggestions drawn as sentences | Capitalised sentences | 811 | Current. |
| What's next's Go Deeper tile | Wears the player's yellow pill | 884 | Current. |
| One Go Deeper sheet, not two (12.13) | What's next and Go Deeper are one sheet | 886 | Current `[post-episode-grid]`. |

### 2.8 Writing quality

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| "The first thirty seconds were 'I'm telling you what I'm going to tell you'"; scripts "poor, sometimes inaccurate, and not interesting" | Opener off; prompt rewritten around what makes a briefing good; length is "the listener's time, not a quota" | 23 | Current principle `[writing-is-the-problem]`. |
| Narrated timestamps ("as of Sunday…") | Banned | 25 | Current. |
| Would sample scripts help? (the user) | `examples/` read at import as the house voice | 28 | Current — "the strongest lever" `[examples-lever]`. |
| A story, not decoration (the user) | Opening concrete and opens a question; reverses §23's "open with the answer" (inverted pyramid) | 29 | Current `[no-inverted-pyramid]`. |
| Endings | "Do not end. Widen." — one named thread | 30 | **Reversed by §48** (asked twice): land on the most concrete thing and stop; no hook, no rhetorical question `[endings-do-not-tease]`. |
| Withholding risk | Satisfied first, curious second; never withhold | 31 | Current `[satisfy-first]`, `[never-withhold]`. |
| Quality, consistency, relevance (from use) | Episode intelligence; dated, graded packet; `DEPTH_BANDS`; story shapes, never boxes | 82 | Current `[inputs-not-prompt]`, `[depth-not-words]`. |
| A final score for a game in its third quarter | Situate, never orient; an in-progress shape; three states | 88 | Current `[situate]`, `[started-not-finished]`. |
| A perfect episode that opened by apologising | Opening brief tells the writer research is coming; `OpeningGuard` drops disclaimers | 94 | Current `[opening-last]`. |
| The title was the question re-cased | Model writes `<<TITLE: …>>`, stripped, cached | 104 | Current `[title-from-content]`. |
| "The opening first couple of sentences … confusing" | The from-knowledge cover half deleted; nothing written before retrieval; decide the whole piece first | 108 | Current `[third-cause-opening]`. |
| Summary on cards; a title before the first word | `<<SUMMARY:>>`; provisional title from the brief | 127 | Current. |
| Titles too vague | **Clear first, curious second** | 142 | Current. |
| Numbers and abbreviations read badly | `spoken_text.speakable` rewrites only what the voice is handed | 161 | Current. |
| Startup tile titles named nothing | Card takes the written episode's title | 161, 174 | Current. |
| Hard names said wrong (28/09) | `Brief.pronounce`, `<<SAY: Name = respelling>>`, admin lexicon | 165 | Current `[op-voice]`; unheard. |
| Censorship (owner's words) | **Only slurs removed** ("a slur"); swearing stays with an **E** | 171 | Current `[slurs-only]`. |
| An NFL episode argued with its sources | Factual disagreements resolved silently; sim-league pages screened | 178 | Current. |
| Titles misspelled | EI and writer titles spelled correctly | 182 | Current `[autocorrect-at-send]`. |
| A written live-story tile should name and categorise itself (owner) | `<<CATEGORY:>>`; later listeners see the writer's title and summary | 189 | Current `[title-from-content]`. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Content-driven browse length (owner's spec) | Floor 45 s, target 90 s, ceiling 135 s | 836 | Changed by §882. |
| Structured browse scripts under a hard cap (12.11) | Lede / nut / body / close; 1:30 target, **2:15 cap** in code; search holds its time; injuries last, stars only | 881, 882 | Current `[structured-scripts]`, `[duration-ceiling]`, `[sports-injuries-last]`. |
| The standard episode length | **1 min** (§305) → **1.5 min** (§332: "2 minutes feels too long and 1 minute feels too short") | 305, 332 | Browse now §882; search default 1.5 `[search-bar]`. |
| An apology instead of a type name | The listener's sentence for a failed episode, in the owner's wording | 306 | Current. |
| Short Haiku episodes; more examples (10.16) | Two new examples; 1- and 5-minute examples (§287) | 286, 287 | Current `[examples-lever]`. |
| Episode quality by category | Measured per tree node (§309); a checker in `/admin`, no examples on nodes (§310); read against the house standard (§711) | 309, 310, 711 | Current `[episode-quality]`. |
| Story shapes (proposal 5 of §522) | Drafted (§523); profile and comparison added, Shakespeare may change the shape (§524); signed (§525, §526, §534) | 523–526, 534 | Current (`docs/story_shapes.md`). |
| Training the writer | High effort where nobody waits; the ear checked in code; before-and-after pairs | 521, 522, 527–530 | Partly current; see §630. |
| Adopt the stronger model's candidates (11.16) | Adopted (§626), measured (§629), **taken back out** (§630); writer told how to date a figure; the material check widened (§628, §632) | 625–634 | Example and pairs **reversed by §630**; guard current. |
| One sentence of anyone's words in every episode | A quote is one sentence at most | 436, 439, 441 | Current. |
| A game episode written from two records | Facts from the scoreboard and records only (§857); a hand-written pinned preview (§858, cut to ~1:10 in §861) | 857, 858, 861 | Current. |
| An episode said Denver led, then Golden State | Fixed | 880 | Current `[score-guard]`. |

### 2.9 Research and truth

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Should search be on? | Off (§24) → question decides (§55, widened §57; a bug meant it never ran, §62) → **always** (§76) | 24–76 | Current `[always-researched]`. |
| "The model doesn't seem to be searching" | Attached web-search tool now instructed; `/api/health` reports `build` and `search_mode_source` | 77 | Tool later deleted (§135); health fields current `[server-says-build]`. |
| Quality/relevance (see 2.8) | EI decides what to search **before** the search; recency filters, credibility sorts; dates computed in code; hostnames never in the packet | 82 | Current `[ei-before-search]`, `[recency-credibility]`. |
| Live scores / prices | `live_facts.py` seam; closed status vocabulary; seven lookup outcomes; freshness enforced | 82, 88, 89 | Current `[live-facts]`. |
| Sources visible to the listener | Provenance panel; hostnames never reach a prompt | 91 | Current `[provenance-all-paths]`. |
| Providers | API-Sports, SportsDataIO, Finnhub, Alpha Vantage, Polymarket (always "a forecast, never an outcome"); AP Elections and Decision Desk declared, unimplemented | 91–93 | SportsDataIO and Alpha Vantage removed (§262); API-Sports removed (§280); Finnhub removed (§418); sports are BALLDONTLIE's, markets Tiingo's `[sports-balldontlie]`; Polymarket current. |
| Nothing written before retrieval | Both research backends retrieve before the writing call; the writing call has no tools | 108 | Current `[nothing-before-material]`. |
| What if search comes back empty? | A ladder; a narrow refusal (`NoEvidence`) only for current-dependent questions, refunded (at the owner's direction) | 109, 110 | Current; ladder changed by §135. |
| Owner's four instructions | **Claude's web search is deleted**; information comes only from Exa, GDELT, Polymarket, Finnhub and API-Sports; API-Sports uses the full daily allowance and shows **the score** (as a live line, never in a title); providers switched on by their keys | 135 | No model web search still current `[always-researched]`; the providers changed: Exa → Perplexity then Parallel (§258, §357), API-Sports → BALLDONTLIE (§280), Finnhub → Tiingo (§418). |
| "Sunday Night Football recap" got the wrong game | Named broadcast slots resolved to one game by kick-off | 163 | Current. |
| Is API-Sports enough? (9.30) | Yes for scores, schedules, records (now counted in code from the schedule); not for injuries and lineups. Options listed: SportsDataIO, MySportsFeeds, Sportradar | 178 | **Answered by §275–§280**: BALLDONTLIE for games, standings, player seasons and injuries. |
| Ten sports, each on its own plan, counted on /admin | Soccer, American football, basketball, baseball, hockey, rugby, volleyball, F1, MMA, AFL; `API_SPORTS_TIERS`; per-sport rows on `/admin` | 180 | **Removed with API-Sports (§280)**. |
| The listener's clock | `X-FAM-TZ` from the device; Settings can pin a zone; editions use Eastern | 186 | Current `[listener-clock]`. |
| Sweeps every 15 min (owner first asked 2 h for all, then narrowed: sports must stay fresh) | Sports/markets 15 min, news and Polymarket 2 h | 156 | Changed by §191. |
| Outside services asked all day with nobody looking (owner's direction) | Sports: **followed leagues only**, only while their games are on, only if somebody drew the rails recently; Finnhub every 2 h; a refused catalogue not re-asked that day | 191 | Changed: swept leagues every 15 min while a game is on **whoever is looking** (§709); Tiingo every 2 h `[sweep-on-demand]`. |
| Small-town news was invented; no weather (owner's decisions 02/10) | Local news from the town's outlets' RSS → county → Exa (now the search backend) on known outlets, **never GDELT**; an empty town opens with a code-composed gap line, then weather, then county news; weather NWS then Open-Meteo, fetched on demand then swept 05:00/17:00 local | 194 | Current `[local-news-ladder]`, `[weather]`. |
| GDELT failing from Render | Breaker and an optional static-IP proxy (`GDELT_PROXY_URL`) | 204 | **Superseded by §211**: breaker, pacer and proxy deleted; proxy never bought. |
| GDELT failing from Render: 384 of 384 DOC API requests on 1/10 (owner's direction) | GDELT read from its **15-minute export files**, never its search API: one background job (~200 requests/day, whatever the traffic) keeps a 24-hour copy (`gdelt_export.db`); the story sweep, the trending source and the research rung read the copy, so no listener's tap reaches GDELT; an empty or stale (>1 h) copy is an outage | 211 | Current `[gdelt-exports]`; the copy is a file on the web machine, out of the listeners' database, since §763. |
| Polymarket beside every outcome-dependent question (owner) | `live_facts.forecast` asks Polymarket beside the live lookup whenever EI marks `outcome_dependent` (not weather, town questions, or elections already looked up); a forecast after the live block, never evidence, never `plan.live`; markets found by Gamma's search on the brief's subject | 211 | Current `[forecast-beside]`. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| GDELT's failing downloads; Finnhub and local feeds (owner) | Diagnosed and fixed | 220 | Finnhub removed by §418. |
| Replace Exa (10.12) | Parallel and Perplexity | 258 | Exa deleted from the pipeline (§274) and the code (§279); **Perplexity primary, Parallel the second look** (§357) `[always-researched]`. |
| A score never spoken unless the scoreboard said it | Bills–Rams searched just after it ended | 259 | Current `[score-guard]`. |
| EI writes Parallel's inputs | An objective and two or three queries | 260 | Current. |
| Which provider an episode was routed to; routing and matching (10.14) | On `/admin`; the provider is asked when the question names what it covers | 264, 265 | Current `[live-route]`. |
| A market price fresh for an hour (10.14) | Five minutes was too severe | 266 | Current. |
| What the sweeps know reaches the writer and survives a redeploy | Four changes | 267 | Current. |
| The writer's evidence gaps (owner's list) | A bigger packet, more trusted sources, standings, Trending's outlets, local seeds | 276 | Current. |
| Sports to BALLDONTLIE | Player season and injuries (§275); games, standings, F1, UFC and the sweep (§277); **API-Sports removed** (§280); ALL-ACCESS plan (§419) | 275, 277, 280, 419 | Current `[sports-balldontlie]`. |
| A reference look beside the search | Wikipedia and Wikidata | 278 | Current. |
| Free plans while developing (10.16) | API-Sports and Tiingo free tiers | 290 | Superseded by §418 (paid). |
| A history archive (10.24: "we are going to use MongoDB") | Planned (§307), built on Atlas (§308), the second packet (§311, §313); sweeps' scores and prices kept (§315); no archive for an empty search, for now (§316) | 307–316 | Current `[two-packets]`. |
| May FAM keep what providers return? | Terms read (§354, §355); **nothing Parallel returns is kept** (§366); intake records the provider (§358) | 354, 355, 358, 366 | Current. |
| Parallel vs Perplexity measured (§356) | Perplexity primary | 357 | Current. |
| API-Sports and Finnhub removed; **BALLDONTLIE and Tiingo paid for** (11.02) | No code caps on Tiingo (§421); GNews on Essential; GNews, BALLDONTLIE, Tiingo and Open-Meteo all paid (§422) | 418–422 | Current `[sports-balldontlie]`. |
| Tiingo credited | On the Terms page (§420), in the episode and sources (§566): "Market data powered by Tiingo." | 420, 566 | Current `[tiingo-credit]`. |
| Legal guardrails (11.03) | Accusations, private people, what the archive may keep; public figures only (§431) | 429, 431 | Current. |
| Facts, never advice | Built | 425 | Current. |
| GNews comes first for Trending | The watcher spends inside the day's allowance, after a reserve | 848 | Current `[watcher]`. |
| Always look up the scoreboard for a named team or league | Built | 883 | Current `[live-route]`. |

### 2.10 Voice

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Choose a voice | `/api/voices`; voice is **not** in the script cache key | 19 | Current. |
| The voice must ship with the app | Piper as a dependency; hosted per-character voices not adopted | 20 | Piper **deleted** when Chatterbox became the only voice (recorded in rule `[op-voice]`, no separate section). |
| A/B two WellSaid voices (Chase J, Kai M) in the product | Built as an alternate engine | 59, 60 | **Removed (§61)**: two episodes exhausted a month's quota. |
| The GPU was 99% idle | Voice moved off the app's machine to RunPod; Resemble's hosted API priced and rejected | 75 | Current. Remote vs in-process kept as a deliberate knob; a pod-plus-endpoint hybrid is built and off (§784). |
| The voice address kept breaking | Discovered, verified by a real call, workers register themselves | 78, 112, 117, 119, 120 | Current `[voice-address-discovered]`. |
| Stop the nightly pod schedule | Deleted; the voice runs continuously (GPU billed 24 h) | 118 | Current. |
| The GPU is the largest bill (owner) | A cached episode's audio is kept and replayed, never re-voiced | 132 | Current `[no-audio-files]`, `[decouple-script-audio]`; kept in R2 as Opus since §237. |
| A bank of voices | `voice_bank.py`; search picks; every other surface draws one per episode and keeps it | 147 | Current `[op-voice-bank]`; the player never picks (§693); the original voice is out (§703). |
| Manage the bank without a terminal; "Ian" | Voice bank card on `/admin`; `reference_3` is shown as **Ian** | 161 | Card current; the original voice was taken out of the app (§703). |
| "Sometimes has a noticeable southern twang" | Investigated (§175) → "Make the fixes": seeded chunks, conditionals prepared once, recording fingerprint, `chatterbox-tts==0.1.7` pinned, recording checks, `verify_voice.py --fingerprint` | 175, 176 | Current. Weights not pinned; **which reference take is canonical is the owner's call**. |
| RunPod GraphQL rate limits (email 30/09) | REST v2 first; owner decision: **stay on pay-per-second workers**; first active worker on launch day | 179 | Changed: an always-on worker ran from §578 (moved off the 4090 in §651); delete old pod-lookup paths in January 2027. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Opus, not MP3, at 24 kbps, in R2 | Kept audio goes to Cloudflare R2 as Opus (§237), 24 kbps (§238), Opus not MP3 (§239), to the app (§242); replays straight from R2 (§252); the bucket and nowhere else (§293); Safari replays off the server (§294) | 237–242, 252, 293, 294 | Current `[no-audio-files]`. |
| The voice up three days and the app could not find it | Fixed | 318 | Current `[voice-address-discovered]`. |
| The voice bank trims an upload; takes a Voice Memo | Trims (§328); M4A decoded on upload (§586) | 328, 586 | Current. |
| Woken when the app opens | Not at the tap | 329 | Current. |
| Every voice heard as the default | Fixed | 333 | Current. |
| Chatterbox faster (11.04) | The fast T3 loop, off until measured | 446 | Open (measure). |
| The voice's cost | An always-on worker cost $40/day (§578); off the 4090, ~$40 → ~$14/day (§651); flex workers when the owner chooses (§613); voiced just in time (§614); editions voiced ahead (§610); scales from RunPod's console (§783) | 578, 610, 613, 614, 651, 783 | Current. Dollar figures are measured bills as reported in those sections. |
| A pod for the steady voice, the endpoint for overflow | `REMOTE_VOICE_HYBRID=1`, built and **off** (no pod capacity on 2026-12-05) | 784 | Open (switch on when a card is available). |
| The original voice | Out of the app | 703 | Current `[op-voice-bank]`. |
| Search alone picks a voice; never the player | Built | 693 | Current `[op-voice-bank]`. |
| The voice sounds flat | A listening trial on `/admin` (§790); a register table, off (§792); every voice at "Lively" 0.75/0.3 (§812) → **0.7 / 0.35** (§854) | 790, 792, 812, 854 | Current `[voice-expression]`. |
| A loud sung note after the words; "Hmm." | Found, retaken or silenced (§856); both causes fixed (§879) | 856, 879 | Current `[voice-expression]`. |
| Pronunciation | Wikipedia per name (§323, §324); dictionary and voice round trip (§325); capitals as words (§567, §569); dashes (§576); a hand seed under an admin (§663); the breathed h (§664, §676); the whole list audited and a rulebook (§677); the owner's ear (§678, §679); NVIDIA one reading (§680); "What Is FAM" (§775); refusals name their reason (§855); ACL and Curry (§862) | 323–325, 567–576, 663–680, 775, 855, 862 | Current `[op-voice]`; rulebook is the `pronunciation` skill. |
| Hermione, the respelling reader | Signed (manifest v10, §708); reads nightly (§860) | 707, 708, 860 | Current. |

### 2.11 Caching and prefetch

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Share output between users | Shared script cache; personal queries never stored | 11 | Current. |
| Prefetch on typing pause | Built | 25 | **Removed at the user's request (§27)** `[no-typing-prefetch]`. |
| Near-match cache | Built, off | 68 | Turned **on by default in §107** when the owner asked how to reuse topics and titles `[match-at-write-time]`. |
| Prefetch for the browse surfaces | Framework, shipped off | 83 | **On at the owner's direction (§105)**, briefs only; scripts opt-in `[myfam-warms-briefs]`, `[prefetch-same-key]`. |
| Real sentence model | Installed (§131); it did not earn its place in the cache; used by the ranker instead | 131 | Current `[dec-embedding]`. |
| GPU bill | Cached audio kept (see 2.10) | 132 | Current. |
| Every episode lives a week, stamped with when it was sourced (owner's rule) | **Kept** a week; **current** per `ttl_for` | 143 | Current `[cache-week]`; sent, saved and vibed episodes kept while the row is (§612) `[sent-is-kept]`. |
| The same question twice was two episodes; history played a third (owner, from a phone) | Volatile window 2 h; every episode has an id; history replays it by id, never writing; pins two weeks | 173 | Current `[heard-is-kept]`. |
| No cached scores | A sports score or update short of final is never current | 182 | Current `[ttl-from-evidence]`. |
| Cheaper writing | Prompt caching; editions batched at 50% | 179 | Current `[writer-savings]`; every writer written ahead batched since §654. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Every store can live in Postgres (owner's call) | Option B | 243 | Current `[storage-durability]`. |
| Pictures to the bucket; everything else to Postgres; production without a disk | §330, §339 | 330, 339 | Current. |
| Sent, saved and vibed episodes cached | "It generated a full new one": kept while the row is | 612, 868 | Current `[sent-is-kept]`. |
| One daily budget for everything written ahead | On `/admin` | 568 | Current `[prefetch-same-key]`. |
| The writer written ahead batched, at medium | Claude per episode, by day | 654 | Current `[writer-savings]`. |
| Room in the listeners' database | GDELT's copy a file on the web machine; expiry on a clock; tables named (§763); cost per listener and when to move up a plan (§764) | 763, 764 | Current `[gdelt-exports]`. |

### 2.12 Taste and ranking

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Interests on the first run | Up to six of eight facets, as tags | 70 | Cap **removed by §99** ("Remove the whole six topic limit - don't acknowledge that at all"). |
| Interest picker | Six most-played facets (§98) → a turning wheel (§99) → Settings wheel = what you listen to (§100) → no filler (§107) → **the wheel is gone; the long list is the page** (§142, owner) → **A to Z** (§170) | 98–170 | Current per §170 `[op-taste-scoring]`. |
| Language page | Stored, inert | 70 | Screen **removed in §100** (field kept). |
| What picks the four tiles, and could it be better? | Two-level vocabulary (subtags); impression fatigue that only damps | 80 | Current. |
| 85% through counts as finished | — | 104 | Current `[op-friend-profile]`. |
| "A random small school college football matchup" (20/09) | Subtag-aware affinity, familiar words, broad-match penalty, relevance floor | 114 | Tightened by §155, §187. |
| Four signals asked in order | Share, vibe, save are taste signals; click-through and `ENGAGEMENT_WEIGHT`; typed **location** (city/region join familiar words; country never boosts); a category tree grown from searches | 121 | Current `[op-taste-vocab]`. Weights changed by §187, §202. |
| An initial topic tree in the database | 180-node seed, a floor never a ceiling | 126 | Current; 90 team nodes added in §202. |
| Everything learned belongs to an account (21/09) | A guest's events are never logged | 127 | Current `[account-gates-kept]` — reverses §70's "interaction log outside the gate". |
| Meaning in Made for you; learn the order from taps | Semantic term; a logistic re-order that may never admit below the floor | 131 | Current `[dec-embedding]`. |
| "No random division II college football game on my Made for you" | Off-subject live stories excluded; top-up from evergreen tiles only, never the live pool | 155 | Current `[op-taste-scoring]`. |
| Vocabulary sweep every 2 h; place sports games in code | Sweep 2 h; the in-code placement was not built (the estimate behind it was wrong); league tagging put to the owner | 157 | Open (league tagging undecided); major-league teams are seeded under their leagues `[taste-tree]`. |
| "Not interested" (27/09) | Hide event | 161 | **Removed by §171**: "The algorithm should work naturally"; back **only in a tile's ⋯** (§499, `not_interested` -1.5) `[no-not-interested]`. |
| One search about Israel filled Made for you with Middle East sport (owner's weights and rules) | Search 2, play 1, finish 2, skip −0.5, save 2, vibe 2.5; markets reach Made for you; ≤ 2 per heading; no far minor league; subjects vouch only in their own field | 187 | Weights changed by §202; **Made for you ranks on chosen topics alone since §705** `[mfy-chosen-only]`; the rules still hold for the other rails `[mfy-field-variety]`. |
| Taste as a subject tree; interests never fade (owner) | Specific subjects lead, headings inherit 0.6 per level; chosen interests weigh 2.0, added after normalisation, never decay; search 1.5, finish 1.5, pick 2.2, mix add 2.0 | 202 | Current `[taste-tree]`, `[interests-constant]`. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Everything that categorises an episode | One episode, one category | 209 | Current `[one-category]`. |
| Where the tree runs out | The writer grows it, meaning fills it, towns get a street | 235 | Changed by §826: nothing grows the tree alone `[tree-candidates]`. |
| Chosen interests reaching the ranker as nothing ("Boston sports") | Fixed, with 94 of 208 other interests that had the same fault | 695 | Current. |
| "What topics do you want to follow" | Follow step rebuilt; following from inside the app (§696); "My topics" public, followers-only while private (§697) | 696, 697 | Current `[follow-topics]`, `[chosen-subjects]`. |
| Every team a listener can follow; a league; college with conferences and Top 25 | Built | 746, 769 | Current. |
| Not interested in a tile's ⋯ (11.3) | -1.5; keeps that tile off every rail, Trending and the grid | 499 | Current `[no-not-interested]`; reverses §171 for that menu only. |

### 2.13 Social

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| A social layer | **Echo**: a row pointing at an existing episode | 39 | Renamed **VIBE!** in §95 (`echo` in code) `[op-social-live]`. |
| Echo on every player | Every player | 42 | Mini bar excluded since §97. |
| Interface packet: messages and share | Three invented contacts **removed**; real friends and messages; nine share destinations; Audio/Transcript toggle **removed** | 95 | Current `[no-dead-controls]`. |
| Profile photo crop | Move-and-scale editor | 96 | Current. |
| Friend's profile and followers (owner's 22 items) | Own screen; new followers announced; `/api/person` shows only what they published; 85% = finished | 104 | Current `[op-friend-profile]`. |
| A share link landed on the whole app | `/s/<id>` lands on one episode; everything else is a door | 106 | Current `[share-link]`. |
| Chat didn't update | Polling by row id; optimistic send | 107 | Current `[op-social-live]`. |
| Share link was relative; stories didn't post | Host from the request; story cards are PNG files | 114 | Current. |
| Faces, typing dots, banner | Built | 127 | Current. |
| YourFAM design packet | Hub, messages, chats, friend profiles, Topic screen; interest cap **5** (was 4) | 133 | Changed: twelve interests, the first five on the profile (§1053); hero and grid (§341) → **Listening / Rankings** (§727); interest pills open nothing (§662) `[op-profile-hub]`. |
| 9.23 second packet | Inbox refresh; return makes a newline; **Delete chat** (one side); share sheet selects then confirms; follower popup once ever | 142 | Current, except Return: it sends since §590. |
| VIBE as a story for 24 hours (27/09) | Rings and a story viewer | 161 | Current; **§162** keeps vibes on the profile for good; a story editor since §213; vibes as posts since §547 `[vibe-posts]`. |
| Folders | On Save for Later and My Vibes, made only by the listener | 162 | Current `[save-pointer]`. |
| Own interests on own page | Removed (§174) | 174 | **Reversed by §178**: one sideways-scrolling line. |
| iMessage share; Join FAM | Bare link; "Join FAM for free" always drawn | 175 | Current `[share-link]`. |
| 10.1 third set | Invite new users; no (+) in YourFAM header; friends with vibes first; swipe between friends; picture opens profile | 184 | Current `[friends-vibes-first]`. |
| Invites name familiarize.net | `APP_HOME_URL` | 186 | Current. |
| A caption on a vibe; comments (10.5) | Optional caption on a vibe; comments on Explore | 203 | Caption sheet replaced by the story editor (§213) `[vibe-caption]`; comments left with the reel (§499), kept server-side for old clients `[explore-reel]`. |
| Posting to social accounts | Never | — | Current `[no-social-posting]`. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Your own story; VIBE! as a story editor; holding pauses; group chats (10.6) | Built | 213 | Current `[vibe-caption]`, `[group-chats]`. |
| The share sheet | Groups, Friends, a search beside each | 236 | Current. |
| Instagram's faces; a story with no episode (Birthday packet) | Built | 297 | Current `[friends-vibes-first]`, `[vibe-posts]`. |
| A friend's friends (10.16) | `/api/person` carries them | 285 | Current. |
| A shared episode invites into the conversation | Its note goes via `/waitlist` | 319 | Current `[share-link]`. |
| YourFAM as a hero over a grid; a friend's profile the same | §341, §345 | 341, 345 | Grid **replaced by Listening / Rankings (§727)**. |
| Vibes as posts | The line, a player in the post, likes and replies | 547 | Current `[vibe-posts]`. |
| Messages only between friends | One-to-one and new group chats | 520 | Current. |
| Stories straight into Instagram and Snapchat; a link previews with its picture; from every share button | §558, §559, §601 | 558, 559, 601 | Current `[link-picture]`. |
| Shared links | The picture and audio behind the waitlist, Message between friends (§575); a shared episode for anybody (§584); "Can You Tell Me How…" titles (§615) | 575, 584, 615 | Current `[waitlist-gate]`. |
| Private mode | Plays and searches shown to nobody; vibes and interests for followers only | 638 | Current `[private-mode]`. |
| Interest pills on a profile open nothing | Built | 662 | Current `[op-profile-hub]`. |
| Finding friends | A sign-up step (§665) → **out of sign-up**, the Friends page is Instagram's (§704); mutuals (§666, §667); no follow-back nudge (§668); five ways into the graph (§669); QR codes (§670–§672) | 665–672, 704 | Current `[find-friends]`. |
| Friends \| Following tabs (11.16) | Built | 637 | Current. |
| A follow is a friend request (12.2) | An unreturned follow is a request; friend = mutual | 747 | Current `[op-follow-graph]`. |
| yourFAM: Listening and Rankings | In place of the vibes and playlists grid | 727 | Current `[op-profile-hub]`. |
| Who viewed your story | Web (§803), iPhone (§805) | 803, 805 | Current `[story-views]`. |
| VIBE!'s text typed as Instagram types it | Built | 838 | Current. |
| A vibe deleted whole | Story ⋯, My Vibe X | 499 | Current `[vibe-posts]`. |

### 2.14 Accounts, identity, waitlist, tiers

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Accounts | Identity is a server-minted session; an account is credentials attached to it; no password reset (no delivery) | 66 | Current `[op-identity]`; password reset by emailed code since §244. |
| What does "Skip for now" cost? (owner's answer) | **Anything kept needs an account; anything heard does not** | 70 | Current `[account-gates-kept]`; event log brought inside the gate by §127. |
| Google and Apple sign-in | Drawn, not connected (§70) → the form is the screen; Google/Apple are the iOS app's (§161) | 70, 161 | Current; Sign in with Apple works in the iOS app (§538, §539). |
| The app should open on sign-up | Opens on sign-up with a guest door | 107 | Current; guest door later withdrawn. |
| One sign-up screen | `gateActions()`; "Skip for now" renamed **Continue as guest** | 114 | "Continue as guest" **withdrawn until public (§197)**. |
| Quota counted requests (production 429s) | Counts episodes, refunds failures | 79 | Current `[limit-episodes]`. |
| Tiers | Built; enforcement **off** (no checkout) | 81 | Switched on in production by §207, **off again since §519** ("everyone unlimited", `ENFORCE_QUOTAS=0`); billing built in §656–§658 `[tiers-off]`, `[web-billing]`. |
| Pre-launch waitlist (owner's spec, `WAITLIST.md`) | App closed until an account is active; email + password; Viral Loops sends email | 183 | Current `[waitlist-gate]`; the join is the email alone since §606/§619; shared episodes stay open. |
| familiarize.net gated | Nothing to build; the owner sets `WAITLIST=1` and `PUBLIC_BASE_URL` in the Render dashboard | 186 | Changed: the bare address is the website for everybody, `/app` the web app (§701, §719). |
| A second account from one browser was refused | An account is its email and password, **never the device** | 190 | Current `[op-identity]`. |
| A waitlist join made an ordinary account | A `/waitlist` join is always waitlisted; the app's Sign Up goes there; profile gains birth date, location, phone | 192 | Changed: the app's sign-up joins in-app (§743); the join asks no Terms or profile (§749); phone optional (§791). |
| Viral Loops refused every grant's flag (05/10) | `flag` sends `{"participants": [{"email"}]}`; the refusals for that one cause are re-sent once at boot | 205 | Current. |
| Let in ticked people, or the first N in line (05/10) | `/admin/waitlist` checkboxes, **Let in selected (N)**, **Let in the first [N] in line**; the page turns red while `WAITLIST` is off; `tools/check_js.py` parses `admin_ui/` too | 206 | Current; turning the waitlist on stays a dashboard switch `[waitlist-gate]`. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| The waitlist page (10.6–10.15 packets) | Two carousels (§212), turned by hand (§218); profile after joining (§215); topics and a place (§219); a video (§284); features, founders and our story (§282) | 212–219, 282, 284 | Changed by §698/§701 (the website). |
| An admin is never on the waitlist; sees it as a member would | §216, §233 | 216, 233 | Current. |
| Typing the address | Opens the app (§217) → the waitlist (§219) → the app's sign-in (§231) → **the website, never a redirect; `/app` is the web app** (§701, §719) | 217, 219, 231, 701, 719 | Current per §719 `[waitlist-gate]`. |
| A let-in account set up first | Built | 214 | Current. |
| Report and block; ask before words go to the AI (App Store 1.2, 5.1.2(i)) | `moderation.py`, `consent.py` | 222 | Current `[app-review-safety]`. |
| Privacy policy, support page, legal PDFs | `SUPPORT_EMAIL` set by the owner | 223 | Current. |
| The Terms agreed with a checkbox | Clickwrap (§228); rewritten against YouTube, Instagram, Spotify, OpenAI (§295); an X out (§300) | 228, 295 | Current. |
| Password reset | An emailed code (§244); Forgot password on every log-in (§297); eyes on password fields (§283) | 244, 297 | Current `[op-identity]`. |
| How a waitlist account is made | Email alone (§296) → a password again (§571) → **email alone; let in, the first step is a password** (§606) → **email alone signs in; the first password typed twice** (§619); phone optional (§573, §791); no Terms or profile at join (§749) | 296, 571, 573, 606, 619, 749, 791 | Current per §619/§749/§791 `[waitlist-gate]`. |
| Ready for Apple | Revoking Apple sign-in; a report reaches a person | 301 | Current. |
| The waiting screen plays the samples | Built | 302 | Current. |
| Letting somebody in tells them | A free month to claim (§587); the email without TestFlight steps (§744); a refused text says why (§781) | 587, 744, 781 | Current `[waitlist-notice]`. |
| **Everyone unlimited** (11.9) | Tiers built, off | 519 | Current `[tiers-off]`; reverses §207's production quotas. |
| **Paying for FAM** (11.18) | Stripe on the web (§656); Apple IAP (§657); students by .edu (§658); free tier: 1 search / Go Deeper a week, tiles free, half a mix, no own mixes; every paid plan unlimited | 656–661 | Current `[web-billing]`. Prices are the owner's; see `FINANCIAL.md`. |
| FAM Ambassadors | A code: tag, free unlimited, off the waitlist | 648, 649 | Current `[ambassadors]`. |
| The security audit | Sign-in, sessions, what every response says | 620 | Current. |
| Creating an account in the web app | Joins in-app, not the website | 743 | Current `[waitlist-gate]`. |
| The activation step | Privacy wording drafted (§395, §409); approved, counted by default (§410); API (§411), screen (§414); totals only for groups of 100+ (§415) | 395, 409–415 | Current. |

### 2.15 Operations

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Per-listener cost | `metering.py`; marginal cost never blended with the fixed floor | 73 | Current `[metering]`; GPU line fixed in §207. |
| "The accounts that were created are erased" on redeploy | Every store derived onto `/data`; health measures durability | 107, 114 | Current `[storage-durability]`. Needs a Render disk attached. |
| Remove demo data | `tools/wipe_demo_data.py`, `/api/admin/wipe`; derived state cleared too | 114, 124 | Current `[wipe-derived]`. |
| An admin tracker that is up to date | `/admin` reads the real stores and answers questions | 150 | Current. |
| Admin asks for a password | Email + password, own cookie (§153); every visit (§161) | 153, 161 | Current. |
| A staging deployment that spends nothing, compatible with older app versions | `fam-staging` (zero spend, GDELT and Polymarket off too); client registry, contracts, kept web releases at `/v/<version>/` | 172 | Current `[zero-spend-staging]`, `[old-clients]`, `[staging-flow]`. |
| Instant feedback | Feedback button and `/admin` inbox; reports from the player carry the episode | 175, 178 | Current. |
| Cost changes (RunPod email) | Prompt caching, batched editions, provider counts on `/admin`, `SCALING_TIMELINE.md` | 179 | Current. |
| Five fixes from the financial breakdown (05/10) | Quotas on in production; GPU priced at 4.6× realtime, $0.69/h; Exa fallback $0.015; GDELT breaker + proxy option; licence flags (`GNEWS_PLAN`, `FINNHUB_PLAN`, `commercial_ready`) | 204 | Current, except the GDELT breaker and proxy (deleted in §211); plans not bought. |
| Training documentation, and the bugs it found (05/10) | `docs/` ONBOARDING, BACKEND, FRONTEND, DATA, PRODUCT_HISTORY, FINANCIAL brought up to §208; 13 older files corrected; fixed: `Dockerfile.gpu` pins all 20 stores, account deletion clears `scripts.author`, local news pruned past 30 days, dead `DEMO_MODE` removed, web page acts on deprecated/retired status, CORS, replay clock | 208 | Current. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Ready for Apple: a load test, universal links, `APP_STORE.md` | §221; a thousand listeners (§240); cheap fixes (§241) | 221, 240, 241 | Current. |
| The content filter for App Store 1.2 | Names, messages and photos (§224); the photo check on Haiku 5.5 (§225) | 224, 225 | Current `[slurs-only]`. |
| Where Claude could save money | Small calls on Haiku 5.5 (§227) → **reversed: back on Sonnet** (§249) → brief on Haiku at medium (§261, §268) → writer on Haiku at low (§270–§273) | 227, 248, 249, 261, 268–273 | Current: brief Haiku medium, writer Haiku low, medium ahead `[small-calls-haiku]`. |
| The finance workbook | Every service, every day, one file | 230 | Current. |
| The server refuses an empty Postgres beside a full disk | Built | 254 | Current. |
| SportsDataIO and Alpha Vantage removed | Neither ever had a key | 262 | Current. |
| The admin page (10.16 notes) | Errors that open, reports explained, transcripts that arrive | 289 | Current. |
| Errors visible | Every declined call (§273); the writer timed (§271); pipeline errors | 271, 273 | Current `[failures-visible]`. |
| Memory on Render | A memory report (§331); one process (§336); the waitlist page, local news and warm-up stop needless work (§338) | 331, 336, 338 | Current. |
| A backend operations handbook | `docs/operations/` | 508 | Current. |
| Deleting an account held a lock | Fixed | 518 | Current. |
| The brief's time limit | None (§602); made faster at the same effort (§603); a dropped connection (§796) | 602, 603, 796 | Current. |
| The Anthropic key leaves the cloud environment | Paid writing runs via `writing.yml` | 688 | Current `[no-api-key]`. |
| Returning listeners on `/admin` | Built | 639 | Current. |
| The sign-up walkthrough in `/admin` | Every step on the real pages | 722 | Current. |
| The app was slow | The loop did the database's waiting (§761); a read never waited on for ever, **production deploys by hand** (§762); screens open on what they last showed (§745, §750) | 745, 750, 761, 762 | Current `[staging-flow]`. |
| Blank screens; "No internet connection" | The server had stopped answering (§782, §794); background jobs to a worker of their own (§795); fam-worker follows fam's commit (§844) | 782, 794, 795, 844 | Current. |
| CI | Jobs time-limited (§729); the suite one hour → six minutes (§797) | 729, 785, 797 | Current. |
| Keith's emails | Only what lasts, once a day a cause, four a day at most | 802 | Current `[keith-email]`. |
| Nightly jobs out of Claude's day | Built | 840 | Current. |
| The table demo | `/admin/demo` then `/demo` | 847, 849, 851 | Current `[table-demo]`. |

### 2.16 Landing page, intro and brand

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Fake desktop status bar (9:41, dots) | Removed | 170 | Current. |
| The demo is the phone | At phone width the page is the app | 163 | Current. |
| Sign-up screen | Rotating samples of today's three most-played kept episodes; heading "Listen to anything you want to know about" | 181 | Current; drawn as the rails' card (§186); play in place (§197); the waiting screen plays them (§302). |
| App icon | The double chevron | 195 | Current; drawn as "Refined Gold" since §888. |
| Entry hand-off | Wordmark folds into the chevron, slides to the rails screen | 196 | Changed by §201: chevron **charges** (copper → yellow) instead of turning; plays **every time the app opens**; glow removed at the owner's ask; a sound effect is planned. |
| Waitlist page explains FAM | "What is FAM", real app screens, founders | 198 | Rewritten by §199, §200; the website replaced it (§698, §701). |
| Social information | Hero line "The social information network" | 199 | Current. |
| The real problem | "Being in the know shouldn't be a full-time job"; founders' photo; "© 2026 APALI. All rights reserved." | 200 | Rewritten by §246 (the problem); the founders' photo replaced in §282; the website names Apali LLC (§781). |
| The FAM Doctrine | "What is FAM" tells the owner's doctrine: three problems → information isolation → social information, the cure | 246 | Current. |
| The type read as generated (Fraunces / Space Grotesk / JetBrains Mono) | Bricolage Grotesque + Geist + Geist Mono, chosen by the owner from six photographed systems; a role-for-role swap | 204 | Current `[typefaces]`; the landing page's phone-screenshot cards still show the old type until retaken. |

**Since §209 (to 2026-12-13)**

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| The FAM Doctrine | "What is FAM" told as it | 246 | Current. |
| One wordmark face, light by default, a shorter waitlist (10.10) | Built | 250 | App dark since §546. |
| White behind cream tiles, View Your FAM, a group photo, tab icons with life (10.11) | Built | 251 | Current. |
| Motion | Ten picks (§292); twelve (§298); round three page by page (§640–§645); sign-up and sign-in (§723); the pill at the bottom a plain line (§299) | 292, 298, 299, 640–645, 723 | Current `[motion]`. |
| The FAM mark above the dial and the glide | Built | 542 | Current. |
| The website | The homepage opens on the app in pictures (§698); familiarize.net is the website (§701); three playable episodes (§732, §733, §765, §766); own pictures (§771, §772); playlists band (§801); Our team, with emails (§786, §787); Apali LLC named (§781); Instagram's bio link opens the website (§774) | 698–801 | Current `[waitlist-gate]`. |
| The app icon | "Refined Gold" | 888 | Current. |

### 2.17 Agents and rule books

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| Agents (10.24–10.26) | `docs/FAM_AGENTS.md`: the first agent (§307), editor in chief and script supervisor (§312), the contextualizer and guardrails (§314); condensed into tabs with outside plugins and the Overlord (§340) | 307, 312, 314, 340 | Current (`docs/FAM_AGENTS.md`). |
| Each agent's model; FAM's own model layer | Decided per agent (§346); `agents/models.py` (§347) | 346, 347 | Current `[agent-model-layer]`. |
| Rule books "untouchable and unchangeable" | Agents run only under books the owner signed (§348); signed manifests v1 (§352), v2 (§392), v3 (§412), v4 (§441, §464), v5 (§443), v6 (§470), v7 (§505, §526), v8 (§534), v9 Egan (§583), v10 Hermione (§708) | 348–708 | Current `[agent-model-layer]`. |
| Phase 0 | Roster, hand-offs, task table (§349); Netenyahu as rules in code (§350); Agents panel display only (§351) | 349–353 | Current. |
| Phase 1: C3P0 and Nando | Nothing of the agents in front of the first word (§369); C3P0's plan (§370); Nando one node per episode (§371–§375); Nando decides from a code shortlist (§379); training N2–N7 (§380–§387); four items left (§390) | 369–392 | Current `[one-category]`. |
| Phase 2: Consuela and Sonic | Archive by node (§396); storage by provider (§397); consolidation (§399, §400); dedupe (§401); re-files at 90 days (§402); Sonic one dated packet (§403); training plan (§406, §407) | 396–407 | Current. |
| Phase 3: Mclovin and Shakespeare | Source screen (§434); per-sentence check (§435); quotes one sentence (§436); Shakespeare plans ahead (§437), on Haiku (§440); support is Mclovin's verdict (§452); limits 2 s / 500 tokens (§453); Shakespeare on searchFAM at low (§454–§456) | 434–456 | Current. |
| The production switches; Phase 4 prompt | §461 | 461 | Current (`docs/PHASE4_PROMPT.md`). |
| Answer keys for Consuela and Sonic | Proposed (§462), signed (§464); C2 thresholds stand (§465); whole sentences once (§466); key sentences only (§467) | 462–467 | Current (`docs/TRAINING_NEXT_BRANCH.md`). |
| Phase 4: Keith | Usage counts (§480–§482); monitors (§483–§486); incidents (§488); fixes observe-only (§490); agents against books (§491); cost per episode watched, never capped (§492); `/admin` figures (§494) | 480–496 | Current. |
| Nando on the background paths; graded by Sonnet ten a night; the owner's review queue | §501–§503 | 501–503 | Current. |
| Held agents | The owner releases them; a vendor's bad hour never holds one | 810 | Current. |
| An agent's background work counts as a run | Built | 860 | Current. |

### 2.18 Categories and pictures

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| "This rock is everywhere" | Several pictures per broad node; no hashed picture | 507 | Current `[player-layout]`. |
| "Rock Lead Theory" | A word on another facet no longer outranks the category's picture (§510); "lead" never a category alone (§511); 37 more everyday words (§512); no grown phrase holding one (§513); seeds added at the owner's word (§514–§517) | 510–517 | Current `[taste-tree]`. |
| The seed tree doubled | 322 → 677 nodes | 553 | Changed by §827/§834. |
| The category tree on `/admin` | Built | 554 | Current. |
| The tree out to another reader | Reviewed (§585); junk from searches declined (§599); an edit carries its episodes (§600) | 585, 599, 600 | Current `[tree-review]`. |
| One episode, one picture: the categorisation audit | A number for picture fit | 751 | Current. |
| A gate on new categories | Audit of the tree | 779 | Current `[category-gate]`. |
| SpaceX episodes | The aerospace picture | 804 | Current. |
| Your own picture on a tile | Replace and Add on `/admin/thumbnails` | 813 | Current. |
| Nothing grows the tree on its own | One resolver, candidates, an agent screens, the owner decides (§826); stage 3 run from `/admin` (§827); only what makes sense reaches the owner (§829); 336 owner nodes added (§834) | 826–834 | Current `[tree-candidates]`, `[tree-reviewed]`, `[candidate-queue]`. |
| League marks | Wait on the Team logos page; drawn once approved | 842 | Current. |

### 2.19 The iOS app

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| The lock-screen audio spike; App Store Connect | Written and filled in | 537 | Current. |
| Stage 1 and 2 | Sign in, DailyFAM, search, the player, You (§538); myFAM (§540) | 538, 540 | Current `[ios-native-client]`. |
| Sign in with Apple made a second account | Linking and deleting from the app | 539 | Current. |
| Builds | Each build an audit of Main since the last: builds 4–23 (§564–§873) | 564–873 | Current. |
| An iPad | iPhone-only; an iPad build possible, not made | 637 | Open. |

### 2.20 Outreach

| Asked (date if given) | What was decided / built | § | Status today |
|---|---|---|---|
| FAM on X | Threads found from our own episodes, posted by a person (§321); every card about the post it answers (§326); reads the post first (§337); adds to conversations (§368) | 321, 326, 337, 368 | **Replaced by §579** (communities to reach). |
| Go Deeper on LinkedIn | Built (§322, §327) | 322, 327 | **Removed by §367**. |
| Communities to reach | `/admin/groups` (§579); Egan a full agent (§580); Reddit's and X's APIs (§581); his own section (§588); "Copy for Claude" (§598) | 579–598 | Current `[community-outreach]`. |
| A link on Facebook | A wide card with the title (§621); a photo to post (§622); a captioned clip (§623); a link per community (§624) | 621–624 | Current `[post-kit]`, `[post-photo]`, `[post-clip]`. |
| Optional surveys | Episode check, day-3, two-week wrap-up | 560, 561 | Current. |

---

## 3. Reversals and removals

Each was tried, then undone. Deleted rather than disabled is the house habit:
"a knob left behind is an invitation to turn it back on" (it happened with
the cold open twice).

| What | Tried in | Undone in | Why |
|---|---|---|---|
| Prefetch on typing pause | §25 (the user's idea) | §27 (the user's request) | A speculative model call for every abandoned query; better on browse surfaces. |
| Cold open / adaptive opener | §9, §15, §17, §21 | Off §23; **deleted §55** | Eighteen contentless words cannot cover a 30–45 s wait. |
| From-knowledge "answer first" cover | §56 | **Deleted §108** | It wrote the confusing first ten seconds with no brief and no evidence. |
| "Open with the answer" | §23 | §29 | Inverted pyramid leaves a story nowhere to go. |
| "Do not end. Widen." endings | §30 | §48 (asked twice) | Heard episode after episode, it was a tease. |
| Web search off by default | §24 | §55 → §76 | Retrieval became half a second; guessing wrong meant stale answers. |
| Claude's own web search | §77 (attached), §109 (last rung) | **Deleted §135** (owner) | Information comes only from the named providers. |
| `EFFORT=high` | §108 | §129 (owner's explicit direction) | Hidden thinking was the largest wait on search. |
| WellSaid voices | §59 | **Removed §61** | Two episodes exhausted a month's quota. |
| Piper | §20 | Deleted when Chatterbox became the only voice (`[op-voice]`) | It reached listeners by fallbacks nobody chose. |
| Nightly pod schedule | before §112 | **Deleted §118** (owner) | The product was unavailable nine hours a day. |
| "Might like" rail / Explore New on the page | §32, §70 | §43, §96 | Off the page; ranker kept. |
| Weekly recap popup | §70 | §104 | An interruption about nothing; became a rail. |
| Downloads | before §96 | **Removed §104** | Save is a toggle; later offline listening returned in another shape (§161). |
| Language page | §70 | **Removed §100** | Never wired to anything; field kept. |
| Six-interest cap | §70 | §99 (owner) | It made people lie about a seventh. |
| Interests wheel | §99 | **Deleted §142** (owner) | The long list is the page. |
| Mixes private by default | §39 | §153 (owner) | Mixes should be found in search. |
| VIBE! on the mini bar | §95 | §97 | The one irreversible action on a crowded strip. |
| "What FAM can't stop listening to" filled from the bank | §32, §124 | §125 (owner) | The heading claimed plays that never happened. |
| Floors on every rail | §127 | §134 | Topping up the crowd row invented plays; only Made for you is topped up. |
| Trending reserved before personal rails (`WORLD_FLOOR`) | §114 | §134/§139 | Trending is chosen first from its own edition. |
| Trending from the live pool / GDELT | §102, §135 | §139 (owner: GNews only, no fallback) | GDELT could not answer from Render. |
| GDELT pacer, breaker and static-IP proxy | §144, §207 | §211 | GDELT is read from its export files; nothing is left to pace. |
| Not interested (card) and "not for me" (player) | §161 | §162, **§171** (owner) | "The algorithm should work naturally." |
| Dislike on Explore | §134 | §203 (owner) | No dislike anywhere. |
| Explore as a tab | §34–§36 | §181 | Messages took the slot. |
| Explore rail "What users are searching" | §181 | §203 | Replaced by the exploreFAM pill. |
| Voice search requires pressing send | §151 | §159 (owner) | A visible countdown with an X instead. |
| "Continue as guest" | §114 | §197 (owner) | Withdrawn until FAM is public; code kept. |
| Interaction log outside the account gate | §70 | §127 (owner) | Everything learned belongs to an account. |
| Own interests off own profile | §174 | §178 (owner) | Back as one sideways line. |
| Starter mix suggestions | §107, §138 | §184 | Removed from the page (still sent to old clients). |
| Tiers unenforced | §81 | §207 (production only) | One listener could spend ~$2 a minute. |
| Continuous-line illustrations | §84–§87 | Reverted from `Main` | Whole subsystem removed. |
| Share and vibe weigh the same | §121 | §187 (owner's weights), §202 | Owner set the weights. |
| Imagen 4 | §160 | §164 | Google shut it down 2026-08-17. |
| Tiers enforced in production | §207 | §519 (owner: "everyone unlimited") | Built, off, until launch; billing since §656. |
| Small calls on Haiku 5.5 | §227 | §249 (owner's executive decision), then back in stages §261, §272 | Weak briefs; Haiku returned once the brief had room (§268) and the writer was prepared (§270). |
| Light by default | §250 | §546 (app) | The app starts dark; the web stays light `[typefaces]`. |
| exploreFAM (reel, pill, swipe, comments) | §203, §255 | **Deleted §499** (owner) | "A complete afterthought"; endpoints kept for old clients. |
| No "not interested" anywhere | §171 | §499 (owner) | Back only in a tile's ⋯. |
| A waitlist join with no password | §296 | §571 → §606 → §619 | Confusing; settled as the email alone, a password typed twice once let in. |
| Typing the address opens the app / the waitlist | §217, §219, §231 | §701, §719 (owner) | familiarize.net is the website; `/app` is the web app. |
| Return makes a new line | §142 | §590 (owner) | Return sends. |
| Go Deeper on LinkedIn | §322, §327 | **Removed §367** (owner) | — |
| FAM on X (threads, cards) | §321, §326, §368 | §579 (owner) | Communities to reach replaced it. |
| The whole rail script before the tap | §359 | §706 (owner) | A rail tile is a title and a direction again; `RAILS_EDITION=1` restores it. |
| YourFAM's grid of vibes and mixes | §341 | §727 (owner) | Listening and Rankings. |
| Find your friends as a sign-up step | §665 | §704 | Out of sign-up; the Friends page is the door. |
| The adopted example and before-and-after pairs | §626 | **§630** (owner) | The comparison (§629) showed they did not help. |
| What's next starts the lead tile itself | §70, §178 | §686 (owner) | "It keeps playing indefinitely." |
| Two popups after an episode | §178 | §886 (owner) | One Go Deeper sheet. |
| "Follow X?" after a search | §747 (limited to two visits) | §886 (owner) | No "Follow X?" anywhere. |
| View more on rails | §95, §165 | §803 (owner) | Eight on every rail. |
| A standard episode of 2 min, then 1 min | §104, §305 | §332, §882 | 1.5 min; browse under a 2:15 cap. |

---

## 4. Open items

As of 2026-12-13. Items from the earlier version that later sections closed
are dropped; their sections are in the tables above.

**Unverified**

- **The production voice has been heard only by the owner, piecemeal**
  (pronunciations on `/admin`, §678-§679; the pinned preview, §861; the
  "feeling" settings, §812, §854). The structured listening test in
  `RUNPOD_PRODUCTION.md` / `verify_voice.py --fingerprint` has no section
  recording it `[op-voice]`, `[ios-order]`.
- **Writing quality is unverified in the build container**: no Anthropic key
  here; paid runs go through `writing.yml` on the owner's yes (§688)
  `[no-api-key]`. Story shapes (§523-§534) and structured browse scripts
  (§882) are the newest unheard changes.
- Providers whose live answers were not read from the build container when
  built: BALLDONTLIE and Tiingo cards (§720, §731), Polymarket on a game
  (§747).
- The hybrid voice (pod plus endpoint, §784) and the fast T3 loop (§446) are
  built and off, unmeasured.

**Waiting on the owner (decisions)**

- Tagging sports games with their league in code (§157).
- Which of the two `reference_3` recordings is canonical (§176).
- Whether to warm whole scripts more widely `[dec-prefetch]`.
- Where to deploy for bandwidth, local versus hosted voices `[dec-deploy]`, `[dec-voices]`.
- An iPad build (§637).
- Switching on the agents left observe-only (the production switches, §461;
  `docs/PHASE4_PROMPT.md`).

**Waiting on capacity or dashboard settings**

- A 16 GB pod for the hybrid voice: none had capacity on 2026-12-05 (§784).
- `THUMBNAILS=1` for background painting (`config.py` default `0`, §164).
- RunPod: delete the v1 and GraphQL pod-lookup paths in January 2027 (§179).
- Production deploys by hand (§762) `[staging-flow]`.

**Built for the iOS app**

- The iOS app is a native client of this API `[ios-native-client]`, in
  TestFlight (build 23 by §873); each build is an audit of Main since the
  last (§564-§873).
