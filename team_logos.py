"""Team logos on the score cards (§816).

The owner, 12.8.26: "Add logos to the scorecards on the app. Each team
should have a logo attached to it", over Google's card beside FAM's.
BALLDONTLIE sends no logos; TheSportsDB's premium API has a badge for
nearly every team FAM shows (the four major leagues, the WNBA, the soccer
leagues, Division I college sides), so the owner bought its key.

**A team is looked up once and its logo is FAM's from then on.** The first
time a side is on a card that is sent out (`dress`), it is queued; one
background thread asks TheSportsDB for it, downloads the badge's 100-pixel
copy, and keeps the bytes in the picture store (`image_store`, kind
`logo`: the bucket where there is one, else the row). Every client loads
it from `/api/team-logo/...`, never from TheSportsDB. Nothing a listener
waits on asks anything: until a logo is kept, `dress` returns no address
and the card draws its initials, as every card did before.

**A match is exact or it is nothing.** TheSportsDB's search is loose ("Arsenal"
is also Arsenal Tula) and names a college side by its school alone
("Mercyhurst", where BALLDONTLIE says "Mercyhurst Lakers"). So a result is
taken only in the card's own league (`LEAGUES`: the NBA's Lakers, never a
college's) and only when its name is the side's name, a club's other name
(`followable_teams.same_team`), or for college the side's school. A wrong
logo is worse than initials; a miss is remembered (`NONE_DAYS`) so it is not
asked again every day.

Off without `SPORTSDB_API_KEY` (staging removes it: `spend_guard`). At most
`SPORTSDB_DAILY_LOOKUPS` new teams a day. Every lookup's outcome is counted
in `describe()`, on `/api/health`.
"""
from __future__ import annotations

import hashlib
import logging
import queue
import sqlite3
import threading
import time
from contextlib import closing
from typing import Iterable, Optional
from urllib.parse import quote

import db as store_db
import followable_teams as ft
from config import settings
from paths import data_path

log = logging.getLogger(__name__)

BASE = "https://www.thesportsdb.com/api/v2/json"
#: The badge's 100-pixel copy: sharp in a 22-point circle on a 3x screen.
SIZE = "tiny"
#: A team TheSportsDB has no match for is asked again after this long.
NONE_DAYS = 30
#: A lookup that failed (the network, their server) is retried after this.
FAILED_HOURS = 6
#: The address a kept logo is served at.
URL_PREFIX = "/api/team-logo/"

#: The sweep's league -> (TheSportsDB's sport, its league names). A result
#: in another league is never taken. `None` for the Champions League: its
#: clubs are each in their own country's league.
LEAGUES: dict = {
    "nba": ("Basketball", {"NBA"}),
    "wnba": ("Basketball", {"WNBA"}),
    "nfl": ("American Football", {"NFL"}),
    "mlb": ("Baseball", {"MLB"}),
    "nhl": ("Ice Hockey", {"NHL"}),
    "epl": ("Soccer", {"English Premier League"}),
    "laliga": ("Soccer", {"Spanish La Liga"}),
    "bundesliga": ("Soccer", {"German Bundesliga"}),
    "ucl": ("Soccer", None),
    "ncaab": ("Basketball", {"NCAA Division I Basketball Mens"}),
    "ncaaw": ("Basketball", {"NCAA Division I Basketball Women"}),
    "ncaaf": ("American Football", {"NCAA Division 1", "NCAA Division 1 Football"}),
}
COLLEGE = frozenset({"ncaab", "ncaaw", "ncaaf"})
#: What TheSportsDB adds to a women's college side's name ("Gonzaga Women").
_WOMEN = " women"
#: A side that is not a club's first team, never taken for it.
_NOT_FIRST = frozenset({"u21", "u23", "u19", "youth", "women", "ii", "b", "c", "juvenil",
                        "castilla", "femenino", "wfc"})


def enabled() -> bool:
    return bool(settings.sportsdb_api_key)


def team_key(league: str, name: str) -> str:
    """One team's id in the store and its address: `nba-los-angeles-lakers`."""
    return f"{league}-" + ft.key_of(name).replace(" ", "-")


# --- matching ----------------------------------------------------------------

#: A school TheSportsDB calls something else: what BALLDONTLIE's name gives
#: -> TheSportsDB's names for it. Only names that mean that school.
SCHOOL_NAMES = {"uconn": ("connecticut", "uconn")}


def _norm(name: str) -> str:
    """A name's key with "and" dropped: TheSportsDB says "Alabama A and M"
    where the provider says "Alabama A&M", "Brighton and Hove Albion" where
    it says "Brighton & Hove Albion"."""
    return " ".join(w for w in ft.key_of(name).split() if w != "and")


def _schools(name: str) -> list:
    """A college side's school, as TheSportsDB names the team: "Mercyhurst
    Lakers" -> "mercyhurst", "Alabama Crimson Tide" -> "alabama" (by the
    power conferences' mascots, which `followable_teams._school_of` reads
    but refuses as a bare state), else the name less its last word."""
    key = ft.key_of(name)
    school = ft._MASCOT_SCHOOLS().get(key)  # noqa: SLF001
    if not school:
        words = key.split()
        school = " ".join(words[:-1]) if len(words) > 1 else ""
    if not school:
        return []
    return list(SCHOOL_NAMES.get(school, (school,)))


def pick(rows: Iterable[dict], name: str, league: str) -> Optional[dict]:
    """The one row that is this side, or None. Exact, in its own league."""
    sport, names = LEAGUES.get(league, (None, set()))
    if sport is None:
        return None
    want = _norm(name)
    schools = {_norm(x) for x in _schools(name)} if league in COLLEGE else set()
    for row in rows or ():
        if not isinstance(row, dict) or not row.get("strBadge"):
            continue
        if str(row.get("strSport") or "") != sport:
            continue
        their_league = str(row.get("strLeague") or "")
        if names is not None and their_league not in names:
            continue
        said = _norm(str(row.get("strTeam") or ""))
        if league == "ncaaw" and said.endswith(_WOMEN):
            said = said[:-len(_WOMEN)]
        if names is None:
            # Champions League: a first team in a real league, by any name.
            if their_league.startswith("_") or set(said.split()) & _NOT_FIRST:
                continue
            if said == want or ft.same_team(name, str(row.get("strTeam") or ""), "ucl"):
                return row
            continue
        if said == want or said in schools:
            return row
        if league in ft.SOCCER and ft.same_team(name, str(row.get("strTeam") or ""), league):
            return row
    return None


def _searches(name: str, league: str) -> list:
    """What to ask the search for, best first: the side as said, then (for
    college) its school."""
    out = [" ".join(str(name or "").split()), ft.key_of(name)]
    if league in COLLEGE:
        out.extend(_schools(name))
    if "&" in str(name):
        out.append(str(name).replace("&", "and"))
    seen: list = []
    for said in out:
        if said and said.lower() not in [x.lower() for x in seen]:
            seen.append(said)
    return seen


# --- the store ---------------------------------------------------------------

class LogoStore:
    """`team_logos`: one row a team - what TheSportsDB said and the logo."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = data_path("THUMBNAILS_DB", "thumbnails.db", path)
        self._lock = threading.Lock()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS team_logos ("
                " id TEXT PRIMARY KEY, league TEXT, name TEXT,"
                " status TEXT, sportsdb_id TEXT DEFAULT '', said TEXT DEFAULT '',"
                " image BLOB, version TEXT DEFAULT '', asked_at REAL DEFAULT 0)")

    def _connect(self) -> sqlite3.Connection:
        return store_db.connect(self.path, timeout=10)

    def states(self) -> dict:
        """`{id: (status, version, asked_at)}` for every team asked about."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, status, version, asked_at FROM team_logos").fetchall()
        return {r[0]: (r[1], r[2] or "", float(r[3] or 0.0)) for r in rows}

    def put(self, team_id: str, league: str, name: str, status: str, *,
            sportsdb_id: str = "", said: str = "", image: Optional[bytes] = None,
            version: str = "", now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO team_logos (id, league, name, status, sportsdb_id, said,"
                " image, version, asked_at) VALUES (?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(id) DO UPDATE SET league = excluded.league,"
                " name = excluded.name, status = excluded.status,"
                " sportsdb_id = excluded.sportsdb_id, said = excluded.said,"
                " image = excluded.image, version = excluded.version,"
                " asked_at = excluded.asked_at",
                (team_id, league, name, status, sportsdb_id, said, image, version, now))

    def image(self, team_id: str) -> Optional[bytes]:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT image FROM team_logos WHERE id = ? AND status = 'found'",
                (team_id,)).fetchone()
        if not row or not row[0]:
            return None
        import image_store

        return image_store.resolve_bytes(bytes(row[0]))


_STORE: list = [None]


def store() -> LogoStore:
    if _STORE[0] is None:
        _STORE[0] = LogoStore()
    return _STORE[0]


# --- what the cards are dressed with ------------------------------------------

#: `{id: (status, version, asked_at)}`, read once from the store and kept
#: current by the worker, so `dress` is a dictionary read.
_STATES: dict = {}
_LOADED = [False]
_QUEUE: "queue.Queue[tuple[str, str, str]]" = queue.Queue()
_QUEUED: set = set()
_WORKER: list = [None]
_COUNTS = {"found": 0, "none": 0, "failed": 0, "asked": 0}
#: The same for league marks (§829), kept apart so the teams' counts on
#: `/api/health` stay the score cards' coverage.
_MARK_COUNTS = {"found": 0, "none": 0, "failed": 0, "asked": 0}
_DAY = ["", 0]


def _states() -> dict:
    if not _LOADED[0]:
        try:
            _STATES.update(store().states())
        except Exception:  # noqa: BLE001 - no logos is the old card
            log.exception("team logos: could not read the store")
        _LOADED[0] = True
    return _STATES


def _due(state: Optional[tuple], now: float) -> bool:
    """Whether a team should be asked about (again)."""
    if state is None:
        return True
    status, _version, asked_at = state
    if status == "none":
        return now - asked_at > NONE_DAYS * 86400
    if status == "failed":
        return now - asked_at > FAILED_HOURS * 3600
    return False


def logo_url(name: str, league: str, now: Optional[float] = None) -> str:
    """The address of a side's kept logo, or "" - and, when it has none and
    is due, the side is queued for the worker. Never waits."""
    if not name or league not in LEAGUES:
        return ""
    team_id = team_key(league, name)
    state = _states().get(team_id)
    if state and state[0] == "found":
        return f"{URL_PREFIX}{team_id}.png?v={state[1]}"
    now = time.time() if now is None else now
    if enabled() and _due(state, now) and team_id not in _QUEUED:
        _QUEUED.add(team_id)
        _QUEUE.put((team_id, league, name))
        _start()
    return ""


def dress(items: Iterable[dict], league_keys: dict) -> list:
    """Each game's card with `home_logo` and `away_logo` (§816), "" where no
    logo is kept. `league_keys` reads a card's league label ("NBA",
    "NCAAB") as the sweep's key. A copy: the caller's dicts are shared."""
    out = []
    for item in items or ():
        card = item.get("card") if isinstance(item, dict) else None
        if not card:
            out.append(item)
            continue
        league = league_keys.get(item.get("league") or "", "")
        card = dict(card, home_logo=logo_url(card.get("home") or "", league),
                    away_logo=logo_url(card.get("away") or "", league),
                    # "DAL vs SEA" on top, as Google's card (12.8.26 packet).
                    home_abbr=_abbr(card.get("home") or "", league),
                    away_abbr=_abbr(card.get("away") or "", league))
        out.append(dict(item, card=card))
    return out


def _abbr(name: str, league: str) -> str:
    try:
        import balldontlie_scores

        return balldontlie_scores.team_abbreviation(name, league)
    except Exception:  # noqa: BLE001 - the card draws a short name instead
        return ""


# --- the worker ----------------------------------------------------------------

def _start() -> None:
    if _WORKER[0] is not None and _WORKER[0].is_alive():
        return
    worker = threading.Thread(target=_work, name="team-logos", daemon=True)
    _WORKER[0] = worker
    worker.start()


def _spend(now: float) -> bool:
    """One of today's lookups, or False when they are spent."""
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    if _DAY[0] != day:
        _DAY[0], _DAY[1] = day, 0
    if _DAY[1] >= max(0, int(settings.sportsdb_daily_lookups)):
        return False
    _DAY[1] += 1
    return True


def _work() -> None:
    while True:
        try:
            team_id, league, name = _QUEUE.get(timeout=60)
        except queue.Empty:
            return
        try:
            now = time.time()
            if not _spend(now):
                # Today's lookups are spent: asked again tomorrow, when the
                # card is next sent out.
                _QUEUED.discard(team_id)
                continue
            if league == MARK:
                lookup_league(name, now)
            else:
                lookup(team_id, league, name, now)
        except Exception:  # noqa: BLE001 - one team never stops the rest
            log.exception("team logos: lookup of %s failed", team_id)
        finally:
            _QUEUED.discard(team_id)


def _get(url: str, *, json_body: bool = True):
    import httpx

    headers = {"X-API-KEY": settings.sportsdb_api_key} if json_body else {}
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        response = client.get(url, headers=headers)
        response.raise_for_status()
        return response.json() if json_body else (response.content,
                                                   response.headers.get("content-type", ""))


def lookup(team_id: str, league: str, name: str, now: Optional[float] = None,
           get=None) -> str:
    """Ask TheSportsDB for one side and keep what it said: "found", "none"
    or "failed". `get` stands in for the network in tests."""
    now = time.time() if now is None else now
    get = get or _get
    _COUNTS["asked"] += 1
    row = None
    try:
        for said in _searches(name, league):
            found = get(f"{BASE}/search/team/{quote(said.replace(' ', '_'), safe='')}")
            row = pick((found or {}).get("search") or [], name, league)
            if row:
                break
    except Exception as exc:  # noqa: BLE001
        log.warning("team logos: could not search for %s (%s)", name, exc)
        return _record(team_id, league, name, "failed", now)
    if row is None:
        return _record(team_id, league, name, "none", now)
    try:
        data, mime = get(f"{row['strBadge']}/{SIZE}", json_body=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("team logos: could not download %s's badge (%s)", name, exc)
        return _record(team_id, league, name, "failed", now)
    if not data or not str(mime).startswith("image/"):
        return _record(team_id, league, name, "failed", now)
    import image_store

    kept = image_store.keep_bytes("logo", bytes(data), "image/png")
    version = hashlib.sha256(bytes(data)).hexdigest()[:12]
    return _record(team_id, league, name, "found", now, image=kept, version=version,
                   sportsdb_id=str(row.get("idTeam") or ""), said=str(row.get("strTeam") or ""))


def _record(team_id: str, league: str, name: str, status: str, now: float,
            **kept) -> str:
    try:
        store().put(team_id, league, name, status, now=now, **kept)
    except Exception:  # noqa: BLE001
        log.exception("team logos: could not keep %s", team_id)
        return "failed"
    _states()[team_id] = (status, kept.get("version", ""), now)
    counts = _MARK_COUNTS if league == MARK else _COUNTS
    counts[status] = counts.get(status, 0) + 1
    return status


def image(team_id: str) -> Optional[bytes]:
    """A kept logo's bytes, for `/api/team-logo/`."""
    state = _states().get(team_id)
    if not state or state[0] != "found":
        return None
    return store().image(team_id)


# --- league marks (§829) -------------------------------------------------------
#
# The owner, 12.9.26, over ESPN's Browse page: "the logos of leagues should
# be used in this part of the app for NFL, NBA, etc" - the topic picker and
# the interests on a profile. A league is not matched by name: its
# TheSportsDB id is written here, so there is nothing to guess and nothing a
# person has to approve (a team's logo on an episode is approved,
# `episode_logos`; a league's mark is one fixed row per league). Fetched as
# a team's is - queued when first asked for, one background thread, the
# badge's 200-pixel copy kept in FAM's store and served from
# `/api/team-logo/league-<key>.png`; nothing a listener does reaches
# TheSportsDB.

#: The queue's league for a mark, rather than a team.
MARK = "league"
#: A mark's size: it fills an 84-point circle on the picker.
MARK_SIZE = "small"

#: Our key -> (TheSportsDB's league id, the picker's labels that are this
#: league, lower case). A label is the league itself, never a tournament in
#: it or the sport ("Basketball" is not the NBA; "Super Bowl" is not the NFL).
LEAGUE_MARKS = {
    "nfl": ("4391", ("nfl", "national football league")),
    "nba": ("4387", ("nba", "national basketball association")),
    "mlb": ("4424", ("mlb", "major league baseball")),
    "nhl": ("4380", ("nhl", "national hockey league")),
    "wnba": ("4516", ("wnba",)),
    "ncaaf": ("4479", ("college football", "ncaa football")),
    "ncaab": ("4607", ("college basketball", "ncaa basketball",
                       "mens college basketball", "men's college basketball")),
    "ncaaw": ("5789", ("womens college basketball", "women's college basketball")),
    "epl": ("4328", ("premier league", "english premier league", "epl")),
    "mls": ("4346", ("major league soccer", "mls")),
    "laliga": ("4335", ("la liga", "laliga")),
    "bundesliga": ("4331", ("bundesliga",)),
    "seriea": ("4332", ("serie a",)),
    "ligue1": ("4334", ("ligue 1",)),
    "ucl": ("4480", ("champions league", "uefa champions league")),
    # Only FIFA's own name: a bare "World Cup" may be rugby's or cricket's.
    "worldcup": ("4429", ("fifa world cup", "fifa mens world cup", "fifa men's world cup")),
    "euroleague": ("4546", ("euroleague",)),
    "f1": ("4370", ("formula one", "formula 1", "f1")),
    "nascar": ("4393", ("nascar", "nascar cup series")),
    "indycar": ("4373", ("indycar", "indycar series")),
    "ufc": ("4443", ("ufc",)),
    "pga": ("4425", ("pga tour",)),
    "ipl": ("4460", ("indian premier league", "ipl")),
}
_MARK_LABELS = {label: key for key, (_id, labels) in LEAGUE_MARKS.items()
                for label in labels}


def league_of(label: str) -> str:
    """The league a picker label is (`nfl`), or ""."""
    said = " ".join(str(label or "").lower().replace("\u2019", "'").split())
    return _MARK_LABELS.get(said, "")


def league_logo(key: str, now: Optional[float] = None) -> str:
    """The address of a league's kept mark, or "" - queued when due. Never
    waits."""
    if key not in LEAGUE_MARKS:
        return ""
    mark_id = f"{MARK}-{key}"
    state = _states().get(mark_id)
    if state and state[0] == "found":
        return f"{URL_PREFIX}{mark_id}.png?v={state[1]}"
    now = time.time() if now is None else now
    if enabled() and _due(state, now) and mark_id not in _QUEUED:
        _QUEUED.add(mark_id)
        _QUEUE.put((mark_id, MARK, key))
        _start()
    return ""


def lookup_league(key: str, now: Optional[float] = None, get=None) -> str:
    """Fetch one league's mark by its id: "found", "none" or "failed"."""
    now = time.time() if now is None else now
    get = get or _get
    mark_id = f"{MARK}-{key}"
    league_id = LEAGUE_MARKS[key][0]
    _MARK_COUNTS["asked"] += 1
    try:
        found = get(f"{BASE}/lookup/league/{league_id}")
        rows = (found or {}).get("lookup") or []
        badge = str((rows[0] if rows else {}).get("strBadge") or "")
    except Exception as exc:  # noqa: BLE001
        log.warning("team logos: could not look up league %s (%s)", key, exc)
        return _record(mark_id, MARK, key, "failed", now)
    if not badge:
        return _record(mark_id, MARK, key, "none", now)
    try:
        data, mime = get(f"{badge}/{MARK_SIZE}", json_body=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("team logos: could not download %s's mark (%s)", key, exc)
        return _record(mark_id, MARK, key, "failed", now)
    if not data or not str(mime).startswith("image/"):
        return _record(mark_id, MARK, key, "failed", now)
    import image_store

    kept = image_store.keep_bytes("logo", bytes(data), "image/png")
    version = hashlib.sha256(bytes(data)).hexdigest()[:12]
    return _record(mark_id, MARK, key, "found", now, image=kept, version=version,
                   sportsdb_id=league_id, said=key)


def ground_for(data: bytes) -> str:
    """The ground a mark reads on: "dark" for a white or pale mark (the
    Champions League's star ball), "light" for anything else (the IPL's
    navy, the NHL's black) - by the mean lightness of its opaque pixels.
    "light", the disc every logo in FAM sits on, when it cannot be read."""
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            im = im.convert("RGBA")
            im.thumbnail((48, 48))
            seen = [0.2126 * r + 0.7152 * g + 0.0722 * b
                    for r, g, b, a in im.getdata() if a > 128]
    except Exception:  # noqa: BLE001 - an unreadable mark keeps the usual disc
        return "light"
    if not seen:
        return "light"
    return "dark" if sum(seen) / len(seen) > 200 else "light"


#: `{mark id: (version, ground)}`: each kept mark read once per version.
_GROUNDS: dict = {}


def mark_ground(key: str) -> str:
    """`ground_for` a kept league mark, memoised on its version; "light"
    for one not kept."""
    mark_id = f"{MARK}-{key}"
    state = _states().get(mark_id)
    if not state or state[0] != "found":
        return "light"
    held = _GROUNDS.get(mark_id)
    if held and held[0] == state[1]:
        return held[1]
    try:
        data = store().image(mark_id)
    except Exception:  # noqa: BLE001
        data = None
    ground = ground_for(data) if data else "light"
    _GROUNDS[mark_id] = (state[1], ground)
    return ground


def label_logo(label: str) -> tuple:
    """`(league key, mark address)` for a picker or profile label that is a
    league, else `("", "")`."""
    key = league_of(label)
    return (key, league_logo(key)) if key else ("", "")


def dress_follow_tree(tree: dict) -> dict:
    """`/api/follow/tree` with `league` (our key) on every entry that is a
    league, and `logo` (its mark) where one is kept and the entry carries
    none already. A new dict: the tree is memoised and shared."""
    if not tree:
        return tree

    def dressed(entry: dict) -> dict:
        key, logo = label_logo(entry.get("label", ""))
        if not key:
            return entry
        out = {**entry, "league": key}
        if logo and not entry.get("logo"):
            out["logo"] = logo
            # What the circle is drawn as under it: a pale mark keeps the
            # dark circle, a dark one sits on the light disc.
            out["logo_ground"] = mark_ground(key)
        return out

    worlds = []
    for world in tree.get("worlds") or ():
        subs = []
        for sub in world.get("subtopics") or ():
            subs.append({**dressed(sub), "more": [dressed(m) for m in sub.get("more") or ()]})
        worlds.append({**world, "subtopics": subs})
    return {**tree, "worlds": worlds}


def describe() -> dict:
    """For `/api/health`: whether it is on, and what the lookups found."""
    states = _states() if _LOADED[0] or enabled() else {}
    held, marks = {}, {}
    for team_id, (status, _v, _a) in states.items():
        into = marks if team_id.startswith(MARK + "-") else held
        into[status] = into.get(status, 0) + 1
    return {"enabled": enabled(), "kept": held, "since_boot": dict(_COUNTS),
            "league_marks": {"kept": marks, "since_boot": dict(_MARK_COUNTS)},
            "queued": _QUEUE.qsize(), "today": _DAY[1],
            "daily_limit": int(settings.sportsdb_daily_lookups)}


def forget() -> None:
    """Drop what is held in memory: a test, or a wipe."""
    _STATES.clear()
    _GROUNDS.clear()
    _LOADED[0] = False
    _QUEUED.clear()
    _STORE[0] = None
