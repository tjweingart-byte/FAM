# FAM categories tree: migration spec

Status: proposal, 2026-12-08. Author of the audit: Brady, with Claude. This spec is written for Claude Code to implement in the FAM repo.

> **Implemented (2026-12-13):** PROBLEMS.md §826-§829 and §834, with section 7's eight-category fallback (the owner's decision A, `PLAN.md` section 4); `PLAN.md`'s status names the files. This spec is kept as written.

The spec explains why each decision was made. Where a reason is given, treat the decision as deliberate: do not revert it because the old shape looks more complete or more familiar. If the code makes a decision impossible, stop and say so rather than quietly choosing something else.

## 1. Goal

Replace the current categories tree (1,043 nodes, 8 top-level categories plus 4 orphans, up to 4 levels deep) with the proposed tree (392 nodes under 11 top-level categories, at most 3 levels deep), without losing any episode or any follow, and change how nodes are created so the tree does not grow back.

There are two pieces of work:

1. **Migrate the data** to the new tree (this file).
2. **Change how the tree is operated** from now on (`OPERATING-RULES.md`).

Do them in that order, but read both before starting: the schema additions in section 4 exist to support the operating rules.

## 2. Files in this bundle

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

## 3. Find these in the repo before changing anything

The audit was done from a CSV export, not from the code. Before writing a migration, find and write down:

1. **Where the tree lives.** A database table, a seed file, or both? What is a node's primary key: a numeric or UUID id, or the `node` name string?
2. **What references a node.** Episodes, follows, mixes, feed items, onboarding picks, analytics. For each: does it store the node id, the node name, or the path string? Path strings are the dangerous case, because every path changes.
3. **Where nodes get created.** The export's `source` column has four values: `seed` (666 nodes), `model` (147), `writer` (122), `search` (108). Find the code path behind each of the last three. Those are what `OPERATING-RULES.md` changes.
4. **Where the top-level categories are hard-coded.** Icons, colors, onboarding topic picker, the Categories view on myFAM, any `switch` on category name. The top level changes from 8 to 11 (section 7).
5. **Whether an alias concept already exists.** If search already has synonyms, use that mechanism instead of adding a second one.
6. **What `listeners` means.** The export has a count per node. The migration needs the underlying follow rows (user, node).
7. **How `episodes_below` and `children` are produced.** If they are stored rather than computed, they need recomputing after the migration.

Report what you find and confirm the plan before running anything that writes.

## 4. Target data model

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

## 5. Migration procedure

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

## 6. What happens to each kind of old node

| Action in `migration-map.csv` | Rows | Meaning |
| --- | --- | --- |
| `keep` | 116 | Same key. Parent may have changed (`parent_changed`). |
| `rename` | 27 | One-to-one, new key and display name. The old name becomes an alias. |
| `merge` | 892 | Several old nodes become one. One is the id donor; the rest are re-pointed and retired. |
| `remove` | 8 | No successor. |

39 nodes are new (`new-nodes.csv`): 32 teams that complete the NFL, NBA, MLB and NHL, plus United Kingdom, India, Africa, Latin America, Americas, Industries and Wellness.

## 7. The top level changes from 8 to 11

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

## 8. Follows, and the 14 names that need a human

100 current nodes have followers, 316 follows in total (`followed-nodes.csv`). 14 keep their name, 85 fold into a broader or renamed topic, 1 is removed.

Most of the 85 are safe by construction: `eagles` into Philadelphia Eagles, `jensen huang` into Nvidia. Fourteen old names are raw search terms whose intent was guessed. They are flagged `needs_review` in `migration-map.csv` and `aliases.csv`, with a note on each. (The migration map flags a fifteenth row, the removed `penis` node.) Examples:

- `jersey` sat under sports > equipment; its only episode is about New Jersey house prices. Parked on Local news.
- `football` held soccer episodes, so its episodes and follows go to Soccer. As a search alias for a US audience, "football" should resolve to NFL.
- `buffalo` is assumed to be the Bills, but Buffalo also has the Sabres.
- `lockout` is filed under Unions & strikes but may mean the MLB lockout.

For these: migrate the episodes and follows to the listed target so nothing is lost, do not load the name as an alias, and produce a list for Brady to resolve. Do not guess a better target.

**Why follows migrate instead of lapsing:** a follower of `tpg` gets a Mergers & acquisitions briefing, which is broader than they asked for but not empty. Whether broadened follows should be silent or announced to the user is open decision 2.

## 9. Acceptance checks

The migration is done when all of these hold against the live data:

1. `scripts/validate.py` passes against the pre-migration snapshot.
2. Active nodes: 11 categories and 392 nodes beneath them (or the eight-category equivalent).
3. Every pre-migration node is `active`, `merged` with a valid `merged_into`, or `removed`. None is deleted outright.
4. Episode links: every episode linked before is linked after, except the one on `penis`. From the export: 623 before, 622 after.
5. Follows: 316 before, 313 after, minus any deduplicated in step 5. Report the number deduplicated.
6. No active node is deeper than 3 levels, has a duplicate key, or lacks a parent unless it is a category.
7. Searching any old node name (other than the 14 flagged and the 8 removed) lands on its target node.
8. A second run of the migration changes nothing.

## 10. Decisions

### Already made, with reasons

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

### Open: defaults used in the files, to be confirmed by Brady

1. Eleven top-level categories or eight (section 7). Files assume eleven.
2. Whether follows that broaden migrate silently. Files assume they migrate.
3. The 14 `needs_review` names (section 8).
4. Whether any entity is promoted to a node: SpaceX, NASA, Pope Leo, Jensen Huang, Netflix. Files assume none.
5. How much non-US coverage: United Kingdom and India are added as topics; `indian equities` folds into Global markets & currencies and `indian cinema` into Movies.
6. Whether grouping nodes with little news of their own (Industries, Issues, Wellness, Americas) should be followable. Files treat them like any topic.
7. Team names should be checked against the sports data provider's team list before launch, especially Athletics and Utah Mammoth.

## 11. Out of scope

- Re-classifying existing episodes. Several are misfiled (a Ladakh council vote under the US congress node, a Lakers game under politics > united states > los angeles). They move with their node. Fixing routing is covered by `OPERATING-RULES.md` section 6 and applies to new episodes.
- Redesigning the Categories view or onboarding picker. Only the category list they read changes.
