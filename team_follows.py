"""Which teams a listener follows, and which one a name means to them
(PROBLEMS.md §1032).

Phase 5 of the team identity plan. A follow is still stored as the words it
always was - every installed app sends and reads the whole list as text - and
the team it is is read from those words here, against the one registry
(`team_registry`). There is no second copy of the answer to fall out of step:
a followed team's words are its whole name, which only it has.

* `ids` - the `team_id`s a listener follows: what the scores row goes by.
* `side` - whether a game's side is one of them.
* `unclear` - a follow that is a shared nickname ("Giants"). It keeps working
  as the words it is, and is asked about once.
* `readings` - what to ask when a search's team name is still open.
* `chosen` - the reading that is a team they follow, when exactly one is.

A follow decides nothing on its own in a shared episode: it only answers the
question a listener would have been asked, so the episode is written, kept and
named under the team it is about (`EpisodePlan.reading`). In memory, no model,
and every function answers "nothing" when anything is wrong.
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

import team_registry
import team_resolver

log = logging.getLogger("fam.teams")

#: What the card holds (`askReading` on the web, `ReadingAsk` on the iPhone).
READINGS = 4
#: How many teams an unclear follow is offered. Leaving it is an answer too.
OFFERED = 6


def _school_side(topic: str) -> Optional[tuple]:
    """`(club, team_id or "")` of a followed school's one sport, "" for a
    sport no scoreboard reads ("Alabama softball"); None for anything else."""
    import college_sports

    found = college_sports.parse(topic)
    if not found or not found[0]:
        return None
    row = college_sports.school(found[0])
    if not row:
        return None
    school, league = row["directory"], college_sports.SCORED.get(found[1], "")
    reg = team_registry.current()
    team_id = next((t for t, team in reg.teams.items()
                    if team.school == school and league in team.leagues), "") if league else ""
    return f"school:{school}", team_id


def _named(reg, name: str) -> tuple:
    """The ids of the one club a name is the whole name of, or ()."""
    held = reg.candidates(name)
    said = team_registry.norm(name)
    if len(reg.clubs(held)) != 1:
        return ()
    if all(reg.teams[t].level == "college" for t in held) and not any(
            team_resolver._full_name(reg.teams[t], said) for t in held):  # noqa: SLF001
        # A school's bare name is its state as often as not ("Michigan"):
        # `topics._side_followed` reads those by name, as it did.
        return ()
    return held


def ids(topics: Iterable[str]) -> frozenset:
    """The `team_id`s followed. A school's sport is that side alone; a
    school's whole name is all its sides."""
    try:
        import topics as topics_mod

        reg, out = team_registry.current(), set()
        for subject in topics_mod.chosen_subjects(topics):
            side_of = _school_side(subject.interest)
            if side_of is not None:
                out.update({side_of[1]} - {""})
                continue
            out.update(_named(reg, subject.name))
        return frozenset(out)
    except Exception:  # noqa: BLE001 - names still answer
        log.exception("could not read the teams a listener follows")
        return frozenset()


def side_id(label: str, league: str) -> str:
    """The `team_id` of a game's side, by the provider's whole name for it."""
    if not label or league not in team_registry.LEAGUES:
        return ""
    try:
        return team_registry.match_row(team_registry.current(), league, {"full_name": label})
    except Exception:  # noqa: BLE001
        log.exception("could not place a game's side")
        return ""


def side(label: str, league: str, followed: frozenset) -> Optional[bool]:
    """Whether a game's side is a followed team: True, False where they
    follow the same school in another sport, None where ids cannot say and
    the names decide as before."""
    team_id = side_id(label, league) if followed else ""
    if not team_id:
        return None
    if team_id in followed:
        return True
    reg = team_registry.current()
    return False if reg.teams[team_id].club in reg.clubs(followed & reg.teams.keys()) else None


def _kind(reg, team_ids) -> str:
    """How a club is told from its namesakes: "NFL", "College football" where
    one sport is meant, "College" where any is."""
    teams = [reg.teams[t] for t in team_ids]
    leagues = {t.league for t in teams}
    if len(leagues) == 1:
        return team_registry.LEAGUES[teams[0].league][3]
    return "College" if teams[0].level == "college" else ""


def _by_club(reg, team_ids, followed: frozenset = frozenset()) -> list:
    """`[(club, its ids)]`: followed first, then what FAM offers anybody
    (`_offered`), professional sides before schools, then A to Z. An order to
    read them in and nothing more - the listener picks."""
    clubs: dict = {}
    for t in team_ids:
        if t in reg.teams:
            clubs.setdefault(reg.teams[t].club, []).append(t)
    mine = reg.clubs(followed & reg.teams.keys())

    def order(item):
        team = reg.teams[item[1][0]]
        return (item[0] not in mine, not _offered(team), team.level != "pro", team.display_name)

    return sorted(clubs.items(), key=order)


#: The competitions a bare nickname is asked about in. A cricket or a racing
#: side is asked about when it is followed, never put before everybody.
_ASKED = frozenset({"nfl", "nba", "mlb", "nhl", "wnba", "epl", "laliga",
                    "bundesliga", "ucl", "mls"})
#: After a place, what says the question is about the place's teams, or about
#: the place, and not about one of them.
_ALL_OF_THEM = frozenset({"sport", "sports", "teams"})


def _offered(team) -> bool:
    """Whether a side is one FAM puts in front of a listener who has not
    asked for it: a league it reads, or a major conference - the gate the
    rails already have (rule:follow-topics). "Lakers" is also Mercyhurst's,
    and nobody asking about the Lakers should be asked which."""
    import power_conferences

    return (bool(_ASKED & set(team.leagues)) if team.level == "pro"
            else bool(power_conferences.conference_of(team.display_name)))


def _worth_asking(reg, r, text: str, found, clubs: list) -> bool:
    """Whether an open name is a question for the listener at all."""
    if len(clubs) < 2:
        return False
    if any(r.mention == team_registry.norm(t.place)
           for t in (reg.teams[i] for i in r.candidates)):
        words = team_registry.words_in(text)
        if _ALL_OF_THEM & set(words) or f"{r.mention} news" in " ".join(words):
            return False
        # "New York" in a story somebody filed as sport is the place still:
        # its own words have to say a team did something.
        if not any(o.mention == r.mention for o in team_resolver.resolve_teams(text)):
            return False
    # Another team is named, and one of these alone plays in its league:
    # "the Tigers and the Yankees" is no question.
    beside = {lg for o in found if o.team_id in reg.teams
              for lg in reg.teams[o.team_id].leagues}
    return not beside or sum(
        any(beside & set(reg.teams[t].leagues) for t in held) for _c, held in clubs) != 1


def readings(text: str, found, followed: frozenset = frozenset()) -> tuple:
    """The teams to choose between when a search names one nothing settles:
    ("New York Giants, NFL", "San Francisco Giants, MLB"); () when there is
    nothing worth asking. Only the first such name is asked about."""
    try:
        reg = team_registry.current()
        mine = reg.clubs(followed & reg.teams.keys())
        for r in found or ():
            if r.status != team_resolver.AMBIGUOUS or r.club or r.former:
                continue
            every = _by_club(reg, r.candidates, followed)
            clubs = [c for c in every if _offered(reg.teams[c[1][0]])]
            if not _worth_asking(reg, r, text, found, clubs):
                continue
            shown = [c for c in every if c[0] in mine or c in clubs]
            return tuple(", ".join(filter(None, (
                reg.teams[held[0]].display_name, _kind(reg, held))))
                for _club, held in shown[:READINGS])
    except Exception:  # noqa: BLE001 - unasked is the episode as it was
        log.exception("could not say which teams a name may be")
    return ()


def _club_said(reg, text: str) -> str:
    """The one club a reading names whole, or ""."""
    clubs = {c for m in reg.mentions(text) for c in reg.clubs(m.team_ids)
             if len(reg.clubs(m.team_ids)) == 1}
    return clubs.pop() if len(clubs) == 1 else ""


def with_followed(open_readings: Iterable[str], text: str, found,
                  topics: Iterable[str]) -> tuple:
    """`(readings, chosen)` for one listener: the readings with the teams
    they follow first, and the one to take without asking when exactly one of
    them is followed. None, or two, and they are asked."""
    held = tuple(open_readings or ())
    try:
        followed = ids(topics)
        if not followed:
            return held, ""
        reg = team_registry.current()
        # A followed team beyond the card's four is still offered.
        named = readings(text, found, followed)
        if named and set(named) & set(held):
            held = named
        mine = reg.clubs(followed & reg.teams.keys())
        theirs = [r for r in held if _club_said(reg, r) in mine]
        return (tuple(theirs + [r for r in held if r not in theirs]),
                theirs[0] if len(theirs) == 1 else "")
    except Exception:  # noqa: BLE001 - they are asked
        log.exception("could not read a search against a listener's teams")
        return held, ""


def unclear(topics: Iterable[str], asked: Iterable[str] = ()) -> list:
    """The follows that are only a shared nickname, with the teams each may
    be: `[{"topic", "teams": [{"name", "league", "team_ids"}]}]`. Never one
    already asked about, nor a place ("Miami" is a city somebody follows)."""
    done = {str(a).strip().lower() for a in asked or ()}
    out = []
    try:
        import topics as topics_mod

        reg = team_registry.current()
        for topic in topics or ():
            said = team_registry.norm(topic)
            if str(topic).strip().lower() in done or topic in topics_mod.CATALOGUE_BY_ID:
                continue
            held = reg.candidates(said)
            clubs = _by_club(reg, held)
            if len(clubs) < 2 or topics_mod.followed_teams((topic,)) or not all(
                    said in _nicknames(reg.teams[t]) for t in held):
                continue
            out.append({"topic": topic, "teams": [
                {"name": reg.teams[own[0]].display_name, "league": _kind(reg, own),
                 "team_ids": list(own)} for _club, own in clubs[:OFFERED]]})
    except Exception:  # noqa: BLE001 - a follow works as it did
        log.exception("could not read a listener's unclear follows")
    return out


def _nicknames(team) -> tuple:
    import team_identity

    return team_identity._nicknames(team)  # noqa: SLF001


def by_topic(topics: Iterable[str]) -> list:
    """`[{"topic", "team_ids"}]` for every follow that is a team."""
    rows = ((t, sorted(ids((t,)))) for t in topics or ())
    return [{"topic": t, "team_ids": found} for t, found in rows if found]
