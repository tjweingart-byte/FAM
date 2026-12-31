"""Every team FAM knows, once: what a team *is* (PROBLEMS.md §1025).

Phase 1 of the team identity plan (docs/team-identity-audit.md). A nickname
is never an identity: "Bears" is Chicago, Cal, Baylor and more. A team is a
`Team` with a `team_id`, and everything that needs to know which one is meant
reads it here.

**A merge, never a new list.** The teams are read from the tables that
already hold them - the four major leagues (`category_seed`), every
Division I school in each league it plays (`college_conferences`), the WNBA,
the clubs and the picker's leagues (`followable_teams`). Add a team there and
it is here. `episode_logos.our_teams` is a reading of this module.

**`team_id`** says the league and the team: `ncaaf-california`,
`nfl-chicago-bears`. The league says the sport, the level and the gender, so
one school's football and two basketball teams are three teams. A club's
begins with its sport (`soccer-tottenham-hotspur`), because clubs go up and
down. An id is kept for good: `team_ids.json` lists every one ever given
(`tools/team_registry_report.py --write`), and a test fails if one goes.
A team that changes its name keeps its id through `KEPT_IDS`.

**The collision index is derived.** `Registry.index` maps every name to the
ids it may mean. Nobody lists the confusing names by hand;
`docs/team-names-shared.md` is generated from it.

**The feed's ids** (`Registry.by_provider`) are read from BALLDONTLIE's
catalogues when a sweep has already read them. This module never asks for
one: memory only, no network, no model.
"""
from __future__ import annotations

import json
import logging
import pathlib
import threading
from dataclasses import dataclass, field, replace

log = logging.getLogger("fam.teams")

IDS_PATH = pathlib.Path(__file__).resolve().parent / "team_ids.json"

#: league -> (sport, level, gender, what a listener calls it, id prefix).
LEAGUES = {
    "nfl": ("football", "pro", "men", "NFL", "nfl"),
    "nba": ("basketball", "pro", "men", "NBA", "nba"),
    "wnba": ("basketball", "pro", "women", "WNBA", "wnba"),
    "mlb": ("baseball", "pro", "men", "MLB", "mlb"),
    "nhl": ("hockey", "pro", "men", "NHL", "nhl"),
    "ncaaf": ("football", "college", "men", "College football", "ncaaf"),
    "ncaab": ("basketball", "college", "men", "College basketball", "ncaab"),
    "ncaaw": ("basketball", "college", "women", "Women's college basketball", "ncaaw"),
    "epl": ("soccer", "pro", "men", "Premier League", "soccer"),
    "laliga": ("soccer", "pro", "men", "La Liga", "soccer"),
    "bundesliga": ("soccer", "pro", "men", "Bundesliga", "soccer"),
    "ucl": ("soccer", "pro", "men", "Champions League", "soccer"),
    "mls": ("soccer", "pro", "men", "MLS", "soccer"),
    "f1": ("motorsport", "pro", "", "Formula 1", "f1"),
    "indycar": ("motorsport", "pro", "", "IndyCar", "indycar"),
    "nascar": ("motorsport", "pro", "", "NASCAR", "nascar"),
    "ipl": ("cricket", "pro", "men", "IPL", "ipl"),
    "euroleague": ("basketball", "pro", "men", "EuroLeague", "euroleague"),
}
COLLEGE = ("ncaaf", "ncaab", "ncaaw")

#: A team's id kept through a new name or a new city: `{id its name would
#: give now: the id it was given first}`.
KEPT_IDS: dict = {}

#: Other names of our teams where no rule reaches: a nickname written as a
#: number, a city a team has left, a sponsor. Our name -> theirs. First
#: gathered for TheSportsDB's spellings (`episode_logos`).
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

#: What the press shortens a major-league team to: short -> full name.
SAID_SHORT = {
    "76ers": "philadelphia sixers", "cavs": "cleveland cavaliers",
    "mavs": "dallas mavericks", "dubs": "golden state warriors",
    "gsw": "golden state warriors", "niners": "san francisco 49ers",
    "bucs": "tampa bay buccaneers", "pats": "new england patriots",
    "jags": "jacksonville jaguars", "habs": "montreal canadiens",
    "yanks": "new york yankees",
}

#: Short forms headlines use for a school that no table holds, because each
#: is another school's or another team's too. They only ever make a name
#: ambiguous: no reader takes one as the school.
SHORT_FORMS = {
    "Ohio State": ("OSU",), "Oklahoma State": ("OSU",), "Oregon State": ("OSU",),
    "South Carolina": ("USC", "Carolina"), "North Carolina": ("Carolina", "UNC"),
    "Kansas State": ("KSU",), "Kent State": ("KSU",), "Kennesaw State": ("KSU",),
    "Michigan State": ("MSU",), "Mississippi State": ("MSU",), "Missouri State": ("MSU",),
    "Arizona State": ("ASU",), "Appalachian State": ("ASU",), "Alabama State": ("ASU",),
}

#: The last word of a club's name that headlines use alone.
_CLUB_WORDS = frozenset({"united", "city", "rovers", "albion"})
_TWO_WORD = ("sox", "leafs", "jays", "blazers", "jackets", "wings", "knights")


@dataclass(frozen=True)
class Team:
    team_id: str
    #: The leagues it plays in, its own first (a club's, then Europe's).
    leagues: tuple
    sport: str
    level: str                      # "pro" or "college"
    gender: str                     # "men", "women", or "" where neither
    #: The city, state or school before the nickname; "" for a club.
    place: str
    #: The school as `college_conferences` keys it, shared by its three
    #: teams; "" for any other.
    school: str
    nickname: str
    #: "California Golden Bears". Only Team Penske shares its full name, with
    #: its own side in the other series.
    display_name: str
    #: How the first mention may say it aloud: "Cal", else the full name.
    spoken_name: str
    #: Names that mean this team inside its league.
    names: tuple
    #: Every name it goes by, shared or not, lower case ("bears").
    aliases: frozenset = frozenset()

    @property
    def league(self) -> str:
        return self.leagues[0]

    @property
    def club(self) -> str:
        """Who it belongs to: a school's three teams are one club."""
        return f"school:{self.school}" if self.school else self.team_id


@dataclass(frozen=True)
class Mention:
    start: int                      # word positions, end excluded
    end: int
    alias: str
    team_ids: tuple


@dataclass
class Registry:
    teams: dict
    #: alias -> the ids it may mean, in order.
    index: dict = field(default_factory=dict)
    #: (provider, league, the provider's id) -> team_id.
    provider: dict = field(default_factory=dict)
    #: {league: [names]} the feed gave that no team here answers to.
    unmatched: dict = field(default_factory=dict)
    _first: dict = field(default_factory=dict)

    def get(self, team_id: str):
        return self.teams.get(team_id)

    def candidates(self, name: str) -> tuple:
        """Every team a name may mean, none of them preferred."""
        return self.index.get(norm(name), ())

    def clubs(self, team_ids) -> frozenset:
        return frozenset(self.teams[t].club for t in team_ids)

    def shared(self, name: str) -> bool:
        """Whether a name means more than one club - "Bears", not "Gonzaga",
        whose teams are one school in two sports."""
        return len(self.clubs(self.candidates(name))) > 1

    def by_provider(self, league: str, provider_id, provider: str = "balldontlie") -> str:
        """The team a feed's row is, or ""."""
        return self.provider.get((provider, league, str(provider_id)), "")

    def mentions(self, text: str) -> list:
        """Where a text names teams, the longest name at each place, left to
        right: "Cal Poly" is never "Cal". Each says every team the name may
        mean; choosing between them is not done here."""
        words = words_in(text)
        out, i = [], 0
        while i < len(words):
            for alias in self._first.get(words[i], ()):
                if words[i:i + len(alias)] == alias:
                    said = " ".join(alias)
                    out.append(Mention(i, i + len(alias), said, self.index[said]))
                    i += len(alias)
                    break
            else:
                i += 1
        return out


def words_in(text: str) -> tuple:
    import college_conferences

    return college_conferences.words_in(text)


def norm(name: str) -> str:
    return " ".join(words_in(name))


def _slug(name: str) -> str:
    return "-".join(words_in(str(name or "").replace("'", "").replace(".", "")))


def _id(league: str, name: str) -> str:
    made = f"{LEAGUES[league][4]}-{_slug(name)}"
    return KEPT_IDS.get(made, made)


def _spellings(names) -> frozenset:
    """Names as `index` keys them, with and without their points and
    apostrophes: "D.C. United" is "d c united" and "dc united"."""
    out = set()
    for name in names:
        for said in (name, str(name).replace(".", "").replace("'", "").replace("\u2019", "")):
            out.add(norm(said))
    out.discard("")
    return frozenset(out)


def _split(full: str) -> tuple:
    """`(place, nickname)` of a major-league team's full name."""
    import category_seed

    words = full.split()
    two = full.lower().endswith(category_seed._TWO_WORD_NICKNAMES)  # noqa: SLF001
    drop = 2 if two else 1
    if len(words) <= drop:
        return "", full
    return " ".join(words[:-drop]), " ".join(words[-drop:])


def _short_nickname(nickname: str) -> tuple:
    """The nickname, and the last word a headline cuts it to ("Golden
    Bears", "Bears"; "Red Sox", "Sox") - only a plural: "Tide", "Green" and
    "Wave" are said of anything."""
    last = nickname.split()[-1] if nickname else ""
    if last and last != nickname and (last.lower().endswith("s") or last.lower() in _TWO_WORD):
        return nickname, last
    return (nickname,) if nickname else ()


def _pro(league: str, full: str, extra=()) -> Team:
    sport, level, gender, _label, _prefix = LEAGUES[league]
    names = (full, *ALSO_CALLED.get(full, ()), *extra)
    place, nickname = _split(full)
    return Team(_id(league, full), (league,), sport, level, gender, place, "",
                nickname, full, full, tuple(dict.fromkeys(names)),
                _spellings([*names, place, *_short_nickname(nickname),
                            *(_split(n)[1] for n in names)]))


def _club(league: str, name: str, extra=()) -> Team:
    """A side known by its whole name: a soccer club, a racing team."""
    sport, level, gender, _label, _prefix = LEAGUES[league]
    names = tuple(dict.fromkeys((name, *extra)))
    last = name.split()[-1].lower()
    return Team(_id(league, name), (league,), sport, level, gender, "", "", "", name, name,
                names, _spellings([*names, *((last,) if last in _CLUB_WORDS else ())]))


def _college(league: str, school: str) -> Team:
    import college_conferences as cc
    import power_conferences as pc

    sport, level, gender, _label, _prefix = LEAGUES[league]
    nickname = cc.nickname(school)
    said = list(cc.names_of(school))
    names = [*said, *(f"{n} {nickname}" for n in said)]
    full = cc.full_name(school)
    bare = school.split(" (")[0]                 # "Miami (OH)" is said "Miami"
    short = _short_nickname(nickname)
    more = [*names, bare, *short, *SHORT_FORMS.get(school, ()),
            *(f"{n} {s}" for n in (*said, bare) for s in short)]
    return Team(_id(league, school), (league,), sport, level, gender,
                pc.display(school) if school.islower() else school, school,
                nickname, full, full, tuple(dict.fromkeys(names)), _spellings(more))


def _seed_teams() -> dict:
    """Every team of the repo's own tables, by id."""
    import category_seed
    import college_conferences as cc
    import followable_teams as ft

    teams: dict = {}

    def add(team: Team) -> None:
        had = teams.get(team.team_id)
        if had is None:
            teams[team.team_id] = team
        elif team.league not in had.leagues:
            teams[team.team_id] = replace(
                had, leagues=had.leagues + (team.league,),
                names=tuple(dict.fromkeys(had.names + team.names)),
                aliases=had.aliases | team.aliases)

    rosters = (("nfl", category_seed.NFL_TEAMS), ("nba", category_seed.NBA_TEAMS),
               ("mlb", category_seed.MLB_TEAMS), ("nhl", category_seed.NHL_TEAMS))
    shorts: dict = {}
    for short, full in category_seed.team_short_names().items():
        shorts.setdefault(full, []).append(short)
    for short, full in SAID_SHORT.items():
        shorts.setdefault(full, []).append(short)
    for full, node in category_seed.all_teams().items():
        league = next((lg for lg, roster in rosters if node and node in roster), "") or next(
            (lg for lg, names in category_seed.LEFT_LEAGUE.items() if full in names), "")
        if league not in LEAGUES:
            continue
        said = " ".join(w if w[:1].isdigit() else w.capitalize() for w in full.split())
        team = _pro(league, said)
        add(replace(team, aliases=team.aliases | _spellings(shorts.get(full, ()))))
    for league in COLLEGE:
        for full, _conference in cc.teams(league):
            add(_college(league, cc.school_of(full)))
    clubs: dict = {}
    for other, club in ft.CLUB_NAMES.items():
        clubs.setdefault(club, []).append(other)
    for table in (ft.SEEDED, ft.PICKER_SEEDED):
        for league, names in table.items():
            if league not in LEAGUES:
                continue                        # the UFC's are divisions, not teams
            make = _pro if league in ("mlb", "nhl", "wnba", "ipl") else _club
            for name in names:
                add(make(league, name, (*clubs.get(name, ()), *ALSO_CALLED.get(name, ()),
                                        *ALSO_CALLED_IN.get((league, name), ()))))
    return teams


def _indexed(teams: dict) -> Registry:
    index: dict = {}
    for team_id, team in teams.items():
        for alias in team.aliases:
            index.setdefault(alias, []).append(team_id)
    out = Registry(teams, {a: tuple(sorted(ids)) for a, ids in index.items()})
    first: dict = {}
    for alias in sorted(out.index, key=lambda a: (-len(a.split()), a)):
        words = tuple(alias.split())
        first.setdefault(words[0], []).append(words)
    out._first = {w: tuple(rows) for w, rows in first.items()}
    return out


def _spoken(reg: Registry) -> dict:
    """A school's short name where it means no other club and no place:
    "Gonzaga", "Cal"; never "Michigan", "Miami" or "Army", nor one of them
    with a label after it ("Miami FL")."""
    import college_conferences as cc
    import followable_teams as ft
    import power_conferences as pc

    out = {}
    for team_id, team in reg.teams.items():
        if not team.school:
            out[team_id] = team if not reg.shared(team.display_name) else replace(
                team, spoken_name=f"{team.display_name} in {LEAGUES[team.league][3]}")
            continue
        said = team.display_name
        first = norm(team.school.split(" (")[0]) + " "
        # "Miami" and "USC" alone are two schools, "Saint Louis" a city as it
        # is heard: those say their nickname the first time.
        if reg.shared(first) or reg.shared(first.replace("saint ", "st ", 1)):
            out[team_id] = team
            continue
        for name in cc.names_of(team.school):
            key = norm(name)
            if (key.startswith(first) or name.endswith((" St", " St.")) or "(" in name or reg.shared(name)
                    or key in ft._EVERYDAY_SCHOOLS                    # noqa: SLF001
                    or ft._bare_place(key)):                          # noqa: SLF001
                continue
            said = pc.display(name) if name.islower() else name
            break
        out[team_id] = replace(team, spoken_name=said)
    return out


_LOCK = threading.Lock()
_SEED: list = []
_CURRENT: dict = {"stamp": None, "registry": None}


def seed() -> Registry:
    """The registry of the repo's own tables: the same on every machine."""
    if not _SEED:
        with _LOCK:
            if not _SEED:
                reg = _indexed(_seed_teams())
                reg.teams = _spoken(reg)
                _SEED.append(reg)
    return _SEED[0]


def _feed() -> dict:
    """`{league: rows}` of the catalogues the scoreboard already holds."""
    try:
        import balldontlie_scores as bs

        return {lg: (at, list((rows or {}).values()))
                for lg, (at, rows) in list(bs.TEAMS.items()) if lg in LEAGUES}
    except Exception:  # noqa: BLE001 - the tables alone still answer
        log.exception("team registry: could not read the feed's catalogues")
        return {}


def match_row(reg: Registry, league: str, row: dict) -> str:
    """The team of `league` a feed's row is, by its full name and never by
    its nickname: a guess here is a wrong team everywhere. "" for none."""
    import category_seed
    import college_conferences as cc

    full = str(row.get("full_name") or row.get("display_name") or row.get("name") or "")
    if league in COLLEGE:
        school = cc.school_of(full)
        found = _id(league, school) if school else ""
        return found if found in reg.teams else ""
    said = category_seed.team_named(full) if league in ("nfl", "nba", "mlb", "nhl") else ""
    for name in (full, said):
        hits = [t for t in reg.candidates(name) if league in reg.teams[t].leagues
                and norm(name) in _spellings(reg.teams[t].names)]
        if len(hits) == 1:
            return hits[0]
    return ""


def current() -> Registry:
    """The registry with the feed's ids and abbreviations, rebuilt when a
    catalogue is read again. Never the network."""
    feed = _feed()
    stamp = tuple(sorted((lg, at, len(rows)) for lg, (at, rows) in feed.items()))
    held = _CURRENT["registry"]
    if held is not None and _CURRENT["stamp"] == stamp:
        return held
    base = seed()
    if not stamp:
        return base
    with _LOCK:
        if _CURRENT["registry"] is not None and _CURRENT["stamp"] == stamp:
            return _CURRENT["registry"]
        teams, provider, unmatched = dict(base.teams), {}, {}
        for league, (_at, rows) in feed.items():
            for row in rows:
                team_id = match_row(base, league, row)
                if not team_id:
                    unmatched.setdefault(league, []).append(
                        str(row.get("full_name") or row.get("name") or "?"))
                    continue
                provider[("balldontlie", league, str(row.get("id")))] = team_id
                short = str(row.get("abbreviation") or "")
                if len(short) > 1:
                    had = teams[team_id]
                    teams[team_id] = replace(had, aliases=had.aliases | _spellings([short]))
        for league, names in unmatched.items():
            log.info("team registry: %d of the feed's %s sides are no team here: %s",
                     len(names), league, ", ".join(sorted(names)[:10]))
        reg = _indexed(teams)
        reg.provider, reg.unmatched = provider, unmatched
        _CURRENT.update(stamp=stamp, registry=reg)
        return reg


def given_ids() -> dict:
    """`{team_id: name}` for every id ever given."""
    return json.loads(IDS_PATH.read_text(encoding="utf-8"))
