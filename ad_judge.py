"""The Judge: one call that scores the week's clips on seven questions, and
the ranking code makes of it (§1006, `docs/agent_rule_proposals/judge.md`).

One batched call to a small model, from captions and numbers alone, through
`agents/models.py` ([agent-model-layer]). It gives words, never numbers:
code turns them into a score, ranks the clips and cuts the list
(every-agent.md "never" 3). It never reads who made a clip
(every-agent.md "never" 9): the handle, the link and any address are left out.

**Whenever it cannot answer - off, unsigned, late, sent back twice - the
clips are ranked by their numbers alone and the page says so**: a layer that
adds quality must not subtract availability.
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

import ad_candidates as AC
import ad_store
import communities
import config

AGENT, TASK, RULE_BOOK = "ad_judge", "score clips", "judge.md"
#: The longest one call may take: shorter than `ad_store.QUIET_SECONDS`.
MOST_SECONDS = 360.0

#: The plan's seven, in its order, with the question each one asks.
QUESTIONS = {
    "momentum": "Is it still rising, or already past its peak?",
    "audience_fit": "Would a 45 to 65 year old stop for it?",
    "bridge": "Can one line turn from it to FAM without feeling forced?",
    "recreatable": "Can the idea be remade without the original footage or sound?",
    "owner_reachable": "Is the original creator identifiable and contactable?",
    "sound_usable": "Is the audio original or commercially cleared?",
    "brand_safe": "Is it free of everything on the exclusion list?",
}
#: What a word is worth. "unsure" is worth what "weak" is, and the page says
#: which questions a person must answer.
WORTH = {"no": 0, "weak": 1, "unsure": 1, "good": 2, "strong": 3}
#: Every question counts the same. Why a table: results will show which ones
#: predicted a good ad, and only a person changes a weight.
WEIGHTS = {q: 1.0 for q in QUESTIONS}
#: A problem clip under this score is not offered. Why only those: a problem
#: ad has a sourced statistic to open on instead of a weak clip.
PROBLEM_BAR = 0.5

#: What a second call may put right. Anything else - off, held, declined -
#: would only be said again.
WORTH_ASKING_AGAIN = ("ok", "invalid", "unreadable", "out_of_room", "timeout", "unavailable")


class NothingToScore(Exception):
    """Every clip was excluded or put away before the call."""


Word = Literal["no", "weak", "good", "strong", "unsure"]


class Score(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clip: str = Field(..., max_length=8)
    momentum: Word
    audience_fit: Word
    bridge: Word
    recreatable: Word
    owner_reachable: Word
    sound_usable: Word
    brand_safe: Word
    reason: str = Field(..., max_length=600)


class Scores(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scores: list[Score]


INSTRUCTIONS = """The clips to score are in the <evidence> tags, one block each, headed
by its id (c1, c2...). You have a caption, sometimes a line from FAM's team
on what happens in it, and what code worked out from its numbers. You have
not seen any clip.

Answer with one entry per clip, every id once, spelled as given. For each:
""" + "\n".join(f"- {q}: {asks}" for q, asks in QUESTIONS.items()) + """
Each is one of "no", "weak", "good", "strong" or "unsure".
- reason: one or two plain sentences on what decided it. No figures, and
  nobody's name or handle.
"""


def _known(value: Optional[int]) -> str:
    return "not recorded" if value is None else f"{value:,}"


def _people(clip: dict, about: str) -> list[str]:
    """Who a clip's words may name: its creator's handle, that handle written
    as a name ("Jane Roe" for jane.roe_ski), and anybody the team's own line
    names. The caption's words never excuse a name in the team's line."""
    handle = (clip.get("handle") or "").lower()
    found = communities.note_people(clip.get("happens") or "", (about,))
    if len(handle) > 2:
        found.append(handle)
        found += [m.group(0) for m in communities._NAME_RUN.finditer(clip.get("caption") or "")
                  if all(w in handle for w in m.group(0).lower().split())]
    return found


def block(ident: str, clip: dict, now: float, problems: dict) -> str:
    """One clip as the Judge reads it: nothing that names or reaches its
    creator."""
    n, days, grew = AC.latest(clip), AC.age_days(clip, now), AC.growth(clip)
    about = problems.get(clip["problem"], "")
    happens, people = clip.get("happens") or "", _people(clip, about)
    lines = [
        f"{ident}",
        ("For: a problem ad about " + (about or "a problem FAM answers")
         if clip["kind"] == AC.PROBLEM else "For: an attention ad"),
        "Caption: " + communities.redacted(clip["caption"], people)[:400],
    ]
    if happens:
        lines.append("What happens, from FAM's team: " + communities.redacted(
            happens, people))
    lines += [
        f"Likes: {_known(n['likes'])}. Comments: {_known(n['comments'])}. "
        f"Shares: {_known(n['shares'])}.",
        "Posted: " + (f"about {days} days ago" if days is not None else "not recorded"),
        "Since it was first noted: " + (
            f"likes changed by {grew[0]:+d}% in {grew[1]:g} days" if grew
            else "only one reading, so nothing shows whether it is rising"),
        "Creator's handle: " + ("on file" if clip.get("handle") else "not found"),
    ]
    return "\n".join(lines)


def request(clips: list[dict], now: float, problems: dict):
    """The one call for `clips`. Raises on a clip that is not ready: the
    exclusion list comes before scoring, whoever calls this (rule:ad-agent)."""
    from agents import models

    for clip in clips:
        state, why = AC.state_of(clip)
        if state != AC.READY:
            raise ValueError(f"{clip['id']} may not be scored: {why}")
    s = config.settings
    return models.AgentRequest(
        agent=AGENT, task=TASK, switch_setting="ad_judge_agent",
        model_setting="ad_judge_model", rule_book=RULE_BOOK, schema=Scores,
        instructions=INSTRUCTIONS,
        material=(("evidence", "\n\n".join(
            block(f"c{i}", clip, now, problems) for i, clip in enumerate(clips, 1))),),
        timeout=min(MOST_SECONDS, float(s.ad_judge_timeout_seconds)),
        max_tokens=int(s.ad_judge_max_tokens), effort="low", surface="background")


def refused(value: Optional[dict], count: int) -> str:
    """Why code sends an answer back, or "" when it stands."""
    got = [row["clip"] for row in (value or {}).get("scores") or ()]
    want = [f"c{i}" for i in range(1, count + 1)]
    return "" if sorted(got) == sorted(want) else \
        f"it answered for {len(set(got) & set(want))} of {count} clips"


def may_run() -> str:
    """Why the Judge cannot be asked now, in words, or ""."""
    from agents import names

    if AGENT in names.PROPOSED:
        return "the Judge's rule book is waiting for the owner's signature"
    from agents import roster

    state = roster.status(AGENT)
    return "" if state["may_run"] else f"the Judge is off ({state['why_not']})"


def _reason(text: str, clip: dict, now: float) -> str:
    """Its sentence, unless it holds a figure its material did not or a way
    to reach somebody: those are a model's invention."""
    text = " ".join((text or "").split())[:400]
    given = communities._figures(block("", clip, now, {}) + INSTRUCTIONS)
    own = (clip.get("handle") or "").lower()
    if (communities._figures(text) - given or communities._EMAIL.search(text)
            or communities._HANDLE.search(text) or communities._PROFILE.search(text)
            or (len(own) > 2 and own in text.lower())):
        return "The Judge's reason is left out: it named a figure or a person."
    return text


def rank(clips: list[dict], ids: list[str], value: Optional[dict], why_not: str,
         now: float) -> dict:
    """The shortlist: `{attention, problem, dropped, judged, why_not}`. A list
    is never padded: fewer good clips is a short list."""
    rows = {}
    if value is not None:
        rows = {ids[int(r["clip"][1:]) - 1]: r for r in value["scores"]}
    entries, dropped = [], {}
    for clip in clips:
        base = AC.pull(clip, now)
        entry = {"id": clip["id"], "kind": clip["kind"], "pull": base,
                 "score": None, "answers": None, "ask": [],
                 "reason": "Ranked by its numbers alone."}
        row = rows.get(clip["id"])
        if row:
            answers = {q: row[q] for q in QUESTIONS}
            if answers["brand_safe"] == "no":
                # Off the list, not marked down: a score never buys back a
                # clip the exclusion list would drop.
                dropped[clip["id"]] = "The Judge: not brand safe. " + _reason(row["reason"], clip, now)
                continue
            total = sum(WORTH[answers[q]] * WEIGHTS[q] for q in QUESTIONS)
            entry.update(score=round(total / (3 * sum(WEIGHTS.values())), 3), answers=answers,
                         ask=[q for q in QUESTIONS if answers[q] == "unsure"
                              or (q == "brand_safe" and answers[q] == "weak")],
                         reason=_reason(row["reason"], clip, now))
            if clip["kind"] == AC.PROBLEM and entry["score"] < PROBLEM_BAR:
                dropped[clip["id"]] = ("Under the bar for a problem clip, so that ad opens on a "
                                       "statistic. " + entry["reason"])
                continue
        entries.append(entry)
    entries.sort(key=lambda e: (-(e["score"] or 0.0), -e["pull"], e["id"]))
    s, out = config.settings, {"dropped": dropped, "judged": value is not None,
                               "why_not": why_not}
    for kind, most in ((AC.ATTENTION, s.ad_shortlist_attention),
                       (AC.PROBLEM, s.ad_shortlist_problem)):
        mine = [e for e in entries if e["kind"] == kind]
        out[kind] = mine[:max(0, int(most))]
        for e in mine[max(0, int(most)):]:
            dropped[e["id"]] = "Below the shortlist."
    return out


# --------------------------------------------------------------------------
# The run


def steps(held, ask=None) -> list:
    """The Monday run, as `run_budget` carries it. Code before model: only
    `score` calls one, and only for clips that passed everything before it."""
    async def choose(run) -> dict:
        clips = await asyncio.to_thread(held.clips)
        kept, dropped = AC.choose(clips, time.time())
        return {"ids": [c["id"] for c in kept], "dropped": dropped}

    async def ready(ids: list[str]) -> list[dict]:
        """Those clips as they are now: one excluded since the last step, or
        since the run was cut off, is gone."""
        by_id = {c["id"]: c for c in await asyncio.to_thread(held.clips)}
        return [by_id[i] for i in ids if i in by_id and AC.state_of(by_id[i])[0] == AC.READY]

    async def score(run) -> dict:
        ids = run.before("choose")["ids"]
        why = "" if ask is not None else may_run()

        async def build():
            clips = await ready(ids)
            if not clips:
                raise NothingToScore
            problems = {p["id"]: p["name"] for p in await asyncio.to_thread(held.problems)}
            return request(clips, time.time(), problems), [c["id"] for c in clips]

        # One call, and one more only when code sends the answer back or it
        # never came (every-agent.md "always" 3).
        for attempt in ("first", "second") if not why else ():
            try:
                answer, asked = await run.call(attempt, build, ask)
            except NothingToScore:
                return {"ids": [], "value": None, "why_not": "there was nothing to score"}
            back = (refused(answer["value"], len(asked)) if answer["status"] == "ok"
                    else f"{answer['status']}: {answer['reason']}")
            if not back:
                return {"ids": asked, "value": answer["value"], "why_not": "",
                        "model": answer["model"]}
            why = f"the Judge did not answer ({back})"
            if answer["status"] not in WORTH_ASKING_AGAIN:
                break
        return {"ids": ids, "value": None, "why_not": why}

    async def shortlist(run) -> dict:
        scored = run.before("score")
        clips = await ready(scored["ids"])
        out = rank(clips, scored["ids"], scored["value"], scored["why_not"], time.time())
        out["model"] = scored.get("model", "")
        out["dropped"] = {**run.before("choose")["dropped"], **out["dropped"]}
        out["at"] = time.time()
        return out

    return [("choose", "applying the exclusions and the numbers", choose),
            ("score", "the Judge's one call", score),
            ("shortlist", "ranking the shortlist", shortlist)]


def view(held, now: float = 0.0) -> dict:
    """Everything the page draws. Reads the store: call it in a thread."""
    import run_budget as rb

    now = now or time.time()
    clips = []
    for clip in held.clips():
        state, why = AC.state_of(clip)
        clips.append(dict(clip, state=state, why=why, numbers=AC.latest(clip),
                          growth=AC.growth(clip), suggests=AC.suggests(clip),
                          too_small=AC.too_small(clip)))
    states = {c["id"]: c["state"] for c in clips}
    seconds, tokens = rb.limits()

    def told(run: Optional[dict]) -> Optional[dict]:
        if not run:
            return None
        if run["status"] == rb.RUNNING and now - run["beat_at"] >= ad_store.QUIET_SECONDS:
            # Its server died without a word: the page offers to carry it on.
            run = dict(run, status=rb.INTERRUPTED,
                       note="the run went quiet, so its server is taken to have died")
        return {k: run[k] for k in ("id", "started_at", "beat_at", "status", "sittings",
                                    "seconds", "tokens", "earlier_seconds",
                                    "earlier_tokens", "note")}

    done = held.latest_run(rb.FINISHED)
    short = ((done or {}).get("state") or {}).get("done", {}).get("shortlist")
    if short:
        # A clip excluded or put away since the run is not offered now.
        for kind in AC.KINDS:
            short[kind] = [e for e in short[kind] if states.get(e["id"]) == AC.READY]
    return {"clips": clips, "problems": held.problems(), "run": told(held.latest_run()),
            "shortlist": short, "shortlist_run": told(done),
            "exclusions": AC.EXCLUSIONS, "questions": QUESTIONS,
            "judge": {"may_run": not may_run(), "why_not": may_run()},
            "limits": {"minutes": seconds / 60, "tokens": tokens,
                       "likes": config.settings.ad_min_likes,
                       "shares": config.settings.ad_min_shares,
                       "attention": config.settings.ad_shortlist_attention,
                       "problem": config.settings.ad_shortlist_problem}}
