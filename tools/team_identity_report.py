"""How many kept episodes wear, or are filed under, the wrong team (docs/team-identity-audit.md).

    python tools/team_identity_report.py                 # the newest 2000 kept episodes
    python tools/team_identity_report.py --limit 500 --show 40

The baseline the team identity plan is measured against, counted where the
episodes are: run it on production. **Read only and free** - no model, no
provider, no write: a picture is never stored with an episode, it is chosen
each time one is drawn (`thumbnails.pick_for_player`), so what this prints is
what a listener sees today.

An episode is:

* `shared`  - its words hold a team nickname that more than one team has;
* `wrong`   - it is a college episode (its category, or a school named with
  its nickname) and its picture is a professional team the words never name in
  full: "California Golden Bears" wearing the Chicago Bears;
* `check`   - its picture is a professional team named only by a shared
  nickname, with nothing saying college. Right or wrong, nothing here knows:
  read it;
* `tagged`  - a college episode whose words also tag it with a professional
  team, which is what reaches that team's followers.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PRO_LEAGUES = frozenset({"nfl", "nba", "wnba", "mlb", "nhl"})


def _padded(text: str) -> str:
    import categories

    return f" {categories.normalise(text)} "


def school_phrases() -> frozenset:
    """Every school with its nickname ("california golden bears"), and each
    nickname of two words or more, which is the school's alone."""
    import categories
    import college_conferences as cc

    out = set()
    for school in cc.all_schools():
        nickname = categories.normalise(cc.nickname(school) or "")
        if not nickname:
            continue
        if " " in nickname:
            out.add(nickname)
        for name in cc.names_of(school):
            out.add(f"{categories.normalise(name)} {nickname}")
    return frozenset(out)


def shared_words() -> frozenset:
    """The nicknames more than one team has: the repo's derived list and the
    last word of every Division I school's."""
    import category_seed
    import college_conferences as cc

    pro = {full.split()[-1] for full in category_seed.all_teams()}
    college = {cc.nickname(s).split()[-1].lower() for s in cc.all_schools()
               if cc.nickname(s)}
    return frozenset(category_seed.shared_nicknames() | (pro & college))


def look(query: str, title: str, node: str, tree, schools, shared) -> dict:
    """One episode's verdict: `{"shared", "wrong", "check", "tagged",
    "picture"}`. `node` is the category it is filed under, or ""."""
    import thumbnails
    import topics
    from cache import normalize_query

    text = f"{query} {title}".strip()
    words = _padded(text)

    def pro_team(n: str) -> bool:
        above = tree.ancestors(n) if n else ()
        return bool(PRO_LEAGUES & set(above))

    chain = {node, *tree.ancestors(node)} if node else set()
    college = ("college sports" in chain or any(c.startswith("college ") for c in chain)
               or any(f" {p} " in words for p in schools))
    found = thumbnails.pick_for_player(text, key=normalize_query(query),
                                       category=node) or {}
    picture = found.get("node", "")
    named = f" {picture} " in words
    misnamed = pro_team(picture) and not named and picture != node
    holds = any(f" {w} " in words for w in shared)
    tags = [t for t in topics.tags_for_text(text)
            if pro_team(t) and f" {t} " not in words]
    return {"shared": holds, "wrong": misnamed and college,
            "check": misnamed and not college and holds,
            "tagged": tags if college else [], "picture": picture}


def report(rows, tree, show: int = 20) -> dict:
    """Counts over `cache.recent` rows, and the first `show` of each kind."""
    import stories
    import topics

    schools, shared = school_phrases(), shared_words()
    out = {"episodes": 0, "sports": 0, "shared": 0, "wrong": [], "check": [],
           "tagged": []}
    for row in rows:
        out["episodes"] += 1
        query, title = row.get("query") or "", row.get("title") or ""
        node = row.get("category_node") or ""
        if not node or (node not in topics.FACETS and tree.get(node) is None):
            node = stories.resolve_category(row.get("category") or "")
        got = look(query, title, node, tree, schools, shared)
        sporty = (node == "sports" or "sports" in tree.ancestors(node) if node
                  else "sports" in topics.picture_facets(f"{query} {title}"))
        if not sporty:
            continue
        out["sports"] += 1
        out["shared"] += got["shared"]
        line = (title or query, node or "(none)", got["picture"])
        for kind in ("wrong", "check"):
            if got[kind]:
                out[kind].append(line)
        if got["tagged"]:
            out["tagged"].append((title or query, node or "(none)",
                                  ", ".join(got["tagged"])))
    out["show"] = show
    return out


def print_report(out: dict) -> None:
    print(f"{out['episodes']} kept episodes, {out['sports']} about sport, "
          f"{out['shared']} of those holding a nickname teams share")
    heads = {"wrong": "college episodes wearing a professional team",
             "check": "wearing a team named only by a shared nickname - read these",
             "tagged": "college episodes tagged with a professional team"}
    for kind, head in heads.items():
        print(f"\n{len(out[kind])} {head}")
        for title, node, what in out[kind][:out["show"]]:
            print(f"    {title[:70]:<70}  filed: {node:<22}  {what}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument("--show", type=int, default=20)
    args = parser.parse_args(argv)

    import cache as cache_mod
    import topics

    rows = cache_mod.SqliteScriptCache().recent(args.limit)
    print_report(report(rows, topics.category_tree(), args.show))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
