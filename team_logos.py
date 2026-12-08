"""Team logos: the data layer (TEAM_LOGOS.md, PROBLEMS.md §812).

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
}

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
}


def our_teams() -> dict:
    """`{(league, team key): (name as said, frozenset of name keys)}`: every
    team FAM can follow, with every name it is known by. Memory only.

    - the four major leagues from the tree's seed (`category_seed`), by full
      name, plus the teams `LEFT_TO_GROW` keeps out of the tree;
    - the power-conference schools in all three college leagues, by each of
      their names with and without the nickname (`power_conferences`);
    - the WNBA and the soccer clubs from `followable_teams.SEEDED`, with
      each club's other names (`CLUB_NAMES`);
    - whatever else the provider's catalogue holds in memory
      (`followable_teams.known`), by its one name.
    """
    import category_seed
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
    clubs: dict = {}
    for other, club in followable_teams.CLUB_NAMES.items():
        clubs.setdefault(club, []).append(other)
    for league, names in followable_teams.SEEDED.items():
        for name in names:
            add(league, name, clubs.get(name, ()))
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


def match(league: str, ours: dict, theirs: list) -> list:
    """Pair our teams in `league` with TheSportsDB's rows, by name only.

    One row naming one team is a match. A team two rows name is ambiguous
    (both offered to the person); a row two of our teams claim is ambiguous
    for both; a team nothing names is missing. Never by similarity: a near
    name is how Miami (OH)'s logo would land on Miami (FL)."""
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
    out = []
    for key, (said, _names) in sorted(teams.items()):
        hits = found[key]
        brief = [{"id": str(r["idTeam"]), "name": r.get("strTeam") or ""}
                 for r in hits]
        if not hits:
            out.append(Match(league, key, said, STATUS_MISSING))
        elif len(hits) > 1 or len(claimed[str(hits[0]["idTeam"])]) > 1:
            out.append(Match(league, key, said, STATUS_AMBIGUOUS, candidates=brief))
        else:
            out.append(Match(league, key, said, "", row=hits[0], candidates=brief))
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
        self.path = data_path("TEAM_LOGOS_DB", "team_logos.db", path)
        self._local = threading.local()
        self._live: dict = {}
        self._data_version = -1
        self._checked_at = 0.0
        conn = self._conn()
        conn.execute(
            """CREATE TABLE IF NOT EXISTS team_logos (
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
            if not store_db.enabled():
                conn.execute("PRAGMA journal_mode=WAL")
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
            f"SELECT {self._COLUMNS} FROM team_logos"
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
        sql = f"SELECT {self._COLUMNS} FROM team_logos"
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
            f"SELECT {column}, {mime} FROM team_logos"
            " WHERE league = ? AND team_key = ?", (league, key)).fetchone()
        if not r or r[0] is None:
            return None
        data = image_store.resolve_bytes(bytes(r[0]))
        return (data, r[1] or "image/png") if data else None

    def counts(self) -> dict:
        out: dict = {}
        for league, status, n in self._conn().execute(
                "SELECT league, status, COUNT(*) FROM team_logos"
                " GROUP BY league, status").fetchall():
            out.setdefault(league, {})[status] = int(n)
        return out

    def reload(self) -> None:
        """Rebuild the live map: `{(league, key): crc}`. After every write,
        and when another process wrote (`refresh_if_changed`)."""
        try:
            rows = self._conn().execute(
                "SELECT league, team_key, crc FROM team_logos"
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
        if store_db.enabled():
            self.reload()
            return
        try:
            version = self._conn().execute("PRAGMA data_version").fetchone()[0]
        except Exception:  # noqa: BLE001
            return
        if version != self._data_version:
            self._data_version = version
            self.reload()

    def live(self) -> dict:
        return dict(self._live)

    # -- writing -----------------------------------------------------------

    def _upsert(self, league: str, key: str, **values) -> None:
        now = time.time()
        values.setdefault("updated_at", now)
        existing = self._conn().execute(
            "SELECT 1 FROM team_logos WHERE league = ? AND team_key = ?",
            (league, key)).fetchone()
        if existing:
            sets = ", ".join(f"{k} = ?" for k in values)
            self._conn().execute(
                f"UPDATE team_logos SET {sets} WHERE league = ? AND team_key = ?",
                (*values.values(), league, key))
        else:
            values.setdefault("status", STATUS_MISSING)
            cols = ["league", "team_key", *values]
            self._conn().execute(
                f"INSERT INTO team_logos ({', '.join(cols)})"
                f" VALUES ({', '.join('?' for _ in cols)})",
                (league, key, *values.values()))

    def note(self, m: Match, now: Optional[float] = None) -> None:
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
        why = ("no team of that name in TheSportsDB's list" if m.status == STATUS_MISSING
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
        if action == "approve":
            if row.pending:
                self._conn().execute(
                    "UPDATE team_logos SET image = pending_image, mime = pending_mime,"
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
            self._upsert(league, key, status=STATUS_BLOCKED,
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

    def remember_run(self, result: dict) -> None:
        self._conn().execute("INSERT INTO runs (at, result) VALUES (?, ?)",
                             (time.time(), json.dumps(result)))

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


def _exists() -> bool:
    """Whether there is a store to read, without creating one."""
    if _STORE is not None:
        return True
    try:
        return store_db.has_tables(data_path("TEAM_LOGOS_DB", "team_logos.db"))
    except Exception:  # noqa: BLE001
        return False


# -------------------------------------------------------------- the read --

def enabled() -> bool:
    return bool(getattr(settings, "team_logos", True))


def logo_for(league: str, key: str) -> Optional[dict]:
    """The approved logo of one team, or None: `{league, key, crc}`. Only a
    `live` row is ever returned, and nothing with `TEAM_LOGOS=0`. Memory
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
        return False, "TEAM_LOGOS=0"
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


async def refresh(leagues: Optional[Iterable[str]] = None, *,
                  pause: Optional[float] = None,
                  held: Optional[LogoStore] = None) -> dict:
    """Read each league's list, match it to our teams and store new badges.
    One list request per league; a download only when a badge's address
    changed. `pause` seconds between requests keeps inside TheSportsDB's
    100 a minute. Returns a summary; never raises."""
    ok, why = configured()
    if not ok:
        return {"ran": False, "why": why}
    held = held or store()
    pause = settings.team_logos_pause_seconds if pause is None else pause
    timeout = TIMEOUT_SECONDS
    ours = our_teams()
    summary: dict = {"ran": True, "leagues": {}, "errors": []}
    for league in (list(leagues) if leagues else list(LEAGUES)):
        league_id = LEAGUES.get(league)
        if not league_id:
            continue
        tally = {"teams": 0, "stored": 0, "unchanged": 0, "unusable": 0,
                 STATUS_MISSING: 0, STATUS_AMBIGUOUS: 0}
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
    ours = our_teams()
    if (league, key) not in ours:
        return {"ok": False, "why": "not one of our teams"}
    timeout = TIMEOUT_SECONDS
    row = await _lookup(str(sportsdb_id).strip(), timeout)
    if not row:
        return {"ok": False, "why": "TheSportsDB has no team with that id"}
    done = await _take(held, league, key, ours[(league, key)][0], row, timeout,
                       assigned=True)
    found = held.get(league, key)
    return {"ok": done == "stored", "status": found.status if found else "",
            "why": "" if done == "stored" else (found.reason if found else done)}


def due(held: LogoStore, now: Optional[float] = None) -> bool:
    last = held.last_run()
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
        except Exception:  # noqa: BLE001 - the loop outlives one bad run
            log.exception("team logos: refresh failed")
        await asyncio.sleep(every)


def health() -> dict:
    ok, why = configured()
    out = {"configured": ok, "why": why, "enabled": enabled()}
    if _exists():
        try:
            held = store()
            out["counts"] = held.counts()
            out["last_run"] = held.last_run()
        except Exception:  # noqa: BLE001
            log.exception("team logos: could not report")
    return out
