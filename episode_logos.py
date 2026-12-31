"""Team logos: the data layer (TEAM_LOGOS.md, PROBLEMS.md §819).

The owner, 12.8: "We want to use the logos of professional and NCAA sports
teams in their thumbnails." The plan is `TEAM_LOGOS.md`; this module is its
first step - the files, matched to our teams and approved by a person. No
surface draws a logo yet.

**Fetched in the background, kept by FAM.** One job reads TheSportsDB's team
list for each league we follow (`LEAGUES`, one request per league) and
downloads a team's badge only when its address changed. The bytes go where
the tile paintings go (`image_store`, kind `logo`): a share card opened a
thousand times never reaches TheSportsDB, a link they change never blanks a
card, and the table below is the list of exactly what FAM publishes. Nothing
a listener does reaches TheSportsDB (`rule:sweep-on-demand`).

**Matched to our teams in code, never guessed.** Our team is the one the
follow stars and the scoreboard already name (`followable_teams.key_of`
over the seed, the power conferences and the provider's catalogue). A
TheSportsDB row is ours only when its name is one of our team's names in
the same league; a team two rows answer, or two teams one row answers, is
`ambiguous`, and a team nothing answers is `missing` - both wait for a
person, who can assign TheSportsDB's id by hand (`assign`). A school is
matched per league, never carried across sports: TheSportsDB names Miami
"Miami (FL)" in football and "Miami" in men's basketball.

**A person approves every logo once.** TheSportsDB's artwork is contributed
by its users: an old crest or another school's mark can arrive (Utah
football's is the retired one). A matched logo is `pending` until approved;
only `live` logos are ever read (`logo_for`). A new file for a live team
(a rebrand) is held beside the live one until approved. `blocked` is the
per-team switch for a takedown: the refresh never touches a blocked row.

Never raises into a caller; no key (staging, tests, a fresh clone) and the
job does nothing and says so.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import sqlite3
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Iterable, Optional

import db as store_db
import image_store
from config import settings
from paths import data_path

log = logging.getLogger(__name__)

BASE = "https://www.thesportsdb.com/api/v2/json"

#: Our league key (the sweep's, `followable_teams.LEAGUES`) -> TheSportsDB's
#: league id. Checked against the live API on 2026-12-08 (TEAM_LOGOS.md).
LEAGUES = {
    "nfl": "4391", "nba": "4387", "mlb": "4424", "nhl": "4380",
    "ncaaf": "4479", "ncaab": "4607", "ncaaw": "5789", "wnba": "4516",
    "epl": "4328", "laliga": "4335", "bundesliga": "4331", "ucl": "4480",
    # Picker-only (COMPANY_LOGOS.md step 1, the owner 2026-12-16): checked
    # against the live API that day. MLS, F1, IndyCar, the NASCAR Cup.
    "mls": "4346", "f1": "4370", "indycar": "4373", "nascar": "4393",
}

#: Leagues whose logos are drawn in the topic picker only, never matched in
#: an episode's words: "Ferrari", "Mercedes", "Audi", "Williams" and
#: "Alpine" are carmakers and surnames long before they are teams, and none
#: of these leagues is a node `for_episode` reads (`LEAGUE_NODES`).
PICKER_ONLY = frozenset({"mls", "f1", "indycar", "nascar"})

def _picker_league(label: str) -> str:
    """The picker-only league a picker label names ("Formula One", "Mls",
    "NASCAR"), by `team_logos.league_of`, the one reading of a league's
    label; "" for any other. A team there is read only in that league:
    "Team Penske" races in IndyCar and in NASCAR."""
    import team_logos

    league = team_logos.league_of(label)
    return league if league in PICKER_ONLY else ""

#: League marks (§842, the owner 12.9: "The new logos for leagues haven't
#: been showing up ... I go into team logos to approve them"): one row per
#: league (`team_logos.LEAGUE_MARKS`) under this group, its key our league
#: key, fetched by the league's own id and approved like any team's badge.
#: Until approved a league's circle keeps its drawing.
MARKS = "leagues"
#: Company logos (§927, `company_logos`): the picker's companies, from
#: Wikimedia Commons, approved here like any badge. Never on an episode.
COMPANIES = "companies"
#: Every group the review page lists and `/api/logo/` serves.
GROUPS = (*LEAGUES, MARKS, COMPANIES)

STATUS_PENDING = "pending"      # matched and stored, waiting for a person
STATUS_LIVE = "live"            # approved: the only status ever read
STATUS_REJECTED = "rejected"    # a person said no to this file
STATUS_BLOCKED = "blocked"      # never shown, never refreshed (a takedown)
STATUS_MISSING = "missing"      # no TheSportsDB row, or no usable badge
STATUS_AMBIGUOUS = "ambiguous"  # several rows could be ours
STATUSES = (STATUS_PENDING, STATUS_LIVE, STATUS_REJECTED, STATUS_BLOCKED,
            STATUS_MISSING, STATUS_AMBIGUOUS)

#: The smallest badge kept, in pixels: TheSportsDB's originals are 512.
MIN_SIDE = 100
#: One request's patience. A background job, so not the listener's
#: `LIVE_TIMEOUT_SECONDS`.
TIMEOUT_SECONDS = 15.0
#: How long a refreshed table stands before the background job reads the
#: lists again. Their artwork changes when a team rebrands, not daily.
REFRESH_DAYS = 7
#: How often the background job asks whether a refresh is due.
CHECK_SECONDS = 6 * 3600.0
#: How long it waits after boot before the first check.
FIRST_SECONDS = 180.0
#: How often a running server re-reads the live map (`PRAGMA data_version`).
RELOAD_SECONDS = 30.0


# --------------------------------------------------------------- our teams --

def _key(name: str) -> str:
    """A name as matching reads it: `followable_teams.key_of`, with "and"
    dropped, because our seed says "Brighton & Hove Albion" and TheSportsDB
    "Brighton and Hove Albion"."""
    import followable_teams

    return " ".join(w for w in followable_teams.key_of(name).split() if w != "and")


#: Other names of our teams as TheSportsDB spells them, where no rule
#: reaches: a nickname written as a number, a city a team has left. Our
#: name -> theirs. Anything else the matcher misses waits on /admin.
ALSO_CALLED = {
    "Philadelphia Sixers": ("Philadelphia 76ers",),
    "Oakland Athletics": ("Athletics", "Sacramento Athletics"),
    "Alaves": ("Deportivo Alaves",),
    # MLS and motorsport (2026-12-16), as TheSportsDB's lists name them.
    "LAFC": ("Los Angeles FC",),
    "New York Red Bulls": ("Red Bull New York",),
    "D.C. United": ("DC United",),
    "Ferrari": ("Scuderia Ferrari HP",),
    "McLaren": ("McLaren Formula 1 Team",),
    "Mercedes": ("Mercedes-AMG PETRONAS Formula One Team",),
    "Red Bull Racing": ("Oracle Red Bull Racing",),
    "Aston Martin": ("Aston Martin Aramco Formula One Team",),
    "Haas": ("MoneyGram Haas F1 Team",),
    "Alpine": ("BWT Alpine Formula One Team",),
    "Audi": ("Audi Revolut F1 Team",),
    "Racing Bulls": ("Visa Cash App Racing Bulls Formula One Team",),
    "Cadillac": ("Cadillac Formula 1 Team",),
    "Williams": ("Williams Racing",),
    "A.J. Foyt Racing": ("A. J. Foyt Enterprises",),
    "Arrow McLaren": ("Arrow McLaren SP",),
    "Chip Ganassi Racing": ("Chip Ganassi Indycar Racing",),
    "Spire Motorsports": ("Spire Sports",),
    "Trackhouse Racing": ("Trackhouse Racing Team",),
}

#: Our name -> theirs where one name means a different entry per league:
#: "Team Penske" is "Team Penske Indycar" in one list and "Team Penske
#: NASCAR" in the other.
ALSO_CALLED_IN = {
    ("indycar", "Team Penske"): ("Team Penske Indycar",),
    ("nascar", "Team Penske"): ("Team Penske NASCAR",),
}


def our_teams() -> dict:
    """`{(league, team key): (name as said, frozenset of name keys)}`: every
    team FAM can follow, with every name it is known by. Memory only.

    - the four major leagues from the tree's seed (`category_seed`), by full
      name, plus the teams `LEFT_TO_GROW` keeps out of the tree;
    - the power-conference schools in all three college leagues, by each of
      their names with and without the nickname (`power_conferences`), and
      every other Division I school in the leagues it plays, the same way
      (`college_conferences`);
    - the WNBA and the soccer clubs from `followable_teams.SEEDED`, with
      each club's other names (`CLUB_NAMES`);
    - whatever else the provider's catalogue holds in memory
      (`followable_teams.known`), by its one name.
    """
    import category_seed
    import college_conferences
    import followable_teams
    import power_conferences

    out: dict = {}

    def add(league: str, name: str, names: Iterable[str] = ()) -> None:
        if league not in LEAGUES or not name:
            return
        key = _key(name)
        if not key:
            return
        said, had = out.get((league, key), (name, frozenset()))
        out[(league, key)] = (said, had | {key} | {_key(n) for n in names if n})

    rosters = (("nfl", category_seed.NFL_TEAMS), ("nba", category_seed.NBA_TEAMS),
               ("mlb", category_seed.MLB_TEAMS), ("nhl", category_seed.NHL_TEAMS))
    for name, node in category_seed.all_teams().items():
        league = next((lg for lg, roster in rosters if node and node in roster), "")
        if not league:
            league = next((lg.lower() for lg, names in
                           category_seed.LEFT_LEAGUE.items() if name in names), "")
        said = " ".join(w if w[:1].isdigit() else w.capitalize()
                        for w in name.split())
        add(league, said, ALSO_CALLED.get(said, ()))
    for _conference, schools in power_conferences.CONFERENCES.items():
        for aliases, nickname in schools:
            full = power_conferences.display(f"{aliases[0]} {nickname}")
            names = [a for a in aliases] + [f"{a} {nickname}" for a in aliases]
            for league in followable_teams.COLLEGE:
                add(league, full, names)
    # Every other Division I school (§905), by each of its names, with and
    # without the nickname: one name alone left "UConn", "App State" and
    # "Saint Mary's" unmatched, and never on /admin/episode-logos to approve.
    for school in college_conferences.all_schools():
        if power_conferences.conference_of(school):
            continue
        nickname = college_conferences.nickname(school)
        names = college_conferences.names_of(school)
        full = college_conferences.full_name(school)
        for league in college_conferences.leagues_of_school(school):
            add(league, full, [*names, *(f"{n} {nickname}" for n in names)])
    clubs: dict = {}
    for other, club in followable_teams.CLUB_NAMES.items():
        clubs.setdefault(club, []).append(other)
    for league, names in followable_teams.SEEDED.items():
        for name in names:
            add(league, name, (*clubs.get(name, ()), *ALSO_CALLED.get(name, ())))
    for league in PICKER_ONLY:
        for name in followable_teams.PICKER_SEEDED.get(league, ()):
            add(league, name, (*ALSO_CALLED.get(name, ()), *ALSO_CALLED_IN.get((league, name), ())))
    try:
        for key, (name, _league) in followable_teams.known().items():
            for league in followable_teams.leagues_of(key) or {_league}:
                if (league, key) not in out and not _college_power(league, name):
                    add(league, name)
    except Exception:  # noqa: BLE001 - the seed alone still answers
        log.exception("team logos: could not read the provider's catalogue")
    return out


def _college_power(league: str, name: str) -> bool:
    """A power-conference school the provider names with its nickname is
    already in the table under the conference's spelling."""
    import followable_teams
    import power_conferences

    return league in followable_teams.COLLEGE and bool(
        power_conferences.conference_of(name))


def _their_names(row: dict, league: str) -> frozenset:
    """A TheSportsDB row's names as our keys: "Duke Women" is Duke in the
    women's league; "UCF Knights" stays itself and meets our "ucf knights"."""
    names = set()
    for field_name in ("strTeam", "strTeamAlternate"):
        for name in str(row.get(field_name) or "").split(","):
            name = name.strip()
            if league == "ncaaw" and name.lower().endswith(" women"):
                name = name[: -len(" women")]
            if name:
                names.add(_key(name))
    names.discard("")
    return frozenset(names)


@dataclass
class Match:
    league: str
    key: str
    name: str
    status: str                     # "" when one row matched
    row: Optional[dict] = None
    candidates: list = field(default_factory=list)
    #: How it was matched: "name" (one of our team's names), "school" (a
    #: college side's name less its mascot), "search" (TheSportsDB's search,
    #: for a club its league's list no longer holds).
    how: str = "name"


#: The college leagues, where TheSportsDB names a side by its school alone
#: ("Abilene Christian") and the provider's catalogue by school and mascot
#: ("Abilene Christian Wildcats").
COLLEGE_LEAGUES = frozenset({"ncaaf", "ncaab", "ncaaw"})
#: The most words a mascot is ("Crimson Tide", "Golden Eagles"): a school
#: is never found by dropping more than this from a side's name.
MASCOT_WORDS = 2


def _loose(key: str) -> str:
    """A school's key for the mascot tier only: "Saint Mary's" and
    "Saint Marys", "St Johns" and "St. John's" read alike. Never a stored
    key (`_key` is the row's id)."""
    words: list = []
    for w in key.split():
        if w == "s" and words:
            words[-1] += "s"
        else:
            words.append("saint" if w == "st" else w)
    return " ".join(words)


def _school_hits(names: frozenset, index: dict) -> tuple:
    """(rows, words dropped): the rows whose name is one of our names less
    its last one or `MASCOT_WORDS` words, the fewest dropped first - "Texas
    Southern Tigers" is "Texas Southern", never "Texas". ([], 0) for none."""
    for drop in range(1, MASCOT_WORDS + 1):
        hits: dict = {}
        for name in names:
            words = name.split()
            if len(words) <= drop:
                continue
            for r in index.get(_loose(" ".join(words[:-drop])), ()):
                hits[str(r["idTeam"])] = r
        if hits:
            return list(hits.values()), drop
    return [], 0


def match(league: str, ours: dict, theirs: list) -> list:
    """Pair our teams in `league` with TheSportsDB's rows, by name only.

    One row naming one team is a match. A team two rows name is ambiguous
    (both offered to the person); a row two of our teams claim is ambiguous
    for both; a team nothing names is missing. Never by similarity: a near
    name is how Miami (OH)'s logo would land on Miami (FL).

    A college side no name reaches is tried by its school - its name less
    a one- or two-word mascot, exactly, in the same league (§845: the
    provider's catalogue says "Abilene Christian Wildcats", TheSportsDB
    "Abilene Christian", and some 850 schools' badges were never matched).
    A school match never reaches a row another of our teams names outright
    (TCU's "Texas Christian" is never Texas), and two sides reaching one
    school wait for a person, unless one dropped fewer words: "Southern
    Jaguars" is Southern, "Southern Miss Golden Eagles" never is."""
    teams = {key: v for (lg, key), v in ours.items() if lg == league}
    rows = [r for r in theirs if isinstance(r, dict) and r.get("idTeam")]
    named = [(r, _their_names(r, league)) for r in rows]
    found: dict = {}
    for key, (_said, names) in teams.items():
        found[key] = [r for r, theirs_names in named if names & theirs_names]
    claimed: dict = {}
    for key, hits in found.items():
        for r in hits:
            claimed.setdefault(str(r["idTeam"]), []).append(key)
    schools: dict = {}
    by_school: dict = {}
    if league in COLLEGE_LEAGUES:
        index: dict = {}
        for r, theirs_names in named:
            if str(r["idTeam"]) in claimed:
                continue    # another of ours is named it outright
            for n in theirs_names:
                index.setdefault(_loose(n), []).append(r)
        for key, (_said, names) in teams.items():
            if found[key]:
                continue
            hits, drop = _school_hits(names, index)
            if hits:
                schools[key] = (hits, drop)
                for r in hits:
                    by_school.setdefault(str(r["idTeam"]), []).append((drop, key))
    out = []
    for key, (said, _names) in sorted(teams.items()):
        hits = found[key]
        how = "name"
        if not hits and key in schools:
            hits, drop = schools[key]
            how = "school"
        brief = [{"id": str(r["idTeam"]), "name": r.get("strTeam") or ""}
                 for r in hits]
        if not hits:
            out.append(Match(league, key, said, STATUS_MISSING))
        elif how == "name" and (len(hits) > 1 or len(claimed[str(hits[0]["idTeam"])]) > 1):
            out.append(Match(league, key, said, STATUS_AMBIGUOUS, candidates=brief))
        elif how == "school" and (
                len(hits) > 1 or any(k != key and d <= drop
                       for d, k in by_school[str(hits[0]["idTeam"])])):
            out.append(Match(league, key, said, STATUS_AMBIGUOUS,
                             candidates=brief, how=how))
        else:
            out.append(Match(league, key, said, "", row=hits[0],
                             candidates=brief, how=how))
    return out


# ------------------------------------------------------------------- store --

@dataclass
class Logo:
    league: str
    key: str
    name: str
    status: str
    sportsdb_id: str = ""
    sportsdb_name: str = ""
    source_url: str = ""
    mime: str = ""
    crc: str = ""
    has_image: bool = False
    pending: bool = False
    pending_source: str = ""
    candidates: list = field(default_factory=list)
    reason: str = ""
    assigned: bool = False
    fetched_at: float = 0.0
    updated_at: float = 0.0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


class LogoStore:
    """One row per (league, team): the stored badge, where it came from,
    and what a person decided. Beside it, `runs`: each refresh's result."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = data_path("EPISODE_LOGOS_DB", "episode_logos.db", path)
        self._local = threading.local()
        self._live: dict = {}
        self._checked_at = 0.0
        conn = self._conn()
        conn.execute(
            """CREATE TABLE IF NOT EXISTS episode_logos (
                   league         TEXT NOT NULL,
                   team_key       TEXT NOT NULL,
                   name           TEXT NOT NULL DEFAULT '',
                   status         TEXT NOT NULL,
                   sportsdb_id    TEXT NOT NULL DEFAULT '',
                   sportsdb_name  TEXT NOT NULL DEFAULT '',
                   source_url     TEXT NOT NULL DEFAULT '',
                   image          BLOB,
                   mime           TEXT NOT NULL DEFAULT '',
                   crc            TEXT NOT NULL DEFAULT '',
                   pending_image  BLOB,
                   pending_mime   TEXT NOT NULL DEFAULT '',
                   pending_crc    TEXT NOT NULL DEFAULT '',
                   pending_source TEXT NOT NULL DEFAULT '',
                   candidates     TEXT NOT NULL DEFAULT '[]',
                   reason         TEXT NOT NULL DEFAULT '',
                   assigned       INTEGER NOT NULL DEFAULT 0,
                   fetched_at     REAL NOT NULL DEFAULT 0,
                   updated_at     REAL NOT NULL DEFAULT 0,
                   PRIMARY KEY (league, team_key)
               )""")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS runs (
                   at     REAL NOT NULL,
                   result TEXT NOT NULL
               )""")
        self.reload()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)    # §721, §814: never "locked" on open
            self._local.conn = conn
        return conn

    # -- reading -----------------------------------------------------------

    _COLUMNS = ("league, team_key, name, status, sportsdb_id, sportsdb_name,"
                " source_url, mime, crc, image IS NOT NULL,"
                " pending_image IS NOT NULL, pending_source, candidates,"
                " reason, assigned, fetched_at, updated_at")

    def _row(self, r) -> Logo:
        try:
            candidates = json.loads(r[12] or "[]")
        except ValueError:
            candidates = []
        return Logo(league=r[0], key=r[1], name=r[2], status=r[3],
                    sportsdb_id=r[4], sportsdb_name=r[5], source_url=r[6],
                    mime=r[7], crc=r[8], has_image=bool(r[9]),
                    pending=bool(r[10]), pending_source=r[11],
                    candidates=candidates, reason=r[13],
                    assigned=bool(r[14]), fetched_at=float(r[15] or 0),
                    updated_at=float(r[16] or 0))

    def get(self, league: str, key: str) -> Optional[Logo]:
        r = self._conn().execute(
            f"SELECT {self._COLUMNS} FROM episode_logos"
            " WHERE league = ? AND team_key = ?", (league, key)).fetchone()
        return self._row(r) if r else None

    def all(self, status: str = "", league: str = "") -> list:
        where, args = [], []
        if status:
            where.append("status = ?")
            args.append(status)
        if league:
            where.append("league = ?")
            args.append(league)
        sql = f"SELECT {self._COLUMNS} FROM episode_logos"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY team_key, league"
        return [self._row(r) for r in self._conn().execute(sql, args).fetchall()]

    def blob(self, league: str, key: str, pending: bool = False):
        """(bytes, mime) of a row's file whatever its status - for the
        review page - or None."""
        column, mime = (("pending_image", "pending_mime") if pending
                        else ("image", "mime"))
        r = self._conn().execute(
            f"SELECT {column}, {mime} FROM episode_logos"
            " WHERE league = ? AND team_key = ?", (league, key)).fetchone()
        if not r or r[0] is None:
            return None
        data = image_store.resolve_bytes(bytes(r[0]))
        return (data, r[1] or "image/png") if data else None

    def live_blob(self, league: str, key: str):
        """(bytes, mime) of an approved logo, or None: what `/api/logo/`
        serves. Anything not live is never served."""
        r = self._conn().execute(
            "SELECT image, mime FROM episode_logos WHERE league = ? AND team_key = ?"
            " AND status = ?", (league, key, STATUS_LIVE)).fetchone()
        if not r or r[0] is None:
            return None
        data = image_store.resolve_bytes(bytes(r[0]))
        return (data, r[1] or "image/png") if data else None

    def counts(self) -> dict:
        out: dict = {}
        for league, status, n in self._conn().execute(
                "SELECT league, status, COUNT(*) FROM episode_logos"
                " GROUP BY league, status").fetchall():
            out.setdefault(league, {})[status] = int(n)
        return out

    def reload(self) -> None:
        """Rebuild the live map: `{(league, key): crc}`. After every write,
        and when another process wrote (`refresh_if_changed`)."""
        try:
            rows = self._conn().execute(
                "SELECT league, team_key, crc FROM episode_logos"
                " WHERE status = ? AND image IS NOT NULL",
                (STATUS_LIVE,)).fetchall()
            self._live = {(r[0], r[1]): r[2] for r in rows}
        except Exception:  # noqa: BLE001 - an empty map draws no logo
            log.exception("team logos: could not read the live map")
            self._live = {}

    def refresh_if_changed(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        if now - self._checked_at < RELOAD_SECONDS:
            return
        self._checked_at = now
        # Read again whatever wrote it. `PRAGMA data_version` was compared
        # here once, but its counter is per connection and this store's are
        # per thread, so another process's block could go unseen (§823's
        # review). The read is one small query without the files.
        self.reload()

    def live(self) -> dict:
        return dict(self._live)

    # -- writing -----------------------------------------------------------

    def _upsert(self, league: str, key: str, **values) -> None:
        now = time.time()
        values.setdefault("updated_at", now)
        existing = self._conn().execute(
            "SELECT 1 FROM episode_logos WHERE league = ? AND team_key = ?",
            (league, key)).fetchone()
        if existing:
            sets = ", ".join(f"{k} = ?" for k in values)
            self._conn().execute(
                f"UPDATE episode_logos SET {sets} WHERE league = ? AND team_key = ?",
                (*values.values(), league, key))
        else:
            values.setdefault("status", STATUS_MISSING)
            cols = ["league", "team_key", *values]
            self._conn().execute(
                f"INSERT INTO episode_logos ({', '.join(cols)})"
                f" VALUES ({', '.join('?' for _ in cols)})",
                (league, key, *values.values()))

    def note(self, m: Match, now: Optional[float] = None, reason: str = "") -> None:
        """Record a team nothing or several rows matched. A row a person
        decided (blocked, or assigned by hand) is left as it is."""
        row = self.get(m.league, m.key)
        if row and (row.status == STATUS_BLOCKED or row.assigned):
            return
        if row and row.has_image and row.status in (STATUS_LIVE, STATUS_PENDING):
            # A logo already held stays: a list that briefly lost a team
            # must not take a live logo off every card.
            self._upsert(m.league, m.key, name=m.name,
                         candidates=json.dumps(m.candidates),
                         reason=f"TheSportsDB's list now finds it {m.status}")
            return
        why = reason or (
            "no team of that name in TheSportsDB's list" if m.status == STATUS_MISSING
            else "several of TheSportsDB's teams could be this one")
        self._upsert(m.league, m.key, name=m.name, status=m.status,
                     candidates=json.dumps(m.candidates), reason=why,
                     fetched_at=now or time.time())

    def put_file(self, league: str, key: str, name: str, row: dict,
                 source_url: str, data: bytes, mime: str,
                 assigned: Optional[bool] = None) -> str:
        """Store a downloaded badge. A team with no live logo takes it as
        `pending`; a live team holds it beside the live one until a person
        approves (a rebrand never reaches a card unseen). Returns the status
        the row now has."""
        crc = f"{zlib.crc32(data) & 0xffffffff:08x}"
        kept = image_store.keep_bytes("logo", data, mime)
        current = self.get(league, key)
        common = dict(name=name, sportsdb_id=str(row.get("idTeam") or ""),
                      sportsdb_name=str(row.get("strTeam") or ""),
                      fetched_at=time.time(), candidates="[]")
        if assigned is not None:
            common["assigned"] = int(assigned)
        if current and current.status == STATUS_LIVE and current.has_image:
            if current.crc == crc:
                self._upsert(league, key, source_url=source_url, reason="",
                             **common)
                return STATUS_LIVE
            self._upsert(league, key, pending_image=kept, pending_mime=mime,
                         pending_crc=crc, pending_source=source_url,
                         reason="a new file is waiting beside the live one",
                         **common)
            return STATUS_LIVE
        self._upsert(league, key, status=STATUS_PENDING, image=kept, mime=mime,
                     crc=crc, source_url=source_url, pending_image=None,
                     pending_mime="", pending_crc="", pending_source="",
                     reason="", **common)
        self.reload()
        return STATUS_PENDING

    def note_unusable(self, league: str, key: str, name: str, row: dict,
                      source_url: str, why: str) -> None:
        current = self.get(league, key)
        if current and current.status == STATUS_BLOCKED:
            return
        if current and current.has_image and current.status in (
                STATUS_LIVE, STATUS_PENDING):
            self._upsert(league, key, reason=f"new file unusable: {why}")
            return
        self._upsert(league, key, name=name, status=STATUS_MISSING,
                     sportsdb_id=str(row.get("idTeam") or ""),
                     sportsdb_name=str(row.get("strTeam") or ""),
                     source_url=source_url, reason=why, fetched_at=time.time())

    def decide(self, league: str, key: str, action: str) -> Optional[str]:
        """A person's verdict: approve, reject, block or unblock. Returns
        the status the row now has, or None when there is no such row or
        nothing to approve."""
        row = self.get(league, key)
        if row is None:
            return None
        # A takedown is lifted only by Unblock: approving or rejecting a
        # blocked team does nothing, whatever file waits beside it (§823's
        # review: approving a blocked row's waiting file made it live).
        if action in ("approve", "reject") and row.status == STATUS_BLOCKED:
            return None
        if action == "approve":
            if row.pending:
                self._conn().execute(
                    "UPDATE episode_logos SET image = pending_image, mime = pending_mime,"
                    " crc = pending_crc, source_url = pending_source,"
                    " pending_image = NULL, pending_mime = '', pending_crc = '',"
                    " pending_source = '', status = ?, reason = '', updated_at = ?"
                    " WHERE league = ? AND team_key = ?",
                    (STATUS_LIVE, time.time(), league, key))
            elif row.has_image and row.status in (STATUS_PENDING, STATUS_REJECTED):
                self._upsert(league, key, status=STATUS_LIVE, reason="")
            elif not (row.has_image and row.status == STATUS_LIVE):
                return None
        elif action == "reject":
            if row.pending:
                self._upsert(league, key, pending_image=None, pending_mime="",
                             pending_crc="", reason="new file rejected; the live one stays")
            elif row.status in (STATUS_PENDING, STATUS_LIVE):
                self._upsert(league, key, status=STATUS_REJECTED,
                             reason="rejected by a person")
            else:
                return None
        elif action == "block":
            # Whatever waited beside it goes too: nothing of a blocked team
            # is offered for approval.
            self._upsert(league, key, status=STATUS_BLOCKED,
                         pending_image=None, pending_mime="", pending_crc="",
                         reason="blocked by a person")
        elif action == "unblock":
            if row.status != STATUS_BLOCKED:
                return None
            self._upsert(league, key,
                         status=STATUS_PENDING if row.has_image else STATUS_MISSING,
                         reason="unblocked; approve again to show it")
        else:
            raise ValueError(f"unknown action {action!r}")
        self.reload()
        return self.get(league, key).status

    def waiting(self, league: str) -> list:
        """The rows of one league waiting for a person: a pending badge, or
        a new file beside a live one - what the page counts as "Waiting for
        you". Never a blocked row."""
        return [r for r in self.all(league=league)
                if r.status != STATUS_BLOCKED
                and (r.status == STATUS_PENDING or r.pending)]

    def waiting_count(self) -> int:
        """Every logo waiting for a person, in every league: what `waiting`
        lists, counted - the /admin menu's "N waiting" beside Team logos
        (§905), so a new badge is seen without opening the page."""
        (n,) = self._conn().execute(
            "SELECT COUNT(*) FROM episode_logos WHERE status != ?"
            " AND (status = ? OR pending_crc != '')",
            (STATUS_BLOCKED, STATUS_PENDING)).fetchone()
        return int(n)

    def approve_all(self, league: str) -> dict:
        """Approve every logo waiting in one league (§846, the owner 12.10:
        "add an approve all button per league"). Only what is waiting:
        missing, ambiguous, rejected and blocked rows are left as they are,
        and a league is required - there is no approve-everything.
        Returns `{"approved": n, "keys": [...]}`."""
        if league not in GROUPS:
            raise ValueError(f"unknown league {league!r}")
        done = [r.key for r in self.waiting(league)
                if self.decide(league, r.key, "approve") == STATUS_LIVE]
        return {"approved": len(done), "keys": done}

    def remember_run(self, result: dict) -> None:
        self._conn().execute("INSERT INTO runs (at, result) VALUES (?, ?)",
                             (time.time(), json.dumps(result)))

    def last_team_run(self) -> Optional[dict]:
        """The last refresh that read any team list: what `due` counts, so
        a refresh of the league marks alone never puts the teams' off."""
        for at, result in self._conn().execute(
                "SELECT at, result FROM runs ORDER BY at DESC LIMIT 50").fetchall():
            try:
                done = json.loads(result)
            except ValueError:
                continue
            if done.get("catch_up") or done.get(COMPANIES):
                continue    # new teams only (§905), or companies (§927)
            read = set(done.get("leagues") or ())
            if not read or read - {MARKS, COMPANIES}:
                return dict(done, at=float(at))
        return None

    def last_run(self) -> Optional[dict]:
        r = self._conn().execute(
            "SELECT at, result FROM runs ORDER BY at DESC LIMIT 1").fetchone()
        if not r:
            return None
        try:
            return dict(json.loads(r[1]), at=float(r[0]))
        except ValueError:
            return {"at": float(r[0])}


_STORE: Optional[LogoStore] = None
_STORE_LOCK = threading.Lock()


def store() -> LogoStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = LogoStore()
        return _STORE


def reset(logo_store: Optional[LogoStore] = None) -> None:
    """Forget the handle (tests), or install one."""
    global _STORE
    _STORE = logo_store
    _ABSENT_AT[0] = None


#: When Postgres last said there is no store (§799's case for the tile
#: pictures): every tile asks, and a no in Postgres is a round trip.
_ABSENT_AT: list = [None]


def _exists() -> bool:
    """Whether there is a store to read, without creating one: its tables,
    not a file. A no is asked again only after `RELOAD_SECONDS`."""
    if _STORE is not None:
        return True
    if _ABSENT_AT[0] is not None and time.time() - _ABSENT_AT[0] < RELOAD_SECONDS:
        return False
    try:
        found = store_db.has_tables(data_path("EPISODE_LOGOS_DB", "episode_logos.db"))
    except Exception:  # noqa: BLE001
        found = False
    _ABSENT_AT[0] = None if found else time.time()
    return found


# -------------------------------------------------------------- the read --

def enabled() -> bool:
    return bool(getattr(settings, "episode_logos", True))


URL_PREFIX = "/api/logo/"
#: The badge size a tile asks for (`?size=small`).
SMALL_SIDE = 200


def small(found: tuple) -> tuple:
    """A logo scaled to `SMALL_SIDE` on its longest side, as PNG, keeping
    its transparency and proportions - never recoloured or cropped."""
    from PIL import Image

    data, mime = found
    try:
        with Image.open(io.BytesIO(data)) as im:
            im = im.convert("RGBA")
            im.thumbnail((SMALL_SIDE, SMALL_SIDE), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, "PNG", optimize=True)
            return out.getvalue(), "image/png"
    except Exception:  # noqa: BLE001 - the stored file will do
        return data, mime


def url_for(league: str, key: str, crc: str) -> str:
    """`/api/logo/<league>/<team-key-with-dashes>.png?v=<crc>`: the crc in
    the address, so a re-approved logo is a new address and the old one can
    be cached for a year. A key holds only letters, digits and spaces."""
    return f"{URL_PREFIX}{league}/{key.replace(' ', '-')}.png?v={crc}"


def key_from_slug(slug: str) -> str:
    """The team key an address names: `philadelphia-eagles.png` ->
    `philadelphia eagles`, "" for anything a key cannot be."""
    import re

    name = slug[:-4] if slug.endswith(".png") else slug
    return name.replace("-", " ") if re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) else ""


def logo_for(league: str, key: str) -> Optional[dict]:
    """The approved logo of one team, or None: `{league, key, crc}`. Only a
    `live` row is ever returned, and nothing with `EPISODE_LOGOS=0`. Memory
    after the first call; never the network, never creates a database."""
    if not enabled() or not _exists():
        return None
    try:
        held = store()
        held.refresh_if_changed()
        crc = held.live().get((league, key))
    except Exception:  # noqa: BLE001 - a logo is never worth a page
        log.exception("team logos: could not read the live map")
        return None
    return {"league": league, "key": key, "crc": crc} if crc else None


# ------------------------------------------------------------- the fetch --

def configured() -> tuple:
    """(ok, why): whether a refresh can run here."""
    if not enabled():
        return False, "EPISODE_LOGOS=0"
    if not (getattr(settings, "sportsdb_api_key", "") or "").strip():
        return False, "no SPORTSDB_API_KEY"
    return True, ""


async def _list(league_id: str, timeout: float) -> list:
    import live_sources

    data = await live_sources._json(  # noqa: SLF001
        f"{BASE}/list/teams/{league_id}",
        {"X-API-KEY": settings.sportsdb_api_key.strip()}, {}, timeout)
    rows = (data or {}).get("list") if isinstance(data, dict) else None
    return rows if isinstance(rows, list) else []


async def _lookup(team_id: str, timeout: float) -> Optional[dict]:
    import live_sources

    data = await live_sources._json(  # noqa: SLF001
        f"{BASE}/lookup/team/{team_id}",
        {"X-API-KEY": settings.sportsdb_api_key.strip()}, {}, timeout)
    rows = (data or {}).get("lookup") if isinstance(data, dict) else None
    return rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None


async def _lookup_league(league_id: str, timeout: float) -> Optional[dict]:
    """TheSportsDB's league row, in the shape `_take` reads a team's:
    `{idTeam, strTeam, strBadge}`; None when it has no such league."""
    import live_sources

    data = await live_sources._json(  # noqa: SLF001
        f"{BASE}/lookup/league/{league_id}",
        {"X-API-KEY": settings.sportsdb_api_key.strip()}, {}, timeout)
    rows = (data or {}).get("lookup") if isinstance(data, dict) else None
    row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
    if not row:
        return None
    return {"idTeam": str(row.get("idLeague") or league_id),
            "strTeam": str(row.get("strLeague") or ""),
            "strBadge": str(row.get("strBadge") or "")}


def mark_name(key: str) -> str:
    import team_logos

    return team_logos.MARK_NAMES.get(key, key.upper())


def marks_unseen(held: LogoStore) -> bool:
    """Whether a league in `team_logos.LEAGUE_MARKS` has no row yet: the
    background job reads the marks at once rather than in a week."""
    import team_logos

    have = {r.key for r in held.all(league=MARKS)}
    return bool(set(team_logos.LEAGUE_MARKS) - have)


def teams_unseen(held: LogoStore) -> list:
    """The leagues holding a team of ours with no row at all (§905): a
    school just added to `college_conferences`, a club just seeded. The
    background job reads those leagues now, so the new badges wait on
    /admin/episode-logos for approval rather than a week. [] before any
    team run - `due` answers that one."""
    if not held.last_team_run():
        return []
    have = {(r.league, r.key) for r in held.all()}
    return sorted({lg for (lg, key) in our_teams()
                   if lg in LEAGUES and (lg, key) not in have})


async def _refresh_marks(held: LogoStore, timeout: float, pause: float,
                         errors: list) -> dict:
    """Every league's mark, by its id, into the review page: a new badge
    waits for approval, a league with none is listed as missing."""
    import team_logos

    tally = {"teams": 0, "stored": 0, "unchanged": 0, "unusable": 0,
             STATUS_MISSING: 0, STATUS_AMBIGUOUS: 0}
    for key, (league_id, _labels) in team_logos.LEAGUE_MARKS.items():
        tally["teams"] += 1
        current = held.get(MARKS, key)
        if current and current.status == STATUS_BLOCKED:
            tally["unchanged"] += 1
            continue
        if current and current.assigned and current.sportsdb_id:
            league_id = current.sportsdb_id
        try:
            row = await _lookup_league(league_id, timeout)
        except Exception as exc:  # noqa: BLE001 - one league costs one league
            errors.append(f"{MARKS}/{key}: {type(exc).__name__}")
            continue
        await asyncio.sleep(pause)
        if not row:
            held.note_unusable(MARKS, key, mark_name(key), {}, "",
                               "TheSportsDB has no league with that id")
            tally[STATUS_MISSING] += 1
            continue
        try:
            done = await _take(held, MARKS, key, mark_name(key), row, timeout)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{MARKS}/{key}: {type(exc).__name__}")
            continue
        tally[done if done in tally else "stored"] += 1
        if done == "stored":
            await asyncio.sleep(pause)
    return tally


async def _download(url: str, timeout: float) -> bytes:
    import httpx

    import provider_usage

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        try:
            response = await client.get(url)
        except Exception as exc:
            provider_usage.record("thesportsdb", ok=False, detail="image",
                                  why=type(exc).__name__)
            raise
    provider_usage.record("thesportsdb", ok=response.is_success, detail="image",
                          why=f"HTTP {response.status_code}")
    response.raise_for_status()
    return response.content


def check_image(data: bytes) -> tuple:
    """(mime, why): a badge is a PNG or WebP of at least `MIN_SIDE` pixels.
    `why` is "" when it is usable."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            fmt = (im.format or "").upper()
            width, height = im.size
    except Exception:  # noqa: BLE001
        return "", "not an image"
    if fmt not in ("PNG", "WEBP"):
        return "", f"a {fmt or 'unknown'} file, not a transparent PNG"
    if min(width, height) < MIN_SIDE:
        return "", f"too small ({width}x{height})"
    return ("image/png" if fmt == "PNG" else "image/webp"), ""


async def _take(held: LogoStore, league: str, key: str, name: str, row: dict,
                timeout: float, assigned: Optional[bool] = None) -> str:
    """Download and store one team's badge when its address changed.
    Returns what happened: kept, unchanged, pending, unusable."""
    url = str(row.get("strBadge") or "").strip()
    current = held.get(league, key)
    if not url:
        held.note_unusable(league, key, name, row, "", "TheSportsDB has no badge for it")
        return "unusable"
    if current and current.status == STATUS_BLOCKED:
        return "unchanged"
    if current and current.has_image and assigned is None and (
            url in (current.source_url, current.pending_source)
            or (current.status == STATUS_REJECTED and url == current.source_url)):
        return "unchanged"
    data = await _download(url, timeout)
    mime, why = check_image(data)
    if why:
        held.note_unusable(league, key, name, row, url, why)
        return "unusable"
    held.put_file(league, key, name, row, url, data, mime, assigned=assigned)
    return "stored"


#: A team no league list holds is searched by name again after this long:
#: most such teams (Division II schools, say) are not on TheSportsDB at all.
SEARCH_AGAIN_DAYS = 30
#: The most name searches one refresh makes (a ceiling, not a quota).
SEARCHES_PER_RUN = 400
#: The reason a team carries when its name search found nothing.
SEARCHED_NONE = "not in TheSportsDB's list for this league, and its name search found no current team"
#: A row that is not a club's first team or a current one, never taken.
_NOT_FIRST = frozenset({"u18", "u19", "u20", "u21", "u23", "youth", "ii", "b", "c",
                        "juvenil", "castilla", "femenino", "wfc", "reserves"})


async def _search(said: str, timeout: float) -> list:
    import live_sources
    from urllib.parse import quote

    data = await live_sources._json(  # noqa: SLF001
        f"{BASE}/search/team/{quote(said.replace(' ', '_'), safe='')}",
        {"X-API-KEY": settings.sportsdb_api_key.strip()}, {}, timeout)
    rows = (data or {}).get("search") if isinstance(data, dict) else None
    return [r for r in rows or () if isinstance(r, dict)]


def _searched(league: str, name: str, names: frozenset) -> list:
    """What to ask TheSportsDB's search for one of our teams, best first:
    its name, and for a women's college side its school as "<school>
    Women", TheSportsDB's own spelling."""
    out = [name]
    if league == "ncaaw":
        out = [f"{n} Women" for n in sorted(names, key=len) if len(n.split()) <= 3][:2]
    seen: list = []
    for said in out:
        if said and said.lower() not in [x.lower() for x in seen]:
            seen.append(said)
    return seen


def pick_searched(league: str, name: str, names: frozenset, rows: list) -> list:
    """The search results that are this team (§845): the same sport, a
    first team that still plays (never `_Defunct`, an under-21 or a
    women's side unless the league is), and one of its names - for a
    soccer club any of the club's names (`followable_teams.same_team`).
    The league is not required to match: that is the point, a relegated
    club is in the league below. Returns the rows, one when it is sure."""
    import followable_teams
    import team_logos

    sport = (team_logos.LEAGUES.get(league) or (None,))[0]
    out: dict = {}
    for r in rows:
        if not r.get("idTeam") or str(r.get("strSport") or "") != sport:
            continue
        their_league = str(r.get("strLeague") or "")
        if their_league.lower().startswith("_defunct"):
            continue
        said = str(r.get("strTeam") or "")
        words = set(_key(said).split())
        women = "women" in words or "women" in their_league.lower()
        if women != (league == "ncaaw") or words & _NOT_FIRST:
            continue
        if league in COLLEGE_LEAGUES and not (
                "ncaa" in their_league.lower() or their_league.startswith("_No League")):
            continue
        theirs = _their_names(r, league)
        if names & theirs or (league in followable_teams.SOCCER
                              and followable_teams.same_team(said, name, league)):
            out[str(r["idTeam"])] = r
    return list(out.values())


async def _search_missing(league: str, m: Match, names: frozenset,
                          timeout: float, pause: float) -> Optional[Match]:
    """One missing team, by name: a match, an ambiguous pair, or None."""
    rows: list = []
    for said in _searched(league, m.name, names):
        rows.extend(await _search(said, timeout))
        await asyncio.sleep(pause)
        hits = pick_searched(league, m.name, names, rows)
        if hits:
            brief = [{"id": str(r["idTeam"]), "name": r.get("strTeam") or ""}
                     for r in hits]
            if len(hits) > 1:
                return Match(league, m.key, m.name, STATUS_AMBIGUOUS,
                             candidates=brief, how="search")
            return Match(league, m.key, m.name, "", row=hits[0],
                         candidates=brief, how="search")
    return None


def _worth_searching(league: str, names: frozenset) -> bool:
    """Every missing pro team and club; a college side only when it is one
    of our seeded schools (it has a name without its mascot). The Division
    I lists hold every school TheSportsDB has, so a catalogue side they miss
    (a Division II opponent) is not there to find, and searching each would
    spend the run's searches before the soccer clubs."""
    return league not in COLLEGE_LEAGUES or len(names) > 1


def _search_due(current: Optional["Logo"], now: float) -> bool:
    """Whether a missing team's name search is worth asking again."""
    if current is None:
        return True
    if current.status == STATUS_BLOCKED or current.assigned:
        return False
    if current.has_image and current.status in (STATUS_LIVE, STATUS_PENDING):
        return False
    return not (current.reason == SEARCHED_NONE
                and now - current.fetched_at < SEARCH_AGAIN_DAYS * 86400)


async def refresh(leagues: Optional[Iterable[str]] = None, *,
                  pause: Optional[float] = None,
                  held: Optional[LogoStore] = None,
                  catch_up: bool = False) -> dict:
    """Read each league's list, match it to our teams and store new badges.
    One list request per league; a download only when a badge's address
    changed. `pause` seconds between requests keeps inside TheSportsDB's
    100 a minute. Returns a summary; never raises."""
    ok, why = configured()
    if not ok:
        return {"ran": False, "why": why}
    held = held or store()
    pause = settings.episode_logos_pause_seconds if pause is None else pause
    timeout = TIMEOUT_SECONDS
    ours = our_teams()
    summary: dict = {"ran": True, "leagues": {}, "errors": []}
    if catch_up:
        summary["catch_up"] = True
    searches = [0]
    for league in (list(leagues) if leagues else list(GROUPS)):
        if league == MARKS:
            summary["leagues"][MARKS] = await _refresh_marks(
                held, timeout, pause, summary["errors"])
            continue
        league_id = LEAGUES.get(league)
        if not league_id:
            continue
        tally = {"teams": 0, "stored": 0, "unchanged": 0, "unusable": 0,
                 "searched": 0, STATUS_MISSING: 0, STATUS_AMBIGUOUS: 0}
        try:
            rows = await _list(league_id, timeout)
        except Exception as exc:  # noqa: BLE001 - one league costs one league
            summary["errors"].append(f"{league}: {exc}")
            log.warning("team logos: could not list %s (%s)", league, exc)
            continue
        await asyncio.sleep(pause)
        by_id = {str(r.get("idTeam")): r for r in rows if isinstance(r, dict)}
        for m in match(league, ours, rows):
            tally["teams"] += 1
            current = held.get(league, m.key)
            if current and current.assigned and current.sportsdb_id in by_id:
                m = Match(league, m.key, m.name, "", row=by_id[current.sportsdb_id])
            elif (current and current.assigned and current.sportsdb_id
                  and m.status == STATUS_MISSING):
                # Assigned by hand to a team this list does not hold (a
                # club gone down a division): its own lookup, as `assign`.
                try:
                    row = await _lookup(current.sportsdb_id, timeout)
                except Exception as exc:  # noqa: BLE001
                    summary["errors"].append(f"{league}/{m.key}: {type(exc).__name__}")
                    row = None
                await asyncio.sleep(pause)
                if row:
                    m = Match(league, m.key, m.name, "", row=row)
            if m.status == STATUS_MISSING and searches[0] < SEARCHES_PER_RUN \
                    and _worth_searching(league, ours[(league, m.key)][1]) \
                    and _search_due(current, time.time()):
                # Not in this league's list: a club relegated since the
                # seed, a team that moved, a women's side listed apart
                # (§845). Searched by name, never by likeness.
                searches[0] += 1
                tally["searched"] += 1
                try:
                    found = await _search_missing(league, m, ours[(league, m.key)][1],
                                                  timeout, pause)
                except Exception as exc:  # noqa: BLE001 - the miss stands
                    summary["errors"].append(f"{league}/{m.key}: search {type(exc).__name__}")
                    found = None
                if found is None:
                    held.note(m, reason=SEARCHED_NONE)
                    tally[m.status] += 1
                    continue
                m = found
            if m.status:
                held.note(m)
                tally[m.status] += 1
                continue
            try:
                done = await _take(held, league, m.key, m.name, m.row, timeout)
            except Exception as exc:  # noqa: BLE001
                summary["errors"].append(f"{league}/{m.key}: {type(exc).__name__}")
                continue
            tally[done if done in tally else "stored"] += 1
            if done == "stored":
                await asyncio.sleep(pause)
        summary["leagues"][league] = tally
    summary["errors"] = summary["errors"][:20]
    try:
        held.remember_run(summary)
    except Exception:  # noqa: BLE001
        log.exception("team logos: could not record the run")
    held.reload()
    return summary


async def assign(league: str, key: str, sportsdb_id: str,
                 held: Optional[LogoStore] = None) -> dict:
    """A person names TheSportsDB's team for one of ours (an ambiguous or
    missing row). Looked up and stored at once as `pending`; the refresh
    keeps the assignment from then on."""
    ok, why = configured()
    if not ok:
        return {"ok": False, "why": why}
    held = held or store()
    timeout = TIMEOUT_SECONDS
    if league == MARKS:
        # A league's mark: the id is TheSportsDB's league id.
        import team_logos

        if key not in team_logos.LEAGUE_MARKS:
            return {"ok": False, "why": "not one of our leagues"}
        name = mark_name(key)
        row = await _lookup_league(str(sportsdb_id).strip(), timeout)
        if not row:
            return {"ok": False, "why": "TheSportsDB has no league with that id"}
    else:
        ours = our_teams()
        if (league, key) not in ours:
            return {"ok": False, "why": "not one of our teams"}
        name = ours[(league, key)][0]
        row = await _lookup(str(sportsdb_id).strip(), timeout)
        if not row:
            return {"ok": False, "why": "TheSportsDB has no team with that id"}
    done = await _take(held, league, key, name, row, timeout, assigned=True)
    found = held.get(league, key)
    return {"ok": done == "stored", "status": found.status if found else "",
            "why": "" if done == "stored" else (found.reason if found else done)}


def due(held: LogoStore, now: Optional[float] = None) -> bool:
    last = held.last_team_run()
    now = time.time() if now is None else now
    return not last or now - float(last.get("at") or 0) >= REFRESH_DAYS * 86400


async def run_forever(first: float = FIRST_SECONDS,
                      every: float = CHECK_SECONDS) -> None:
    """The background job: a refresh whenever the last is `REFRESH_DAYS`
    old. Never on a request; does nothing without a key."""
    await asyncio.sleep(first)
    while True:
        try:
            if configured()[0]:
                held = await asyncio.to_thread(store)
                if due(held):
                    result = await refresh(held=held)
                    log.info("team logos: refreshed %s", json.dumps(result)[:400])
                elif await asyncio.to_thread(marks_unseen, held):
                    # A league new to `LEAGUE_MARKS` (or a store that never
                    # read the marks): listed for approval now, not in a week.
                    result = await refresh([MARKS], held=held)
                    log.info("team logos: read the league marks %s", json.dumps(result)[:400])
                else:
                    new = await asyncio.to_thread(teams_unseen, held)
                    if new:
                        result = await refresh(new, held=held, catch_up=True)
                        log.info("team logos: read new teams %s", json.dumps(result)[:400])
        except Exception:  # noqa: BLE001 - the loop outlives one bad run
            log.exception("team logos: refresh failed")
        await asyncio.sleep(every)


def waiting_count() -> int:
    """Logos waiting for a person; 0 with no store, never creating one."""
    return store().waiting_count() if _exists() else 0


def health() -> dict:
    import company_logos

    ok, why = configured()
    out = {"configured": ok, "why": why, "enabled": enabled()}
    out["companies"] = dict(zip(("configured", "why"), company_logos.configured()))
    if _exists():
        try:
            held = store()
            out["counts"] = held.counts()
            out["last_run"] = held.last_run()
        except Exception:  # noqa: BLE001
            log.exception("team logos: could not report")
    return out


# -------------------------------------------- which episodes wear a logo --
#
# Step 2 of TEAM_LOGOS.md (§820). One function decides, for every surface,
# so a tile, the player and a share card can never disagree: at most two
# logos, from what the episode is *about*, decided in code from its words
# and its category, never a model.

#: Our league -> the tree's league node(s) and sport node. A category at or
#: under a league node keeps only that league's teams; one at or under a
#: sport keeps that sport's ("Miami" in an NBA episode is never the school).
LEAGUE_NODES = {
    "nfl": ("nfl",), "ncaaf": ("college football",),
    "nba": ("nba",), "wnba": ("wnba",),
    "ncaab": ("college basketball", "march madness"),
    "ncaaw": ("college basketball", "march madness"),
    "mlb": ("mlb",), "nhl": ("nhl",),
    "epl": ("premier league",), "laliga": ("la liga",),
    "bundesliga": ("bundesliga",), "ucl": ("champions league",),
}
SPORT_NODE = {
    "nfl": "american football", "ncaaf": "american football",
    "nba": "basketball", "wnba": "basketball",
    "ncaab": "college sports", "ncaaw": "college sports",
    "mlb": "baseball", "nhl": "ice hockey",
    "epl": "football", "laliga": "football", "bundesliga": "football",
    "ucl": "football",
}
COLLEGE = ("ncaaf", "ncaab", "ncaaw")
#: Words that say which college sport an episode is, when its category does
#: not. A school's mark is nearly always the same in every sport, so with no
#: word either, the first sport holding a live logo is drawn.
_FOOTBALL_WORDS = frozenset(
    "football bowl quarterback touchdown playoff cfp heisman".split())
_BASKETBALL_WORDS = frozenset(
    "basketball hoops madness tournament bracket dunk".split())
_WOMEN_WORDS = frozenset("women womens wbb".split())
#: The leagues whose games are said home team first; every other is said
#: away team first ("Eagles at Cowboys").
HOME_FIRST = frozenset({"epl", "laliga", "bundesliga", "ucl"})
#: The longest team name read, in words ("brighton hove albion" is 3).
_LONGEST = 6
_INDEX: dict = {"at": 0.0, "names": {}, "nodes": {}}
INDEX_SECONDS = 300.0


def _index(now: Optional[float] = None) -> tuple:
    """(`{name key: {(league, team key)}}`, `{tree node: (league, key)}`),
    rebuilt at most every `INDEX_SECONDS`. Every name `our_teams` knows a
    team by, plus each major-league team's nickname where it names one team
    and is no everyday word (`followable_teams.follow_nicknames`): "Lakers",
    never "Heat" or "Eagles" alone."""
    now = time.time() if now is None else now
    if _INDEX["names"] and now - _INDEX["at"] < INDEX_SECONDS:
        return _INDEX["names"], _INDEX["nodes"]
    import category_seed
    import followable_teams

    ours = our_teams()
    names: dict = {}
    picker: dict = {}
    for (league, key), (_said, aliases) in ours.items():
        for alias in aliases:
            (picker if league in PICKER_ONLY else names).setdefault(alias, set()).add((league, key))
    pro = {}
    for (league, key) in ours:
        if league in ("nfl", "nba", "mlb", "nhl"):
            pro.setdefault(key, set()).add((league, key))
    try:
        for short, full in followable_teams.follow_nicknames().items():
            if full in pro:
                names.setdefault(_key(short), set()).update(pro[full])
    except Exception:  # noqa: BLE001 - the full names still answer
        log.exception("team logos: could not read the nicknames")
    nodes = {}
    for full, node in category_seed.all_teams().items():
        if node and _key(full) in pro:
            nodes[node] = next(iter(pro[_key(full)]))
            nodes[full] = nodes[node]
    names.pop("", None)
    # A nickname that is also an everyday word ("Eagles", "Heat") names a
    # team only where the category says the league (`subjects`).
    everyday: dict = {}
    for key, teams in pro.items():
        last = key.split()[-1]
        if last in followable_teams.EVERYDAY:
            everyday.setdefault(last, set()).update(teams)
    said = {team: name for team, (name, _aliases) in ours.items()}
    _INDEX.update(at=now, names=names, nodes=nodes, everyday=everyday, said=said,
                  picker=picker)
    return names, nodes


def _everyday() -> dict:
    _index()
    return _INDEX.get("everyday") or {}


def _capitalised(text: str) -> set:
    """The words written with a capital in `text`, lower-cased: "the Heat"
    is a team, "heat up" is not."""
    import re

    return {w.lower() for w in re.findall(r"\b[A-Z][a-zA-Z]+", text or "")}


def named_teams(text: str) -> list:
    """Each team mention in `text`, in order: a set of `(league, key)` - one
    name can be a school in three college leagues. Longest name first and
    never overlapping, so "Miami Heat" is the Heat and never Miami."""
    return [found for _at, found in _mentions(text)]


def _mentions(text: str) -> list:
    """`[(word position, {(league, key)})]` for `named_teams`."""
    return [(at, found) for at, _said, found in _said_teams(text)]


def _said_teams(text: str) -> list:
    """`[(word position, the words it was said in, {(league, key)})]`."""
    names, _nodes = _index()
    words = _key(text).split()
    out, i = [], 0
    while i < len(words):
        for n in range(min(_LONGEST, len(words) - i), 0, -1):
            found = names.get(" ".join(words[i:i + n]))
            if found:
                out.append((i, " ".join(words[i:i + n]), set(found)))
                i += n
                break
        else:
            i += 1
    return out


# ------------------------------------- a tile may name only what it was given --
#
# §1022. "Why the Lakers traded Anthony Davis to Warriors" was written from
# headlines that named no seller: the model supplied the team it remembered.
# `unsupported_teams` is the check that needs no model.

#: What the press shortens a team to, where the team's own name does not say
#: it. Read by `unsupported_teams` alone; a logo is still never drawn from one.
SAID_SHORT = {
    "76ers": "philadelphia sixers", "cavs": "cleveland cavaliers",
    "mavs": "dallas mavericks", "dubs": "golden state warriors",
    "gsw": "golden state warriors", "niners": "san francisco 49ers",
    "bucs": "tampa bay buccaneers", "pats": "new england patriots",
    "jags": "jacksonville jaguars", "habs": "montreal canadiens",
    "yanks": "new york yankees",
}


def leagues_about(subject: str, kind: str = "", evidence: str = "") -> set:
    """The leagues whose teams a tile about `subject` could name: its node's
    in the tree, else those of the team it is, else - for a person or a team
    the tree does not hold - those of the teams its headlines name. Empty
    for anything that is not sport, where "Michigan" is a state."""
    node = _key(subject)
    chain = _chain(node) if node else set()
    if "sports" in chain:
        placed = {n for nodes in LEAGUE_NODES.values() for n in nodes}
        if chain & (placed | set(SPORT_NODE.values())):
            return {lg for lg in LEAGUE_NODES if _fits(lg, chain)}
        kind = kind or "team"       # sport, and no more is known
    if kind == "place":
        return set()
    own = {lg for found in named_teams(subject) for lg, _k in found}
    if own:
        return own & set(LEAGUE_NODES)
    if kind not in ("team", "person"):
        return set()
    return {lg for _said, found in _teams_said(evidence, set(LEAGUE_NODES))
            for lg, _k in found}


def _teams_said(text: str, leagues: set) -> list:
    """`[(words, {(league, key)})]`: every team of `leagues` the text names,
    by any name, by what the press shortens it to, and by an everyday
    nickname written with a capital ("Warriors")."""
    out = []
    for _at, said, found in _said_teams(text):
        found = {t for t in found if t[0] in leagues}
        if found:
            out.append((said, found))
    have = {k for _said, found in out for _lg, k in found}
    for word in set(_key(text).split()) & set(SAID_SHORT):
        full = SAID_SHORT[word]
        found = {t for t in _index()[0].get(full, ()) if t[0] in leagues}
        if found and full not in have:
            out.append((word, found))
    for word in sorted(_capitalised(text) & set(_everyday())):
        found = {t for t in _everyday()[word] if t[0] in leagues}
        if found and not {k for _lg, k in found} & have:
            out.append((word, found))
    return out


def names_team(label: str, text: str) -> bool:
    """Whether `text` names the team `label` is, by any of its names or an
    everyday nickname written with a capital: "Warriors", which a list of
    names worth searching for leaves out. False when `label` is no team."""
    ours = {t for found in named_teams(label) for t in found}
    if not ours:
        return False
    return any(found & ours for _said, found in
               _teams_said(text, {lg for lg, _k in ours}))


def _place_of(key: str) -> str:
    """A pro team's place: its key less its nickname."""
    import category_seed

    words = key.split()
    two = key.endswith(category_seed._TWO_WORD_NICKNAMES)  # noqa: SLF001
    return " ".join(words[:-2] if two else words[:-1])


def unsupported_teams(text: str, evidence: str, leagues: Iterable[str],
                      allowed: str = "") -> list:
    """The teams `text` names that `evidence` does not, as the words they
    were said in (§1022). Code, no model, and it leans towards silence: a
    team counts as named by any of its names, by the same word, by its place
    when that place has one team in the league ("Golden State"), or by being
    `allowed` (a subject something other than the headlines tied in)."""
    leagues = set(leagues or ()) & set(LEAGUE_NODES)
    if not leagues or not (text or "").strip():
        return []
    given = f"{evidence} . {allowed}"
    padded = f" {_key(given)} "
    keys = {k for _said, found in _teams_said(given, leagues) for _lg, k in found}
    key_words = {w for k in keys for w in k.split()}
    places = {_place_of(k) for k in keys} - {""}
    everyday = _everyday()
    known: dict = {}
    for teams in list(_index()[0].values()) + list(everyday.values()):
        for lg, k in teams:
            known.setdefault(lg, set()).add(k)
    out = []
    for said, found in _teams_said(text, leagues):
        if f" {said} " in padded or {k for _lg, k in found} & keys:
            continue
        if said in places:
            continue        # "Houston", of a story that named the Rockets
        if said in everyday and said in key_words:
            continue        # "Tigers", of a story that named LSU's
        for lg, k in found:
            place = _place_of(k)
            if (lg not in COLLEGE and place and f" {place} " in padded
                    and sum(_place_of(o) == place for o in known.get(lg, ())) == 1):
                break
        else:
            out.append(said)
    return out


def _chain(category: str) -> set:
    """The category and every node above it, or an empty set."""
    if not category:
        return set()
    try:
        import topics

        tree = topics.category_tree()
        return {category, *tree.ancestors(category)}
    except Exception:  # noqa: BLE001 - no narrowing
        return {category}


def _sports(category: str, chain: set, text: str) -> bool:
    """Whether the episode is a sports episode: its category under sports,
    or, with no category, its words read as sports."""
    if category:
        return "sports" in chain
    try:
        import topics

        return "sports" in topics.picture_facets(text or "")
    except Exception:  # noqa: BLE001
        return False


def _fits(league: str, chain: set) -> bool:
    """Whether a team of `league` can be this episode's: a category under a
    league node keeps that league; under a sport, that sport."""
    leagues = {lg for lg, nodes in LEAGUE_NODES.items() if chain & set(nodes)}
    if leagues:
        return league in leagues
    sports = {s for s in SPORT_NODE.values() if s in chain}
    if sports:
        return SPORT_NODE[league] in sports
    return True


def _college_order(text: str, leagues: set) -> list:
    """The college leagues to try for a school, the one its words name
    first: women's, then football or basketball, then football, men's and
    women's basketball."""
    words = set(_key(text).split())
    order = []
    if words & _WOMEN_WORDS:
        order.append("ncaaw")
    if words & _FOOTBALL_WORDS:
        order.append("ncaaf")
    if words & _BASKETBALL_WORDS:
        order.append("ncaab")
    order += [lg for lg in COLLEGE if lg not in order]
    return [lg for lg in order if lg in leagues]


def subjects(text: str, category: str = "", game: Optional[dict] = None) -> list:
    """The teams an episode is about, as `[[(league, key), ...] per team]` -
    each team's possible leagues, best first - or [] (the rules of
    `for_episode`, without asking which logos are live)."""
    _names, nodes = _index()
    if game:
        league = str(game.get("league") or "")
        sides = [game.get("home"), game.get("away")]
        if league not in HOME_FIRST:
            sides.reverse()
        out = []
        for side in sides:
            hit = [t for t in (named_teams(str(side or "")) or [set()])[0]
                   if t[0] == league]
            if not hit:
                return []
            out.append(hit[:1])
        return out
    chain = _chain(category)
    if not _sports(category, chain, text):
        return []
    teams: list = []
    if category in nodes:
        teams.append((-1, {nodes[category]}))
    teams += _mentions(text)
    # An everyday nickname written with a capital: a team where the
    # category names its league ("Eagles beat the Cowboys" under the NFL);
    # anywhere else in sports, a team we cannot place, so no logo at all -
    # "Lakers and Chiefs both win" must not wear the Lakers alone.
    covered = {k for _at, options in teams for _lg, k in options}
    words = _key(text).split()
    whole = f" {' '.join(words)} "
    for word in _capitalised(text) & set(_everyday()):
        # Already said by a team's whole name: "Pittsburgh Panthers" is not
        # Carolina's, nor "Louisville Cardinals" a team we cannot place
        # (§1026).
        if any(k.endswith(f" {word}") and f" {k} " in whole for k in covered):
            continue
        options = {t for t in _everyday()[word] if t[1] not in covered}
        if not options:
            continue
        placed = {t for t in options
                  if chain & set(LEAGUE_NODES.get(t[0], ()))}
        if placed:
            teams.append((words.index(word) if word in words else len(words), placed))
        elif any(_fits(t[0], chain) for t in options):
            return []
    kept: dict = {}
    for _at, options in sorted(teams, key=lambda t: t[0]):
        fitting = {t for t in options if _fits(t[0], chain)}
        if not fitting:
            continue
        # One team is one school or club, whatever its sports.
        ident = sorted(k for _lg, k in fitting)[0]
        kept.setdefault(ident, set()).update(fitting)
    if not 1 <= len(kept) <= 2:
        return []
    out = []
    for options in kept.values():
        leagues = {lg for lg, _k in options}
        key = next(iter(options))[1]
        order = (_college_order(text, leagues) if leagues <= set(COLLEGE)
                 else sorted(leagues))
        out.append([(lg, key) for lg in order])
    if len(out) == 2:
        # Two teams are a game: one sport, so the logos are a pair.
        shared = [lg for lg, _k in out[0] if lg in {l2 for l2, _ in out[1]}]
        if not shared:
            return []
        out = [[(lg, team[0][1]) for lg in shared] for team in out]
    return out


def for_episode(text: str, category: str = "", game: Optional[dict] = None) -> list:
    """The logos an episode wears: `[{"team", "league", "key", "crc"}]`, at
    most two, or [] (TEAM_LOGOS.md step 2, §820).

    1. **A game** (`game`: `{"league", "home", "away"}` from a sweep card):
       both teams, away first (home first in soccer).
    2. **One team the episode is about**: the episode's category is that
       team's node, or the words name exactly one team.
    3. **Two teams named in one sport** read as a game: both, in the order
       named.
    4. **Otherwise none**: no sports category, three or more teams (a
       league-wide story), two teams in different sports, a player story
       naming no team.

    Names are whole and the longest wins ("Miami Heat"); an everyday
    nickname alone ("Heat", "Eagles") names nobody; the category keeps only
    teams of its league or sport. **A pair is both or none**: one side with
    no approved logo draws neither, so one team never looks like the
    subject. Only approved logos (`logo_for`); never the network.
    """
    if not enabled() or not _exists():
        return []
    try:
        teams = subjects(text, category, game)
    except Exception:  # noqa: BLE001 - a logo is never worth a page
        log.exception("team logos: could not decide for an episode")
        return []
    if not teams:
        return []
    _index()
    ours = {t: (name,) for t, name in (_INDEX.get("said") or {}).items()}
    if len(teams) == 2:
        for lg in [lg for lg, _k in teams[0]]:
            pair = [(lg, team[[l for l, _ in team].index(lg)][1]) for team in teams]
            found = [logo_for(*t) for t in pair]
            if all(found):
                return [_shown(f, ours) for f in found]
        return []
    for lg, key in teams[0]:
        found = logo_for(lg, key)
        if found:
            return [_shown(found, ours)]
    return []


def _shown(found: dict, ours: dict) -> dict:
    """A logo as a response carries it (`logos`): the team's name, its
    league and the address of the file."""
    return {"team": ours.get((found["league"], found["key"]), ("",))[0],
            "league": found["league"], "key": found["key"],
            "crc": found["crc"],
            "url": url_for(found["league"], found["key"], found["crc"])}


def for_response(found: list) -> list:
    """`for_episode`'s answer as an API field: `[{team, league, url}]`."""
    return [{"team": f["team"], "league": f["league"], "url": f["url"]}
            for f in found or ()]


def attach(tiles: list) -> list:
    """Give every tile of a screen its `logos` (TEAM_LOGOS.md step 3, §821):
    a game card's two sides, else the tile's own when it has none yet (rows
    built without a `Topic`), from its question and title. In place; never
    raises. A card's league is its label ("NFL"), read back through
    `topics.LEAGUE_KEYS`."""
    if not tiles or not enabled():
        for tile in tiles or ():
            if isinstance(tile, dict):
                tile.setdefault("logos", [])
        return tiles
    try:
        import topics

        keys = topics.LEAGUE_KEYS
    except Exception:  # noqa: BLE001
        keys = {}
    for tile in tiles:
        if not isinstance(tile, dict):
            continue
        try:
            card = tile.get("card") or {}
            league = keys.get(str(tile.get("league") or ""), "")
            if card.get("home") and card.get("away") and league:
                tile["logos"] = for_response(for_episode(
                    "", game={"league": league, "home": card["home"],
                              "away": card["away"]}))
            elif "logos" not in tile:
                words = f"{tile.get('query') or ''} {tile.get('title') or ''}"
                tile["logos"] = for_response(
                    for_episode(words, str(tile.get("category") or "")))
        except Exception:  # noqa: BLE001 - a logo is never worth a screen
            log.exception("team logos: could not attach to a tile")
            tile.setdefault("logos", [])
    return tiles


# ------------------------------------------- the picker and the share cards --
#
# Step 4 of TEAM_LOGOS.md (§822). The follow screen's teams wear their
# logos (the owner: "If people are selecting sports teams, it should show
# the logo, and the name of the team below the logo"), and a shared
# episode's drawn pictures carry the same logos the player shows.

def for_team(label: str, league_label: str = "") -> str:
    """The logo address of the team a follow-screen label names, or "".
    `league_label` is the league the screen lists it under ("NFL"); a name
    two leagues share is read in that one. Only a live logo; never raises."""
    if not label or not enabled():
        return ""
    try:
        import topics

        names, _nodes = _index()
        league = (_picker_league(league_label or "")
                  or topics.LEAGUE_KEYS.get(league_label or "", ""))
        # A picker-only league's teams are read only under that league.
        teams = ((_INDEX.get("picker") or {}).get(_key(label)) or set()
                 if league in PICKER_ONLY else names.get(_key(label)) or set())
        if league:
            teams = {t for t in teams if t[0] == league}
        for lg, key in sorted(teams):
            found = logo_for(lg, key)
            if found:
                return url_for(lg, key, found["crc"])
    except Exception:  # noqa: BLE001 - a logo is never worth a page
        log.exception("team logos: could not read a team's logo")
    return ""


def dress_follow_tree(tree: dict) -> dict:
    """`topics.follow_tree()` with a `logo` on each team that has a live
    one. A new dict - the tree is shared and memoised - and the tree itself
    when nothing is live, so a deployment without logos pays nothing."""
    if not tree or not enabled() or not _exists():
        return tree
    try:
        held = store()
        held.refresh_if_changed()
        if not held.live():
            return tree
    except Exception:  # noqa: BLE001
        return tree
    import company_logos
    import topics

    worlds = []
    for world in tree.get("worlds") or ():
        subs = []
        for sub in world.get("subtopics") or ():
            more = []
            # A team listed straight under a league subject ("NFL" as a
            # subtopic, its teams its own children) carries no `under`: the
            # subject is its league (§830). Under anything that is not a
            # league it is read in none, as before.
            home = (sub.get("label", "") if sub.get("label", "") in topics.LEAGUE_KEYS
                    or _picker_league(sub.get("label", "")) else "")
            for m in sub.get("more") or ():
                league_label = m.get("under") or home
                logo = for_team(m.get("label", ""), league_label) if league_label else ""
                if not logo and not m.get("logo"):
                    # A company under its heading (§927): the picker only.
                    logo = company_logos.for_company(
                        m.get("label", ""), m.get("under") or sub.get("label", ""))
                    if logo and company_logos.ground_of(m.get("label", "")) == "dark":
                        m = {**m, "logo_ground": "dark"}
                more.append({**m, "logo": logo} if logo else m)
            subs.append({**sub, "more": more})
        worlds.append({**world, "subtopics": subs})
    return {**tree, "worlds": worlds}


def picture_bytes(found: list) -> list:
    """The image bytes of `for_episode`'s logos, in order, for drawing onto
    a picture (`link_preview`). A logo whose file cannot be read is left
    out, and a game missing one side draws neither - a pair or nothing,
    as `for_episode` decides. Never raises."""
    out = []
    try:
        held = store() if found and _exists() else None
        for f in found or ():
            got = held.live_blob(f["league"], f["key"]) if held else None
            if got:
                out.append(got[0])
    except Exception:  # noqa: BLE001
        log.exception("team logos: could not read a logo's file")
        return []
    return out if len(out) == len(found or ()) else []
