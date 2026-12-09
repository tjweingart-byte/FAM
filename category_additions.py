"""New nodes for the reviewed tree, added by the owner (PROBLEMS.md §833).

After stage 3 (`category_migration.py`, §827) the tree is the owner's, and a
batch of new nodes is the owner's edit like any other (§585): each row is
`CategoryStore.owner_add` (source `owner`, `added <parent>` in
`category_owner`, so a wipe re-adds it at boot via `apply_owner`) and its
display name `set_label` (`category_labels`, kept across a wipe).

**Add only.** Nothing existing is moved, renamed, removed, refiled or
re-counted: a node already in the tree is skipped, wherever it stands, and
reported if it stands somewhere else. A phrase the owner once folded into
another node (`merged`) becomes a node again - `owner_add` drops that fold.
**Safe to run twice**: the second run adds nothing.

`plan` reads and writes nothing; `run` refuses to start while a row's parent
is missing or its path, parent and depth disagree. Child counts are not
stored (the admin download counts them) and depth is stored by `mint`.
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass

import categories

_HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(_HERE, "docs", "fam-categories-handoff", "data")
#: Every batch, in the order they were made.
BATCHES = ("additions-2026-12-09.csv",)
COLUMNS = ("node", "path", "parent", "depth", "display_name")

#: The short forms a headline uses for a new node (§833), added as the
#: owner's other names (`owner_alias`) once the node is in the tree. One is
#: skipped when the phrase is a node, or another name for something that is
#: not above its node - so a seed alias like "man city" -> premier league
#: is narrowed to the club, and nothing else is taken over. Two-letter forms
#: ("GM", "VW") are left out: a text's words never hold them.
ALIASES = {
    "twitter": "x twitter", "new york times": "the new york times",
    "nyt": "the new york times", "jpmorgan": "jpmorgan chase",
    "deepmind": "google deepmind", "mistral": "mistral ai",
    "lockheed": "lockheed martin", "northrop": "northrop grumman",
    "exxon": "exxonmobil", "aramco": "saudi aramco",
    "warner bros": "warner bros discovery", "schwab": "charles schwab",
    "nextera": "nextera energy", "elevance": "elevance health",
    "freeport": "freeport mcmoran", "valkyries": "golden state valkyries",
    "man city": "manchester city", "man united": "manchester united",
    "man utd": "manchester united", "tottenham": "tottenham hotspur",
    "laliga": "la liga", "atletico": "atletico madrid", "barca": "barcelona",
    "leverkusen": "bayer leverkusen", "dortmund": "borussia dortmund",
    "webb telescope": "james webb space telescope",
    "jwst": "james webb space telescope",
    "iss": "international space station",
}


@dataclass(frozen=True)
class Row:
    node: str
    path: str
    parent: str
    depth: int
    label: str


def load(path: str) -> list[Row]:
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or ())]
        if missing:
            raise ValueError(f"{os.path.basename(path)} lacks columns: {', '.join(missing)}")
        return [Row(r["node"].strip(), r["path"].strip(), r["parent"].strip(),
                    int(r["depth"]), r["display_name"].strip()) for r in reader]


def path_of(store, node_id: str) -> str:
    """`facet > ... > node`, as the admin download writes it."""
    nodes = store.nodes()
    chain = [node_id] + list(store.ancestors(node_id))
    top = nodes.get(chain[-1])
    if top is not None and top.parent_id:
        chain.append(top.parent_id)
    return " > ".join(reversed(chain))


def plan(store, rows: list[Row]) -> dict:
    """What a run would do, and what stops it. Writes nothing."""
    facets = categories._facet_slugs()
    nodes = store.nodes()
    owner = store.owner_decisions()
    stops: list[str] = []
    add, skip, elsewhere, unfold = [], [], [], []
    coming: dict[str, str] = {}
    counted: dict[str, int] = {}
    for r in rows:
        counted[r.node] = counted.get(r.node, 0) + 1
        parts = r.path.split(" > ")
        if (categories.normalise(r.node) != r.node or parts[-1] != r.node
                or len(parts) < 2 or parts[-2] != r.parent or len(parts) - 1 != r.depth):
            stops.append(f"{r.path}: path, parent and depth disagree")
            continue
        above = " > ".join(parts[:-1])
        if r.parent in facets:
            where = r.parent
        elif r.parent in coming:
            where = coming[r.parent]
        elif r.parent in nodes:
            where = path_of(store, r.parent)
        else:
            stops.append(f"{r.path}: parent '{r.parent}' is not in the tree or earlier in the list")
            continue
        if where != above:
            stops.append(f"{r.path}: its parent stands at {where}")
            continue
        if r.node in facets:
            stops.append(f"{r.path}: '{r.node}' is a top-level category")
            continue
        if r.node in nodes:
            here = path_of(store, r.node)
            (skip if here == r.path else elsewhere).append(
                r.node if here == r.path else f"{r.path} (in the tree at {here})")
        else:
            add.append(r)
            if owner.get(r.node, ("",))[0] in ("merged", "removed"):
                unfold.append(f"{r.node} (was {owner[r.node][0]} {owner[r.node][1]})".strip())
        coming[r.node] = r.path
    stops += [f"'{n}' is listed {c} times" for n, c in counted.items() if c > 1]
    return {"rows": len(rows), "nodes_before": len(nodes), "add": len(add),
            "already_there": skip, "exists_elsewhere": elsewhere,
            "unfolds": unfold, "stops": stops, "ready": not stops,
            "aliases": len(ALIASES), "_add": add}


def _alias_free(store, phrase: str, target: str) -> bool:
    """Whether `phrase` may become another name for `target`: not a node,
    and not already another name for anything but `target` or a node above
    it."""
    if store.get(phrase) is not None:
        return False
    now = store.alias_of(phrase)
    return not now or now == target or now in store.ancestors(target)


def add_aliases(store, reason: str) -> list[str]:
    """`ALIASES` whose node is in the tree, as the owner's other names."""
    done = []
    for phrase, target in ALIASES.items():
        phrase, target = categories.normalise(phrase), categories.normalise(target)
        if store.get(target) is None or store.alias_of(phrase) == target:
            continue
        if _alias_free(store, phrase, target):
            store.owner_alias(phrase, target, reason)
            done.append(f"{phrase} -> {target}")
    return done


def run(store, rows: list[Row], reason: str = "added by the owner, §833") -> dict:
    """Add every row the tree lacks, parents first, and its display name.
    Idempotent. Raises ValueError with the reasons when a row cannot apply."""
    before = plan(store, rows)
    if before["stops"]:
        raise ValueError("; ".join(before["stops"][:20]))
    added, labelled, refused = [], 0, []
    for r in before["_add"]:
        store.owner_add(r.node, r.parent, reason)
        added.append(r.node)
    # Display names for every row this batch owns, new or from an earlier
    # run, so a second run also repairs a label that did not take.
    owner = store.owner_decisions()
    for r in rows:
        node = store.get(r.node)
        if node is None or owner.get(r.node, ("", ""))[:2] != ("added", r.parent):
            continue
        if node.label == r.label:
            continue
        if store.set_label(r.node, r.label):
            labelled += 1
        else:
            refused.append(f"{r.node} <- {r.label}")
    aliased = add_aliases(store, reason)
    store.reload()
    after = store.nodes()
    return {"nodes_before": before["nodes_before"], "nodes_after": len(after),
            "added": len(added), "labelled": labelled, "labels_refused": refused,
            "already_there": len(before["already_there"]),
            "exists_elsewhere": before["exists_elsewhere"],
            "unfolded": before["unfolds"], "aliases_added": aliased,
            "samples": samples(store, added)}


def samples(store, added: list[str], each: int = 2) -> list[str]:
    """A few added paths at every depth, with their display names."""
    by_depth: dict[int, list[str]] = {}
    for n in added:
        node = store.get(n)
        if node is not None:
            by_depth.setdefault(node.depth, []).append(n)
    out = []
    for depth in sorted(by_depth):
        for n in by_depth[depth][:each]:
            out.append(f"depth {depth}: {path_of(store, n)}  [{store.get(n).label}]")
    return out
