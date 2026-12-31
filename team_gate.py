"""The check a finished episode passes before it is kept (PROBLEMS.md §1030).

`team_identity` holds each stage to the team the request means as it is
written. This reads the finished script once more, because later steps
rewrite it: a length repair or a fact check hands back sentences no team
check has seen, and a cut can take out the one that said whose team it was.

    settle(sentences, notes)          the first mention, made whole in code
    faults(sentences, notes, query)   what code cannot mend
    ask(faults, notes)                what the one rewrite is asked
    held(plan, notes, sentences)      why it may not be kept, or ""

Three faults, each a script about the wrong team: it names a look-alike and
never its own; it uses words only the other level has, with nobody of that
level in it; or it settles a name the request left open on a team its
material never names. An episode written ahead gets one rewrite. Still wrong,
it is not kept and the tap writes it. In code, in memory; anything that goes
wrong here lets the episode through.
"""
from __future__ import annotations

import collections
import logging
from dataclasses import dataclass

import team_identity
import team_registry

log = logging.getLogger("fam.teams")

SINCE_BOOT: "collections.Counter[str]" = collections.Counter()

#: Said of one level and never of the other. Shorter than the resolver's
#: lists on purpose: those read a headline, and a script says "traded
#: touchdowns" of a college and "his sophomore season" of a professional.
ONLY_COLLEGE = ("transfer portal", "enter the portal", "entered the portal",
                "enters the portal", "redshirt", "redshirted", "national signing day")
ONLY_PRO = ("practice squad", "injured reserve", "waiver wire", "franchise tag")


@dataclass(frozen=True)
class Fault:
    what: str       # "other team", "level", "guess"
    detail: str     # for the log, the report and the writer


def _plain(sentence) -> str:
    return str(getattr(sentence, "sentence", sentence) or "")


def settle(sentences: list, notes) -> list:
    """The script with each team's first mention made whole. The same list
    when nothing changes."""
    if notes is None or not getattr(notes, "teams", None):
        return sentences
    try:
        namer, out, changed = team_identity.Namer(notes), [], 0
        for sentence in sentences:
            if not isinstance(sentence, str):
                namer.said(_plain(sentence))
                out.append(sentence)
                continue
            new = namer.say(str(sentence))
            namer.said(new)
            if new != str(sentence):
                changed += 1
                sentence = type(sentence)(new)      # a section still opens one (§931)
            out.append(sentence)
        if changed:
            SINCE_BOOT["first_mentions"] += changed
        return out if changed else sentences
    except Exception:  # noqa: BLE001 - never worth an episode
        log.exception("could not settle a finished script's teams")
        return sentences


def _clubs_named(reg, text: str) -> set:
    return {next(iter(c)) for c in (reg.clubs(m.team_ids) for m in reg.mentions(text))
            if len(c) == 1}


def _name(reg, club: str) -> str:
    team = next((t for t in reg.teams.values() if t.club == club), None)
    return team.display_name if team else club


def faults(sentences: list, notes, query: str = "", material: str = "") -> list:
    """What makes this a script about another team. [] when nothing does."""
    if notes is None or not getattr(notes, "teams", None) or not sentences:
        return []
    try:
        teams = team_identity.Teams(notes.teams)
        reg = teams.reg
        lines = [_plain(s) for s in sentences]
        text = " ".join(lines)
        namer = team_identity.Namer(notes)
        for line in lines:
            namer.said(line)
        named, out = _clubs_named(reg, text), []

        for team in teams.subjects:
            others = named & team_identity._alikes(  # noqa: SLF001
                reg, team.team_id) - teams.clubs
            if others and team.club not in namer.named:
                who = " and ".join(f"the {_name(reg, c)}" for c in sorted(others))
                out.append(Fault("other team", f"it names {who} and never says "
                                               f"{team.display_name}"))

        levels = {t.level for t in teams.subjects}
        if len(levels) == 1 and not teams.open:
            theirs = next(iter(levels))
            words = ONLY_PRO if theirs == "college" else ONLY_COLLEGE
            said = _said(text, words)
            present = {t.level for m in reg.mentions(text) for t in
                       (reg.teams[i] for i in m.team_ids) if t.club not in teams.clubs
                       and m.alias not in _shared(reg, teams)}
            if said and not _said(query, words) and not present - {theirs}:
                out.append(Fault("level", f'it says "{said}", which no '
                                          f"{'college' if theirs == 'college' else 'professional'}"
                                          " team has"))

        # A scoreboard was asked for the likeliest team (§1029), and what it
        # said is the script's to tell: only a name with nothing behind it.
        if material and not getattr(notes, "live_status", ""):
            for r in teams.open:
                mine = {reg.teams[t].club for t in r.candidates if t in reg.teams}
                backed = {c for m in reg.mentions(material) if m.alias != r.mention
                          for c in reg.clubs(m.team_ids)}
                for club in sorted(named & mine - backed):
                    out.append(Fault("guess", f'the request says "{r.mention}" and it says '
                                              f"the {_name(reg, club)}, which the material "
                                              "never names"))
        return out
    except Exception:  # noqa: BLE001 - never worth an episode
        log.exception("could not check a finished script's teams")
        return []


def _said(text: str, words) -> str:
    padded = " " + " ".join(team_registry.words_in(text)) + " "
    return next((w for w in words if f" {w} " in padded), "")


def _shared(reg, teams) -> set:
    """The bare nicknames of the teams here: "Bears" says no level."""
    return {n for t in teams.subjects for n in team_identity._nicknames(t)}  # noqa: SLF001


def material_of(plan, notes) -> str:
    """Everything the writer was given: the packets, and what stood beside."""
    from agents import supervisor_facts

    source = getattr(notes, "structured_plan", None) or getattr(
        notes, "length_source_plan", None) or plan
    return "\n".join(p for p in (
        getattr(source, "evidence", "") or getattr(notes, "written_from", "") or "",
        supervisor_facts.beside(source)) if p)


def check(plan, notes, sentences: list) -> list:
    if notes is None or not getattr(notes, "teams", None):
        return []
    try:
        material = material_of(plan, notes)
    except Exception:  # noqa: BLE001
        log.exception("could not read what a script was written from")
        material = ""
    return faults(sentences, notes, getattr(plan, "query", ""), material)


def ask(found: list, notes) -> str:
    """The one rewrite's instruction."""
    lines = [f"- The script is wrong about its team: {f.detail}." for f in found]
    lines.append("Rewrite only what is about the wrong team, from the material. Where the "
                 "material does not say which team it is, say only what it does say.")
    return "\n".join(lines) + "\n" + team_identity.block(notes)


def note(notes, **what) -> None:
    """On the episode's quality row, beside the score check's decisions."""
    held_already = getattr(notes, "team_gate", None) or {}
    notes.team_gate = {**held_already, **what}


def held(plan, notes, sentences: list) -> str:
    """Why this finished script may not be kept, or "". Records each failure
    with the resolutions it was judged by."""
    found = check(plan, notes, sentences)
    if notes is None or not getattr(notes, "teams", None):
        return ""
    SINCE_BOOT["checked"] += 1
    if not found:
        if getattr(notes, "team_gate", None):
            note(notes, held=False)
        return ""
    SINCE_BOOT["held"] += 1
    why = "; ".join(f.detail for f in found)
    note(notes, held=True, faults=[f"{f.what}: {f.detail}" for f in found])
    log.warning("teams: %r may not be kept: %s | %s", getattr(plan, "query", ""), why,
                " | ".join(f"{r.mention}: {r.status} {r.team_id or r.club} "
                           f"({'; '.join(r.evidence)})" for r in notes.teams))
    return "it is about the wrong team: " + why
