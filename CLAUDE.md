# FAM - working context

## How this file works

The **core**: every rule in a line or two.
Reasoning and history live in `docs/claude/*.md` (§168);
superseded wording has a `> **Current:**` note. Lines end in an ID;
`grep -n 'rule:ID' docs/claude/*.md` finds the full text.

- **Read the full text before changing anything a rule covers**, or reversing
  or narrowing one. A summary is not permission to re-derive a rule.
- **Adding or changing a rule:** reasoning in a `docs/claude/` file under a
  new `<!-- rule:ID -->` marker, one line here citing `[ID]`.
  `tests/test_claude_md.py` checks IDs and budget.
- **History:** `PROBLEMS_INDEX.md` lists each PROBLEMS.md section and line
  (`tools/problems_index.py`). Read by offset.
- "CLAUDE.md" cited elsewhere means this core plus `docs/claude/`.

| Topic file | Holds |
|---|---|
| `docs/claude/product.md` | surfaces, spec, episodes, the writing problem |
| `docs/claude/open-problems.md` | numbered open problems |
| `docs/claude/constraints.md` | settled constraints, with history |
| `docs/claude/next-phase.md` | the iOS app, open decisions |
| `docs/claude/workflow.md` | shipping, sessions, environment traps |

## Where this is going (`product.md`)

- **FAM is social information, not social media** (§199, above all else):
  keeping up takes work, so people miss the conversation; FAM turns what they
  care about into audio stories so they can be part of it. [social-information]
- Three surfaces over generated audio: **searchFAM** (ask; voice search via
  mic, §151; "hey FAM"/"what's up FAM" wake word, opt-in, §158;
  stopping speech shows a five-second **Search now** with an X, never a silent
  search, §159; the heard words are editable in place and Search now
  sends the corrected words, §165), **myFAM** (your four playlists, then Made for you and Trending), **DailyFAM** (named mixes of
  followed subjects `f:nfl` / `f:nfl~Eagles`, never audio; a 05:00 ET
  edition writes active mixes with EI; public mixes searchable, (+)
  copies one; the server owns the date and length a tap sends). **Explore is
  gone**. myFAM and DailyFAM are personalised. [three-surfaces]
- **Decouple script generation from synthesis in time**: pre-generate scripts
  and briefs for likely taps. Cached episodes keep audio; idle
  always-on workers voice written-ahead scripts, listener first. [decouple-script-audio]
- Matching happens at write time too: `CACHE_VECTOR` embeds once at store,
  **on by default** (§107; `=0` restores the old cache); an edition's
  prompt matches only itself (§690). [match-at-write-time]
- **Latency is answered by starting earlier, never by filling the gap**; nor
  does motion fill one. [latency-start-earlier] [motion]
- **Trending searches**: under the search bubbles, the five questions most
  searched in the last 2h whose episodes are current; cache only. [trending-searches]
- **Search is Google's shape**: mic and attach inside the bar's right (go
  takes the mic's slot while typing, §643);
  Length (1-5 min, §219) and Voice bubbles never print the choice; back to 1.5 on
  every return to the app; **Private** is a lock. [search-bar]
- **Private search**: a lock+word; on till off (bubble=Settings)
  search, Go Deeper; no play, history, author; 1st tap explains. [private-search]
- Searches (Go Deeper too) corrected at send, titles never misspell, EI
  fixes typos [autocorrect-at-send]
- The from-knowledge cover half on search is deleted; search's wait is
  in front of the first word and honest - five loading steps from the
  server's marks, each ≥2s (first ≥0.5s, §263), audio held to the fifth; a replay skips them. [search-no-cover]
- DailyFAM's picture develops or gathers friends, never an empty frame (§886); mixes glide; audio never held [browse-loaders]
- **The spec: type a question, and within about a second audio starts giving
  the answer.** Seconds before the first word are wrong. [one-sentence-spec]
- **Amended for search only**, at the owner's direction: EI
  runs before search; nothing is written before retrieval finishes; the writer
  reasons first (`EFFORT=low`). myFAM and DailyFAM pay none of it -
  their briefs/scripts are built before the tap. `EPISODE_INTELLIGENCE=0`
  restores old latency. No preamble to disguise a wait; no text before its
  material. [spec-amended-for-search]
- Slow is a scheduling choice. [slow-is-scheduling]
- Typing-pause prefetch is gone; never re-add. [no-typing-prefetch]
- **A rail tile is a title and a direction, written on tap** (§706;
  `RAILS_EDITION=1`: whole); draws warm briefs [myfam-warms-briefs] [rails-edition]
- **9.30 interface packet**: today's top three kept episodes play on the
  website, not sign-up (§735); search's bookshelf (§255) opens the A-Z of
  others' cached episodes; Messages is a tab where Explore was; the player's
  (+) adds the episode's topic to a mix. [interface-181]
- **Two doors** §735,919,922,959; tour once [two-doors] [tour]
- Game card opens matchup page §865; price card, stock page §892 [matchup-page]

- **The player is Spotify's layout**: back « §690, picture (4:3, §192;
  between GO DEEPER and title; `pick_for_player` borrows (tiles §214),
  by category §247, named team first §282, never hashed, extras by
  searches §778, never twice on a screen §742; mini player cropped §193),
  sources by it, GO DEEPER pill atop, share/vibe/save right, CC pill,
  captions on it, off per episode, ⋯ menu; no "exclude from taste";
  searcher if `searches_public`. [player-layout] [logos]
- **Search DailyFAM opens on an A-Z catalogue** of others' cached episodes,
  lettered (`/api/myfam/catalog`); typing shows the closest; rows
  say the day made, a date past six days. [dailyfam-catalogue]
- **myFAM is Playlists | Explore** (§1000): scores on top; one dropdown
  of lists; cache. [your-categories] [explore-live-rails]
- **A queue**: Add to / Go to Queue, player's and tile's ⋯; client state;
  before the grid; a mix survives Go Deeper; drag, swipes §954. [queue]

- **exploreFAM is out of the app**: no reel, pill or swipe; a
  category plays in the player; `/api/explore`, comments kept for old
  clients; no dislike anywhere. [explore-reel]
- **VIBE! is a story editor**: a clamped layout, never an image;
  Your story only; holding pauses; your story rings your face; (+)
  posts a note, no episode; a vibe is deleted whole (story ⋯, My
  Vibe X); a friend's grid tap: posts. [vibe-caption] [vibe-posts]
- **A friend's vibe** has a reply / heart / share-to-your-story row; a
  reply or like is a message carrying the episode. [story-reply] Your story
  lists its viewers, bottom left. [story-views]
- **Group chats**: one row per message to a `g:` thread; graph only. [group-chats]

- **Names swapped for the listener**: rails *show* "DailyFAM", mixes
  *show* "myFAM", a mix *shows* "playlist" (§725); code, ids and docs keep the
  old names; tabs dailyFAM/myFAM/yourFAM. [names-swapped]

## What an episode is (`product.md`)

- **Satisfied first, curious second**: meet the want that brought them, fully. [satisfy-first]
- **Never withhold** - close the question they came with, then stop. [never-withhold]
- **It is a story**: narrative as structure (because/therefore/but), never
  storytelling as decoration ("picture this", atmosphere). [story-not-decoration]
- **Speak from inside** (no orienting, no justifying) and **land it and stop**
  (last line most concrete; no summary, recap or "to sum up"). [speak-from-inside]
- **Endings do not tease**: no dangling hook, no rhetorical question,
  no forecasting; say anything unresolved inside the piece. [endings-do-not-tease]
- Every sentence carries information; atmosphere alone is cut. [every-sentence-informs]
- **Titled by what it turned out to be about**: C3P0's title while he works
  else the writer's stripped `<<TITLE:>>`; no extra call, never a result;
  derived title first, then swapped; `titleOverridden` never replaced; own column;
  a written live-story tile takes the episode's title, summary, category. [title-from-content]
- `<<NEXT:>>` is the way down (a headline), `<<THREADS:>>` more, filled
  after the store if missing (§807), never hinted at or circling back; a
  follow-up reads its parent's script, drops its articles (3+ new) and
  retold lines. Every Go Deeper: that line or none, a box, 1-5 min;
  opening never stops the episode, one ending under it starts none. [next-is-prediction]
- After an episode: **the Go Deeper sheet**, one sheet, not two (§886); its
  suggestion drawn as the old grid's lead tile, yellow pill; **nothing
  starts itself** (§686); stays till left (§694). [post-episode-grid]
- **One episode, one category**: Nando's stored node, else the
  writer's `<<CATEGORY:>>`, via `app._episode_category` for tile, picture,
  ranking and tags; events name the heard episode; a written story ranks
  under it; the writer sees its branch; writes are audited. [one-category]
- **Category gaps**: nearest node by meaning (`category_near`); a town's
  gets the local branch; scenes paint geography. [category-gaps] Fixes
  §585 [tree-review]; §779 [category-gate]
- **Nothing grows the tree alone** (§826): one resolver, candidates,
  agent screens, owner sees only what is addable (§829); no new
  pictures. [tree-candidates] [tree-reviewed] [candidate-queue]
- Lede says what happened, nut graf, body, close; one check §930 [no-inverted-pyramid] [one-contract]

## The writing problem (`product.md`)

- **The scripts are not good enough; the writing is the product.** The ending
  rewrite and the §108 opening changes are unheard - listen for them first. [writing-is-the-problem]
- `python write.py "<query>" --minutes 3`: the writing loop. [write-py-loop]
- Quality came from inputs, not the prompt: EI decides the query, the
  packet dates and grades sources, `DEPTH_BANDS` says what minutes are for. [inputs-not-prompt]
- **Two packets**: archive recall in the search results,
  sports and markets too; old figures only when dated. [two-packets]
- The third cause: two texts under two conditions; everything trading
  the opening for latency is gone. [third-cause-opening]
- `write.py` prints the brief above the script - diagnose brief vs script
  separately; `--no-ei` compares; `tools/ei_eval.py` is the milestone. [brief-above-script]
- **`examples/` is the strongest lever**: add an example over a rule. [examples-lever]
- **Quality per tree node**: code, listening, a grader trusted once
  it matches the owner. [episode-quality]

## Open problems (`open-problems.md`)

- **Voice**: Mistral reads to all (§1010), no spare (§1015), or a
  placeholder **tone** plays and all say so. The owner hears it (§635, §678); a recorded
  listening test is still owed (`verify_voice.py`). Hard names are
  respelled: EI's brief, the writer's `<<SAY:>>` lines,
  Wikipedia (§289, over both) and seeded famous names (Iran, §663) feed a lexicon (rules: `pronunciation` skill); an
  admin fix is never overridden; only the voice's text changes;
  captions, cache, titles keep spelling. Chunks are seeded from
  voice + words; workers are refused on `VOICE_REFERENCE_FINGERPRINT`;
  `verify_voice.py --fingerprint` measures drift. [op-voice]
  Feeling 0.7/0.35 §854; sung tails §856, §879. [voice-expression]
  Text: words only §925. [voice-text-is-words]
- **Voice bank**: searchFAM alone picks (length too), never the player (§693); others
  draw; search plays its kept voice unless picked; audio keyed on voice; no original §703. [op-voice-bank]
- The cold open is deleted; the wait is shown honestly. [op-cold-open-gone]
- **myFAM**: a tile is a title and an angle, scripted on tap; rails drawn:
  Made for you, Trending; the rest for old clients (§998). Every choosing
  rail: taste -> `ready_first` (a sort, never a filter) -> no repeats
  (`topics.is_repeat`); a heard live story is never re-offered as itself (a
  "what's new" follow-up after 6h). Trending is a twice-daily GNews edition
  (05:00/17:00 ET), ten stories written ahead, no fallback, never the live pool;
  it is ranked by `topics.rank_world` on popularity and country only - no
  taste, fatigue, engagement or learned order. Its cards carry no place.
  Crowd rails hold cached episodes only; friends rail reads the follow
  graph and is empty rather than strangers, and ends in "Find new friends". `DOMAIN_WEIGHT`/`DOMAIN_SHELF_LIFE`,
  `first_seen` is the clock, variety caps are caps not quotas. [op-myfam]
- **Taste model**: share, vibe and save are signals;
  `ENGAGEMENT_WEIGHT` is global per tile, bounded, never on `rank_most_played`
  or `rank_missed`; location (one box) joins `familiar_words` and `LOCAL_BOOST`, country
  never ranks; `categories.py` grows the vocabulary (multi-wording and
  subsumption filters against n-gram explosion); `category_seed.py` is a floor
  never a ceiling; `topics.topic_tags` and `_is_specific` are shared by
  `tag_weight` and broad-match; `diversify` keeps declared tags; tests assert
  bounds at realistic size. [op-taste-vocab]
- **Empty deployment**: `taste_source` is `startup` ("Start here") until one
  play; only Made for you is topped up to its floor; the most-played row holds plays only
  and `tools/seed_demo.py` fills it for a demo. [op-empty-deployment]
- **Scoring**: subtag-aware `_affinity`, `RELEVANCE_FLOOR`; a live
  story reaches Made for you **only when it names something followed** - the
  floor tops up from evergreen tiles, **never the live pool**. Browse keys
  `BROWSE_MINUTES` [content-driven-length], Go Deeper 1-5; View more/
  Refresh deal 16; no wheel, language picker, interest cap;
  impressions only damp (`FATIGUE_WEIGHT`); `FILL_ORDER` skips `UNSHELVED`.
  One bank: personalise order, not inventory. [op-taste-scoring]
- **DailyFAM mixes**: topic ids, not audio; public, copies private;
  dormant 48h; a day: **top five**, 90 s; Trending in X:
  a per-listener pick §914.
  [op-dailyfam-mixes] [mix-dormancy] [mix-top-five] [trending-pick]
- **A mix is made by naming it**, filled on its page; plays
  best first; Edit topics: X. [mix-made-by-naming] Long typed topics are named short.
  [mix-topic-title] Joint: members edit topics only. [joint-mixes]
- **Push**: one "myFAM is ready" a day per person, at their time or a
  learnt one, after the edition, backs off; big stories to followers, all
  once admin-approved; team finals; written first; quiet 22-8. [mix-listen-time]
- Faces on DailyFAM only, Instagram's, yours first; vibes first; a
  swipe goes to the next friend's, the picture to the profile; Friends | Following tabs,
  "Invite new users +"; no (+) in YourFAM's header. [friends-vibes-first]
- **Made for you**: subjects and familiar words vouch only in their own
  field; variety never gives way (≤2 per heading, capped top-up); no
  minor-league game from another continent unless followed; market moves on
  any money taste; ranks every held story. [mfy-field-variety]
- **Made for you ranks on chosen topics alone** (§705): no listening,
  place, crowd, learned order; none: Start here; a past open's
  unplayed drop §894. [mfy-chosen-only]
- **The watcher** (`watch.py`, §706, §1022): followed subjects' headlines from
  GDELT, GNews, web search; a remembered name proves nothing;
  tiles name only teams headlines do; events
  lead Made for you, play in mixes; quiet says so. [watcher]
- **Made for you stays in chosen topics** (§713): the subject one step up
  (`chosen_kin`), ≤2, last; no other sport §886, level §895; no
  "Because you follow"; no new rails, ever (§734); no "Follow X?" anywhere. [mfy-topics]
- **Taste is a subject tree**: the most specific subject takes the
  whole signal, each heading above `ANCESTOR_SHARE` per level; major-league
  teams seeded under their leagues, never one named an everyday
  phrase (`LEFT_TO_GROW`); shared nicknames name none §1024. [taste-tree]
  One team list: evidence decides once, not fame. [team-registry]
- **Chosen interests never fade**: `INTEREST_WEIGHT` 2.0, never
  decayed or skip-lowered. [interests-constant]
- **Anything chosen leads** §695; follow §696. [chosen-subjects] [follow-topics]
- **"Not interested" only in a tile's ⋯** (§499):
  `not_interested` (-1.5) keeps that tile off every rail, Trending and the
  post-episode grid; no card button; `hide` stays retired. [no-not-interested]
- **Your playlists** lead DailyFAM under the faces (§998): four, most played
  in 30 days, then newest made; a tile opens, never plays. [home-playlists]
- **Pick up is off DailyFAM** (§998): under 85% heard carries on from
  yourFAM's Recently listened, Explore's too; old apps keep it. [pick-up-rail]
- Unreturned follow = friend request (§747); friend = mutual, derived,
  the only door; cards show friends' faces. [op-follow-graph] [friends-listened]
- **Find your friends** is the Friends page, never a sign-up step (§704):
  search, tabs, people, then Suggested for you as rows - there only;
  contacts matched, never kept (a newcomer's match leaves one "just
  joined" notice, §669); follows record `via`. [find-friends]
- A friend's profile is its own screen (`screen-person`); `/api/person` returns
  only what they published: place, friend count, friends to friends (a handle resolves for anyone, a bare id only within
  the asker's follows; the response carries no id); new followers announced once (`social.announced`),
  badge cleared by the Friends tab; **85% through counts as finished**. [op-friend-profile]
- **Private mode** tops Settings: plays and searches shown to nobody,
  over `searches_public`; vibes reach followers. A profile's vibes and
  interests: friends only (`locked`, §747). [private-mode]
- Social updates itself: message cursor is a **row id, never a timestamp**,
  and belongs to the client; `bootstrap` announces nothing; send draws
  optimistically. VIBE! = `echo` in code (`/api/vibe` and `/api/echo` are one
  handler; keep `data-echo`/`echoed`); **not on the mini bar**. Shares cost a row,
  not an episode. [op-social-live]
- **YourFAM** (profile) reads only real data; Settings gathers everything
  changeable; identity step after sign-up only; `identityMode`/`introMode` decide
  X, button label and return target; a settings row is an editor, never the
  first run again; interests are **one sideways-scrolling line** under Edit
  profile / Saved for Later on yours and a friend's page, labels that open nothing - Edit profile
  holds the five, ranked by `taste`; showing ≠ liking; yours has
  Listening/Rankings tabs (§727);
  `/api/person` shows pinned or declared-minus-hidden, never history. [op-profile-hub]
- Attachments: extracted at attach time, never on the generation path; failures
  are actionable sentences; an attached episode is **never cached**. [op-attachments]
- Identity: server-minted session; account = credentials on that id, never
  the device - a signed-in browser's sign-up gets a fresh id; listening
  works with no account; email/phone/Google/Apple; **reset** emails a code
  to the account's address (`mail.py`, `/reset`). [op-identity]

## Settled constraints - discuss before undoing (`constraints.md`)

Audio and the opening
- **A first play streams as voiced** (PCM, or Opus if decoded); **a
  replay may be a signed R2 link**. Kept audio is Opus 24 kbps in R2,
  `scripts.db` its name only; readable only while its script
  is, production voice, whole episodes; a week for all, then saved, shared or
  vibed moves to `kept/` (IA), the rest is deleted. `OfflineShelf` keeps
  finished episodes on the device, `sw.js` the shell. [no-audio-files]
- **Duration is a ceiling**, never padded; browse 2:15 cap in code; search keeps its time; close kept §929; pauses, 1.5s tail §931 [duration-ceiling] [structured-scripts] [selected-length-holds] [close-is-kept] [section-gap]
- **Ending early fails** §903: a lost close errs, short is never kept, a
  score is cut not its sentence, broken streams abort, a tap continues [cutoff-guards]
- **Two transport gestures, both stay**: draggable bar (clamped to what is
  written) and ±15s. One transport: `setPlayState` alone moves audio and redraws
  all four players. Leaving the player never stops it; the mini bar's X does. [transport]
- **Nothing speaks before its material has arrived, and no setting buys that
  back**: the writer holds brief and evidence before its first token; no tools
  on the speaking call; EI on every episode. Only work *before* the tap may be
  spent on latency. [nothing-before-material]
- **No filler, ever, and no setting for it.** [no-filler]
- **Slurs are the only words removed**, and lines Mistral refuses §1020 ("a slur", `content_filter.py`; names and messages too);
  swearing stays and puts an E before the title. Whole words only;
  `DELIBERATELY_ABSENT` says why a word is not listed. [slurs-only]
- **Situate, never orient**, in the first two sentences: who, what, when. [situate]
- **The opening is decided last**: the writer decides the whole piece before
  opening; first two sentences must answer what was typed. Where something
  stands in the world is the episode; where it stands in our notes never is.
  `OpeningGuard` stays and logs every drop. [opening-last]

Research and truth
- **Every episode is researched** (`SEARCH_MODE=always`). Empty search is a
  ladder - Perplexity, Parallel (also the second look), GDELT - defined once in
  `research.ladder()`; **no model web search**; no rung raises;
  every fallback recorded; sim-league pages and (on sports) unknown outlets
  are screened out; nothing is refused for want of evidence;
  EI writes `Brief.broader`. [always-researched]
- **EI decides what to search for, before the search**; the brief never asserts
  a fact; **a layer that adds quality must not subtract availability** - every
  failure falls back to the raw query and says so (`Brief.degraded`). [ei-before-search]
- **Recency filters; credibility sorts.** The packet carries date and grade,
  **never the hostname**; relative dates are computed in code; one retry on a
  thin packet, gap named to the writer. [recency-credibility]
- **Started is not finished**: EI may only say a request is `outcome_dependent`;
  status comes from dated evidence; three states incl. `in_progress`; previews
  are evidence of no outcome; take the smaller true reading on contradiction. [started-not-finished]
- **A missed search establishes nothing about the world**: volatile things are
  never supplied from memory; settled things may be or are omitted; the gap is
  unannounced; never
  "doesn't exist". [missed-not-absent]
- **Live facts** (`live_facts.py`): **never confidently invent a current fact
  without authoritative, fresh evidence; never infer one from absence.** Closed
  status vocabulary, set by evidence; resolution from the provider's catalogue,
  never a model; seven lookup outcomes; stale data withheld in code; schedule
  records; no score without a provider. [live-facts] Player
  reports by the scoreboard; unlisted≠fit. [player-facts] Injuries last, stars only [sports-injuries-last]
  Code routes teams/leagues/listings; only asks. [live-route]
- **A score or market figure is checked before it is spoken**. [score-guard]
- **Sports BALLDONTLIE's, markets Tiingo's** [sports-balldontlie]
  Tiingo: ends "Market data powered by Tiingo.", 1st source. [tiingo-credit]
- **Ask outside services only when there is something to see**: sports
  sweep only `balldontlie_scores.SWEPT`, every 15 min while one of their
  games is on, whoever is looking, else a card read a day; others
  on demand; Tiingo 2h, charts 15 min §911; a refused endpoint waits a day. [sweep-on-demand]
- **The listener's clock, never the server's**, no UTC shown (§1027): `listener_clock` from
  the device's `X-FAM-TZ` (Settings can pin one), never a location; prefetch
  and editions use the edition's zone; the zone is not in `key_for`. [listener-clock]
- **Local news**: a town's question goes town outlets (RSS, collected
  ahead) -> county -> the search backend on known outlets, never GDELT; only what names the
  place is evidence; an empty town opens with `local_news.gap_line`, composed
  in code, then weather, then county news. [local-news-ladder]
- **Weather**: NWS first, Open-Meteo second; fetched on demand, then
  swept at 05:00/17:00 in each asked place's own time; US warnings asked live;
  worded as a forecast, never an outcome; never prefetched. [weather]
- **GDELT is read from its 15-minute export files, never its search API**
 : one job downloads them; readers use the copy;
  nothing a listener does reaches GDELT; polls on GDELT's clock, a named
  file waited for, a failing one written off. [gdelt-exports]
- **A forecast beside every outcome-dependent question**:
  `live_facts.forecast` asks Polymarket by subject; `plan.forecast`, never
  `plan.live`, never evidence. [forecast-beside]
- Every research path records who it read. [provenance-all-paths]
- **Live captions** publish each sentence as it is voiced (`live_captions.py`),
  keyed on the cache key, say `done`, never generate; sentence timing is measured
  (`starts`). [live-captions]
- Only a button on the player generates an episode. [player-no-autogen]

Caching and prefetch
- **Kept a week** (`CACHE_LIFE_SECONDS`, from `sourced_at`); **current** per
  `ttl_for`; replay surfaces play anything kept, writers ask `get(key)`. [cache-week]
- **A heard episode is kept**: history stores `episode_id` (key +
  sourced, `X-FAM-Episode`), replays with `?episode=`, never writing; a
  re-write archives the old row and audio; history pins two weeks; volatile
  window 2h. [heard-is-kept] Sent/saved/vibed: kept while the row is. [sent-is-kept]
- **TTL comes from what the script was built on, not the question's words**
  - live status -> `outcome_dependent` -> window -> keyword floor; `in_progress`
  and a sports `recap`/`update` not `final` never current
  (editions' live game 30m; game cards: §859). No keyword fix. Prefetch
  never calls `live_lookup` nor warms outcome-dependent scripts but editions. [ttl-from-evidence]
- **Duration buys depth, not words** (`DEPTH_BANDS`; evidence grows with minutes); shapes, never boxes; a beat
  with nothing behind it is dropped - a test pins that wording. [depth-not-words]
- **Prefetch writes the same cache under the same key**: `pipeline.key_for` /
  `bucket_for` are the only key; a new field that changes an episode goes there
  and nowhere else. Two levels (`brief` default, `script` opt-in); never compete
  with a live listener, never exceed episode/brief/dollar ceilings, never warm
  anything personal, report `None` not `0`. [prefetch-same-key]
- A prefetch candidate carries a reason; sources never call a model or
  network. [candidate-reason]
- **Brief: Haiku 5.5, medium**, untimed; **writer: Haiku, low; medium ahead**;
  composer `MODEL`, the rest Haiku; priced per model. [small-calls-haiku]
- **Writer savings change no word and cost no episode**: its
  instructions are one cacheable block (`PROMPT_CACHE`); every writer
  written ahead is batched (editions, write-ahead, prefetch), read by the same
  `_ScriptReader`, and whatever a batch does not answer in time is written
  live from what was already prepared. Nothing a listener waits on is batched. [writer-savings]

Browse surfaces
- **The evergreen bank is for a listener with no account**: `browse_inventory`
  gives a guest live + bank and an account live + the startup set - a swap,
  never a subtraction. Every rail shows eight, no View more (§803); only Made for you
  is topped up (`RAIL_MINIMUM`) - most-played, missed, Trending and friends
  never invent a tile. Trending is the GNews edition ranked by
  `rank_world` (outlet count and place: `trending_score`, `WORLD_LOCAL_SLOTS`);
  the live pool's sports sweep on demand while a followed game is on, markets and news every 2h; a
  guest's page is the bank and a guest tap plays only kept audio (403 -> sign-up,
  before the GPU); picker and Explore New keep the whole bank; the gate governs
  what is *offered*, not what is *reported*; `_has_account` defaults False. [bank-for-guests]
- **A browse tile is a title and an angle**; one model call per refresh window
  for everyone; a signal is never a result (except a game's `live_line`, drawn
  beside the title); nothing on the page-load path awaits; **an eviction that
  forgets is a creation** - keep lifecycle clocks outside membership. [tile-title-angle]
- A tile is its headline, no description (§1027); `STARTUP_TOPICS` is one time-anchored question per facet
  under **Start here**, written ahead at every Trending slot so a card names
  its subject (`STARTUP_WRITE_AHEAD`, §174); `cold` is derived; startup plays never feed
  `popular_facets`; tiles claim no results or digits. [card-hook-startup]
- **What you missed last week**: off the page §998. [missed-rail]
- **Explore's ten** (§999): most heard, 7 days; the rest
  unnumbered. [ranked-lists]
- **Heard, not tapped**: crowd rows and faces count 30s/30% (server
  clock) or a finish; people first. [heard-not-tapped]
- Trending is chosen first, from its own edition, so it never
  competes with Made for you for tiles. [trending-floor]
- **Two crowd rows, not blended**: `most_played` is FAM's plays; Trending is the
  world. Trending feeds the bank, live facts the evidence; one fetch serves
  everyone; `why_now` is never evidence; ids hash the subject; an empty row is
  a fact about the deployment, never "nothing is trending". [two-crowd-rows]
- A composed story names its **category** (resolved against the tree in code;
  it decides picture and facet word, and corrects a news story's tags) and its query names the cluster's
  **anchors** (`pin_query`, names never headlines). [trending-category-pin]

Accounts, tiers, sharing
- **An account gates what is kept, never what is heard**; a guest's events are
  never logged (`app._remembers`); the app opens on sign-up; "Continue as
  guest" withdrawn until public; the Profile tab is a door for guests; every gate uses
  `gateActions()` - one sign-up screen. [account-gates-kept]
- **Waitlist** (`WAITLIST.md`): `WAITLIST=1` closes the app to all but
  `active` accounts, server-enforced; new accounts start `waitlisted`;
  one account, granting flips `status`; join: email, phone optional (§791), Terms/profile once in; let-in link signs in; place counted in FAM; Viral Loops via
  the outbox, never loses a signup; waitlisted hidden from discovery except
  friends and the status page search; a shared episode (or playlist's) plays for anyone; the landing
  page plays three sign-up samples as replays, own pictures; a `/waitlist` join is
  always waitlisted (admins preview); joins in-app (§743);
  `/` is the website for all, no redirect, `/app` the web app. [waitlist-gate]
- **Tiers built, off** (`ENFORCE_QUOTAS=0`); admins `unlimited` [tiers-off];
  every account's free month from launch [free-month];
- **Paid by Stripe on the web, Apple IAP on iPhone** (`billing.py`, `apple_iap.py`):
  Student (.edu-verified), Single, FAM plan (4) all `plus`, unlimited; free: 1 search/Go Deeper
  a week, tiles free, half a mix, no own mixes; signed events set plans [web-billing]
  let in: mail+text a one-tap sign-in link, no claim §950 [waitlist-notice]
- An admin-made **ambassador code**: tag, free unlimited, off the waitlist; revocable [ambassadors]
- Table demo `/admin/demo` §847 [table-demo]
- A refusal names what the listener was doing (`service_label`), composed
  server-side, in the body as well as `X-FAM-Quota`, in the reader's clock. [refusal-wording]
- A tier is what you may spend, never what you may reach: every tier has every
  feature (`entitlements.FEATURES`; moving one is a line plus its test); episodes
  and Explore replays counted separately; a cache hit still counts as an episode. [tier-spend]
- **Save for later is a pointer and a toggle**; download is gone; folders are
  the listener's own, never made for them. [save-pointer]
- **A shared link lands on one episode** (`/s/<id>`): other controls are
  `data-door`s; the key equals the sharer's; head rendered server-side; opens
  counted by the page; its join note always goes to `/waitlist` -
  other doors need `APP_STORE_URL`; no `user_id`; host from the request;
  picture own or cover, Facebook wide, post photo, clip. [share-link] [link-picture] [post-photo] [post-clip]
- **Invite by name**: `/i/<token>`, names on a card; moves on once.
  [sealed-invite]
- **Playlist link** (`/m/`), admin-shared: live if member, else plays. [playlist-link]
- FAM never posts; link per group. [no-social-posting] [community-outreach] [post-kit]
- **Ad agent** (`/admin/ads`): an hour, a token ceiling; a person's exclusions before any score. [ad-agent]
- **App review**: Report everywhere, block both ways (`moderation.py`, `/admin`);
  a listener's words reach Anthropic only after a yes (`consent.py`); photos checked; Terms ticked at sign-up. [app-review-safety]
- **Authorship is provenance, never identity**: `PodcastPipeline.author`, never
  on `EpisodePlan` or in `key_for`; first writer keeps it; prefetch writes none. [authorship-provenance]
- **Type: Bricolage Grotesque (headings), Geist (body), Geist Mono (labels)**
 ; daily/my/your one rule, centred, web light, app dark. [typefaces]
- **Larger phone text never breaks a screen**: heights are floors,
  headings never squeezed in a row. [large-text]
- **A speed change must not change the voice** (WSOLA; bypassed at 1x; default 1x). [speed-pitch]
- **A dead control is worse than none**; never fabricate people. [no-dead-controls]
- **The intro screen is off the navigation stack**; screens opened over it
  return by name. [intro-not-on-stack]
- **A listener id is never accepted from the client** - take it from
  `_listener(request)` (cookie or `Authorization: Bearer`), never a parameter;
  `?user=` is ignored; a browser never requests or reads the bearer token. [listener-id-server]
- A limit counts episodes, not requests; no spend, no pacing. [limit-episodes]

Operations and honesty
- **A wipe enumerates what is derived** from what it empties: register it in
  `demo_data._forget_what_the_log_taught` (drop cached handles like
  `topics.category_tree`, not just rows); it re-applies the seed; accounts,
  credentials and metering are never wiped. [wipe-derived]
- **Failures must be visible** (/admin); announcing is not enough if the
  thing keeps a record; a feedback report names its APIs, never keys. [failures-visible]
- Keith emails only what lasts. [keith-email]
- Cost: warned on a rise, never capped; a new Claude call needs its row. [cost-guards]
- `/api/health` reports `build` and `search_mode_source`; anything settable in
  two places belongs there. [server-says-build]
- **Verify, do not inspect** - readiness checks do the real action. [verify-not-inspect]
- **The voice address is discovered** (`voice_control.ladder()`): verified by a
  real call, failing over is not falling back, every switch recorded, worker
  registers itself (host and port), direct TCP preferred behind
  `VOICE_ALLOW_PLAIN_HTTP`, contract version reported never refused, only a
  watchdog starts/stops pods (§965), `available()` asks the ladder, refusals
  are logged; never substitute a port the pod does not expose; a sample-rate
  mismatch is refused; registration exists only with `VOICE_REGISTRY_TOKEN`. [voice-address-discovered]
- **A server says whether a redeploy erases its listeners** (`storage` in health,
  measured by `st_dev`; `_announce_storage` at boot); the data-path guard is
  derived - **a guard whose subject is enumerated by hand is decorative**. Open
  every new store via `data_path("VAR", ...)` and `db.connect` (Postgres when
  `DATABASE_URL` is set). [storage-durability]
- **Staging spends nothing and cannot be configured to** (`spend_guard.py`):
  paid keys removed, GDELT/Polymarket off, `FAM_SECRETS` unread, nothing
  leaves the machine but its own private database; replay only. [zero-spend-staging]
- **Every installed client keeps working**: `X-FAM-Client`, `releases/registry.json`
  (supported/deprecated/retired -> 426), a contract per release replayed in
  CI; fix a break by keeping the old field, never by editing the contract;
  web releases kept at `/v/<version>/`. [old-clients]
- Per-machine state lives in `~/.fam/`; no key in source. [fam-home-dir]
- Metering: cost at spend time per listener, never blended. [metering]
- A credential is never typed by a human (precedence env > `FAM_SECRETS` >
  .env > ~/.fam/env). [credentials-fetched]
- **Agents call models only via `agents/models.py`**: pinned
  `vendor:model-id`, not `MODEL`; listener words to consented vendors only;
  owner-signed rules; off by default. [agent-model-layer]

## iOS and the next phase (`next-phase.md`)

- The iOS app is a **native client of this API**. [ios-native-client]
- Every feature is an API before a screen. [api-before-screen]
- Nothing new on the audio path may assume a browser; `fam-audio.js` is the spec. [audio-no-browser]
- `_listener` is satisfiable by a header (Keychain bearer token). [listener-header]
- First plays stream, replays may be R2 links; account deletion needed. [ios-pressures]
- Server built (`ACCOUNTS.md`). [ios-server-built]
- Order: hear the voice, GPU deploy, Swift lock-screen spike. [ios-order]
- Open decisions: where to deploy (bandwidth) [dec-deploy]; accounts - answered
  [dec-accounts]; local vs hosted voices [dec-voices]; warming scripts - answered,
  capped [dec-prefetch]; embeddings help the ranker, not the
  cache, and `learned_rank` may reorder what cleared the floor, never admit
  below it [dec-embedding].

## How to ship a change (`workflow.md`)

Every change ends the same way, without being asked [ship-loop]:

1. `./dev.sh check` - all of it.
2. Rebuild and **republish the preview to the same URL**:
  `https://claude.ai/code/artifact/c8bd86aa-e61e-4262-a1c8-b9c8d8d6645e`.
  It serves `preview/fam-live-artifact.html` (`python preview/build_live_preview.py`),
  published with `capabilities: {"db": {}, "downloads": true}` (`db` alone
  revokes `downloads`); from a new conversation read that URL, then publish to it.
3. Reply with a short summary and the preview URL.
4. What cannot be automated: give the exact command.

- Previews show layout and flow, never writing or latency. [preview-fixtures]
- **The algorithm documents itself**: `tools/algorithm_docs.py` writes the
  PDF, deck and `ALGORITHM.md` in `docs/algorithm/` from the code; tested;
  `dev.sh check` rebuilds them. Never hand-edit. [algorithm-docs]
- `./demo.sh` shows the product. [demo-sh]
- Feature branches->`staging` -> batched PR into
  `Main` (`fam`, deployed by hand §762); both from `render.yaml`, share nothing. [staging-flow]

## Picking up a session (`workflow.md`)

- Push to the session's branch; no PR unasked [branch-no-pr]
- Reading order: `workflow.md`. [reading-order]
- Setup: `pip install -r requirements.txt playwright`. [setup-deps]
- Run `./dev.sh check` first; it ends `all checks passed` twice, smoke
  count from `grep -c '^        check(' tools/smoke_preview.py`. [baseline-check-counts]
- Smoke runs: `tools/smoke_*.py`; a check added to `dev.sh` must be added to
  `.github/workflows/ci.yml` by hand. [landing-smoke]
- CI is Python 3.12, here 3.13: reproduce in 3.12. [ci-python]
- **Check CI on `Main` first** (`mcp__github__actions_list` on `ci.yml`). [ci-green-first]
- Fonts differ here and in CI [fonts-env]
- No Anthropic key here: paid runs go via `writing.yml`, on the owner's yes. [no-api-key]
- `tools/shots.py`, `stall_probe.py`, `compare_search.py` first. [shots-probes]
- Deleting CSS broke the app: `tools/check_css.py`, `shots.py`. [css-deletion]
- A top-level name declared twice in `static/index.html` silently wins (`tools/check_js.py`). [js-dup-names]
- **A setting is settled only where it is copied** - `.env.example` must agree
  with `config.py`; interface literals pinned to their variable. [settings-copied]
- `PROBLEMS.md` is the engineering log; add to it. [problems-log]
- Tests: no key or speech engine [tests-no-key]
- `diagnose_api.py`, `compare_models.py` [diag-tools]
