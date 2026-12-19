# Categories tree: what the code holds, and the migration plan

Status (2026-12-13, PROBLEMS.md through §888): **built.** The owner answered
section 4 (decision A: eight top-level categories, so the handoff's eleven are
folded back, `category_migration.py`). Stages 1 and 2 are built (§826, §829):
one resolver (`category_resolve.py`), candidates instead of minting
(`CATEGORIES_GROW=0`), the agent's screen (`category_screen.py`), the health
check (`category_health.py`), no first picture for a new node
(`THUMBNAILS_NEW_NODES=0`). Stage 3 is built as `category_migration.py`
behind /admin's "Move to the reviewed tree" (Preview, then Run with the word
`migrate`; §827) - not `tools/categories_migrate.py` as planned below - and
the owner's 336 added nodes as `category_additions.py` behind "Add new
categories" (or `tools/add_category_nodes.py`; §834). Whether each run has
been made on staging and production is the owner's and is not recorded in
this repository. The rest of this file is the plan as written on 2026-12-09,
when discovery was done and nothing had been written.

Inputs: the handoff bundle in this folder (validator: 23/23 pass against the
2026-12-08 export), and the owner's added request of 2026-12-09:

> the way we add and take away categories is not very strategic. There's a lot
> of redundancy, nobody checks the changes (an agent should do this), and
> there's not a lot of logic that goes into changes to the tree. When a new
> topic is proposed, the category that it is put into has to make more sense.
> It should also be checked that the category isn't already there but just
> worded a little differently or plural versus nonplural.

## 1. What discovery found (SPEC section 3)

### 1.1 Where the tree lives

- Table `categories` in `categories.db` (Postgres when `DATABASE_URL` is set),
  owned by `CategoryStore` (`categories.py:478`). Columns: `id, label,
  parent_id, depth, source, first_seen, last_seen, uses, listeners, degraded`.
- **The primary key is the name string** (`id` = `philadelphia eagles`), the
  same thing the bundle calls `key`. There are no numeric ids anywhere.
- The eight top-level categories are **not rows**. They are slugs
  (`topics.TAG_LABELS`, `topics.py:695`): sports, business, money, tech,
  science, health, culture, world. A first-level node's `parent_id` is the
  slug; `mint` refuses the slugs as nodes.
- The seed is Python, not a file: `category_seed.SEED` (681 rows) and
  `category_seed.ALIASES` (152). `apply_seed` re-mints it **at every boot**,
  skipping rows that exist.
- Owner edits live apart in `category_owner` (`added / placed / removed /
  merged`, with a target). A `merged` row already is a soft-delete with a
  `merged_into` pointer: the old phrase reads as an alias of its target and can
  never be minted again. A wipe keeps these rows.

### 1.2 What references a node, and by what

Every reference is the **name string**. Paths are computed, except in three
snapshot logs.

| Store | Column | Notes |
|---|---|---|
| Episodes | `scripts.category_node` | the filed node |
| Followed categories | `preferences.categories` | newline list of slugs/node ids; checked only at save |
| Listening events | `events.tags` | facets, subtags and node ids with ancestors; taste is recomputed from these |
| Pictures | `thumbnails.node_id`, `spend.node_id` | one painting per node |
| Audit / gate / owner / declined | `category_audit.*`, `category_gate`, `category_owner`, `category_declined` | node strings |
| Nando (agents) | `nando_labels.node/node_now/path`, `nando_owner`, `nando_tree`, `housekeeper.refiles.*` | `path` stored as text |
| History archive | `facts.node_id/also_nodes/node_path`, `intake.nodes`, `episode_sources.node`, `live_series.node_id` | `node_path` stored as a list |
| Embeddings | `category_near` | in memory only, rebuilt on reload |

DailyFAM mixes (`f:nfl~Eagles`) and social follows do **not** reference tree
nodes: mixes use the interest catalogue's ids, follows are people.

### 1.3 Where nodes get created

Every insert is one statement, `CategoryStore.mint` (`categories.py:857`).
What calls it:

| Export `source` | Real path | Trigger |
|---|---|---|
| `search` | `app._grow_categories` -> `categories.sweep` -> `promote` | worker sweep every 10 min: a phrase in 3+ listeners' searches, 2+ wordings |
| `search` (really stories) | same, via `always=` | **bug:** a live story's subject is stored as `search`; `SOURCE_STORY` is never used, so story nodes can be declined though the comments say they cannot |
| `writer` | `writer_subjects` -> `promote(written=)` | the writer's `<<CATEGORY:>>` words no node matched, on 2 questions (1 if two words) |
| `model` | `place` -> `apply_paths` | the placer's invented middle levels |
| `seed`, `owner` | `apply_seed`, `owner_add` | boot; /admin edits |

**Why placements don't fit.** The placer (`categories.place`,
`PLACER_SYSTEM` at `categories.py:2083`) is shown **only the eight slugs and
the new subjects**, never the existing tree, and is told to *invent* the
intermediate levels. That is where `automotive` beside `automotive industry`
and `earth sciences` beside `earth science` come from: it cannot see what
exists. Before the placer runs, a node's parent is a word-subset guess or a
facet vote.

**Why duplicates get in.** The only plural / word-order check
(`category_gate.duplicate_of`) runs **after** a node is minted, inside the
gate. `mint` and `promote` compare exact names only. There is no UK/US
spelling rule and no "ignorable suffix" rule anywhere.

**Why "nobody checks".** An agent reviewer exists (`category_gate.py`, §779)
but it only *holds a node's picture*. The node is already in the tree, has
episodes filed under it and ranks. Its verdicts wait on /admin for a tap and
the auditor may never act alone. So in practice new nodes are live and
unreviewed.

**Text-to-node resolvers: six, not one** - `CategoryStore.match`,
`stories.resolve_category`, `category_near.nearest`,
`category_vocabulary.match`, `agents.categorizer._place`, and
`topics.tags_for_text`.

### 1.4 Where the top level is hard-coded

The eight are not just tree roots. They are FAM's **whole tag vocabulary**:
taste, ranking, the onboarding picker, EI, mixes' icons, the writer's
vocabulary, Explore. `topics.TAG_LABELS` / `FACETS` is read by 28 server
modules (156 references). Hard-coded copies:

- Server: `topics.py` `TAG_WORDS`, `TAG_LABELS`, `TAG_SHORT`,
  `PICKER_DEFAULT_ORDER`, `FACET_SUBJECT`, `TAG_PARENT`, `FOLLOW_WORLDS`;
  `category_seed.SEED`; `mixes._ICON_FOR_TAG`; `category_review.PROMPT`.
- Web client (`static/index.html`): `.cat-f-*` tones, `CATEGORY_TONES`,
  `CAT_FACET_ICONS`, `PS_COLOURS`, `FOLLOW_HUES`, `WORLD_TABS`/`WORLD_ICONS`.
- iOS: `CategoryViews.swift`, `Door.swift`, `FollowParts.swift`,
  `ProfileStats.swift`.
- Stored per listener: `preferences.interests` / `hidden_interests` hold
  facet slugs; every logged event's `tags` carries them.
- Tests: about ten files pin the list.

### 1.5 Aliases

An alias mechanism exists: `category_seed.ALIASES` plus owner `merged` rows,
indexed by `CategoryStore.reload` so `match` lands on the target. The plan
uses it (SPEC 3.5) and moves it from Python into data.

### 1.6 What `listeners` means - it is not follows

The export's `listeners` is the stored `categories.listeners` column: **how
many people's searches contained the phrase when it was grown**. It is not a
follow count. Seed nodes always show 0 even when followed. The real follows
are `preferences.categories` rows. So the bundle's "316 follows -> 313" is a
count of searchers; acceptance check 5 cannot be checked as written. The
migration will instead count real `preferences.categories` entries before
and after and report them.

### 1.7 Stored or computed

`depth` and `parent_id` are stored (`depth` 1 for a first-level node, because
the slug reads as 0). `children`, `episodes_below` and path strings are
computed. Nothing needs recomputing except `depth` and the in-memory indexes,
which a reload rebuilds.

### 1.8 No fresh export here

This session cannot reach the live database. The validator's `--export` check
(has the tree grown since 2026-12-08?) needs a fresh CSV from /admin ->
Categories -> download. With the sweep still minting every 10 minutes, it
almost certainly has.

## 2. Where the code and the spec disagree

These need an answer; I have not chosen for you.

1. **Eleven top-level categories is far more than a tree change** (decision
   1). Because the eight are the taste vocabulary, eleven means migrating every
   listener's stored interests and every logged event's tags, the picker, mix
   icons, and **an iOS release** - while installed iOS clients must keep
   working (`old-clients`). The eight-category fallback leaves all of that
   alone.
2. **The eight-category fallback has a collision.** The bundle's new `World`
   category has key `world`, the same as the old root. "Make it a topic under
   `world`" would give `world > world`. The natural fix is to put World's 11
   children directly under `world` (beside News & Politics), and Entertainment,
   Lifestyle and Arts & Culture as topics under `culture`. Max depth becomes 4
   only under culture.
3. **The id donor buys nothing here.** Because the key *is* the name, a rename
   changes the primary key, so every reference in 1.2 is rewritten whether or
   not a donor row is reused. Not impractical - the donor still says which
   row's history (`first_seen`, picture) survives - but the re-pointing in
   SPEC 5.4 applies to all renamed nodes too, not only non-donors.
4. **"Follows" (1.6).** Follow migration will run on `preferences.categories`;
   the 316/313 numbers will not be reproduced.
5. **"A person approves every node" vs "an agent should check".** OPERATING
   RULES section 1 says only a person changes the tree; you asked for an agent
   to do the checking. The plan below has the agent do all the checking and
   write the proposal, and you tap approve. Whether the agent may approve some
   kinds alone is decision C below.
6. **This reverses settled rules**, which CLAUDE.md asks to discuss first:
   `category-gaps` (the writer's words grow the tree after one episode),
   `category-gate` (probation instead of blocking), and §599's sweep minting.
   They would be replaced by "nothing creates a node at runtime". The CSV round
   trip (`tree-review`, §585) and owner edits stay.

## 3. The plan

Three stages, each its own commit, each ending with `./dev.sh check` and the
preview republished. Stages 1 and 2 change code only and are safe to ship
before the data moves.

### Stage 1 - one resolver, and the checks (no data changes)

1. `category_resolve.py`: one `resolve(term, context)` running the six steps
   in OPERATING-RULES section 4. Steps 1-3 are code, from
   `data/normalization.json`: normalise, UK -> US spelling, singularise every
   word, drop ignorable suffix words (`industry`, `business`, `markets`...),
   compare as a sorted bag of words, against keys **and** aliases. Step 4
   ambiguous names (`giants`, `jersey`) are never picked silently. Step 5 is
   the existing `category_near` embedding, threshold in config. It returns the
   node and **which step matched**, and never creates anything.
2. Point the six resolvers at it, behind a setting, so their tests pin the
   same answers and the audit records the step.
3. Port `validate.py`'s checks to run against the live tree: blocking ones in
   `./dev.sh check` and on every tree edit; width / dormant / old candidates as
   a report on /admin.
4. Fix the story-source bug (1.3).

The test suite starts with the audit's examples: `niners`, `labour market`,
`celebrity`, `computers`, `jersey`, `reserve`, `buffalo`, plus your two cases
- a plural, and the same topic worded differently.

### Stage 2 - nothing grows at runtime; candidates, and the reviewing agent

This is your request.

1. **`mint` stops being called by the sweep, the writer and the placer.** In
   their place, every term that reaches resolver step 6 is logged to a new
   `category_candidates` table: term, source, nearest node, count of episodes
   and searchers, first and last seen. Episodes are filed to the most specific
   existing node (OPERATING-RULES section 6), never to a new one.
2. **The reviewing agent** (rebuilt from `category_gate.py`; same model
   settings) runs each sweep on candidates that have crossed the thresholds in
   OPERATING-RULES section 5. It does what nobody does now, in this order:
   - **Already there?** Code first: resolver steps 1-3 (plural, word order,
     spelling, filler words). Then the agent compares the candidate's meaning
     against the nodes and aliases in the branch it would join, and says
     "this is `crude oil`, worded differently" -> **propose an alias**, not a
     node.
   - **Where it goes.** The agent is shown the **real tree** - the candidate's
     nearest branch with every node, its siblings, and the episode titles filed
     there - and must pick an **existing** parent. It may not invent a level. It
     says why a listener would look for it there, and names the next-best
     parent it rejected.
   - **Is it allowed.** Code checks the rest: kind (not a person, not a company
     outside the seven), depth 3, no single-child parent, naming rules
     (singular/plural convention, no filler words, US spelling, key derived
     from the display name).
   - It writes **one proposal**: add (name, parent, why), alias (onto which
     node, why), or "not a topic" - with its evidence.
3. **You approve on /admin** in one tap (or approve all high-confidence
   aliases at once). Approval is an owner edit, so it goes through the
   existing path that moves episodes and stops the phrase growing back.
4. Every approve/overrule is kept beside the agent's proposal, so the
   agreement rate is a number (the existing gate already does this).

### Stage 3 - migrate the data (after you answer section 4)

One script, `tools/categories_migrate.py`, run from /admin as two buttons
(**Preview migration** prints the report and writes nothing; **Run
migration**), so you never use a terminal.

1. Snapshot, then refuse to run if the live tree has nodes missing from
   `migration-map.csv`, and list them.
2. The bundle becomes the seed: `category_seed.SEED` and `ALIASES` are read
   from `data/categories-tree.json` and `aliases.csv`, with 8 or 11 top-level
   categories as a setting.
3. For each `merge`, `rename` and `remove`: an owner edit (`merged` /
   `removed`), so old phrases read as aliases, never grow back, and are
   soft-deleted rather than deleted. New fields (`name`, `kind`, `status`) are
   added as columns.
4. Re-point every reference in 1.2: episodes, followed categories (dedupe one
   listener following two nodes that merged), pictures (the donor's picture
   moves to the new key), Nando's and the archive's node ids. Logged events
   stay as they are, because old names read as aliases.
5. Hold back the 14 `needs_review` names; produce their list for you.
6. Rebuild depth and indexes; run the acceptance checks in SPEC 9 (with
   section 2.4's change to check 5); a second run changes nothing.

## 4. What I need from you

**A. Eleven top-level categories, or eight for now?**
- *Eight (recommended for this round):* the tree migrates, nothing about
  taste, onboarding or the iOS app changes. News & Politics sits under World;
  Entertainment, Lifestyle and Arts & Culture under Culture (section 2.2).
- *Eleven:* the tree and the app both change. Every listener's saved
  interests and listening history are re-tagged, the picker and icons get
  three new entries, and the iOS app needs a release. Bigger, and better done
  as its own project after this one.

**B. May I go ahead with Stages 1 and 2 now?** They stop the tree growing
junk and add the reviewing agent, and touch no data. Stage 3 waits on a
fresh export from /admin -> Categories -> download.

**C. What may the agent approve alone?**
- *Nothing (recommended to start):* it proposes, you tap. After a few weeks
  the agreement rate says whether to trust it.
- *Aliases only:* adding "computers" as another name for Computers changes
  no listener's tree, so it is low-risk. New topics still need you.

**D. The seven open decisions in SPEC 10** (silent vs announced follow
broadening, the 14 names, promoting SpaceX/NASA etc., non-US coverage,
followable grouping nodes, team names vs the sports provider). The files'
defaults will be used unless you say otherwise.
