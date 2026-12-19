# FAM categories tree handoff

> **Status (2026-12-13):** this bundle has been used. The migration is built
> (PROBLEMS.md §826-§829, §834; `PLAN.md`'s status says what, and where);
> the owner kept eight top-level categories, not the eleven below. The code
> reads `data/` (`category_migration.py`, `category_additions.py`), so the
> files stay. Everything below is the bundle as delivered on 2026-12-08.

Everything needed to move the categories audit of 2026-12-08 into Claude Code: the proposed tree, the map from every current node to its new home, the alias table, and two documents that say what to build and why.

The audit doc with the diagrams and the full change log: https://claude.ai/artifact/XkgmRyuWzWxYXQ9wcKqaP1

## What changes

| | Current | Proposed |
| --- | --- | --- |
| Nodes | 1,043 | 392 (268 topics, 124 pro teams) |
| Top-level categories | 8, plus 4 orphans | 11 |
| Deepest level | 4 | 3 |
| Episodes with a home | 623 | 622 |
| Follows with a home | 316 | 313 |

## Read in this order

1. `SPEC.md`: the migration. What to find in the repo first, the target data model, the procedure, acceptance checks, and the decisions with their reasons.
2. `OPERATING-RULES.md`: how the tree is run afterwards. Naming, the shared resolver that matches a term to a node, why nothing creates nodes automatically any more, and the health checks.
3. `data/`: the files both documents refer to.

## Contents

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

## Check the bundle

```
python3 scripts/validate.py
```

All 23 checks should pass. To test against a newer export of the live tree:

```
python3 scripts/validate.py --export path/to/export.csv
```

If the live tree has gained nodes since 2026-12-08, the "appears in the migration map exactly once" check fails and lists them. Each needs a row in `migration-map.csv` before migrating.

## Starting in Claude Code

Copy this folder into the repo (for example `docs/fam-categories-handoff/`), then start with a prompt like this:

> Read docs/fam-categories-handoff/README.md, SPEC.md and OPERATING-RULES.md in full. We are replacing the categories tree and changing how it is operated.
>
> First, do only the discovery in SPEC.md section 3: find where the tree is stored, what references a node and by what key, the three code paths that create nodes, and where the eight top-level categories are hard-coded. Run scripts/validate.py against a fresh export of the live tree. Write up what you found and a migration plan. Do not write to the database or change node-creation code until I confirm the plan.
>
> The specs give a reason for each decision. Keep to those decisions; if the code makes one impractical, stop and tell me instead of choosing differently.

## Still to decide

Seven decisions are open; `SPEC.md` section 10 lists them with the default each file assumes. The two that change the most code:

1. **Eleven top-level categories or eight.** The files assume eleven. `SPEC.md` section 7 describes the eight-category fallback and asks for it to be a configuration choice.
2. **The 14 `needs_review` names.** Search terms whose intent was guessed (`jersey`, `football`, `buffalo`, `lockout`, and others). Their episodes and follows migrate; their names are held back as aliases until confirmed.
