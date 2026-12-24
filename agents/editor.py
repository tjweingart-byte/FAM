"""Shakespeare, the editor in chief - the outline (Phase 3, piece 3, §437).

docs/agent_rules/shakespeare.md: once both packets are back, work alongside
the writer as a professional journalist would - choose what matters, outline
the story, and see that it opens, flows and closes well. Decided items 28,
29, 30 and 37: his model is a setting (`EDITOR_MODEL`, Sonnet 5.5 until the
owner decides on the comparison); the journalism playbook is part of his
instructions (the rule-book lock adds it); `examples/` are in his cached
prompt; he is judged automatically, never by hand-scoring.

**Ahead of the tap only, for now** (the owner, 2026-11-03): editions and the
write-ahead, where nobody waits. On searchFAM he will run in tandem with the
writer, never a step after it; how is designed once the first chunk's wait is
measured (P4).

**Extractive by construction.** The packets are numbered sentence by
sentence (`number_packets`) - `P3.2` is the plugin packet's third source,
second sentence; `A1.1` the archive's - and his answer may only name those
numbers and a beat's short purpose. Code checks every number exists, drops
any that do not, drops a beat left with nothing behind it ([depth-not-words]),
drops a "now" beat resting only on the archive (history is never how things
stand now), and builds the writer's block from the sources' own sentences
(`writer_block`). His own wording never reaches the writer as evidence
(every-agent.md, never 2): only a beat's purpose, which says what the beat is
for, never a fact.

**Never costs an episode.** Off, late, refused, malformed or empty, the writer
reads the packets exactly as it does today.
"""
from __future__ import annotations

import collections
import logging
import pathlib
import re
import threading
from dataclasses import dataclass, field
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from agents.handoffs import Beat, Outline, SentenceRef

log = logging.getLogger("fam.agents")

ROOT = pathlib.Path(__file__).resolve().parent.parent

SINCE_BOOT: "collections.Counter[str]" = collections.Counter()
_LOCK = threading.Lock()


def _count(kind: str, n: int = 1) -> None:
    with _LOCK:
        SINCE_BOOT[kind] += n


#: At most this many sentences are numbered from one source, and this many
#: sources in all - his call's size is bounded by the packet, not by luck.
SENTENCES_PER_SOURCE = 12
MAX_SOURCES = 16
#: A beat's purpose may say what the beat is for, in a few words, never a fact.
MAX_BEATS = 8


# ------------------------------------------------------------------ the numbered packets
@dataclass
class NumberedSource:
    packet: str                 # "plugin" or "archive"
    number: int                 # 1-based within its packet
    title: str
    published: str
    sentences: list = field(default_factory=list)

    @property
    def prefix(self) -> str:
        return ("P" if self.packet == "plugin" else "A") + str(self.number)


#: Page furniture in a source, cleaned before he numbers it (§529). The
#: words kept are the publisher's: markup is taken off, never a word changed.
_LINK = re.compile(r"\[([^\]]*)\]\((?:https?://|/)[^)]*\)")
#: A link the source's excerpt cut in half: "that [it had opened an inquiry".
_HALF_URL = re.compile(r"\]\([^)]*$")
_HALF_OPEN = re.compile(r"\[(?=[^\]]*$)")
_URL = re.compile(r"(?:https?://|www\.)\S+")
_EMPHASIS = re.compile(r"\*\*|__|^\s*(?:#+|[-*•]|\d+\.)\s+", re.M)
#: Two sentences scraped together with no space: "agreed to.The efforts".
_GLUED = re.compile(r"(?<=[a-z0-9%][.!?])(?=[A-Z][a-z])")
#: The page around an article, as Consuela screens it (§466) less her table
#: rows - a standings table is evidence a sports episode lands on (§528) -
#: and in the page's own voice only ("subscribe to our"): "households chose
#: to subscribe to the ad tier" is a business story's evidence (the review).
_INVITATION = re.compile(
    r"click(?:ing)? here|preferred source|subscribe to our|"
    r"sign up for our|all rights reserved|follow us on|"
    r"add [\w .&'-]{1,30} to google|skip to (?:content|table|main)", re.I)
#: A numbered "sentence" this short is a fragment; this long, a page dumped
#: whole (a full league table, a transactions log). Long real sentences - a
#: central bank's directive, a long quote - run to 60-120 words, so they stay.
MIN_WORDS = 4
MAX_WORDS = 150
#: How long a piece of a dump is, for a reader who must see all of it.
PIECE_WORDS = 40


def _clean(text: str) -> str:
    text = _LINK.sub(r"\1", text or "")
    text = _HALF_URL.sub("", text)        # its address first, so its "[" has no "]"
    text = _HALF_OPEN.sub("", text)
    text = _URL.sub(" ", text)
    text = _EMPHASIS.sub(" ", text)
    text = _GLUED.sub(" ", text)
    return " ".join(text.split())


def _split(text: str, dropped: Optional[collections.Counter] = None,
           whole: bool = False) -> list:
    """A source's text as he numbers it (§529): Consuela's own sentences
    (`evidence_digest.split_sentences`, never cut at "Oct." or "p.m."), with
    markup taken off, and invitations to click, fragments, whole-page dumps
    and repeats left out - each counted in `dropped`. With `whole`, a fragment
    stays and a dump is cut into pieces: a checker shown less than the writer
    read calls what it was not shown invented (§986)."""
    from agents import dedupe
    from agents.housekeeper import _whole
    import evidence_digest

    out, seen = [], set()
    dropped = dropped if dropped is not None else collections.Counter()
    for line in (text or "").splitlines():
        line = _clean(line)
        if not line:
            continue
        for piece in _whole(evidence_digest.split_sentences(line)):
            words = len(re.findall(r"[\w.%$']+", piece))   # a table's cells count
            if _INVITATION.search(piece):
                dropped["clutter"] += 1
            elif whole and words > MAX_WORDS:
                cells = piece.split()
                out += [" ".join(cells[i:i + PIECE_WORDS])
                        for i in range(0, len(cells), PIECE_WORDS)]
            elif not whole and words < MIN_WORDS and not re.search(r"[.!?][\"'”’)]*$", piece):
                # "Two members dissented." is a sentence; "The newest thing" is not.
                dropped["fragment"] += 1
            elif words > MAX_WORDS:
                dropped["run_on"] += 1
            elif dedupe.normalise(piece) in seen:
                dropped["repeat"] += 1
            else:
                seen.add(dedupe.normalise(piece))
                out.append(piece)
    return out


def _live_sentences(live) -> list:
    """The live state's facts, as he numbers them (§529): its status and
    each fact the provider gave - never the guidance written around them for
    the writer ("Not knowing is not the same as nothing having happened..."),
    which he used to be handed as if it were a source. A lookup that found
    no facts gives him nothing to number."""
    import live_facts

    found = live
    if hasattr(live, "outcome"):                      # a LiveLookup
        if live.outcome != live_facts.FACTS or live.facts is None:
            return []
        found = live.facts
    lines = [" ".join(str(f).split()) for f in (getattr(found, "facts", None) or [])]
    lines = [line for line in lines if line]
    status = str(getattr(found, "status", "") or "")
    if lines and status:
        # With how old it is, as the writer's own block says it: a score
        # observed forty minutes ago is not how the game stands now.
        notes = []
        try:
            notes.append(f"observed {found.age_phrase()}")
        except Exception:  # noqa: BLE001
            pass
        if getattr(found, "market_closed", False):
            notes.append("the market is closed")
        delayed = float(getattr(found, "delayed_seconds", 0) or 0)
        if delayed >= 60:
            notes.append(f"the feed runs {int(delayed // 60)} minutes behind")
        lines.insert(0, f"Status: {status.replace('_', ' ')}"
                        + (", " + ", ".join(notes) if notes else "") + ".")
    return lines


def number_packets(plan, whole: bool = False) -> list:
    """The two packets as numbered sources: the evidence packet's sources
    (the archive's marked as such) and the live block, each sentence by its
    position. `whole` numbers everything the packets hold, for a checker;
    Shakespeare's is cut to `SENTENCES_PER_SOURCE`. Never raises."""
    import research

    per_source = None if whole else SENTENCES_PER_SOURCE

    try:
        evidence = str(getattr(plan, "evidence", "") or "")
        archive_label = "Source type: " + research.TIER_LABELS["archive"]
        out, counts = [], {"plugin": 0, "archive": 0}
        live = getattr(plan, "live", None)
        if live is not None:
            try:
                lines = _live_sentences(live)
            except Exception:  # noqa: BLE001
                lines = []
            if lines:
                counts["plugin"] += 1
                out.append(NumberedSource("plugin", counts["plugin"], "live state", "now",
                                          lines[:per_source]))
        for chunk in re.split(r"(?m)^(?=SOURCE \d+\s*$)", evidence):
            if not chunk.strip().startswith("SOURCE"):
                continue
            packet = "archive" if archive_label in chunk else "plugin"
            title = (re.search(r"^Title:\s*(.*)$", chunk, re.M) or [None, ""])[1]
            day = (re.search(r"^Published:\s*(.*)$", chunk, re.M) or [None, ""])[1]
            body = chunk.split("Key evidence:", 1)[1] if "Key evidence:" in chunk else ""
            dropped = collections.Counter()
            sentences = _split(body, dropped, whole)[:per_source]
            for kind, n in dropped.items():
                _count(f"packet_{kind}", n)
            if not sentences:
                continue
            counts[packet] += 1
            out.append(NumberedSource(packet, counts[packet], title.strip(), day.strip(),
                                      sentences))
            if len(out) >= MAX_SOURCES and not whole:
                break
        return out
    except Exception:  # noqa: BLE001
        log.warning("Shakespeare could not number the packets", exc_info=True)
        return []


def packets_text(sources: list) -> tuple:
    """`(plugin, archive)` as he reads them: each sentence behind its number."""
    parts = {"plugin": [], "archive": []}
    for source in sources:
        lines = [f"{source.prefix} - {source.title} (published {source.published})"]
        lines += [f"[{source.prefix}.{i}] {s}" for i, s in enumerate(source.sentences, 1)]
        parts[source.packet].append("\n".join(lines))
    return "\n\n".join(parts["plugin"]), "\n\n".join(parts["archive"])


# ------------------------------------------------------------------ his answer
_REF = r"^[PA]\d{1,2}\.\d{1,2}$"


class _Beat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: str
    sentences: list[str]


#: The shapes he may name (§524): every key of
#: `episode_intelligence.STRUCTURES`, `in_progress` included - he reads the
#: packets, so unlike the brief he can see that nothing has finished. ""
#: keeps the brief's. A closed list, so no fact can be written into it.
SHAPES = ("breaking", "business", "sports_recap", "sports_preview", "in_progress",
          "explainer", "historical", "trend", "profile", "comparison", "general")
Shape = Literal["", "breaking", "business", "sports_recap", "sports_preview",
                "in_progress", "explainer", "historical", "trend", "profile",
                "comparison", "general"]


class EditorAnswer(BaseModel):
    """What he may say: numbers, a beat's purpose, and a shape from a closed
    list. No field for a fact. Sizes are trimmed in code (`to_outline`), so a
    long answer is cut, never thrown away."""

    model_config = ConfigDict(extra="forbid")
    answers: str
    summary: list[str]
    opening: list[str]
    beats: list[_Beat]
    landing: list[str]
    thin: bool
    missing: list[str]
    #: The story's shape, when the packets show a better fit than the
    #: brief's (§524); "" keeps it.
    shape: Shape = ""


INSTRUCTIONS = """You are the editor of one audio episode. From the two packets below - what is happening now (`<evidence>`, numbered P), and what came before from FAM's archive (`<archive>`, numbered A) - choose what the writer needs and leave out what it does not, by sentence number only: write numbers like "P2.3", never the sentences themselves. Then outline the episode: what it answers (a few words), the beats in order, and the numbers that carry each beat. The archive is history - what was true on its date - never how things stand now. Where two sources disagree, the better grade wins, then the more recent; put only the winning sentence in the outline.

Plan it the way a good journalist tells a story: open on something concrete that says who, what and when and opens a question; let each beat follow from the last because, therefore or but; end on the most concrete thing you have, never a question, a tease or what might happen next. If the question asks for a result and no sentence reports one as finished, plan around what has not finished. Do not plan a part you have nothing for: a beat needs at least one number behind it. Plan no advice: on a medical, legal or money question, plan the facts. Fit the beats to the episode's length. A beat's purpose says what the beat does ("why the vote mattered"), never a fact. Anything the listener asked about that no sentence covers goes in `missing`, a few words each, for the writer only; set `thin` when the packets hold too little for the length.

The worked episodes in `<teaching>` show the house style the writer is held to: concrete openings, a story told because-therefore-but, a concrete last line. They are examples of writing, never evidence. Where `<teaching>` also holds worked plans, each shows a packet and the plan an editor made from it - what was kept, what was left out, the order and the landing; plan this episode as well as they are planned, from this episode's own packets."""


#: Ahead of the tap only, where his shape is used and the shapes are shown
#: (§524); on searchFAM neither is (the review).
SHAPE_INSTRUCTIONS = "\n\n" + """The brief chose a shape for this story before anything was searched (it is named, with the shapes it could be, at the top of `<evidence>`). Now that you have read the packets, keep it - leave `shape` empty - or name the one that fits what the packets actually hold: above all `in_progress` when the question wants a result and no sentence reports one as finished, `profile` for a person, `comparison` for one thing against another. Plan the beats to the shape you choose."""


def _examples() -> str:
    """`examples/` as he reads them, once per process: the same files the
    writer is shown, so the outline aims at the writing FAM wants."""
    global _EXAMPLES
    if _EXAMPLES is None:
        try:
            texts = []
            for path in sorted((ROOT / "examples").glob("*.txt")):
                texts.append(f"--- {path.stem} ---\n{path.read_text(encoding='utf-8').strip()}")
            _EXAMPLES = "\n\n".join(texts)
        except Exception:  # noqa: BLE001
            _EXAMPLES = ""
    return _EXAMPLES


_EXAMPLES: Optional[str] = None


def _teaching(plan) -> str:
    """His `<teaching>`: the house examples, then the worked plans (§521),
    with the ones closest to this episode's kind of story named."""
    from agents import worked_plans
    from config import settings

    facet = ""
    if getattr(settings, "example_matching", False):   # its only use is matching's line
        try:
            import script_generator

            facet = script_generator.episode_facet(plan)
        except Exception:  # noqa: BLE001
            facet = ""
    worked = worked_plans.teaching(facet)
    return _examples() + ("\n\n" + worked if worked else "")


# ------------------------------------------------------------------ checked in code
_NOW = re.compile(r"\b(now|today|current|currently|latest|this week|tonight|as it stands)\b",
                  re.I)


def _resolve(ref: str, index: dict) -> Optional[SentenceRef]:
    ref = (ref or "").strip().strip("[]")
    if not re.match(_REF, ref):
        return None
    prefix, sentence = ref.split(".")
    found = index.get(prefix)
    if found is None:
        return None
    source_i, source = found
    n = int(sentence)
    if not 1 <= n <= len(source.sentences):
        return None
    return SentenceRef(packet=source.packet, source=source_i, sentence=n - 1)


def to_outline(answer: EditorAnswer, sources: list) -> tuple:
    """`(Outline, report)`: every number checked, the bad ones dropped and
    counted; a beat with nothing behind it dropped; a "now" beat resting only
    on the archive dropped. Code, never a model."""
    index = {s.prefix: (i, s) for i, s in enumerate(sources)}
    report = collections.Counter()

    def refs(items):
        out = []
        for ref in items or []:
            resolved = _resolve(ref, index)
            if resolved is None:
                report["bad_number"] += 1
            elif resolved not in out:
                out.append(resolved)
        return tuple(out)

    beats = []
    for beat in answer.beats[:MAX_BEATS]:
        held = refs(beat.sentences[:8])
        if not held:
            report["empty_beat"] += 1
            continue
        if _NOW.search(beat.purpose) and all(r.packet == "archive" for r in held):
            report["now_on_archive"] += 1
            continue
        beats.append(Beat(purpose=" ".join(beat.purpose.split())[:120], refs=held))
    outline = Outline(summary=refs(answer.summary[:24]), beats=tuple(beats),
                      opening=refs(answer.opening[:3]), landing=refs(answer.landing[:3]),
                      thin=bool(answer.thin),
                      missing=tuple(" ".join(m.split())[:120] for m in answer.missing[:6]))
    return outline, dict(report)


def _text(ref: SentenceRef, sources: list) -> str:
    source = sources[ref.source]
    return f"{source.sentences[ref.sentence]} (published {source.published})" \
        if source.packet == "archive" else source.sentences[ref.sentence]


def shapes_text(plan) -> str:
    """The brief's shape and the shapes he may name, each with its parts."""
    try:
        import episode_intelligence as ei

        brief = getattr(plan, "brief", None)
        chosen = str(getattr(brief, "structure", "") or "general")
        lines = [f"The brief's shape: {chosen}. The shapes:"]
        for key in SHAPES:
            parts = ei.STRUCTURES.get(key, "")
            lines.append(f"- {key}: {parts}" if parts else f"- {key}: no imposed shape")
        return "\n".join(lines) + "\n"
    except Exception:  # noqa: BLE001
        return ""


def shape_change(answer: "EditorAnswer", plan) -> str:
    """The shape he chose, when it differs from the brief's, else ""."""
    brief = getattr(plan, "brief", None)
    shape = str(getattr(answer, "shape", "") or "")
    if brief is None or shape not in SHAPES:
        return ""
    return shape if shape != (getattr(brief, "structure", "") or "general") else ""


def plan_texts(outline: Outline, sources: list) -> dict:
    """The sentences he chose, as text, for `episode_quality.plan_following`:
    whether the writer opened, moved and landed where he planned. Held on the
    episode's notes in memory only - the quality store keeps the numbers."""
    def texts(refs) -> list:
        return [sources[r.source].sentences[r.sentence] for r in refs]

    return {"opening": texts(outline.opening),
            "beats": [texts(b.refs) for b in outline.beats],
            "landing": texts(outline.landing)}


def writer_block(outline: Outline, answers: str, sources: list) -> str:
    """The editor's plan as the writer reads it, every line of evidence the
    sources' own sentence. "" when there is nothing to plan from."""
    if not outline.beats:
        return ""
    lines = ["", "An editor has read the sources above and planned this episode. "
             "Follow the plan: it says what to open on, what each part does and in "
             "what order, and what to land on. The sentences under each part are "
             "the sources' own - tell them in your own words, as the story, never "
             "one after another. A part marked history is what was true on its "
             "date, never how things stand now.", "<plan>"]
    if answers.strip():
        lines.append(f"What it answers: {' '.join(answers.split())[:160]}")
    if outline.opening:
        lines.append("Open on:")
        lines += [f"- {_text(r, sources)}" for r in outline.opening]
    for i, beat in enumerate(outline.beats, 1):
        history = all(r.packet == "archive" for r in beat.refs)
        lines.append(f"Part {i}{' (history)' if history else ''}: {beat.purpose}")
        lines += [f"- {_text(r, sources)}" for r in beat.refs]
    if outline.landing:
        # The landing is where the writer leaves the plan most (§527: 35-40%
        # of episodes ended where he planned, against ~80% of the parts).
        # Worded as "your last sentence" it did not move (40% to 42%) and the
        # hook leaned worse, so the wording is back as it was (§528).
        lines.append("Land on:")
        lines += [f"- {_text(r, sources)}" for r in outline.landing]
    if outline.missing:
        lines.append("Not in the sources (for you only - never announce it; the "
                     "rules above say what may be said without them): "
                     + "; ".join(outline.missing))
    lines.append("</plan>")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ the call
async def outline(plan, notes=None, *, ahead: bool = True, client=None,
                  model_setting: str = "") -> str:
    """The writer's plan block for this episode, or "" - the writer then
    reads the packets as it does today. One call, bounded; never raises.

    `model_setting` lets the comparison (item 37) run him on Haiku or Sonnet
    through the same layer; empty is `EDITOR_MODEL` ahead of the tap."""
    try:
        from agents import models, netenyahu
        from config import settings

        sources = number_packets(plan)
        if not sources:
            _count("no_packets")
            return ""
        plugin, archive = packets_text(sources)
        material = [("request", str(getattr(plan, "query", "") or "")),
                    ("evidence", f"Episode length: about {getattr(plan, 'minutes', 0):g} "
                                 f"minutes, at most {getattr(plan, 'max_words', 0)} words.\n"
                                 + (shapes_text(plan) if ahead else "") + "\n"
                                 + (plugin or "(nothing)")),
                    ("archive", archive or "(nothing)"),
                    # Worked plans and the shapes only ahead of the tap: on
                    # searchFAM his plan must land inside the tandem's wait,
                    # and the shape he names there is not used (§524).
                    ("teaching", _teaching(plan) if ahead else _examples())]
        request = models.AgentRequest(
            agent="editor", task="outline", switch_setting="editor_agent",
            model_setting=model_setting or ("editor_model" if ahead else "editor_search_model"),
            rule_book="shakespeare.md", schema=EditorAnswer,
            instructions=INSTRUCTIONS + (SHAPE_INSTRUCTIONS if ahead else ""),
            material=tuple(material), carries_listener_words=True,
            timeout=float(settings.editor_ahead_timeout_seconds if ahead
                          else settings.editor_timeout_seconds),
            max_tokens=int(settings.editor_max_tokens),
            effort=str(settings.editor_effort or "high") if ahead else "low",
            surface="ahead" if ahead else "search")
        result = await models.ask(request, notes=notes, client=client)
        netenyahu.report("editor", result.status, result.reason)
        _count(f"call_{result.status}")
        if not result.ok:
            return ""
        built, report = to_outline(result.value, sources)
        for kind, n in report.items():
            _count(kind, n)
        block = writer_block(built, result.value.answers, sources)
        if notes is not None:
            notes.editor = {"beats": len(built.beats), "thin": built.thin,
                            "missing": list(built.missing), "dropped": report,
                            "model": getattr(result, "model", ""),
                            "plan": plan_texts(built, sources) if block else None,
                            # A shape he changed (§524); applied by the
                            # writer's side ahead of the tap.
                            "shape": (shape_change(result.value, plan)
                                      if block and ahead else "")}
        _count("planned" if block else "nothing_to_plan")
        return block
    except Exception:  # noqa: BLE001 - the editor never costs an episode
        log.warning("Shakespeare's outline failed; the writer reads the packets",
                    exc_info=True)
        _count("failed")
        return ""


def report() -> dict:
    from config import settings

    with _LOCK:
        # Whether decided item 37's two weeks are running (§454).
        return {"since_boot": dict(SINCE_BOOT),
                "trial": bool(getattr(settings, "editor_trial", False)),
                # Beside the writer on searchFAM (§456).
                "tandem": bool(getattr(settings, "editor_tandem", False)),
                # The worked plans in his teaching (§521): how many loaded,
                # 0 when off.
                "worked_plans": (len(_worked_plans_loaded())
                                 if getattr(settings, "editor_worked_plans", True) else 0)}


def _worked_plans_loaded() -> list:
    try:
        from agents import worked_plans

        return worked_plans.plans()
    except Exception:  # noqa: BLE001
        return []


def reset() -> None:
    with _LOCK:
        SINCE_BOOT.clear()
