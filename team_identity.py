"""What each stage takes from the teams an episode means (PROBLEMS.md §1029).

Phase 3 of the team identity plan. `team_resolver` decides once which teams a
request means; nothing after it decides again. Each stage asks here:

* the brief and the searches - `in_brief`: the team's whole name, never a
  bare nickname, and never the famous team of the same name put there by a
  model;
* the articles - `screening` / `screen`: one about another team of that name
  is left out;
* the writer - `block`: which team it is and which it is not;
* the script - `Namer`: the first time a team is named, by a name only it has;
* the title - `title`;
* the picture, the tile's facet, the ranking - `category`: they all follow the
  episode's one category (rule:one-category), so that is what is held right.

**Only look-alikes are ever acted on**: a team that shares a name with one of
the episode's. An opponent, a rival, a league-wide story are left alone. **An
open name is never closed here**: it takes the sport's general category and
the writer is told it is open. In code, in memory, and every function hands
back what it was given when anything is wrong.
"""
from __future__ import annotations

import collections
import contextlib
import contextvars
import copy
import logging
import re

import team_registry
import team_resolver

log = logging.getLogger("fam.teams")

#: What this has done since boot, for a report and the tests.
SINCE_BOOT: "collections.Counter[str]" = collections.Counter()

#: What a tile's title is cut to (`stories._story_from`).
TILE_TITLE = 80

_SPORT_SAID = {
    "ncaaf": "college football", "ncaab": "men's college basketball",
    "ncaaw": "women's college basketball", "nfl": "NFL", "nba": "NBA", "wnba": "WNBA",
    "mlb": "Major League Baseball", "nhl": "NHL",
}


# --------------------------------------------------------------------------
# The teams
# --------------------------------------------------------------------------
class Teams:
    """An episode's teams, read off its resolutions once."""

    def __init__(self, found=(), registry=None):
        self.reg = reg = registry or team_registry.current()
        self.found = list(found or ())
        #: What the episode is about, one team each; a team somebody used to
        #: play for is named in it and is not its subject.
        self.settled = [reg.teams[r.team_id] for r in self.found
                        if r.team_id in reg.teams and not r.former]
        #: With a school whose side is not said ("Cal upsets Stanford"), by
        #: one of its teams: its name is the same in every sport.
        self.sides = [r for r in self.found
                      if r.status == team_resolver.AMBIGUOUS and r.club and not r.former]
        self.subjects = self.settled + [
            reg.teams[r.candidates[0]] for r in self.sides
            if r.candidates and r.club not in {t.club for t in self.settled}]
        #: Every club named, the side known or not, "former" included.
        self.clubs = ({reg.teams[r.team_id].club for r in self.found if r.team_id in reg.teams}
                      | {r.club for r in self.found if r.club})
        #: Names that may still be more than one club's.
        self.open = [r for r in self.found
                     if r.status == team_resolver.AMBIGUOUS and not r.club]
        self.maybe = {reg.teams[t].club for r in self.open for t in r.candidates
                      if t in reg.teams}
        #: The other clubs that go by a name one of these goes by.
        self.alikes = frozenset().union(
            *(_alikes(reg, t) for t in {self._any_side(c) for c in self.clubs} if t)
        ) - self.clubs - self.maybe

    def __bool__(self) -> bool:
        return bool(self.found)

    def _any_side(self, club: str) -> str:
        if club in self.reg.teams:
            return club
        return next((t for t in _sides(self.reg).get(club, ())), "")


#: What is worked out from one registry, dropped when the feed joins a new one.
_KNOWN: dict = {"registry": None, "sides": {}, "alikes": {}}


def _known(reg) -> dict:
    global _KNOWN
    if _KNOWN["registry"] is not reg:
        sides: dict = {}
        for team_id, team in reg.teams.items():
            sides.setdefault(team.club, []).append(team_id)
        _KNOWN = {"registry": reg, "sides": sides, "alikes": {}}
    return _KNOWN


def _sides(reg) -> dict:
    return _known(reg)["sides"]


def _alikes(reg, team_id: str) -> frozenset:
    """The clubs that share a *nickname* with a team. "Washington" is six
    clubs' city: a story about one of them may name another."""
    held = _known(reg)["alikes"]
    if team_id in held:
        return held[team_id]
    team = reg.teams[team_id]
    out: set = set()
    for name in _nicknames(team):
        out |= reg.clubs(reg.candidates(name))
    held[team_id] = frozenset(out - {team.club})
    return held[team_id]


def _nicknames(team) -> tuple:
    """"golden bears" and "bears" for California; () for a club with none."""
    words = team_registry.norm(team.nickname).split()
    names = [" ".join(words[i:]) for i in range(len(words))]
    return tuple(n for n in names if n in team.aliases or n == " ".join(words))


# --------------------------------------------------------------------------
# Reading and changing a name in a text
# --------------------------------------------------------------------------
def _spans(reg, text: str) -> list:
    """`[(start, end, mention)]` in characters, or [] where the words of the
    text and its characters do not line up."""
    tokens = list(re.finditer(r"[^\W_]+", text))
    words = team_registry.words_in(text)
    if len(tokens) != len(words):
        # "Bears'" and an accent count the same; anything else is left alone.
        return []
    return [(tokens[m.start].start(), tokens[m.end - 1].end(), m)
            for m in reg.mentions(text)]


def _bare(teams: Teams, team, m) -> bool:
    """Whether a mention is a team's nickname with nothing beside it that
    says whose, and no other team here could be the one meant."""
    if m.alias not in _nicknames(team) or team.team_id not in m.team_ids:
        return False
    clubs = teams.reg.clubs(m.team_ids)
    return len(clubs) > 1 and not (clubs - {team.club}) & (teams.clubs | teams.maybe)


def _capital(text: str, start: int) -> bool:
    return text[start:start + 1].isupper() or text[start:start + 1].isdigit()


def _swap(text: str, changes: list) -> str:
    for start, end, new in sorted(changes, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _names(teams: Teams, team, text: str) -> bool:
    """Whether a text names a team by a name only its club has."""
    return any(teams.reg.clubs(m.team_ids) == {team.club} for m in teams.reg.mentions(text))


def renamed(text: str, teams: Teams, prose: bool = False) -> str:
    """A model's words about these teams with a look-alike's whole name, and
    a bare nickname, made the team's own. `prose` leaves the nickname."""
    text = str(text or "")
    if not text or not teams.subjects:
        return text
    changes = []
    for start, end, m in _spans(teams.reg, text):
        clubs = teams.reg.clubs(m.team_ids)
        for team in teams.subjects:
            if len(clubs) == 1 and clubs <= teams.alikes & _alikes(teams.reg, team.team_id):
                # "Chicago Bears" in a brief about Cal: the model's guess.
                changes.append((start, end, team.display_name))
                break
            if not prose and _bare(teams, team, m) and not _names(teams, team, text):
                changes.append((start, end, team.display_name))
                break
    return _swap(text, changes)


# --------------------------------------------------------------------------
# The brief and its searches
# --------------------------------------------------------------------------
_SEARCHED = ("search_query", "search_fallback", "live_entity", "forecast_query")
_SAID = ("subject", "search_objective", "why_now", "title")


def in_brief(plan, notes):
    """The plan with its brief naming the teams the request means: what is
    searched, what a scoreboard is asked, what the writer is told."""
    import dataclasses

    try:
        teams = Teams(getattr(notes, "teams", None))
        if plan.brief is None or not teams:
            return plan
        said = " ".join(str(getattr(plan.brief, n, "") or "")
                        for n in ("subject", "live_entity", "search_query"))
        # A brief that names the team itself has it right, and whoever else
        # it names belongs in the story.
        wrong = any(not _names(teams, t, said) for t in teams.subjects)
        brief = copy.copy(plan.brief)
        changed = []
        for name in (*_SEARCHED, *_SAID):
            old = str(getattr(brief, name, "") or "")
            if not old or (not wrong and name in _SAID):
                continue
            new = (renamed(old, teams, prose=name in _SAID) if wrong
                   else _nickname_out(old, teams))
            if name in ("search_query", "search_fallback"):
                new = _with_sport(new, teams)
            if new != old:
                setattr(brief, name, new)
                changed.append(f"{name}: {old!r} -> {new!r}")
        for name in ("search_angles", "must_establish", "cautions"):
            old = list(getattr(brief, name, None) or ())
            new = [renamed(v, teams, prose=name != "search_angles") if wrong and
                   isinstance(v, str) else v for v in old]
            if new != old:
                setattr(brief, name, new)
                changed.append(name)
        for r in teams.open:
            # A search for the famous one finds the famous one, and its
            # headlines would then settle the name: asked as it was said.
            for name in ("search_query", "search_angles"):
                old = getattr(brief, name, None)
                new = ([_as_said(v, r, teams) for v in old] if isinstance(old, list)
                       else _as_said(old, r, teams))
                if old and new != old:
                    setattr(brief, name, new)
                    changed.append(f"{name}: as the listener said it")
        filed = category(brief.category, notes, plan.query, teams)
        if filed != brief.category:
            changed.append(f"category: {brief.category!r} -> {filed!r}")
            brief.category = filed
            key = getattr(notes, "caption_key", "")
            if key:
                import live_captions

                live_captions.publish_category(key, filed)
        if not changed:
            return plan
        SINCE_BOOT["briefs_corrected"] += 1
        log.info("teams: the brief for %r: %s", plan.query, "; ".join(changed))
        return dataclasses.replace(plan, brief=brief)
    except Exception:  # noqa: BLE001 - never worth an episode
        log.exception("could not name an episode's teams in its brief")
        return plan


def _as_said(text, r, teams: Teams) -> str:
    """A search with a model's pick for an open name put back to the name."""
    text = str(text or "")
    own = {teams.reg.teams[t].club for t in r.candidates if t in teams.reg.teams}
    changes = []
    for start, end, m in _spans(teams.reg, text):
        clubs = teams.reg.clubs(m.team_ids)
        if len(clubs) == 1 and clubs <= own - teams.clubs and m.alias.endswith(r.mention):
            changes.append((start, end, text[end - len(r.mention):end]))
    return _swap(text, changes)


def _nickname_out(text: str, teams: Teams) -> str:
    """Only the bare nickname made whole, for a brief that has the team."""
    changes = [(s, e, t.display_name) for s, e, m in _spans(teams.reg, text)
               for t in teams.subjects
               if _bare(teams, t, m) and not _names(teams, t, text)]
    return _swap(text, changes)


def _with_sport(query: str, teams: Teams) -> str:
    """"California Golden Bears transfer portal" is three teams' search until
    the sport is in it. One team only; two are a game and say it."""
    if len(teams.subjects) != 1 or not teams.settled:
        return query
    team = teams.settled[0]
    words = team_registry.words_in(query)
    if team.level != "college" or team_resolver._sports_in(words) \
            or team_resolver._leagues_in(words) or not _names(teams, team, query):  # noqa: SLF001
        return query
    return f"{query} {_SPORT_SAID.get(team.league, team.sport)}"


# --------------------------------------------------------------------------
# The articles
# --------------------------------------------------------------------------
_SCREEN: "contextvars.ContextVar" = contextvars.ContextVar("fam_team_screen", default=None)


@contextlib.contextmanager
def screening(notes):
    """Put an episode's teams in force for the research inside the block."""
    teams = None
    try:
        teams = Teams(getattr(notes, "teams", None))
    except Exception:  # noqa: BLE001
        log.exception("could not read an episode's teams; screening nothing")
    token = _SCREEN.set(teams if teams is not None and teams.subjects else None)
    try:
        yield
    finally:
        _SCREEN.reset(token)


def another_team(title: str, url: str, passages, teams: Teams) -> str:
    """The look-alike an article is about, or "". An article that names the
    episode's own team anywhere, or may, is kept."""
    if not teams.subjects or not teams.alikes:
        return ""
    found = team_resolver.resolve_teams(title, url=url, registry=teams.reg)
    clubs = {r.club for r in found if r.club}
    other = clubs & teams.alikes
    if not other or clubs & teams.clubs:
        return ""
    for text in passages or ():
        if any(teams.reg.clubs(m.team_ids) <= teams.clubs
               for m in teams.reg.mentions(str(text or ""))):
            return ""
    return sorted(other)[0]


def screen(results) -> tuple:
    """`(kept, [(result, team)])` for one search's results, in order. With
    no team in force, all of them."""
    teams = _SCREEN.get()
    results = list(results or ())
    if teams is None:
        return results, []
    kept, out = [], []
    try:
        for r in results:
            other = another_team(str(getattr(r, "title", "") or ""),
                                 str(getattr(r, "url", "") or ""),
                                 getattr(r, "highlights", None), teams)
            if other:
                out.append((r, other))
            else:
                kept.append(r)
    except Exception:  # noqa: BLE001
        log.exception("could not screen the articles by team")
        return results, []
    SINCE_BOOT["articles_dropped"] += len(out)
    return kept, out


# --------------------------------------------------------------------------
# The writer
# --------------------------------------------------------------------------
def _what(team) -> str:
    side = _SPORT_SAID.get(team.league, "")
    return f"a {side} team" if team.level == "college" else (
        f"the {side} team" if side else "the club")


def block(notes) -> str:
    """What the writer is told about the teams, or "" where no name in the
    episode could be mistaken."""
    try:
        teams = Teams(getattr(notes, "teams", None))
        lines = []
        for team in teams.subjects:
            others = _alikes(teams.reg, team.team_id) & teams.alikes
            if not others:
                continue
            names = _best_known(teams.reg, others)
            what = (_what(team) if team in teams.settled else
                    "a school. The request does not say which of its teams: say the sport, "
                    "and men's or women's, from the reporting")
            whole = f'"the {team.display_name}"'
            say = whole if team.spoken_name == team.display_name else (
                f'"{team.spoken_name}" or {whole}')
            lines.append(f"- {team.display_name}: {what}. Not "
                         + " or ".join(f"the {n}" for n in names)
                         + f". The first time, say {say}.")
        for r in teams.open:
            if len(teams.reg.clubs(r.candidates)) > 1:
                lines.append(
                    f'- "{r.mention.title()}": more than one team is called this, and the '
                    "request does not say which. Go by the reporting, and only where it "
                    "says the city or the school; if it never does, do not choose one.")
        if not lines:
            return ""
        return (
            "\nWhich team is which. Where a team is named here it is settled: do not "
            "decide it again, and leave out anything in the material that is about "
            "another team of the same name.\n" + "\n".join(lines) +
            "\nThe first time you name a team, say the city or the school, never the "
            "nickname alone: this is heard, not seen, and several teams share it. After "
            "that the nickname is fine.\n")
    except Exception:  # noqa: BLE001
        log.exception("could not tell the writer which teams these are")
        return ""


def _best_known(reg, clubs) -> list:
    """Up to three to warn of, the professional ones first: the ones a
    writer reaches for."""
    teams = [reg.teams[_sides(reg)[c][0]] for c in clubs]
    teams.sort(key=lambda t: (t.level != "pro", t.display_name))
    return [t.display_name for t in teams[:3]]


class Namer:
    """The first time a script names a team, by a name only that team has.
    The writer is asked to; this is the check that it did. One an episode."""

    def __init__(self, notes):
        try:
            self.teams = Teams(getattr(notes, "teams", None))
        except Exception:  # noqa: BLE001
            log.exception("could not read an episode's teams for its script")
            self.teams = None
        self.named: set = set()
        self.changed: list = []

    def say(self, sentence: str) -> str:
        """The sentence, with a bare nickname made whole where the listener
        has not yet been told whose it is."""
        teams = self.teams
        if not sentence or teams is None or not teams.subjects:
            return sentence
        try:
            named, changes = set(self.named), []
            for start, end, m in _spans(teams.reg, sentence):
                clubs = self._told(m)
                if clubs:
                    named |= clubs
                    continue
                if teams.reg.clubs(m.team_ids) & named - teams.clubs:
                    continue             # "the Chicago Bears called. The Bears..."
                for team in teams.subjects:
                    if team.club not in named and _bare(teams, team, m) \
                            and _capital(sentence, start):
                        changes.append((start, end, team.display_name))
                        named.add(team.club)
                        break
            if not changes:
                return sentence
            # The same kind of string: a sentence that opens a section (§931)
            # is marked after this.
            new = _swap(sentence, changes)
            self.changed.append(sentence)
            SINCE_BOOT["first_mentions"] += 1
            log.info("teams: said whole the first time: %r", new)
            return new
        except Exception:  # noqa: BLE001 - a name is never worth a sentence
            log.exception("could not check a sentence's teams")
            return sentence

    def _told(self, m) -> set:
        """Whose name a mention has made plain: a name only one club has, or
        the city or school of a team here ("St. Louis led by two")."""
        clubs = self.teams.reg.clubs(m.team_ids)
        if len(clubs) == 1:
            return set(clubs)
        return {t.club for t in self.teams.subjects
                if t.team_id in m.team_ids and m.alias == team_registry.norm(t.place)}

    def said(self, sentence: str) -> None:
        """A sentence that will be heard: what it names has been named."""
        teams = self.teams
        if teams is None or not teams.subjects:
            return
        for m in teams.reg.mentions(sentence):
            self.named |= self._told(m)


# --------------------------------------------------------------------------
# The title and the category
# --------------------------------------------------------------------------
def title(text: str, notes, script: str = "") -> str:
    """A title that says whose it is without the picture: "Bears QB Plans
    Exit" is Cal's. A look-alike it names in full stays only where the
    script says that team too."""
    try:
        teams = Teams(getattr(notes, "teams", None))
        if not text or not teams.subjects:
            return text
        changes = []
        for start, end, m in _spans(teams.reg, text):
            clubs = teams.reg.clubs(m.team_ids)
            for team in teams.subjects:
                wrong = (len(clubs) == 1
                         and clubs <= teams.alikes & _alikes(teams.reg, team.team_id)
                         and not any(teams.reg.clubs(o.team_ids) == clubs
                                     for o in teams.reg.mentions(script)))
                if _names(teams, team, text):
                    continue
                if wrong or (_bare(teams, team, m) and _capital(text, start)):
                    changes.append((start, end, team.spoken_name))
                    break
        if changes:
            SINCE_BOOT["titles"] += 1
            log.info("teams: the title %r now says whose", text)
        return _swap(text, changes)
    except Exception:  # noqa: BLE001
        log.exception("could not check a title's teams")
        return text


def _own_node(tree, team) -> str:
    for name in (team.display_name, *team.names):
        if not team_resolver._full_name(team, team_registry.norm(name)):  # noqa: SLF001
            continue                     # "California" is the state's node
        node = " ".join(str(name).lower().split())
        for wanted in (node, team_registry.norm(name)):
            if tree.get(wanted) is not None:
                return wanted
    return ""


def _general(tree, reg, team_ids) -> str:
    """The narrowest heading every one of these teams falls under."""
    import episode_logos

    leagues = {reg.teams[t].league for t in team_ids if t in reg.teams}
    nodes = ()
    if len(leagues) == 1:
        nodes = episode_logos.LEAGUE_NODES.get(next(iter(leagues)), ())
    headings = {episode_logos.SPORT_NODE.get(lg, "") for lg in leagues}
    if leagues and leagues <= set(team_registry.COLLEGE):
        headings = {"college sports"}
    wanted = [*nodes, *(headings if len(headings) == 1 else ()), "sports"]
    return next((n for n in wanted if n == "sports" or (n and tree.get(n) is not None)),
                "sports")


def file_again(notes, text: str = "") -> None:
    """After the articles: a filing an open name moved to its sport goes back
    where it was when it was the right team's after all, or to that team."""
    before = getattr(notes, "filed_before_teams", "")
    placed = getattr(notes, "category_placement", None)
    if not before or placed is None:
        return
    try:
        import dataclasses

        node = category(before, notes, text)
        if node != placed.node:
            notes.category_placement = dataclasses.replace(placed, node=node)
            key = getattr(notes, "caption_key", "")
            if key:
                import live_captions

                live_captions.publish_category(key, node)
    except Exception:  # noqa: BLE001
        log.exception("could not file an episode again")


def category(node: str, notes, text: str = "", teams: "Teams | None" = None) -> str:
    """The category an episode is filed under, held to its teams. A node that
    is a look-alike's - or one of the teams an open name may be - gives way
    to the team's own, else its league's, else its sport's. A league's node
    gives way when every team here plays at the other level and the words do
    not name that league. Anything else is returned as it came."""
    try:
        if not node:
            return node
        teams = teams or Teams(getattr(notes, "teams", None))
        if not teams:
            return node
        import episode_logos
        import topics

        reg, tree = teams.reg, topics.category_tree()
        key = " ".join(str(node).lower().split())
        ids = [t.team_id for t in teams.settled] + [
            t for r in teams.sides for t in r.candidates if t in reg.teams]
        clubs = reg.clubs(reg.candidates(key)) if any(
            team_resolver._full_name(reg.teams[t], team_registry.norm(key))  # noqa: SLF001
            for t in reg.candidates(key)) else set()
        wrong = False
        if clubs:
            if clubs & teams.clubs:
                return node
            wrong = bool(clubs & (teams.alikes | teams.maybe))
        elif ids and not teams.open:
            leagues = {lg for lg, nodes in episode_logos.LEAGUE_NODES.items() if key in nodes}
            theirs = {lg for t in ids for lg in reg.teams[t].leagues}
            level = {team_registry.LEAGUES[lg][1] for lg in leagues}
            wrong = bool(leagues and not leagues & theirs
                         and not level & {reg.teams[t].level for t in ids}
                         and not leagues & set(team_resolver._leagues_in(  # noqa: SLF001
                             team_registry.words_in(text))))
        if not wrong:
            return node
        if not ids:
            ids = [t for r in teams.open for t in r.candidates]
        new = ((_own_node(tree, reg.teams[ids[0]]) if len(ids) == 1 else "")
               or _general(tree, reg, ids))
        SINCE_BOOT["categories"] += 1
        log.info("teams: %r is filed under %s, not %s", text, new, node)
        return new
    except Exception:  # noqa: BLE001 - never worth an episode's filing
        log.exception("could not hold a category to its teams")
        return node


def words(text: str, notes, about: str = "") -> str:
    """The writer's own category words, held as the filed node is: they are
    read against the tree each time the episode is drawn, so "chicago bears
    news" is Chicago's picture as surely as the node is."""
    try:
        teams = Teams(getattr(notes, "teams", None))
        if not text or not teams or not (teams.alikes or teams.open):
            return text
        import stories

        node = stories.resolve_category(text)
        if not node:
            # Nothing in the tree says it, so it would be placed by nearness
            # of meaning, which knows no team from its look-alike.
            import topics

            ids = [t.team_id for t in teams.settled] or [
                t for r in (*teams.sides, *teams.open) for t in r.candidates]
            return _general(topics.category_tree(), teams.reg, ids)
        filed = category(node, notes, about, teams)
        return text if filed == node else filed
    except Exception:  # noqa: BLE001 - never worth an episode's filing
        log.exception("could not hold a category's words to its teams")
        return text


def tile(title_said: str, query: str, node: str, shown: str, sport: bool = False) -> tuple:
    """`(title, query, category)` of a composed tile, held to the teams its
    own headlines name. A tile is seen before its episode exists, and its
    category is what the episode is then filed under."""
    try:
        import types

        # Read off the headlines alone: the title and the question are the
        # composer's, and may be the guess this is here to catch.
        found = team_resolver.resolve_teams(shown, sport=sport)
        teams = Teams(found)
        if not teams or not (teams.alikes or teams.open):
            return title_said, query, node
        held = types.SimpleNamespace(teams=found)
        new = title(title_said, held, shown)
        # The question is what gets searched: a guess gives way to the team,
        # or goes back to the word while nothing says whose it is.
        asked = title(query, held, shown)
        for r in teams.open:
            new, asked = _as_said(new, r, teams), _as_said(asked, r, teams)
        if len(new) > TILE_TITLE:
            new = title_said             # a name cut in half says less
        filed = category(node, held, f"{title_said} {query}", teams)
        if (new, asked, filed) != (title_said, query, node):
            SINCE_BOOT["tiles"] += 1
            log.info("teams: the tile %r (%s) is %r (%s)", title_said, node, new, filed)
        return new, asked, filed
    except Exception:  # noqa: BLE001 - a check that broke never costs a tile
        log.exception("could not hold a tile to its teams")
        return title_said, query, node
