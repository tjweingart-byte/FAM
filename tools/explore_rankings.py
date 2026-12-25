"""Print Explore's numbered lists as this machine's databases have them (§999).

    python tools/explore_rankings.py                      Most Played
    python tools/explore_rankings.py --friends brady      what @brady's friends heard
    python tools/explore_rankings.py --list sports        one category
    python tools/explore_rankings.py --all                every main category too

Each place with how many people heard it and how many times, which the app is
never sent. Reads only: no model, no network, nothing written. On the server,
run it where the databases are (Render's shell for the `fam` service); on a
laptop it reads that laptop's own.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def show(appmod, topics, heading: str, viewer: str, which: str) -> None:
    people = None
    if which == appmod.RANKED_FRIENDS:
        people = appmod._listening_shown(appmod.SOCIAL.circle_of(viewer))
    tallies = topics.heard_tallies(appmod.EVENTS, people)
    tallies = topics.heard_as_kept(tallies, appmod._ranked_shelf(viewer, tallies),
                                   appmod._everybodys_listens()[1])
    found = appmod._ranked_list(viewer, which, {})
    print(f"\n{heading} (last {topics.RANKED_WINDOW // 86400} days)")
    if not found["ranked"]:
        print("  nothing: " + {"no_friends": "no friends yet",
                               "no_listens": "nobody has listened to anything"}[found["empty"]])
    for n, row in enumerate(found["ranked"], 1):
        entry = tallies[topics._norm_question(row["query"])]
        days = (time.time() - row["created"]) / 86400
        print(f"  {n:>2}. {row['title'][:64]:<64} {len(entry.users):>3} people"
              f" {entry.listens:>3} listens  made {days:.1f} days ago")
    print(f"      then {len(found['more'])} more, not numbered")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--list", default="most_played", help="most_played, or a category's id")
    ap.add_argument("--friends", metavar="HANDLE", help="what this listener's friends heard")
    ap.add_argument("--all", action="store_true", help="every main category as well")
    args = ap.parse_args()
    import app as appmod
    import topics

    if args.friends:
        viewer = appmod._person_by_handle(args.friends.lstrip("@"))
        if not viewer:
            print(f"Nobody has the handle {args.friends}.")
            return 1
        show(appmod, topics, f"What @{args.friends.lstrip('@')}'s friends are listening to",
             viewer, appmod.RANKED_FRIENDS)
        return 0
    if args.list != appmod.RANKED_MOST_PLAYED and not appmod._category_known(args.list):
        print(f"There is no category called {args.list}.")
        return 1
    show(appmod, topics, "Most Played" if args.list == appmod.RANKED_MOST_PLAYED
         else appmod._category_label(args.list), "", args.list)
    if args.all:
        for facet, label in topics.TAG_LABELS.items():
            show(appmod, topics, label, "", facet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
