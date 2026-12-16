"""College Sports: one picker entry for every school, and the sports each one
plays (the owner, 12.16.26: "From here, you can pick the school you want to
follow. Then the sports that school plays should drop down";
`docs/college-sports/PLAN.md`).

The picker had a circle per college league - College Football, College
Basketball, Women's College Basketball - each opening to the same schools,
and a follow was the school's name alone. Now there is one circle, College
Sports, that opens to the schools by conference, and a school opens to its
own sports. A follow is the pair (school, sport), saved as the topic text
"Alabama softball": the school's name and the sport's, never the nickname
(several schools call their women's sides something else - Lady Vols,
Cowgirls, Rainbow Wahine - so "Tennessee women's basketball" searches better
than "Tennessee Volunteers women's basketball"). A national follow, a sport
with no school, is the sport's `national` name ("College Football").

Two sources, one answer:

* `college_sports.json` - the 2026-27 audit of 152 schools (every FBS
  school, the Big East and four others): which of 14 sports each sponsors,
  and the conference heading it sits under (`picker_group`). It is the only
  list of sports; nothing else may name them.
* `college_conferences` - every other Division I school, by conference (the
  owner 12.14.26: "San Diego State is not in the app"). These were never
  audited, so they offer what the directory knows they play: football, men's
  and women's basketball. The owner chose to keep all of them (12.16.26).

Memory only: no network, no model.
"""
from __future__ import annotations

import functools
import json
import logging
import re
from pathlib import Path
from typing import Iterable, Optional

import college_conferences as _cc

log = logging.getLogger("fam.college_sports")

DATA_PATH = Path(__file__).with_name("college_sports.json")
#: What the one picker circle is called.
LABEL = "College Sports"
#: The leagues the College Sports circle replaces on the picker
#: (`team_logos.LEAGUE_MARKS` keys). Their circles stay in `/api/follow/tree`
#: for the clients already installed (`rule:old-clients`); a client that
#: reads `college` hides them.
REPLACES = ("ncaaf", "ncaab", "ncaaw")
#: A directory league's sport: what an unaudited school is known to play.
_LEAGUE_SPORT = {"ncaaf": "football", "ncaab": "mbb", "ncaaw": "wbb"}
#: The sports the scoreboard reads, to the league it reads them in.
SCORED = {sport: league for league, sport in _LEAGUE_SPORT.items()}
#: An old follow of a school (its name and nickname, from the old league
#: circles) becomes these sports, where the school plays them: the two old
#: circles were football and men's basketball (the owner, 12.16.26).
MIGRATE_TO = ("football", "mbb")


def _slug(name: str) -> str:
    """"Texas A&M" -> "texas-aandm", "St. John's" -> "st-johns": the data
    file's ids, made the same way for a school it does not hold."""
    said = str(name or "").lower().replace("&", "and").replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", said).strip("-")


def _fold(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9&]+", str(text or "").lower()
                               .replace("’", "'").replace("'", "")))


@functools.lru_cache(maxsize=1)
def data() -> dict:
    """The data file, as read. Raises if it is missing: the picker is
    driven by it, and a deploy without it must fail its tests, not ship."""
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=1)
def sports() -> tuple:
    """The sports, in display order, each `{key, label, short, order,
    national, word}`; `word` is how a topic says it ("men's basketball")."""
    out = []
    for s in sorted(data()["sports"], key=lambda s: s["order"]):
        out.append({**s, "word": s["label"].lower()})
    return tuple(out)


def sport(key: str) -> Optional[dict]:
    return next((s for s in sports() if s["key"] == key), None)


def _order(keys: Iterable[str]) -> list:
    rank = {s["key"]: s["order"] for s in sports()}
    return sorted({k for k in keys if k in rank}, key=rank.get)


@functools.lru_cache(maxsize=1)
def schools() -> tuple:
    """Every school, audited and not, in picker order: each `{id, school,
    nickname, display_name, picker_group, sports, audited, names}`.
    `school` is the name a topic is made from; `names` every name search
    finds it by (lower case)."""
    rows: list = []
    seen: set = set()
    for row in data()["schools"]:
        key = _cc.school_of(row["school"]) or row["school"]
        rows.append({
            "id": row["id"], "school": row["school"], "nickname": row["nickname"],
            "display_name": row["display_name"], "picker_group": row["picker_group"],
            "sports": _order(row["sports"]), "audited": True, "directory": key,
            "needs_review": row.get("needs_review", ""),
        })
        seen.add(key)
    for key in _cc.all_schools():
        if key in seen:
            continue
        leagues = _cc.leagues_of_school(key)
        if not leagues:
            continue
        group = _cc.conference_of(key, "ncaab") or _cc.conference_of(key, "ncaaf")
        rows.append({
            "id": _slug(key), "school": key, "nickname": _cc.nickname(key),
            "display_name": _cc.full_name(key), "picker_group": group,
            "sports": _order(_LEAGUE_SPORT[lg] for lg in leagues), "audited": False,
            "directory": key, "needs_review": "",
        })
    for r in rows:
        names = {_fold(r["school"]), _fold(r["display_name"]), _fold(r["nickname"])}
        for n in _cc.names_of(r["directory"]):
            names.add(_fold(n))
            names.add(_fold(f"{n} {r['nickname']}"))
        r["names"] = sorted(n for n in names if n)
    rank = {g: i for i, g in enumerate(group_order(rows))}
    rows.sort(key=lambda r: (rank.get(r["picker_group"], len(rank)), r["school"].lower()))
    return tuple(rows)


def group_order(rows: Optional[Iterable[dict]] = None) -> list:
    """The conference headings in order: the data file's eleven, then every
    other conference as the directory orders basketball's."""
    rows = schools() if rows is None else rows
    order = list(data()["picker_group_order"])
    for c in list(_cc.ORDER.get("ncaab", ())) + list(_cc.ORDER.get("ncaaf", ())):
        if c not in order:
            order.append(c)
    held = {r["picker_group"] for r in rows}
    order += sorted(g for g in held if g not in order)
    return [g for g in order if g in held]


@functools.lru_cache(maxsize=1)
def _by_id() -> dict:
    return {r["id"]: r for r in schools()}


def school(school_id: str) -> Optional[dict]:
    return _by_id().get(school_id)


def topic(school_id: Optional[str], sport_key: str) -> str:
    """The topic a follow is saved as: "Alabama softball", or the sport's
    national name for no school ("College Football"). "" for a sport the
    school does not play - the picker never offers one."""
    s = sport(sport_key)
    if not s:
        return ""
    if not school_id:
        return s["national"]
    row = school(school_id)
    if not row or sport_key not in row["sports"]:
        return ""
    return f"{row['school']} {s['word']}"


@functools.lru_cache(maxsize=1)
def _topics() -> dict:
    """`{folded topic: (school id or None, sport key)}` for every follow the
    picker can make."""
    out: dict = {}
    for s in sports():
        out[_fold(s["national"])] = (None, s["key"])
    for r in schools():
        for k in r["sports"]:
            out[_fold(topic(r["id"], k))] = (r["id"], k)
    return out


def _split(text: str) -> str:
    """The words as `topics` splits them ("men's" is "men s")."""
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


@functools.lru_cache(maxsize=1)
def _topics_split() -> dict:
    return {_split(t): v for t, v in
            ((topic(r["id"], k) or "", (r["id"], k)) for r in schools() for k in r["sports"]) if t}


def parse(text: str) -> Optional[tuple]:
    """`(school id or None, sport key)` for a topic the picker saves, else
    None. "Alabama softball" -> ("alabama", "softball"). Read as typed or as
    `topics` names it ("alabama men s basketball")."""
    return _topics().get(_fold(text)) or _topics_split().get(_split(text))


def scored_side(text: str) -> str:
    """The side the scoreboard names for a followed (school, sport) whose
    games it reads - "Alabama Crimson Tide" for "Alabama football" - else
    "". What keeps a followed school's games on the score strip."""
    found = parse(text)
    if not found or not found[0] or found[1] not in SCORED:
        return ""
    row = school(found[0])
    return _cc.full_name(row["directory"]) if row else ""


def headline_names(text: str) -> list:
    """The other ways a headline names a followed school's sport (§918,
    for the watcher): each of the school's names, with and without its
    nickname, then the sport ("lsu tigers baseball", "louisiana state
    baseball"). [] for anything that is not a school's sport."""
    found = parse(text)
    if not found or not found[0]:
        return []
    row = school(found[0])
    word = sport(found[1])["word"]
    # Men's basketball is "Duke basketball" in a headline as often as not.
    words = (word, "basketball") if found[1] == "mbb" else (word,)
    out = []
    for name in _cc.names_of(row["directory"]):
        for said in (name, f"{name} {row['nickname']}"):
            for w in words:
                phrase = f"{said} {w}"
                if _fold(phrase) != _fold(text) and phrase not in out:
                    out.append(phrase)
    return out


@functools.lru_cache(maxsize=4096)
def said_as(text: str) -> tuple:
    """Every phrase a story about a followed school's sport may say instead
    of the follow itself, for `topics.FamiliarWords` (§918): the watcher's
    `headline_names`, and for football and men's basketball - the two
    sports an old follow of the school meant (`MIGRATE_TO`) - the school's
    side alone ("alabama crimson tide"), as that old follow was matched.
    () for anything that is not a school's sport."""
    return tuple(headline_names(text)) + side_said(text)


@functools.lru_cache(maxsize=4096)
def side_said(text: str) -> tuple:
    """The school's side alone, for a followed football or men's basketball
    (`said_as`); the broadest phrase, so a matcher reads it last."""
    found = parse(text)
    if not found or not found[0] or found[1] not in MIGRATE_TO:
        return ()
    side = _cc.full_name(school(found[0])["directory"])
    return (side,) if side else ()


@functools.lru_cache(maxsize=1)
def _old_follows() -> dict:
    """`{folded name: school id}` for every name an old follow of a school
    was saved as: the school and its nickname, in any of its spellings
    (`college_conferences.mascots`). Never the bare school - "Alabama"
    followed alone may be the state."""
    by_key = {r["directory"]: r["id"] for r in schools()}
    out: dict = {}
    for name, key in _cc.mascots().items():
        if key in by_key:
            out[_fold(name)] = by_key[key]
    for r in schools():
        out[_fold(r["display_name"])] = r["id"]
    return out


@functools.lru_cache(maxsize=1)
def _old_leagues() -> dict:
    """`{folded name: national topic}`: every name an old college league
    circle was followed by ("Men's College Basketball", "NCAA Football") to
    the national follow of its sport, where they differ."""
    import team_logos

    out: dict = {}
    for key in REPLACES:
        national = sport(_LEAGUE_SPORT[key])["national"]
        for label in team_logos.LEAGUE_MARKS.get(key, ("", ()))[1]:
            if _fold(label) != _fold(national):
                out[_fold(label)] = national
        name = team_logos.MARK_NAMES.get(key, "")
        if name and _fold(name) != _fold(national):
            out[_fold(name)] = national
    return out


def replaced_labels() -> list:
    """Every label the replaced league circles go by, lower case: a client
    that draws College Sports hides a circle with one of these."""
    import team_logos

    out = set()
    for key in REPLACES:
        out.update(_fold(lbl) for lbl in team_logos.LEAGUE_MARKS.get(key, ("", ()))[1])
        out.add(_fold(team_logos.MARK_NAMES.get(key, "")))
        out.add(_fold(sport(_LEAGUE_SPORT[key])["national"]))
    return sorted(o for o in out if o)


def migrate_topics(topics: Iterable[str]) -> tuple:
    """`(new topics, moved)`: an old follow of a league circle by another of
    its names ("Men's College Basketball") becomes its national follow
    ("College Basketball"); an old follow of a school ("Alabama Crimson
    Tide") becomes its football and men's basketball where it plays them
    (`MIGRATE_TO`), in its place; anything else is kept as it was. `moved`
    is `[(old, [new...])]`. A second run changes nothing (the new topics are
    not school names). A school that plays neither is kept and logged, never
    dropped."""
    old = _old_follows()
    out: list = []
    moved: list = []
    have = set()

    def put(t: str) -> None:
        if t.lower() not in have:
            have.add(t.lower())
            out.append(t)

    leagues = _old_leagues()
    for t in topics or ():
        national = leagues.get(_fold(t))
        if national:
            put(national)
            moved.append((t, [national]))
            continue
        sid = old.get(_fold(t))
        if not sid:
            put(t)
            continue
        new = [topic(sid, k) for k in MIGRATE_TO if k in school(sid)["sports"]]
        new = [n for n in new if n]
        if not new:
            log.warning("college sports: kept %r, its school plays none of %s", t, MIGRATE_TO)
            put(t)
            continue
        for n in new:
            put(n)
        moved.append((t, new))
    return tuple(out), moved


def unmatched_college(topics: Iterable[str]) -> list:
    """The follows that read as a college side (`followable_teams`) but name
    no school here: logged by the migration, never dropped."""
    try:
        import followable_teams
    except Exception:  # noqa: BLE001
        return []
    known = followable_teams.known()
    old = _old_follows()
    out = []
    for t in topics or ():
        if parse(t) or old.get(_fold(t)):
            continue
        found = known.get(followable_teams.key_of(t))
        if found and found[1] in followable_teams.COLLEGE:
            out.append(t)
    return out


def migrate_store(prefs) -> dict:
    """Run `migrate_topics` over every listener's follows (§918). Safe to
    run twice: the second finds nothing to move. Returns counts and the
    unmatched follows, which are logged and kept."""
    report = {"listeners": 0, "moved": 0, "unmatched": []}
    try:
        everyone = prefs.all_followed()
    except Exception:  # noqa: BLE001
        log.exception("college sports: could not read follows to migrate")
        return report
    for user, _interests, typed in everyone:
        typed = tuple(typed or ())
        if not migrate_topics(typed)[1]:
            for t in unmatched_college(typed):
                log.warning("college sports: %s follows %r, which names no school", user, t)
                report["unmatched"].append(t)
            continue
        # Read again just before writing: the list above was read at boot,
        # and a follow made since must not be overwritten by it.
        try:
            typed = tuple(prefs.get(user).topics or ())
        except Exception:  # noqa: BLE001 - the next boot tries again
            log.exception("college sports: could not re-read %s's follows", user)
            continue
        new, moved = migrate_topics(typed)
        for t in unmatched_college(typed):
            log.warning("college sports: %s follows %r, which names no school", user, t)
            report["unmatched"].append(t)
        if not moved:
            continue
        try:
            prefs.save(user, topics=list(new))
        except Exception:  # noqa: BLE001 - the next boot tries again
            log.exception("college sports: could not migrate %s's follows", user)
            continue
        report["listeners"] += 1
        report["moved"] += len(moved)
    if report["listeners"]:
        log.info("college sports: moved %d school follows for %d listeners",
                 report["moved"], report["listeners"])
    return report


def initials(row: dict) -> str:
    """What a school's circle says until (or instead of) its logo: an
    initialism as it is ("LSU", "UCF"), one word's first three letters
    ("ALA"), else the first letters of up to three words ("TAM"). Two
    schools may share them ("MS"): the name is always beside the circle."""
    name = row["school"]
    bare = name.replace(" ", "")
    if bare.isupper() and len(bare) <= 4:
        return bare
    words = [w for w in re.findall(r"[A-Za-z0-9]+", name) if w.lower() not in ("of", "the", "and")]
    if len(words) == 1:
        return words[0][:3].upper()
    return "".join(w[0] for w in words[:3]).upper()


def follow_block(logo_of=None) -> dict:
    """What `/api/follow/tree` carries as `college` (§918): the circle, the
    sports (with the national topic of each and the word a school's topic
    ends in), and the schools under their conference headings. A client
    makes a school's topic as `school + " " + word` - `topic` here is the
    same rule, and a test holds them together. `logo_of(display name)` is
    the logo address, "" for none."""
    groups: list = []
    index: dict = {}
    for r in schools():
        g = r["picker_group"]
        if g not in index:
            index[g] = {"label": g, "schools": []}
            groups.append(index[g])
        logo = ""
        if logo_of:
            try:
                logo = logo_of(_cc.full_name(r["directory"])) or ""
            except Exception:  # noqa: BLE001 - a logo is never worth a page
                logo = ""
        index[g]["schools"].append({
            "id": r["id"], "school": r["school"], "nickname": r["nickname"],
            "display_name": r["display_name"], "initials": initials(r),
            "sports": list(r["sports"]), "names": r["names"],
            **({"logo": logo} if logo else {}),
        })
    return {
        "label": LABEL,
        "replaces": list(REPLACES),
        "replaces_labels": replaced_labels(),
        "sports": [{"key": s["key"], "label": s["label"], "short": s["short"],
                    "national": s["national"], "word": s["word"]} for s in sports()],
        "groups": groups,
    }
