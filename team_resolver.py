"""Which team a story means, decided once and kept with the reasons (PROBLEMS.md §1028).

Phase 2 of the team identity plan (docs/team-identity-audit.md). A name comes
in with everything known about the story, and a `Resolution` comes out: one
`team_id` of `team_registry`, or `ambiguous` with the teams still possible.

**Evidence decides, never fame.** The candidates are every team the name may
mean, and each rule only takes some away. Nothing here knows which team is
the better known, and one still open at the end stays open. A model's guess
is not evidence either: the brief writes "Chicago Bears" for "Bears" because
Chicago is famous, so what it says is kept as `leaning` and decides nothing.

**Twice at most, and never a call.** `at_request` reads the listener's words
and what the tap is filed under, before research. `with_evidence` reads the
headlines the episode will be written from, for what was still open: when
all of them that name a team name the same one, that is what this episode is
about. In memory, no model, no network. `keep` stores the answer beside the
script (`cache.set_teams`).

**A rule that would leave nobody is not applied** (it is noted in the
evidence): "Cal QB and the NFL draft" is still Cal.

The interface is a name and its context in, an entity out, so companies and
people could be resolved the same way later.
"""
from __future__ import annotations

import functools
import json
import logging
import re
from dataclasses import dataclass, field, replace

import team_registry

log = logging.getLogger("fam.teams")

RESOLVED, AMBIGUOUS, UNKNOWN = "resolved", "ambiguous", "unknown"
#: How sure each way of deciding is. Set by hand, for reading a record back:
#: whether a team is used turns on `status` alone.
CONFIDENCE = {"feed": 1.0, "name": 0.98, "rules": 0.9, "topic": 0.9, "headlines": 0.85}

#: What is said about one sport and no other. "football" is both, and is
#: read last (`_sports_in`).
SPORT_WORDS = {
    "football": ("quarterback", "quarterbacks", "qb", "qbs", "touchdown", "touchdowns",
                 "linebacker", "receiver", "receivers", "running back", "tight end",
                 "left tackle", "right tackle", "starting tackle", "offensive line",
                 "defensive end", "cornerback", "field goal", "american football",
                 "offensive coordinator", "defensive coordinator", "kicker", "punter",
                 "gridiron", "heisman", "super bowl", "bowl game"),
    "basketball": ("basketball", "hoops", "point guard", "shooting guard", "power forward",
                   "rebounds", "dunk", "dunks", "three pointer", "three pointers",
                   "double double", "triple double", "march madness", "final four"),
    "baseball": ("baseball", "bullpen", "pitcher", "pitchers", "pitching", "inning",
                 "innings", "home run", "home runs", "homer", "homers", "shortstop",
                 "outfielder", "world series", "no hitter", "spring training"),
    "hockey": ("hockey", "puck", "goalie", "goaltender", "stanley cup", "power play"),
    "soccer": ("soccer", "striker", "midfielder", "champions league", "fa cup",
               "penalty kick", "premier league", "transfer window"),
    "motorsport": ("formula 1", "formula one", "f1", "grand prix", "nascar", "indycar",
                   "motorsport", "pole position", "pit stop"),
    "cricket": ("cricket", "wicket", "wickets", "ipl"),
    # Sports with no team here: they say a "Heat" is not Miami's.
    "other": ("tennis", "golf", "boxing", "ufc", "mma", "cycling", "marathon", "swimming",
              "gymnastics", "rugby", "volleyball", "softball", "wrestling", "lacrosse"),
}
LEAGUE_WORDS = {
    "nfl": ("nfl", "super bowl"), "nba": ("nba",), "wnba": ("wnba",),
    "mlb": ("mlb", "world series"), "nhl": ("nhl", "stanley cup"),
    "ncaaf": ("college football", "ncaaf", "cfp", "heisman"),
    "ncaab": ("mens college basketball", "men s college basketball", "ncaab"),
    "ncaaw": ("womens college basketball", "women s college basketball", "ncaaw"),
    "epl": ("premier league", "epl"), "laliga": ("la liga",), "bundesliga": ("bundesliga",),
    "mls": ("mls",), "f1": ("formula 1", "formula one", "f1"), "nascar": ("nascar",),
    "indycar": ("indycar",), "ipl": ("ipl",), "euroleague": ("euroleague",),
}
#: Only a college has these, and only a professional team has those. "Draft"
#: is on neither: college stories say it constantly.
COLLEGE_WORDS = ("college", "ncaa", "transfer portal", "enters portal", "enter portal",
                 "the portal", "redshirt", "recruit", "recruits", "recruiting",
                 "signing day", "freshman", "sophomore", "march madness", "final four",
                 "bowl game", "big ten", "big 12", "heisman", "nil deal", "nil deals")
PRO_WORDS = ("waivers", "practice squad", "injured reserve", "franchise tag", "salary cap",
             "free agency", "free agent", "super bowl", "pro bowl", "world series",
             "stanley cup", "trade", "trades", "traded", "trade deadline")
WOMEN_WORDS = ("women", "womens", "women s", "wbb", "ncaaw", "wnba")
#: Says the story is sport at all, and nothing about which.
GAME_WORDS = ("game", "games", "score", "scores", "coach", "roster", "season", "playoff",
              "playoffs", "championship", "tournament", "win", "wins",
              "won", "beat", "beats", "loss", "lose", "loses", "lost", "standings", "football",
              "overtime", "upset", "upsets", "title", "defense", "offense", "transfers",
              "starting lineup", "team", "sports")
#: Between two names, says they played each other; `_NEXT_TO` only as the
#: one word between them ("receiver at Baylor").
VERSUS = frozenset("""v vs versus lose loses lost fall falls fell beat beats beating defeat defeats defeated top tops
    upset upsets edge edges rout routs host hosts face faces facing stun stuns down downs
    against play plays blank blanks""".split())
_NEXT_TO = frozenset({"at", "over"})
#: Between a team and a school, says the school is where a player came from.
SIGNS = frozenset("""sign signs signed draft drafts drafted select selects pick picks claim
    claims waive waives cut cuts acquire acquires trade trades former ex""".split())
#: Right after an ordinary word, says it is a team ("Thunder game"); the
#: second only where the line also says its sport ("Heat win NBA opener").
_ITS_GAME = frozenset({"game", "games", "roster", "lineup"})
_ACTS = frozenset("""win wins won beat beats lose loses lost trade trades sign signs hire
    hires waive waives draft drafts land lands acquire acquires place places rout routs
    edge edges fall falls clinch advance coach guard forward center goalie bullpen pitcher
    shortstop rookie fans""".split())
#: A headline's verb far more often than Portland's team, whatever the sport.
_NEVER_ALONE = frozenset({"fire"})
#: Before a place, says it is only where something happened.
_WHERE = frozenset({"in", "from", "near", "outside"})
#: The address a sports page files a story under.
SECTIONS = {
    "nfl": ("nfl",), "nba": ("nba",), "wnba": ("wnba",), "mlb": ("mlb",), "nhl": ("nhl",),
    "college-football": ("ncaaf",), "ncaaf": ("ncaaf",), "cfb": ("ncaaf",),
    "ncaa-football": ("ncaaf",), "mens-college-basketball": ("ncaab",), "ncaab": ("ncaab",),
    "ncaamb": ("ncaab",), "womens-college-basketball": ("ncaaw",), "ncaaw": ("ncaaw",),
    "ncaawb": ("ncaaw",), "college-basketball": ("ncaab", "ncaaw"),
    "premier-league": ("epl",), "mls": ("mls",),
}
#: Every sporting reading of a clash word (`category_collisions`) has one of
#: these cues, and no other reading does (tested).
_SPORT_CUES = frozenset({"roster", "ncaa"})
#: Headlines that must agree before they settle an open name.
AGREE = 2
MAX_HEADLINES = 40


@dataclass(frozen=True)
class Resolution:
    mention: str
    status: str
    team_id: str = ""
    #: Whose team it is when only the side is open: "school:California" for
    #: "Cal upsets Stanford", which could be football or basketball.
    club: str = ""
    method: str = ""
    confidence: float = 0.0
    evidence: tuple = ()
    #: The teams still possible, when it is not one.
    candidates: tuple = ()
    #: Said only as where somebody used to be ("former Cal quarterback").
    former: bool = False
    #: What the brief called it. A model's guess: kept, never used.
    leaning: str = ""

    def as_dict(self) -> dict:
        out = {"mention": self.mention, "status": self.status, "evidence": list(self.evidence)}
        for name in ("team_id", "club", "method", "confidence", "former", "leaning"):
            if getattr(self, name):
                out[name] = getattr(self, name)
        if self.candidates:
            out["candidates"] = list(self.candidates[:12])
            out["possible"] = len(self.candidates)
        return out


@dataclass
class _Open:
    """One name while the rules work on it."""

    at: int
    end: int
    said: str
    ids: tuple
    evidence: list = field(default_factory=list)
    former: bool = False
    #: The last kind of rule that took candidates away.
    by: str = "name"
    #: What agreed with it: "sport" (a sport, a league, a page's section),
    #: "level", "opponent" or "topic".
    backed: set = field(default_factory=set)

    def narrow(self, reg, keep, why: str, by: str = "rules", kind: str = "") -> bool:
        """Keep only the candidates `keep` accepts; never none of them."""
        left = tuple(t for t in self.ids if keep(reg.teams[t]))
        if not left:
            self.evidence.append(f"not applied, no {self.said} fits: {why}")
            return False
        self.backed.add(kind)
        if len(left) < len(self.ids):
            self.ids, self.by = left, by
            self.evidence.append(why)
        return True


def _versus(between: tuple) -> bool:
    return len(between) <= 4 and bool(
        VERSUS & set(between) or (len(between) == 1 and between[0] in _NEXT_TO))


def _said(words: tuple, phrases) -> str:
    """The first of `phrases` the text says, or ""."""
    padded = f" {' '.join(words)} "
    return next((p for p in phrases if f" {p} " in padded), "")


def _sports_in(words: tuple) -> dict:
    """`{sport: the word that says so}`."""
    found = {}
    for sport, phrases in SPORT_WORDS.items():
        said = _said(words, phrases)
        if said:
            found[sport] = said
    if not found and "football" in words:
        found = {"football": "football", "soccer": "football"}
    return found


def _leagues_in(words: tuple) -> dict:
    found = {}
    for league, phrases in LEAGUE_WORDS.items():
        said = _said(words, phrases)
        if said:
            found[league] = said
    if _said(words, ("college world series",)):
        found.pop("mlb", None)
    return found


def _level_in(words: tuple) -> tuple:
    """`(level, the word)` when only one level's words are said."""
    college, pro = _said(words, COLLEGE_WORDS), _said(words, PRO_WORDS)
    if college == "bowl game" and _said(words, ("pro bowl game",)):
        college = ""
    if bool(college) == bool(pro):
        return "", ""
    return ("college", college) if college else ("pro", pro)


@functools.lru_cache(maxsize=1)
def _everyday() -> frozenset:
    """Nicknames that are also an ordinary word: "heat", "wild", "rockies"."""
    import category_seed
    import followable_teams

    return (frozenset(followable_teams.EVERYDAY)
            | {name.split()[-1] for name in category_seed.LEFT_TO_GROW})


def _full_name(team, said: str) -> bool:
    """Whether a name is the team's whole one, which nothing else is."""
    return len(said.split()) > 1 and any(
        team_registry.norm(n) == said for n in (team.display_name, *team.names)
        if team.nickname == "" or team_registry.norm(n).endswith(
            team_registry.norm(team.nickname).split()[-1]))


def _strong(reg, m) -> bool:
    """A name that is a team whatever the story: "Chicago Bears", "Celtics".
    Not a place, a school's name, a one-word club or an everyday word."""
    teams = [reg.teams[t] for t in m.team_ids]
    if any(_full_name(t, m.alias) for t in teams):
        return True
    return (len(teams) == 1 and teams[0].level == "pro" and bool(teams[0].nickname)
            and m.alias not in _everyday()
            and m.alias != team_registry.norm(teams[0].place))


def _nickname(reg, m) -> bool:
    """A name no place and no school goes by: "Chiefs", never "Georgia"."""
    return all(team_registry.norm(t.nickname).endswith(m.alias)
               for t in (reg.teams[i] for i in m.team_ids) if t.nickname) and any(
        reg.teams[i].nickname for i in m.team_ids)


def _place_only(reg, m) -> bool:
    return all(m.said in (team_registry.norm(reg.teams[t].place),) for t in m.ids)


def _topic_of(node: str) -> tuple:
    """`(in sport at all, leagues, level, team name)` of the category or the
    subject a tap is filed under."""
    if not node:
        return None, frozenset(), "", ""
    import episode_logos
    import topics

    chain = episode_logos._chain(node)  # noqa: SLF001 - the tree's one walk up
    leagues = {lg for lg, nodes in episode_logos.LEAGUE_NODES.items() if chain & set(nodes)}
    if "sports" not in chain and not leagues:
        # A category this tree does not know says nothing either way.
        known = len(chain) > 1 or node in topics.FACETS
        return False if known else None, frozenset(), "", ""
    if not leagues:
        leagues = {lg for lg, n in episode_logos.SPORT_NODE.items() if n in chain}
        if "football" in chain:
            leagues.add("mls")
    return True, frozenset(leagues), "college" if "college sports" in chain else "", node


def resolve_teams(text: str, context: str = "", node: str = "", feed: tuple = (),
                  url: str = "", sport: bool = False, registry=None) -> list:
    """Every team a story names, each a `Resolution`, in the order said.

    `text` is the request or the headline. `context` is what surrounds it -
    the episode a follow-up came from - and narrows without adding names of
    its own. `node` is the category the tap is *already* filed under (a tile,
    a mix's subject): never a category a model picked for these words.
    `feed` is `((league, the provider's id), ...)` for a story that came from
    the sports feed. `url` is the page a headline was on. `sport` says the
    story is already known to be sport, and nothing about which.
    """
    reg = registry or team_registry.current()
    if feed:
        out = []
        for league, provider_id in feed:
            team = reg.get(reg.by_provider(league, provider_id))
            out.append(Resolution(
                team.display_name if team else f"{league} {provider_id}",
                RESOLVED if team else UNKNOWN, team.team_id if team else "",
                team.club if team else "", "feed" if team else "",
                CONFIDENCE["feed"] if team else 0.0,
                (f"the sports feed's own id, {league} {provider_id}",)))
        return out
    words = team_registry.words_in(text)
    around = words + team_registry.words_in(context)
    named = reg.mentions(text)
    if not named:
        return []
    in_sport, topic_leagues, topic_level, topic = _topic_of(node)
    sports, leagues = _sports_in(around), _leagues_in(around)
    for league, word in leagues.items():
        # "Louisville Cardinals NFL draft": football, though not the NFL's.
        sports.setdefault(team_registry.LEAGUES[league][0], word)
    level, level_word = _level_in(around)
    women = _said(around, WOMEN_WORDS)
    section = _section(url)
    sporty = bool(in_sport or sport or sports or leagues or level or section
                  or _said(around, GAME_WORDS) or any(_strong(reg, m) for m in named)
                  or any(_versus(words[a.end:b.start]) and _nickname(reg, a)
                         and _nickname(reg, b) for a, b in zip(named, named[1:])))
    if not sporty or in_sport is False:
        # Not sport: "Georgia" is the state and "Jazz" the music. A whole
        # name is still a team, whatever the page.
        named = [m for m in named if any(_full_name(reg.teams[t], m.alias)
                                         for t in m.team_ids)]
    named = [m for m in named if m.alias not in _NEVER_ALONE and not _another_thing(m, text)]
    opened = [_Open(m.start, m.end, m.alias, m.team_ids) for m in named]
    for m in opened:
        before = words[max(0, m.at - 1):m.at]
        m.former = bool(before) and before[0] in ("former", "ex")
        m.evidence.append(f"'{m.said}' in the words")
    opened = [m for m in opened if not (
        m.at and words[m.at - 1] in _WHERE and _place_only(reg, m))]

    for m in opened:
        if level:
            m.narrow(reg, lambda t: t.level == level, f"'{level_word}' is {level}-only")
        if leagues:
            m.narrow(reg, lambda t: bool(set(t.leagues) & set(leagues)),
                     "says " + ", ".join(sorted(set(leagues.values()))), kind="sport")
        if sports:
            m.narrow(reg, lambda t: t.sport in sports,
                     "says " + ", ".join(sorted(set(sports.values()))), kind="sport")
        if women:
            m.narrow(reg, lambda t: t.gender == "women", f"says '{women}'")
        if section:
            m.narrow(reg, lambda t: bool(set(t.leagues) & set(section)),
                     f"on a {'/'.join(section)} page", kind="sport")
    # Two sides of a game share a league, and are not one club.
    for a, b in zip(opened, opened[1:]):
        if _versus(words[a.end:b.at]):
            _opponents(reg, a, b)
    # One club said twice: "Baylor reloads as Bears add two".
    for m in opened:
        if len(reg.clubs(m.ids)) < 2:
            continue
        for other in opened:
            clubs = reg.clubs(other.ids)
            if other is m or len(clubs) != 1 or not clubs <= reg.clubs(m.ids):
                continue
            first, second = sorted((m, other), key=lambda o: o.at)
            between = words[first.end:second.at]
            if other.former or SIGNS & set(between) or _versus(between):
                continue
            m.narrow(reg, lambda t: t.club in clubs, f"the same club as '{other.said}'")
            break
    if in_sport:
        for m in opened:
            team = {t for t in reg.candidates(topic) if t in m.ids}
            if team:
                m.narrow(reg, lambda t: t.team_id in team, f"filed under {topic}", "topic", "topic")
            elif topic_leagues:
                m.narrow(reg, lambda t: bool(set(t.leagues) & topic_leagues),
                         f"filed under {topic}", "topic", "topic")
            if topic_level:
                m.narrow(reg, lambda t: t.level == topic_level, f"filed under {topic}", "topic", "topic")
    opened = [m for m in opened if _stands(reg, m, opened, sports)]
    # "Chicago" beside the Bears says where they are from, not a second team.
    settled = {reg.teams[m.ids[0]].place for m in opened
               if len(m.ids) == 1 and not _place_only(reg, m)
               and _proven(reg, m, words)} - {""}
    opened = [m for m in opened if not (
        len(m.ids) > 1 and _place_only(reg, m)
        and any(team_registry.norm(p) == m.said for p in settled))]
    return _once([_close(reg, m, words) for m in opened])


def _section(url: str) -> tuple:
    for part in re.split(r"[/?#]", str(url or "").lower())[3:]:
        if part in SECTIONS:
            return SECTIONS[part]
    return ()


def _another_thing(m, text: str) -> bool:
    """Whether the words around a name say it is no team at all: "heat
    wave", "bald eagles" (`category_collisions`)."""
    if len(m.alias.split()) > 1:
        return False
    try:
        import category_collisions

        if m.alias not in category_collisions.COLLISIONS:
            return False
        from agents import categorizer

        for name, decided, _readings, _cued in categorizer.clashes(text):
            if name == m.alias and decided is not None:
                # By its cues, not the tree: the same on every deployment.
                return not _SPORT_CUES & set(decided.cues)
    except Exception:  # noqa: BLE001 - the rules below still read it
        log.exception("could not read a name's other meanings")
    return False


def _opponents(reg, a: _Open, b: _Open) -> None:
    for m, other in ((a, b), (b, a)):
        clubs = reg.clubs(other.ids)
        if len(clubs) == 1:
            m.narrow(reg, lambda t: t.club not in clubs, f"plays '{other.said}'")
    shared = ({lg for t in a.ids for lg in reg.teams[t].leagues}
              & {lg for t in b.ids for lg in reg.teams[t].leagues})
    if not shared:
        return
    for m, other in ((a, b), (b, a)):
        m.narrow(reg, lambda t: bool(set(t.leagues) & shared),
                 f"plays '{other.said}' in {'/'.join(sorted(shared))}", kind="opponent")


def _stands(reg, m: _Open, opened: list, sports: dict) -> bool:
    """Whether a name that is also an ordinary word is a team here: not when
    the sport of the story is another one ("Storm delays Yankees game")."""
    teams = [reg.teams[t] for t in m.ids]
    own = {t.sport for t in teams}
    if len(m.ids) == 1 and sports and not own & set(sports) and (
            _place_only(reg, m) or not teams[0].nickname):
        return False                     # "Lightning strikes Orlando golf course"
    motor = own == {"motorsport"}
    if not motor and m.said not in _everyday() and m.said not in team_registry._CLUB_WORDS:  # noqa: SLF001
        return True
    about = set(sports) or {
        reg.teams[t].sport for o in opened if o is not m and len(reg.clubs(o.ids)) == 1
        for t in o.ids}
    if motor or m.said in team_registry._CLUB_WORDS:  # noqa: SLF001
        return bool(own & about)
    return not about or bool(own & about)


def _proven(reg, m: _Open, words: tuple) -> bool:
    """Whether the only team a name may be is one here. "Twins", "Magic" and
    "Orlando" each name one team, and are said every day of something else:
    a place or a one-word club needs its sport beside it, an ordinary word
    needs an opponent, its filing, or to be doing what a team does."""
    alias = m.said
    teams = [reg.teams[t] for t in reg.candidates(alias)]
    if len(teams) != 1 or teams[0].level != "pro" or _full_name(teams[0], alias):
        return True
    if not teams[0].nickname and " " in alias:
        return True                      # "Real Madrid", "Leeds United"
    if m.backed & {"opponent", "topic"}:
        return True
    if not teams[0].nickname or alias == team_registry.norm(teams[0].place):
        return "sport" in m.backed
    if alias not in _everyday():
        return True
    after = words[m.end] if m.end < len(words) else ""
    return after in _ITS_GAME or (
        "sport" in m.backed and after in _ACTS and words[max(0, m.at - 1)] != "all")


def _close(reg, m: _Open, words: tuple) -> Resolution:
    if len(m.ids) == 1 and not _proven(reg, m, words):
        return Resolution(m.said, AMBIGUOUS, evidence=(
            *m.evidence, "also said of other things, and nothing here says its sport"),
            candidates=m.ids, former=m.former)
    clubs = reg.clubs(m.ids)
    club = next(iter(clubs)) if len(clubs) == 1 else ""
    if len(m.ids) == 1:
        return Resolution(m.said, RESOLVED, m.ids[0], club, m.by, CONFIDENCE[m.by],
                          tuple(m.evidence), former=m.former)
    return Resolution(m.said, AMBIGUOUS, "", club, "", 0.0, tuple(m.evidence), m.ids,
                      former=m.former)


def _once(found: list) -> list:
    """One row per team, or per name still open: the first time it is said."""
    seen, out = set(), []
    for r in found:
        key = r.team_id or (r.club or r.mention, r.candidates)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


# --------------------------------------------------------------------------
# With what the episode is written from
# --------------------------------------------------------------------------
def with_evidence(found: list, articles, registry=None) -> list:
    """The same teams, with what is still open settled by the headlines the
    episode is written from: `((title, url, passages), ...)`. Each headline is
    resolved by itself, and an open name is settled only when `AGREE` of them
    name one of its candidates and none names another. A headline as bare as
    the request ("Lakers beat Warriors") is read with its article's own words,
    which say "the Los Angeles Lakers" when the headline does not."""
    if not any(r.status == AMBIGUOUS for r in found):
        return found
    reg = registry or team_registry.current()
    read = []
    for title, url, *passages in list(articles or ())[:MAX_HEADLINES]:
        if title:
            # The request is about sport already: "Bears hold on" need not say so.
            read.append((title, [r for r in resolve_teams(title, url=url, sport=True,
                                                          registry=reg)
                                 if not r.former], _only_theirs(reg, *passages)))
    out = []
    for r in found:
        if r.status != AMBIGUOUS:
            out.append(r)
            continue
        open_ids = set(r.candidates)
        ids: dict = {}
        clubs: dict = {}
        for title, named, passages in read:
            said = {n.club for n in named if n.club} & reg.clubs(open_ids)
            if not said and any(n.mention == r.mention for n in named):
                said = passages & reg.clubs(open_ids)
                said = said if len(said) == 1 else set()
            for club in said:
                clubs.setdefault(club, []).append(title)
            for team_id in {n.team_id for n in named} & open_ids:
                ids.setdefault(team_id, []).append(title)
        if len(clubs) != 1:
            if clubs:
                r = replace(r, evidence=r.evidence + (
                    "the headlines name more than one: " + ", ".join(sorted(
                        f"{c.split(':')[-1]} ({len(t)})" for c, t in clubs.items())),))
            out.append(r)
            continue
        club, titles = next(iter(clubs.items()))
        if len(titles) < AGREE:
            out.append(replace(r, evidence=r.evidence + (f"one headline only: '{titles[0]}'",)))
            continue
        why = r.evidence + (f"{len(titles)} headlines name it, such as '{titles[0]}'",)
        sides = tuple(t for t in r.candidates if reg.teams[t].club == club)
        if len(ids) == 1 and len(next(iter(ids.values()))) >= AGREE:
            sides = tuple(ids)
        if len(sides) == 1:
            out.append(replace(r, status=RESOLVED, team_id=sides[0], club=club,
                               method="headlines", confidence=CONFIDENCE["headlines"],
                               evidence=why, candidates=()))
        else:
            out.append(replace(r, club=club, evidence=why, candidates=sides))
    return _once(out)


def _only_theirs(reg, passages: str = "") -> set:
    """The clubs a text names by a name only they have."""
    return {next(iter(clubs)) for clubs in (
        reg.clubs(m.team_ids) for m in reg.mentions(passages or "")) if len(clubs) == 1}


#: A source in the packet (`research.build_packet`), and the two kinds that
#: were looked up by the brief's own name for the subject: a guess comes back
#: as whatever was guessed, so neither says whose name it was.
_SOURCE = re.compile(r"^SOURCE \d+[ \t]*$", re.M)
_BY_NAME = ("reference encyclopedia", "FAM's archive")


def _packet(evidence: str) -> dict:
    """`{title: the article's words}` of a packet."""
    out = {}
    for part in _SOURCE.split(evidence or "")[1:]:
        title = re.search(r"^Title: (.+)$", part, re.M)
        if title and not any(k in part for k in _BY_NAME):
            out[title.group(1).strip()] = part[title.end():]
    return out


# --------------------------------------------------------------------------
# On an episode
# --------------------------------------------------------------------------
#: Where a tap's filing came from that says what the *listener* chose, not
#: what was read off the words (`categorizer.Prior.source`).
_FILED = frozenset({"tile", "bank", "dailyfam", "edition"})


def at_request(plan, notes) -> None:
    """Before research: the teams in the request, on `notes.teams`. Never
    raises and never waits."""
    if notes is None:
        return
    try:
        from agents import categorizer

        prior = categorizer.prior_for(plan.query, plan.context, notes)
        node = prior.node if prior.source in _FILED else ""
        # The reading a listener chose is their own words (§426); the one
        # assumed for an old app (`brief.reading`) is a guess.
        text = " ".join(filter(None, (plan.query, getattr(plan, "reading", "") or "")))
        found = resolve_teams(text, plan.context or "", node, sport=(
            getattr(plan.brief, "live_domain", "") == "sports"))
        said = " ".join(str(getattr(plan.brief, name, "") or "")
                        for name in ("live_entity", "subject", "search_query")) if plan.brief else ""
        notes.teams = [_leaning(r, said) for r in found]
    except Exception:  # noqa: BLE001 - never worth an episode
        log.exception("could not resolve the teams in a request")


def _leaning(r: Resolution, said: str) -> Resolution:
    if r.status != AMBIGUOUS or not said:
        return r
    reg = team_registry.current()
    named = {t for m in reg.mentions(said) for t in m.team_ids
             if _full_name(reg.teams[t], m.alias)} & set(r.candidates)
    return replace(r, leaning=sorted(named)[0]) if len(reg.clubs(named)) == 1 else r


def after_research(notes, evidence: str = "") -> None:
    """Once the material is in: what was open, against its articles."""
    if notes is None or not getattr(notes, "teams", None):
        return
    try:
        items = getattr(getattr(notes, "provenance", None), "items", None) or ()
        words = _packet(evidence)
        notes.teams = with_evidence(notes.teams, [
            (i.title, i.url, words.get(i.title.strip(), "")) for i in items
            # Wikipedia and Wikidata are credited as articles (§278).
            if i.title and not i.private and not str(i.tier or "").startswith("reference")])
    except Exception:  # noqa: BLE001
        log.exception("could not read the teams off an episode's sources")


def keep(cache, key: str, notes) -> None:
    """Store an episode's teams beside its script. Called where a script is
    stored, on every write path; nothing to say stores nothing."""
    found = getattr(notes, "teams", None)
    put = getattr(cache, "set_teams", None)
    if not found or not callable(put):
        return
    try:
        put(key, json.dumps([r.as_dict() for r in found], ensure_ascii=False))
    except Exception:  # noqa: BLE001
        log.exception("could not keep an episode's teams")
