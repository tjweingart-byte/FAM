"""The editor's call for a content-driven episode (rule:content-driven-length).

Before a browse episode is written, one small Haiku call reads the retrieved
material and decides what is worth telling: the candidate beats, which clear
the bar, the through-line. **It never chooses a length** - `episode_length`
turns its answer into a word budget in code.

Where it runs (Phase 0's latency plan, the owner's yes on 2026-12-09):
- **ahead of the tap** - the 05:00/17:00 editions, Trending, Start here, push
  and the write-ahead - inside `ScriptGenerator.prepare`, after retrieval and
  before the writer's request is built. Nobody waits on it;
- **on a tap that found nothing written**, beside the writer, never in front
  of the first word (`ScriptGenerator._stream_length_tandem`): the writer opens
  on the lead while this runs, and writes the rest from its plan.

Structured output (`output_config.format: json_schema`, as the brief asks),
validated in code (`episode_length.parse_plan`); a failure is asked once more,
then the episode is written at legacy length and the failure recorded. Never
raises.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import time
from typing import Optional

import episode_length as L
import metering
import pipeline_errors
from config import SMALL_MODEL, settings

log = logging.getLogger("fam.length")

PLAN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["beats", "selected", "held", "angle", "assessment", "thin_reason"],
    "properties": {
        "beats": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "summary", "why_it_matters", "priority",
                             "novelty", "source_ids", "size"],
                "properties": {
                    "id": {"type": "string"},
                    "summary": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                    "priority": {"type": "integer", "enum": [1, 2, 3]},
                    "novelty": {"type": "string", "enum": list(L.NOVELTY)},
                    "source_ids": {"type": "array", "items": {"type": "string"}},
                    "size": {"type": "string", "enum": list(L.SIZES)},
                },
            },
        },
        "selected": {"type": "array", "items": {"type": "string"}},
        "held": {"type": "array", "items": {"type": "string"}},
        "angle": {"type": "string"},
        "assessment": {"type": "string", "enum": list(L.ASSESSMENTS)},
        "thin_reason": {"type": "string"},
    },
}

SYSTEM = """You are the editor for FAM: short spoken audio stories about what \
a listener follows, told so they can be part of the conversation. You decide \
what is worth telling before anything is written. You never write the script \
and you never choose its length."""

PLANNER_PROMPT = """You are the editor for a FAM audio brief on: {topic}
{listener}{covered}{roundup}
Before anything is written, decide what is worth telling.

From the material below, identify every candidate story beat: a distinct,
specific piece of information this listener would want. A beat is a
development, a result, a decision, a number that means something, or a
concrete upcoming event. A beat is NOT background the listener already knows,
a restatement of another beat, or speculation the sources don't support.

For each candidate beat return:
- id: a short id, "b1", "b2", ...
- summary: one line
- why_it_matters: one line, for this listener. If you cannot write this line,
  it is not a beat.
- priority: 1 = the lead (exactly one beat), 2 = should hear, 3 = nice to know
- novelty: "new" | "update" | "background" | "already_covered"
- source_ids: the source labels it rests on, as the material labels them
- size: "short" | "standard" | "complex" (how much room it needs to land when
  heard; use "complex" only if it truly needs a line of setup)

Then decide:
- selected: ordered beat ids that clear this bar: "Would a smart friend who
  follows {topic} be annoyed not to hear this?" Lead first, then the order
  that is easiest to follow by ear.
- held: real beats that did not clear the bar
- angle: one sentence, the through-line connecting the selected beats
- assessment: "thin" | "normal" | "rich"
- thin_reason: if thin, what is missing (e.g. "no developments in last 48h",
  "single source", "no numbers or reaction yet"); otherwise ""

Rules:
- Do not choose a length. Do not add beats to make the episode longer.
- Selecting one beat is a valid answer on a quiet day.
- Never select "already_covered" beats.
- Only what the material below says. Nothing from memory.
- Sports: an injury is a beat only when a major player - a side's leading
  player by the figures, or one the sources single out as central - is out or
  doubtful, and then one beat, never the lead, priority 3. Every other injury
  is not a beat: leave the injury report out (§880).

It is currently {now}.

<material>
{material}
</material>"""

#: When an earlier edition of the same daily episode exists, what it was
#: called - the history the planner can see (`EpisodePlan.covered`).
COVERED_NOTE = """
This listener's previous briefings on this topic were called:
{titles}
Mark any candidate that repeats one of these as "already_covered" unless there
is a genuine new development, in which case mark it "update".
"""


#: A followed playlist topic's daily top five (PROBLEMS.md §877): the editor
#: picks the day's stories rather than one story's beats.
ROUNDUP_NOTE = """
This is the listener's daily top five on {topic}: the five most important
distinct stories of the last 24 hours, each told briefly. Here a beat is one
whole story - never two beats about the same story. Priority 1 is the day's
top story. Select at most {stories}, most important first. If the material
holds fewer distinct stories, select fewer: never split one story to make
up the number.
"""


def material_for(plan) -> str:
    """What the planner reads: the live state, the player reports, the local
    findings and the evidence - the same material the writer reads, in the
    same order. Never raises."""
    parts = []
    for name in ("live", "players"):
        value = getattr(plan, name, None)
        if value is None:
            continue
        try:
            block = value.as_prompt_block()
        except Exception:  # noqa: BLE001
            block = ""
        if block:
            parts.append(block.strip())
    try:
        from script_generator import build_local_block

        local = build_local_block(plan)
    except Exception:  # noqa: BLE001
        local = ""
    if local:
        parts.append(local.strip())
    evidence = (getattr(plan, "evidence_digest", "") or getattr(plan, "evidence", "")
                or "").strip()
    if evidence:
        parts.append(evidence)
    return "\n\n".join(parts)


def build_prompt(plan) -> str:
    import listener_clock

    brief = getattr(plan, "brief", None)
    subject = str(getattr(brief, "subject", "") or "").strip()
    topic = subject or plan.query
    listener = f"The listener asked: {plan.query}\n" if subject else ""
    why_now = str(getattr(brief, "why_now", "") or "").strip()
    if why_now:
        listener += f"Why now: {why_now}\n"
    covered = ""
    if getattr(plan, "covered", ()):
        covered = COVERED_NOTE.format(
            titles="\n".join(f"- {t}" for t in plan.covered))
    roundup = ""
    if getattr(plan, "length_kind", "") == L.ROUNDUP:
        roundup = ROUNDUP_NOTE.format(topic=topic, stories=L.roundup_stories())
    return PLANNER_PROMPT.format(topic=topic, listener=listener, covered=covered,
                                 roundup=roundup,
                                 now=listener_clock.now_line(),
                                 material=material_for(plan))


def _text(response) -> str:
    return "".join(getattr(b, "text", "") or ""
                   for b in (getattr(response, "content", None) or [])
                   if getattr(b, "type", "") == "text")


async def ask(client, plan, notes, *, effort: str, timeout: float = 0.0) -> tuple:
    """`(data, calls)`: the planner's parsed answer, or None after one retry.
    Never raises."""
    content = build_prompt(plan)
    calls = 0
    last = ""
    for attempt in (1, 2):
        calls += 1
        began = time.monotonic()
        try:
            call = client.messages.create(
                model=SMALL_MODEL, max_tokens=4000, system=SYSTEM,
                output_config={"effort": effort,
                               "format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
                messages=[{"role": "user", "content": content}])
            response = await (asyncio.wait_for(call, timeout) if timeout else call)
            metering.fold_call(notes, SMALL_MODEL, getattr(response, "usage", None))
            data = json.loads(_text(response))
            L.parse_plan(data)          # raises PlanInvalid
            pipeline_errors.step("length planner", "ahead" if not timeout else "tap",
                                 "ok", time.monotonic() - began)
            return data, calls
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a plan never costs an episode
            last = f"{type(exc).__name__}: {exc}"[:200]
            log.warning("length planner attempt %d failed for %r: %s",
                        attempt, plan.query, last)
    pipeline_errors.record("length planner", "no plan; legacy length",
                           last, plan.query, pipeline_errors.NOTICE)
    return None, calls


async def plan_length(generator, plan, notes, kind: str, *, tap: bool = False):
    """The `LengthPlan` for this episode, or None (legacy length). Never raises.

    Ahead of the tap a thin plan widens retrieval once and is planned again
    (`ScriptGenerator.widen_for_length`); on a tap it never does - a second
    search beside a listener is the slow path the latency plan keeps off the
    tap - so a thin tap is written as short as its material."""
    try:
        client = getattr(generator, "client", None)
        if client is None or not (plan.evidence or plan.live is not None):
            return None
        effort = (settings.length_planner_tap_effort if tap
                  else settings.length_planner_effort)
        timeout = float(settings.length_tap_wait_seconds) if tap else 0.0
        data, calls = await ask(client, plan, notes, effort=effort, timeout=timeout)
        if data is None:
            return None
        decided = _decide(kind, data, widened=tap, calls=calls)
        if decided.status != L.STATUS_THIN:
            return decided
        # B. Thin: one widened retrieval pass, guided by thin_reason, then
        # the planner again on the combined material.
        widened = await generator.widen_for_length(plan, notes, decided.thin_reason)
        if widened is None:
            return dataclasses.replace(_decide(kind, data, widened=True, calls=calls),
                                       widened_retrieval=False)
        cap = int(L.config().get("max_llm_calls_per_episode", 4)) - 2
        if calls >= cap:
            return _decide(kind, data, widened=True, calls=calls)
        again, more = await ask(client, widened, notes, effort=effort)
        if again is None:
            return _decide(kind, data, widened=True, calls=calls + more)
        result = _decide(kind, again, widened=True, calls=calls + more)
        result.evidence = widened.evidence      # the writer reads it too
        return result
    except Exception:  # noqa: BLE001
        log.warning("length planning failed; legacy length", exc_info=True)
        return None


def _decide(kind: str, data: dict, *, widened: bool, calls: int):
    beats, selected, held, angle, assessment, thin = L.parse_plan(data)
    return L.decide(kind, beats, selected, held, angle=angle,
                    assessment=assessment, thin_reason=thin, widened=widened,
                    llm_calls=calls)


def note(notes, length_plan, *, path: str) -> None:
    """The plan on the episode's notes (`ScriptNotes.length`), for the log,
    the quality record and the stored `held_beats`. Never raises."""
    if notes is None or length_plan is None:
        return
    try:
        fields = length_plan.log_fields()
        fields["path"] = path
        fields["held_beats"] = length_plan.held_record()
        fields["selected_beats"] = [b.as_dict() for b in length_plan.selected_beats]
        fields["angle"] = length_plan.angle
        notes.length = fields
        log.info("LENGTH %s %s: %s", path, length_plan.kind, json.dumps(
            {k: v for k, v in fields.items()
             if k not in ("held_beats", "selected_beats")}, sort_keys=True))
    except Exception:  # noqa: BLE001
        log.warning("could not note the length plan", exc_info=True)
