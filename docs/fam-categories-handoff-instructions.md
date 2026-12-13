# FAM categories tree: instructions for Claude Code

> **Status (2026-12-13): done.** These instructions were followed on 2026-12-09: the bundle is unpacked in `docs/fam-categories-handoff/` and the migration is built (PROBLEMS.md §826-§829, §834; `docs/fam-categories-handoff/PLAN.md`). Kept as the record of the handoff; do not follow it again. The archive below is unchanged, so its checksum still holds.

**To Claude Code:** this single file is a handoff from a categories audit done in Claude on 2026-12-08. It contains the full spec, the operating rules, and (at the end) a compressed archive of the data files and a validator. Follow the steps in section A in order. Stop where it says stop.

**To Brady:** attach or drag this file into Claude Code, opened on the FAM repo, and send: *"Follow the instructions in this file."* You don't need Terminal; Claude Code runs the commands.

---

## A. Steps for Claude Code

### A1. Get onto the latest main code

The user is not sure which local copy is current. This machine has at least two FAM git repos: `~/FAM-repo` and `~/fam-cleanup`. If you were opened inside one of them, or in a fresh clone from GitHub, work there. Otherwise:

1. For each candidate repo, report its remote URL, current branch, last commit date and message, and whether it has uncommitted changes.
2. Identify which one tracks the main FAM app. If it is ambiguous, ask the user before continuing.
3. In the chosen repo: if there are uncommitted changes, stop and ask the user what to do with them. Do not stash, reset or discard anything yourself.
4. `git fetch`, check out the default branch (`main` or `master`), and pull so it matches the remote.
5. Create a new branch: `categories-tree-migration`.

### A2. Unpack the bundle

Section E holds a base64-encoded `tar.xz` archive. Decode it into the repo with this script, run from the repo root (the script reads this file; pass its path):

```python
import base64, hashlib, io, re, sys, tarfile
src = open(sys.argv[1], encoding='utf-8').read()
block = src.split('<!-- BEGIN ARCHIVE -->')[-1].split('<!-- END ARCHIVE -->')[0]
raw = base64.b64decode(''.join(l.strip() for l in block.splitlines() if l.strip() and not l.strip().startswith(chr(96))))
assert hashlib.sha256(raw).hexdigest() == "0c891f8f7d93152ed2428a70bccdec5c23da461ec76145f737ca4ba18a8dc04a", "checksum mismatch: archive is damaged"
with tarfile.open(fileobj=io.BytesIO(raw), mode='r:xz') as t:
    for member in t.getmembers():
        assert not member.name.startswith(('/', '..')) and '..' not in member.name.split('/')
    t.extractall('docs/')
print('unpacked to docs/fam-categories-handoff/')
```

If this file was attached rather than saved in the repo, save it first (for example to `docs/fam-categories-handoff-instructions.md`), then run the script on that path.

### A3. Check it

Run `python3 docs/fam-categories-handoff/scripts/validate.py`. All 23 checks must pass. Commit the unpacked folder on the branch with the message `Add categories tree handoff bundle`.

### A4. Discovery only, then stop

Read `docs/fam-categories-handoff/README.md`, `SPEC.md` and `OPERATING-RULES.md` in full (the same text is in sections B to D below).

Do only the discovery in SPEC.md section 3: find where the tree is stored, what references a node and by what key, the code paths that create nodes, and where the eight top-level categories are hard-coded. If you can produce a fresh export of the live tree, run the validator against it with `--export`.

Then write up what you found and a migration plan, and **stop**. Do not write to any database, run migrations, or change node-creation code until the user confirms the plan.

The specs give a reason for each decision. Keep to those decisions; if the code makes one impractical, stop and say so instead of choosing differently.

### A5. Explain in plain terms

The user is not working in Terminal. When you need them to decide something, ask in plain language and say what each choice changes. Do not ask them to run commands.

---

## B. README

## FAM categories tree handoff

Everything needed to move the categories audit of 2026-12-08 into Claude Code: the proposed tree, the map from every current node to its new home, the alias table, and two documents that say what to build and why.

The audit doc with the diagrams and the full change log: https://claude.ai/artifact/XkgmRyuWzWxYXQ9wcKqaP1

### What changes

| | Current | Proposed |
| --- | --- | --- |
| Nodes | 1,043 | 392 (268 topics, 124 pro teams) |
| Top-level categories | 8, plus 4 orphans | 11 |
| Deepest level | 4 | 3 |
| Episodes with a home | 623 | 622 |
| Follows with a home | 316 | 313 |

### Read in this order

1. `SPEC.md`: the migration. What to find in the repo first, the target data model, the procedure, acceptance checks, and the decisions with their reasons.
2. `OPERATING-RULES.md`: how the tree is run afterwards. Naming, the shared resolver that matches a term to a node, why nothing creates nodes automatically any more, and the health checks.
3. `data/`: the files both documents refer to.

### Contents

```
README.md
SPEC.md
OPERATING-RULES.md
data/
  categories-tree.json      proposed tree, nested (source of truth)
  categories-tree.csv       proposed tree, flat, legacy columns first
  migration-map.csv         all 1,043 current nodes: keep / rename / merge / remove, and target
  new-nodes.csv             the 39 additions and why
  aliases.csv               965 aliases; 14 flagged needs_review
  followed-nodes.csv        the 100 nodes with followers and where they go
  normalization.json        matching rules as data
scripts/
  validate.py               integrity checks, standard library only
source/
  current-tree-export-2026-12-08.csv
```

### Check the bundle

```
python3 scripts/validate.py
```

All 23 checks should pass. To test against a newer export of the live tree:

```
python3 scripts/validate.py --export path/to/export.csv
```

If the live tree has gained nodes since 2026-12-08, the "appears in the migration map exactly once" check fails and lists them. Each needs a row in `migration-map.csv` before migrating.

### Starting in Claude Code

Copy this folder into the repo (for example `docs/fam-categories-handoff/`), then start with a prompt like this:

> Read docs/fam-categories-handoff/README.md, SPEC.md and OPERATING-RULES.md in full. We are replacing the categories tree and changing how it is operated.
>
> First, do only the discovery in SPEC.md section 3: find where the tree is stored, what references a node and by what key, the three code paths that create nodes, and where the eight top-level categories are hard-coded. Run scripts/validate.py against a fresh export of the live tree. Write up what you found and a migration plan. Do not write to the database or change node-creation code until I confirm the plan.
>
> The specs give a reason for each decision. Keep to those decisions; if the code makes one impractical, stop and tell me instead of choosing differently.

### Still to decide

Seven decisions are open; `SPEC.md` section 10 lists them with the default each file assumes. The two that change the most code:

1. **Eleven top-level categories or eight.** The files assume eleven. `SPEC.md` section 7 describes the eight-category fallback and asks for it to be a configuration choice.
2. **The 14 `needs_review` names.** Search terms whose intent was guessed (`jersey`, `football`, `buffalo`, `lockout`, and others). Their episodes and follows migrate; their names are held back as aliases until confirmed.


---

## C. SPEC

## FAM categories tree: migration spec

Status: proposal, 2026-12-08. Author of the audit: Brady, with Claude. This spec is written for Claude Code to implement in the FAM repo.

The spec explains why each decision was made. Where a reason is given, treat the decision as deliberate: do not revert it because the old shape looks more complete or more familiar. If the code makes a decision impossible, stop and say so rather than quietly choosing something else.

### 1. Goal

Replace the current categories tree (1,043 nodes, 8 top-level categories plus 4 orphans, up to 4 levels deep) with the proposed tree (392 nodes under 11 top-level categories, at most 3 levels deep), without losing any episode or any follow, and change how nodes are created so the tree does not grow back.

There are two pieces of work:

1. **Migrate the data** to the new tree (this file).
2. **Change how the tree is operated** from now on (`OPERATING-RULES.md`).

Do them in that order, but read both before starting: the schema additions in section 4 exist to support the operating rules.

### 2. Files in this bundle

| File | What it is |
| --- | --- |
| `data/categories-tree.json` | The proposed tree, nested. The source of truth for the target state. |
| `data/categories-tree.csv` | The same tree, flat, one row per node, with the legacy columns (`node`, `path`, `parent`, `depth`, `children`) first. |
| `data/migration-map.csv` | One row for each of the 1,043 current nodes: what happens to it and where it lands. |
| `data/new-nodes.csv` | The 39 nodes with no predecessor (32 teams, 7 topics) and why each was added. |
| `data/aliases.csv` | 965 search aliases, each pointing to one node. 14 are flagged `needs_review`. |
| `data/followed-nodes.csv` | The 100 current nodes that have followers, with their targets. |
| `data/normalization.json` | The name-matching rules as data: key rule, UK to US spellings, ambiguous terms, nickname collisions. |
| `scripts/validate.py` | Checks all of the above against each other and against the export. Standard library only. |
| `source/current-tree-export-2026-12-08.csv` | The export the audit was run on. |

### 3. Find these in the repo before changing anything

The audit was done from a CSV export, not from the code. Before writing a migration, find and write down:

1. **Where the tree lives.** A database table, a seed file, or both? What is a node's primary key: a numeric or UUID id, or the `node` name string?
2. **What references a node.** Episodes, follows, mixes, feed items, onboarding picks, analytics. For each: does it store the node id, the node name, or the path string? Path strings are the dangerous case, because every path changes.
3. **Where nodes get created.** The export's `source` column has four values: `seed` (666 nodes), `model` (147), `writer` (122), `search` (108). Find the code path behind each of the last three. Those are what `OPERATING-RULES.md` changes.
4. **Where the top-level categories are hard-coded.** Icons, colors, onboarding topic picker, the Categories view on myFAM, any `switch` on category name. The top level changes from 8 to 11 (section 7).
5. **Whether an alias concept already exists.** If search already has synonyms, use that mechanism instead of adding a second one.
6. **What `listeners` means.** The export has a count per node. The migration needs the underlying follow rows (user, node).
7. **How `episodes_below` and `children` are produced.** If they are stored rather than computed, they need recomputing after the migration.

Report what you find and confirm the plan before running anything that writes.

### 4. Target data model

Each node in `categories-tree.json` has these fields. Add whichever the current schema lacks.

| Field | Meaning | Why it exists |
| --- | --- | --- |
| `id` | Slug path, e.g. `sports/nfl/philadelphia-eagles`. Stable handle for this bundle; the app can keep its own primary key. | Lets the files refer to nodes without knowing your database ids. |
| `key` | The legacy-style `node` name: lowercase, no punctuation (`wine beer coffee`). Unique across the tree. | The current tree is keyed by this string. Keeping the convention keeps existing lookups working. |
| `name` | Display name (`Wine, beer & coffee`). | Keys were being shown to people. A separate display name allows capitals, ampersands and apostrophes. |
| `kind` | `category`, `topic`, `team`, `company` or `place`. | The operating rules differ by kind: who may add one, and whether a single child is allowed. |
| `depth`, `parent_id` | Position. Depth 0 is a top-level category. | Depth must be derived from position. The export has two rows where stored depth is wrong (`nhl`, `tel aviv`). |
| `aliases` | Other names that resolve to this node. | This is what lets 892 nodes merge without anyone's search breaking. |
| `aliases_needing_review` | Old names that should not become search aliases until someone confirms intent. | See section 8. |
| `merged_from` | The current nodes folded into this one. | Audit trail, and the input to the migration. |
| `id_donor` | The one current node whose database row should become this node. | See section 5, step 3. |
| `status` | `kept`, `renamed`, `merged`, `new`, or `category`. | Reporting only. |
| `episodes_carried`, `followers_carried` | Sums from the export. | Used by the acceptance checks. |
| `legacy_root` | On categories only: which of the eight old roots it came from. | Supports the eight-category fallback in section 7. |

Retired nodes should not be hard-deleted. Give the node table a `status` (`active`, `merged`, `removed`) and a `merged_into` reference.

**Why soft-delete:** anything still holding an old node id (a cached client, an in-flight episode job, an analytics row) can follow `merged_into` to the live node instead of failing.

### 5. Migration procedure

Build it as one script that is idempotent, has a dry-run mode that prints a report without writing, and runs in a transaction or against a backup.

1. **Snapshot.** Export the live tree, follows and episode-to-node links. Run `python3 scripts/validate.py --export <fresh export>` against the fresh export. If the live tree has nodes that are not in `migration-map.csv` (the tree has kept growing since 2026-12-08), stop and list them: each needs a row before the migration can run. Resolve them with the rules in `OPERATING-RULES.md` section 4.
2. **Add schema.** The fields in section 4, the alias storage, the soft-delete status.
3. **Create or convert the target nodes.** For each node in the tree:
   - `status: new`: insert it.
   - Otherwise: take the current node named in `id_donor`, and update that row in place to the new `key`, `name`, `kind` and parent.

   **Why reuse the donor's row:** every episode and follow already pointing at the donor needs no change. The donor is the folded-in node with the most episodes plus followers, so this choice minimizes re-pointing. Nodes flagged `needs_review` are never donors.
4. **Re-point the rest.** For each row in `migration-map.csv` with `action = merge` and `id_donor = no`: move its episode links and follows to the target node, then mark it `merged` with `merged_into` set.
5. **Deduplicate follows.** When one user followed two nodes that now share a target (for example `buffett` and `warren buffett`, both into Investing), keep one follow. Keep the earliest creation date.
6. **Remove.** The 8 rows with `action = remove` are marked `removed`. Only one has data: `penis` (1 junk episode, 3 follows). Its follows are deleted and its episode is unlinked. The other seven have no episodes and no followers.
7. **Load aliases.** Everything in `aliases.csv` where `needs_review = no`. Hold the 14 flagged ones back.
8. **Rebuild derived values.** `children`, `episodes_below`, path strings, search indexes, any cached category lists.
9. **Verify.** Section 9.

Categories are a special case in step 3: the old roots are not rows in the export. If the database has root rows, map them with `legacy_root`. The nine old nodes that fold into a category itself (for example `parliament` into World, `nobel prizes` into Science) are plain merges with the category as target.

### 6. What happens to each kind of old node

| Action in `migration-map.csv` | Rows | Meaning |
| --- | --- | --- |
| `keep` | 116 | Same key. Parent may have changed (`parent_changed`). |
| `rename` | 27 | One-to-one, new key and display name. The old name becomes an alias. |
| `merge` | 892 | Several old nodes become one. One is the id donor; the rest are re-pointed and retired. |
| `remove` | 8 | No successor. |

39 nodes are new (`new-nodes.csv`): 32 teams that complete the NFL, NBA, MLB and NHL, plus United Kingdom, India, Africa, Latin America, Americas, Industries and Wellness.

### 7. The top level changes from 8 to 11

| New category | Came from |
| --- | --- |
| News & Politics | world |
| World | world |
| Business, Money, Tech, Science, Health, Sports | unchanged names |
| Entertainment | culture |
| Lifestyle | culture |
| Arts & Culture | culture |

**Why split:** `world` had 68 first-level topics and `culture` had 52. `world` held Congress, zoning and the weather; `culture` held films, pets and philosophy. Splitting keeps every category to 7 to 12 first-level topics (Sports has 22) and keeps the tree to three levels.

**This is not final.** It is open decision 1 in section 10. If the answer is to stay at eight, build the fallback: create `world` and `culture` as categories, and make each new category whose `legacy_root` is `world` or `culture` a first-level topic beneath it. Everything else shifts one level deeper, so the maximum depth becomes 4. Run the validator with `--max-depth 4`. Build the migration so this is a configuration choice, not a rewrite.

Anything in the client keyed on the eight names (icons, colors, onboarding) needs entries for whichever set is chosen.

### 8. Follows, and the 14 names that need a human

100 current nodes have followers, 316 follows in total (`followed-nodes.csv`). 14 keep their name, 85 fold into a broader or renamed topic, 1 is removed.

Most of the 85 are safe by construction: `eagles` into Philadelphia Eagles, `jensen huang` into Nvidia. Fourteen old names are raw search terms whose intent was guessed. They are flagged `needs_review` in `migration-map.csv` and `aliases.csv`, with a note on each. (The migration map flags a fifteenth row, the removed `penis` node.) Examples:

- `jersey` sat under sports > equipment; its only episode is about New Jersey house prices. Parked on Local news.
- `football` held soccer episodes, so its episodes and follows go to Soccer. As a search alias for a US audience, "football" should resolve to NFL.
- `buffalo` is assumed to be the Bills, but Buffalo also has the Sabres.
- `lockout` is filed under Unions & strikes but may mean the MLB lockout.

For these: migrate the episodes and follows to the listed target so nothing is lost, do not load the name as an alias, and produce a list for Brady to resolve. Do not guess a better target.

**Why follows migrate instead of lapsing:** a follower of `tpg` gets a Mergers & acquisitions briefing, which is broader than they asked for but not empty. Whether broadened follows should be silent or announced to the user is open decision 2.

### 9. Acceptance checks

The migration is done when all of these hold against the live data:

1. `scripts/validate.py` passes against the pre-migration snapshot.
2. Active nodes: 11 categories and 392 nodes beneath them (or the eight-category equivalent).
3. Every pre-migration node is `active`, `merged` with a valid `merged_into`, or `removed`. None is deleted outright.
4. Episode links: every episode linked before is linked after, except the one on `penis`. From the export: 623 before, 622 after.
5. Follows: 316 before, 313 after, minus any deduplicated in step 5. Report the number deduplicated.
6. No active node is deeper than 3 levels, has a duplicate key, or lacks a parent unless it is a category.
7. Searching any old node name (other than the 14 flagged and the 8 removed) lands on its target node.
8. A second run of the migration changes nothing.

### 10. Decisions

#### Already made, with reasons

| Decision | Why |
| --- | --- |
| One node per topic; old names become aliases. | The tree had the same topic under several names (energy in six branches, labor in three, singular and plural pairs). Aliases preserve findability without duplicate nodes. |
| A node must be able to carry a daily briefing on its own. | 717 of 1,043 nodes had no episodes and no followers. A topic that produces a story a few times a year is covered by its parent. |
| People and companies are aliases, except seven companies (Apple, Google, Microsoft, Meta, Amazon, Nvidia, Tesla) and Donald Trump. | Entity nodes were created ad hoc from single searches (elizabeth holmes, tpg, lululemon). These eight have daily news flow of their own. |
| All 124 pro teams are nodes, named city plus nickname. | A team is the thing a sports fan follows. The old tree had 92 of 124, under mixed naming (`niners`, `bengals`, `philadelphia eagles`). |
| Leagues, not sports, are the first level under Sports. | `american football`, `basketball`, `baseball` and `ice hockey` were empty shells; all content sat on the league. This also removes a level. |
| US English. `football` becomes Soccer. | US launch. The seed tree mixed UK and US spelling (labour, defence, theatre). |
| Crypto is under Money; space, biotech and energy tech leave Tech. | Each moves to where a listener would look for it, and joins nodes it was duplicating. |
| Sensitive topics (`sexual abuse`, `child abuse investigations`, `eating disorders`) are not standalone nodes. | They should not appear as topics offered for a daily briefing. The parent covers them. |
| Local news is one node; place nodes sit under it. | Local topics (zoning, school board, town council) cannot be briefed without a location. |
| Max depth 3; no single-child branches except place nodes. | Keeps pickers and lists shallow. Places are created on demand, so a lone child is expected there. |

#### Open: defaults used in the files, to be confirmed by Brady

1. Eleven top-level categories or eight (section 7). Files assume eleven.
2. Whether follows that broaden migrate silently. Files assume they migrate.
3. The 14 `needs_review` names (section 8).
4. Whether any entity is promoted to a node: SpaceX, NASA, Pope Leo, Jensen Huang, Netflix. Files assume none.
5. How much non-US coverage: United Kingdom and India are added as topics; `indian equities` folds into Global markets & currencies and `indian cinema` into Movies.
6. Whether grouping nodes with little news of their own (Industries, Issues, Wellness, Americas) should be followable. Files treat them like any topic.
7. Team names should be checked against the sports data provider's team list before launch, especially Athletics and Utah Mammoth.

### 11. Out of scope

- Re-classifying existing episodes. Several are misfiled (a Ladakh council vote under the US congress node, a Lakers game under politics > united states > los angeles). They move with their node. Fixing routing is covered by `OPERATING-RULES.md` section 6 and applies to new episodes.
- Redesigning the Categories view or onboarding picker. Only the category list they read changes.


---

## D. OPERATING RULES

## How the FAM categories tree is operated

Status: proposal, 2026-12-08. This file is meant to live in the repo next to the tree and be kept current. It describes how nodes are named, created, matched and retired after the migration in `SPEC.md`.

Each rule has a reason. If a rule has to bend for the code, change the rule here in the same commit and say why.

### The problem these rules fix

The tree went from 666 seeded nodes to 1,043 because three code paths could each create a node without checking what already existed:

| Source | Nodes | What it produced |
| --- | --- | --- |
| `model` | 147 | Parent categories that duplicated seeded ones: `automotive` beside `automotive industry`, `celebrities` beside `celebrity`, `earth sciences` beside `earth science`. |
| `writer` | 122 | One story turned into a topic: `bafta scotland awards`, `breakaway roping`, `canadian federal budget`. |
| `search` | 108 | Raw queries turned into nodes wherever the classifier guessed: `jersey` under sports > equipment, `reserve` under central banking, `spy`, `plane`, `computer` and `computers`. |

69% of the resulting nodes had no episodes and no followers. The rules below remove automatic node creation and replace it with matching.

### 1. One source of truth

`categories-tree.json` (or the table seeded from it) is the tree. It changes only through a reviewed change by a person. No runtime code path inserts a node.

**Why:** every duplicate in the audit came from a runtime insert. Review is cheap at this size: the tree is 392 nodes and should change a few times a month, not a few times a day.

### 2. Node kinds

| Kind | Examples | Who can add one | Notes |
| --- | --- | --- | --- |
| `category` | Sports, Money | Product decision | Top level only. |
| `topic` | Mortgage rates, Semiconductors | Reviewed change, through section 5 | The default. |
| `team` | Philadelphia Eagles, UCLA Bruins | Reviewed change | NFL, NBA, MLB and NHL are complete. College teams and soccer clubs are added through section 5 when demand shows. |
| `company` | Nvidia | Product decision | Limited to seven. Every other company is an alias on its sector. |
| `place` | California, Los Angeles | Reviewed change | Only under Local news. May be a single child. |

People are never nodes. A person is an alias on the institution or topic they belong to (Putin on Russia, Jensen Huang on Nvidia). The one exception is Trump, inside the topic Trump & the White House.

**Why:** people and most companies produce bursts of news, not a steady daily briefing, and the audit found them scattered wherever a search happened to land.

### 3. Naming

1. US English: labor, defense, theater, aging.
2. Display names are sentence case with proper nouns capitalized: `Wine, beer & coffee`, `Supreme Court & the courts`.
3. The key is derived from the display name and never typed by hand: lowercase, drop apostrophes, replace every run of other characters with one space. `Women's health` gives `womens health`.
4. Keys are unique across the whole tree, not just among siblings.
5. Use the plural for things people follow as a class (Movies, Celebrities, Startups, Semiconductors) and the singular for fields and mass nouns (Physics, Golf, Crypto).
6. No filler words that create near-duplicates: not `automotive industry`, `retail business`, `energy markets`. Add `industry` only to separate the business from the subject, as in `Defense industry` beside `Military & defense`.
7. Teams are city plus nickname. Nicknames and short forms are aliases.
8. Join two ideas with `&` when one briefing covers both (`Diabetes & obesity`). Three is the limit.

**Why rule 5:** singular and plural pairs were a recurring duplicate (`celebrity` and `celebrities`, `startup` and `startups`, `movie` and `movies`). A stated convention plus the matching in section 4 stops both forms from existing.

### 4. Resolving a term to a node

Every place that turns text into a node uses one shared resolver: user search, the episode writer's topic tag, and the model's classification. The steps run in order and stop at the first hit.

```
resolve(term):
  t = normalize(term)                      # key rule, then UK -> US spelling
  1. exact key match                       -> node
  2. exact alias match                     -> node
  3. variant match                         -> node
       singularize each word                  (movies = movie)
       drop ignorable suffix words            (automotive industry = automotive)
       compare as a sorted bag of words       (energy crude oil = crude oil energy)
  4. ambiguous term                        -> ask, or use context
       listed in normalization.json           (giants, jersey, football, buffalo)
  5. nearest existing topic                -> node, if confident
       classifier or embedding search restricted to the existing node list
  6. no confident match                    -> no node. See section 5.
```

Rules for the resolver:

- Steps 1 to 3 are deterministic and must run before any model call. `data/normalization.json` holds the spelling map, the ignorable suffix words and the ambiguous terms.
- Step 3 matches against keys and aliases alike.
- Step 4: `giants`, `cardinals`, `panthers`, `jets`, `rangers` and `kings` each name two teams. In search, show both. In episode routing, use the league in the story. Never pick one silently.
- Step 5 returns a node only above a confidence threshold. The threshold is a config value; start strict and loosen it with evidence.
- When step 3 or step 5 matches, record the term as a candidate alias for that node (section 5) so it becomes a step 2 hit after review.
- The resolver never creates a node.

**Why a single resolver:** the three sources each had their own way of placing a term, and each made different mistakes. One function means one place to fix and one set of tests. The audit's duplicate and misfile examples make a ready test suite: `niners`, `labour market`, `celebrity`, `computers`, `jersey`, `reserve`, `buffalo`.

### 5. When nothing matches: candidates, not nodes

A term that reaches step 6 is handled like this:

1. **For a user who searched it:** let them follow the term as a personal topic attached to the nearest parent node. It behaves like a followed topic for that user and is not part of the tree. If no such object exists in the product yet, propose the smallest one that works (a follow row carrying free text plus a parent node id) before building.
2. **For the writer or model:** file the episode under the most specific existing node that fits, per section 6.
3. **In both cases:** log the term to a candidates list with the nearest node, the source, and a count.

A candidate becomes a node only when a person approves it and all of these hold:

| Test | Starting value (tune with real usage) |
| --- | --- |
| It is not a variant of an existing key or alias under section 4. | Always |
| It can carry a daily briefing. | At least 12 episodes filed to it as a candidate in 30 days |
| People want it. | At least 10 distinct followers of the personal topic |
| It fits the kinds in section 2. | Not a person; not a company outside the seven |
| It fits the shape. | Depth 3 or less; its parent does not end up with one child |
| It is named per section 3. | Always |

A candidate that fails these but keeps recurring usually wants to be an alias. Adding an alias needs review but no thresholds.

**Why thresholds at all:** at beta scale every search node had 3 to 6 followers, so follower count alone could not separate a real topic from a test search. Requiring sustained episodes as well filters out one-story topics. The numbers above are guesses to start from; they should be revisited after the first month of public use.

### 6. Episode routing

1. An episode is filed to the most specific existing node that describes its subject, found through the resolver.
2. If two nodes fit, prefer the one about the subject over the one about a word in the headline.
3. If nothing specific fits, file to the parent. Never create a node to hold an episode.
4. A place or country in the story is a routing signal. An episode about an Indian state election belongs under India, not under a US politics node that shares a word.
5. Record the resolver step that produced each routing, so misfiles can be traced.

**Why rule 2:** the audit found episodes routed on a keyword rather than the subject. "Congress Leads Ladakh Hill Council Vote" was filed under the US `congress` node. A Lakers box score was filed under politics > united states > `los angeles`. A UK child-marriage law story was filed under relationships > `marriage`.

### 7. Topics that are never standalone

`sexual abuse`, `child abuse investigations` and `eating disorders` resolve to their parents (Crime & justice, Mental health) and are never offered as followable topics or created as nodes. The list is in `normalization.json` under `never_standalone_topics` and can grow.

**Why:** these are subjects FAM can cover inside a broader briefing but should not offer as a daily topic in a picker.

### 8. Local and place nodes

Local news is one node. Place nodes sit beneath it as state, then city. A place is added when there are followers in that place, not in advance. Topics that only make sense with a location (school board, zoning, high school sports) are aliases of Local news until the app knows the listener's location.

### 9. Tree health checks

Run these on a schedule and on every change to the tree. `scripts/validate.py` already covers the first six for the handoff files; port its checks to run against the live tree.

| Check | Fails when |
| --- | --- |
| Unique keys | Two active nodes share a key, or an alias equals another node's key |
| Variant collision | Two active keys or aliases are equal after the section 4 step 3 rules |
| No orphans | A node other than a category has no parent |
| Depth | Any active node is deeper than 3 |
| Single child | A parent has exactly one child that is not a place |
| Derived fields | Stored depth, child count or path disagrees with position |
| Width | A category has more than 15 first-level topics (Sports: 25) |
| Dormant | A topic has no episodes and no followers for 90 days |
| Unreviewed aliases | Candidate aliases older than 30 days |

The first six block a change. The last three produce a report for review. A dormant node is not deleted automatically: seeded catalogue topics such as the major religions are expected to be quiet.

**Why width and dormancy are reports, not failures:** they are judgment calls. `world` reaching 68 first-level topics was a symptom worth a look long before it was a rule violation.

### 10. Changing the tree

A change to the tree is a reviewed change that:

1. Edits the source of truth, never the database by hand.
2. States which rule in section 5 justified an addition, or what was merged into what for a removal.
3. Adds the old name as an alias whenever a node is renamed or merged.
4. Soft-deletes: retired nodes keep a `merged_into` pointer.
5. Passes the blocking checks in section 9.
6. Updates this file if the change needed an exception.


---

## E. Archive

Contents: `README.md`, `SPEC.md`, `OPERATING-RULES.md`, `data/` (tree JSON and CSV, migration map, new nodes, aliases, followed nodes, normalization rules), `scripts/validate.py`, `source/current-tree-export-2026-12-08.csv`. Format: tar.xz, base64. SHA-256 of the decoded bytes: `0c891f8f7d93152ed2428a70bccdec5c23da461ec76145f737ca4ba18a8dc04a`.

<!-- BEGIN ARCHIVE -->
```text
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
```
<!-- END ARCHIVE -->
