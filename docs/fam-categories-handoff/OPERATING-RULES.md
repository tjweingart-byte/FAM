# How the FAM categories tree is operated

Status: proposal, 2026-12-08. This file is meant to live in the repo next to the tree and be kept current. It describes how nodes are named, created, matched and retired after the migration in `SPEC.md`.

> **As of 2026-12-13:** in force in the code (PROBLEMS.md §826, §829; `CLAUDE.md` `tree-candidates`, `tree-reviewed`, `candidate-queue`): one resolver (`category_resolve.py`), nothing grows the tree on its own (`CATEGORIES_GROW=0`), an agent screens candidates and the owner decides (`category_screen.py`, /admin "Proposed categories"), the health checks on /admin (`category_health.py`), eight top-level categories rather than eleven. Not built: personal topics for unmatched follows (section 5, item 1; §826). The owner's names may hold short words, numbers and a tag's slug (§827, §834), which section 3's naming rules did not foresee.

Each rule has a reason. If a rule has to bend for the code, change the rule here in the same commit and say why.

## The problem these rules fix

The tree went from 666 seeded nodes to 1,043 because three code paths could each create a node without checking what already existed:

| Source | Nodes | What it produced |
| --- | --- | --- |
| `model` | 147 | Parent categories that duplicated seeded ones: `automotive` beside `automotive industry`, `celebrities` beside `celebrity`, `earth sciences` beside `earth science`. |
| `writer` | 122 | One story turned into a topic: `bafta scotland awards`, `breakaway roping`, `canadian federal budget`. |
| `search` | 108 | Raw queries turned into nodes wherever the classifier guessed: `jersey` under sports > equipment, `reserve` under central banking, `spy`, `plane`, `computer` and `computers`. |

69% of the resulting nodes had no episodes and no followers. The rules below remove automatic node creation and replace it with matching.

## 1. One source of truth

`categories-tree.json` (or the table seeded from it) is the tree. It changes only through a reviewed change by a person. No runtime code path inserts a node.

**Why:** every duplicate in the audit came from a runtime insert. Review is cheap at this size: the tree is 392 nodes and should change a few times a month, not a few times a day.

## 2. Node kinds

| Kind | Examples | Who can add one | Notes |
| --- | --- | --- | --- |
| `category` | Sports, Money | Product decision | Top level only. |
| `topic` | Mortgage rates, Semiconductors | Reviewed change, through section 5 | The default. |
| `team` | Philadelphia Eagles, UCLA Bruins | Reviewed change | NFL, NBA, MLB and NHL are complete. College teams and soccer clubs are added through section 5 when demand shows. |
| `company` | Nvidia | Product decision | Limited to seven. Every other company is an alias on its sector. |
| `place` | California, Los Angeles | Reviewed change | Only under Local news. May be a single child. |

People are never nodes. A person is an alias on the institution or topic they belong to (Putin on Russia, Jensen Huang on Nvidia). The one exception is Trump, inside the topic Trump & the White House.

**Why:** people and most companies produce bursts of news, not a steady daily briefing, and the audit found them scattered wherever a search happened to land.

## 3. Naming

1. US English: labor, defense, theater, aging.
2. Display names are sentence case with proper nouns capitalized: `Wine, beer & coffee`, `Supreme Court & the courts`.
3. The key is derived from the display name and never typed by hand: lowercase, drop apostrophes, replace every run of other characters with one space. `Women's health` gives `womens health`.
4. Keys are unique across the whole tree, not just among siblings.
5. Use the plural for things people follow as a class (Movies, Celebrities, Startups, Semiconductors) and the singular for fields and mass nouns (Physics, Golf, Crypto).
6. No filler words that create near-duplicates: not `automotive industry`, `retail business`, `energy markets`. Add `industry` only to separate the business from the subject, as in `Defense industry` beside `Military & defense`.
7. Teams are city plus nickname. Nicknames and short forms are aliases, except a nickname several teams share (`bears`, `tigers`), which is an alias of none (amended with the owner's yes, 2026-12-31, PROBLEMS.md §1017).
8. Join two ideas with `&` when one briefing covers both (`Diabetes & obesity`). Three is the limit.

**Why rule 5:** singular and plural pairs were a recurring duplicate (`celebrity` and `celebrities`, `startup` and `startups`, `movie` and `movies`). A stated convention plus the matching in section 4 stops both forms from existing.

## 4. Resolving a term to a node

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

## 5. When nothing matches: candidates, not nodes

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

## 6. Episode routing

1. An episode is filed to the most specific existing node that describes its subject, found through the resolver.
2. If two nodes fit, prefer the one about the subject over the one about a word in the headline.
3. If nothing specific fits, file to the parent. Never create a node to hold an episode.
4. A place or country in the story is a routing signal. An episode about an Indian state election belongs under India, not under a US politics node that shares a word.
5. Record the resolver step that produced each routing, so misfiles can be traced.

**Why rule 2:** the audit found episodes routed on a keyword rather than the subject. "Congress Leads Ladakh Hill Council Vote" was filed under the US `congress` node. A Lakers box score was filed under politics > united states > `los angeles`. A UK child-marriage law story was filed under relationships > `marriage`.

## 7. Topics that are never standalone

`sexual abuse`, `child abuse investigations` and `eating disorders` resolve to their parents (Crime & justice, Mental health) and are never offered as followable topics or created as nodes. The list is in `normalization.json` under `never_standalone_topics` and can grow.

**Why:** these are subjects FAM can cover inside a broader briefing but should not offer as a daily topic in a picker.

## 8. Local and place nodes

Local news is one node. Place nodes sit beneath it as state, then city. A place is added when there are followers in that place, not in advance. Topics that only make sense with a location (school board, zoning, high school sports) are aliases of Local news until the app knows the listener's location.

## 9. Tree health checks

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

## 10. Changing the tree

A change to the tree is a reviewed change that:

1. Edits the source of truth, never the database by hand.
2. States which rule in section 5 justified an addition, or what was merged into what for a removal.
3. Adds the old name as an alias whenever a node is renamed or merged.
4. Soft-deletes: retired nodes keep a `merged_into` pointer.
5. Passes the blocking checks in section 9.
6. Updates this file if the change needed an exception.
