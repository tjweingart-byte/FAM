"""Every team a listener can follow, and how a name is read as one (§746).

`category_seed.all_teams` holds the four major North American leagues'
teams, because the category tree is seeded with them, and
`power_conferences` the SEC, Big Ten, Big 12 and ACC schools. A follow of
anything else - a Premier League club, a WNBA team, Gonzaga - was a subject
that no fixture's side matched, so its games never reached the score strip
or Explore's Sports rail (the owner 12.3, after §739: "do both").

Two things live here, both read in memory only (no network, no model):

* **The other leagues' teams**: a seed (`SEEDED`) for the soccer leagues and
  the WNBA, so they can be found before the sweep has read a card, joined
  by every team BALLDONTLIE's own catalogue and day cards name for the
  leagues the sweep reads (`balldontlie_scores.TEAMS`, `CARDS`). A club
  promoted this season is on the provider's catalogue the first day its
  league is read; a seeded club that went down is still a club, with no
  games.
* **Short names for following** (`follow_nicknames`): "Celtics" is the Boston
  Celtics *when somebody follows it*. This list is not the category tree's
  `ALIASES`, which must stay strict - an alias there files every headline
  holding the word under that team ("Heat beat the Celtics"). A follow is
  deliberate, so a nickname may mean its team; one that is also an everyday
  subject ("Heat", "Bulls", "Eagles", "Tigers") or two teams ("Giants",
  "Kings", "Rangers") still needs its city.

A team is keyed by `key_of` its name: lower case, accents folded, and a
club's "FC"/"CF"/"AFC" dropped, so "FC Bayern München" and "Bayern Munchen"
are one key.
"""
from __future__ import annotations

import functools
import re
import time
import unicodedata

_WORD = re.compile(r"[a-z0-9]+")
#: A club's corporate letters, dropped from its key: "Real Madrid CF" is
#: Real Madrid, "AFC Bournemouth" Bournemouth.
_CLUB_LETTERS = frozenset({"fc", "cf", "afc"})

#: The leagues whose teams this module adds: every league the sweep reads
#: (`balldontlie_scores.SWEPT`) but the four the tree seeds. The label is
#: what the team search says beside a team.
LEAGUES = {"wnba": "WNBA", "epl": "Premier League", "laliga": "La Liga",
           "bundesliga": "Bundesliga", "ucl": "Champions League",
           "ncaab": "College basketball", "ncaaf": "College football",
           "ncaaw": "Women's college basketball",
           # §769: the three major-league teams the tree's seed cannot
           # hold (a name with "St." or one newer than the seed), and
           # whoever else the provider's own cards name.
           "mlb": "MLB", "nhl": "NHL"}
#: Soccer: a side is matched leniently (`same_team`), because the provider
#: and a listener say a club differently ("Tottenham" / "Tottenham Hotspur").
SOCCER = frozenset({"epl", "laliga", "bundesliga", "ucl", "fifa"})
#: College: a school is followed by its name alone ("Gonzaga").
COLLEGE = frozenset({"ncaab", "ncaaf", "ncaaw"})

#: The teams findable before the sweep has read a card. Soccer clubs as of
#: the 2025-26 seasons; the provider's catalogue adds whoever came up since.
SEEDED = {
    "mlb": ("St. Louis Cardinals",),
    "nhl": ("St. Louis Blues", "Utah Mammoth"),
    "wnba": ("Atlanta Dream", "Chicago Sky", "Connecticut Sun", "Dallas Wings",
             "Golden State Valkyries", "Indiana Fever", "Las Vegas Aces",
             "Los Angeles Sparks", "Minnesota Lynx", "New York Liberty",
             "Phoenix Mercury", "Seattle Storm", "Washington Mystics",
             "Toronto Tempo", "Portland Fire"),
    "epl": ("Arsenal", "Aston Villa", "AFC Bournemouth", "Brentford",
            "Brighton & Hove Albion", "Burnley", "Chelsea", "Crystal Palace",
            "Everton", "Fulham", "Leeds United", "Liverpool", "Manchester City",
            "Manchester United", "Newcastle United", "Nottingham Forest",
            "Sunderland", "Tottenham Hotspur", "West Ham United",
            "Wolverhampton Wanderers"),
    "laliga": ("Real Madrid", "Barcelona", "Atletico Madrid", "Athletic Club",
               "Real Sociedad", "Real Betis", "Sevilla", "Villarreal", "Valencia",
               "Girona", "Celta Vigo", "Osasuna", "Getafe", "Rayo Vallecano",
               "Mallorca", "Espanyol", "Alaves", "Elche", "Levante", "Real Oviedo"),
    "bundesliga": ("Bayern Munich", "Borussia Dortmund", "Bayer Leverkusen",
                   "RB Leipzig", "Eintracht Frankfurt", "VfB Stuttgart",
                   "Borussia Monchengladbach", "VfL Wolfsburg", "SC Freiburg",
                   "Werder Bremen", "Union Berlin", "Mainz", "Hoffenheim",
                   "Augsburg", "Heidenheim", "St Pauli", "Hamburger SV", "Koln"),
}

#: Other names a club goes by, to its seeded name: the provider's spelling
#: and the fans'. Only names that mean that club and nothing else - no
#: "Spurs", which is San Antonio's too.
CLUB_NAMES = {
    "man city": "Manchester City", "man united": "Manchester United",
    "man utd": "Manchester United",
    "tottenham": "Tottenham Hotspur", "wolves": "Wolverhampton Wanderers",
    "brighton": "Brighton & Hove Albion", "newcastle": "Newcastle United",
    "west ham": "West Ham United", "leeds": "Leeds United",
    "nottm forest": "Nottingham Forest", "bournemouth": "AFC Bournemouth",
    "villa": "Aston Villa", "barca": "Barcelona", "fc barcelona": "Barcelona",
    "atletico": "Atletico Madrid", "atletico de madrid": "Atletico Madrid",
    "athletic bilbao": "Athletic Club", "betis": "Real Betis",
    "bayern": "Bayern Munich", "bayern munchen": "Bayern Munich",
    "fc bayern munchen": "Bayern Munich", "dortmund": "Borussia Dortmund",
    "bvb": "Borussia Dortmund", "leverkusen": "Bayer Leverkusen",
    "gladbach": "Borussia Monchengladbach", "frankfurt": "Eintracht Frankfurt",
    "stuttgart": "VfB Stuttgart", "wolfsburg": "VfL Wolfsburg",
    "freiburg": "SC Freiburg", "cologne": "Koln", "1 fc koln": "Koln",
    "hamburg": "Hamburger SV", "leipzig": "RB Leipzig",
}

#: Nicknames that are also an everyday subject, never read as the team when
#: followed alone: the weather, animals, markets, politics, religion, music.
#: The city and nickname together are always the team.
EVERYDAY = frozenset({
    "heat", "thunder", "magic", "jazz", "wild", "lightning", "avalanche",
    "hurricanes", "flames", "stars", "bulls", "bears", "royals", "senators",
    "nationals", "rockets", "twins", "tigers", "lions", "sharks", "dolphins",
    "penguins", "eagles", "capitals", "devils", "predators", "saints",
    "patriots", "texans", "reds", "athletics", "guardians", "commanders",
    "sun", "sky", "storm", "fever", "mercury", "dream", "wings", "liberty",
    "fire", "tempo", "sparks", "aces", "chiefs", "cardinals", "blues",
    "rams", "colts", "browns", "jaguars", "pirates", "angels", "giants",
    "jets", "kings", "rangers", "panthers", "lynx", "mystics", "kraken",
    "islanders", "titans", "bills", "chargers", "raiders", "vikings",
    "falcons", "ravens", "orioles", "cubs", "mariners", "rays", "brewers",
    "marlins", "nets", "suns", "spurs", "hawks", "hornets", "warriors",
    "knights", "ducks", "oilers", "jets", "pelicans", "grizzlies", "bucks",
})
#: Places a school is named for that are also a state or a city people
#: follow for its own sake: "Michigan", "Houston" are never read as a school.
_PLACES = frozenset("""
alabama alaska arizona arkansas california colorado connecticut delaware
florida georgia hawaii idaho illinois indiana iowa kansas kentucky louisiana
maine maryland massachusetts michigan minnesota mississippi missouri montana
nebraska nevada new hampshire jersey mexico york carolina dakota ohio oklahoma
oregon pennsylvania rhode tennessee texas utah vermont virginia washington
wisconsin wyoming houston memphis miami louisville cincinnati pittsburgh
boston buffalo dayton toledo akron tulsa denver san diego francisco jose
""".split())


@functools.lru_cache(maxsize=16384)
def key_of(name: str) -> str:
    """A team's key: lower case, accents folded, a club's letters dropped.
    Memoised (§797): a profile's subjects asked it 1.6 million times."""
    folded = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore")
    words = _WORD.findall(folded.decode().lower().replace("&", " "))
    kept = [w for w in words if w not in _CLUB_LETTERS]
    return " ".join(kept or words)


def _title(name: str) -> str:
    return " ".join(w if any(c.isupper() for c in w) else w.capitalize()
                    for w in str(name or "").split())


_SEEN: dict = {"at": 0.0, "teams": {}, "leagues": {}}
#: How long one reading of the provider's catalogues stands (`known`).
SEEN_SECONDS = 300.0


def known(now: float | None = None) -> dict:
    """`{key: (name as said, league key)}` for every team of `LEAGUES`: the
    seed, then the provider's catalogue and day cards in memory. Rebuilt at
    most every `SEEN_SECONDS`. Never the network."""
    now = time.time() if now is None else now
    if _SEEN["teams"] and now - _SEEN["at"] < SEEN_SECONDS:
        return _SEEN["teams"]
    out: dict = {}
    every: dict = {}
    for league, names in SEEDED.items():
        for name in names:
            out.setdefault(key_of(name), (name, league))
            every.setdefault(key_of(name), set()).add(league)
    try:
        import balldontlie_scores as bs

        for league in LEAGUES:
            catalogue = (bs.TEAMS.get(league) or (0.0, {}))[1]
            rows = list((catalogue or {}).values())
            for _day, (_at, games) in list((bs.CARDS.get(league) or {}).items()):
                for game in games or ():
                    rows.extend(t for t in bs.sides(game, catalogue) if t)
            for team in rows:
                name = bs.team_said(team)
                if not name:
                    continue
                key = key_of(name)
                if league in SOCCER:
                    # The provider's spelling of a seeded club is that club.
                    seeded = _club(key)
                    if seeded:
                        continue
                out.setdefault(key, (name, league))
                every.setdefault(key, set()).add(league)
    except Exception:  # noqa: BLE001 - the seed alone still answers
        pass
    _SEEN.update(at=now, teams=out, leagues=every)
    return out


def leagues_of(key: str) -> frozenset:
    """Every league of `LEAGUES` a team plays in (§769): a school's one
    name is its football side and both its basketball sides, where `known`
    keeps only the first league that named it."""
    known()
    return frozenset(_SEEN["leagues"].get(key) or ())


def _club(key: str) -> str:
    """The seeded club a soccer name means, by its key, or ""."""
    for league in SOCCER:
        for name in SEEDED.get(league, ()):
            if key_of(name) == key:
                return name
    named = CLUB_NAMES.get(key)
    return named or ""


#: `follow_nicknames`'s last table and what it was built from (§797): it
#: was rebuilt on every call - for every followed team of every listener on
#: every page, on the thread that answers everyone - and took 0.4 s each
#: with the college catalogues held. It changes only when `known` does.
_NICKNAMES: dict = {"from": None, "table": {}}


def follow_nicknames() -> dict:
    """The table `_follow_nicknames` builds, kept until `known` changes.
    Read only: every caller shares it."""
    known()
    stamp = (id(_SEEN["teams"]), _SEEN["at"])
    if _NICKNAMES["from"] != stamp:
        _NICKNAMES.update(table=_follow_nicknames(), **{"from": stamp})
    return _NICKNAMES["table"]


def _follow_nicknames() -> dict:
    """`{short name: full key}` for following only (§746): each major-league
    team's nickname - "celtics", "cowboys", "red sox" - where it names one
    team and is not an everyday subject (`EVERYDAY`); each club's other
    names (`CLUB_NAMES`); each college school by name where the name is no
    state or city (`_PLACES`). Built from the tree's teams, the power
    conferences and `known`."""
    import category_seed
    import power_conferences

    count: dict = {}
    pairs = []
    for full in category_seed.all_teams():
        words = full.split()
        two = full.endswith(category_seed._TWO_WORD_NICKNAMES)  # noqa: SLF001
        nick = " ".join(words[-2:] if two else words[-1:])
        if nick != full:
            pairs.append((nick, full))
            count[nick] = count.get(nick, 0) + 1
    out = {n: f for n, f in pairs if count[n] == 1 and n not in EVERYDAY}
    for short, name in CLUB_NAMES.items():
        out.setdefault(short, key_of(name))
    schools: dict = {}
    for name, _conference in power_conferences.teams():
        school = _school_of(name)
        if school:
            schools.setdefault(school, set()).add(key_of(name))
    for key, (name, league) in known().items():
        if league in COLLEGE:
            school = _school_of(name)
            if school:
                schools.setdefault(school, set()).add(key)
    for school, keys in schools.items():
        # One school of that name, and `_school_of` already refused a bare
        # state or city.
        if len(keys) == 1:
            out.setdefault(school, next(iter(keys)))
    return out


def _school_of(name: str) -> str:
    """A college team's school: its name less the mascot, as
    `power_conferences` knows the mascots, else the name less its last
    word. "" when that leaves a state or a city alone ("Michigan")."""
    key = key_of(name)
    school = _MASCOT_SCHOOLS().get(key)
    if school is not None:
        return "" if _bare_place(school) else school
    words = key.split()
    if len(words) < 2:
        return ""
    school = " ".join(words[:-1])
    return "" if _bare_place(school) else school


@functools.lru_cache(maxsize=1)
def _MASCOT_SCHOOLS() -> dict:  # noqa: N802 - a constant, built once
    """`{key of "alias mascot": school's key}` over `power_conferences`, the
    first alias winning as the loop in `_school_of` did (§797: that loop ran
    94 aliases for every college team, 17,833 times for one profile)."""
    import power_conferences

    out: dict = {}
    for _conference, schools in power_conferences.CONFERENCES.items():
        for aliases, mascot in schools:
            for alias in aliases:
                out.setdefault(key_of(f"{alias} {mascot}"), key_of(aliases[0]))
    return out


def _bare_place(school: str) -> bool:
    """A school name that is only a state or a city ("michigan", "new
    mexico", "san diego"): followed alone it means the place."""
    return all(w in _PLACES for w in school.split())


def team_named(phrase: str) -> tuple:
    """`(key, name as said, league)` of the one team of `LEAGUES` a phrase
    names - by its name, a club's other name, or a school's name - or
    `("", "", "")`."""
    key = key_of(phrase)
    if not key:
        return "", "", ""
    teams = known()
    if key in teams:
        return (key,) + teams[key]
    club = _club(key)
    if club:
        ck = key_of(club)
        name, league = teams.get(ck, (club, ""))
        return ck, name, league
    full = follow_nicknames().get(key, "")
    if full and full in teams:
        return (full,) + teams[full]
    return "", "", ""


def same_team(side: str, followed: str, league: str = "") -> bool:
    """Whether a fixture's side is a followed team (§746): the same key, or,
    for a soccer club, the same club by any of its names ("Tottenham" and
    "Tottenham Hotspur", "FC Bayern München" and "Bayern Munich")."""
    a, b = key_of(side), key_of(followed)
    if not a or not b:
        return False
    if a == b:
        return True
    if league and league not in SOCCER:
        return False
    ca, cb = _club(a), _club(b)
    return bool(ca) and key_of(ca) == (key_of(cb) if cb else b)
