"""The college programmes Explore's Sports rail may offer to anybody
(12.1.26 packet, the owner: "major College sports leagues for football and
basketball (SEC, Big 10, Big 12, ACC)").

A college game reaches the rail's popular and coming-up cards only when one
side is in one of these four conferences; a followed team's game is always
the listener's own, whatever its conference. Membership is the 2026-27
season's (Notre Dame is in the ACC for basketball and an independent in
football; it is kept, as the owner's "major" plainly includes it).

A side is matched on its whole name as BALLDONTLIE says it, school then
nickname ("Duke Blue Devils"): the school by any of its usual names, and the
nickname, both required - "Miami" alone is two schools, and "Bruins" alone is
not UCLA. No network, no model. Update the table when a conference changes.
"""
from __future__ import annotations

import re

#: conference -> ((school names...), nickname)
CONFERENCES: dict = {
    "SEC": (
        (("alabama",), "crimson tide"),
        (("arkansas",), "razorbacks"),
        (("auburn",), "tigers"),
        (("florida",), "gators"),
        (("georgia",), "bulldogs"),
        (("kentucky",), "wildcats"),
        (("lsu", "louisiana state"), "tigers"),
        (("mississippi state", "mississippi st"), "bulldogs"),
        (("missouri",), "tigers"),
        (("oklahoma",), "sooners"),
        (("ole miss", "mississippi"), "rebels"),
        (("south carolina",), "gamecocks"),
        (("tennessee",), "volunteers"),
        (("texas",), "longhorns"),
        (("texas a&m", "texas a and m", "texas am"), "aggies"),
        (("vanderbilt",), "commodores"),
    ),
    "Big Ten": (
        (("illinois",), "fighting illini"),
        (("indiana",), "hoosiers"),
        (("iowa",), "hawkeyes"),
        (("maryland",), "terrapins"),
        (("michigan",), "wolverines"),
        (("michigan state", "michigan st"), "spartans"),
        (("minnesota",), "golden gophers"),
        (("nebraska",), "cornhuskers"),
        (("northwestern",), "wildcats"),
        (("ohio state", "ohio st"), "buckeyes"),
        (("oregon",), "ducks"),
        (("penn state", "penn st"), "nittany lions"),
        (("purdue",), "boilermakers"),
        (("rutgers",), "scarlet knights"),
        (("ucla",), "bruins"),
        (("usc", "southern california", "southern cal"), "trojans"),
        (("washington",), "huskies"),
        (("wisconsin",), "badgers"),
    ),
    "Big 12": (
        (("arizona",), "wildcats"),
        (("arizona state", "arizona st"), "sun devils"),
        (("baylor",), "bears"),
        (("byu", "brigham young"), "cougars"),
        (("cincinnati",), "bearcats"),
        (("colorado",), "buffaloes"),
        (("houston",), "cougars"),
        (("iowa state", "iowa st"), "cyclones"),
        (("kansas",), "jayhawks"),
        (("kansas state", "kansas st"), "wildcats"),
        (("oklahoma state", "oklahoma st"), "cowboys"),
        (("tcu", "texas christian"), "horned frogs"),
        (("texas tech",), "red raiders"),
        (("ucf", "central florida"), "knights"),
        (("utah",), "utes"),
        (("west virginia",), "mountaineers"),
    ),
    "ACC": (
        (("boston college",), "eagles"),
        (("california", "cal"), "golden bears"),
        (("clemson",), "tigers"),
        (("duke",), "blue devils"),
        (("florida state", "florida st"), "seminoles"),
        (("georgia tech",), "yellow jackets"),
        (("louisville",), "cardinals"),
        (("miami", "miami (fl)", "miami fl", "miami florida"), "hurricanes"),
        (("nc state", "north carolina state", "n.c. state"), "wolfpack"),
        (("north carolina",), "tar heels"),
        (("notre dame",), "fighting irish"),
        (("pittsburgh", "pitt"), "panthers"),
        (("smu", "southern methodist"), "mustangs"),
        (("stanford",), "cardinal"),
        (("syracuse",), "orange"),
        (("virginia",), "cavaliers"),
        (("virginia tech",), "hokies"),
        (("wake forest",), "demon deacons"),
    ),
}


def _fold(name: str) -> str:
    """Letters and digits only, as `topics._name_key` folds a name: "Texas
    A&M Aggies" and "texas a m aggies" are one team."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(name or "").lower().replace("'", "")).split())


_NAMES: dict = {}


def _names() -> dict:
    if not _NAMES:
        for conference, schools in CONFERENCES.items():
            for aliases, nickname in schools:
                for school in aliases:
                    _NAMES[_fold(f"{school} {nickname}")] = conference
    return _NAMES


def conference_of(team: str) -> str:
    """The power conference a side's whole name belongs to, "" for any
    other (a smaller conference, a school named without its nickname)."""
    return _names().get(_fold(team), "")


def has_power_side(*teams: str) -> bool:
    """Whether either side of a game is in the SEC, Big Ten, Big 12 or ACC."""
    return any(conference_of(t) for t in teams)


def teams() -> list:
    """`[(full name, conference)]`, one per school by its first name
    ("Duke Blue Devils", "ACC"): what the team search offers to star."""
    return [(f"{aliases[0]} {nickname}", conference)
            for conference, schools in CONFERENCES.items()
            for aliases, nickname in schools]


def display(name: str) -> str:
    """"lsu tigers" -> "LSU Tigers", "texas a&m aggies" -> "Texas A&M Aggies"."""
    short = {"lsu", "ucla", "usc", "byu", "tcu", "ucf", "smu", "nc"}
    words = []
    for w in str(name or "").split():
        words.append(w.upper() if w in short or "&" in w else w.capitalize())
    return " ".join(words)
