"""The tree's health checks, against the live tree (§826; the handoff's
OPERATING-RULES section 9, `scripts/validate.py` ported).

Two kinds. **Blocking** checks say the tree is wrong - two names for one
subject, a node with no parent, a node too deep, a stored depth that
disagrees with its position, an alias that is also a node. **Reports** are
judgment calls for the owner - a parent with one child, a top-level
category grown too wide, a category gone quiet, candidates left waiting.

Until the migration in `docs/fam-categories-handoff/` runs, the live tree
fails several of these: that is the audit's finding, shown rather than
hidden. `check(store)` never raises and never changes anything.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

import categories
import category_resolve

log = logging.getLogger(__name__)

#: First-level categories one top-level category may hold before a report.
WIDTH = 15
WIDTH_SPORTS = 25
#: A candidate older than this, undecided, is reported.
CANDIDATE_DAYS = 30
#: Days with no episode before a category is reported dormant.
DORMANT_DAYS = 90


def check(store, counts: Optional[dict] = None,
          now: Optional[float] = None) -> dict:
    """Every check, each as {name, blocking, ok, found: [...]}. `counts` is
    kept episodes per node (`ScriptCache.node_counts`) for the dormancy
    report; without it that report is skipped."""
    from config import settings
    import topics

    now = time.time() if now is None else now
    nodes = store.nodes()
    facets = set(topics.FACETS)
    out = []

    def add(name: str, blocking: bool, found: list) -> None:
        out.append({"name": name, "blocking": blocking, "ok": not found,
                    "found": found[:200], "count": len(found)})

    # Blocking.
    add("two names for one subject (plural, spelling, word order)", True,
        [" = ".join(g) for g in store.duplicates()])
    # §833: a seed alias whose phrase the owner has since made a node of is
    # shadowed, not a second name - `reload` already reads the node, the
    # seed is a floor and the owner's tree is above it.
    aliases = {p: t for p, t in categories._seed_aliases().items()
               if getattr(nodes.get(categories.normalise(p)), "source", "")
               != categories.SOURCE_OWNER}
    aliases.update({p: t for p, (a, t) in getattr(store, "_owner", {}).items()
                    if a == "merged" and t})
    add("an alias that is also a category", True,
        sorted(categories.normalise(p) for p in aliases
               if categories.normalise(p) in nodes))
    add("a category whose parent is missing", True,
        sorted(n.id for n in nodes.values()
               if n.parent_id not in facets and n.parent_id not in nodes))
    computed = {}
    for n in nodes.values():
        # `ancestors` ends at the top-level category, which is depth 0.
        computed[n.id] = len(store.ancestors(n.id))
    add(f"deeper than {settings.categories_max_depth} levels", True,
        sorted(f"{nid} ({d})" for nid, d in computed.items()
               if d > settings.categories_max_depth))
    add("stored depth disagrees with its position", True,
        sorted(f"{nid} (stored {nodes[nid].depth}, is {d})"
               for nid, d in computed.items() if int(nodes[nid].depth) != d))

    # Reports.
    children: dict[str, list[str]] = {}
    for n in nodes.values():
        children.setdefault(n.parent_id, []).append(n.id)
    add("probably two names for one subject (a filler word apart)", False,
        [" ~ ".join(g) for g in store.duplicates(loose=True)
         if g not in store.duplicates()])
    add("a parent with exactly one category under it", False,
        sorted(f"{p} > {kids[0]}" for p, kids in children.items()
               if len(kids) == 1 and p not in facets))
    add("a top-level category grown too wide", False,
        sorted(f"{f} ({len(children.get(f, []))})" for f in facets
               if len(children.get(f, [])) > (WIDTH_SPORTS if f == "sports"
                                              else WIDTH)))
    if counts is not None:
        below: dict[str, int] = {}
        for nid in nodes:
            made = int(counts.get(nid, 0))
            if made:
                for up in [nid] + list(store.ancestors(nid)):
                    below[up] = below.get(up, 0) + made
        add("no episodes and no searchers, quiet for 90 days", False,
            sorted(n.id for n in nodes.values()
                   if not below.get(n.id) and not n.listeners
                   and n.source != categories.SOURCE_SEED
                   and now - float(n.last_seen or n.first_seen) > DORMANT_DAYS * 86400))
    if hasattr(store, "candidates"):
        add(f"candidates waiting more than {CANDIDATE_DAYS} days", False,
            sorted(c["id"] for c in store.candidates(open_only=True)
                   if now - float(c["first_seen"]) > CANDIDATE_DAYS * 86400))
    never = category_resolve.never_standalone()
    add("a subject never offered on its own is a category", True,
        sorted(n for n in nodes if n in never))
    return {"ok": all(c["ok"] for c in out if c["blocking"]),
            "checks": out, "nodes": len(nodes)}
