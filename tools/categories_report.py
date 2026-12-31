"""What the ranking vocabulary has grown into.

    python tools/categories_report.py              # the tree as it stands
    python tools/categories_report.py --tree       # drawn as a tree
    python tools/categories_report.py --dry-run    # what one sweep would mint
    python tools/categories_report.py --json
    python tools/categories_report.py --audit      # how often categorisers agree

`topics.py` ships with eight facets and twenty-nine subtags, all hand-written.
`categories.py` grows the rest from what listeners actually search for, and
the only way to judge whether that is working is to look at it: a vocabulary
full of real subjects is doing its job, and one full of sentence fragments is
ranking on noise.

`--dry-run` is the important one. It runs the promotion pass against this
machine's event log and prints what *would* be minted **without writing
anything and without calling a model**, so a deployment can see what the
sweep is about to do to its vocabulary before it does it. That matters more
here than in most places: a node is shared by every listener, so a bad batch
is a bad batch for everybody at once.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import categories as cat  # noqa: E402
import topics as topics_mod  # noqa: E402
from config import settings  # noqa: E402


def _children(nodes: dict) -> dict[str, list]:
    out: dict[str, list] = {}
    for node in nodes.values():
        out.setdefault(node.parent_id, []).append(node)
    for kids in out.values():
        kids.sort(key=lambda n: (-n.listeners, n.id))
    return out


def draw(store: cat.CategoryStore) -> None:
    """The tree, indented. Roots are the facets plus anything with no parent."""
    nodes = store.nodes()
    kids = _children(nodes)
    roots = sorted(set(kids) - set(nodes))

    def walk(parent: str, depth: int) -> None:
        for node in kids.get(parent, ()):
            mark = "~" if node.degraded else " "
            print(f"  {'  ' * depth}{mark} {node.label}"
                  f"   ({node.listeners} listener(s), {node.source})")
            walk(node.id, depth + 1)

    for root in roots:
        label = topics_mod.TAG_LABELS.get(root, root or "(no parent)")
        print(f"  {label}")
        walk(root, 1)
    print()
    print("  ~ means the node has not been placed by a model - it is where")
    print("    containment or a facet vote put it. See CATEGORIES_PLACE.")


def dry_run(store: cat.CategoryStore, days: int) -> list:
    """What one sweep would mint, writing nothing.

    A real promotion pass against a throwaway copy of the tree, so the
    containment parents it reports are the ones the real sweep would choose.
    Nothing here calls a model: `place` is the only thing that does, and it
    is not run.
    """
    import tempfile

    events = topics_mod.EventStore()
    texts = events.subject_texts(time.time() - days * 86400)
    scratch = cat.CategoryStore(
        os.path.join(tempfile.mkdtemp(), "dry-run.db"))
    for node in store.nodes().values():
        scratch.mint(node.id, node.parent_id, node.source,
                     node.listeners, node.uses, node.first_seen)
    return cat.promote(scratch, texts)


def _pct(rate) -> str:
    return "no data" if rate is None else f"{rate * 100:.0f}%"


def audit(days: int, as_json: bool) -> int:
    """How often FAM's categorisers agree about written episodes (§209)."""
    import category_audit

    found = category_audit.summary(days=days)
    if as_json:
        print(json.dumps(found, indent=2))
        return 0
    print(f"  {found['episodes']} written episode(s) in the last {days} days"
          f"  {found['by_origin']}")
    if not found["episodes"]:
        print("  Nothing logged yet: the audit starts with the first episode"
              " written after §209.")
        return 0
    print(f"  the writer named a category for {found['worded']};"
          f" the tree placed {found['placed']} ({_pct(found['placed_rate'])})")
    print(f"  writer agrees with the composer on the facet:"
          f" {_pct(found['writer_vs_composer'])}"
          f" of {found['with_composer']}")
    print(f"  writer's facet is one the keyword map found:"
          f" {_pct(found['writer_vs_keywords'])}"
          f" of {found['with_keywords']}")
    nando = found.get("nando") or {}
    if nando.get("filed"):
        print()
        print(f"  Nando filed {nando['filed']} (§371): at the request"
              f" {nando['at_the_request']}; after the writer"
              f" {nando['after_the_writer']}; re-filed {_pct(nando['refiled_rate'])};"
              f" node differs from the writer's words on"
              f" {nando['differs_from_writer_words']}")
        for row in nando["refiled"]:
            print(f"    re-filed {row['query'][:50]!r}: {row['request']} ->"
                  f" {row['after']} (writer said {row['words']!r})")
    key = found.get("answer_key") or {}
    if key.get("compared"):
        print()
        print(f"  Nando against the answer key (§381), {key['compared']} graded:"
              f" same node {key['exact']}, on its branch {key['on_branch']},"
              f" wrong {key['wrong']} ({_pct(key['wrong_rate'])} of filed),"
              f" filed nothing {key['filed_nothing']}")
        for pair in key["confusions"]:
            print(f"    filed {pair['filed']:24} truly {pair['truth']:24} {pair['episodes']}")
    try:
        import category_vocabulary
        import topics

        missing = sorted(n for n in topics.category_tree().nodes()
                         if not category_vocabulary.definition(n).get("definition"))
        if missing:
            print()
            print(f"  {len(missing)} nodes have no drafted definition (§387), e.g."
                  f" {', '.join(missing[:8])}; draft them for review with"
                  " `AGENTS=1 CATEGORIZER=1 python tools/draft_category_vocabulary.py`")
    except Exception:  # noqa: BLE001 - a report line, never the report
        pass
    try:
        from agents import memory

        memory.build()
        mem = memory.describe()
        print()
        print(f"  Nando's memory (§382): {mem['remembered'] or 0} graded requests and"
              f" examples remembered"
              + ("" if mem["semantic"] else " - no sentence model installed, so none"
                 " is recalled"))
    except Exception:  # noqa: BLE001 - a report line, never the report
        pass
    if found["composer_to_writer"]:
        print()
        print("  composer -> writer, where they disagree:")
        for pair in found["composer_to_writer"][:12]:
            print(f"    {pair['composer']:14} -> {pair['writer']:14}"
                  f" {pair['episodes']}")
    for name, rows in found["examples"].items():
        if not rows:
            continue
        print()
        print(f"  {name.replace('_', ' ')}:")
        for row in rows:
            rest = ", ".join(f"{k}={v!r}" for k, v in row.items() if k != "query")
            print(f"    {row['query'][:60]!r}  {rest}")
    return 0


def alone_rows(store) -> list[dict]:
    """The everyday-word candidates (§512, §513), most listeners first:
    every one-word node the tree grew (not the seed), and every grown node
    the check leaves out because it holds a `NEVER_ALONE` word, marked
    `silenced`, each with its branch."""
    rows = []

    def branch(node_id, parent_id):
        chain = [node_id] + ([parent_id] + list(store.ancestors(parent_id))
                             if parent_id else [])
        return " > ".join(reversed(chain))

    for node in store.nodes().values():
        if node.source == cat.SOURCE_SEED or len(node.id.split()) != 1:
            continue
        rows.append({"node": node.id, "branch": branch(node.id, node.parent_id),
                     "listeners": node.listeners, "uses": node.uses,
                     "silenced": False})
    for node in store.silenced().values():
        rows.append({"node": node.id, "branch": branch(node.id, node.parent_id),
                     "listeners": node.listeners, "uses": node.uses,
                     "silenced": True})
    rows.sort(key=lambda r: (r["silenced"], -r["listeners"], -r["uses"],
                             r["node"]))
    return rows


def alone(store, as_json: bool = False) -> int:
    rows = alone_rows(store)
    unread = store.unread_aliases()
    if unread and not as_json:
        # §1024: on disk and not read - said here, so nobody wonders why.
        print(f"  {len(unread)} other names not read, because several teams share")
        print("  the nickname: " + ", ".join(sorted(unread)))
        print()
    if as_json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("  No one-word node has grown.")
        return 0
    print("  One-word nodes the tree grew, then the grown phrases left out")
    print("  because they hold a category_seed.NEVER_ALONE word (§513). An")
    print("  everyday word in the first list belongs in NEVER_ALONE (§512);")
    print("  a nickname several teams share is left out too (§895).")
    print()
    for row in rows:
        mark = "  silenced" if row["silenced"] else ""
        print(f"    {row['node']:18} {row['listeners']:>4} listeners"
              f"  {row['branch']}{mark}")
    return 0


def pictures(days: int, as_json: bool) -> int:
    """How the pictures served fitted their episodes (§751): per surface,
    own / borrowed / none, placed and overruled, and how often the player
    gave up a tile's picture. A server's counts reach the store at most
    every `picture_fit.FLUSH_SECONDS`."""
    import time

    import picture_fit

    found = picture_fit.report(since=time.time() - days * 86400)
    if as_json:
        print(json.dumps(found, indent=2))
        return 0
    if not found:
        print(f"  No pictures counted in the last {days} days.")
        return 0
    print(f"  Pictures served, last {days} days (§751)")
    for surface in sorted(found):
        s = found[surface]
        r = s["rates"]
        print(f"  {surface:7} {s['served']:>7}  own {_pct(r['own'])}"
              f"  borrowed {_pct(r['borrowed'])}  none {_pct(r['none'])}"
              f"  placed {_pct(r['placed'])}  overruled {_pct(r['overruled'])}")
        if s["moved"] or s["blanked"]:
            print(f"          repeats moved {s['moved']}, blanked {s['blanked']}")
        if s["kept"] or s["switched"]:
            print(f"          tile picture kept {s['kept']}, switched"
                  f" {s['switched']} ({_pct(r['switched'])})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", action="store_true",
                        help="draw the hierarchy rather than summarise it")
    parser.add_argument("--dry-run", action="store_true",
                        help="what one sweep would mint, writing nothing")
    parser.add_argument("--days", type=int,
                        default=settings.categories_window_days)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--seed", action="store_true",
                        help="apply the starter vocabulary, then report")
    parser.add_argument("--audit", action="store_true",
                        help="how often the writer, the composer and the"
                             " keyword map agree (§209)")
    parser.add_argument("--alone", action="store_true",
                        help="one-word nodes this tree has grown, and the phrases"
                             " NEVER_ALONE leaves out (§512, §513)")
    parser.add_argument("--pictures", action="store_true",
                        help="how the pictures served fitted their episodes"
                             " (§751)")
    args = parser.parse_args()

    if args.pictures:
        return pictures(args.days, args.json)
    if args.audit:
        return audit(args.days, args.json)
    if args.alone:
        return alone(cat.CategoryStore(), args.json)

    store = cat.CategoryStore()
    if args.seed:
        added = cat.apply_seed(store)
        print(f"  seeded {added} starter nodes")
        print()
    report = store.report()
    seeds = cat.seed_report(store)

    if args.json:
        body = {**report, **seeds}
        if args.dry_run:
            body["would_mint"] = [n.as_dict() for n in dry_run(store, args.days)]
        print(json.dumps(body, indent=2))
        return 0

    print(f"{report['path']}")
    state = "growing" if settings.categories else "off (CATEGORIES=0)"
    placed = ("placed by a model" if settings.categories_place
              else "keyless (CATEGORIES_PLACE=0)")
    print(f"  {state}, {placed}")
    print()
    if not report["nodes"]:
        # Four ways to be empty and they are not the same thing. Saying "the
        # vocabulary is not working" here would be a claim about the code made
        # from a fact about a fresh database.
        print("  The tree is empty.")
        # Five ways now, and the new one is the one to say first because it
        # is the only one that is a fault rather than a state: the starter
        # vocabulary is applied at boot, so an empty tree on a server that
        # has started means seeding did not happen.
        print(f"  The starter vocabulary ({seeds['seed_available']} nodes) has"
              " not been applied - this server")
        print("  has not booted since it existed, or seeding failed. Run with"
              " --seed to apply it.")
        print("  Beyond that: nothing swept yet, or fewer than"
              f" {cat.MIN_LISTENERS} different listeners have used any")
        print("  one subject. The hand-written facets and subtags are"
              " unaffected - the feed")
        print("  ranks on those exactly as it did before this existed.")
    else:
        print(f"  {report['nodes']} nodes, {report['max_depth'] + 1} levels deep")
        print(f"  by depth:  {report['by_depth']}")
        print(f"  by source: {report['by_source']}")
        # The line worth reading. A tree that is still all seed is one where
        # either nobody is searching or the sweep has stopped, and those look
        # identical from a node count - which is the same reason `degraded`
        # is printed next to it rather than folded into a single "health".
        print(f"  {seeds['seeded']} declared (the seed),"
              f" {seeds['learned']} learned from listeners")
        if seeds["seeded"] < seeds["seed_available"]:
            print(f"  {seeds['seed_available'] - seeds['seeded']} seed nodes"
                  " are missing - pruned, or never applied")
        print(f"  {report['degraded']} not yet placed by a model")
        if report["full"]:
            print(f"  FULL at {cat.MAX_NODES} nodes - the least used stop"
                  " being refreshed")
        print()
        if args.tree:
            draw(store)

    if args.dry_run:
        print()
        would = dry_run(store, args.days)
        print(f"  one sweep over the last {args.days} days would mint"
              f" {len(would)} node(s):")
        for node in would:
            under = node.parent_id or "(no parent yet)"
            print(f"    {node.label:34} under {under:22}"
                  f" {node.listeners} listener(s)")
        if not would:
            print("    nothing - no phrase has enough different listeners"
                  " behind it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
