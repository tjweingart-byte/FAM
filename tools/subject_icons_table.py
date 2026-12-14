"""Every subject the picker can offer, with the drawing `subject_icons` gives it.

    python tools/subject_icons_table.py            # print the table
    python tools/subject_icons_table.py --write    # write it into docs/picker-icons.md

Reads both vocabularies without a database: the seed tree
(`category_seed.rows()`) and the owner's handoff tree with its additions
(`docs/fam-categories-handoff/data/`), each shaped as `/api/follow/tree`
shapes it, then dressed by `subject_icons.dress_follow_tree`. The test
(`tests/test_subject_icons_894.py`) reads the same trees (`trees()`).
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import subject_icons  # noqa: E402

HANDOFF = ROOT / "docs" / "fam-categories-handoff" / "data"
DOC = ROOT / "docs" / "picker-icons.md"
MARK = "<!-- table -->"


def _shape(worlds: dict) -> dict:
    """`{world_id: {subtopic: {"children": {...}}}}` as the follow tree: a
    subtopic's descendants flattened a level at a time, each named `under`
    its parent when that is not the subtopic itself."""
    out = []
    for wid, subs in worlds.items():
        rows = []
        for name, node in subs.items():
            more, level = [], [(name, node)]
            while level:
                nxt = []
                for pname, pnode in level:
                    for cname, cnode in pnode.items():
                        entry = {"label": cname}
                        if pname != name:
                            entry["under"] = pname
                        more.append(entry)
                        nxt.append((cname, cnode))
                level = nxt
            rows.append({"label": name, "more": more})
        out.append({"id": wid, "label": wid, "subtopics": rows})
    return {"worlds": out}


def seed_tree() -> dict:
    import category_seed
    import topics

    worlds: dict = {}
    nodes: dict = {}
    for phrase, parent in category_seed.rows():
        label = topics.follow_label(phrase) if hasattr(topics, "follow_label") else phrase.title()
        if parent in dict(topics.FOLLOW_WORLDS):
            node = worlds.setdefault(parent, {}).setdefault(label, {})
        elif parent in nodes:
            node = nodes[parent].setdefault(label, {})
        else:
            continue
        nodes[phrase] = node
    return _shape(worlds)


def handoff_tree() -> dict:
    data = json.loads((HANDOFF / "categories-tree.json").read_text())
    worlds: dict = {}
    by_key: dict = {}

    def walk(n: dict, into: dict) -> None:
        for c in n.get("children") or ():
            node = into.setdefault(c["name"], {})
            by_key[c["key"]] = node
            walk(c, node)

    for cat in data["categories"]:
        walk(cat, worlds.setdefault(cat.get("legacy_root") or "world", {}))
    with open(HANDOFF / "additions-2026-12-09.csv", newline="") as f:
        for row in csv.DictReader(f):
            parent = by_key.get(row["parent"])
            if parent is not None:
                by_key[row["node"]] = parent.setdefault(row["display_name"], {})
    return _shape(worlds)


def trees() -> dict:
    """Both vocabularies, dressed."""
    return {name: subject_icons.dress_follow_tree(make())
            for name, make in (("seed", seed_tree), ("handoff", handoff_tree))}


def table() -> str:
    lines = []
    for name, tree in trees().items():
        lines.append(f"\n### The {name} tree\n")
        lines.append("| Tab | Subject | Drawing | Under it |")
        lines.append("|---|---|---|---|")
        for w in tree["worlds"]:
            for sub in w["subtopics"]:
                kids = {}
                for m in sub["more"]:
                    kids.setdefault(m["icon"], []).append(m["label"])
                under = "; ".join(f"{g}: {', '.join(v[:6])}{' +%d' % (len(v) - 6) if len(v) > 6 else ''}"
                                  for g, v in kids.items())
                lines.append(f"| {w['id']} | {sub['label']} | `{sub['icon']}` | {under} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    text = table()
    if "--write" in sys.argv:
        doc = DOC.read_text()
        DOC.write_text(doc.split(MARK, 1)[0] + MARK + "\n" + text)
        print(f"wrote {DOC}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
