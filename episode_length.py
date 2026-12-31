"""Content-driven episode length (rule:content-driven-length).

**The length of a browse episode is an output of the editorial decision about
what is worth telling, never an input to the writer.** A planner call
(`length_planner.py`) reads the retrieved material and lists the beats worth
telling; this module turns that list into a word budget, in code:

    budget = hook + sum(words each selected beat needs) + close

clamped to the type's floor and ceiling. Over the ceiling, whole beats are held
back by priority (never the lead, never squeezed). Under the floor, retrieval
is widened once; still thin, the episode is written short and marked
`insufficient_material` - never padded (the owner's default, 2026-12-09).

Everything here is deterministic and has no I/O beyond reading
`episode_length_config.json` once, so all of it is unit-tested
(`tests/test_episode_length.py`).

**Search and Go Deeper are untouched** (`mode_for` returns "legacy" for them and
for anything with a follow-up `context`): nothing in this module is consulted
on their path, and `tests/test_episode_length.py` checks their prompts byte for
byte against `tests/fixtures/legacy_prompts.json`.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

from spoken_text import speakable

#: The same sentence is counted many times while an episode is written and
#: paced (the reader, the assembler, the pacer); its said form is kept.
_said = lru_cache(maxsize=4096)(speakable)

log = logging.getLogger("fam.length")

CONFIG_PATH = Path(__file__).with_name("episode_length_config.json")

#: The two modes a type can be in. `legacy` is exactly the behaviour before
#: this module existed; `content_driven` plans first and budgets from the plan.
MODES = ("legacy", "content_driven")

#: The episode kinds this change covers - the `origin` a background write
#: stamps on the cache row, and the surface a tap arrives from.
COVERED_KINDS = ("myfam", "dailyfam", "trending", "startup", "push", "roundup")

#: A followed playlist topic's daily top five (PROBLEMS.md §877): a DailyFAM
#: episode whose words ask for it (`mixes.is_roundup`). Never an origin - the
#: cache row still says "dailyfam" - only how the episode is planned.
ROUNDUP = "roundup"


def kind_for(kind: str, query: str = "") -> str:
    """The length kind of an episode of `kind` asking `query`: "roundup" for
    a DailyFAM top five, else `kind` unchanged. Never raises."""
    try:
        if str(kind or "") == "dailyfam" and query:
            import mixes

            if mixes.is_roundup(query):
                return ROUNDUP
    except Exception:  # noqa: BLE001
        log.warning("could not tell whether %r is a top five", query, exc_info=True)
    return kind


def roundup_stories(cfg: Optional[dict] = None) -> int:
    """How many stories a top five tells at most (the config's `roundup`)."""
    cfg = cfg or config()
    return int((cfg.get("roundup") or {}).get("stories") or 5)

SIZES = ("short", "standard", "complex")
NOVELTY = ("new", "update", "background", "already_covered")
ASSESSMENTS = ("thin", "normal", "rich")

#: What a decision can end as.
STATUS_OK = "ok"
STATUS_THIN = "thin"                      # widen retrieval, then plan again
STATUS_INSUFFICIENT = "insufficient_material"
STATUS_LEGACY = "legacy_fallback"         # the planner failed: legacy length


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------
@lru_cache(maxsize=1)
def load_config(path: str = "") -> dict:
    """The length config, read once. A missing or broken file is a startup
    error worth seeing, so it raises rather than inventing defaults."""
    return json.loads(Path(path or CONFIG_PATH).read_text())


def config() -> dict:
    return load_config()


def mode_for(kind: str, context: str = "") -> str:
    """`content_driven` or `legacy` for an episode of this kind.

    Legacy for: a follow-up (`context` set - Go Deeper), any kind not listed
    as covered, and everything when `LENGTH_MODE=legacy` (the instant
    rollback, `config.settings.length_mode`). Never raises."""
    try:
        if context:
            return "legacy"
        from config import settings

        forced = str(getattr(settings, "length_mode", "") or "").strip().lower()
        if forced == "legacy":
            return "legacy"
        kind = str(kind or "").strip().lower()
        if kind not in COVERED_KINDS:
            return "legacy"
        mode = config().get("length_mode_by_type", {}).get(kind, "legacy")
        return mode if mode in MODES else "legacy"
    except Exception:  # noqa: BLE001 - a broken switch is the old behaviour
        log.warning("length mode for %r could not be read; legacy", kind,
                    exc_info=True)
        return "legacy"


# --------------------------------------------------------------------------
# Counting words - one way, everywhere
# --------------------------------------------------------------------------
#: The writer's unspoken lines: TITLE, SUMMARY, CATEGORY, NEXT, THREADS and
#: the pronunciation lines (`<<SAY: Name = respelling>>`), complete or cut off.
_MARKER = re.compile(r"<<[^<>]*>>|<<[^<>]*$", re.S)
_STAGE = re.compile(r"\[[^\]]*\]")
#: Text `speakable` could change the count of: a digit, a symbol it reads,
#: capitals it spells, or a dotted abbreviation. Plain prose skips it.
_NEEDS_SAYING = re.compile(r"[\d$€£¥%&°=]|[A-Z]{2}|\b[A-Za-z]\.[A-Za-z]\.")


def count_words(text: str) -> int:
    """Words as spoken, counted the one way FAM counts them.

    The writer's markers are stripped first; then the text is written as the
    voice is handed it (`spoken_text.speakable`) and whitespace splits words.
    Until §925 the split ran on the script as written, on the belief that
    numbers are already words in a FAM script; they are not - "48,712.35" was
    one word and is eight when said, so budgets, the valve and the time fit
    undercounted markets and sports scripts. Used for budgets, for validation
    and for WPM calibration (`tools/length_calibrate.py`) - and by
    `script_generator.count_words`, so the pacing and the budget agree too.
    `spoken_text` is pure and imports nothing from the app."""
    if not text:
        return 0
    if "<<" in text:
        text = _MARKER.sub(" ", text)
    if "[" in text:
        text = _STAGE.sub(" ", text)
    if _NEEDS_SAYING.search(text):
        text = _said(text)
    return len(text.split())


# --------------------------------------------------------------------------
# Limits
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Limits:
    """One type's guardrails, in seconds and in words at `voice_wpm`."""

    kind: str
    wpm: float
    floor_sec: float
    target_sec: float
    ceiling_sec: float

    def words(self, seconds: float) -> int:
        return int(round(seconds * self.wpm / 60.0))

    @property
    def floor_words(self) -> int:
        return self.words(self.floor_sec)

    @property
    def target_words(self) -> int:
        return self.words(self.target_sec)

    @property
    def ceiling_words(self) -> int:
        return self.words(self.ceiling_sec)


def limits_for(kind: str, cfg: Optional[dict] = None) -> Limits:
    cfg = cfg or config()
    values = dict(cfg.get("defaults", {}))
    values.update(cfg.get("per_type_overrides", {}).get(str(kind or ""), {}))
    return Limits(kind=str(kind or ""), wpm=float(cfg["voice_wpm"]),
                  floor_sec=float(values["floor_sec"]),
                  target_sec=float(values["target_sec"]),
                  ceiling_sec=float(values["ceiling_sec"]))


#: Kept for the margin a kept script's clock allows its words (below); no
#: longer a way past the ceiling. Until §882 the writer's valve and the
#: voice's stop sat at ceiling x 1.1 x this - 446 words and 178 s - and
#: episodes ran to 2:58 (PROBLEMS.md §881).
VALVE_FACTOR = 1.2


def valve_words(kind: str, cfg: Optional[dict] = None) -> int:
    """Where the writer's safety valve stops reading a content-driven script:
    the script's word cap (`Structure.script_cap_words`), never past it."""
    cfg = cfg or config()
    if not structured_output(kind, cfg):
        # A plain-text kind (the top five, §877) keeps its margin past its
        # ceiling, as before §882, and never past a structured script's cap.
        limits = limits_for(kind, cfg)
        return min(int(limits.ceiling_words
                       * float(cfg["thresholds"]["repair_above_ceiling"]) * VALVE_FACTOR),
                   limits_for("", cfg).ceiling_words)
    return structure(kind, cfg).script_cap_words


def valve_seconds(kind: str, cfg: Optional[dict] = None) -> int:
    """The pipeline's hard stop for a content-driven episode
    (`EpisodePlan.target_seconds`): the hard cap itself (2:15). Nothing is
    spoken past it - an episode over the cap is a bug (PROBLEMS.md §882)."""
    cfg = cfg or config()
    if not structured_output(kind, cfg):
        # A plain-text kind keeps its margin (§877), never past the hard cap.
        limits = limits_for(kind, cfg)
        return min(int(round(limits.ceiling_sec
                             * float(cfg["thresholds"]["repair_above_ceiling"])
                             * VALVE_FACTOR)),
                   int(round(limits_for("", cfg).ceiling_sec)))
    return int(round(limits_for(kind, cfg).ceiling_sec))


def replay_seconds(words: int, cfg: Optional[dict] = None) -> int:
    """The clock a kept browse script is voiced against: what its words take
    at the measured WPM with the old margin, and never past the hard cap - a
    script kept from before §882 is stopped at 2:15 like a new one."""
    cfg = cfg or config()
    wanted = int(round(estimated_seconds(words, cfg) * VALVE_FACTOR
                       * float(cfg["thresholds"]["repair_above_ceiling"]))) + 2
    return min(wanted, int(round(float(cfg["defaults"]["ceiling_sec"]))))


# --------------------------------------------------------------------------
# Structure: lede / nut graf / body / close (PROBLEMS.md §882)
# --------------------------------------------------------------------------
#: The sections of a structured script, in the order they are written and
#: spoken. `angle` and `body_points` are planning fields: never spoken.
SECTIONS = ("lede", "nut_graf", "body", "close")
PLANNING_FIELDS = ("angle", "body_points")


@dataclass(frozen=True)
class Section:
    """One framed section's limits: sentences (min, max) and its words."""

    name: str
    min_sentences: int
    max_sentences: int
    max_words: int


@dataclass(frozen=True)
class Structure:
    """Every number a structured script is written and checked against,
    derived from the config in one place so the prompt and the checks can
    never disagree. Budgets are in words: the model cannot perceive time."""

    kind: str
    wpm: float
    target_seconds: float
    hard_cap_seconds: float
    safety_margin_seconds: float
    non_script_audio_seconds: float
    max_sentence_words: int
    lede: Section
    nut_graf: Section
    close: Section
    paragraph_sentences: tuple
    typical_frame_share: float
    tolerance: float

    def words(self, seconds: float) -> int:
        return int(round(max(0.0, seconds) * self.wpm / 60.0))

    @property
    def target_words(self) -> int:
        """The normal length - never a minimum."""
        return self.words(self.target_seconds)

    @property
    def script_cap_words(self) -> int:
        """The most words a script may hold: the hard cap, less the safety
        margin and the audio that is not words. No tolerance."""
        return self.words(self.hard_cap_seconds - self.safety_margin_seconds
                          - self.non_script_audio_seconds)

    @property
    def frame_max_words(self) -> int:
        return self.lede.max_words + self.nut_graf.max_words + self.close.max_words

    @property
    def typical_frame_words(self) -> int:
        return int(round(self.frame_max_words * self.typical_frame_share))

    @property
    def body_target_words(self) -> int:
        """What the body aims at: the target less a typical frame."""
        return max(0, self.target_words - self.typical_frame_words)

    @property
    def body_max_words(self) -> int:
        """The body's ceiling as the prompt states it: the cap less a typical
        frame. The reader enforces the real one, from the frame as written
        (`body_room`)."""
        return max(0, self.script_cap_words - self.typical_frame_words)

    def body_room(self, frame_words: int) -> int:
        """The body's real ceiling once the lede and nut graf are written:
        the cap less them and the close's own maximum, held back for it."""
        return max(0, self.script_cap_words - int(frame_words) - self.close.max_words)

    def section(self, name: str) -> Optional[Section]:
        return {"lede": self.lede, "nut_graf": self.nut_graf,
                "close": self.close}.get(name)

    def section_word_limit(self, name: str) -> int:
        """A section's word limit with the tolerance that saves needless
        revisions (sentence counts and the total cap have none)."""
        part = self.section(name)
        return int(part.max_words * (1 + self.tolerance)) if part else 0

    def as_dict(self) -> dict:
        return {"target_words": self.target_words,
                "script_cap_words": self.script_cap_words,
                "body_target_words": self.body_target_words,
                "body_max_words": self.body_max_words,
                "max_sentence_words": self.max_sentence_words}


def _section(name: str, values: dict) -> Section:
    low, high = (list(values.get("sentences") or (1, 2)) + [2])[:2]
    return Section(name, int(low), int(high), int(values.get("max_words", 0)))


def structure(kind: str = "", cfg: Optional[dict] = None) -> Structure:
    """The structure's numbers for `kind`, from the config. Never raises on
    a config that lacks the section: the shipped defaults stand in."""
    cfg = cfg or config()
    s = dict(_STRUCTURE_DEFAULTS)
    s.update(cfg.get("structure") or {})
    import ear_rules

    if ear_rules.on():
        # More, shorter sentences in the same words (§980).
        s.update(cfg.get("structure_for_ear") or {})
    import beat_rules

    if beat_rules.on() and beat_rules.applies_to(kind):
        s["body"] = {**(s.get("body") or {}),
                     "paragraph_sentences": [1, beat_rules.BEAT_SENTENCES]}
    limits = limits_for(kind, cfg)
    body = s.get("body") or {}
    low, high = (list(body.get("paragraph_sentences") or (1, 3)) + [3])[:2]
    return Structure(
        kind=str(kind or ""), wpm=limits.wpm, target_seconds=limits.target_sec,
        hard_cap_seconds=limits.ceiling_sec,
        safety_margin_seconds=float(s["safety_margin_seconds"]),
        non_script_audio_seconds=float(s["non_script_audio_seconds"]),
        max_sentence_words=int(s["max_sentence_words"]),
        lede=_section("lede", s["lede"]), nut_graf=_section("nut_graf", s["nut_graf"]),
        close=_section("close", s["close"]),
        paragraph_sentences=(int(low), int(high)),
        typical_frame_share=float(s["typical_frame_share"]),
        tolerance=float(s["section_word_tolerance"]))


_STRUCTURE_DEFAULTS = {
    "safety_margin_seconds": 10, "non_script_audio_seconds": 8,
    "max_sentence_words": 25,
    "lede": {"sentences": [1, 2], "max_words": 40},
    "nut_graf": {"sentences": [2, 3], "max_words": 60},
    "close": {"sentences": [1, 2], "max_words": 35},
    "body": {"paragraph_sentences": [1, 3]},
    "typical_frame_share": 0.667, "section_word_tolerance": 0.1,
}


def structured_output(kind: str, cfg: Optional[dict] = None) -> bool:
    """Whether `kind`'s writer answers in JSON (a myFAM or DailyFAM episode,
    tap or ahead) - off for every kind when `STRUCTURED_SCRIPTS=0`, and never
    for searchFAM or Go Deeper, which stay plain text. Never raises."""
    try:
        from config import settings

        if not getattr(settings, "structured_scripts", True):
            return False
        cfg = cfg or config()
        table = (cfg.get("structure") or {}).get("structured_output_by_type") or {}
        return bool(table.get(str(kind or "").strip().lower(), False))
    except Exception:  # noqa: BLE001 - a broken switch is plain text
        log.warning("structured output for %r could not be read; plain text",
                    kind, exc_info=True)
        return False


def apply_mode(plan, kind: str):
    """`plan` made content-driven when `kind` is covered and switched on, or
    `plan` itself - byte for byte - otherwise. The one place a caller turns
    the mode on. Never in the cache key: the minutes are untouched, so a
    tile, an edition and a tap still compute the same key. Never raises."""
    try:
        kind = kind_for(kind, getattr(plan, "query", "") or "")
        if mode_for(kind, getattr(plan, "context", "") or "") != "content_driven":
            return plan
        limits = limits_for(kind)
        return dataclasses.replace(
            plan, length_mode="content_driven", length_kind=kind,
            target_seconds=valve_seconds(kind),
            # What the pacing reads until the plan exists; never shown to
            # the writer (the target is a calibration point).
            word_budget=limits.target_words,
            # JSON from the writer, sections held in code (§882).
            structured=structured_output(kind))
    except Exception:  # noqa: BLE001
        log.warning("could not apply the length mode; legacy", exc_info=True)
        return plan


def voice_speed(voice: str, cfg: Optional[dict] = None,
                proposed: bool = False) -> float:
    """How much faster (>1) or slower (<1) bank voice `voice` ("remote:x" or
    "x") is played (§925, P2.5): `voice_speed` in the config, 1.0 for any
    voice not listed and while the map is empty. `proposed=True` reads the
    numbers waiting for the owner's ear instead."""
    cfg = cfg or config()
    table = cfg.get("voice_speed_proposed" if proposed else "voice_speed") or {}
    try:
        speed = float(table.get(_voice_slug(voice), 1.0))
    except (TypeError, ValueError):
        return 1.0
    return speed if speed > 0 else 1.0


def _voice_slug(voice: str) -> str:
    slug = str(voice or "").strip()
    return (slug.split(":", 1)[1] if ":" in slug else slug).lower()


def voice_rate(voice: str, cfg: Optional[dict] = None) -> float:
    """Words a minute bank voice `voice` says as it is played (§929): its
    measured rate (`voice_wpm_by_voice`, empty until P2.6 measures each
    voice) else `voice_wpm`, times its `voice_speed`. Never raises."""
    try:
        cfg = cfg or config()
        table = cfg.get("voice_wpm_by_voice") or {}
        wpm = float(table.get(_voice_slug(voice)) or cfg["voice_wpm"] or 150.0)
        return wpm * voice_speed(voice, cfg)
    except Exception:  # noqa: BLE001
        return 150.0


def voice_rate_known(voice: str, cfg: Optional[dict] = None) -> bool:
    """Whether `voice_wpm_by_voice` holds a measured rate for `voice`."""
    try:
        cfg = cfg or config()
        return bool((cfg.get("voice_wpm_by_voice") or {}).get(_voice_slug(voice)))
    except Exception:  # noqa: BLE001
        return False


def keep_close(sizes: list, room: int, close_sentences: int = 2) -> list:
    """Which of a script's sentences (`sizes`, their words) are said in
    `room` words, the close kept (§929, rule:close-is-kept): all of them if
    they fit; otherwise the last one or two - as many as fit - and before
    them the body from the top while it fits. A close that cannot fit at all
    is dropped, and the last body sentence said ends it. The writer's order,
    as indices. Pure."""
    sizes = [max(0, int(n)) for n in sizes]
    room = max(0, int(room))
    if sum(sizes) <= room:
        return list(range(len(sizes)))
    close_n = 0
    for n in range(min(max(1, close_sentences), len(sizes)), 0, -1):
        if sum(sizes[-n:]) <= room:
            close_n = n
            break
    head = len(sizes) - close_n
    left = room - sum(sizes[head:])
    kept = []
    for i in range(head):
        if sizes[i] > left:
            break
        kept.append(i)
        left -= sizes[i]
    return kept + list(range(head, len(sizes)))


def estimated_seconds(words: int, cfg: Optional[dict] = None) -> int:
    """What `words` take to say at the measured WPM."""
    cfg = cfg or config()
    wpm = float(cfg["voice_wpm"]) or 150.0
    return int(round(max(0, int(words or 0)) * 60.0 / wpm))


# --------------------------------------------------------------------------
# The plan
# --------------------------------------------------------------------------
class PlanInvalid(ValueError):
    """The planner's answer does not satisfy the schema's rules."""


@dataclass
class Beat:
    id: str
    summary: str
    why_it_matters: str
    priority: int
    novelty: str
    size: str
    source_ids: tuple = ()

    def as_dict(self) -> dict:
        return {"id": self.id, "summary": self.summary,
                "why_it_matters": self.why_it_matters, "priority": self.priority,
                "novelty": self.novelty, "size": self.size,
                "source_ids": list(self.source_ids)}


@dataclass
class LengthPlan:
    """The editorial decision for one content-driven episode, and its budget.

    Carried on `EpisodePlan.length_plan`, never in the cache key: it is how an
    episode was prepared, like `editor_outline`."""

    kind: str
    status: str
    beats: dict = field(default_factory=dict)          # id -> Beat
    selected: list = field(default_factory=list)        # ids, in telling order
    held: list = field(default_factory=list)            # ids held back
    angle: str = ""
    assessment: str = ""
    thin_reason: str = ""
    budget_words: int = 0
    raw_budget_words: int = 0
    floor_words: int = 0
    target_words: int = 0
    ceiling_words: int = 0
    widened_retrieval: bool = False
    llm_calls: int = 0
    candidates: int = 0
    #: Beats held back by the ceiling rule (A), as opposed to by the planner.
    held_for_ceiling: list = field(default_factory=list)
    #: The material after the widened retrieval pass (B), when it ran: the
    #: writer reads what the planner read. "" otherwise.
    evidence: str = ""

    @property
    def selected_beats(self) -> list:
        return [self.beats[i] for i in self.selected if i in self.beats]

    @property
    def held_beats(self) -> list:
        return [self.beats[i] for i in self.held if i in self.beats]

    @property
    def estimated_sec(self) -> int:
        return estimated_seconds(self.budget_words)

    def held_record(self) -> list:
        """What is stored on the episode for held beats (summary,
        why_it_matters, source_ids). Not wired into Go Deeper (2026-12-09)."""
        return [{"summary": b.summary, "why_it_matters": b.why_it_matters,
                 "source_ids": list(b.source_ids)} for b in self.held_beats]

    def log_fields(self) -> dict:
        return {"length_mode": "content_driven", "episode_type": self.kind,
                "status": self.status, "assessment": self.assessment,
                "candidates": self.candidates, "selected": len(self.selected),
                "held": len(self.held), "widened_retrieval": self.widened_retrieval,
                "budget_words": self.budget_words,
                "raw_budget_words": self.raw_budget_words,
                "estimated_sec": self.estimated_sec,
                "planner_calls": self.llm_calls,
                "thin_reason": self.thin_reason}


def parse_plan(data: dict) -> tuple:
    """`(beats, selected, held, angle, assessment, thin_reason)` from the
    planner's JSON, with its rules checked in code. Raises `PlanInvalid`.

    Repairs what is unambiguous - the lead moved to the front, unknown ids and
    duplicates dropped, an `already_covered` beat moved from selected to held -
    and refuses what is not: no beats, no lead, two leads, a selected list
    with nothing in it."""
    if not isinstance(data, dict):
        raise PlanInvalid("not an object")
    raw = data.get("beats")
    if not isinstance(raw, list) or not raw:
        raise PlanInvalid("no candidate beats")
    beats: dict = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        bid = str(item.get("id") or "").strip()
        summary = str(item.get("summary") or "").strip()
        why = str(item.get("why_it_matters") or "").strip()
        if not bid or bid in beats or not summary or not why:
            # No why-it-matters line: not a beat (the planner prompt's rule).
            continue
        try:
            priority = int(item.get("priority"))
        except (TypeError, ValueError):
            continue
        if priority not in (1, 2, 3):
            continue
        size = str(item.get("size") or "standard").strip().lower()
        novelty = str(item.get("novelty") or "new").strip().lower()
        beats[bid] = Beat(
            id=bid, summary=summary[:300], why_it_matters=why[:300],
            priority=priority,
            novelty=novelty if novelty in NOVELTY else "new",
            size=size if size in SIZES else "standard",
            source_ids=tuple(str(s) for s in (item.get("source_ids") or ())
                             if str(s).strip())[:12])
    if not beats:
        raise PlanInvalid("no usable beats")
    leads = [b for b in beats.values() if b.priority == 1]
    if len(leads) != 1:
        raise PlanInvalid(f"{len(leads)} lead beats, need exactly one")
    lead = leads[0]
    if lead.novelty == "already_covered":
        raise PlanInvalid("the lead was already covered")

    def ids(name: str) -> list:
        seen, out = set(), []
        for x in data.get(name) or ():
            x = str(x).strip()
            if x in beats and x not in seen:
                seen.add(x)
                out.append(x)
        return out

    selected = ids("selected")
    held = [x for x in ids("held") if x not in selected]
    # Never select what the listener already heard.
    for bid in [x for x in selected if beats[x].novelty == "already_covered"]:
        selected.remove(bid)
        held.append(bid)
    if lead.id in held:
        held.remove(lead.id)
    if lead.id in selected:
        selected.remove(lead.id)
    selected.insert(0, lead.id)
    # Every real beat is either selected or held.
    for bid in beats:
        if bid not in selected and bid not in held:
            held.append(bid)
    assessment = str(data.get("assessment") or "").strip().lower()
    return (beats, selected, held, str(data.get("angle") or "").strip()[:300],
            assessment if assessment in ASSESSMENTS else "",
            str(data.get("thin_reason") or "").strip()[:300])


def beat_words(beat: Beat, cfg: Optional[dict] = None, kind: str = "") -> int:
    cfg = cfg or config()
    if kind == ROUNDUP:
        # A top five tells every story briefly and the same: its size is
        # how much room it would want in a briefing of its own.
        return int((cfg.get("roundup") or {}).get("story_words") or 35)
    costs = cfg["beat_word_costs"]
    return int(costs.get(beat.size, costs["standard"]))


def raw_budget(beats: dict, selected: list, cfg: Optional[dict] = None,
               kind: str = "") -> int:
    cfg = cfg or config()
    return (int(cfg["hook_words"]) + int(cfg["close_words"])
            + sum(beat_words(beats[b], cfg, kind) for b in selected if b in beats))


def _lowest_priority(beats: dict, selected: list) -> Optional[str]:
    """The beat to hold back next: priority 3 before 2, ties to the one later
    in the telling order; never the lead (always first, priority 1)."""
    best, best_key = None, None
    for index, bid in enumerate(selected):
        beat = beats[bid]
        if beat.priority == 1:
            continue
        key = (beat.priority, index)
        if best_key is None or key > best_key:
            best, best_key = bid, key
    return best


def decide(kind: str, beats: dict, selected: list, held: list, *,
           angle: str = "", assessment: str = "", thin_reason: str = "",
           widened: bool = False, llm_calls: int = 0,
           cfg: Optional[dict] = None) -> LengthPlan:
    """Phase 3, in order: (A) over the ceiling, hold beats back; (B) thin and
    not yet widened, say so (the caller widens retrieval once and plans
    again); (C) thin after widening, `insufficient_material` with the budget
    the material supports, unclamped - never padded; (D) otherwise clamp to
    [floor, ceiling]."""
    cfg = cfg or config()
    limits = limits_for(kind, cfg)
    selected = [b for b in selected if b in beats]
    held = [b for b in held if b in beats and b not in selected]
    held_for_ceiling: list = []
    if kind == ROUNDUP:
        # A top five: the first five in the editor's order, the rest held
        # by priority like any beat over the ceiling. Fewer is fewer.
        while len(selected) > roundup_stories(cfg):
            drop = _lowest_priority(beats, selected)
            if drop is None:
                break
            selected.remove(drop)
            held.insert(0, drop)
            held_for_ceiling.append(drop)
    budget = raw_budget(beats, selected, cfg, kind)
    # A. Over the ceiling: whole beats held back, lowest priority first.
    while budget > limits.ceiling_words:
        drop = _lowest_priority(beats, selected)
        if drop is None:
            break                       # the lead alone: clamped below
        selected.remove(drop)
        held.insert(0, drop)
        held_for_ceiling.append(drop)
        budget = raw_budget(beats, selected, cfg, kind)
    # A'. A structured kind (§930, P4.7): the beats it is handed must fit
    # the structure's body, not the old ceiling - the lead and two or three
    # more, not six for a body meant for three. The top five is its own.
    shaped = kind != ROUNDUP and structured_output(kind, cfg)
    if shaped:
        room = structure(kind, cfg).body_max_words
        while sum(beat_words(beats[b], cfg, kind) for b in selected) > room:
            drop = _lowest_priority(beats, selected)
            if drop is None:
                break                   # the lead alone
            selected.remove(drop)
            held.insert(0, drop)
            held_for_ceiling.append(drop)
        budget = raw_budget(beats, selected, cfg, kind)
    raw = budget
    thin_at = limits.floor_words * float(cfg["thresholds"]["thin_trigger"])
    plan = LengthPlan(
        kind=kind, status=STATUS_OK, beats=beats, selected=selected, held=held,
        angle=angle, assessment=assessment, thin_reason=thin_reason,
        raw_budget_words=raw, floor_words=limits.floor_words,
        target_words=limits.target_words, ceiling_words=limits.ceiling_words,
        widened_retrieval=widened, llm_calls=llm_calls, candidates=len(beats),
        held_for_ceiling=held_for_ceiling)
    if budget < thin_at:
        if not widened:
            # B. The caller widens retrieval once and asks again.
            plan.status = STATUS_THIN
            plan.budget_words = budget
            return plan
        # C. Still thin: written as short as the material is. Never padded.
        plan.status = STATUS_INSUFFICIENT
        plan.budget_words = budget
        return plan
    # D. Clamped. Between the thin trigger and the floor is raised to the
    # floor: within the writer's tolerance, not padding.
    plan.budget_words = max(limits.floor_words, min(limits.ceiling_words, budget))
    if shaped:
        # One number (§930): the structure's target, which the prompt, the
        # pacing and the short-script notice all read.
        plan.budget_words = structure(kind, cfg).target_words
    return plan


# --------------------------------------------------------------------------
# Validation (Phase 5)
# --------------------------------------------------------------------------
@lru_cache(maxsize=4)
def _padding_pattern(phrases: tuple) -> "re.Pattern":
    return re.compile(r"\b(?:" + "|".join(phrases) + r")\b", re.I)


def padding_hits(text: str, cfg: Optional[dict] = None) -> list:
    cfg = cfg or config()
    phrases = tuple(cfg.get("padding_phrases") or ())
    if not phrases or not text:
        return []
    return [m.group(0) for m in _padding_pattern(phrases).finditer(text)]


_NUMBER_WORDS = (
    "zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    "thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    "thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|"
    "billion|trillion|percent")
_NUMBER_RUN = re.compile(
    r"(?:\d[\d,.]*|\b(?:" + _NUMBER_WORDS + r")\b)"
    r"(?:[\s-]+(?:and[\s-]+)?(?:\d[\d,.]*|\b(?:" + _NUMBER_WORDS + r")\b))*",
    re.I)


def numbers_in(sentence: str) -> int:
    """Distinct figures in a sentence: "six hundred twelve yards" is one."""
    return len(_NUMBER_RUN.findall(sentence or ""))


@dataclass
class Check:
    name: str
    detail: str
    repair: bool          # whether it asks for the one repair


def validate(text: str, plan: LengthPlan, cfg: Optional[dict] = None) -> list:
    """The deterministic checks on a finished script (the spoken text).

    Plain text, because the script is streamed to the voice sentence by
    sentence (Phase 0): there are no beat segments, so a starved beat cannot
    be measured and no beat is dropped in code - the spec's streaming
    exception."""
    cfg = cfg or config()
    t = cfg["thresholds"]
    words = count_words(text)
    found: list = []
    if words > plan.ceiling_words * float(t["repair_above_ceiling"]):
        lowest = _lowest_priority(plan.beats, plan.selected)
        found.append(Check(
            "over_ceiling", f"{words} words > {plan.ceiling_words} x "
            f"{t['repair_above_ceiling']}; lowest {lowest or '-'}", True))
    if (words < plan.floor_words * float(t["repair_below_floor"])
            and plan.budget_words >= plan.floor_words):
        found.append(Check(
            "under_floor", f"{words} words < {plan.floor_words} x "
            f"{t['repair_below_floor']}", True))
    hits = padding_hits(text, cfg)
    if hits:
        found.append(Check("padding", "; ".join(sorted(set(h.lower() for h in hits))),
                           True))
    most = int(t["max_numbers_per_sentence"])
    from script_generator import split_sentences

    crowded = [s for s in split_sentences(text) if numbers_in(s) > most]
    if crowded:
        found.append(Check("numbers_per_sentence",
                           f"{len(crowded)} sentence(s) with more than {most}", False))
    return found


def repair_instruction(checks: list, plan: LengthPlan) -> str:
    """One combined repair request for every failed check (at most one per
    episode). "" when nothing asks for one."""
    asks = [c for c in checks if c.repair]
    if not asks:
        return ""
    lines = []
    for check in asks:
        if check.name == "over_ceiling":
            lowest = _lowest_priority(plan.beats, plan.selected)
            beat = plan.beats.get(lowest) if lowest else None
            if beat is not None:
                lines.append(
                    f"Remove the part about \"{beat.summary}\" entirely and "
                    "smooth the transition. Do not compress the remaining parts.")
            else:
                lines.append("It runs long. Cut the least important sentences "
                             "whole. Do not compress what remains.")
        elif check.name == "under_floor":
            names = "; ".join(f"\"{b.summary}\"" for b in plan.selected_beats)
            lines.append(
                f"These parts are underdeveloped: {names}. Give each its "
                "concrete detail and why it matters. Add nothing that is not "
                "in the material.")
        elif check.name == "padding":
            lines.append(f"Remove these phrases without replacement: {check.detail}.")
    return "\n".join(f"- {line}" for line in lines)


def apply_repair_outcome(plan: LengthPlan, checks: list) -> LengthPlan:
    """The plan as the repair left it: a beat removed for the ceiling moves
    to `held`. A copy; never raises."""
    try:
        if not any(c.name == "over_ceiling" for c in checks):
            return plan
        lowest = _lowest_priority(plan.beats, plan.selected)
        if lowest is None:
            return plan
        return dataclasses.replace(
            plan, selected=[b for b in plan.selected if b != lowest],
            held=[lowest] + [b for b in plan.held if b != lowest])
    except Exception:  # noqa: BLE001
        return plan


def env_note() -> str:
    """For /api/health: the switch in force."""
    return str(os.environ.get("LENGTH_MODE", "") or "per type")
