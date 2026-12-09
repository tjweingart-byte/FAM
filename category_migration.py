"""Stage 3: the category tree moves to the reviewed one (§827).

The handoff (`docs/fam-categories-handoff/`: SPEC.md, the data in `data/`)
replaces the grown tree - 1,081 nodes on 2026-12-09, duplicates, invented
levels, one-story topics - with 392 reviewed topics and teams. The owner
kept the **eight top-level categories** (decision A, 2026-12-09), so the
handoff's eleven are folded back (SPEC 7's fallback): News & Politics is a
topic under `world` and World's own topics sit directly under `world` (a
`world > world` would repeat the root); Entertainment, Lifestyle and Arts &
Culture are topics under `culture`; the other six are the facets.

**Everything is an owner edit** (§585), so nothing needs a second mechanism:

* a topic the tree lacks is added (`added`); one it holds is placed where the
  reviewed tree puts it (`placed`) - so a wipe re-applies the tree
  (`apply_owner`) and nothing that grows it moves them;
* an old node folds into its target (`merged`): its episodes, follows and
  children move, its phrase reads as the target (an alias), and it never
  grows back. **Nothing is deleted outright**: the `merged` row is the
  soft delete and its target the pointer (SPEC 4);
* a name whose intent was guessed (`needs_review`, SPEC 8) moves its
  episodes and follows to the listed target but is **not** an alias
  (`removed`, the target kept as the pointer) - the owner resolves those;
* a removed node's episodes are unfiled (read by the writer's words again,
  §371) and its follows dropped;
* the alias table (`aliases.csv`, reviewed rows only) is loaded as the
  owner's merged phrases;
* the donor's picture moves to the new name when the new name has none
  (no new pictures are painted, §826);
* each node's display name is its label.

`plan` is the dry run: it reads everything and writes nothing. `run` does the
work and then checks SPEC 9's acceptance list; a second run changes nothing.
It refuses to start while the live tree holds a node no map row covers.
"""
from __future__ import annotations

import csv
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Optional

import categories

log = logging.getLogger(__name__)

_HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLE = os.path.join(_HERE, "docs", "fam-categories-handoff", "data")
MAPS = ("migration-map.csv", "migration-map-2026-12-09.csv")
VERSION = "2026-12-08"

#: What a folded category becomes under the eight (SPEC 7's fallback).
#: None: its topics sit directly under the facet.
FOLD = {"news politics": "world", "world": None,
        "entertainment": "culture", "lifestyle": "culture",
        "arts culture": "culture"}


@dataclass
class Target:
    key: str
    parent: str
    name: str
    kind: str
    depth: int


@dataclass
class Bundle:
    nodes: dict = field(default_factory=dict)       # key -> Target
    order: list = field(default_factory=list)       # keys, parents first
    where: dict = field(default_factory=dict)       # old node -> target key or ""
    held: set = field(default_factory=set)          # old nodes needing review
    donors: dict = field(default_factory=dict)      # target key -> donor old node
    aliases: dict = field(default_factory=dict)     # phrase -> target key
    held_aliases: list = field(default_factory=list)


def _facets() -> frozenset:
    import topics
    return frozenset(topics.FACETS)


def _resolve_category(key: str) -> str:
    """Where a handoff category lands under the eight: a facet, or a node."""
    if key in FOLD:
        return FOLD[key] or "world"
    if key in _facets():
        return key
    raise ValueError(f"the handoff's category '{key}' is not one of the eight")


def load(path: str = BUNDLE) -> Bundle:
    """The reviewed tree folded to eight, the map and the aliases."""
    facets = _facets()
    with open(os.path.join(path, "categories-tree.json"), encoding="utf-8") as f:
        tree = json.load(f)
    out = Bundle()

    def walk(node: dict, parent: str) -> None:
        key = node["key"]
        target = Target(key, parent, node.get("name") or key,
                        node.get("kind") or "topic", 0)
        out.nodes[key] = target
        out.order.append(key)
        for child in node.get("children") or ():
            walk(child, key)

    for cat in tree["categories"]:
        key = cat["key"]
        if key in FOLD and FOLD[key]:
            facet = FOLD[key]
            out.nodes[key] = Target(key, facet, cat.get("name") or key,
                                    "topic", 0)
            out.order.append(key)
            under = key
        else:
            under = _resolve_category(key)
        for child in cat.get("children") or ():
            walk(child, under)
    # Depth from position, facet 0.
    for key in out.order:
        t = out.nodes[key]
        t.depth = 1 if t.parent in facets else out.nodes[t.parent].depth + 1

    for name in MAPS:
        p = os.path.join(path, name)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                old = categories.normalise(row["old_node"])
                action = row["action"].strip()
                if action == "remove":
                    out.where[old] = ""
                else:
                    new = categories.normalise(row["new_node"])
                    out.where[old] = (new if new in out.nodes
                                      else _resolve_category(new))
                if row.get("needs_review", "").strip() == "yes" and action != "remove":
                    out.held.add(old)
                if row.get("id_donor", "").strip() == "yes" and action != "remove":
                    out.donors[out.where[old]] = old
    with open(os.path.join(path, "aliases.csv"), encoding="utf-8") as f:
        ids = _ids(path)
        for row in csv.DictReader(f):
            phrase = categories.normalise(row["alias"])
            key = ids.get(row["node_id"].strip())
            if key is None:
                cat = row["node_id"].split("/")[0]
                key = _resolve_category(cat.replace("-", " "))
            if row.get("needs_review", "").strip() == "yes":
                out.held_aliases.append(phrase)
            elif phrase and phrase != key:
                out.aliases[phrase] = key
    return out


def _ids(path: str) -> dict:
    """The handoff's slug ids -> node keys."""
    with open(os.path.join(path, "categories-tree.json"), encoding="utf-8") as f:
        tree = json.load(f)
    out = {}

    def walk(node: dict) -> None:
        out[node["id"]] = node["key"]
        for child in node.get("children") or ():
            walk(child)
    for cat in tree["categories"]:
        if cat["key"] in FOLD and FOLD[cat["key"]]:
            out[cat["id"]] = cat["key"]
        for child in cat.get("children") or ():
            walk(child)
    return out


# --------------------------------------------------------------------------
# The plan
# --------------------------------------------------------------------------

def _follows(prefs) -> dict:
    """user_id -> followed categories, from the preferences store."""
    if prefs is None or not hasattr(prefs, "all_categories"):
        return {}
    return prefs.all_categories()


def _remap(followed: tuple, b: Bundle, live: dict,
           keep: frozenset = frozenset()) -> tuple:
    out: list = []
    for node in followed:
        if node in b.where and node not in keep:
            node = b.where[node]
        if node and node not in out:
            out.append(node)
    return tuple(out)


def _added_since(store, path: str = BUNDLE) -> frozenset:
    """Nodes the owner added that the reviewed tree does not hold (§833's
    batches, an add on /admin): theirs, so a run here never folds, removes
    or counts them - not even a phrase the map once folded (`netflix`)."""
    b_nodes = set(load(path).nodes) if os.path.isdir(path) else set()
    return frozenset(n for n, (action, _) in store.owner_decisions().items()
                     if action == "added" and n not in b_nodes)


def _outside_additions(store, path: str = BUNDLE) -> dict:
    """The live tree without the owner's later additions."""
    added = _added_since(store, path)
    return {n: node for n, node in store.nodes().items() if n not in added}


def plan(store, cache=None, prefs=None, path: str = BUNDLE) -> dict:
    """What a run would do, and what stops it. Writes nothing."""
    b = load(path)
    facets = _facets()
    live = _outside_additions(store, path)
    added = _added_since(store, path)
    unmapped = sorted(n for n in live if n not in b.where and n not in b.nodes)
    creates = [k for k in b.order if k not in live]
    moves = [k for k in b.order if k in live and live[k].parent_id != b.nodes[k].parent]
    folds = sorted(n for n in live if n in b.where and n not in b.nodes
                   and b.where[n])
    removes = sorted(n for n in live if b.where.get(n, None) == "" and n not in b.nodes)
    held = sorted(n for n in folds if n in b.held)
    episodes = {"moved": 0, "unfiled": 0}
    if cache is not None and hasattr(cache, "keys_with_node"):
        for n in folds:
            episodes["moved"] += len(cache.keys_with_node(n))
        for n in removes:
            episodes["unfiled"] += len(cache.keys_with_node(n))
    follows = {"rows": 0, "before": 0, "after": 0, "changed": 0}
    for user, followed in _follows(prefs).items():
        after = _remap(followed, b, live, added)
        follows["rows"] += 1
        follows["before"] += len(followed)
        follows["after"] += len(after)
        follows["changed"] += int(after != tuple(followed))
    owner = getattr(store, "owner_decisions", dict)()
    # Phrases still to load as aliases: an old node folding into its target
    # becomes one by the fold itself.
    aliases = sum(1 for p, k in b.aliases.items()
                  if p not in b.nodes and p not in live and k in b.nodes
                  and owner.get(p, ("",))[0] not in ("merged", "removed", "added"))
    return {
        "version": VERSION, "top_level": sorted(facets),
        "target_nodes": len(b.nodes), "live_nodes": len(live),
        "unmapped": unmapped, "ready": not unmapped,
        "create": len(creates), "move": len(moves), "fold": len(folds),
        "remove": len(removes), "held_for_review": held,
        "held_aliases": sorted(b.held_aliases),
        "episodes": episodes, "follows": follows, "aliases_to_load": aliases,
        "done": done(store),
        "examples": {"create": creates[:12], "move": moves[:12],
                     "fold": [f"{n} -> {b.where[n]}" for n in folds[:12]],
                     "remove": removes[:12]},
    }


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------

def done(store) -> float:
    """When the migration ran here, or 0."""
    try:
        row = store._conn().execute(
            "SELECT at FROM category_migrations WHERE id = ?",
            (VERSION,)).fetchone()
        return float(row[0]) if row else 0.0
    except Exception:  # noqa: BLE001 - not yet: the table comes with the run
        return 0.0


def _mark(store, report: dict) -> None:
    conn = store._conn()
    conn.execute("CREATE TABLE IF NOT EXISTS category_migrations ("
                 " id TEXT PRIMARY KEY, at REAL NOT NULL,"
                 " report TEXT NOT NULL DEFAULT '')")
    conn.execute("INSERT INTO category_migrations (id, at, report) VALUES (?, ?, ?)"
                 " ON CONFLICT(id) DO UPDATE SET report = excluded.report",
                 (VERSION, time.time(), json.dumps(report)[:20000]))


def run(store, cache=None, prefs=None, thumbs=None, path: str = BUNDLE) -> dict:
    """Move the live tree to the reviewed one. Idempotent; refuses while a
    live node has no map row. Raises ValueError with the reason."""
    b = load(path)
    before = plan(store, cache, prefs, path)
    if before["unmapped"]:
        raise ValueError(
            f"{len(before['unmapped'])} categories in the tree have no row in the "
            "migration map: " + ", ".join(before["unmapped"][:20]))
    reason = f"the reviewed tree, {VERSION}"
    facets = _facets()
    report = {"created": 0, "placed": 0, "folded": 0, "held": 0, "removed": 0,
              "episodes_moved": 0, "episodes_unfiled": 0, "aliases": 0,
              "pictures_moved": 0, "follows_deduplicated": 0, "labels": 0}

    # 1. Every reviewed node exists and stands where the reviewed tree puts
    #    it, parents first. Nothing may still be reparented after this.
    for key in b.order:
        t = b.nodes[key]
        node = store.get(key)
        if node is None:
            store.owner_add(key, t.parent, reason)
            report["created"] += 1
        else:
            owner = store.owner_decisions().get(key, ("", ""))
            if node.parent_id != t.parent or owner[0] not in ("added", "placed") \
                    or owner[1] != t.parent:
                store.owner_move(key, t.parent, reason)
                report["placed"] += 1

    # 2. Old nodes fold into their targets, deepest first; their episodes go
    #    first so the boot repair (§600) finds nothing left to move. The
    #    owner's later additions (§833) are theirs and stay.
    live = _outside_additions(store, path)
    added = _added_since(store, path)
    old = [n for n in live if n not in b.nodes and n in b.where]
    old.sort(key=lambda n: (-store.depth_of(n), n))
    for n in old:
        target = b.where[n]
        if cache is not None and hasattr(cache, "keys_with_node"):
            for key in cache.keys_with_node(n):
                if cache.set_category_node(key, target):
                    report["episodes_moved" if target else "episodes_unfiled"] += 1
        if target:
            store.owner_remove(n, into=target, reason=reason)
            if n in b.held:
                # Moved, but not an alias until the owner confirms (SPEC 8).
                store._record(n, "removed", target, "needs review: " + reason)
                report["held"] += 1
            else:
                report["folded"] += 1
        else:
            store.owner_remove(n, reason=reason)
            report["removed"] += 1

    # 3. The alias table, as the owner's merged phrases; one reload.
    owner = store.owner_decisions()
    for phrase, key in b.aliases.items():
        if (phrase in b.nodes or phrase in facets or store.get(phrase) is not None
                or owner.get(phrase, ("",))[0] in ("merged", "removed", "added")):
            continue
        if key not in b.nodes:
            continue  # an alias onto a top-level category: the label finds it
        store._record(phrase, "merged", key, reason)
        report["aliases"] += 1
    store.reload()

    # 4. Display names.
    for key, t in b.nodes.items():
        node = store.get(key)
        if node is not None and node.label != t.name and store.set_label(key, t.name):
            report["labels"] += 1
    store.reload()

    # 5. Follows: each to its target, one follow kept where two met.
    if prefs is not None and hasattr(prefs, "all_categories"):
        for user, followed in prefs.all_categories().items():
            after = _remap(followed, b, live, added)
            if after != tuple(followed):
                deduped = len([f for f in followed if b.where.get(f, f)]) - len(after)
                report["follows_deduplicated"] += max(0, deduped)
                prefs.set_categories_raw(user, after)

    # 6. Pictures: the donor's moves to its new name when that has none.
    if thumbs is not None and hasattr(thumbs, "rename"):
        for key, donor in b.donors.items():
            if donor != key and key in b.nodes and thumbs.rename(donor, key):
                report["pictures_moved"] += 1

    report["checks"] = verify(store, cache, prefs, path)
    _mark(store, report)
    return report


def verify(store, cache=None, prefs=None, path: str = BUNDLE) -> dict:
    """SPEC 9's acceptance checks that can be read from here."""
    from config import settings

    b = load(path)
    live = _outside_additions(store, path)
    facets = _facets()
    owner = store.owner_decisions()
    out = {}
    out["every reviewed node is in the tree"] = sorted(k for k in b.nodes if k not in live)
    out["nothing outside the reviewed tree"] = sorted(k for k in live if k not in b.nodes)
    out["each in its reviewed place"] = sorted(
        k for k in b.nodes if k in live and live[k].parent_id != b.nodes[k].parent)
    out["no node deeper than allowed"] = sorted(
        k for k in live if len(store.ancestors(k)) > settings.categories_max_depth)
    out["every old node is merged or removed, none deleted outright"] = sorted(
        n for n in b.where if n not in b.nodes and n not in live
        and owner.get(n, ("",))[0] not in ("merged", "removed", "added"))
    if cache is not None and hasattr(cache, "node_counts"):
        out["no episode filed under a node the tree lacks"] = sorted(
            n for n in cache.node_counts() if n not in live and n not in facets)
    if prefs is not None and hasattr(prefs, "all_categories"):
        out["no follow of a node the tree lacks"] = sorted({
            n for followed in prefs.all_categories().values() for n in followed
            if n not in live and n not in facets})
    return {name: found[:50] for name, found in out.items()}
