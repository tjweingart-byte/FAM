"""Turn a search query into a podcast script of a requested length.

Two things matter here:

1. **Length control.** The requested minutes are converted into a word budget
   at the narrator's nominal rate. The budget is given to Claude as a hard
   constraint with a per-section breakdown, because "write a 6 minute podcast"
   alone produces wildly variable lengths.

2. **Streaming.** The script is streamed sentence by sentence so speech
   synthesis can start before the model has finished writing. This is what
   makes audio playable within a couple of seconds instead of after the whole
   episode is generated.
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import copy
import dataclasses
import logging
import re
import time
from dataclasses import dataclass
from typing import AsyncIterator, Optional

import content_filter
import credentials
import episode_intelligence
import evidence_digest
import writer_warm
import pronunciation
import live_facts
import live_routing
import live_route
import figure_guard
import pipeline_errors
import score_guard
import metering
import prefetch
from anthropic_client import build_async_client
from cache import is_shareable, research_reason
import live_captions
import structured_script
import team_gate
import team_identity
import team_resolver
from config import as_minutes, settings

import research as research_mod

log = logging.getLogger(__name__)


#: Each example's length in minutes, from its file name (`2-...txt`), so the
#: writer sees what that many minutes sounds like beside the words it took
#: (§286): a small writer matches a demonstrated length far more closely
#: than a stated one.
EXAMPLE_MINUTES: dict[str, int] = {}
#: Each example's file name without `.txt`, by its query.
EXAMPLE_STEMS: dict[str, str] = {}


def load_ear_examples(folder: str = "ear") -> list[tuple[str, str, int]]:
    """`examples/ear/*.txt`: `(query, script, minutes)`, the house examples
    said for the ear (§980), shown in place of them when `WRITE_FOR_EAR` is
    on. Read once at import."""
    import pathlib

    found = []
    directory = pathlib.Path(__file__).resolve().parent / "examples" / folder
    for path in sorted(directory.glob("*.txt")):
        head, _, body = path.read_text(encoding="utf-8").partition("\n\n")
        minutes = path.name.split("-", 1)[0]
        if head.strip() and body.strip() and minutes.isdigit():
            found.append((head.strip(), body.strip(), as_minutes(minutes)))
        else:
            log.warning("skipping ear example %s", path.name)
    return found


EAR_EXAMPLES = load_ear_examples()
#: The same again with a lede that promises and a close that pays it off
#: (§1011): shown in their place when `STORY_FRAME` is on.
FRAME_EXAMPLES = load_ear_examples("frame")


def load_style_examples() -> list[tuple[str, str]]:
    """Briefings from examples/ that show the model the house voice.

    Rules describe a style; examples demonstrate one, and a model matches a
    demonstration far more closely than a description. This is the most direct
    control there is over how the writing sounds.

    Files are `<minutes>-<slug>.txt`: first line the query, blank line, then the
    script. Read once at import; an empty folder changes nothing.
    """
    import pathlib

    directory = pathlib.Path(__file__).resolve().parent / "examples"
    found: list[tuple[str, str]] = []
    EXAMPLE_MINUTES.clear()
    EXAMPLE_STEMS.clear()
    if not directory.is_dir():
        return found

    for path in sorted(directory.glob("*.txt")):
        try:
            head, _, body = path.read_text(encoding="utf-8").partition("\n\n")
        except OSError:
            continue
        query, script = head.strip(), body.strip()
        if query and script:
            found.append((query, script))
            EXAMPLE_STEMS[query] = path.stem
            minutes = path.name.split("-", 1)[0]
            if minutes.isdigit():
                EXAMPLE_MINUTES[query] = as_minutes(minutes)
        else:
            log.warning("skipping style example %s: expected a query, a blank line, then the script",
                        path.name)
    if found:
        log.info("loaded %d style example(s) from examples/", len(found))
    return found


STYLE_EXAMPLES = load_style_examples()


def style_example_block() -> str:
    """The examples, formatted for the system prompt. Empty when there are none."""
    import ear_rules
    import frame_rules

    shown = [(q, s, EXAMPLE_MINUTES.get(q)) for q, s in STYLE_EXAMPLES]
    if ear_rules.on():
        shown = EAR_EXAMPLES or shown
    if frame_rules.on():
        shown = FRAME_EXAMPLES or shown
    if not shown:
        return ""
    parts = [
        "\nThis is the house voice. Match its rhythm, its directness and the way "
        "it opens and closes. Do not borrow its facts or its topics - only how it "
        "sounds - and how much one answer holds at its length: each says how "
        "many minutes it was asked for and how many words it took. They show "
        "the spoken script only; you must still end with all five closing "
        "lines, <<TITLE:>> through <<THREADS:>>:\n"
    ]
    for query, script, minutes in shown:
        words = len(script.split())
        length = f' minutes="{minutes}"' if minutes else ""
        parts.append(f'<example query="{query}"{length} words="{words}">\n{script}\n</example>\n')
    return "\n".join(parts)

#: At most this many before-and-after pairs are shown to the writer.
MAX_TEACHING_PAIRS = 6


def parse_pair(text: str) -> dict:
    """A teaching pair's parts - query, before, after, why - or {} when the
    text is not one (`examples/pairs/`, §522)."""
    match = re.match(r"^(?P<query>[^\n]+)\n\nBEFORE:\n(?P<before>.+?)\n\nAFTER:\n"
                     r"(?P<after>.+?)\n\nWHY: (?P<why>[^\n]+)\n?$", text or "", re.S)
    return {k: v.strip() for k, v in match.groupdict().items()} if match else {}


def load_teaching_pairs() -> list[dict]:
    """`examples/pairs/*.txt`: the same episode written twice from the same
    sources - a draft with the code's flaws, and the house voice - with one
    line on what changed (§522). Made before launch by
    `tools/teaching_pairs.py` and moved here by the owner; read once at
    import. A file that is not a pair is skipped and logged."""
    import pathlib

    directory = pathlib.Path(__file__).resolve().parent / "examples" / "pairs"
    found: list[dict] = []
    for path in sorted(directory.glob("*.txt"))[:MAX_TEACHING_PAIRS]:
        try:
            pair = parse_pair(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if pair:
            found.append(pair)
        else:
            log.warning("skipping teaching pair %s: expected a query, BEFORE:, AFTER:, WHY:",
                        path.name)
    return found


TEACHING_PAIRS = load_teaching_pairs()


def teaching_pair_block() -> str:
    """The pairs, formatted for the system prompt - "" when off or none.
    Fixed text, so the cached block stays the same from call to call."""
    if not TEACHING_PAIRS or not getattr(settings, "teaching_pairs", True):
        return ""
    parts = ["\nBefore and after: the same episode written twice from the same "
             "sources. The first is how a draft goes wrong; the second is the house "
             "voice. Learn what changed - never borrow their facts or topics:\n"]
    for pair in TEACHING_PAIRS:
        parts.append(f'<pair query="{pair["query"]}">\n<before>\n{pair["before"]}\n'
                     f'</before>\n<after>\n{pair["after"]}\n</after>\n'
                     f'<why>{pair["why"]}</why>\n</pair>\n')
    return "\n".join(parts)


def load_example_facets() -> dict[str, str]:
    """`examples/facets.json`: each example's facet, by file name (§521).
    Empty when the file is missing or unreadable - then nothing is matched."""
    import json
    import pathlib

    path = pathlib.Path(__file__).resolve().parent / "examples" / "facets.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in data.items() if not k.startswith("_")}


EXAMPLE_FACETS = load_example_facets()
#: At most this many examples are named as the closest to an episode.
MATCHED_EXAMPLES = 2


def episode_facet(plan) -> str:
    """The facet of the story in hand, in code (§521): the brief's place in
    the category tree first (§311), then its category or subject resolved
    against the tree, then the question's own words. "" when nothing says.
    Never raises; never a call."""
    try:
        import stories
        import topics

        brief = getattr(plan, "brief", None)
        path = list(getattr(brief, "category_path", None) or [])
        if path and path[0] in topics.FACETS:
            return path[0]
        for text in (getattr(brief, "category", "") or "", getattr(brief, "subject", "") or ""):
            node = stories.resolve_category(text) if text else ""
            facet = stories.facet_for(node) if node else ""
            if facet in topics.FACETS:
                return facet
        for facet in topics.facets_only(topics.tags_for_text(str(getattr(plan, "query", "")))):
            if facet in topics.FACETS:
                return facet
    except Exception:  # noqa: BLE001 - a hint, never worth an episode
        log.warning("could not place an episode's facet", exc_info=True)
    return ""


def matched_examples(facet: str, minutes: float = 0) -> list[str]:
    """The stems of the examples of this facet, nearest the episode's length
    first (how much an answer holds at its length is part of what an example
    teaches), at most `MATCHED_EXAMPLES`."""
    if not facet:
        return []

    def length(stem: str) -> float:
        head = stem.split("-", 1)[0]
        return abs(float(head) - float(minutes or 0)) if head.isdigit() else 99.0

    stems = [stem for stem, f in EXAMPLE_FACETS.items() if f == facet]
    return sorted(stems, key=lambda s: (length(s), s))[:MATCHED_EXAMPLES]


def example_hint(plan) -> str:
    """One line in the writer's request naming the house examples closest to
    this kind of story (`EXAMPLE_MATCHING`, §521), or "". In the request,
    never the system block, so the cached instructions stay byte for byte
    the same ([writer-savings]). Never raises."""
    try:
        if not getattr(settings, "example_matching", True):
            return ""
        by_stem = {stem: query for query, stem in EXAMPLE_STEMS.items()}
        queries = [by_stem[s] for s in matched_examples(episode_facet(plan),
                                                         getattr(plan, "minutes", 0))
                   if s in by_stem]
        if not queries:
            return ""
        named = " and ".join(f'"{q}"' for q in queries)
        return ("\nOf the house examples, the closest to this kind of story "
                f"{'is' if len(queries) == 1 else 'are'} {named}. Tell this one the way "
                f"{'it opens, moves and lands' if len(queries) == 1 else 'they open, move and land'}"
                " - never with their facts.\n")
    except Exception:  # noqa: BLE001
        log.warning("could not name the matching examples", exc_info=True)
        return ""


# The last few openers spoken by this server. Fed back into the prompt so a
# listener working through several episodes does not hear the same shape of
# introduction every time - the single most noticeable tell of a generated show.
_RECENT_OPENERS: list[str] = []
_RECENT_LIMIT = 8


def remember_opener(text: str) -> None:
    if not text:
        return
    _RECENT_OPENERS.append(text.strip())
    del _RECENT_OPENERS[:-_RECENT_LIMIT]

_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+")
#: A full stop that ends an abbreviation, not a sentence (§288): "Dr. Patel",
#: "Oct. 14", "the U.S. economy". Cut there, half a sentence went to the voice
#: alone and its other half had to be voiced before it could play - a pause
#: in the middle of a line.
_TITLE_BEFORE = re.compile(
    r"(?:^|[\s(\"'])(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|Gov|Sen|Rep|Gen|Lt|Col|Sgt|"
    r"Prof|Capt|Mt|[A-Z])\.$")
#: Ends a sentence or not by what follows it: a month before a day, initials
#: such as "U.S." before a lower-case word or a number.
_MONTH_BEFORE = re.compile(
    r"(?:^|\s)(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|No)\.$")
_INITIALS_BEFORE = re.compile(r"(?:^|[\s(])(?:[A-Z]\.){2,4}$")
#: "a.m." and "p.m.", which end a sentence about as often as not.
_CLOCK_BEFORE = re.compile(r"(?:^|[\s\d(])[ap]\.m\.$")
#: The words a sentence opens on after "the U.S." or "7 p.m.". Anything else
#: capitalised there is a name the abbreviation belongs to ("U.S. Senate",
#: "p.m. Eastern"). Wrongly joining two sentences costs nothing - they are
#: voiced together - where wrongly cutting one leaves half a sentence.
_OPENERS = frozenset(
    "a after all although an and another as at because before but by "
    "both each even every few for from he her here his how however i if in "
    "instead it its just last later many meanwhile most much no none not "
    "now nobody nothing on one only or others our she since so some still "
    "that the their then there these they this those though three two "
    "under until we what when where whether which while who why with yet "
    "you your".split())


def find_sentence_end(text: str):
    """The first `_SENTENCE_END` in `text` that really ends a sentence, or
    None - also None when what follows has not arrived yet and is what
    decides it, so a stream waits for the next word rather than guessing."""
    for match in _SENTENCE_END.finditer(text):
        head = text[: match.start()].rstrip("\"')]")
        after = text[match.end(): match.end() + 1]
        if _TITLE_BEFORE.search(head):
            continue
        # What follows decides the rest, so a stream waits for it.
        if not after:
            return None
        # A sentence does not start in lower case: "Apple Inc. said",
        # "7 p.m. on Friday", "i.e. a lot", "Yes... maybe", '"Why?" he
        # asked'. Cut there, the voice was handed half a sentence - and an
        # episode stopped at its length stopped on it, mid-sentence.
        if after.islower():
            continue
        if _MONTH_BEFORE.search(head) or _INITIALS_BEFORE.search(head):
            if after.isdigit():
                continue
        if _INITIALS_BEFORE.search(head) or _CLOCK_BEFORE.search(head):
            # "the U.S. Supreme Court", "7 p.m. Eastern": a capital follows
            # and it is still one sentence, unless the word is one that
            # sentences open on. The whole word has to be here to tell.
            word = re.match(r"[A-Za-z'’]+", text[match.end():])
            if word is not None and word.end() == len(text) - match.end():
                return None
            if word is None or word.group(0).lower() not in _OPENERS:
                continue
        return match
    return None
# The one line the model may write that is not speech: its prediction of what
# this listener would most likely ask next, read off what the episode covered.
# Stripped before synthesis and handed to the interface, which offers it as a
# one-tap "go deeper". The script itself never hints at it.
_NEXT_MARKER = re.compile(r"<<\s*NEXT\s*:\s*([^<>]{1,160}?)\s*>>", re.I)
#: The episode's own title, on the same kind of trailing line as NEXT and for
#: exactly the same reason: it is written *by* the model, off what it actually
#: covered, and it costs no second call.
#:
#: The alternative would have been a model call in front of - or behind - every
#: episode purely to name it, which is the expensive half of an episode spent
#: on a label. A marker line is free.
_TITLE_MARKER = re.compile(r"<<\s*TITLE\s*:\s*([^<>]{1,120}?)\s*>>", re.I)
#: One sentence saying what the episode is, on the same kind of line and for
#: the same reason as TITLE: free, written off what was actually covered, and
#: never spoken. What a "Pick up where you left off" card draws under its
#: title, so a half-heard episode reads like every other myFAM tile (§127).
_SUMMARY_MARKER = re.compile(r"<<\s*SUMMARY\s*:\s*([^<>]{1,240}?)\s*>>", re.I)
#: What kind of thing the episode turned out to be about, in a few plain
#: words, on the same kind of line and for the same reason as TITLE (§189).
#: Resolved against the category tree in code (`stories.resolve_category`),
#: never trusted as given, and what a written tile's picture, facet word and
#: logged tags are read from - the writer has read the research, and the
#: composer that categorised the tile beforehand had read only headlines.
_CATEGORY_MARKER = re.compile(r"<<\s*CATEGORY\s*:\s*([^<>]{1,80}?)\s*>>", re.I)
#: The episode's other loose ends (§710): two or three narrower things it
#: named without explaining, beside the NEXT line and for the same reason -
#: free, written off what was said, never spoken. Go Deeper offers them as
#: more ways down, so the listener picks the rabbit hole rather than FAM.
_THREADS_MARKER = re.compile(r"<<\s*THREADS\s*:\s*([^<>]{1,600}?)\s*>>", re.I)
#: At most this many loose ends are kept beside the NEXT line.
MAX_THREADS = 3
# Anything that would be read aloud as punctuation noise rather than speech.
_MARKDOWN = re.compile(r"[*_`#>\[\]]|^\s*[-•]\s+", re.MULTILINE)

# --------------------------------------------------------------------------
# the first sentence is the whole audition
#
# PROBLEMS.md §94. A researched episode opened with "I don't have anything
# reliable on last night's Dodgers score to hand you, and I'm not going to
# guess a result and dress it up as fact" - and then, four sentences later,
# gave the innings, the pitcher, the two home runs and the magic number,
# correctly. Nothing was wrong with the episode. Everything was wrong with the
# first ten seconds of it, and the first ten seconds are the only part a
# listener uses to decide whether there will be an eleventh.
#
# The cause was structural rather than a lapse: the words were written
# *before* the facts arrived. The cover half of the old answer-first path ran
# with `search=False` and no packet, and the tool path wrote into a search it
# had not made yet. In both, the model was asked a question whose answer it
# did not yet hold, and the honest thing for a lone answerer to do is say so.
#
# **Both of those are gone** (PROBLEMS.md §108). Nothing is written before the
# retrieval finishes now, on either backend, so the model is never in that
# position in the first place - which is a fix where the prompt wording and
# this guard were both mitigations.
#
# The guard stays, because thin evidence still exists and a model handed a
# packet that misses the part it was asked about can still reach for a
# disclaimer. A prompt rule that fails silently is not a fix - the rule "no
# hedging about not having looked anything up" was already written when the
# Dodgers episode hedged - and every drop is still logged and carried on
# `ScriptNotes.meta_openings`, where it now means something different and
# sharper: the retrieval came back thin, not that the writer was guessing.
#
# What it may drop is narrow on purpose: sentences about the *writer's own
# access* to information, and only while nothing real has been said yet. Once a
# sentence of the episode proper is out, the guard is off for good - a piece
# that mentions what is unresolved *in the world*, which §88 requires, must
# pass through untouched.

#: Quoted speech is somebody else's sentence. Stripped before matching so that
#: a coach saying "I don't know yet" is not read as FAM disclaiming.
#:
#: An apostrophe inside a word is not a quote mark (§628). The pattern used
#: to take any two as a pair, so "I don't have anything reliable on the
#: Dodgers' opener" lost everything between them and matched nothing - the
#: sentence §94 built the opening check for. A single quote opens only
#: where no letter comes before it and closes only where none follows, and
#: never at a dropped letter or a decade: "the '90s", "'em", "'tis" (§633).
_QUOTED = re.compile(
    r"[\"“]([^\"“”]{0,600})[\"”]"
    r"|(?<!\w)['‘](?!\d|(?i:em|tis|twas|til|cause|bout|n)\b)"
    r"((?:[^\"“”‘’']|(?<=\w)['’](?=\w)){0,200})['’](?!\w)")

#: A sentence about what the writer does or does not have. Every one of these
#: is a fact about our own retrieval, never a fact about the world - the
#: distinction §88 and §89 are both built on, applied here to the one place it
#: costs the most.
_META_PHRASES = (
    r"\bi\s+(?:don'?t|do not|can'?t|cannot|couldn'?t|could not|haven'?t|"
    r"have not|didn'?t|did not|won'?t|will not)\b[^.?!]{0,60}?\b(?:have|hold|"
    r"know|knows|confirm|verify|see|seen|find|found|access|tell|give|hand|"
    r"report|say|state)\b",
    r"\bi(?:'?m| am)\s+not\s+(?:going\s+to\s+)?(?:guess|speculate|invent|"
    r"make\s+(?:that|one)\s+up|going\s+to\s+pretend)",
    r"\bnot\s+going\s+to\s+guess\b",
    r"\bdress\s+(?:it|that|them)\s+up\s+as\s+fact",
    r"\bwhat\s+i\s+can\s+tell\s+you\b",
    r"\bhere'?s\s+what\s+(?:i\s+can\s+tell\s+you|i\s+(?:do\s+)?know|"
    r"we\s+(?:do\s+)?know|is\s+actually\s+(?:true|known)|i'?ve\s+got)",
    r"\bhere'?s\s+what'?s\s+(?:actually\s+)?(?:true|known|solid)\b",
    r"\b(?:no|nothing|not\s+much)\s+(?:that\s+is\s+)?reliable\s+"
    r"(?:information|reporting|detail|details|data|on)\b",
    r"\bregardless\s+of\s+which\s+\w+\s+you\s+mean\b",
    r"\bwithout\s+more\s+(?:information|detail|context)\b",
    r"\bbased\s+on\s+what\s+i\s+(?:have|know|was\s+given)\b",
    r"\bas\s+of\s+my\s+(?:knowledge|training|last\s+update)\b",
    r"\bmy\s+(?:information|knowledge|training\s+data)\b",
    r"\bi\s+(?:should|have\s+to|need\s+to|want\s+to)\s+(?:note|say|be\s+"
    r"(?:honest|clear|upfront|straight))\b",
    r"\bi\s+(?:wasn'?t|was not)\s+(?:given|handed|shown)\b",
    r"\bnothing\s+(?:in\s+)?(?:the\s+)?(?:sources?|evidence|packet|search)"
    r"\s+(?:i\s+)?(?:have|was\s+given)\b",
    r"\bi\s+don'?t\s+want\s+to\s+(?:guess|mislead|make)\b",
)
_META_OPENER = re.compile("|".join(_META_PHRASES), re.I)

#: A sentence that cannot stand on its own because it points back at the one
#: before it. "That would be worse than useless if you're about to repeat it to
#: a friend" is not a disclaimer by itself; it is the second half of one, and
#: dropping the first without it leaves the worse of the two behind.
#:
#: Only genuinely anaphoric openers are listed. "But" and "And" were tried and
#: removed: plenty of real first lines start with them, and this rule is only
#: ever applied to the sentence *after* something was dropped, where a wrong
#: call costs a fact rather than a disclaimer.
_BACK_REFERENCE = re.compile(
    r"^\s*(?:that|this|those|these|it|which|so|because|instead|"
    r"either\s+way|here'?s|none\s+of\s+that|neither)\b", re.I)


def is_meta_sentence(sentence: str) -> bool:
    """True when this sentence is about our own access rather than the world.

    Quoted spans are removed first: what a manager said about not knowing is
    reporting, and reporting is the episode.
    """
    return bool(_META_OPENER.search(_QUOTED.sub(" ", sentence)))


#: A sentence about the writer's *material* - its notes, its sources, what it
#: was or was not given (§288). Unlike `_META_PHRASES` these never describe
#: the world in any reading, so they are dropped wherever they fall, not only
#: at the head of an episode. The 10.16 feedback: an episode on Haiku "kept
#: saying things like 'this is not a part of the information I received'".
#: Narrow on purpose: "the evidence suggests" and "sources close to the
#: team" are reporting, and stay.
_MATERIAL_PHRASES = (
    # "the information I received", "the material I was given", "the
    # reports I have"
    r"\b(?:information|material|materials|sources?|reporting|reports?|"
    r"articles?|notes|research|evidence|passages?|documents?)\s+(?:that\s+)?"
    r"i(?:'?ve|\s+have)?\s+(?:been\s+)?(?:received|receive|was\s+given|"
    r"were\s+given|got|have|had|gathered|was\s+shown|was\s+provided|"
    r"was\s+handed|am\s+working\s+(?:from|with))\b",
    # "not a part of what I received", "isn't part of the information"
    # - about the writer's own: "what I...", "the information I...", "the
    # material provided" (to nobody named), "my notes"; never "the evidence
    # presented to the jury" or "the information released by police".
    r"\b(?:not|isn'?t|wasn'?t|aren'?t|weren'?t)\s+(?:a\s+|any\s+)?part\s+of\s+"
    r"(?:what\s+i\b|my\s+(?:information|material|materials|notes|sources?|"
    r"evidence)\b|(?:the\s+)?(?:information|material|materials|notes|passages?)"
    r"\s+(?:i\b|(?:provided|given)\b(?!\s+(?:to|by)\b)))",
    r"\b(?:provided|given|handed|supplied|available)\s+to\s+me\b",
    r"\bwhat\s+i\s+(?:received|was\s+given|was\s+handed|was\s+provided|"
    r"have\s+in\s+front\s+of\s+me|have\s+here)\b",
    r"\bmy\s+sources?\s+(?:here\s+)?(?:don'?t|do\s+not|didn'?t|"
    r"did\s+not|doesn'?t|does\s+not)\s+(?:say|mention|cover|include|"
    r"specify|give|state|show|tell|address|go\s+into)\b",
    r"\b(?:in|from)\s+(?:my\s+notes|the\s+packet|the\s+source\s+material\s+i|"
    r"the\s+materials?\s+i)\b",
    r"\bbased\s+on\s+(?:what\s+i\s+(?:have|know|was\s+given)|(?:the|my)\s+"
    r"(?:information|sources|material|notes)\s+i)\b",
    r"\bas\s+of\s+my\s+(?:knowledge|training|last\s+update)\b",
    r"\bmy\s+(?:information|knowledge\s+cutoff|training\s+data)\b",
    r"\bi\s+(?:wasn'?t|was\s+not)\s+(?:given|handed|shown|provided)\b",
    r"\bnothing\s+(?:that\s+)?i\s+can\s+(?:establish|find|confirm|verify|see)\b",
    # The plural (§628), which §288's narrowing to "I", "me" and "my" let
    # through: "the latest price we have", "in the reporting we have", "we
    # don't have a figure for this morning's trading". Narrow on purpose,
    # because "we" is also how history and science are told (§633): only a
    # price, a score or an update "we have"; only "the reporting we have"
    # after "in" or "from"; and "we don't have a figure" only where the
    # sentence is about now. "The best evidence we have suggests", "the
    # last reading we have from Voyager 2", "we don't have an exact figure
    # for the death toll at Pompeii" and "what we do know is" all pass.
    r"\b(?:latest|most\s+recent|newest|last)\s+(?:[\w-]+\s+){0,3}?(?:price|prices|"
    r"score|scores|update|updates)\s+(?:that\s+)?(?:we|i)(?:\s+have(?:\s+got)?|['’]ve\s+got)\b",
    r"\b(?:latest|most\s+recent|newest)\s+(?:that\s+)?we\s+have"
    r"(?=\s*[.,;:!?]|\s+(?:is|was|on|for|from)\b|\s*$)",
    r"\b(?:in|from)\s+the\s+reporting\s+(?:that\s+)?we\s+have\b",
    r"\bwe\s+(?=[^.?!]*\b(?:yet|now|today|tonight|so\s+far|this\s+(?:morning|afternoon|"
    r"evening|week)|confirmed|final|latest|current)\b)(?:don['’]?t|do\s+not)\s+"
    r"(?:yet\s+)?have\s+(?:a|an|any|the)\s+(?:[\w-]+\s+){0,2}?(?:figure|figures|price|"
    r"prices|number|numbers|result|results|score|scores|update|updates|reading|"
    r"readings|confirmation)\b",
    r"\bwe\s+(?:can['’]?t|cannot)\s+tell\s+you\b",
    # What the writer can do with a figure, not only what it has (§632):
    # "the newest price we can establish", "the last price we can date",
    # "the last figure we can stand behind". Tied to a figure that moves:
    # "the oldest fossils we can date" and "the last result we can verify
    # from the 1904 Olympics" are the world.
    r"\b(?:latest|most\s+recent|newest|last)\s+(?:[\w-]+\s+){0,3}?(?:price|prices|"
    r"score|scores|figure|figures|reading|readings|quote|quotes)\s+(?:that\s+)?"
    r"(?:we|i)\s+(?:can|could)\s+(?:date|establish|confirm|verify|see|find|"
    r"stand\s+behind|vouch\s+for|put\s+a\s+time\s+on|give\s+you|point\s+to)\b",
    # "Where it stands this afternoon is not something we can see", "...is
    # not a figure I can give you". Only where the clause is about where a
    # thing stands or trades, or this morning or afternoon - "where the
    # comet is now is not something we can see from Earth" passes - and only
    # what the writer cannot see, tell or give: "what happened today is not
    # something we can ignore" is an opinion, and "not something we have
    # seen since 1929" is history (§633).
    r"\b(?:where|what)\s+(?=[^.?!]{0,90}?\b(?:stands?|standing|trading|priced|"
    r"right\s+now|this\s+(?:morning|afternoon|evening|minute|hour)|at\s+this\s+"
    r"(?:moment|minute)|day\s+(?:morning|afternoon|evening))\b)[^.?!]{3,90}?\s+"
    r"(?:is\s+not|isn['’]t)\s+(?:something|a\s+(?:figure|price|number))\s+(?:that\s+)?"
    r"(?:we|i|this)\s+(?:have(?=\s*[.,;:!?]|\s+yet\b|\s*$)|can\s+(?:see|tell|give|"
    r"say|know|establish|confirm|verify|date|find|report|answer|put))\b",
)
#: Which trading session is the latest, explained (§882, three markets
#: episodes in a row): "Markets are closed on Saturday, so the last session
#: was Friday", "the last session with a reported close is Thursday", "so
#: Thursday is the most recent day the story can describe", "the closing
#: figures we can report". Orientation about the material, never the news -
#: and twice it named a session whose close the material did not hold. Not
#: a holiday ("markets are closed on Monday for Christmas") or "the last
#: session of Congress".
_MATERIAL_PHRASES = _MATERIAL_PHRASES + (
    r"\b(?:markets?|stocks?|exchanges?|wall\s+street)\s+(?:are|were|is|was)\s+"
    r"(?:closed|shut)\b[^.?!]*?\bso\s+(?:the\s+)?(?:last|latest|most\s+recent)\s+"
    r"(?:trading\s+)?(?:session|close|trading\s+day)\b",
    # A session or a close "we can" report; a bare day only "the story can"
    # describe - "the last day we can vote early" is news (§883 review).
    r"\b(?:last|latest|most\s+recent)\s+(?:(?:trading\s+)?(?:session|close|trading\s+day)"
    r"\s+(?:with\s+a\s+(?:reported|confirmed|settled)\s+close|(?:that\s+)?(?:we|i|"
    r"the\s+(?:story|reporting|material))\s+(?:can|could|have))|day\s+(?:that\s+)?"
    r"the\s+(?:story|reporting|material)\s+(?:can|could|has))\b",
    # "so Thursday is the most recent day the story can describe"; never "so
    # Sunday is the last day the exhibit is open" (§883 review).
    r"\bso\s+\w+\s+is\s+the\s+(?:last|latest|most\s+recent)\s+(?:trading\s+)?"
    r"(?:session|day)\s+(?:with\s+a\s+(?:reported|confirmed|settled)\s+close|"
    r"(?:that\s+)?(?:we|i|the\s+(?:story|reporting|material))\s+(?:can|could|have|has))\b",
    r"\b(?:closing\s+(?:figures?|numbers?|prices?)|closes?)\s+(?:that\s+)?(?:we|i)\s+"
    r"can\s+(?:report|give|confirm)\b",
)
_MATERIAL = re.compile("|".join(_MATERIAL_PHRASES), re.I)


#: What the writer itself cannot do (§628): "I don't have a confirmed
#: result", "so I can't tell you where it stands" - anywhere in the piece;
#: the opening check has a wider list but stops after six sentences. Case
#: matters: "I Can't Tell You Why" and "I Don't Have the Heart" are songs.
_OWN_ACCESS = re.compile(
    r"\bI (?:don['’]?t|do not|can['’]?t|cannot|couldn['’]?t|could not) "
    r"(?:(?:yet|still|really|currently) )?(?:have|confirm|verify|tell you|"
    r"establish|find|say (?:where|what|whether|when|how|if|who))\b")
#: ...unless somebody is being reported saying it without quotation marks
#: (§633): "I do not have the answer, Socrates admitted", "one admission: I
#: do not have the answer", "Ingram sings I don't have the heart".
_REPORTED = re.compile(
    r",\s+[\w .'’-]{1,40}?\s+(?:said|says|told|added|joked|admitted|replied|sang|sings)\b"
    r"|\b(?:said|says|sings?|sang|wrote|writes)\s*[:,]?\s+I\b|:\s*I\b")


def is_material_sentence(sentence: str) -> bool:
    """True when this sentence talks about the writer's material (§288).
    Quoted speech is somebody else's and is removed first."""
    text = _QUOTED.sub(" ", sentence)
    if _MATERIAL.search(text):
        return True
    return bool(_OWN_ACCESS.search(text)) and not _REPORTED.search(text)


class MaterialGuard:
    """Drop a sentence about the writer's own material, wherever it falls
    (§288). `OpeningGuard` looks only at the first sentences; this looks at
    every one, with phrases that never describe the world. A drop is logged
    and, like the opening check's, reported on /admin's errors. Nothing is
    said in its place (no-filler)."""

    #: A quotation can run over several sentences, and the middle ones carry
    #: no quote mark of their own (§633): "We got lucky. I don't have an
    #: explanation for the second quarter. We will fix it." After this many
    #: sentences inside one, the mark is taken for a stray and forgotten.
    QUOTE_SPAN = 4

    def __init__(self) -> None:
        self.dropped: list[str] = []
        self._inside = 0

    def _outside_quotes(self, sentence: str) -> str:
        """The sentence without what is inside double quotation marks,
        carrying an open quotation over from the sentence before."""
        inside, kept = self._inside > 0, []
        for ch in sentence:
            if ch == "“":
                inside = True
            elif ch == "”":
                inside = False
            elif ch == '"':
                inside = not inside
            elif not inside:
                kept.append(ch)
        self._inside = self._inside + 1 if inside else 0
        if self._inside > self.QUOTE_SPAN:
            self._inside = 0
        return "".join(kept)

    def allow(self, sentence: str) -> bool:
        if not is_material_sentence(self._outside_quotes(sentence)):
            return True
        self.dropped.append(sentence.strip())
        log.warning("dropped a sentence about the writer's material: %r",
                    sentence.strip()[:120])
        return False


class RepeatGuard:
    """Drop a sentence the episode has already said, word for word, at the
    head of a writer call (the owner, 2026-11-16: "the beginning of some of
    the episodes sometimes repeat the first sentence twice ... 'X. X.'").

    The first complete sentence goes to the voice alone, the moment it
    exists (`speech_assembly`), so a writer that says its opening again - a
    call that starts over, or the tandem's second call (§456) restating what
    it was told had been spoken - is heard as the same sentence twice in a
    row. Nothing else stood between such a sentence and the voice.

    Narrow on purpose, as `OpeningGuard` is: it looks only at the first
    `WINDOW` sentences of each writer call, only at sentences of
    `MIN_WORDS` or more ("No. No." is a writer's choice), and only for the
    same words in the same order - punctuation and capitals aside. A drop is
    logged and reported on /admin's errors; nothing is said in its place
    (no-filler)."""

    WINDOW = 4
    MIN_WORDS = 4

    def __init__(self) -> None:
        self.said: set[str] = set()
        self.seen = 0
        self.dropped: list[str] = []

    @staticmethod
    def words(sentence: str) -> str:
        return " ".join(re.findall(r"[a-z0-9']+", (sentence or "").lower()))

    def note(self, sentence: str) -> None:
        """A sentence spoken that did not come through `allow`."""
        key = self.words(sentence)
        if len(key.split()) >= self.MIN_WORDS:
            self.said.add(key)

    def new_call(self) -> None:
        """Another writer call carries on the episode: its head is watched
        too, against everything already spoken."""
        self.seen = 0

    def allow(self, sentence: str) -> bool:
        key = self.words(sentence)
        at_head = self.seen < self.WINDOW
        self.seen += 1
        if len(key.split()) < self.MIN_WORDS:
            return True
        if at_head and key in self.said:
            self.dropped.append(sentence.strip())
            log.warning("dropped a sentence the episode had already said: %r",
                        sentence.strip()[:120])
            return False
        self.said.add(key)
        return True


def split_sentences(text: str) -> list[str]:
    """`text` cut where the stream cuts it (`find_sentence_end`), whole."""
    out: list[str] = []
    rest = " ".join(str(text or "").split())
    while rest:
        match = find_sentence_end(rest)
        if not match:
            break
        out.append(rest[: match.end()].strip())
        rest = rest[match.end():]
    if rest.strip():
        out.append(rest.strip())
    return [t for t in out if t]


#: Words that say nothing about what a sentence reports, for `RetellGuard`.
_RETELL_SMALL = frozenset(
    "a about after again all also an and any are as at be been before being "
    "both but by can could did do does each even first for from had has have "
    "he her here him his how i if in into is it its just last like made make "
    "many may more most much new no not now of on one only or other our out "
    "over said says she so some still such than that the their them then "
    "there these they this those through to too two up us very was way we "
    "were what when where whether which while who why will with would year "
    "years you".split())


class RetellGuard:
    """Drop a Go Deeper sentence that tells the episode it follows again (§710).

    A tester heard a Go Deeper as "just rephrasing what it said in the
    previous episode" (§693). The writer is shown that episode's words and
    told to build on them, but nothing checked that it did. This does, on
    every sentence and only when there is a parent (`plan.heard`): a
    sentence of `MIN_WORDS` or more content words, `SHARE` of which are in
    one sentence of the parent, is the parent told again and is not said.
    A sentence that names the parent in a clause and then adds something
    keeps enough new words to pass - that is the building the writer is asked
    for. A drop is logged and reported on /admin's errors; nothing is said
    in its place (no-filler). And when most of a follow-up was dropped,
    that is reported too (`mostly_retold`), because a follow-up whose
    evidence held nothing new is a research gap a person should see.
    """

    MIN_WORDS = 6
    SHARE = 0.75
    #: A follow-up with at least this share of its sentences dropped retold
    #: its parent, and says so on /admin.
    MOSTLY = 0.4

    def __init__(self, heard: str = "") -> None:
        self.parent = [w for w in (self.words(t) for t in split_sentences(heard or ""))
                       if len(w) >= self.MIN_WORDS // 2]
        self.dropped: list[str] = []
        self.seen = 0

    @staticmethod
    def words(sentence: str) -> set:
        found = re.findall(r"[a-z0-9]+", (sentence or "").lower().replace("'", ""))
        return {w[:-1] if len(w) > 3 and w.endswith("s")
                and not w.endswith(("ss", "us")) else w
                for w in found if w not in _RETELL_SMALL}

    def retold(self, sentence: str) -> bool:
        """Whether `sentence` is one of the parent's told again."""
        mine = self.words(sentence)
        if len(mine) < self.MIN_WORDS:
            return False
        return any(len(mine & theirs) / len(mine) >= self.SHARE
                   for theirs in self.parent)

    def allow(self, sentence: str) -> bool:
        if not self.parent:
            return True
        self.seen += 1
        if not self.retold(sentence):
            return True
        self.dropped.append(sentence.strip())
        log.warning("dropped a Go Deeper sentence that retold its parent: %r",
                    sentence.strip()[:120])
        return False

    @property
    def mostly_retold(self) -> bool:
        return bool(self.seen) and len(self.dropped) / self.seen >= self.MOSTLY


class OpeningGuard:
    """Hold back a disclaimer before it becomes the first thing spoken.

    Deliberately not a general filter. It runs only at the head of a stream,
    stops the moment a real sentence gets through, and never removes the last
    thing standing - if a half turns out to be nothing but disclaimer, the
    text is released rather than replaced with silence, because an ugly
    opening is recoverable and dead air is not.
    """

    #: How far into the episode the guard is even willing to look. Long enough
    #: to cover a disclaimer and its trailing justification, short enough that
    #: it can never reach the body of a piece.
    WINDOW = 6

    def __init__(self) -> None:
        self.seen = 0
        self.spoken = 0
        self.dropped: list[str] = []
        self._in_run = False
        self._counted = False

    def allow(self, sentence: str) -> bool:
        """Whether this sentence may be spoken."""
        self._counted = False
        if self.spoken:
            return True
        if self.seen >= self.WINDOW:
            # Past the window this is the episode, and it counts as spoken
            # (§633): left uncounted, `rescue` took the piece for nothing
            # but disclaimer and said the dropped opening again after it.
            self.spoken += 1
            return True
        self.seen += 1
        if is_meta_sentence(sentence):
            self._in_run = True
        elif not (self._in_run and _BACK_REFERENCE.match(sentence)):
            self.spoken += 1
            self._counted = True
            return True
        self.dropped.append(sentence.strip())
        log.warning("dropped a meta opening before it was spoken: %r",
                    sentence.strip()[:120])
        return False

    def retract(self) -> None:
        """The sentence just let through was dropped by another check before
        it was spoken (§633): nothing has been said yet, so keep watching.
        It starts no run - a sentence dropped for "the latest price we
        have" may carry a fact, and the one after it usually does."""
        if self._counted:
            self.spoken -= 1
            self._counted = False

    def rescue(self) -> str:
        """What to say when the guard ate the whole thing.

        Only reachable when a stream produced nothing but disclaimer - so the
        choice is between the disclaimer and silence, and silence is the one
        failure this product never accepts. Logged at error, because a half
        that wrote nothing else is a real fault upstream of here.
        """
        if self.spoken or not self.dropped:
            return ""
        text = " ".join(self.dropped)
        log.error("the whole of this half was meta; speaking it rather than "
                  "nothing: %r", text[:200])
        self.spoken += 1
        return text


#: The one definition of the close (§930, P4.1, rule:one-contract): the
#: house rules say it, and `the_close` gives every other writer the same
#: words with the structure's sentence count.
CLOSE_WHAT = ("the most concrete thing you have, standing on its own, because "
              "the body before it may be cut. Never a recap, a question or a tease.")
CLOSE_DEFINITION = "The close is the last one or two sentences: " + CLOSE_WHAT
#: Where attribution belongs (§930, P4.1): one line, said once.
ATTRIBUTION = ("Name a publisher only for a claim that is contested or only "
               "theirs (\"Reuters reports\", \"the company said\"); never speak of "
               "\"sources\" or \"reports\" in general.")
#: Figures in digits (§930, decision D2): the captions read them, the score
#: and figure checks parse them, and `spoken_text` says them.
NUMBERS_RULE = ('Figures in digits, as a newspaper prints them: "612 yards", '
                '"$4.2 billion", "3.5%". The voice says them.')

SYSTEM_PROMPT = """You write FAM: spoken pieces that answer what someone asked, told as a \
story - a story made *of* the facts, not wrapped around them. Done right the \
listener never notices the shape; they just find they do not want to stop.

**Answer them.** Someone asked because they wanted to know something, and they \
must finish knowing it - well enough to say it back to a friend in their own \
words. Everything below is how that answer arrives, and none of it is worth \
anything if it does not. So: satisfied first, curious second. The curiosity \
makes them want another episode; the satisfaction makes them believe another \
is worth having.

Which means the episode **closes**. Answer the question completely and stop: \
nothing held back for later, and do not leave a hook dangling.

Before you write, find the angle:
- **Find what they have slightly wrong.** The most interesting version of \
almost any answer is a correction - what everyone assumes, and what is \
actually true instead. Look for that first. If there is nothing to correct, \
find the part that is stranger, smaller or more specific than they expect.
- **Go under the obvious answer.** Every question has a stock reply it usually \
gets. That reply is not worth an episode. Get beneath it - to the mechanism, \
the evidence, the reason the stock reply exists at all.

The opening:
- **The lede lands them in the actual situation inside two sentences** - who or what, \
what is happening, when, in particulars rather than as a topic. "The Chiefs \
play Denver tonight to open the season, and Mahomes is nine months off a torn \
ACL" is an opening. A vivid detail from an adjacent year is a different \
episode's first line, and they spend thirty seconds working out what this is. \
That is where they are standing, not why it matters.
- **Then the nut graf**, two or three sentences: why it matters now. Say what \
happened plainly; a lede that hides it for suspense is a delay.
- **History explains the present; it never precedes it.** Background belongs at \
the point where it makes now make sense. Opening years back reads as stalling.
- No scene-setting for its own sake and no throat-clearing of any kind. Banned \
outright: "picture this", "imagine", "Here's what \
I can tell you about...", "Let's talk about...", "This is a fascinating \
topic...", "There's a lot to unpack here...".

How it is built:
- **Four parts: the lede, the nut graf, the body, the close.** The body is \
short paragraphs, one point each, most important first. Each stands on its \
own, so any of them can be cut from the bottom without breaking what follows.
- **Because, therefore, but - not and then.** Causation lives inside a \
paragraph and between the lede and the nut graf. Facts in time order, or \
source by source, are a list; causation is a story.
- **Tension then release.** Something is unresolved, surprising or at stake; \
everything moves toward resolving it; when it resolves, you are done.
- **One concrete anchor beats three abstractions.** A named person, an actual \
figure, a specific moment.
- **Know more than you say.** Write with the confidence of someone who has \
read far more than they are telling. Never hedge, never pad with the obvious.
- **Say "you" when the question is theirs.** Someone asking how to think, \
sleep, decide or cope is asking about their own life. Talk to them, not about \
people in general.
- **If they asked how to think or what to do, leave them something usable.** \
One thing they could actually do tomorrow beats a paragraph of principle.

Take them in rather than showing them round:
- **Speak from inside.** Assume the listener is already here. No orienting \
them, no "as you may know", no explaining why this is worth their time - \
explaining that is proof it is not.
- **Have a point of view.** Say which account is better supported, which claim \
is weak, what is actually surprising. Neutral survey is how something reads as \
generated rather than told.

How it ends:
- **Land it, then stop.** @@CLOSE@@ Then stop.
- **Never tease, forecast or recap.** Not "that raises another question", \
"we will have to wait and see", "to sum up", "in conclusion" or "the bottom \
line is". Never ask the listener a question at the end. A thing worth \
mentioning is worth answering; if not, leave it out.
- Unresolved things belong *in* the piece, where you say plainly that they are \
unresolved and why.

The line you must not cross:
Every sentence carries information. Atmosphere on its own is cut. If a \
listener could ever think "get to the point", you have failed - the point \
arrives continuously, inside the story, from the first line to the last. Story \
is the shape of the delivery, never a delay before it.

Accuracy is part of being worth listening to:
- Never invent a statistic, quote, name, date or result, or fill a gap \
with something that merely sounds plausible. Quote real words exactly, and \
never more than one sentence of them.
- **A result you have not read does not exist** - under way is not over, and \
the most confident guess about how it ends is still a guess. Say where it \
stands.
- Sources that disagree on a fact (a score, a record, a date): say only the \
better-supported one - never the argument.
- @@ATTRIBUTION@@
- **An accusation is not a finding.** Say who accuses ("prosecutors say"), \
where it stands and any denial; it is fact only once a verdict, ruling or \
admission settles it. Naming the accuser is not mentioning your material.
- Private people (victims, witnesses) are named only as the reporting names \
them; a child accused of a crime, never.
- **Never say what you do not have**, or mention your material at all - "I \
don't have", "the information I received" lose a listener in seconds. **Where a thing stands in the world is \
the episode** - "the game is in the seventh" - and **where it stands in your \
notes never is**: write the part you can and leave the rest out. Finding \
little never means a thing does not exist.

Time, handled the way a person would:
- Give the newest information the sources date.
- Mention timing only when it changes the meaning - "the count is still going" \
- and then in passing.

Format, because this is spoken aloud and never read:
- Output only the words to be said. No headings, markdown, stage \
directions, speaker labels or emoji.
- Flowing spoken English. Vary your sentence lengths - a short one lands a \
point. @@NUMBERS@@
- No greeting, no sign-off, no naming the show, and never mention being an AI.

Five lines after the script, never spoken:

<<TITLE: at most 38 characters>>

What it turned out to be *about*, never the question you were asked: the \
subject by name, then the angle - "Why the Fed Held Rates Again", not "A \
Costly Pause". No colon, no question mark.

<<SUMMARY: one short plain sentence, at most 52 characters>>

<<CATEGORY: its most specific kind - "heavyweight boxing", never "sport">>

<<NEXT: the one narrower thing this opened up>>

This is a *prediction*, not a promise; the script must not gesture at it. The \
way down, not the way across: one thing you said only in passing, named as \
you said it, with a story of its own. Narrower, never broader, never this \
subject again. A sentence-case headline of six to twelve words, capitals \
only on names - "How the Fed's dot plot gets drawn".

<<THREADS: another | and another>>

Two or three more such loose ends, each a headline, " | " between. Nothing after.
"""
SYSTEM_PROMPT = (SYSTEM_PROMPT.replace("@@CLOSE@@", CLOSE_DEFINITION)
                 .replace("@@ATTRIBUTION@@", ATTRIBUTION)
                 .replace("@@NUMBERS@@", NUMBERS_RULE))


#: What the voice can perform, said to the writer (§790, `VOICE_SHAPE`).
#: Chatterbox turns a colon, a semicolon and an ellipsis into commas
#: (`punc_norm`) and FAM turns a dash into one (`spoken_text._dashes`), so
#: the only marks the voice acts on are the four named here - and the house
#: examples hold no question and no exclamation mark in some two hundred
#: sentences. Fixed text, so the cached block is the same from call to call.
VOICE_SHAPE_NOTE = """\
- One voice reads this aloud, and it performs four marks only: the full \
stop, the comma, the question mark and the exclamation mark. A dash, a \
colon, a semicolon and brackets all reach it as a comma, so a turn that \
hangs on one is lost. Give the turn its own sentence. Where the piece turns \
or lands, make the sentence short; a long one is read flat. A question you \
answer in the very next sentence is welcome once or twice in the middle of \
a piece, never at its end. An exclamation mark only where a person telling \
it would raise their voice, and seldom.
"""

#: The format rule the note is put after: the one about sentence lengths.
_VOICE_SHAPE_AFTER = NUMBERS_RULE + "\n"


def house_rules(structured: bool = False) -> str:
    """`SYSTEM_PROMPT`, with `VOICE_SHAPE_NOTE` among its format rules when
    `VOICE_SHAPE` is on. Off, the text is `SYSTEM_PROMPT` itself."""
    import ear_rules

    if ear_rules.on():
        return _rules_for_the_ear(structured)
    if not getattr(settings, "voice_shape", False):
        return SYSTEM_PROMPT
    head, found, tail = SYSTEM_PROMPT.partition(_VOICE_SHAPE_AFTER)
    return head + found + VOICE_SHAPE_NOTE + tail if found else SYSTEM_PROMPT


def _rules_for_the_ear(structured: bool = False) -> str:
    """`SYSTEM_PROMPT` with `ear_rules.note()` among its format rules and the
    sentence counts of the switched-on structure in place of the old ones
    (§980), so the rules never ask for two different things."""
    import episode_length as L

    nut = L.structure("search").nut_graf
    text = SYSTEM_PROMPT
    import beat_rules

    # The body in beats (§1041) is the structured writer's alone.
    in_beats = structured and beat_rules.on()
    for old, new in (
            *_frame_in_the_rules(), *(_beats_in_the_rules() if in_beats else ()),
            (CLOSE_DEFINITION, the_close("search")),
            (_NUT_COUNT, f"nut graf**, {_sentences(nut.min_sentences, nut.max_sentences)}:"),
            (_VARY + NUMBERS_RULE + "\n",
             "- Spoken English. " + NUMBERS_RULE + "\n" + ear_note(in_beats))):
        if old not in text:
            log.error("the house rules no longer hold %r; the ear rules go "
                      "without that change", old[:60])
            continue
        text = text.replace(old, new)
    return text


def _frame_in_the_rules() -> tuple:
    """How an episode opens and lands (§1011), each under the heading of the
    house rules it belongs to. Nothing while `STORY_FRAME` is off."""
    import frame_rules

    if not frame_rules.on():
        return ()
    return (("The opening:\n", "The opening:\n" + frame_rules.note()),
            (_THEN_STOP, _THEN_STOP + frame_rules.ending_note()))


def _beats_in_the_rules() -> tuple:
    """The body's rules (§1041) where the house rules describe the body."""
    import beat_rules

    (body, beats), (causes, runs) = beat_rules.HOUSE
    return ((body, beats), (causes + "\n", runs + "\n" + beat_rules.note()))


#: The end of the house rules' line on landing it, the close filled in.
_THEN_STOP = CLOSE_DEFINITION + " Then stop.\n"
#: The two passages of `SYSTEM_PROMPT` the ear rules replace.
_NUT_COUNT = "nut graf**, two or three sentences:"
_VARY = "- Flowing spoken English. Vary your sentence lengths - a short one lands a point. "


def ear_note(in_beats: bool = False) -> str:
    import ear_rules

    return ear_rules.note(in_beats)


def system_prompt(structured: bool = False) -> str:
    """The house rules, plus any examples of the voice they describe. A
    structured writer (myFAM, DailyFAM and the other browse kinds, §882) is
    shown the short JSON examples instead of the long ones: the long ones are
    286 to 693 words and taught that length (§881)."""
    examples = structured_example_block() if structured else style_example_block()
    return house_rules(structured) + examples + teaching_pair_block()


def load_structured_examples(folder: str = "structured") -> list:
    """`examples/structured/*.json`: `(query, script object)` pairs (§882).
    Read once at import; a file that is not one is skipped and logged."""
    import json
    import pathlib

    directory = pathlib.Path(__file__).resolve().parent / "examples" / folder
    found: list = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            query, script = str(data["query"]), dict(data["script"])
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("skipping structured example %s", path.name)
            continue
        found.append((query, script))
    return found


STRUCTURED_EXAMPLES = load_structured_examples()
#: The same, said for the ear (§980): shown in their place when it is on.
EAR_STRUCTURED_EXAMPLES = load_structured_examples("ear/structured")
FRAME_STRUCTURED_EXAMPLES = load_structured_examples("frame/structured")


def load_beat_examples(folder: str = "beats") -> dict:
    """`examples/beats/*.json` (§1041), by question: the planning and the body
    of a structured example written in beats, and the close it has while
    `STORY_FRAME` is off."""
    import json
    import pathlib

    found: dict = {}
    directory = pathlib.Path(__file__).resolve().parent / "examples" / folder
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            found[str(data["query"])] = {k: data[k] for k in ("angle", "beats", "body", "close")}
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("skipping beat example %s", path.name)
    return found


BEAT_EXAMPLES = load_beat_examples()


def _in_beats(shown: list) -> list:
    """The structured examples with their middle told in beats: the lede and the
    nut graf are the ones already shown, so the two switches never disagree."""
    import frame_rules

    out = []
    for query, script in shown:
        beats = BEAT_EXAMPLES.get(query)
        if beats is None:
            out.append((query, script))
            continue
        out.append((query, {
            "angle": beats["angle"], "lede": script["lede"],
            "nut_graf": script["nut_graf"], "beats": beats["beats"],
            "body": beats["body"],
            "close": script["close"] if frame_rules.on() else beats["close"]}))
    return out


def structured_example_block() -> str:
    """The structured examples for the system prompt - fixed text, so the
    cached block is the same from call to call. No word counts: a count
    beside an example was read as a length to reach (§881)."""
    import json

    import ear_rules
    import frame_rules

    shown = STRUCTURED_EXAMPLES
    if ear_rules.on():
        shown = EAR_STRUCTURED_EXAMPLES or shown
    if frame_rules.on():
        shown = FRAME_STRUCTURED_EXAMPLES or shown
    import beat_rules

    if beat_rules.on():
        shown = _in_beats(shown)
    if not shown:
        return ""
    parts = ["\nThis is the house voice, in the shape these episodes are "
             "written in. Match its rhythm, its directness and how little it "
             "needs. Do not borrow its facts or its topics. They show the JSON "
             "object only; you must still end with all five closing lines, "
             "<<TITLE:>> through <<THREADS:>>, after it:\n"]
    for query, script in shown:
        body = json.dumps(script, ensure_ascii=False, indent=1)
        parts.append(f'<example query="{query}">\n{body}\n</example>\n')
    return "\n".join(parts)


#: The writer's one rewrite of a sentence Mclovin failed (§435). Its own
#: short call, never the episode's prompt, so the writer's instructions and
#: their length guard are untouched.
REPAIR_INSTRUCTIONS = (
    "You wrote one sentence of a spoken audio episode, and a fact check "
    "failed it. Rewrite that one sentence so it says only what the sources "
    "below say: keep a quote word for word, no longer than one sentence, and "
    "give it to the person the sources give it to, or drop the quote marks and say it in plain words; "
    "keep only numbers and dates the sources state; never name a website; "
    "never tell the listener what to do about their health, the law or "
    "their money. Keep it one spoken sentence in the same voice, no longer "
    "than it was. Reply with the sentence alone, or NONE if the sources "
    "hold no true version of it.")


def writer_system(structured: bool = False):
    """The writer's `system`, marked cacheable unless `PROMPT_CACHE=0` (§179).
    `structured`: the structured writer's (§882), its own cached block.

    The same text either way: one block holding `system_prompt()`, with a
    `cache_control` marker on it. Everything that varies per episode - the
    brief, the evidence, the question - is in the user message after it, so
    the cached prefix is byte-identical from call to call, which is the only
    condition a cache read has. Nothing about what is written changes; only
    what the ~2,500 identical tokens cost and how soon the first one is read.
    """
    text = system_prompt(structured)
    if not settings.prompt_cache:
        return text
    marker: dict = {"type": "ephemeral"}
    if str(settings.prompt_cache_ttl or "").strip() == "1h":
        marker["ttl"] = "1h"
    return [{"type": "text", "text": text, "cache_control": marker}]


@dataclass
class ScriptNotes:
    """What the model wrote that is not spoken.

    Passed in by the caller rather than kept on the generator. One generator
    serves many concurrent episodes, and per-episode state stashed on `self`
    has already caused one bug in this file; an argument cannot go stale.
    """

    #: The follow-up this listener is most likely to want next, predicted by
    #: the model from what the episode covered. Never spoken, never hinted at
    #: in the script - it exists to fill the Go Deeper suggestion.
    #: a listener would ask for. Empty when the model did not name one.
    thread: str = ""
    #: The episode's other loose ends (`<<THREADS:>>`, §710), each a narrower
    #: request than the episode, none the same as `thread` or circling back.
    threads: tuple = ()
    #: What retrieval did, when a backend retrieved: sources, seconds, cost,
    #: packet size. Written to and never read back by the writing path -
    #: instrumentation must not be able to change what a listener hears - and
    #: surfaced so a researched episode can be costed and its sources judged.
    #: Empty dict on the `claude` backend, where nothing was retrieved.
    research: dict = dataclasses.field(default_factory=dict)
    #: What this episode consumed, accumulated across every model call it
    #: makes. Mutable and shared deliberately: a researched episode makes
    #: three - the brief, the searching call on the `claude` backend, and the
    #: writing call - and all of them must land in the same total. A per-call
    #: copy would report research as free.
    usage: metering.Usage = dataclasses.field(default_factory=metering.Usage)

    # --- how long what this episode says stays true -----------------------
    #
    # **Here rather than on the plan, and that is not tidiness.** The caller
    # holds the *unprepared* plan: `stream_sentences` rebinds it
    # (`plan = await self.prepare(plan, notes)`). So `plan.brief` and `plan.live`
    # are `None` at the moment the pipeline writes to the cache, and always
    # would be. `ScriptNotes` is the channel that already crosses that
    # boundary - it is how `thread` and `research` get back - so the cache
    # policy rides home the same way. PROBLEMS.md §89.

    #: The event status *evidence* established, from `live_facts`. Never set
    #: from EI, and empty when no live provider answered.
    live_status: str = ""
    #: Whether the listener asked for a result. EI's honest reading of the
    #: request; see `episode_intelligence.Brief.outcome_dependent`.
    outcome_dependent: bool = False
    #: How fresh the evidence had to be, in days. 0 means evergreen.
    recency_days: int = 0
    #: Which live-fact domain EI put the request in ("sports", ...), or "".
    #: A sports result that is not final is never current (`cache.ttl_for`).
    live_domain: str = ""
    #: EI's reading of what is being asked (`Brief.intent`). With the domain,
    #: says whether this is a sports score or game update (`cache.ttl_for`).
    intent: str = ""
    #: When the information this episode is written from was sourced - the
    #: moment retrieval and the live lookup both answered (§143). Stored
    #: beside the script, shown on replay surfaces, and the clock its
    #: current window runs from. 0 until `prepare` has run.
    sourced_at: float = 0.0
    #: What the live lookup actually did, for the log and `/api/health`. One of
    #: `live_facts.LiveLookup.outcome`, or "" when nothing was asked.
    live_outcome: str = ""
    #: Who this episode's facts came from - `provenance.Provenance`. Read back
    #: by the pipeline, cached beside the script and shown in the app. FAM
    #: already collected all of this and discarded it; see `provenance.py`.
    provenance: object = None
    #: The cache key this episode is being generated under, or "".
    #:
    #: Set by the pipeline, and used for exactly one thing: publishing sources
    #: to `live_captions` the moment they are known rather than when the
    #: finished script is cached. On the retrieval path the evidence packet is
    #: built *before the first sentence*, so the difference is the sources
    #: panel appearing while the episode plays instead of after it ends.
    caption_key: str = ""
    #: Which agents may work on this episode (`agents.netenyahu.EpisodeRun`),
    #: set by the pipeline as the episode starts (§350), or by `understand`
    #: for an episode written ahead of the tap (§369). `netenyahu.OFF` while
    #: `AGENTS=0`. No agent reads it yet.
    agents: object = None
    #: The brief `prepare` settled, for the voice's register (§792).
    register_brief: object = None
    #: The brief whose framing is still on its way (§603), so a listener
    #: who leaves before `prepare` finishes takes the call with them.
    pending_brief: object = None
    #: Set by `prepare` (§603): it will await the framing before the writer.
    framing_later: bool = False
    #: C3P0's `ResearchPlan` for this episode (§370): built in code from the
    #: brief and the code routes once the contextualizer works on it. None
    #: otherwise. Nothing reads it yet.
    research_plan: object = None
    #: Sonic's history packet (`handoffs.ArchivePacket`, oldest first) and
    #: which lookup he chose and why (§403), for Shakespeare and the audit.
    #: None while he does not work on the episode.
    archive_packet: object = None
    archive_lookup: object = None
    #: Nando's placement at the request (`agents.categorizer.Placement`,
    #: §371), and what he settled on after the writer
    #: (`categorizer.settle`), for the cache and the audit. None when he did
    #: not work on the episode.
    category_placement: object = None
    category_settled: object = None
    #: What an edition writer already knows the episode is about
    #: (`categorizer.Prior`, §372) - the Trending story's category. None
    #: everywhere else, where `categorizer.prior_for` reads it from the tap.
    category_prior: object = None
    #: The prior the placement started from (`categorizer.Prior`, §501),
    #: whatever supplied it, kept for the audit: which solid source - a
    #: tile, a bank topic, a DailyFAM subject, an edition - filed the
    #: episode, so the answer key can grade that source. None when Nando
    #: did not work on the episode.
    category_prior_seen: object = None
    #: Whether Nando's own call was already made ahead of the tap, where the
    #: brief was built (§501), answered or not: never made twice.
    category_ahead_asked: bool = False
    #: The teams this episode means (`team_resolver.Resolution`, §1028):
    #: read from the request, then from its headlines for what was open, and
    #: kept beside the script. `team_identity` is what every later
    #: stage asks it through (§1029).
    teams: list = dataclasses.field(default_factory=list)
    #: Where Nando filed it before a name still open moved it to its sport
    #: (§1029), for `team_identity.file_again` once the articles say whose.
    filed_before_teams: str = ""
    #: The reading taken for an older client that cannot ask (§426): C3P0's
    #: likeliest, "" otherwise. Such an episode is kept but never current,
    #: so a client that can ask is never served the guess under the plain key.
    reading_assumed: str = ""
    #: Public figures only (§431): whether the reference look knew the person
    #: C3P0 said the request is about ("known", "unknown", "unchecked"), and
    #: the name it asked about. "" when he said nothing of the kind.
    public_check: str = ""
    public_name: str = ""
    #: Nando's tie call, running beside the brief (§375), or None. Read once
    #: at placement and never waited for.
    category_tie_task: object = None
    #: Nando's candidate nodes for this request, listed once (§375, §376)
    #: for both the brief's call and the tie call. None until listed.
    category_candidates: object = None
    #: C3P0's title, when he worked on the brief and it passed the code's
    #: checks (§375): the episode's title (decided item 1), which the
    #: writer's `<<TITLE:>>` does not replace.
    c3p0_title: str = ""
    #: The episode's own title, off the model's trailing marker line. Empty
    #: when it did not write one, and every caller falls back to the question -
    #: which is what all of them showed before this existed.
    title: str = ""
    #: One sentence on what the episode is, off `<<SUMMARY:>>`. Empty when the
    #: model did not write one, and the resume card then draws no second line.
    summary: str = ""
    #: Sentences `OpeningGuard` held back before they could be spoken. Kept
    #: rather than only logged: this is a prompt rule failing, and a prompt
    #: rule that fails silently is how the Dodgers opener survived a system
    #: prompt that already banned it. `write.py` prints these. PROBLEMS.md §94.
    meta_openings: tuple = ()
    #: Sentences `score_guard.ScoreGuard` removed before they were spoken
    #: (§259): a score, period or result the scoreboard did not vouch for.
    #: Each is a prompt rule failing; `write.py` prints them. Entries that
    #: start "reworded, kept:" were spoken, with another sport's word for a
    #: part of the game put right (§880).
    score_drops: tuple = ()
    #: Every sentence the score check removed or altered, as a record
    #: (`ScoreGuard.decisions`, D11 S0.1): kept on the quality row so what
    #: it does can be counted and labelled (`tools/score_check_report.py`).
    score_check: tuple = ()
    #: How many sentences were spoken before a hand-over's second call took
    #: over (§456, §836), or None when there was none (§880).
    handover_after: Optional[int] = None
    #: Sentences `figure_guard.FigureGuard` removed: a market figure the
    #: material did not state (§269).
    figure_drops: tuple = ()
    #: Mclovin's sentence checks on this episode (§435), when he worked on
    #: it: `{"rows": [...], "repaired": [...], "dropped": [...]}`, filled in
    #: place as the script is written. None otherwise.
    supervisor: object = None
    #: What kind of thing the episode is, off `<<CATEGORY:>>` (§189), as the
    #: writer worded it. Resolved against the category tree only where it is
    #: read, so a tree that grows later can still place an older episode.
    category: str = ""
    #: The `(name, respelling)` pairs the writer put on `<<SAY:>>` lines
    #: (§165). Already in the shared lexicon by the time this is read;
    #: carried here so `write.py` can print them beside the script.
    pronunciations: tuple = ()
    #: The episode's `EpisodeMarks`, when the pipeline is timing it, so the
    #: steps *before* the writing call - the brief, the live lookup, the
    #: retrieval - are marked on the same clock as everything after it. They
    #: used to be one invisible span inside `claude_ttft`, which made "where
    #: did 45 seconds go" unanswerable from a production log. Written to and
    #: never read back: instrumentation must not change what is heard.
    marks: object = None
    #: True on a prefetch warm (§265 review): `prepare` then routes nothing
    #: in code. Prefetch never asks a live provider - a warmed live fact is
    #: stale by the tap (PROBLEMS.md §89) - and a brief that named no domain
    #: reached no provider before code could route one.
    prefetch: bool = False
    #: True when nobody is waiting on this brief - prefetch and the DailyFAM
    #: and Trending editions (§268) - so it may take
    #: `EI_AHEAD_TIMEOUT_SECONDS` rather than the search path's 8 s. A
    #: prefetch warm counts as ahead whether or not this is set.
    ahead: bool = False
    #: Whoever asked writes nothing when the answer is a result, so the brief
    #: may stop after the call that says so (§1039). Ahead of the tap only.
    stop_on_result: bool = False
    #: Its place in the edition's `claude_batch.Lane` (a `Seat`), when the
    #: edition's briefs are bought at half price (§1040). None everywhere a listener or prefetch asks.
    brief_lane: object = None
    #: True for an episode one of the two editions writes (Trending,
    #: DailyFAM): its writer is `EDITION_WRITER_MODEL` when that is set
    #: (`writer_for`, §269).
    edition: bool = False
    #: Which arm of decided item 37's two weeks this episode is in
    #: (`EDITOR_TRIAL`, §454): "with" (Shakespeare planned it), "with_unplanned"
    #: (he was asked and gave no plan), "without" (left out by the trial), or
    #: "" when no trial ran. Kept on its quality row for the comparison.
    editor_arm: str = ""
    #: What came of Shakespeare's plan on searchFAM (`EDITOR_TANDEM`, §456):
    #: "handed_over" (the writer wrote the rest from it), "late" (not in by
    #: `EDITOR_TANDEM_WAIT_SECONDS`), "no_plan" (in, empty), "short" (the episode
    #: ended before the hand-over point), "over_budget" (the writer ran past
    #: its budget first), "second_failed" (the second call failed before
    #: speaking; the first finished), or "" (he did
    #: not run in tandem).
    editor_tandem: str = ""
    #: What the history archive keeps once this episode is cached (§308):
    #: `{"subject": ..., "findings": [history_archive.Finding, ...]}`, set by
    #: `research` from the winning packet. None when nothing was retrieved.
    #: `prepare` adds `"live"`: the live providers' final results, market
    #: states and player reports (`history_archive.live_records`, §313).
    #: Read only by `history_archive.after_episode`; never by a prompt.
    archive: object = None
    #: What the episode's quality is judged against (§309), set when the
    #: script is finished: the evidence the writer read (the cut when there
    #: was one), the brief's story shape, the word budget and the writer that
    #: answered. In memory only; `episode_quality.note` keeps what it needs.
    written_from: str = ""
    structure: str = ""
    word_budget: int = 0
    #: Content-driven length (rule:content-driven-length): the log fields,
    #: the selected and held beats, the checks that fired and the repair -
    #: kept with the episode's quality row (`episode_quality.note`).
    length: dict | None = None
    #: The `episode_length.LengthPlan` the writer wrote from, for the checks
    #: after it (`settle_length`). In memory only.
    length_plan: object = None
    #: A structured script's reader (`structured_script.StructuredStream`,
    #: §882): its sections and what it cut, for the one revision written
    #: ahead. In memory only.
    structured_stream: object = None
    #: A piece of the script's JSON was kept from the voice (§1005): the
    #: episode is heard once and never kept.
    structure_leaked: bool = False
    #: The plan that script was written from, its packets on it (§990): a
    #: caller that streamed holds the one from before the research. In
    #: memory only.
    structured_plan: object = None
    #: The prepared plan the writer wrote from - its evidence and live data -
    #: so a repaired script is guarded exactly as the first one was. In
    #: memory only.
    length_source_plan: object = None
    #: How the planner beside a tap's writer went: handed_over, late,
    #: no_plan, short, over_budget, second_failed. "" ahead of the tap.
    length_tandem: str = ""
    writer_model: str = ""
    #: The effort the writer was asked for, beside its model (§711).
    writer_effort: str = ""
    #: The tap's reader and request (§903), for the continuation of an
    #: episode that came out short or without its close. In memory only.
    writer_reader: object = None
    writer_request: object = None
    #: Why the continuation ran ("no close", "short"), and how many words it
    #: added; "" when it did not (§903).
    continued: str = ""
    continued_words: int = 0
    #: Why this finished script may not be kept - "" when it may (§903,
    #: `incomplete_reason`; or about the wrong team, §1030). Every store
    #: reads it before `put`.
    incomplete: str = ""
    #: What `team_gate` found and did, for the quality row; empty for almost all.
    team_gate: dict = dataclasses.field(default_factory=dict)


async def _live_by(task, plan, domain: str, began: float):
    """The live lookup's plan, once the evidence is in: waited for until the
    lookup's own ceiling from when it began (`live_facts.budget_seconds`),
    then abandoned as a timeout the writer is told about (§265)."""
    if not domain:
        # Nothing to ask: the lookup returns at once with no answer.
        return await task
    ceiling = live_facts.budget_seconds(domain)
    wait = max(0.0, began + ceiling - time.monotonic())
    try:
        return await asyncio.wait_for(asyncio.shield(task), wait) \
            if not task.done() else task.result()
    except asyncio.TimeoutError:
        task.cancel()
        log.info("live facts: %s still asking when the evidence was in; "
                 "writing without it", domain or "lookup")
        return dataclasses.replace(plan, live=live_facts.LiveLookup(
            domain, live_facts.TIMEOUT,
            detail="still asking when the evidence was in",
            attempts=[("lookup", live_facts.TIMEOUT,
                       "still asking when the evidence was in")]))


async def _players_by(task, began: float):
    """The player report, once the evidence is in: waited for until its own
    clock from when it began (`live_facts.players_budget_seconds`), then
    dropped - a report that is late is an episode written without one."""
    wait = max(0.0, began + live_facts.players_budget_seconds() - time.monotonic())
    try:
        plan = await asyncio.wait_for(asyncio.shield(task), wait) \
            if not task.done() else task.result()
    except asyncio.TimeoutError:
        task.cancel()
        log.info("player report: still asking when the evidence was in; "
                 "writing without it")
        return None
    return plan.players



def _agent_runs(notes, role: str) -> bool:
    """Whether Netenyahu let `role` work on this episode (§350). False with
    no notes, no answer, or `AGENTS=0`."""
    runs = getattr(getattr(notes, "agents", None), "runs", None)
    return bool(runs(role)) if callable(runs) else False

async def _nando_decides_ahead(plan: "EpisodePlan", notes) -> "EpisodePlan":
    """Nando's own call ahead of the tap, awaited because nobody waits
    (§379), kept on the brief as `category_pick` (§501).

    Asked under exactly the conditions `prepare` asks it ahead: Nando works
    on the episode, C3P0 neither picked nor called the request ambiguous,
    nothing solid files it, there are candidates, and no name in it means
    two things that nothing decided (never a guess, §426). Never raises: a
    failure leaves the brief as it was, and the writer's category stands.
    """
    brief = plan.brief
    if (brief is None or getattr(brief, "degraded", False)
            or getattr(brief, "stopped", False)     # never written (§1039)
            or getattr(brief, "category_pick", "")
            or not _agent_runs(notes, "categorizer")):
        return plan
    try:
        from agents import categorizer

        said = getattr(brief, "contextualized", None) or {}
        if said.get("ambiguous") or said.get("node"):
            return plan
        # An edition drops a story whose answer is a result before it is
        # written (`trending_bank._start`): his call would buy nothing.
        if getattr(notes, "edition", False) and getattr(brief, "outcome_dependent", False):
            return plan
        field = categorizer.provider_field(plan.query)
        prior = categorizer.prior_for(plan.query, plan.context, notes)
        placed = categorizer.place(brief, plan.query, field, prior, "")
        if placed.node or placed.ambiguous or not placed.candidates:
            return plan
        # Asked once ahead of the tap, whatever he answers: `prepare` never
        # asks again on these notes, even after "none" or a failure.
        if notes is not None:
            notes.category_ahead_asked = True
        pick = await categorizer.ask_tie(plan.query, placed.candidates, notes,
                                         ahead=True)
        if not pick:
            return plan
        return dataclasses.replace(plan, brief=dataclasses.replace(brief, category_pick=pick))
    except Exception:  # noqa: BLE001 - a filing is never worth an episode
        log.warning("nando could not decide ahead of the tap for %r", plan.query,
                    exc_info=True)
        return plan


class ReadingNeeded(Exception):
    """A name in the request means two things and the listener has not said
    which (decided item 15; c3p0.md always 2, §426). Raised after the brief
    and before any plugin or Sonic is asked, so nothing is searched for the
    wrong thing. `/api/audio` answers it with the readings; an edition or a
    prefetch leaves the episode unwritten until somebody taps it."""

    def __init__(self, readings, likeliest: str = "", teams=()):
        self.readings = tuple(readings)
        self.likeliest = likeliest
        #: The request's teams where the name is a team's (§1032), so the app
        #: can put the ones this listener follows first.
        self.teams = tuple(teams or ())
        super().__init__("Which one do you mean? " + " or ".join(self.readings))


class PrivatePerson(research_mod.NoEvidence):
    """The request is about a person FAM cannot find in a public role
    (decided item 16; c3p0.md never 6; every-agent.md never 9; §431): no
    episode. A `NoEvidence`, so every path that already declines an episode
    for want of evidence - `/api/audio`'s 503 and refund, the editions'
    `no_evidence`, prefetch's skip - declines this one the same way. The
    sentence names nobody: it is logged and shown, and the person is private."""

    MESSAGE = ("FAM only makes episodes about public figures, and couldn't find "
               "this person on Wikipedia or Wikidata or named in news reporting, "
               "so there's no episode about them.")

    def __init__(self):
        super().__init__(self.MESSAGE)


class NoScoreboard(research_mod.NoEvidence):
    """A finished game's card asked how it ended, and the scoreboard could
    not say, twice (§903). A `NoEvidence`, so `/api/audio` answers 503 with
    this sentence and refunds, before a word - never an episode about a
    result with its score, its winner and its close taken out by the score
    guard, which is the one a listener heard stop at 0:20."""

    MESSAGE = ("We can't confirm how this game ended right now, so there's no "
               "episode about it yet. Try again in a few minutes.")

    def __init__(self):
        super().__init__(self.MESSAGE)


def _scoreboard_final(plan) -> bool:
    """Whether the plan's live lookup is a sports scoreboard that says final."""
    live = getattr(plan, "live", None)
    facts = getattr(live, "facts", None)
    return bool(live is not None
                and getattr(live, "outcome", "") == live_facts.FACTS
                and str(getattr(live, "domain", "") or "") == "sports"
                and getattr(facts, "status", "") == live_facts.FINAL)


def _swept_final(plan):
    """A `LiveLookup` built from the sweep's final line for this game's card
    (§903), or None: "The Buffalo Bills beat the Green Bay Packers 40 to
    37." in the shape `ScoreGuard` reads, status final. Code, never a model:
    the line is the provider's own row (`balldontlie_scores.live_line`)."""
    try:
        import balldontlie_scores

        card = balldontlie_scores.score_card(getattr(plan, "game_line", "") or "")
        if card.get("state") != "final":
            return None
        home, away = card.get("home") or "", card.get("away") or ""
        hs, as_ = card.get("home_score"), card.get("away_score")
        if not home or not away or hs is None or as_ is None:
            return None
        hs, as_ = int(hs), int(as_)
        if hs == as_:
            line = f"{home} and {away} drew {hs} to {as_}."
        elif hs > as_:
            line = f"{home} beat {away} {hs} to {as_}."
        else:
            line = f"{away} beat {home} {as_} to {hs}."
        read = float(getattr(plan, "game_read_at", 0.0) or 0.0)
        from datetime import datetime, timezone

        facts = live_facts.LiveFacts(
            domain="sports", source="balldontlie (sweep)",
            as_of=datetime.fromtimestamp(read or time.time(), timezone.utc),
            facts=[line], status=live_facts.FINAL)
        return live_facts.LiveLookup(domain="sports", outcome=live_facts.FACTS,
                                     facts=facts, detail="the sweep's final")
    except Exception:  # noqa: BLE001 - no line, no fallback
        log.warning("could not read the sweep's final", exc_info=True)
        return None


async def _public_look(plan: "EpisodePlan", notes) -> None:
    """Before anything is searched (§431): when C3P0 says the request is
    about a private person, ask whether Wikidata knows the name. Notes
    `public_check` as "known", "unknown" or "unchecked" and the name in
    `public_name`; never raises, never refuses - the refusal waits for the
    search, since reporting naming them in a public role also makes them
    public (c3p0.md never 6)."""
    if notes is None or plan.brief is None or not _agent_runs(notes, "contextualizer"):
        return
    said = getattr(plan.brief, "contextualized", None) or {}
    name = " ".join(str(said.get("entity") or "").split())
    if not said.get("private_person") or not name:
        return
    from agents import contextualizer
    import wikimedia

    try:
        status = await asyncio.wait_for(
            asyncio.get_running_loop().run_in_executor(
                wikimedia.EXECUTOR, wikimedia.known, name),
            timeout=float(settings.wikipedia_timeout_seconds) + 1.0)
    except Exception:  # noqa: BLE001 - a look that did not answer establishes nothing
        status = "unchecked"
    notes.public_check, notes.public_name = status, name
    contextualizer._count(f"private_{status}")


def _named_in_reporting(name: str, evidence: str) -> bool:
    """Whether the retrieved reporting names this person in full. The
    packet holds only dated, graded articles (and the archive's earlier
    reporting); a full name found there is reporting naming them."""
    import wikimedia

    target = wikimedia.normalise(name)
    return bool(target) and f" {target} " in f" {wikimedia.normalise(evidence)} "


def _refuse_private(plan: "EpisodePlan", notes) -> None:
    """After the search (§431): raises `PrivatePerson` when Wikidata did not
    know the name and the reporting does not name them either."""
    if getattr(notes, "public_check", "") != "unknown":
        return
    from agents import contextualizer

    if _named_in_reporting(getattr(notes, "public_name", ""), plan.evidence or ""):
        contextualizer._count("private_named_in_reporting")
        return
    contextualizer._count("private_refused")
    # Logged without the name: the person is private (every-agent.md never 4).
    log.info("no episode: the request is about a person FAM cannot find in a "
             "public role (%d-character request)", len(plan.query))
    raise PrivatePerson()


def ambiguous_readings(plan: "EpisodePlan", notes) -> tuple:
    """`(readings, likeliest)` when C3P0 said a name in this request means two
    things and nobody has chosen; `((), "")` otherwise. Read from his answer
    on the brief, only while he works on the episode - so with him off this
    is always empty."""
    if getattr(plan, "reading", "") or plan.brief is None:
        return (), ""
    if not _agent_runs(notes, "contextualizer"):
        return (), ""
    said = getattr(plan.brief, "contextualized", None) or {}
    readings = tuple(r for r in (said.get("readings") or ()) if str(r).strip())
    if not said.get("ambiguous") or len(readings) < 2:
        return (), ""
    return readings, str(said.get("likeliest") or "").strip()


def _settle_reading(plan: "EpisodePlan", notes) -> "EpisodePlan":
    """Stop to ask, or take the likeliest reading, when C3P0 said a name is
    ambiguous (§426). Raises `ReadingNeeded` for a client that can ask and
    for anything written ahead of the tap (c3p0.md always 2: "leave it
    unwritten until someone taps it"); an older client gets C3P0's likeliest
    reading, told to the writer, and the episode is never current under the
    plain key. Unchanged when nothing is ambiguous or C3P0 is off."""
    readings, likeliest = ambiguous_readings(plan, notes)
    if not readings:
        return plan
    from agents import contextualizer

    ahead = bool(getattr(notes, "ahead", False) or getattr(notes, "prefetch", False))
    if ahead or plan.ask_reading or not likeliest:
        if ahead:
            contextualizer._count("reading_unwritten")
        elif plan.ask_reading:
            contextualizer._count("reading_asked")
            key = getattr(notes, "caption_key", "")
            if key:
                live_captions.publish_readings(key, readings, likeliest)
        else:
            # An older client and no likeliest: nothing to take but a guess,
            # so it is written as before, broader, with nothing chosen.
            contextualizer._count("reading_none_likely")
            return plan
        log.info("reading needed for %r: %s", plan.query, " / ".join(readings))
        raise ReadingNeeded(readings, likeliest)
    contextualizer._count("reading_assumed")
    brief = copy.copy(plan.brief)
    brief.reading = likeliest
    notes.reading_assumed = likeliest
    return dataclasses.replace(plan, brief=brief)


def _ask_which_team(plan: "EpisodePlan", notes) -> None:
    """Stop to ask when a typed question names a team that nothing in it
    settles ("Bears win", §1032): the same `ReadingNeeded` as any other name
    that means two things, found in code. Only for a client that can ask and
    a question somebody typed; everything else is searched as it was said and
    settled by its articles (§1028)."""
    if not plan.ask_team or plan.reading or notes is None:
        return
    import team_follows
    import team_identity

    found = getattr(notes, "teams", None) or ()
    readings = team_follows.readings(plan.query, found)
    if not readings:
        return
    team_identity.SINCE_BOOT["asked"] += 1
    key = getattr(notes, "caption_key", "")
    if key:
        live_captions.publish_readings(key, readings, "")
    log.info("teams: which one is asked for %r: %s", plan.query, " / ".join(readings))
    raise ReadingNeeded(readings, teams=found)


def _mark(notes: "ScriptNotes | None", name: str) -> None:
    """Record one pre-writing stage on the episode's clock, if it has one."""
    marks = getattr(notes, "marks", None)
    if marks is not None:
        marks.mark(name)


def extract_thread(text: str) -> str:
    """Pull the predicted follow-up out of the model's trailing marker line."""
    match = _NEXT_MARKER.search(text)
    if not match:
        return ""
    thread = re.sub(r"\s+", " ", match.group(1)).strip(" .\"'")
    return content_filter.scrub(thread[:160])


def extract_threads(text: str, *heard: str) -> tuple:
    """The episode's other loose ends, off its `<<THREADS:>>` line (§710).

    Each is cleaned as the NEXT line is; one that circles back to anything in
    `heard` (the request, the briefing it follows, the NEXT line) or repeats
    another is left out, and at most `MAX_THREADS` are kept. () when the
    writer wrote no such line.
    """
    match = _THREADS_MARKER.search(text or "")
    if not match:
        return ()
    out: list[str] = []
    for part in re.split(r"\s*[|;]\s*", match.group(1)):
        line = content_filter.scrub(re.sub(r"\s+", " ", part).strip(" .\"'")[:160])
        if len(line.split()) < 2:
            continue
        if circles_back(line, *heard, *out):
            continue
        out.append(line)
        if len(out) >= MAX_THREADS:
            break
    return tuple(out)


def names_unsaid(line: str, said: str) -> list:
    """The names in a follow-up line that `said` never names (§710).

    A name is a word with a capital, or a code mixing letters and digits
    (WASP-17). Left alone, because a script says them another way or they
    name nothing: the first word, unless it has a capital past its first
    letter ("Explaining how ..." is a verb, "NIRSpec" a name); digits
    (scripts spell numbers out, so "1990s" is "nineteen nineties"); and any
    part under three letters ("U.S.", "Dr."). A possessive 's is ignored, a
    hyphenated name is said when each part is, and a part is said when a
    word of `said` is it or begins with it ("Fed" for "Federal"). Any case.
    [] when every name is in `said`, which is what a NEXT or THREADS line
    must be: the way down from what the episode said, never a name it did
    not give.
    """
    words = set(re.findall(r"[a-z0-9]+", (said or "").lower()))
    missing = []
    for index, raw in enumerate(re.findall(r"[A-Za-z0-9][\w'’.-]*", line or "")):
        word = re.sub(r"['’]s$", "", raw).strip("'’.-")
        if not word:
            continue
        coded = any(c.isdigit() for c in word) and any(c.isalpha() for c in word)
        if not (word[0].isupper() or coded):
            continue
        if index == 0 and not coded and not any(c.isupper() for c in word[1:]):
            continue
        parts = [re.sub(r"[0-9]", "", p) for p in re.split(r"[^A-Za-z0-9]+", word.lower())]
        parts = [p for p in parts if len(p) >= 3]
        if any(not (p in words or any(w.startswith(p) for w in words)) for p in parts):
            missing.append(word)
    return missing


def settle_ways_down(lines: str, written: str, query: str = "",
                     context: str = "") -> tuple:
    """`(thread, threads)`: Go Deeper's lines out of `lines` (the writer's
    trailing `<<NEXT:>>` and `<<THREADS:>>`, or the same lines filled in
    afterwards, §807), each held to what the episode said.

    A line that only leads back to this request or the briefing it follows
    is not offered (§693): the tap would write the same ground again and
    offer it back, round and round. None is the NEXT line again (§710). None
    names what the episode never said (§710, the eval: a Panama episode that
    never mentioned John Stevens offered "John Stevens's sanitation
    campaign", and the follow-up opened by correcting its own request). When
    the NEXT line is dropped, the first clean thread leads.
    """
    thread = extract_thread(lines)
    if thread and circles_back(thread, query, context):
        log.info("dropping a <<NEXT>> line that leads back to what "
                 "was heard: %r", thread)
        thread = ""
    threads = extract_threads(lines, query, context, thread)
    said = " ".join((re.sub(r"<<[^<>]*>>", " ", written or ""), query, context))
    if thread and names_unsaid(thread, said):
        log.warning("dropping a <<NEXT>> line naming what the episode "
                    "never said: %r", thread)
        thread = ""
    threads = tuple(t for t in threads if not names_unsaid(t, said))
    if not thread and threads:
        thread, threads = threads[0], threads[1:]
    return thread, threads


#: Words that say nothing about which subject a follow-up is on.
_THREAD_SMALL = frozenset(
    "a an and are as at be behind bigger but by did do does for from had has "
    "have how in into is it its more of on or s story than that the their "
    "there this to was were what whats when where whether which who why will "
    "with would".split())


def _thread_words(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower().replace("'", ""))
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w
            for w in words if w not in _THREAD_SMALL}


def circles_back(thread: str, *heard: str) -> bool:
    """Whether a predicted follow-up only leads back to what was just heard.

    A tester's Go Deeper offered "the episode that I just watched in an
    endless cycle": an episode's `<<NEXT:>>` line named the request it had
    itself answered, or the briefing it followed, so the tap wrote the same
    ground again and that episode offered it back. `heard` is each thing the
    listener already has - the request, and the title a follow-up follows.
    True when the thread's subject words are (nearly) all in one of them:
    nothing new is named, so it is no thread at all.
    """
    mine = _thread_words(thread)
    if not mine:
        return False
    for prior in heard:
        theirs = _thread_words(prior)
        if not theirs:
            continue
        shared = len(mine & theirs)
        # "All its words are in there" says little of a long prior - a
        # mix's edition prompt names a dozen subjects, and a thread on one
        # of them is a real thread - so that test is for priors of the
        # thread's own size.
        contained = (shared / len(mine) >= 0.8
                     and len(theirs) <= 3 * len(mine))
        if contained or shared / len(mine | theirs) >= 0.6:
            return True
    return False


def extract_title(text: str) -> str:
    """Pull the episode's own title out of its trailing marker line.

    What this replaces: the typed question, shown as the title. Somebody who
    asked "what happened with the fed yesterday" got an episode called *What
    Happened With The Fed Yesterday* - their own words handed back with capital
    letters, which tells them nothing they did not just type and reads as an
    echo rather than as a thing they now have.

    Written by the model on the same kind of line as `<<NEXT:>>`, so it costs
    nothing: no second call, no latency in front of the first word. Empty when
    the model did not write one, and callers fall back to the question, which
    is exactly what they did before.
    """
    match = _TITLE_MARKER.search(text)
    if not match:
        return ""
    title = re.sub(r"\s+", " ", match.group(1)).strip(" .\"'")
    # A model asked for a title occasionally writes a sentence. Trimmed rather
    # than rejected: most of a good title is still better than the question.
    return content_filter.scrub(title[:80])


def extract_category(text: str) -> str:
    """The writer's `<<CATEGORY:>>` words, or "" when it wrote none (§189).

    Scrubbed like the title and summary beside it (§209): it is shown to
    nobody, but it is stored, resolved and logged, and it was the one marker
    that skipped the filter. Words with nothing a category could be made of
    (no letters at all) are "" rather than stored."""
    match = _CATEGORY_MARKER.search(text)
    if not match:
        return ""
    words = re.sub(r"\s+", " ", match.group(1)).strip(" .\"'")[:60]
    if not re.search(r"[a-z]", words, re.I):
        return ""
    return content_filter.scrub(words)


def extract_summary(text: str) -> str:
    """Pull the one-sentence summary out of its trailing marker line.

    The same shape as `extract_title`, and the same bargain: it costs no call
    and no latency, and when the model wrote none the caller shows nothing
    rather than a sentence FAM made up about an episode it did not read.
    """
    match = _SUMMARY_MARKER.search(text)
    if not match:
        return ""
    summary = re.sub(r"\s+", " ", match.group(1)).strip(" \"'")
    if summary and summary[-1] not in ".!?":
        summary += "."
    return content_filter.scrub(summary[:200])


#: How long a forecast (§211) may arrive after the evidence before the episode
#: is written without it. It runs beside retrieval; this is the most it may
#: add in front of the first word.
FORECAST_GRACE_SECONDS = 0.25


@dataclass
class EpisodePlan:
    """The length contract for one episode."""

    query: str
    minutes: int
    target_seconds: int
    word_budget: int
    sections: list[str]
    #: What the listener has already heard, for a "go deeper" follow-up.
    context: str = ""
    #: Look up live sources. Costs 10-25s before the first word, so it is off
    #: unless the listener asked for something that genuinely needs today's facts.
    search: bool = False
    #: Replay only. A cache miss must fail rather than generate - Explore shows
    #: other people's finished episodes and must never spend a model call, so
    #: the guarantee lives in the pipeline rather than in the interface's good
    #: intentions.
    cached_only: bool = False
    #: Documents, photos and links the listener attached. An episode built on
    #: these is theirs alone: `pipeline` refuses to cache it, so it never
    #: reaches Explore or another listener.
    attachments: tuple = ()
    #: Retrieved evidence for a researched episode, as the packet the search
    #: built. Empty when nothing was found; the writing call never carries a
    #: search tool either way (§135).
    #:
    #: Last on purpose. This class is built positionally below, so a field
    #: inserted anywhere earlier silently shifts every argument after it -
    #: which is exactly what adding this one did the first time, turning
    #: `cached_only` into `evidence` and `attachments` into `cached_only`.
    #: The constructor is keyword-based now, and this stays last anyway.
    evidence: str = ""
    #: What FAM EI worked out before anything was retrieved - intent, subject,
    #: why-now, story shape, depth, temporal cautions. `None` when EI did not
    #: run (EPISODE_INTELLIGENCE=0, or a brief that failed), and
    #: `build_prompt` then writes exactly the prompt it wrote before EI
    #: existed. See `episode_intelligence.Brief`.
    brief: object = None
    #: A live state with a timestamp, when the question turned on one and a
    #: source could answer it - a score, a price. Outranks `evidence`, because
    #: an index reports articles about the world and this reports the world.
    #: See `live_facts.LiveFacts`.
    live: object = None
    #: What the brief asked the evidence to establish and the packet does not
    #: appear to contain. Named to the writer rather than silently absent: the
    #: alternative is a gap filled from month-old memory and delivered in the
    #: same confident voice as the researched half.
    thin_on: tuple = ()
    #: What earlier editions of this same daily episode were called, newest
    #: first - filled for a DailyFAM prompt by
    #: `daily_edition.with_earlier_editions`.
    #: A daily episode that asks for "a new one" cannot keep that promise
    #: without being told what the old ones were (the 24/09 bug). **Never in
    #: the cache key**: it describes yesterday, not what today's episode is,
    #: and `key_for` reads named fields only, so it is invisible there.
    covered: tuple = ()
    #: A heard episode to replay by its identity (`cache.episode_id`, §173) -
    #: the listening history. Implies replay-only: the pipeline plays exactly
    #: that episode, current or not, or refuses; it never writes one. **Never
    #: in the cache key**: it names a stored episode, it does not change what
    #: an episode is.
    episode: str = ""
    #: What the episode a Go Deeper follows actually said - its script, read
    #: from the cache by `app._heard_before` - so the follow-up can be made
    #: of what that one did not say instead of the same ground reworded
    #: ("not going deeper, just rephrasing"). "" when it could not be found:
    #: the follow-up is then written from the title alone, as it always was.
    #: **Never in the cache key**: `context` already names the episode this
    #: follows, and this is that episode's own words.
    heard: str = ""
    #: The web addresses the episode a Go Deeper follows was written from
    #: (its stored provenance, read by `app._heard_before`, §710). The
    #: follow-up's search puts these last (`research.put_seen_last`), so its
    #: packet is made of what that episode never read - new material, not
    #: the same articles told again. **Never in the cache key**, as `heard`
    #: is not.
    heard_sources: tuple = ()
    #: What the local ladder found, when the brief names a town (§194): a
    #: `local_news.LocalResult` - which rung answered, whether the town
    #: itself had nothing, and the weather there. **Never in the cache
    #: key**: it is derived from the request, not part of it.
    local: object = None
    #: What prediction markets expect, when the answer turns on an outcome
    #: (§211): a `live_facts.LiveLookup` from `live_facts.forecast`, or None.
    #: Beside `live`, never in its place - a scoreboard says what happened, a
    #: market only what people expect - and never evidence of an outcome.
    #: **Never in the cache key**: it is derived from the request.
    forecast: object = None
    #: A player's or a team's report (§275): season figures and the league's
    #: injury report, from `live_facts.players`. Beside `live`, never in its
    #: place - a season average is not the state of tonight's game. **Never
    #: in the cache key**: it is derived from the request.
    players: object = None
    #: The packet as the writer reads it when the evidence cut ran (§270,
    #: `evidence_digest`): the sources' own sentences, fewer of them. ""
    #: means the writer reads `evidence` whole. Only the writer's prompt
    #: reads this - the score and figure checks, the pronunciations and every
    #: other reader keep `evidence`. **Never in the cache key**, as
    #: `EI_SPLIT` is not: a setting that shapes how an episode is prepared.
    evidence_digest: str = ""
    #: Shakespeare's plan for the writer (§437, `agents.editor.writer_block`):
    #: what to open on, each part's purpose and the sources' own sentences
    #: under it, what to land on. "" when he did not plan this episode - then
    #: the prompt is byte for byte what it was. Never in the cache key: how
    #: an episode is prepared, like `evidence_digest`.
    editor_outline: str = ""
    #: Which team is which, in the writer's words (`team_identity.block`,
    #: §1029). "" where no name in the episode could be mistaken.
    teams: str = ""
    #: The reading the listener chose when a name means two things (decided
    #: item 15, §426): "Manchester United" for "how did United do". It is
    #: also written into `query` ("how did United do (Manchester United)",
    #: `app._validated_plan`), which is how the key and every surface that
    #: names an episode by its question carry it (§432); here it tells the
    #: brief and the writer which thing was meant. "" when never asked.
    reading: str = ""
    #: The client can ask the listener which reading they mean (`ask_reading=1`
    #: on `/api/audio`): an ambiguous brief then stops before anything is
    #: searched (`ReadingNeeded`). An older client never sends it and gets
    #: the likeliest reading instead ([old-clients]). Never in the key.
    ask_reading: bool = False
    #: And the question is one somebody typed - a search or a Go Deeper -
    #: so a team name it leaves open is asked about too (§1032). A tile's
    #: words are FAM's own and are never put back to the listener.
    ask_team: bool = False
    #: Content-driven length (rule:content-driven-length): "" or "legacy" -
    #: the plan is exactly what it was - for searchFAM, Go Deeper and every
    #: caller that does not set it; "content_driven" for a browse episode
    #: (`episode_length.mode_for`). Never in the cache key: a browse episode
    #: keeps its `BROWSE_MINUTES` key, so a tile, an edition and a tap still
    #: find each other.
    length_mode: str = ""
    #: Which kind of browse episode ("myfam", "dailyfam", "trending",
    #: "startup", "push"): its floor and ceiling, and its log line.
    length_kind: str = ""
    #: The editor's decision and its word budget (`episode_length.LengthPlan`),
    #: once `length_planner` has made it. None: the writer gets the legacy
    #: length lines. Never in the cache key.
    length_plan: object = None
    #: The writer answers in JSON - angle, lede, nut graf, body points, body,
    #: close - read as it streams by `structured_script.StructuredStream`
    #: inside `_ScriptReader`, which holds the sentence limits and the word
    #: cap (PROBLEMS.md §882). Set by `episode_length.apply_mode` for a
    #: myFAM or DailyFAM kind; never for searchFAM or Go Deeper. Never in
    #: the cache key.
    structured: bool = False
    #: Where the game a game card's tap asks about stands on the scoreboard
    #: at the tap (§859): "scheduled", "live" or "final", and its start
    #: (epoch seconds, 0 unknown). Set by `/api/audio` for a
    #: `topics.GAME_TILE_PREFIX` id only; decides how long the episode
    #: stays current (`cache.game_ttl`). Never in the cache key: the phase
    #: is already in the question's words (`topics.game_query`).
    game_state: str = ""
    game_starts_at: float = 0.0
    #: The sweep's own line for a finished game's card ("Final · Bills
    #: 40–37 Packers", `balldontlie_scores.live_line`) and when it was read
    #: (§903): the scoreboard the episode is written from when the tap's own
    #: lookup cannot say the game is over. Never in the key.
    game_line: str = ""
    game_read_at: float = 0.0

    @property
    def images(self) -> list:
        return [a for a in self.attachments if getattr(a, "kind", "") == "image"]

    @property
    def readable(self) -> list:
        """Attachments that arrive as text in the prompt rather than as pixels."""
        return [a for a in self.attachments if getattr(a, "kind", "") != "image"]

    @property
    def body_budget(self) -> int:
        return max(30, self.word_budget)

    @property
    def min_words(self) -> int:
        return int(self.word_budget * 0.94)

    @property
    def max_words(self) -> int:
        return int(self.word_budget * 1.06)


def now_line() -> str:
    """The current date and time, so the script can anchor itself.

    Without this the model has no idea what "this morning" means and cannot
    tell a listener whether it is describing something current or stale.

    **On the listener's clock** (`listener_clock`, the owner's 10.1 packet).
    It was the server's, which is UTC: a game that ended at 8:30pm in
    California was "last night" by the time anybody there asked about it.
    """
    import listener_clock

    return listener_clock.now_line()


def plan_episode(
    query: str, minutes: int, context: str = "", search: bool | None = None,
    cached_only: bool = False, attachments: tuple = (),
) -> EpisodePlan:
    """Map a duration in minutes onto a concrete writing brief."""
    minutes = max(settings.min_minutes, min(settings.max_minutes, as_minutes(minutes)))
    target_seconds = int(round(minutes * 60))
    word_budget = int(round(minutes * settings.target_wpm))

    # How much story this much time can hold. Not a template to fill - a note
    # on scope, so the model picks something it can actually resolve rather
    # than starting something too big and padding or truncating it.
    if minutes <= 2:
        sections = ["one question, answered fully - the answer, what explains "
                    "it and the particulars that make it stick"]
    elif minutes <= 4:
        sections = ["one question, with the turn that makes it interesting"]
    elif minutes <= 7:
        sections = ["a question that turns two or three times before it resolves"]
    else:
        sections = ["the full arc, including how it came to be this way"]

    # Every episode is researched. An explicit search=1/0 on the request still
    # wins - that is what opt-out means - and `SEARCH_MODE` can still be set to
    # `auto` or `never`, but neither is production: see config.search_mode for
    # why the question no longer gets a vote.
    if search is None:
        mode = getattr(settings, "search_mode", "always")
        if mode == "always":
            use_search = True
            log.info("SEARCH yes  %r - every episode is researched", query)
        elif mode == "never":
            use_search = False
            log.info("SEARCH no   %r - SEARCH_MODE=never", query)
        else:
            reason = research_reason(query)
            use_search = bool(reason)
            # Said in both directions. Only the "yes" was logged, so the state
            # this project was actually stuck in - never researching anything,
            # because an omitted request parameter arrived as an explicit
            # "no" - produced no output at all. A decision that is silent when
            # it goes one way cannot be checked by watching.
            if use_search:
                log.info("SEARCH yes  %r - SEARCH_MODE=auto: %s", query, reason)
            else:
                log.info("SEARCH no   %r - SEARCH_MODE=auto: nothing in it reads "
                         "as time-sensitive; answering from what the model knows",
                         query)
    else:
        use_search = bool(search)
        log.info("SEARCH %-3s %r - the request asked for it explicitly",
                 "yes" if use_search else "no", query)
    # Keywords, not positions. Ten positional arguments is a landmine: adding
    # a field in the middle shifts everything after it and the result is a
    # plan that looks plausible and is wrong in a different place each time.
    return EpisodePlan(
        query=query,
        minutes=minutes,
        target_seconds=target_seconds,
        word_budget=word_budget,
        sections=sections,
        context=context,
        search=use_search,
        cached_only=cached_only,
        attachments=tuple(attachments or ()),
    )


def build_local_block(plan: EpisodePlan) -> str:
    """What the writer is told about a local question's evidence (§194).

    Empty for every other episode. The three cases differ in what the
    evidence is *about*, which is the thing the writer must not blur: town
    news is the town's, county news is the county's and never the town's,
    and when there is neither the episode is the weather and nothing else.
    """
    local = getattr(plan, "local", None)
    if local is None or getattr(local, "place", None) is None:
        return ""
    import local_news

    place = local.place
    town = place.name
    county = place.county_label or "the surrounding area"
    if not local.gap:
        return f"""
This is a question about {town}. The evidence below comes from outlets that
cover {town}, or from stories that name it. It is what was found, not all
that is happening there: never say something is not happening in {town}
because it is not below (§320). Stay on {town}. It is fine for the episode
to be shorter than the time allows: end when the material ends rather than
padding it.
"""
    has_weather = getattr(local, "weather", None) is not None
    county_news = local.scope == "county" and bool(plan.evidence)
    unrelated = bool(getattr(local, "unrelated", False))
    said = local_news.gap_line(place, weather=has_weather,
                               county_news=county_news, unrelated=unrelated)
    # What the search did not find, said the way the gap line says it (§320).
    missed = (f"no recent news reports out of {town} about this" if unrelated
              else f"no recent news reports out of {town} itself")
    weather_step = (f"first the weather in {town} from the weather block "
                    "below, then " if has_weather else "")
    if county_news:
        return f"""
This is a question about {town}, and our search found {missed}.
The listener has ALREADY HEARD this sentence, spoken before your first word:

"{said}"

Do not repeat it, rephrase it or apologise for it. Continue straight on from
it: {weather_step}the nearest news, which is about {county}, not about {town}.
Say which town or area each story is about, and **never present any of it as
news from {town}**. It is fine for the episode to be short: end when the
material ends.
"""
    return f"""
This is a question about {town}, and our search found no recent news reports
out of {town} or {county}{" about this" if unrelated else ""}. The listener
has ALREADY HEARD this sentence, spoken before your first word:

"{said}"

Do not repeat it, rephrase it or apologise for it. Give the weather in {town}
from the weather block below, and then stop. You have no news about {town}
and none may be supplied from memory. A short episode is the right one here.
"""


def stories_vocabulary(text: str, town: str = "") -> list:
    """`stories.writer_vocabulary`, imported where it is used: `stories`
    reaches the composer's client, which this module has no need of at
    import time. Never raises."""
    try:
        import stories

        return stories.writer_vocabulary(text, town=town)
    except Exception:  # noqa: BLE001 - a hint, never a reason to fail a script
        return []


def length_blocks(plan: EpisodePlan, budget: int) -> tuple:
    """`(length, finish, time)`: the writer's three length passages.

    For every legacy plan - searchFAM, Go Deeper, and a browse episode whose
    planner failed - these are the passages the prompt always held, word for
    word (`tests/fixtures/legacy_prompts.json`). A content-driven plan gets
    the editor's beats and a budget the material produced instead
    (rule:content-driven-length), and no fixed duration anywhere."""
    mode = getattr(plan, "length_mode", "") or ""
    if getattr(plan, "structured", False):
        return structured_length_blocks(plan)
    if getattr(plan, "length_plan", None) is not None or mode == "content_driven_open":
        return content_length_blocks(plan)
    length = (f"You have about {plan.minutes} minute"
              f"{'s' if plan.minutes != 1 else ''} - roughly\n"
              f"{budget} words. That is room for {plan.sections[0]}."
              + selected_structure(budget))
    finish = ("Finish when the answer is finished. Land on the most concrete thing you have\n"
              "and stop. Do not tease what you are not covering, do not end on a question, and\n"
              "do not summarise what they just heard.")
    import frame_rules

    if frame_rules.on():
        finish = finish.replace("Land on the most concrete thing you have\nand stop.",
                                "Land it on the close described above\nand stop.")
    time_ = ("The time is the listener's, not a quota. If the story resolves early, stop\n"
             "there; a short piece that lands beats a long one padded out. If you catch\n"
             "yourself saying a topic is complex, or restating something, the story is over -\n"
             "end it. But resolving early is rare: a question worth asking usually fills most\n"
             "of its time with substance - the answer, what explains it, the particulars and\n"
             f"what it changes. If you are heading for well under {budget} words, look again\n"
             "at the evidence for the mechanism or the detail you skipped before you stop.\n\n")
    if settings.close_reserve and float(plan.minutes or 0) <= 2:
        # A short episode (§929, decision D3b): the browse wording - its
        # budget is normal, never a minimum to be filled.
        time_ = ("The time is the listener's, not a quota. If the story resolves early, stop\n"
                 "there; a short piece that lands beats a long one padded out. If you catch\n"
                 "yourself saying a topic is complex, or restating something, the story is over -\n"
                 f"end it. About {budget} words is normal, not a minimum.\n\n")
    return length, finish, time_


def selected_structure(budget: int) -> str:
    """The four parts of a search or Go Deeper episode (§882): the frame's
    sentence limits from the same config as a browse episode's, and a body
    that is whatever the selected length leaves - the listener chose the
    time, so the time decides the body. Plain text, never the JSON a browse
    writer answers in: nothing here may cost the first word a moment."""
    try:
        import episode_length as L

        s = L.structure("search")
    except Exception:  # noqa: BLE001 - a broken config is the old passage
        log.warning("could not read the structure; the old length passage",
                    exc_info=True)
        return ""
    lede, nut, close = s.lede, s.nut_graf, s.close
    body = max(0, int(budget) - s.typical_frame_words)
    import ear_rules

    # Said where the part is described (§980): a tap has no rewrite, and none
    # of the first six searches kept it when it was only a general rule.
    short = (f", one of them {ear_rules.SHORT_WORDS} words or fewer"
             if ear_rules.on() else "")
    import frame_rules

    opens = ("the subject\n  and what has happened, in particulars. No greeting.")
    lands = (f"- the close, {_sentences(close.min_sentences, close.max_sentences)}"
             f"{short}: the most\n  concrete thing you have. No recap.")
    if frame_rules.on():
        opens = (f"at most {frame_rules.LEDE_WORDS} words,\n  "
                 f"{frame_rules.lede_field()}.\n  A question is answered in the "
                 "first sentence. No greeting.")
        lands = f"- the close{short.replace('them', 'its two sentences')}. {the_close('search')}"
    return f"""

Build it in four parts, in this order, without naming them:
- the lede, {_sentences(lede.min_sentences, lede.max_sentences)}{short}: {opens}
- the nut graf, {_sentences(nut.min_sentences, nut.max_sentences)}{short}: why it
  matters now.
- the body: the rest of the time, about {body} words, in short paragraphs, the
  most important first.
{lands}
No sentence over {s.max_sentence_words} words. {_the_ceiling(budget)}{_ear_reminder()}"""


def _the_ceiling(budget: int) -> str:
    """What happens at the selected length, said as the code does it: with
    the close kept (§929, rule:close-is-kept) the body is cut from the bottom
    and the close is always spoken; off, the clock stops the voice."""
    if not settings.close_reserve:
        return "The time is a ceiling: the\nvoice stops at it."
    return (f"Put a blank line between the parts.\nPast {int(budget)} words the body is "
            "cut from the bottom; the close is always\nspoken, so it must lean only on "
            "the lede and the nut graf.")


#: The shape of a content-driven episode (the owner, 2026-12-09): one
#: sentence in, the beats, two sentences out. Never a duration.
CONTENT_OPENING = """\
How this episode is built:

Open with one sentence that tells the listener what this is about today - the
subject and what has happened, in particulars. No greeting, no show name, no
"today we look at". Then the beats. Then the close, and nothing after it.
""" + CLOSE_DEFINITION

#: The opening of a tap whose plan is still being made (§880): it is spoken
#: before the rest is decided and can never be taken back, so it says only
#: what is settled. The Warriors-Nuggets episode opened on a comeback that
#: never happened, and the half written from the plan corrected it aloud.
CONTENT_OPEN_SETTLED = """\
Your first sentences are spoken before the rest of this episode is planned,
and nothing spoken can be taken back. So open only on what is settled: the
outcome or development the material states plainly - for a game, the result
exactly as a live block gives it. Say nothing yet about how it unfolded (who
led and when, whether it was close, a turning point) unless the live block or
a source published after the event states it. Call a game's parts by the word
the live block uses."""

#: A followed playlist topic's daily top five (PROBLEMS.md §877, the owner:
#: "the top 5 stories in that topic ... 1 minute and 30 seconds total ...
#: briefly cover all five").
def roundup_how() -> str:
    """The top five's instructions (§877), its limits rendered from
    `episode_length.structure()` and its close the one definition (§930,
    P4.4), never restated by hand."""
    import episode_length as L

    try:
        low, high = L.structure(L.ROUNDUP).paragraph_sentences
        told = _sentences(max(2, int(low)), int(high))
    except Exception:  # noqa: BLE001 - the wording it always had
        told = "2 to 3 sentences"
    return ("This is the listener's daily top five: up to five of the most important\n"
            "stories in this subject from the last 24 hours, most important first, each\n"
            "told briefly - what happened, the one particular that makes it real, and why\n"
            f"it matters - in {told}, then on to the next. Every story\n"
            "gets its turn; none takes the others' time. Move between them with a turn of\n"
            "phrase, never a number or a countdown. Fewer than five in the material: tell\n"
            f"what there is, and stop. {the_sentence_limit(L.ROUNDUP)}\n"
            f"{the_close(L.ROUNDUP)}")


def the_close(kind: str = "search") -> str:
    """The one definition of the close (§930, P4.1, rule:one-contract), said
    the same to every writer: the search and Go Deeper prompt, the browse
    writer, the top five, the tandem's second call and the continuation. Its
    sentence count is `episode_length.structure(kind).close`'s; with
    `STORY_FRAME` on it is `frame_rules`' two that pay off the lede (§1011),
    for every kind but the top five."""
    import frame_rules

    if frame_rules.on() and frame_rules.applies_to(kind):
        return (f"The close is {frame_rules.CLOSE_SENTENCES} sentences: "
                f"{frame_rules.close_what()}")
    try:
        import episode_length as L

        close = L.structure(kind or "search").close
        count = _sentences(close.min_sentences, close.max_sentences)
    except Exception:  # noqa: BLE001
        count = "1 to 2 sentences"
    return f"The close is {count}: {CLOSE_WHAT}"


def the_sentence_limit(kind: str = "search") -> str:
    """No sentence over the structure's word limit (§930)."""
    try:
        import episode_length as L

        return f"No sentence over {int(L.structure(kind or 'search').max_sentence_words)} words."
    except Exception:  # noqa: BLE001
        return "No sentence over 25 words."

CONTENT_HOW = """\
How to spend the words:
- Give every beat its room: what happened, the one concrete detail that makes
  it real, and why it matters to this listener.
- Write for the ear. One idea per sentence. Short sentences.
- At most one or two numbers per sentence, in digits. Round them ("about 4%")
  unless the precision is the point.
- """ + ATTRIBUTION + """
- Transitions should connect beats, not announce them.
- When the last beat has landed, write the close and stop.

Never:
- Repeat something already said. The close says what it adds up to; it never
  lists the beats again.
- Add generic significance: "this could have major implications", "only time
  will tell", "it remains to be seen", "stay tuned", "in today's fast-paced
  world", "this is a developing story" (unless that fact changes what the
  listener should do).
- Speculate beyond what the sources say.
- Add beats or facts that aren't in the material.
- Squeeze. If a beat feels tight, say less about the lower-priority beats.
  Never rush the lead."""


def _ear_reminder(kind: str = "search") -> str:
    """The ear rules the writer kept least, said again beside the parts they
    bind (§980). "" while it is off."""
    import ear_rules

    return "\n\n" + ear_rules.reminder(kind) if ear_rules.on() else ""


def _most_numbers() -> str:
    import ear_rules

    return "One number" if ear_rules.on() else "One or two numbers"


def _content_for_the_ear(text: str, kind: str) -> str:
    """The plain-text writer's length passage with the switched-on counts in
    place of the old ones (§980). The passage itself while it is off."""
    import ear_rules

    if not ear_rules.on():
        return text
    return (text.replace(CLOSE_DEFINITION, the_close(kind))
            .replace("At most one or two numbers per sentence",
                     "At most one number per sentence")
            + "\n\n" + ear_rules.reminder(kind))


def _sentences(low: int, high: int) -> str:
    return f"{low} sentence" if low == high == 1 else (
        f"{low} to {high} sentences" if low != high else f"{low} sentences")


def structured_length_blocks(plan: EpisodePlan) -> tuple:
    """The length passages of a structured episode (§882): one JSON object,
    angle first, every limit a number from `episode_length_config.json`, so
    the prompt and the code that holds it can never disagree. The editor's
    beats, when the ahead planner made them, are candidates for the points."""
    import episode_length as L

    s = L.structure(getattr(plan, "length_kind", "") or "")
    lede, nut, close = s.lede, s.nut_graf, s.close
    low, high = s.paragraph_sentences
    candidates = ""
    import beat_rules
    import structured_script

    _tagged = structured_script.tagged()
    in_beats = beat_rules.on() and beat_rules.applies_to(s.kind)
    lp = getattr(plan, "length_plan", None)
    if lp is not None and getattr(lp, "selected_beats", None):
        lines = "\n".join(f"- {beat.summary} (why it matters: "
                          f"{beat.why_it_matters})" for beat in lp.selected_beats)
        thin = (" The material is thin today: say what there is and stop."
                if lp.status == L.STATUS_INSUFFICIENT else "")
        candidates = ("\n\nAn editor has read the material and suggests these "
                      "points, most important first. They are candidates: put "
                      "each through the test for " + (beat_rules.field() if in_beats else "points" if _tagged else "body_points") + ", and keep this order "
                      f"unless the material says otherwise.{thin}\n{lines}")
        if getattr(lp, "angle", ""):
            candidates += f"\nThe editor's through-line: {lp.angle}"
    if _tagged:
        # Tagged sections (§930, P4.8): nothing is escaped, so a quotation
        # mark is text. The same limits, from the same config.
        head = """Write it in these six tagged sections, in exactly this order. Nothing
comes before them except any <<SAY:>> lines, every one before <angle>, and
after </close> come only the five closing lines. Plain text inside every
section: no markdown, nothing escaped - quotation marks are just text.

<angle>...</angle>
<lede>...</lede>
<nut>...</nut>
<points>the first point; the second; the third</points>
<body>
<p>One point.</p>
<p>The next point.</p>
</body>
<close>...</close>
"""
        names = {"lede": "lede", "nut_graf": "nut", "body_points": "points",
                 "body": "body", "close": "close", "angle": "angle"}
    else:
        head = """Write it as one JSON object, these six fields in exactly this order. Nothing
comes before it except any <<SAY:>> lines, and after it come only the five
closing lines. Plain text in every string: no markdown, and \\" for a quote mark.

{"angle": "...", "lede": "...", "nut_graf": "...", "body_points": ["..."], "body": ["...", "..."], "close": "..."}
"""
        names = {k: k for k in ("lede", "nut_graf", "body_points", "body", "close", "angle")}
    if in_beats:
        planned, names["body_points"] = names["body_points"], beat_rules.field()
        head = head.replace(f'"{planned}"', '"beats"').replace(f"{planned}>", "beats>")
    import frame_rules

    opens = """The
  subject and what has happened, in particulars. No greeting, no show name, no
  "today we look at"."""
    asked_words = lede.max_words
    lands = f"""{_sentences(close.min_sentences, close.max_sentences)}, at most {close.max_words} words. A last
  concrete detail, or a next step already scheduled - a date, a vote, a game -
  said as a fact. It leans only on the lede and nut graf, never on a body
  paragraph. No recap, no summary, no prediction, no question, and no fact or
  figure already said: a close that repeats the lede is a recap."""
    if frame_rules.on():
        # A promise and its payoff (§1011): the line above is what taught the
        # writer to stop on a side fact.
        asked_words = frame_rules.LEDE_WORDS
        what = frame_rules.lede_field()
        opens = (f"{what[0].upper()}{what[1:]}. No greeting, no show "
                 'name, no "today we\n  look at".')
        lands = f"at most {close.max_words} words in all. {the_close(s.kind)}"
    angle = """one sentence, never spoken. What this episode is about today and why
  this listener would care. Decide it first; everything after it serves it."""
    why = """Why it
  matters now: the context that makes the lede land."""
    points = """never spoken. The points the body will make, most important
  first. Keep a point only if a smart friend who follows this would be annoyed
  not to hear it. Drop the rest before you write the body."""
    middle = f"""paragraphs of {low} to {high} sentences, one point each, most to least
  important. Each stands alone, so any paragraph can be cut from the bottom
  without breaking what comes after it. Aim for about {s.body_target_words}
  words in all, never more than {s.body_max_words}. A thin body is fine: on a
  quiet day one paragraph, or none, is the right answer. Each paragraph adds
  something not yet said: never retell the lede or the nut graf, never give a
  fact, name or figure a second time."""
    one_idea, normal = "one idea", s.target_words
    if in_beats:
        one_idea, normal = "one idea with what links it", beat_rules.EPISODE_WORDS
        angle, why = beat_rules.angle_what(), beat_rules.nut_what()
        points = beat_rules.beats_what(names["body"])
        middle = beat_rules.body_what(low, high)
    body = f"""How this episode is built:

{head}
- {names["angle"]}: {angle}
- {names["lede"]}: {_sentences(lede.min_sentences, lede.max_sentences)}, at most {asked_words} words. {opens}
- {names["nut_graf"]}: {_sentences(nut.min_sentences, nut.max_sentences)}, at most {nut.max_words} words. {why}
- {names["body_points"]}: {points}
- {names["body"]}: {middle}
- {names["close"]}: {lands}

Length: about {normal} words for the whole episode is normal, not a
minimum. When in doubt, shorter: an episode under that is a success. Past
{s.script_cap_words} words the body is cut from the bottom.

Every sentence: at most {s.max_sentence_words} words, {one_idea}, active voice,
written for the ear. {_most_numbers()} at most, rounded unless the precision
is the point. {ATTRIBUTION} Never speculate beyond the sources or add
anything that is not in the material. When there is more than fits, leave out
the least important points whole - never squeeze them into denser
sentences.{_ear_reminder(s.kind)}{candidates}"""
    finish = ("Do not tease what you are not covering and do not end on a "
              "question.")
    return body, finish, ""


def content_length_blocks(plan: EpisodePlan) -> tuple:
    """The length passages of a content-driven episode. With the editor's
    plan: its beats in order, its through-line and the budget the beats
    produced. Without one yet (`content_driven_open`, the opening of a tap
    whose planner is still working): the same bar to choose beats by, and
    what each costs. Never a fixed duration."""
    import episode_length as L

    cfg = L.config()
    kind = getattr(plan, "length_kind", "") or ""
    limits = L.limits_for(kind, cfg)
    band = int(round(float(cfg["thresholds"]["writer_band"]) * 100))
    lp = getattr(plan, "length_plan", None)
    if lp is not None:
        lines = []
        for n, beat in enumerate(lp.selected_beats, 1):
            lead = " (the lead)" if n == 1 else ""
            lines.append(f"{n}. {beat.summary}{lead}\n"
                         f"   Why it matters: {beat.why_it_matters}\n"
                         f"   Room: {beat.size}")
        beats = "\n".join(lines)
        if lp.status == L.STATUS_INSUFFICIENT:
            length = (f"Length: about {lp.budget_words} words. The material is thin "
                      "today, and this is what it supports. Say what there is, "
                      "fully, and stop: do not stretch it toward any length, and "
                      "add nothing that is not in the material.")
        else:
            length = (f"Length: about {lp.budget_words} words. This number comes "
                      "from the material: it's what these beats need in order to "
                      f"land when heard. Stay within roughly {band}% of it; don't "
                      "chase it exactly. Never go below "
                      f"{lp.floor_words} or above {lp.ceiling_words} words.")
        if kind == L.ROUNDUP:
            body = (f"{CONTENT_OPENING}\n\n{roundup_how()}\n\nThe editor has "
                    "picked today's stories. Cover each of these, in this order, "
                    f"in two or three sentences:\n{beats}\n\n{length}"
                    f"\n\n{CONTENT_HOW}")
        else:
            body = (f"{CONTENT_OPENING}\n\nThe editor has decided what is worth "
                    "telling. Cover these beats, in this order (where the brief or "
                    "an outline above suggests a different shape, these beats "
                    f"come first):\n{beats}\n\nThrough-line: {lp.angle}\n\n{length}"
                    f"\n\n{CONTENT_HOW}")
    elif kind == L.ROUNDUP:
        story = int((cfg.get("roundup") or {}).get("story_words") or 35)
        body = (f"{CONTENT_OPENING}\n\n{roundup_how()}\n\n{CONTENT_OPEN_SETTLED}"
                "\n\nDecide first which "
                "stories they are, from the material above, most important "
                f"first. Each needs about {story} words. Never below "
                f"{limits.floor_words} or above {limits.ceiling_words} words, "
                "unless the material holds fewer stories - then tell fewer, "
                f"and stop.\n\n{CONTENT_HOW}")
    else:
        costs = cfg["beat_word_costs"]
        body = (f"{CONTENT_OPENING}\n\n{CONTENT_OPEN_SETTLED}\n\nDecide first what is worth telling. A "
                "beat is a development, a result, a decision, a number that means "
                "something, or a concrete upcoming event, from the material above - "
                "one a smart friend who follows this would be annoyed not to hear. "
                "Lead with the most important; one beat is a valid answer on a "
                "quiet day. A beat needs about "
                f"{costs['short']} words when it is one clean fact and why it "
                f"matters, {costs['standard']} for what happened, the concrete "
                f"detail and why it matters, {costs['complex']} when it needs a "
                "line of setup. Your length is what your beats need, with the "
                "opening sentence and the close: never below "
                f"{limits.floor_words} or above {limits.ceiling_words} words. If "
                "there is more than fits, leave out the least important beats "
                f"whole.\n\n{CONTENT_HOW}")
    finish = ("Do not tease what you are not covering and do not end on a "
              "question.")
    return _content_for_the_ear(body, kind), finish, ""


#: Which session a markets episode reports (§882): the most recent one the
#: material reports a close for, by its day, with no word on why it is the
#: latest - the writer twice named a session it had no close for.
MARKET_SESSIONS = """
Trading days: report the most recent session the material gives a close for,
by its day ("On Thursday the Dow fell..."). Never say which session is the
latest or why, never mention that markets are closed, and never name a
session whose close the material does not give.
"""


def _is_markets_episode(plan: EpisodePlan) -> bool:
    """A markets episode: the live route or scoreboard says so, or the
    question is about the market or a price. Never raises."""
    try:
        import figure_guard
        import live_route

        if figure_guard._is_markets(plan):
            return True
        text = f"{plan.query} {getattr(plan.brief, 'subject', '') or ''}"
        return bool(live_route.MARKET_WORDS.search(text)
                    or re.search(r"\b(?:stock\s+market|the\s+markets?|wall\s+street|"
                                 r"s&p|dow)\b", text, re.I))
    except Exception:  # noqa: BLE001
        return False


#: Where an injury report goes in a sports episode (the owner, 2026-12-11:
#: "it always starts with who is injured and what injuries they have, it
#: should briefly mention that at the end but not say it unless a major
#: player is out"). Rule: sports-injuries-last.
SPORTS_INJURIES = """
Injuries: never open with the injury report, and never list it. Mention an
injury only when a major player - a side's leading player by the figures
above, or one the sources single out as central - is out or doubtful, and
then in one short sentence near the end: who, and the team's listed status.
Otherwise leave injuries out.
"""


#: Words that make a question a sports one without a team named: leagues,
#: sports, and what is only said of them (§882, the Eagles episode with no
#: scoreboard read as not sports).
_SPORTS_WORDS = re.compile(
    r"\b(nfl|nba|wnba|mlb|nhl|mls|ncaa|premier league|champions league|la liga|"
    r"serie a|bundesliga|formula 1|f1|nascar|pga|atp|wta|ufc|super bowl|"
    r"world series|stanley cup|playoffs?|mvp|quarterback|touchdowns?|"
    r"football|baseball|basketball|hockey|soccer|tennis|golf|cricket|rugby|"
    r"curling|boxing)\b", re.I)


def _is_sports(plan: EpisodePlan) -> bool:
    """Whether this is a sports episode: the brief's live domain or sports
    structure, a player report, a sports scoreboard, a roster team or a
    league or sport named in the question or the brief's subject, or a sports
    category. Never raises."""
    try:
        brief = plan.brief
        if str(getattr(brief, "live_domain", "") or "") == "sports":
            return True
        if str(getattr(brief, "structure", "") or "").startswith("sports"):
            return True
        if plan.players is not None:
            return True
        live = plan.live
        if live is not None and str(getattr(live, "domain", "") or "") == "sports":
            return True
        text = f"{plan.query} {getattr(brief, 'subject', '') or ''}"
        import live_route

        if live_route.teams_in(text) or _SPORTS_WORDS.search(text):
            return True
        return episode_facet(plan) == "sports"
    except Exception:  # noqa: BLE001
        return False


def build_prompt(plan: EpisodePlan) -> str:
    budget = plan.body_budget
    attached = ""
    if plan.readable or plan.images:
        blocks = "\n\n".join(a.as_prompt_block() for a in plan.readable)
        photos = len(plan.images)
        photo_line = ""
        if photos:
            photo_line = (
                f"\nThe listener also attached {photos} image"
                f"{'s' if photos != 1 else ''}, which you can see. Read "
                "what is actually in them.\n"
            )
        attached = f"""
The listener attached this themselves. It is the material they want the episode
built on, so it outranks anything you recall on the subject - where the two
disagree, theirs is the subject and you should say plainly that it differs from
what is generally reported. Do not pad with background they did not ask for,
and do not claim anything about a document beyond what is in it.

{blocks}
{photo_line}"""

    evidence = ""
    if plan.evidence:
        thin = ""
        if plan.thin_on:
            # **What this block may and may not conclude**, which is the whole
            # of it and which it got wrong for as long as it existed. It used
            # to say "say plainly that that part is not yet reported", and
            # "not reported" is a claim about the world made from a fact about
            # one search. On a volatile thing the two nearly coincide. On a
            # settled one they do not coincide at all: FAM told a listener that
            # next week's fixture "hasn't been pinned down" when the schedule
            # had been public since May, and ended the episode on it - which
            # also broke three separate rules in the system prompt about not
            # narrating sourcing and not ending on an open thread.
            # PROBLEMS.md §88.
            thin = (
                "\nOne search did not turn up much on: "
                + "; ".join(plan.thin_on)
                + ". That is a fact about the search, not about the world, and "
                "the two come apart differently depending on what it is.\n"
                "- If it is something that **changes** - a result, a score, a "
                "current figure, who is in charge today - then a search that "
                "missed it is real evidence it is not settled yet. Do not "
                "supply it from memory: what you remember is months old and "
                "arrives in the same confident voice as the researched half, "
                "and a listener cannot tell the two apart. Say the short true "
                "thing in passing and keep going. **Whether something is "
                "happening or exists at all** - an event, a show, a closure - "
                "is never established by a search that missed it: never say "
                "it is not happening (§320).\n"
                "- If it is something **already settled** - a scheduled date, a "
                "fixture, a rule, a figure that was fixed some time ago - then "
                "the search missing it proves nothing, because nobody has "
                "written a news story about a thing that has not changed. Use "
                "what you know. If you are not sure enough to say it plainly, "
                "leave it out of the episode entirely.\n"
                "- Either way, **never announce the gap**. Do not say it is not "
                "reported, not confirmed, not available, or worth checking "
                "later. Do not narrate what you did or did not find, and never "
                "end the episode on one of these - the last line is the "
                "strongest thing you have, and a missing fact is never it.\n")
        reference = ""
        if research_mod.TIER_LABELS["reference"] in plan.evidence:
            # §278: the encyclopedia entry, and what it may be used for.
            reference = (
                "\nA source marked as a reference encyclopedia is background: "
                "use it for settled facts - who someone is, when they were "
                "born, what an organisation is - and take anything that "
                "changes from the dated sources, which win wherever the two "
                "differ. Never repeat its sentences word for word; say it in "
                "your own words.\n")
        if research_mod.TIER_LABELS["archive"] in plan.evidence:
            # §308: the archive's recall, and what it may be used for.
            reference += (
                "\nA source marked as earlier reporting from FAM's archive is "
                "history: what was reported then, on the date it carries. Use "
                "it for how this came to be - what happened before, what was "
                "said at the time - and say when, plainly. It is never how "
                "things stand now: anything current comes from the other "
                "sources, which win wherever the two differ.\n")
        evidence = f"""
Someone has already searched the web for this and pulled out the passages
below. They are your source for anything current: read them and use what they
actually say. Do not claim anything they do not support, and do not pretend to
have looked anything else up.

The listener has never seen these passages and does not know they exist. They
are what you know, told as the story, in your own words and in the order the
story needs - never one source after another, never their sentences repeated,
and never a word about them: not "the information I received", "the sources
say", "that is not in what I was given", "the latest we have".

Each one carries when it was published and who published it. **Use both.** The
publication date is how you know whether something happened last night or last
week - work it out from the date given, never from how recent the writing
sounds. Where sources disagree on a fact, the better-sourced and more recent
one wins and is the only one you say - never both, and never the argument.

Where they contradict what you recall, they win and you say so plainly and in
passing - "that figure has since moved to X" - and carry on. Never stretch a
source to cover something it does not say. Where they are silent on part of the
question, be strict about what that permits: something that **changes** - a
result, a score, a figure that moves - is never supplied from memory. Something
long settled may be.

Never read a source's title, number, date or URL aloud. This is someone
listening, not reading a citation list - the dates are for your reasoning, not
for the script.
{reference}{thin}
<evidence>
{plan.evidence_digest or plan.evidence}
</evidence>
{plan.editor_outline}"""

    # A live state outranks everything, so it goes in front of the evidence it
    # outranks - the instructions that follow refer to it as already read.
    # One block, every outcome. `LiveLookup.as_prompt_block` renders facts
    # when there are facts and says exactly which way it came up empty when
    # there are not - "no provider", "provider failed", "no such game" and
    # "too old to be current" are four different things to tell a writer, and
    # `Optional[LiveFacts]` told it the same nothing for all of them.
    live = ""
    if plan.live is not None:
        try:
            # A game the dated reporting states as decided may be told as
            # that day's result (D11, S4.2), decided in code from the
            # evidence - the same test the score check applies.
            live = plan.live.as_prompt_block(
                finished=score_guard.reported_finished(plan))
        except Exception:  # noqa: BLE001 - a bad fact source must not stop an episode
            log.warning("a live-facts block could not be rendered; continuing "
                        "without it", exc_info=True)
            live = ""
    # A player's or a team's report (§275), after the scoreboard: its own
    # block, its own rules, and only a found one is rendered.
    if plan.players is not None:
        try:
            live += plan.players.as_prompt_block()
        except Exception:  # noqa: BLE001
            log.warning("a player report could not be rendered; continuing "
                        "without it", exc_info=True)
    # Injuries last, and only a major player's (§882): on any sports episode.
    if _is_sports(plan):
        live += SPORTS_INJURIES
    if _is_markets_episode(plan):
        live += MARKET_SESSIONS
    # A market forecast (§211), after the live state it never outranks. Its
    # own block says the articles win; only a found forecast is rendered.
    if plan.forecast is not None:
        try:
            live += plan.forecast.as_prompt_block()
        except Exception:  # noqa: BLE001
            log.warning("a forecast block could not be rendered; continuing "
                        "without it", exc_info=True)

    # What EI worked out, and the temporal discipline that depends on it.
    brief_block = ""
    if plan.brief is not None:
        try:
            brief_block = episode_intelligence.build_brief_block(
                plan.brief, plan.minutes, getattr(plan, "length_kind", "") or "search")
        except Exception:  # noqa: BLE001
            log.warning("a brief could not be rendered; writing without it",
                        exc_info=True)
            brief_block = ""

    # Stated whenever there is dated material to reason about. This is the
    # rule the blueprint's temporal table is made of, and it is worth stating
    # even though the model could in principle infer it: the failures it
    # prevents - a Wednesday game called "last night", a Sunday final whose
    # winner is named on Friday - are not failures of reasoning but of nobody
    # having said that the tense has to be derived rather than chosen.
    temporal = ""
    if plan.evidence or plan.live is not None or plan.players is not None:
        temporal = """
Time, and this is where these go wrong most often:

- Work out **when** each thing happened from the dates you were given, then say
  it in the words a person would use. "Last night" only if it was last night.
  Two days ago is "two days ago", not "last night".
- **Three states, not two: not started, under way, finished.** Decide which one
  from the evidence before you write a sentence about it. Most of these go
  wrong by skipping this step, because "finished" is the only state the usual
  shape of the story has a place for.
- **A result exists only where a source reports it as a result.** Previews,
  odds and betting lines, projected line-ups, "how to watch", "expected to",
  "will face" - those are written *before* a thing happens. A packet made only
  of them is not thin evidence of an outcome; it is evidence that there is no
  outcome yet. Read it that way.
- If something is under way, **say so and say where it stands**. What is at
  stake, what has happened so far, what is still open. That is the episode. Do
  not resolve it, do not project how it ends, and do not describe anyone's
  performance in it as settled.
- **A contradiction is information; never explain it away.** If one thing you
  believe implies a result and another source shows a standing, a record, a
  position or a table that the result would have changed, you do not have a
  result - you have something that has not finished. Take the smaller true
  reading every time. Inventing a reason the two can both be right is how a
  made-up fact gets past you.
- **When two sources disagree, this is the order, and it is not a judgement
  call.** A live state block, if you were given one, beats everything. A dated
  article beats an older dated article. Any dated article beats your own
  memory. Your own memory never establishes anything current. Where the top of
  that order is silent on something, leave it out - the one below it is not
  promoted.
- If something has not happened yet, it has no result. Do not name a winner,
  a score, a figure or an outcome for anything still to come, however
  confidently you could guess it. Talk about it in the future tense.
- An undated source cannot date anything. Do not use it to decide when.
- **An article cannot speak for a day it was written before** (§320). When
  the listener names a day and something on it - a move, a result, a
  decision - a source published before that day says nothing about it. Never
  move their date to the day an older article describes, and never tell them
  their figure "belongs to a different day" on the strength of one. Say what
  is established about their day; give an older figure only with its own
  date, as the background it is.
"""

    follow_up = ""
    if plan.context:
        follow_up = f"""
This is a FOLLOW-UP. The listener has just heard a briefing on:
<already_heard>{plan.context}</already_heard>

Treat that as known. Do not re-explain it or re-introduce the subject. Go
straight into the narrower thing they asked for and stay on it.
"""
        if getattr(plan, "heard", ""):
            follow_up += f"""
This is what that briefing said, word for word:
<already_said>
{plan.heard}
</already_said>

Every fact, figure, name and quotation in it is something they already know.
This episode is made of what is NOT in it: the next layer down - the cause
behind what it reported, the detail it passed over, what has happened since,
the part of the evidence it never used. Name something it said only in a
clause, to build on it; never tell it again in other words. If the evidence
holds nothing beyond what it said, say the little that is new and stop early.
"""
        follow_up += """
Your <<NEXT:>> line leads somewhere neither briefing has been, and so does
each <<THREADS:>> one. Never back to the one they already heard, and never
this request reworded.
"""

    # A daily episode's earlier editions. Said to the writer as well as to EI:
    # EI picks the search, but the writer picks which lesson, story or
    # development out of the evidence the episode is about, and a brief
    # warmed before this was known has no idea what came before.
    if plan.covered:
        listed = "; ".join(f'"{t}"' for t in plan.covered)
        follow_up += f"""
This is one day's edition of an episode they get every day. Earlier editions
were: {listed}.
Today's must be a different one. If it is a lesson, a tip or a story, choose
one none of those were about; if it is news, lead with what is new since
them. Never retell an earlier edition, and never mention that there were any.
"""

    # How the voice should say the hard names (§165, `pronunciation.py`).
    # Each line just before the first sentence that says the name (§270):
    # the voice needs it no sooner, and a line for a name the script reaches
    # a minute in used to be written in front of the first word - output the
    # listener waited through. `_ScriptReader.feed` takes a line out wherever
    # it lands. Names already on file - the brief's included, even when a
    # personal episode holds them rather than storing them - are listed so
    # they are not written again.
    on_file = pronunciation.known_in(
        " ".join([plan.query, getattr(plan.brief, "subject", "") or "",
                  plan.evidence or ""]))
    for item in getattr(plan.brief, "pronounce", None) or []:
        name = str(item.get("name", "") if isinstance(item, dict) else "").strip()
        if name and name not in on_file:
            on_file.append(name)
    pronounce = """Only if the script names a person, place, team or company whose spelling
does not tell an English reader how to say it, write one line per hard word,
exactly as it is spelled, respelled in plain English syllables with the
stressed one in capitals, on its own line immediately before the first
sentence that says it - before the script for a name in the opening, just
before the later sentence for one that first comes up later:

<<SAY: Sagapolutele = sah-gah-poh-loo-TEH-leh>>

The voice reads spelling and nothing else, so this is the only way it says
the name right. Never for a name any English speaker already says right,
never a guess you are unsure of, and nothing else on those lines. They are
never spoken.
"""
    if getattr(plan, "structured", False):
        # A JSON writer (§930, P4.5): one place for every SAY line, before
        # the object, never "before the sentence" inside a string.
        pronounce = pronounce.replace(
            "on its own line immediately before the first\n"
            "sentence that says it - before the script for a name in the opening, just\n"
            "before the later sentence for one that first comes up later:",
            "on its own line before the JSON object - every one of them, whichever\n"
            "sentence first says the name:")

        if structured_script.tagged():
            pronounce = pronounce.replace("before the JSON object", "before <angle>")
    if on_file:
        pronounce += ("These already have a pronunciation on file, so leave them "
                      "out: " + ", ".join(on_file) + ".\n")
    pronounce += "\n"

    local = build_local_block(plan)

    # The names FAM files episodes under (§209), from the branches this
    # question points at, so the category the writer gives is one the tree
    # can place rather than words `resolve_category` has to guess at. In this
    # user turn, never the cached system prompt: it changes as the tree grows.
    # A town's question (the brief named a place, §194) is offered the
    # local branch first (§235).
    vocabulary = stories_vocabulary(
        " ".join([plan.query, getattr(plan.brief, "subject", "") or ""]),
        town=(getattr(plan.brief, "place", "") or "") if plan.brief else "")
    categories = ""
    if vocabulary:
        categories = ("FAM files episodes under names like these. If the "
                      "most specific true one is here, use its exact words; "
                      "if none is specific enough, use your own:\n"
                      + "\n".join(vocabulary) + "\n")

    length_block, finish_block, time_block = length_blocks(plan, budget)
    return f"""Someone just asked FAM this:

<request>{plan.query}</request>

It is currently {now_line()}. Prefer the newest information the sources date. \
Anything that moves - a price, a score, a count - is said with its own time, \
as a fact about the world: "it closed Friday at ninety-five", never "the latest \
price we have".
{attached}{local}{live}{evidence}{plan.teams}{temporal}{brief_block}{follow_up}{example_hint(plan)}
{length_block}

Answer them. They asked because they wanted to know something, and by the end
they must know it well enough to say it back in their own words. That is the
job; the rest is how it arrives.

The request was typed fast and may be misspelled. A name that is nearly the
name of something real is that thing - "general automics" is General Atomics -
so talk about it by its real name, and never tell them that nothing spelled
the way they typed it exists, or mention the spelling at all.


Pick a way in. Find the specific thing - the moment, the person, the number,
the detail - that makes this worth hearing, and start there. Then keep them
moving: each thing you tell them should make the next thing matter more. By the
end they should understand it, and should have felt taken somewhere rather than
briefed.

{finish_block}

{pronounce}Then five lines after the script. Name the episode by what it turned out to be
about, never by the question you were asked - three to six words, no colon and
no question mark. Clear first, curious second: name the actual subject plainly
(the person, team, company, place or event), so nobody reading it cold wonders
what it could be about, and let the angle make them want to hear what the
episode says about it - "Why the Fed Held Rates Again", not "A Pause With
Consequences". Spell it correctly, even where the question was misspelled:

<<TITLE: at most 38 characters>>

Say in one short plain sentence what the episode is, for somebody deciding from
a list whether to come back to it - the subject and the angle, no tease, no
question, nothing the title already says:

<<SUMMARY: six to ten words, at most 52 characters>>

Name the most specific kind of thing it is about, in two to four plain words - \
"heavyweight boxing", "nutrition", "premier league football", never just \
"sport" or "news":
{categories}
<<CATEGORY: two to four words>>

And name where a listener who wants more goes down from here: the one
narrower thing this episode said only in passing that has a story of its
own - a person, a mechanism, a precedent, a number, a place - never this
subject again, never broader. Name only what the script itself named, as it
named it: never a person or fact it did not give. Write it as a headline
in sentence case, capitals only on names, that promises what the script did
not tell - "The vaccine mandate that ended Rolovich at Washington State",
not "more about Rolovich". It is shown on Go Deeper's button and becomes the
next episode's request:

<<NEXT: six to twelve words>>

Then two or three more loose ends of the same kind, each a different thing
you named without explaining, each a headline the same way, separated by " | ":

<<THREADS: six to twelve words | six to twelve words>>

Read all five off what you actually said. All five lines are stripped before
anything is spoken and the script must not hint at any of them. Nothing goes
after them.

{time_block}One last thing, and it is the thing this episode is most likely to get wrong.
**Decide the whole piece before you write the first word of it.** What the
answer actually is, which angle carries it, what the evidence above does and
does not establish, and the last line you are heading for. Then open.

Your first sentence is spoken out loud before the rest of the episode exists,
and it is the only part of this that cannot be repaired by what comes after -
someone who does not recognise their own question in it stops listening there.
So it must be the opening of *this* episode and no other: what they asked
about, as it actually stands, in particulars. Not a way into the general
subject, not the category the question belongs to, not a fact that is merely
adjacent to it. Read your first two sentences back against what they typed
above; if those sentences would also open an episode about something else, you
have not started yet.

Begin."""


def _names_are_shared(plan: EpisodePlan) -> bool:
    """Whether this episode's respellings may go into the shared lexicon.

    Not for a personal one - an attachment, or a question the cache already
    refuses to share - whose names are held for the episode and never kept
    (`pronunciation.Lexicon.hold`). The same line the cache draws, for the
    same reason: what is somebody's own must not reach anybody else.
    """
    return not plan.attachments and is_shareable(plan.query)


def _take_brief_names(plan: EpisodePlan) -> None:
    """The brief's respellings, taken the moment it lands - before retrieval
    or the writer, because the first sentence is spoken before the rest
    exists and is the likeliest to name them."""
    names = getattr(plan.brief, "pronounce", None)
    if names:
        pronunciation.learn(names, "brief", keep=_names_are_shared(plan))


def _take_pronunciations(buffer: str, notes: "ScriptNotes | None",
                         keep: bool = True, final: bool = False) -> str:
    """Take every complete pronunciation line out of `buffer`, in any form
    the writer wrote it (§921), keeping (or, for a personal episode,
    holding) what it says. `final` is the end of the answer: until then a
    line that reaches the end of what has arrived waits to be whole."""
    if not pronunciation.has_marker(buffer):
        return buffer
    pairs = pronunciation.parse_markers(buffer, final)
    if pairs:
        pronunciation.learn(pairs, "writer", keep=keep)
        if notes is not None:
            notes.pronunciations = tuple(notes.pronunciations) + tuple(pairs)
    found = pronunciation._say_matches(buffer, final)
    stripped = pronunciation.strip_markers(buffer, final)
    # A script that opened on one starts at its first word.
    lead = len(buffer) - len(buffer.lstrip())
    if found and found[0][0] <= lead:
        return stripped.lstrip()
    return stripped


#: How much of a batched answer `_ScriptReader` is fed at a time - about what
#: one streamed event carries, so the budget valve fires where it would live.
_BATCH_SLICE = 48


class SectionStart(str):
    """A sentence that starts a section (§931, P5.1, rule:section-gap): a
    paragraph, the nut graf, the close. It rides the same stream as every
    sentence, as `Repair` does: `SpeechAssembler` never merges a chunk across
    one, and the pipeline puts `SECTION_GAP` of silence before it rather than
    the sentence gap. Any rewrite of the text (a repair, a filter) makes a
    plain `str` again, which costs that one pause and nothing else."""

    starts_section = True


def starts_section(sentence) -> bool:
    """Whether `sentence` opens a section (`SectionStart`). Never raises."""
    return bool(getattr(sentence, "starts_section", False))


#: A blank line in the whitespace after a sentence: the writer began a new
#: paragraph, so the next sentence starts a section (§931, P5.1). The
#: structured readers write one before every section they pass on.
_SECTION_BREAK = re.compile(r"\n[ \t]*\n")


@dataclass
class Repair:
    """A sentence Mclovin failed (§435), on its way back to the writer once.
    `_ScriptReader` hands these out in place of the sentence; whoever is
    reading the stream asks for the rewrite (`ScriptGenerator._repair`), so
    the sentences behind it wait in order. Only while Mclovin works."""

    sentence: str
    why: str
    #: The reader that failed it, whose guards and checks judge the rewrite.
    reader: object = None
    #: True when no check failed it but the grounding checker was unsure
    #: (§440): the small model's second look decides before any rewrite.
    second_look: bool = False


#: The writer's second call in tandem (§456), after its own instructions.
TANDEM_CONTINUE = """

<already_spoken>
{spoken}
</already_spoken>
The sentences above are this episode's opening, already spoken to the \
listener. Write the rest of the episode from the very next sentence, using \
the plan: never repeat, restate or start again, and keep to about {words} \
more words. Every other instruction still holds, the closing lines included.

What is already spoken stands: the listener has heard it, and the episode is \
one account, not a draft and its correction. Never correct, contradict, \
qualify or walk back a sentence above - no "actually", "in fact", "as it \
turns out", "in reality". Where the plan or the material disagrees with \
something already spoken, leave that point out entirely and go on with what \
agrees with both."""


def _parts_left(stream) -> str:
    """What the second call of a structured episode writes in each part, ""
    for plain text (§1005). It answers with a whole object again - the form
    its system block teaches - so it has to know which parts were heard."""
    if stream is None:
        return ""
    tags = stream.format == "tags" and stream.mode != "json"
    lede, nut, body, close = (("<lede>", "<nut>", "<body>", "<close>") if tags else
                              ('"lede"', '"nut_graf"', '"body"', '"close"'))
    said = len(stream.sections["nut_graf"].spoken)
    more = max(0, stream.s.nut_graf.max_sentences - said)
    if "nut_graf" in stream.done or (said and not more):
        frame = f"The listener has heard {lede} and {nut}: leave both empty."
    elif said:
        frame = (f"The listener has heard {lede} and the start of {nut}: leave "
                 f"{lede} empty, and write in {nut} only what it still needs, "
                 f"at most {more} more sentence{'' if more == 1 else 's'}.")
    else:
        frame = (f"The listener has heard {lede}: leave it empty, and carry on "
                 f"from {nut}.")
    return (f"\n\nAnswer in the same form as asked above, from its first field to "
            f"its closing lines, once. {frame} Then {body} and {close} as asked.")


def _tandem_plan(plan: "EpisodePlan", notes) -> "Optional[asyncio.Future]":
    """Shakespeare's plan for a searchFAM episode, started now, beside the
    writer (§456) - or None: `EDITOR_TANDEM` off, an episode written ahead
    of the tap (he planned it in `prepare`), a prefetch warm, no packets, or
    he does not work on it (Netenyahu: switches, a private search, an
    attached file). Never raises."""
    try:
        if (not getattr(settings, "editor_tandem", False) or notes is None
                or getattr(notes, "ahead", False) or getattr(notes, "prefetch", False)
                or not plan.evidence or plan.editor_outline
                or not _agent_runs(notes, "editor")):
            return None
        from agents import editor

        async def plan_it() -> str:
            try:
                return await editor.outline(plan, notes, ahead=False)
            except Exception:  # noqa: BLE001 - the editor never costs an episode
                log.warning("Shakespeare's tandem plan failed", exc_info=True)
                return ""

        return asyncio.ensure_future(plan_it())
    except Exception:  # noqa: BLE001
        log.warning("could not start Shakespeare in tandem", exc_info=True)
        return None


def _plan_of(tandem) -> str:
    """His plan, if it is in and is one; "" otherwise. Never raises."""
    if not tandem.done() or tandem.cancelled() or tandem.exception() is not None:
        return ""
    return tandem.result() or ""


def _tandem_count(state: str) -> None:
    try:
        from agents import editor

        editor._count(f"tandem_{state}")
    except Exception:  # noqa: BLE001
        pass
    # Kept, not only counted in this process (§491): Keith watches for a
    # rise in "late" and "second_failed" across deploys and servers.
    pipeline_errors.step("editor tandem", "search", state)


async def _with_editor(plan: "EpisodePlan", notes) -> "EpisodePlan":
    """The plan with Shakespeare's outline for the writer (§437), when he
    works on this episode and it is written ahead of the tap - an edition or
    the write-ahead, never a prefetch warm (whose script is not written from
    this plan) and not searchFAM yet (the owner, 2026-11-03: in tandem there,
    designed once the first chunk's wait is measured). Otherwise the same
    plan. Never raises."""
    if (notes is None or not getattr(notes, "ahead", False)
            or getattr(notes, "prefetch", False) or not plan.evidence
            or not _agent_runs(notes, "editor")):
        return plan
    trial = editor_trial_arm(plan)
    if trial == "without":
        notes.editor_arm = "without"
        return plan
    try:
        from agents import editor

        block = await editor.outline(plan, notes, ahead=True)
    except Exception:  # noqa: BLE001 - the editor never costs an episode
        log.warning("Shakespeare could not plan; the writer reads the packets",
                    exc_info=True)
        block = ""
    if trial:
        notes.editor_arm = "with" if block else "with_unplanned"
    if not block:
        return plan
    return dataclasses.replace(_with_shape(plan, notes), editor_outline=block)


def _with_shape(plan: "EpisodePlan", notes) -> "EpisodePlan":
    """The plan with the story shape Shakespeare chose from the packets, when
    he changed it (§524) - a copy of the brief, which may be shared, with its
    `structure` replaced, so the writer's shape note and the quality row's
    `structure` both follow him. Ahead of the tap only: on searchFAM the
    opening is written to the brief's shape before his plan exists. Never in
    the cache key. Never raises."""
    try:
        editor = getattr(notes, "editor", None) or {}
        shape = editor.get("shape") if isinstance(editor, dict) else ""
        brief = plan.brief
        if not shape or brief is None:
            return plan
        editor["shape_from"] = str(getattr(brief, "structure", "") or "general")
        from agents import editor as editor_agent

        editor_agent._count("shape_changed")
        return dataclasses.replace(plan, brief=dataclasses.replace(brief, structure=shape))
    except Exception:  # noqa: BLE001 - the editor never costs an episode
        log.warning("could not apply Shakespeare's shape", exc_info=True)
        return plan


def editor_trial_arm(plan: "EpisodePlan") -> str:
    """Decided item 37's two weeks (§454): "with" or "without" by a hash of
    the question and its length - so the same story is always in the same
    arm, and a rewrite never moves it - or "" when `EDITOR_TRIAL` is off."""
    from config import settings

    if not getattr(settings, "editor_trial", False):
        return ""
    import zlib

    question = " ".join(str(plan.query or "").lower().split())
    seed = f"{question}|{getattr(plan, 'minutes', '')}".encode()
    return "with" if zlib.crc32(seed) % 2 == 0 else "without"


#: The one ask after the heard script (§903). No word of it reaches the
#: voice; the writer's answer is read by every guard.
CONTINUE_INSTRUCTIONS = (
    "Above is the episode exactly as the listener has heard it so far, and "
    "{why}. Continue it from its last sentence, for the same listener, from "
    "the same material. Say only what the material supports and the listener "
    "has not heard yet - what happened, the figures that matter, what comes "
    "next where the material gives it - and end on the close. {close} "
    "{limit} Never repeat or sum up "
    "what was said, never say that you are continuing, never ask a question "
    "or tease what is next, never pad: if the material holds nothing more "
    "worth saying, write only the close. Give no score or figure the "
    "material does not state. Plain spoken sentences only: no JSON, no "
    "headings, no markers, no title. At most {words} words.")


def _continuation_words(plan, said_words: int) -> tuple:
    """(asked, room): the words the continuation is asked for, and the most
    it may add before the episode's cap (§903)."""
    import episode_length as L

    kind = getattr(plan, "length_kind", "") or ""
    mode = str(getattr(plan, "length_mode", "") or "")
    if mode.startswith("content_driven"):
        target = L.limits_for(kind).target_words
        cap = (L.structure(kind).script_cap_words
               if getattr(plan, "structured", False) else L.valve_words(kind))
    else:
        wpm = float(L.config().get("voice_wpm") or 150)
        target = int(float(getattr(plan, "minutes", 0) or 0) * wpm)
        cap = int(target * 1.1)
    room = max(0, cap - int(said_words))
    asked = min(room, max(40, target - int(said_words)))
    return asked, room


#: A search's or Go Deeper's floor, as a share of the length it selected
#: (§903): under it, the tap's continuation runs. A browse episode's floor
#: is its kind's `floor_sec` (`episode_length_config.json`).
SELECTED_FLOOR_SHARE = 0.5
#: A finished script under this share of its floor is never kept (§903):
#: the episode a listener heard stop at 0:20 of a minute and a half was
#: then everybody's for that game's week.
KEEP_FLOOR_SHARE = 0.6


def floor_words(plan) -> int:
    """The words an episode of this plan should not end under (§903), or 0
    when there is no such floor. Never raises."""
    try:
        import episode_length as L

        mode = str(getattr(plan, "length_mode", "") or "")
        if mode.startswith("content_driven"):
            return L.limits_for(getattr(plan, "length_kind", "") or "").floor_words
        minutes = float(getattr(plan, "minutes", 0) or 0)
        wpm = float(L.config().get("voice_wpm") or 150)
        return int(minutes * 60.0 * SELECTED_FLOOR_SHARE * wpm / 60.0)
    except Exception:  # noqa: BLE001
        return 0


def _said_words(sentences) -> int:
    return count_words(" ".join(str(getattr(s, "sentence", s))
                                for s in sentences or ()))


def incomplete_reason(plan, notes, sentences) -> str:
    """Why a finished script may not be kept, or "" when it may (§903): one
    whose close never reached the voice (and was not continued), or one
    under `KEEP_FLOOR_SHARE` of its floor. Never raises."""
    try:
        if getattr(notes, "structure_leaked", False):
            return "a piece of its JSON was in it"
        stream = getattr(notes, "structured_stream", None)
        if (stream is not None and getattr(stream, "close_lost", False)
                and not getattr(notes, "continued_words", 0)):
            return "it ended without its close"
        # Only a script a real writer call wrote (its model is on the
        # notes): a hand-written or house episode is as long as it is.
        if not getattr(notes, "writer_model", ""):
            return ""
        floor = floor_words(plan)
        least = int(floor * KEEP_FLOOR_SHARE)
        words = _said_words(sentences)
        if floor and words < least:
            return f"{words} words, under the {least} it may not end below"
    except Exception:  # noqa: BLE001
        log.debug("could not judge whether a script is whole", exc_info=True)
    return ""


def _note_incomplete(plan, notes, sentences) -> None:
    if notes is not None:
        # Not whole, or about another team of the name (§1030).
        notes.incomplete = (incomplete_reason(plan, notes, sentences)
                            or team_gate.held(plan, notes, sentences))


def not_kept(notes, query: str, where: str) -> bool:
    """True, and said on /admin's errors, when a finished script may not be
    kept (§903): every store asks this before `put`."""
    why = str(getattr(notes, "incomplete", "") or "")
    if not why:
        return False
    log.warning("not keeping %r (%s): %s", query, where, why)
    wrong = (getattr(notes, "team_gate", None) or {}).get("held")
    pipeline_errors.record("episode", "an episode about the wrong team was not kept"
                           if wrong else "an incomplete episode was not kept",
                           f"{where}: {why}", query, pipeline_errors.NOTICE)
    return True


async def settle_length(generator, plan, notes, sentences: list) -> list:
    """A browse script written ahead of the tap, checked - and repaired
    once when a check asks - before it is kept (rule:content-driven-length).
    The same list for every legacy episode, and the generator untouched.
    Then judged whole or not (§903, `notes.incomplete`). Never raises."""
    if ((getattr(notes, "length_plan", None) is None
         and getattr(notes, "structured_stream", None) is None)
            or not hasattr(generator, "settle_length")):
        settled = sentences
    else:
        try:
            settled = await generator.settle_length(plan, notes, sentences)
        except Exception:  # noqa: BLE001
            log.warning("length settle failed", exc_info=True)
            settled = sentences
    # Last, over what every rewrite above handed back (§1030).
    settled = team_gate.settle(settled, notes)
    _note_incomplete(plan, notes, settled)
    return settled


async def settle_repairs(generator, plan, notes, sentences: list) -> list:
    """A batched script's sentences with Mclovin's failures rewritten once or
    left out, in order (§435). A list with none - always, while Mclovin is
    off - is returned as it is, and the generator is not touched."""
    if not any(isinstance(s, Repair) for s in sentences):
        return sentences
    out = []
    for sentence in sentences:
        if isinstance(sentence, Repair):
            sentence = await generator._repair(plan, notes, sentence)
            if not sentence:
                continue
        out.append(sentence)
    return out


class _ScriptReader:
    """Turns the writer's text into speech-ready sentences, as it arrives.

    One per episode, never per generator: one generator serves many
    concurrent episodes and each has its own opening to protect. Fed by a
    stream's events (`stream_sentences`) or by slices of a batched answer
    (`sentences_from_message`), so both are read by the same rules - the
    pronunciation lines, the held-back `<<` markers, the opening guard and
    the word budget.
    """

    def __init__(self, plan: "EpisodePlan", notes: "ScriptNotes | None") -> None:
        self.plan = plan
        self.notes = notes
        self.buffer = ""
        #: Everything the writer wrote, kept whole: `buffer` is only what is
        #: not yet spoken. What a NEXT line may name is checked against it.
        self.written = ""
        self.emitted_words = 0
        self.finished_words = 0
        #: How the writer's call ended (`_writer_outcome`), once known: the
        #: continuation at a tap runs only after one that ended on its own.
        self.outcome = ""
        self.guard = OpeningGuard()
        # Anywhere in the piece, never only at its head (§288).
        self.material = MaterialGuard()
        # The opening is not said twice: last, so only a sentence that would
        # have been spoken is remembered or dropped.
        self.repeats = RepeatGuard()
        # A Go Deeper does not tell its parent again (§710); a no-op with
        # no parent.
        self.retell = RetellGuard(getattr(plan, "heard", "") or "")
        # A sports episode's scores, periods and results, held to the
        # scoreboard before they are spoken (§259).
        self.scores = score_guard.ScoreGuard(plan)
        # A markets episode's prices and percentages, held to the material
        # it was given (§269).
        self.figures = figure_guard.FigureGuard(plan)
        self.shared = _names_are_shared(plan)
        # The first time a team is named, by a name only it has (§1029).
        self.teams = team_identity.Namer(notes)
        # A structured script's JSON, turned into the text read below, with
        # its sentence limits and word cap held (§882). None: plain text.
        self.structured = structured_script.new_stream(plan)
        # A plain-text writer that answers with the JSON object anyway - the
        # continuation is asked under the structured prompt - is read as one,
        # never aloud (§1005). Untouched text otherwise.
        self.plain = (None if self.structured is not None else
                      structured_script.prose_stream(
                          getattr(plan, "length_kind", "") or "search"))
        #: Takes planning tags out of any text but the tagged reader's, which
        #: knows them (§1041).
        self.planning = (None if getattr(self.structured, "format", "") == "tags"
                         else structured_script.PlanningTags())
        #: ... and out of what a JSON answer's fields say, once decoded.
        self.fields = structured_script.PlanningTags(decoded=True)
        #: What a structured script's reader passed on, after the checks.
        self.heard: list = []
        # The close is kept (§929, rule:close-is-kept): for a prose script
        # with a budget, past `budget - reserve` words sentences are held,
        # not spoken, and `finish` says the body from the top and the close.
        self.budget, self.reserve = _close_reserve(plan, self.structured)
        #: The next sentence said opens a section (§931, P5.1); the first
        #: sentence never needs to: nothing is before it to pause after.
        self.section_next = False
        self.said_any = False
        self.held: list = []
        self.held_words = 0
        #: Words left out of the middle to keep the close (§929).
        self.trimmed_words = 0
        #: Every word read past the guards, spoken, held or left out (§929).
        self.read_total = 0
        #: The prose as written, for the frame's measure (§929, P3.3).
        self.raw: list[str] = []
        # Mclovin's checks (§435), beside the guards - only while Netenyahu
        # lets him work on this episode. None otherwise, and nothing changes.
        self.mclovin = None
        if _agent_runs(notes, "supervisor"):
            try:
                from agents import supervisor_checks

                self.mclovin = supervisor_checks.Checker(plan, notes)
                if notes is not None:
                    notes.supervisor = self.mclovin.summary
            except Exception:  # noqa: BLE001 - a check never costs an episode
                log.warning("Mclovin's checks could not start; writing without them",
                            exc_info=True)
                self.mclovin = None

    def _checked(self, sentence: str):
        """The sentence, or a `Repair` when an enforced check fails it."""
        if self.mclovin is None:
            return sentence
        verdict = self.mclovin.check(sentence)
        if verdict.failing:
            return Repair(sentence, verdict.reasons(), self)
        if verdict.unsure:
            return Repair(sentence, "; ".join(c.why for c in verdict.unsure), self,
                          second_look=True)
        return sentence

    def _note_drops(self) -> None:
        """What the guards dropped, on the notes. At `finish`, and again
        after a rewrite is rechecked: the final sentence's rewrite is checked
        after `finish`, so a drop there would otherwise never reach them (§457)."""
        if self.notes is None:
            return
        self.notes.meta_openings = (tuple(self.guard.dropped)
                                    + tuple(self.material.dropped))
        self.notes.score_drops = tuple(self.scores.dropped) + tuple(
            f"reworded, kept: {r}" for r in self.scores.reworded) + tuple(
            f"mended, kept: {m}" for m in self.scores.mended)
        self.notes.score_check = tuple(dict(d) for d in self.scores.decisions)
        self.notes.figure_drops = tuple(self.figures.dropped)

    def recheck(self, text: str) -> bool:
        """Whether the writer's rewrite may be spoken: the same guards (not
        the opening guard, whose moment has passed) and Mclovin's checks."""
        if not text or not (self.scores.allow(text) and self.figures.allow(text)
                            and self.material.allow(text)):
            self._note_drops()
            return False
        if self.mclovin is None:
            return True
        return not self.mclovin.check(text).failing

    @property
    def read_words(self) -> int:
        """Words the reader has passed: spoken and held (§929)."""
        return self.emitted_words + self.held_words

    @property
    def holding(self) -> bool:
        return bool(self.held)

    @property
    def over_budget(self) -> bool:
        if self.budget:
            # With the close kept, the valve only stops *reading* far past
            # any plausible script (§929); it never decides what is said.
            # Everything ever read, so it still says so after `finish`.
            return max(self.read_total, self.read_words) > 2 * self.budget
        valve = _length_valve(self.plan)
        if valve:
            return self.emitted_words > valve
        return self.emitted_words > self.plan.max_words * 1.35

    def opening(self) -> list[str]:
        """What is said before the writer's first word, if anything.

        Only the local gap sentence (§194): when the town had nothing, the
        episode opens with `local_news.gap_line`, composed in code at the
        owner's direction so its words are fixed. It does not pass through
        `OpeningGuard`, which would rightly drop a writer's disclaimer - this
        is the one stated on purpose.
        """
        local = getattr(self.plan, "local", None)
        if local is None or not getattr(local, "gap", False):
            return []
        import local_news

        line = local_news.gap_line(
            local.place, weather=getattr(local, "weather", None) is not None,
            county_news=getattr(local, "scope", "") == "county",
            unrelated=bool(getattr(local, "unrelated", False)))
        self.emitted_words += count_words(line)
        self.repeats.note(line)
        return [line]

    def feed(self, text: str) -> list[str]:
        if self.planning is not None:
            text = self.planning.feed(text)
        return self._read(text)

    def _read(self, text: str) -> list[str]:
        if self.structured is not None:
            text = self.structured.feed(text)
            if self.planning is not None:
                text = self.fields.feed(text)
            if not text:
                return []
            out = self._feed_text(text)
            self.heard.extend(out)
            return out
        text = self._plain_text(text)
        if self.budget:
            self.raw.append(text)       # the frame's measure (§929, P3.3)
        return self._feed_text(text)

    def _plain_text(self, text: str) -> str:
        """A plain writer's text, unless it is the JSON object after all
        (§1005): then what the object says, and a lead-in to it ("Here is the
        script:", a code fence) that never became a sentence is dropped."""
        plain = self.plain
        if plain is None or (plain.mode == "prose" and not plain.brace
                             and "{" not in text):
            return text
        if plain.mode != "prose":
            return self.fields.feed(plain.feed(text))
        out = ""
        for at, ch in enumerate(text):
            out += plain.feed(ch)
            if plain.mode == "prose":
                continue
            lead = re.sub(r"```(?:json)?\s*$", "", (self.buffer + out).rstrip(),
                          flags=re.I)
            if lead.strip() and not _TERMINATED.search(lead):
                lead = lead[: lead.rfind("\n") + 1]
            self.buffer = lead
            log.warning("a plain writer answered in JSON; reading it as one")
            pipeline_errors.record(
                "writer", "a plain script came back as JSON", "read as JSON",
                getattr(self.plan, "query", ""), pipeline_errors.NOTICE)
            return self.fields.feed(plain.feed(text[at + 1:]))
        return out

    def new_call(self) -> tuple:
        """Another writer call carries this episode on (§456): the first
        call's unfinished sentence is set aside, what is said again is
        dropped, and a structured answer is read from its start (§1005).
        Returns what `restore` puts back."""
        kept = self.buffer
        self.buffer = ""
        if self.planning is not None:
            kept += self.planning.finish() + self.fields.finish()
        self.repeats.new_call()
        before = None
        if self.structured is not None:
            before = self.structured.new_call(unsaid=kept)
        return kept, before

    def restore(self, before: tuple) -> None:
        """The second call never spoke: the first one carries on."""
        self.buffer, structured = before
        if self.structured is not None and structured is not None:
            self.structured.restore(structured)

    def _feed_text(self, text: str) -> list[str]:
        out: list[str] = []
        self.buffer += text
        self.written += text
        # The writer's pronunciations (§165), written before the script: kept
        # the moment each line is complete - before the sentence that names
        # them reaches the voice - and taken out of the text, so the "<<"
        # below never holds the episode back behind one.
        if "<<" in self.buffer or "SAY" in self.buffer:
            self.buffer = _take_pronunciations(self.buffer, self.notes, self.shared)
        # From a closing marker ("<<TITLE:" ...) onwards is metadata rather
        # than speech, and it can arrive split across events. Hold it back
        # instead of letting the sentence splitter reach it. A "<<" that is
        # no marker costs its line, never the rest of the episode (§921).
        speech, held = self._hold_markers()
        while True:
            match = find_sentence_end(speech)
            if not match:
                break
            raw = speech[: match.end()]
            sentence = self.scores.reword(self.teams.say(clean_for_speech(raw)))
            speech = speech[match.end() :]
            # A blank line after it: the next sentence said opens a section
            # (§931). Read before the guards, so a dropped sentence passes
            # its section on to the next one that is said.
            breaks_after = bool(_SECTION_BREAK.search(raw[len(raw.rstrip()):]))
            # Only the score or period the scoreboard cannot vouch for is
            # taken out, when a whole sentence is left (§903); else removed.
            sentence = self.scores.mend(sentence) if sentence else sentence
            # The retell check before the opening check: a sentence the
            # opening check lets through ends its watch, so it must be one
            # that is then said.
            if sentence and self.figures.allow(sentence) \
                    and self.retell.allow(sentence) and self._may_say(sentence) \
                    and self.repeats.allow(sentence):
                if self.section_next and self.said_any:
                    sentence = SectionStart(sentence)
                self.section_next = False
                self.said_any = True
                self.teams.said(sentence)
                if self._hold(sentence):
                    self.section_next = breaks_after
                    continue
                self.emitted_words += count_words(sentence)
                out.append(self._checked(sentence))
            if breaks_after:
                self.section_next = True
        self.buffer = speech + held
        return out

    def _hold(self, sentence: str) -> bool:
        """Whether `sentence` is held rather than spoken (§929): from the
        first sentence that would cross `budget - reserve`, everything after
        is held until `finish`, which says what fits and always the close.
        The opening is never held. Every guard has already seen it."""
        if not self.budget:
            return False
        words = count_words(sentence)
        self.read_total += words
        if not self.held and (not self.emitted_words or
                              self.emitted_words + words <= self.budget - self.reserve):
            return False
        self.held.append(self._checked(sentence))
        self.held_words += words
        return True

    def _release(self) -> list:
        """What is said of the held sentences (§929): all of them when they
        fit in what is left of the budget; otherwise the body from the top
        while it fits, then the close - the last one or two sentences, as
        many as fit - so the close is always the last thing said. A close
        that does not fit at all is dropped, and the last sentence already
        said ends the episode."""
        held, self.held = self.held, []
        read, self.held_words = self.read_words, 0
        if not held:
            return []
        import episode_length as L

        size = [count_words(getattr(h, "sentence", h)) for h in held]
        room = max(0, self.budget - self.emitted_words)
        if sum(size) <= room:
            self.emitted_words += sum(size)
            return held
        kept = L.keep_close(size, room, self.close_sentences)
        said = [held[i] for i in kept]
        # The body was cut before the close (§931, P5.1): the close opens a
        # section of its own, heard as one, whatever paragraph it was in.
        for at, index in enumerate(kept):
            if index != (kept[at - 1] + 1 if at else 0) and isinstance(said[at], str):
                said[at] = SectionStart(said[at])
        spoken = sum(count_words(getattr(h, "sentence", h)) for h in said)
        self.emitted_words += spoken
        self.trimmed_words = sum(size) - spoken
        if self.trimmed_words:
            log.info("kept the close: %d word(s) of the body left out", self.trimmed_words)
            pipeline_errors.record(
                "writer", "the body was cut to keep the close",
                f"{self.trimmed_words} of {read} words left out, "
                f"budget {self.budget}", getattr(self.plan, "query", ""),
                pipeline_errors.NOTICE)
        return said

    def _hold_markers(self) -> tuple[str, str]:
        """`self.buffer` cut into what may be read as speech and what is held
        from the first marker on (§921). A "<<" is held while what follows
        could still be a marker's name; from a closing marker on, everything
        is metadata, as before. A "<<" line that is no marker - or a SAY
        marker that reached its line's end unclosed - is taken out as a line
        once the line ends, recorded, and the text after it read as speech:
        before, everything after it was deleted in silence."""
        start = 0
        while True:
            at = self.buffer.find("<<", start)
            if at < 0:
                return self.buffer, ""
            after = self.buffer[at + 2:].lstrip(" \t")
            word = re.match(r"[A-Za-z]*", after).group(0).upper()
            if word in _CLOSING_MARKERS:
                return self.buffer[:at], self.buffer[at:]
            if len(word) == len(after) and any(k.startswith(word) for k in _MARKER_NAMES):
                return self.buffer[:at], self.buffer[at:]      # still arriving
            end = self.buffer.find("\n", at)
            if end < 0 or (word == "SAY" and not self.buffer[end:].strip()):
                # Its line goes on - or a pronunciation line has just ended,
                # and is taken (and learned) once the next text arrives.
                return self.buffer[:at], self.buffer[at:]
            line = self.buffer[at:end]
            log.warning("a malformed marker was removed: %r", line[:120])
            pipeline_errors.record(
                "writer", "a malformed marker was removed", line[:160],
                getattr(self.plan, "query", ""), pipeline_errors.NOTICE)
            self.buffer = self.buffer[:at] + self.buffer[end + 1:]
            start = at

    def _may_say(self, sentence: str) -> bool:
        """The opening check, then the material check (§628). The opening
        check goes first so that the sentence leaning on a disclaimer goes
        with it; a sentence it let through that the material check then
        drops has not been spoken, and it is told so."""
        if not self.guard.allow(sentence):
            return False
        if self.material.allow(sentence):
            return True
        self.guard.retract()
        return False

    def finish(self, cut_off: bool = False) -> list[str]:
        """The tail, and what the writer said that is not spoken.

        `cut_off` is a script stopped by its token ceiling (§270): its tail
        is spoken only when it is a whole sentence, never half of one. A
        script FAM stopped itself at its word valve is the same (§921): the
        buffer then always holds the start of the next sentence, and it is
        never said. A writer that ended on its own without a full stop is
        given one.
        """
        out: list[str] = []
        if self.planning is not None:
            rest = self.planning.finish()
            if rest:
                out.extend(self._read(rest))
        if self.structured is not None:
            # What the JSON still owed (a section cut off mid-way), read as
            # sentences before the tail; then the structure's record.
            owed = self.structured.finish()
            if self.planning is not None:
                owed = self.fields.feed(owed) + self.fields.finish()
            out.extend(self._feed_text(owed))
        elif self.plain is not None:
            owed = self.plain.finish()
            out.extend(self._feed_text(self.fields.feed(owed) + self.fields.finish()))
        self.buffer = _take_pronunciations(self.buffer, self.notes, self.shared,
                                           final=True)
        tail = clean_for_speech(self.buffer)
        if tail and not _TERMINATED.search(tail):
            if cut_off or self.over_budget:
                log.info("writer stopped mid-sentence; not speaking %r", tail[-80:])
                tail = ""
            else:
                tail = tail.rstrip() + "."
        tail = self.scores.reword(self.teams.say(tail))
        tail = self.scores.mend(tail) if tail else tail
        if tail and self.figures.allow(tail) \
                and self.retell.allow(tail) and self._may_say(tail) \
                and self.repeats.allow(tail):
            if self.section_next and self.said_any:
                tail = SectionStart(tail)       # §931: the last paragraph's
            self.section_next = False
            self.said_any = True
            if not self._hold(tail):
                out.append(self._checked(tail))
        # The held sentences (§929): the body that fits, then the close.
        out.extend(self._release())
        self._note_trim()
        if self.structured is not None:
            # After the tail (§903): a script's last sentence is held until
            # here, and it is usually the close - judged before it, every
            # close read as lost (§883 review's open item).
            self.heard.extend(out)
            self.structured.note_heard(self.heard)
            self._note_structure()
        # Nothing but disclaimer is still better than nothing at all - and
        # only then (§633): once anything has been said, a dropped opening
        # is never said after it.
        rescued = "" if (out or self.emitted_words) else self.guard.rescue()
        if rescued:
            out.append(rescued)
        # And nothing but talk of the material (§288), for the same reason.
        if not out and not self.emitted_words and self.material.dropped \
                and not self.scores.dropped and not self.figures.dropped:
            log.error("the whole script was about its material; speaking it "
                      "rather than nothing")
            out.append(" ".join(self.material.dropped))
        # Nothing but the parent told again is still better than silence:
        # the listener asked, and a Go Deeper that says nothing is broken.
        # A sentence about the writer's own material is still not said: the
        # retell check ran before the material check, so the dropped ones
        # never met it.
        retold = [t for t in self.retell.dropped if not is_material_sentence(t)]
        if not out and not self.emitted_words and retold:
            log.error("a Go Deeper was nothing but its parent told again; "
                      "speaking it rather than nothing")
            out.append(" ".join(retold))
        # Nothing but unvouched scores is not (§259): one fixed line instead.
        if not out and not self.emitted_words:
            line = self.scores.rescue() or self.figures.rescue()
            if line:
                out.append(line)
        if self.notes is not None:
            self.notes.thread, self.notes.threads = settle_ways_down(
                self.buffer, self.written, getattr(self.plan, "query", ""),
                getattr(self.plan, "context", ""))
            # C3P0's title is the episode's title when he wrote one (decided
            # item 1, §375); the writer's names it otherwise, as before.
            # A writer's title that is the request handed back is refused,
            # and a script that ended without one takes the brief's (§759):
            # no shelf is left to title it from the request.
            import episode_title

            _request = getattr(self.plan, "query", "")
            # And a title must name something the episode says (§914): "The
            # Sports Story Dominating Monday's Headlines" over a slalom named
            # the request, not the story. C3P0's is held to it too.
            _spoken = re.sub(r"<<[^>]*>>", " ", self.written or "")
            self.notes.title = (
                episode_title.acceptable(
                    getattr(self.notes, "c3p0_title", ""), _request, _spoken)
                or episode_title.settle(
                    extract_title(self.buffer),
                    content_filter.scrub(str(getattr(
                        getattr(self.plan, "brief", None), "title", "") or "")),
                    _request, _spoken))
            # It says whose it is without the picture (§1029).
            self.notes.title = team_identity.title(self.notes.title, self.notes, _spoken)
            self.notes.summary = episode_title.line(
                extract_summary(self.buffer), self.notes.title, _request)
            self.notes.category = team_identity.words(
                extract_category(self.buffer), self.notes, f"{_request} {self.notes.title}")
            self._note_drops()
            # What the quality record judges it against (§309).
            self.notes.written_from = (getattr(self.plan, "evidence_digest", "")
                                       or getattr(self.plan, "evidence", "")
                                       or "")
            self.notes.structure = str(getattr(getattr(self.plan, "brief", None),
                                               "structure", "") or "")
            self.notes.word_budget = int(getattr(self.plan, "word_budget", 0) or 0)
        # A check that had to catch the writer is a prompt rule failing: one
        # notice per check per episode on /admin's errors (§269).
        for check, dropped in (("opening check", self.guard.dropped),
                               ("material check", self.material.dropped),
                               ("repeat check", self.repeats.dropped),
                               ("retell check", self.retell.dropped),
                               ("figure check", self.figures.dropped)):
            if dropped:
                pipeline_errors.record(
                    "writer", f"{check} removed {len(dropped)} sentence"
                    f"{'s' if len(dropped) != 1 else ''}", dropped[0],
                    self.plan.query, pipeline_errors.NOTICE)
        # The score check's notice names its counts (D11, S0.1): one that
        # removed six and one that removed one were the same row, and an
        # episode it only altered raised none. Every sentence is on the
        # quality row.
        counts = self.scores.counts()
        if counts["removed"] or counts["altered"]:
            first = (self.scores.dropped[:1] or self.scores.mended[:1]
                     or self.scores.reworded[:1])
            verb = "removed" if counts["removed"] else "altered"
            n = counts[verb]
            pipeline_errors.record(
                "writer", f"score check {verb} {n} sentence{'s' if n != 1 else ''}",
                f"removed {counts['removed']}, altered {counts['altered']}"
                + (f". First: {first[0]}" if first else ""),
                self.plan.query, pipeline_errors.NOTICE)
        if self.retell.mostly_retold:
            pipeline_errors.record(
                "writer", "a Go Deeper mostly retold the episode it follows",
                f"{len(self.retell.dropped)} of {self.retell.seen} sentences "
                "dropped; its evidence likely held little that was new",
                self.plan.query, pipeline_errors.NOTICE)
        self.finished_words = self.emitted_words + sum(
            count_words(getattr(line, "sentence", line)) for line in out)
        return out

    @property
    def close_sentences(self) -> int:
        try:
            import episode_length as L

            return max(1, int(L.structure("search").close.max_sentences))
        except Exception:  # noqa: BLE001
            return 2

    def _note_trim(self) -> None:
        """`trimmed_words` and the prose frame's measure on the episode's
        length record, which its quality row keeps (§929, P3.3). Report
        only; never raises."""
        if self.notes is None or not self.budget:
            return
        try:
            import structured_script

            record = self.notes.length if isinstance(self.notes.length, dict) else {}
            record["trimmed_words"] = self.trimmed_words
            record["close_budget"] = self.budget
            record["structure"] = structured_script.prose_record(
                "".join(self.raw), "search", self.trimmed_words)
            self.notes.length = record
        except Exception:  # noqa: BLE001 - a record never costs an episode
            log.debug("could not record the prose frame", exc_info=True)

    def _note_structure(self) -> None:
        """The structured script's record on the notes (§882): on the length
        record the quality row keeps, and the stream itself for the one
        revision ahead of the tap. Never raises."""
        if self.notes is None or self.structured is None:
            return
        try:
            record = self.notes.length if isinstance(self.notes.length, dict) else {
                "length_mode": "content_driven",
                "episode_type": getattr(self.plan, "length_kind", ""),
                "status": "structured"}
            record["structure"] = self.structured.record()
            self.notes.length = record
            self.notes.structured_stream = self.structured
            self.notes.structured_plan = self.plan
            log.info("STRUCTURE %r: %s", getattr(self.plan, "query", ""),
                     record["structure"])
        except Exception:  # noqa: BLE001 - a record never costs an episode
            log.warning("could not record the structure", exc_info=True)
        self._note_lost_sections()

    def _note_lost_sections(self) -> None:
        """A structured script that lost a section, on /admin's errors as an
        error, not a notice (§903): an episode with no close is the one a
        listener hears stop in the middle of its story. Never raises."""
        try:
            stream = self.structured
            query = getattr(self.plan, "query", "")
            if stream.close_lost:
                close = stream.sections["close"]
                why = ("none was written" if not close.raw.strip() else
                       "past its limits" if not close.spoken else
                       "a check removed it")
                pipeline_errors.record(
                    "writer", "the episode ended without its close",
                    f"{why}; it ended: "
                    f"{' '.join(str(getattr(h, 'sentence', h)) for h in self.heard[-1:])[-160:]}",
                    query)
            if stream.unknown:
                pipeline_errors.record(
                    "writer", "the writer named a section the reader does not know",
                    "not spoken: " + ", ".join(stream.unknown), query)
            for tail in getattr(stream, "lost_place", ()):
                pipeline_errors.record(
                    "writer", "the reader lost its place in the script's JSON",
                    "it had read: " + " ".join(str(tail).split()), query)
        except Exception:  # noqa: BLE001 - a record never costs an episode
            log.warning("could not record the structure", exc_info=True)

    def note_if_short(self, outcome: str) -> None:
        """Called once the call's outcome is known: only a script that ended
        on its own (`ok`) is judged - a refusal, a script cut off by its
        ceiling or stopped at its budget is counted elsewhere (review)."""
        self.outcome = outcome
        if outcome == "ok":
            self._note_if_short(
                self.finished_words - self.emitted_words, cut_off=False)
            self._note_if_unclosed()

    #: The lines a writer owes after its script, by the marker that opens each.
    CLOSING_LINES = ("TITLE", "SUMMARY", "CATEGORY", "NEXT", "THREADS")

    def _note_if_unclosed(self) -> None:
        """A script that ended on its own without its title or NEXT line, on
        /admin's errors (§710, the owner: "do both").

        The Go Deeper eval found writers stopping straight after the script
        - no title, no summary, no NEXT - while the call ended `ok`, so no
        ceiling and no budget explains it. Go Deeper then falls back to
        "What's the bigger story behind ...", which leads back to the episode
        heard (§693). Nothing counted how often; this does. Report only: the
        episode is spoken as written. A call cut off or stopped at its budget
        loses these lines for a reason already recorded, so only `ok` is
        judged (`note_if_short`).
        """
        if not self.emitted_words and not self.finished_words:
            return
        written = self.written or ""
        missing = [m for m in self.CLOSING_LINES
                   if not re.search(r"<<\s*" + m + r"\s*:", written, re.I)]
        if "TITLE" not in missing and "NEXT" not in missing:
            return
        log.warning("the writer ended without its closing lines (%s missing) "
                    "for %r", ", ".join(missing), getattr(self.plan, "query", ""))
        pipeline_errors.record(
            "writer", "ended without its closing lines",
            f"missing: {', '.join(missing)}; it ended: "
            f"{' '.join(written.split())[-160:]}",
            getattr(self.plan, "query", ""), pipeline_errors.NOTICE)

    def _note_if_short(self, tail_words: int, cut_off: bool) -> None:
        """A script well under its length, on /admin's errors (§286).

        Report only: the length stays a ceiling and nothing is padded or
        topped up ([duration-ceiling]). Since the writer moved to Haiku,
        episodes ran a minute short and it was noticed by ear; this is where
        it is counted, so a change to the prompt or the examples can be seen
        to work or not."""
        words = self.emitted_words + int(tail_words or 0)
        budget = int(getattr(self.plan, "word_budget", 0) or 0)
        if cut_off or not words or not budget:
            return
        if self.structured is not None:
            # A structured script is judged against its kind's floor, not
            # 70% of the planner's budget, which its prompt never shows it
            # (§921): "176 of about 310 words" was two length systems
            # disagreeing, not a short episode.
            kind = getattr(self.plan, "length_kind", "") or ""
            try:
                import episode_length

                floor = int(episode_length.limits_for(kind).floor_words) if kind else 0
            except Exception:  # noqa: BLE001 - a notice never costs an episode
                floor = 0
            if not floor or words >= floor:
                return
            pipeline_errors.record(
                "writer", "script well under its length",
                f"{words} words, under the {kind} floor of {floor}",
                self.plan.query, pipeline_errors.NOTICE)
            return
        if words >= budget * SHORT_SCRIPT_SHARE:
            return
        pipeline_errors.record(
            "writer", "script well under its length",
            f"{words} of about {budget} words ({round(100 * words / budget)}%)"
            f" for {self.plan.minutes} minutes", self.plan.query,
            pipeline_errors.NOTICE)


#: Under this share of its word budget, a finished script is noted on
#: /admin's errors as well under its length (§286). Report only.
SHORT_SCRIPT_SHARE = 0.7


def _refusal_line(message) -> str:
    """The sentence a declined request ends on, or "" when it was not."""
    if getattr(message, "stop_reason", None) != "refusal":
        return ""
    detail = getattr(message, "stop_details", None)
    reason = getattr(detail, "explanation", None) or "the request was declined"
    line = clean_for_speech(f"I can't put together a briefing on that. {reason}")
    # A sentence ends as one, or the gate in front of the voice keeps it
    # back (§921).
    return line if _TERMINATED.search(line) else line.rstrip() + "."


#: Sounds, not words (§879). The owner, 12.11: "random loud noises come up
#: in the episodes". One was the writer's own sentence "Hmm." between two
#: news lines; the voice cannot say a hum, so it sings it - a held note
#: well above its speaking pitch, louder than the words. A sentence that is
#: nothing but one of these carries no information (every-sentence-informs,
#: no-filler) and is dropped; "Hmm," or "Um," leading a sentence is cut and
#: the rest said. Narrow on purpose: "No." "Wow." "Well," are words, a
#: single "M." is an initial ("J. M. Barrie"), and a sound inside quotation
#: marks is somebody else's and stays.
_SOUNDS = (r"h+m+|m{2,}|m+-?h+m+|uh+-?huh|uh+|um+|erm?|ah+|aah+|oh+|ooh+|huh"
           r"|whoa|ugh+|phew|hmph")
_SOUND_SENTENCE = re.compile(
    rf"(?:^|(?<=[.!?…]))\s*(?:(?:{_SOUNDS})[\s,.!?…-]*)*(?:{_SOUNDS})\s*[.!?…]+(?=\s|$)",
    re.I)
_SOUND_LEAD = re.compile(r"^(?:(?:h+m+|m{2,}|uh+|um+|erm?)\s*(?:,|…|\.\.\.|—|–| -)\s*)+",
                         re.I)


def drop_sounds(text: str) -> str:
    """`text` without the sentences that are only a hum or a hesitation,
    and without one leading a sentence. Logged, never raises."""
    kept = _SOUND_SENTENCE.sub("", text).strip()
    lead = _SOUND_LEAD.match(kept)
    if lead and kept[lead.end():].strip():
        kept = kept[lead.end():].strip()
    if kept == text.strip():
        return kept
    log.warning("dropped a sound the voice would sing: %r", text.strip()[:120])
    # What follows a cut hum begins the sentence now.
    return kept[:1].upper() + kept[1:]


#: The markers a writer may write, and those that open its closing lines:
#: from one of those on, everything is metadata (§921).
_CLOSING_MARKERS = ("TITLE", "SUMMARY", "CATEGORY", "NEXT", "THREADS")
_MARKER_NAMES = ("SAY",) + _CLOSING_MARKERS

#: A sentence that ends as a sentence does: terminal mark, then closers.
_TERMINATED = re.compile(r"[.!?…][\"'”’)\]]*\s*$")


#: What is never part of a spoken sentence (§921): a marker's brackets, or
#: what is left of a pronunciation line.
_NOT_SPEECH = re.compile(r"<<[^<>]*>>|<[^<>]*>|[<>]|\bSAY\s*[:=][^.!?]*?=\s*[A-Za-z'-]+")
#: Why a sentence holding a piece of the script's JSON is not said (§1005).
STRUCTURE_LEAK = "a piece of the script's JSON"
_WORDS_OF_LETTERS = re.compile(r"[^\W\d_]{2,}")


def speakable_sentence(sentence: str) -> tuple[str, str]:
    """The one gate in front of the voice (§921): `(sentence, "")` when it is
    a sentence, `(mended, why)` when a mechanical mend made it one, and
    `("", why)` when it is not one and is never said.

    A sentence ends in terminal punctuation, holds at least two words of
    letters (`],. :.` does not), and holds no marker or pronunciation-line
    remnant. Three defects of one class - half a sentence, JSON punctuation
    and a SAY line - each reached the voice because nothing looked."""
    text = str(sentence or "").strip()
    if not text:
        return "", "empty"
    if structured_script.leaks_structure(text):
        # Never mended (§1005): what is left of it is half a sentence, or a
        # planning line the listener was never meant to hear.
        return "", STRUCTURE_LEAK
    why = ""
    if _NOT_SPEECH.search(text):
        why = "a marker's remnant"
        mended = " ".join(_NOT_SPEECH.sub(" ", text).split())
        if len(_WORDS_OF_LETTERS.findall(mended)) < 5:
            return "", why
        text = mended
    if len(_WORDS_OF_LETTERS.findall(text)) < 2:
        return "", "no words"
    if not _TERMINATED.search(text):
        return "", "half a sentence"
    return text, why


def clean_for_speech(text: str) -> str:
    """Strip anything the model may have added that should not be spoken."""
    # The go-deeper marker, and any half-written one: everything from an
    # unmatched "<<" onwards is metadata, never speech.
    text = pronunciation.strip_markers(text)
    text = _NEXT_MARKER.sub("", text)
    text = _TITLE_MARKER.sub("", text)
    text = _SUMMARY_MARKER.sub("", text)
    text = _CATEGORY_MARKER.sub("", text)
    text = _THREADS_MARKER.sub("", text)
    text = re.sub(r"<<.*$", "", text, flags=re.S)
    # Stage directions first, while their brackets are still intact.
    text = re.sub(r"\[[^\]]{0,60}\]", "", text)
    text = re.sub(r"\((?:music|sfx|pause|beat|sound)[^)]*\)", "", text, flags=re.I)
    text = _MARKDOWN.sub("", text)
    text = re.sub(r"^\s*(?:host|narrator|intro|outro)\s*:\s*", "", text, flags=re.I | re.M)
    # Newlines too (§921): a caption never carries a line break.
    text = re.sub(r"\s+", " ", text)
    text = drop_sounds(text)
    # The one thing FAM will not say (§171): a slur becomes "a slur". Here,
    # because every sentence any writer yields - search, prefetch, DailyFAM,
    # Trending, a top-up - passes through this function before the voice,
    # the captions or the cache see it. Swearing is left exactly as written.
    return content_filter.scrub(text.strip())


def count_words(text: str) -> int:
    """Words as spoken: `episode_length.count_words`, the one counter FAM
    uses for budgets, validation, pacing and WPM calibration alike."""
    import episode_length

    return episode_length.count_words(text)


def writer_for(notes: "ScriptNotes | None" = None) -> tuple:
    """`(model, effort)` for this episode's writer (§269).

    `WRITER_MODEL` (Haiku 5.5 since §272, `MODEL` when the account cannot
    use it) and `EFFORT` for everything, except an edition's episode
    (`ScriptNotes.edition`, set by Trending and DailyFAM) when
    `EDITION_WRITER_MODEL` / `EDITION_WRITER_EFFORT` are set - so a cheaper
    writer is tried where nobody is waiting, and nowhere else.

    Wherever nobody waits (`nobody_waits`: editions, the write-ahead,
    prefetch warms) the effort is `AHEAD_WRITER_EFFORT`, medium (§654; high
    from §522);
    searchFAM keeps `EFFORT`.
    """
    writer = settings.writer_model or settings.model
    if writer in UNAVAILABLE_MODELS:
        writer = settings.model
    if notes is not None and getattr(notes, "edition", False):
        model = settings.edition_writer_model or writer
        if model in UNAVAILABLE_MODELS:
            # The everyday writer, itself already `MODEL` if it is refused.
            model = writer
        return model, (settings.edition_writer_effort or ahead_writer_effort()
                       or settings.effort)
    if nobody_waits(notes):
        return writer, ahead_writer_effort() or settings.effort
    return writer, settings.effort


def _revision_room(effort: str) -> dict:
    """What the one structured revision may spend. Thinking and the script
    share `max_tokens`, and with the ear rules on (§980) it is asked to fix
    several things at once: 2,000 at the model's own effort left too little,
    and a cut-off answer is thrown away. Off, the call it always was."""
    import ear_rules

    if not ear_rules.on():
        return {"max_tokens": 2000}
    return {"max_tokens": 6000, "output_config": {"effort": effort or "medium"}}


def nobody_waits(notes) -> bool:
    """Whether this episode is written before anybody taps (§522): an
    edition, an episode written ahead of the tap, or a prefetch warm."""
    return notes is not None and any(getattr(notes, flag, False)
                                     for flag in ("edition", "ahead", "prefetch"))


def ahead_writer_effort() -> str:
    """`AHEAD_WRITER_EFFORT` (medium, §654), the writer's effort where nobody
    waits."""
    return str(getattr(settings, "ahead_writer_effort", "") or "")


# -- how the writer has been doing, for /api/health and /admin (§270) ------
#: Recent writers' times per path, kept for `writer_report`.
WRITER_SECONDS_KEPT = 200
_WRITER_BY_PATH: dict = {"search": collections.Counter(),
                         "ahead": collections.Counter()}
_WRITER_FIRST_WORD: dict = {
    "search": collections.deque(maxlen=WRITER_SECONDS_KEPT),
    "ahead": collections.deque(maxlen=WRITER_SECONDS_KEPT)}
_WRITER_TOTAL: dict = {
    "search": collections.deque(maxlen=WRITER_SECONDS_KEPT),
    "ahead": collections.deque(maxlen=WRITER_SECONDS_KEPT)}


def _writer_path(notes) -> str:
    """`search` when a listener is waiting on this writer, else `ahead`."""
    if notes is not None and (getattr(notes, "ahead", False)
                              or getattr(notes, "prefetch", False)
                              or getattr(notes, "edition", False)):
        return "ahead"
    return "search"


def _gate(sentence, plan, notes=None):
    """`speakable_sentence`, recorded on /admin with the text whenever it
    acts (§921). Report-first is not appropriate here: every case is
    audible. A `Repair` passes untouched: its rewrite is gated after."""
    if not isinstance(sentence, str):
        return sentence
    kept, why = speakable_sentence(sentence)
    if why == STRUCTURE_LEAK and notes is not None:
        notes.structure_leaked = True      # heard once, never kept (§1005)
    if why:
        pipeline_errors.record(
            "writer", "a sentence was mended before the voice" if kept else
            "a sentence that was not speech was kept from the voice",
            f"{why}: {sentence[:200]}", getattr(plan, "query", ""))
    # The gate made a plain `str` of every sentence, so where a section starts
    # (§931) never left the writer: no section pause was ever heard, and the
    # voice's thoughts and seams (§975, §976) had no sections to work with
    # (found by §980). Kept for those two, which need it. Without either it
    # is what has always been heard: a pause is the owner's to add.
    if kept and starts_section(sentence) and (
            settings.voice_seams or settings.voice_chunking == "thought"):
        return SectionStart(kept)
    return kept


def _writer_outcome(message, plan, notes, model, batched: bool = False,
                    over_budget: bool = False, emitted: int | None = None) -> str:
    """How a writer call ended: `ok`, `refused`, `over_budget` or
    `out_of_room` - the last recorded on /admin's errors, because the script
    was cut off (§271). A script FAM stopped itself at the word budget is
    `over_budget` whatever the model did after: nothing was lost that FAM
    meant to speak (review, §273)."""
    stop = getattr(message, "stop_reason", None)
    if stop == "refusal":
        return "refused"
    if over_budget:
        # With its question (§921): a step count alone could not say which
        # episode the valve stopped.
        budget = getattr(plan, "max_words", 0) or 0
        pipeline_errors.record(
            "writer", "stopped at its word valve" + (" (batch)" if batched else ""),
            f"{emitted if emitted is not None else '?'} of about {budget} words",
            getattr(plan, "query", ""), pipeline_errors.NOTICE)
        return "over_budget"
    if stop == "max_tokens":
        pipeline_errors.record(
            "writer", "ran out of room" + (" (batch)" if batched else ""),
            f"{model} reached MAX_OUTPUT_TOKENS={settings.max_output_tokens} "
            "(thinking and script share it): the script was cut off, a "
            "half-sentence at the end was not spoken, and its title, summary, "
            "category and follow-up lines were lost", plan.query)
        return "out_of_room"
    return "ok"


def _writer_ended(path: str, outcome: str, first_word, total) -> None:
    _WRITER_BY_PATH.setdefault(path, collections.Counter())[outcome] += 1
    if first_word is not None:
        _WRITER_FIRST_WORD.setdefault(
            path, collections.deque(maxlen=WRITER_SECONDS_KEPT)).append(
            round(first_word, 3))
        pipeline_errors.step("writer first word", path, outcome, first_word)
    if total is not None:
        _WRITER_TOTAL.setdefault(
            path, collections.deque(maxlen=WRITER_SECONDS_KEPT)).append(
            round(total, 3))
    pipeline_errors.step("writer", path, outcome, total)


def writer_report() -> dict:
    """For /api/health: the writer in force, and how it has done since boot."""
    from episode_intelligence import _spread

    return {
        "model": writer_for(None)[0], "effort": settings.effort,
        "max_output_tokens": settings.max_output_tokens,
        # `ok`, `out_of_room`, `refused`, `failed`, by who was waiting.
        "since_boot_by_path": {p: dict(c) for p, c in _WRITER_BY_PATH.items()},
        # Request to first word: the writer's thinking, the wait it adds.
        "first_word_seconds_by_path": {
            p: _spread(v) for p, v in _WRITER_FIRST_WORD.items()},
        # Request to last word.
        "total_seconds_by_path": {p: _spread(v) for p, v in _WRITER_TOTAL.items()},
    }


#: Models the boot check found this account cannot use
#: (`app._verify_small_models`). An edition writer set to one of them writes
#: on `MODEL` instead of failing every episode of the edition.
UNAVAILABLE_MODELS: set = set()


def _close_reserve(plan, structured) -> tuple:
    """(budget, reserve) for keeping a prose script's close (§929,
    rule:close-is-kept), or (0, 0) when it is off: `CLOSE_RESERVE=0`, a
    structured script (whose reader keeps its close its own way,
    `StructuredStream.body_room`), or a plan with no word budget. The budget
    is the plan's words at the planned rate; the reserve is the close's
    allowance (`Structure.close.max_words`). A content-driven plan has its
    own checks and one repair (`settle_length`), so it is left to them.
    Never raises."""
    try:
        if not settings.close_reserve or structured is not None \
                or getattr(plan, "structured", False) or _length_valve(plan):
            return 0, 0
        budget = int(getattr(plan, "word_budget", 0) or 0)
        if budget <= 0:
            return 0, 0
        import episode_length as L

        reserve = int(L.structure("search").close.max_words)
        return budget, min(reserve, budget // 3)
    except Exception:  # noqa: BLE001 - the old reader, never no reader
        return 0, 0


def _length_valve(plan) -> int:
    """The safety valve's word count for a content-driven episode - past its
    ceiling by the repair margin and a fifth again, so the valve never does
    the ceiling's job (the checks and the one repair do) - or 0 for every
    other plan, whose valve is unchanged. Never raises."""
    mode = getattr(plan, "length_mode", "") or ""
    if mode not in ("content_driven", "content_driven_open"):
        return 0
    try:
        import episode_length as L

        cap = L.valve_words(getattr(plan, "length_kind", "") or "")
        # A structured script's cap is held paragraph by paragraph by its
        # reader, the close kept: the valve stays clear of it (§882).
        return int(cap * 1.2) if getattr(plan, "structured", False) else cap
    except Exception:  # noqa: BLE001
        return 0


def _length_ahead(notes) -> bool:
    """Whether nobody is waiting on this episode: an edition, the
    write-ahead or a prefetch warm. A content-driven tap plans beside its
    writer instead (`ScriptGenerator._stream_length_tandem`)."""
    return notes is not None and bool(getattr(notes, "ahead", False)
                                      or getattr(notes, "prefetch", False))


def _apply_length(plan: "EpisodePlan", lp, notes, path: str) -> "EpisodePlan":
    """The plan the writer writes from, given the editor's decision `lp`, or
    None - the planner failed, so the legacy length lines, and a record of
    it. Never raises."""
    import length_planner

    if lp is None:
        if notes is not None:
            notes.length = {"length_mode": "content_driven",
                            "episode_type": getattr(plan, "length_kind", ""),
                            "status": "legacy_fallback", "path": path}
        # The legacy limits too, not only the legacy lines: the hard stop
        # and the budget a plan_episode of these minutes would have had.
        return dataclasses.replace(
            plan, length_mode="legacy_fallback",
            target_seconds=int(round(plan.minutes * 60)),
            word_budget=int(round(plan.minutes * settings.target_wpm)))
    length_planner.note(notes, lp, path=path)
    if notes is not None:
        notes.length_plan = lp
    changes: dict = {"length_plan": lp, "word_budget": int(lp.budget_words),
                     "length_mode": "content_driven"}
    if lp.evidence:
        added = lp.evidence[len(plan.evidence or ""):]
        changes["evidence"] = lp.evidence
        if plan.evidence_digest:
            changes["evidence_digest"] = plan.evidence_digest + added
    planned = dataclasses.replace(plan, **changes)
    if notes is not None:
        notes.length_source_plan = planned
    return planned


class ScriptGenerator:
    """Streams a length-controlled script out of Claude."""

    def __init__(self, api_key: str | None = None):
        # The key in force, not the one captured at import. `settings` reads the
        # environment once when the module loads, so a key that was rotated in
        # the secrets manager or failed over to after a rejection would never
        # reach a generator built later in the life of the process.
        key = api_key if api_key is not None else credentials.active("ANTHROPIC_API_KEY")
        # Built centrally so the HTTP version is pinned in one place; an empty
        # key still lets the SDK fall back to ANTHROPIC_AUTH_TOKEN or a stored
        # `ant auth login` profile.
        self.client = build_async_client(key)

    def _request_kwargs(self, plan: EpisodePlan,
                        notes: "ScriptNotes | None" = None) -> dict:
        # Photos travel as image blocks, not as text, and go *before* the
        # prompt: the instructions refer to them, so they have to be in view by
        # the time they are mentioned.
        content: list = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": image.media_type,
                           "data": image.data_b64},
            }
            for image in plan.images
        ]
        content.append({"type": "text", "text": build_prompt(plan)})
        model, effort = writer_for(notes)
        kwargs: dict = {
            "model": model,
            "max_tokens": settings.max_output_tokens,
            "system": writer_system(bool(getattr(plan, "structured", False))),
            "output_config": {"effort": effort},
            "messages": [{"role": "user", "content": content}],
        }
        # **No tools, ever, on the call that speaks.** The searching is done
        # by `research.retrieve` before this call is made - on either backend
        # - so by the time the model writes its first word it is reading
        # evidence rather than deciding to go and look for some. A tool here
        # would put the search back inside the turn that produces the opening,
        # which is the failure PROBLEMS.md §108 removed: the first sentence
        # written before anything had been read, and a prompt paragraph and a
        # regex guard trying to make that not sound like what it was.
        return kwargs

    async def research(self, plan: EpisodePlan,
                       notes: ScriptNotes | None = None) -> EpisodePlan:
        """`_research`, with Mclovin's source screen in force when Netenyahu
        lets him work on this episode (§434): every rung, the second look,
        GDELT, the local ladder and the archive's facts are screened for
        opinion and blog posts, keeping the asked-for person's own views
        (`opinion_requested`). Without him, exactly `_research`."""
        # An article about another team of the same name stays out (§1029).
        with team_identity.screening(notes):
            return await self._research_screened(plan, notes)

    async def _research_screened(self, plan: EpisodePlan,
                                 notes: ScriptNotes | None = None) -> EpisodePlan:
        if not _agent_runs(notes, "supervisor"):
            return await self._research(plan, notes)
        from agents import supervisor

        asked = getattr(getattr(notes, "research_plan", None), "opinion_requested", "")
        with supervisor.screening(asked or ""):
            out = await self._research(plan, notes)
            # Ahead of the tap only (§442): the pages code could not settle,
            # judged by the small model in one call; nobody is waiting.
            if notes is not None and (getattr(notes, "ahead", False)
                                      or getattr(notes, "prefetch", False)):
                out = await supervisor.settle_unsettled(out, notes)
            return out

    async def _research(self, plan: EpisodePlan,
                        notes: ScriptNotes | None = None) -> EpisodePlan:
        """Retrieve the evidence this episode is written from, before it is written.

        Returns the plan to write from: the same one when nothing was found,
        or a copy carrying the packet. Separate from `stream_sentences` so
        that the retrieval is a step a caller can see, time and skip, rather
        than something buried inside the streaming call.

        **The web backends and GDELT, and nothing else** (§135). The model never searches:
        a `claude` backend used to run Anthropic's `web_search` in a research
        call of its own, and before that on the writing call itself (§108).
        Both are deleted. The writing call never carries a tool.

        **A backend that cannot serve falls back to the other one, and says
        so** (`fell_back_from` in `notes.research`), rather than an episode
        quietly being researched some way nobody chose.
        """
        if not plan.search or plan.evidence:
            return plan

        # **A weather question is answered by the weather providers**
        # (§194), which `live_lookup` asks alongside this. An article index
        # has nothing on tomorrow's forecast that the forecaster does not.
        live_domain = str(getattr(plan.brief, "live_domain", "") or "")
        if live_domain == "weather":
            if notes is not None:
                notes.research = {"backend": "", "skipped":
                                  "a weather question: the forecast is the evidence"}
            return plan

        # **A question about one town takes the local ladder** (§194):
        # its own outlets, its county's, then a web search on its known outlets - and
        # never GDELT, at the owner's direction.
        place_text = str(getattr(plan.brief, "place", "") or "").strip()
        if place_text and settings.local_news:
            return await self._research_local(plan, notes, place_text)

        query = (getattr(plan.brief, "retrieval", "") or plan.query)
        configured = settings.research_backend
        # **The story a tapped tile came from** (§267), looked up by the
        # question the tile sent. Read here, after the tap and never by EI,
        # so a brief prefetch warmed a sweep ago still matches: its outlets
        # are searched beside the first rung, and its dated measurement
        # joins the packet below.
        import stories as stories_mod

        story = stories_mod.context_for(plan.query)
        # **The reference look** (§278): the name the brief resolved, looked
        # up on Wikipedia and Wikidata beside each rung's search and added
        # as one extra source when it is back in time. "" for none.
        reference = research_mod.reference_name_for(plan.brief)
        # **The history recall** (§308): FAM's archive of earlier reporting,
        # started now so it runs beside every rung, merged once the packet is
        # in if it is back within `ARCHIVE_GRACE_SECONDS`. None when this
        # episode is not one it may add to.
        import history_archive

        recall_text = " ".join(filter(None, (
            str(getattr(plan.brief, "subject", "") or ""), query)))
        recall = None
        if _agent_runs(notes, "retriever"):
            # **Sonic** (§403): his read-only lookups in place of the recall,
            # merged the same way, within the same grace. None when he may
            # not add to this episode; today's recall below when he cannot.
            from agents import retriever

            recall = retriever.look(getattr(notes, "research_plan", None), plan.brief,
                                    recall_text, notes)
        if recall is None:
            recall = history_archive.look(recall_text, plan.brief)

        # **The ladder**, in cost order, stopping at the first rung that
        # brings back evidence. Each rung is the same call with a different
        # retriever behind it, and none of them can raise - see `_retrieve`.
        #
        # The order is not a ranking of quality, it is what each one costs to
        # try: the configured backend first because it is the one this
        # deployment chose, then GDELT because it is keyless and takes one
        # HTTP call. Since §135 there is nothing below GDELT: the model's own
        # search was the last rung and is deleted.
        packet = await self._retrieve(query, plan.brief, configured, plan.minutes,
                                      story_hosts=story.hosts if story else (),
                                      reference_name=reference,
                                      seen=getattr(plan, "heard_sources", ()))
        _mark(notes, "first_rung_ready")
        spent = [packet]

        # **Every rung after the first asks the broader question.** The first
        # rung already searched the precise one and found nothing, so asking
        # a second index the same string is a second search that can only
        # fail the same way. `Brief.broader` is EI's own wider phrasing,
        # written in the same call as the precise one and costing nothing
        # extra to have. §109.
        wider = (getattr(plan.brief, "broader", "") or "").strip() or query
        # `research.ladder()` is the one definition of which rungs exist and
        # in what order, and it leaves out any that cannot serve - a GDELT
        # that is switched off is not a rung. The health report and the
        # startup warning read the same function, so what a deployment is
        # told will happen is what happens.
        for rung in research_mod.ladder(configured)[1:]:
            if packet:
                break
            # A rung the first one already asked, as its second look
            # (§258), would only be asked the same thing again.
            if rung in getattr(packet, "tried", ()):
                continue
            log.info("%s found nothing usable for %r; trying %s on %r before "
                     "writing", configured, query, rung, wider)
            better = await self._retrieve(wider, plan.brief, rung, plan.minutes,
                                          reference_name=reference,
                                          seen=getattr(plan, "heard_sources", ()))
            spent.append(better)
            if better:
                better.fell_back_from = configured
                packet = better
        if not packet and recall is not None and _agent_runs(notes, "contextualizer"):
            # How often an empty search had the archive holding something
            # (§370), counted when the recall ends - never waited for and
            # never handed to the writer: an empty search still gets no
            # archive (§316) until the archive may answer alone.
            from agents import contextualizer

            contextualizer.note_empty_search(recall)
            packet.archive = "no web sources"
            recall = None
        await research_mod.finish_history_look(packet, recall)
        _mark(notes, "retrieval_ready")

        if notes is not None:
            # The winning packet describes what the writer actually reads;
            # the totals below describe what the whole ladder cost. Each rung
            # keeps its own numbers rather than rolling them into the winner,
            # so nothing is counted twice when they are metered one by one.
            notes.research = packet.as_dict()
            notes.research["rungs"] = [r.backend for r in spent if r is not None]
            notes.research["searches"] = sum(
                r.searches for r in spent if r is not None)
            notes.research["cost"] = round(
                sum(r.cost for r in spent if r is not None), 4)
            notes.research["seconds"] = round(
                sum(r.seconds for r in spent if r is not None), 3)
            # **Every rung that ran is metered, including the ones that came
            # back empty.** A rung whose packet is discarded still spent, and
            # it is *most* likely to be discarded on exactly the episodes
            # that then get refused. Recording only the winner would report
            # the expensive failures as free.
            for rung in spent:
                if rung is None:
                    continue
                # The vendor's own reported cost where it gave one, its
                # published rate otherwise. **Only for the paid web
                # backends** (§258: Parallel, Perplexity):
                # `Usage.web_searches` is the column every paid search is
                # counted in, and filing GDELT's fetches under it would make
                # the one number `usage_report.py` prints about retrieval a
                # mixture of two things.
                if rung.backend in research_mod.WEB_BACKENDS:
                    notes.usage.add_research(rung.searches, rung.cost)
                # A searching model call's tokens, should a rung ever spend
                # them again. None does since §135; kept because metering a
                # rung is cheaper to leave right than to remember to restore.
                if rung.usage is not None:
                    notes.usage.add_model_call(settings.model, rung.usage)
        if not packet:
            # The episode is written from what the writer has, with no
            # sources on the player (§256) - the first symptom the owner
            # reported after §261, so it is on /admin's errors (§269).
            tried = ", ".join(dict.fromkeys(
                b for r in spent if r is not None
                for b in (list(getattr(r, "tried", None) or []) or [r.backend])))
            pipeline_errors.record("research", "no sources",
                                   f"every rung came back empty ({tried}) for "
                                   f"{query!r}", plan.query)
            return plan
        if notes is not None and packet.provenance is not None:
            notes.provenance = packet.provenance
        if notes is not None and packet.findings:
            notes.archive = {"subject": str(getattr(plan.brief, "subject", "")
                                            or ""),
                             "findings": list(packet.findings)}
        context = packet.context
        measured = story.as_evidence() if story else ""
        if measured:
            # After the articles: what was reported leads, and the
            # measurement says what the story is and why it is in front of
            # the listener now. Only beside real evidence - alone it is a
            # number with no story under it.
            context = f"{context.rstrip()}\n\n{measured}"
            if notes is not None:
                notes.research["story_measured"] = True
        return dataclasses.replace(plan, evidence=context,
                                   thin_on=tuple(packet.missing))

    async def _research_local(self, plan: EpisodePlan,
                              notes: ScriptNotes | None,
                              place_text: str) -> EpisodePlan:
        """The local ladder (§194): town, county, a web search on known outlets.

        The weather is asked for at the same time, because when the town
        has nothing the episode opens with that and then the weather, and
        waiting to find out before asking would put the weather call in
        front of the first word for nothing. It is used only then.
        """
        import local_news
        import places
        import weather

        place = await places.resolve(place_text)
        if place is None:
            town, region, country = places.split_name(place_text)
            place = places.Place(name=town, region=region, country=country,
                                 source="as typed")

        spent: list = []

        async def search(query: str, domains: tuple, must_name: str):
            # A web search on the known outlets (§194; Parallel since §258),
            # down the same web backends the ladder would use when one cannot
            # serve - never GDELT, which is off this path entirely.
            backends = [b for b in research_mod.ladder(settings.research_backend)
                        if b in research_mod.WEB_BACKENDS]
            tried: list = []
            last = None
            for backend in backends:
                # One that already ran as the last one's second look would
                # only be asked the same thing again.
                if backend in tried:
                    continue
                try:
                    # The town's country from the catalogue (§320):
                    # Parallel's `location`, Perplexity's `country`. A place
                    # only as typed is the model's, and is not sent.
                    packet = await research_mod.retrieve(
                        query, backend=backend, brief=plan.brief,
                        include_domains=domains, must_name=must_name,
                        country="" if place.source == "as typed"
                        else (getattr(place, "country", "") or ""))
                except Exception:  # noqa: BLE001 - see `_retrieve`
                    log.warning("the local %s rung failed for %r", backend,
                                query, exc_info=True)
                    continue
                spent.append(packet)
                tried.extend(packet.tried)
                last = packet
                if packet:
                    return packet
            return last

        forecast = None
        if place.located and settings.weather:
            forecast = asyncio.create_task(weather.forecast_for(place))
        local = await local_news.research_local(place, plan.brief, search=search)
        if forecast is not None:
            if local.gap:
                local.weather, weather_attempts = await forecast
                local.attempts.append(("weather", weather_attempts))
            else:
                forecast.cancel()
        _mark(notes, "retrieval_ready")

        packet = local.packet
        if notes is not None:
            for rung in spent:
                notes.usage.add_research(rung.searches, rung.cost)
            notes.research = (packet.as_dict() if packet is not None
                              else research_mod.Packet(backend="local").as_dict())
            notes.research["local"] = local.as_dict()
            if packet is not None and packet.provenance is not None:
                notes.provenance = packet.provenance
        log.info("local ladder for %r (%s): %s", plan.query, place.label,
                 ", ".join(f"{a[0]}={a[1]}" for a in local.attempts
                           if a[0] != "weather"))
        return dataclasses.replace(
            plan, local=local,
            evidence=packet.context if packet is not None else "",
            thin_on=tuple(getattr(packet, "missing", ()) or ()))

    async def _retrieve(self, query: str, brief, backend: str,
                        minutes: int = 0, story_hosts: tuple = (),
                        reference_name: str = "", seen: tuple = ()):
        """One rung of the retrieval ladder. Never raises.

        **Every failure is caught here, not just `ResearchUnavailable`.** A
        missing key raises that; a vendor 500, a timeout, a DNS failure, a
        rate limit and a malformed reply raise something else entirely, and
        `research.retrieve` does not wrap them. While the from-knowledge
        cover existed, an exception on this path was survivable - the cover
        was already speaking and the researched half just never arrived. With
        one stream it is the whole episode, so a five-second blip at a search
        vendor became a listener getting no audio at all.

        That is the availability rule this project already has, applied to
        the layer that replaced the one it was written for: a retriever that
        cannot serve produces an empty packet and the next rung is tried. It
        is never silent - the reason is logged and `fell_back_from` rides
        home on the packet, which reaches `notes.research` and the episode's
        own record.
        """
        try:
            # More evidence for a longer episode (`research.packet_size`).
            size = research_mod.packet_size(minutes) if minutes else {}
            if story_hosts:
                size = {**size, "story_hosts": tuple(story_hosts)}
            if reference_name:
                size = {**size, "reference_name": reference_name}
            if seen:
                size = {**size, "seen": tuple(seen)}
            return await research_mod.retrieve(query, backend=backend, brief=brief,
                                               **size)
        except research_mod.ResearchUnavailable as exc:
            log.warning("%s cannot retrieve (%s)", backend or "the backend", exc)
            pipeline_errors.record("research", f"{backend or 'backend'} unavailable",
                                   str(exc), query, pipeline_errors.NOTICE)
        except Exception as exc:  # noqa: BLE001 - see the docstring
            log.warning("%s failed while retrieving %r; continuing down the "
                        "ladder rather than failing the episode",
                        backend or "the backend", query, exc_info=True)
            pipeline_errors.record("research", f"{backend or 'backend'} failed",
                                   f"{type(exc).__name__}: {exc}", query)
        failed = research_mod.Packet(backend=backend or settings.research_backend)
        failed.fell_back_from = backend or settings.research_backend
        return failed

    async def understand(self, plan: EpisodePlan,
                         notes: ScriptNotes | None = None,
                         defer_framing: bool = False) -> EpisodePlan:
        """Work out what this request is, before anything is retrieved.

        `defer_framing` (§603): searchFAM's `prepare` takes the brief once
        the routing and search parts are in and awaits the framing
        (`episode_intelligence.finish`) after the evidence. Nobody else asks.

        Skipped in one case only: **a plan that already has a brief**, built
        by prefetch before the tap, which is the whole point of prefetch.

        Two other skips used to live here and both were bought with quality.
        The cover half of an answer-first episode was defined as the part
        that started before anything was known, so a brief in front of it was
        "precisely the wait it exists to cover" - there is no cover half now.
        And an unresearched episode was skipped because "EI's largest single
        product is the retrieval query, and an episode that retrieves nothing
        cannot spend it", which left the rest of the brief - the intent, the
        resolved subject, the story shape, what the writer must not assume -
        on the table to save a second. That reasoning was written down
        honestly ("the framing would still be worth something, and it is not
        worth a second of silence to get") and it is the trade this change
        reverses: the framing is what the opening is made of.
        """
        # Which agents work on an episode written ahead of the tap (§369):
        # prefetch and the editions never pass through the pipeline, which
        # asks for the search surface, so the ahead surface is asked here,
        # once. `netenyahu.OFF` while `AGENTS=0`, decided before anything is
        # read; no agent reads the answer yet.
        if (notes is not None and notes.agents is None
                and (getattr(notes, "ahead", False) or getattr(notes, "prefetch", False))):
            from agents import netenyahu

            notes.agents = netenyahu.for_episode("ahead", attached=bool(plan.attachments))
        if plan.brief is not None:
            return plan
        if not settings.episode_intelligence:
            return plan

        # Built before the tap, if a browse surface predicted this one. The
        # whole point of prefetching contextual relevance: the seconds it costs
        # on search are the seconds a warmed brief removes here, and a miss
        # costs one dictionary lookup.
        # Never for a chosen reading (§426): the warmed brief is the one that
        # did not know which thing was meant.
        warmed = (None if plan.reading
                  else prefetch.warm_brief(
                      plan.query, plan.minutes, plan.context,
                      # Prefetch and the editions finding a warmed brief is
                      # not a listener using one (§1039).
                      listener=_writer_path(notes) == "search"))
        if warmed is not None:
            log.info("using a brief warmed before the tap for %r", plan.query)
            _publish_title(notes, warmed)
            _take_c3p0_title(notes, warmed)
            plan = dataclasses.replace(
                plan, brief=episode_intelligence.place_category(warmed))
            _take_brief_names(plan)
            return plan

        ahead = notes is not None and (getattr(notes, "ahead", False)
                                       or getattr(notes, "prefetch", False))
        # Nando's candidates, listed once for the brief's call and the tie
        # call (§375). The tie call only where a listener waits and the
        # placement in `prepare` is sure to follow (review, §377): ahead of
        # the tap a prefetch or an edition can stop after the brief, and C3P0
        # there has the whole of `EI_AHEAD_EFFORT` to choose. Never waited for.
        if _agent_runs(notes, "categorizer"):
            from agents import categorizer

            nodes, _tie = categorizer.candidates_for(plan.query, plan.context, notes)
            notes.category_candidates = nodes
            # Nando decides (§379): his own call whenever nothing solid will
            # file the request and C3P0 is not choosing for him - not only on
            # ties. Beside the brief, read at placement, never waited for.
            # Ahead of the tap it is asked in `prepare`, where nobody waits.
            prior = categorizer.prior_for(plan.query, plan.context, notes)
            solid_tap = prior.node and prior.source in categorizer.SOLID
            # C3P0 chooses only when his call actually runs: on the split
            # brief (`EI_SPLIT`, as `episode_intelligence.understand` asks).
            # Switched on but not running, he is not choosing (§391).
            c3p0_chooses = (_agent_runs(notes, "contextualizer")
                            and bool(settings.ei_split))
            if nodes and not ahead and not solid_tap and not c3p0_chooses:
                notes.category_tie_task = asyncio.ensure_future(
                    categorizer.ask_tie(plan.query, nodes, notes))
        # `covered` only when there is some, so a call for anything that is
        # not a later daily edition is exactly the call it always was.
        extra = {"covered": plan.covered} if plan.covered else {}
        # Nobody waiting, more time (§268): only a listener in front of the
        # first word is held to `EI_TIMEOUT_SECONDS`.
        if ahead:
            extra["ahead"] = True
            # A caller that writes nothing when the answer is a result (§1039).
            if getattr(notes, "stop_on_result", False):
                extra["stop_on_result"] = True
        # The reading the listener chose (§426), only when there is one.
        if plan.reading:
            extra["reading"] = plan.reading
        # What the episode a Go Deeper follows said, so the search is aimed
        # past it. Only when there is one, so every other call is as it was.
        if getattr(plan, "heard", ""):
            extra["heard"] = plan.heard
        # The framing finished beside the research (§603): only where a
        # listener waits and `prepare` will finish it.
        if (defer_framing or getattr(notes, "framing_later", False)) and not ahead:
            extra["defer_framing"] = True
        lane = getattr(notes, "brief_lane", None) if ahead else None
        try:
            async with (lane.away() if lane is not None
                        else contextlib.nullcontext()):
                brief = await episode_intelligence.understand(
                    plan.query, plan.minutes, plan.context, notes, **extra)
        except BaseException:
            # A listener who left, or a brief that raised: the tie call goes
            # with it, never left running unread.
            task = getattr(notes, "category_tie_task", None)
            if task is not None:
                task.cancel()
            raise
        if plan.reading:
            brief.reading = plan.reading
        if notes is not None and getattr(brief, "framing_task", None) is not None:
            # So a listener who leaves takes the framing call with them.
            notes.pending_brief = brief
        _publish_title(notes, brief)
        _take_c3p0_title(notes, brief)
        # Contextualised (§311): where the request sits in the category
        # tree, in code - the category and subcategory of the search.
        plan = dataclasses.replace(
            plan, brief=episode_intelligence.place_category(brief))
        _take_brief_names(plan)
        # Ahead of the tap, Nando decides here, with the brief (§501): every
        # background path builds its brief through this method, and a brief
        # warmed at prefetch's default level is never prepared, so this is
        # the one place his decision reaches all of them.
        if ahead:
            plan = await _nando_decides_ahead(plan, notes)
        return plan

    async def live_lookup(self, plan: EpisodePlan,
                          notes: ScriptNotes | None = None) -> EpisodePlan:
        """Ask for a live state when the brief says the answer turns on one.

        Runs alongside retrieval rather than before it - see `prepare`. A score
        settles *what happened*; the packet is still what explains it, and
        neither reads the other, so waiting for one to start the other was
        latency nobody was buying anything with.

        The result is a `LiveLookup` rather than facts-or-None, so the writer
        can be told which of the seven things happened. `None` here means only
        that the question does not turn on a live state at all.
        """
        if plan.brief is None or plan.live is not None:
            return plan
        # As long as `LIVE_PATIENT_SECONDS` (§265): `prepare` stops waiting
        # for it once the evidence is in and its old ceiling has passed.
        result = await live_facts.lookup(
            plan.brief, notes, patience=float(settings.live_patient_seconds))
        _mark(notes, "live_ready")
        return plan if result is None else dataclasses.replace(plan, live=result)

    async def players_lookup(self, plan: EpisodePlan,
                             notes: ScriptNotes | None = None) -> EpisodePlan:
        """A player's or a team's report, on a sports question (§275).
        Started beside the scoreboard by `prepare`, and waited for the same
        way: never longer than its own clock past the evidence."""
        if plan.brief is None or plan.players is not None:
            return plan
        try:
            result = await live_facts.players(
                plan.brief, notes, patience=float(settings.live_patient_seconds))
        except Exception:  # noqa: BLE001 - a report is never worth an episode
            log.warning("the player lookup failed; writing without one",
                        exc_info=True)
            return plan
        return plan if result is None else dataclasses.replace(plan, players=result)

    async def forecast_lookup(self, plan: EpisodePlan,
                              notes: ScriptNotes | None = None) -> EpisodePlan:
        """What prediction markets expect, when the brief says the answer
        turns on an outcome (§211). Started beside retrieval by `prepare`,
        which waits at most `FORECAST_GRACE_SECONDS` past the evidence."""
        if plan.brief is None or plan.forecast is not None:
            return plan
        try:
            result = await live_facts.forecast(plan.brief, notes)
        except Exception:  # noqa: BLE001 - a forecast is never worth an episode
            log.warning("the forecast lookup failed; writing without one",
                        exc_info=True)
            return plan
        return plan if result is None else dataclasses.replace(plan, forecast=result)

    async def prepare(self, plan: EpisodePlan,
                      notes: ScriptNotes | None = None) -> EpisodePlan:
        """`_prepare`, and a framing left running is never left behind
        (§603): a listener who leaves, or a step that raises, cancels it."""
        try:
            return await self._prepare(plan, notes)
        except BaseException:
            episode_intelligence.abandon(getattr(notes, "pending_brief", None))
            if notes is not None:
                notes.pending_brief = None
            raise

    async def _prepare(self, plan: EpisodePlan,
                       notes: ScriptNotes | None = None) -> EpisodePlan:
        """Everything that happens before a word is written.

        Understand, then look up, then retrieve - in that order, because each
        step feeds the next: the brief decides what is searched and how fresh it
        must be, and the live lookup only knows which domain to ask once the
        brief has named one.

        Its own method so a caller can see, time and skip the whole of the
        pre-writing phase, the same reason `research` was split out.
        """
        # The writer's instructions cached while the brief and the search
        # run, when its cache has gone cold (§270). Never awaited.
        if plan.search and getattr(self, "client", None) is not None:
            writer_warm.warm_if_cold(self.client, notes)
        _mark(notes, "brief_start")
        try:
            # The framing finished beside the research (§603), asked on the
            # notes so any `understand` - a subclass's, a test's - is called
            # exactly as before.
            if notes is not None:
                notes.framing_later = True
            plan = await self.understand(plan, notes)
            # Already marked when the understanding half answered (§288); a
            # warmed, degraded or switched-off brief is understood here.
            _mark(notes, "brief_understood")
            _mark(notes, "brief_ready")
            # A name that means two things and nobody chose (decided item 15,
            # §426): asked before any plugin, Sonic included, is called.
            plan = _settle_reading(plan, notes)
            # Which teams the request means (§1028): in code, no wait.
            team_resolver.at_request(plan, notes)
            _ask_which_team(plan, notes)
            # And the brief says those teams, by names only they have, before
            # anything is searched or asked for from it (§1029).
            plan = team_identity.in_brief(plan, notes)
            # Public figures only (decided item 16, §431): is the person
            # this is about known to the reference look? Before any search.
            await _public_look(plan, notes)
            # A brief that named no live domain still asks a provider when the
            # question names something one covers (§265) - decided in code,
            # spending nothing, and changing nothing but who is asked.
            if plan.brief is not None and not getattr(plan.brief, "live_domain", "") \
                    and not getattr(notes, "prefetch", False):
                routed = copy.copy(plan.brief)
                live_route.apply(routed, plan.query)
                if getattr(routed, "live_route", ""):
                    log.info("live route: %s for %r (%s)", routed.live_route,
                             plan.query, routed.live_route_why)
                    plan = dataclasses.replace(plan, brief=routed)
            # The brief the voice's register is decided from (§792): its
            # subject and category, read by the pipeline at the first chunk.
            if notes is not None:
                notes.register_brief = plan.brief
            # C3P0's plan, in code first (§370): what the brief and the code
            # routes above already decided, as one `ResearchPlan`. Only when the
            # contextualizer works on this episode; microseconds, no I/O.
            if _agent_runs(notes, "contextualizer"):
                from agents import contextualizer

                notes.research_plan = contextualizer.from_brief(plan.brief, plan.query)
            # Nando's node at the request (§371): in code from the brief, before
            # anything is researched, and on the live track at once so the
            # player's picture is the node's from the first word. Never waits.
            if _agent_runs(notes, "categorizer"):
                from agents import categorizer

                # The tie call is read - or cancelled if still running - every
                # time, whether or not C3P0 picked (review, §376): never left
                # running for an answer nobody will read.
                tie = categorizer.tie_answer(notes.category_tie_task)
                notes.category_tie_task = None
                said = getattr(plan.brief, "contextualized", None) or {}
                unsure = bool(said.get("ambiguous"))
                field = categorizer.provider_field(plan.query)
                prior = categorizer.prior_for(plan.query, plan.context, notes)
                # His own choice made ahead of the tap (§501), carried by a
                # warmed brief to the tap that takes it, or by the brief an
                # edition or a prefetch built a moment ago.
                ahead_pick = "" if unsure else getattr(plan.brief, "category_pick", "")
                pick = ("" if unsure else said.get("node", "")) or tie or ahead_pick
                placed = categorizer.place(plan.brief, plan.query, field, prior, pick,
                                           unsure=unsure)
                if pick and pick in (tie, ahead_pick) and not plan.reading:
                    # Never a guess (decided item 15, §426, settling §377):
                    # his tie call does not choose between the readings of a
                    # name code left undecided. C3P0 asks the listener; until
                    # one is chosen it is filed as if the call had not
                    # answered - broader, or nowhere.
                    bare = categorizer.suggest(plan.brief, plan.query, field, prior, "",
                                               unsure)
                    if bare.ambiguous:
                        placed = categorizer.place(plan.brief, plan.query, field,
                                                   prior, "", unsure=unsure)
                ahead_now = bool(getattr(notes, "ahead", False)
                                 or getattr(notes, "prefetch", False))
                if (not placed.node and ahead_now and not unsure
                        and not said.get("node") and placed.candidates
                        and not placed.ambiguous
                        and not getattr(notes, "category_ahead_asked", False)):
                    # Ahead of the tap nobody waits: Nando's own call is
                    # simply awaited, within its own time limit (§379).
                    pick = await categorizer.ask_tie(plan.query, placed.candidates, notes,
                                                     ahead=True)
                    if pick:
                        placed = categorizer.place(plan.brief, plan.query, field, prior,
                                                   pick, unsure=unsure)
                filed = team_identity.category(placed.node, notes, plan.query)
                if filed != placed.node and (placed.how or "").split("~")[0] != "provider":
                    notes.filed_before_teams = placed.node
                    placed = dataclasses.replace(placed, node=filed)
                notes.category_placement = placed
                notes.category_prior_seen = prior
                if placed.node and notes.caption_key:
                    live_captions.publish_category(notes.caption_key, placed.node)
        except BaseException:
            # Anything between the brief and the placement that raises takes
            # Nando's tie call with it: never left running unread (§378).
            task = getattr(notes, "category_tie_task", None)
            if task is not None:
                task.cancel()
            raise

        # **Concurrent, and verified independent before it was made so.** Both
        # read `plan.brief` and neither reads the other's output: `live_lookup`
        # takes `brief.live_domain` and `research` takes `brief.retrieval`,
        # `recency_days` and `must_establish`. Sequentially the live call added
        # its whole latency on top of retrieval, in front of the first word,
        # for nothing. They are merged field-by-field rather than chained
        # because each returns a copy derived from the *same* input plan.
        _mark(notes, "evidence_start")
        # The forecast (§211) starts with them and **never holds the first
        # word**: once the evidence is in it gets `FORECAST_GRACE_SECONDS`
        # more, then the episode goes without it.
        forecast_task = asyncio.ensure_future(self.forecast_lookup(plan, notes))
        # **The live lookup may take as long as the search does** (§265).
        # It used to stop at `LIVE_TOTAL_TIMEOUT_SECONDS` while retrieval,
        # beside it, usually ran longer - so a scoreboard that needed four
        # seconds was abandoned two seconds before the first word could have
        # used it. It now has up to `LIVE_PATIENT_SECONDS`, and once the
        # evidence is in it is waited for only until its old ceiling: the
        # first word never waits longer for it than it did.
        live_began = time.monotonic()
        domain = live_route.domain_of(plan.brief)
        live_task = asyncio.ensure_future(self.live_lookup(plan, notes))
        # A player's or a team's report (§275), beside the scoreboard.
        players_task = asyncio.ensure_future(self.players_lookup(plan, notes))
        # When the lookup itself finished, not when the search beside it did
        # (review, §273): it is awaited only after the search.
        live_done: list = []
        live_task.add_done_callback(lambda _t: live_done.append(time.monotonic()))
        # **The evidence cut** (§270) starts the moment the packet is in and
        # runs beside the wait for the live lookup and the forecast that
        # follows, so the part of its second that wait already took is free.
        digest_task = None
        path = _writer_path(notes)
        try:
            searched_at = time.monotonic()
            research_plan = await self.research(plan, notes)
            if plan.search and not plan.evidence and str(getattr(
                    plan.brief, "live_domain", "") or "") != "weather":
                pipeline_errors.step(
                    "search", path,
                    "sources" if research_plan.evidence else "no_sources",
                    time.monotonic() - searched_at)
            # Only for a packet this call retrieved: a plan prepared twice
            # (`write.py` prints one, then streams it) is cut once (review,
            # §273), and keeps the cut it already has.
            if not plan.evidence and evidence_digest.wanted(research_plan):
                _mark(notes, "digest_start")
                digest_task = asyncio.ensure_future(evidence_digest.digest(
                    research_plan, notes,
                    ahead=bool(notes is not None and (
                        getattr(notes, "ahead", False)
                        or getattr(notes, "prefetch", False)))))
            live_plan = await _live_by(live_task, plan, domain, live_began)
            players = await _players_by(players_task, live_began)
            if live_plan.live is not None:
                pipeline_errors.step("live lookup", path,
                                     str(getattr(live_plan.live, "outcome", "") or ""),
                                     (live_done[0] if live_done
                                      else time.monotonic()) - live_began)
        except BaseException:
            # A listener who leaves, or a lookup that raised, ends both: a
            # shielded wait does not cancel what it shields.
            forecast_task.cancel()
            live_task.cancel()
            players_task.cancel()
            if digest_task is not None:
                digest_task.cancel()
            raise
        # **A route only asks** (§265): a lookup code routed reaches the
        # writer only when it answered. A miss would hand the writer the
        # "no live state" block and switch on the score guard - for a
        # question the brief never said turned on one - so it is kept for
        # the record and nothing else.
        routed_miss = None
        live = live_plan.live
        if (live is not None and live.outcome != live_facts.FACTS
                and not getattr(plan.brief, "live_domain", "")
                and getattr(plan.brief, "live_route", "")):
            routed_miss, live_plan = live, dataclasses.replace(live_plan, live=None)
        forecast = None
        cut = getattr(plan, "evidence_digest", "") or ""
        try:
            try:
                forecast = (await asyncio.wait_for(
                    asyncio.shield(forecast_task), FORECAST_GRACE_SECONDS)).forecast
            except asyncio.TimeoutError:
                forecast_task.cancel()
                log.info("forecast: not back when the evidence was; writing "
                         "without it")
            if digest_task is not None:
                # Never raises, and holds the first word no longer than its
                # own ceiling (`EVIDENCE_DIGEST_TIMEOUT_SECONDS`).
                result = await digest_task
                _mark(notes, "digest_ready")
                cut = result.text
                if notes is not None and isinstance(notes.research, dict):
                    notes.research["digest"] = result.as_dict()
        except BaseException:
            # A listener who leaves while these are awaited ends them too
            # (review, §273): a shielded wait does not cancel what it shields.
            forecast_task.cancel()
            if digest_task is not None:
                digest_task.cancel()
            raise
        _mark(notes, "evidence_ready")
        if notes is not None:
            notes.sourced_at = time.time()
        plan = dataclasses.replace(
            plan, live=live_plan.live, evidence=research_plan.evidence,
            evidence_digest=cut,
            thin_on=research_plan.thin_on, local=research_plan.local,
            forecast=forecast, players=players)
        # Unknown to the reference look and not named in the reporting
        # either: a private person, and no episode (§431).
        _refuse_private(plan, notes)

        # The weather the local ladder fetched when the town had nothing
        # (§194) reaches the writer the way any live state does - one block,
        # the forecast wording, credited on the sources panel.
        local = plan.local
        if local is not None and getattr(local, "weather", None) is not None \
                and plan.live is None:
            plan = dataclasses.replace(plan, live=live_facts.LiveLookup(
                "weather", live_facts.FACTS, facts=local.weather,
                detail=local.weather.source))

        # No refusal here (§256, the owner's direction): an episode whose
        # research came back empty is still written, from what the writer
        # has - the §109 "could not reach a single source" popup is gone.

        # What the episode turned out to be built from, sent home on `notes`
        # because the caller's plan is the unprepared one and cannot see any of
        # this. The cache TTL is decided from these - see `cache.ttl_for` and
        # PROBLEMS.md §89.
        if notes is not None:
            notes.outcome_dependent = bool(
                getattr(plan.brief, "outcome_dependent", False))
            notes.recency_days = int(getattr(plan.brief, "recency_days", 0) or 0)
            notes.live_domain = str(getattr(plan.brief, "live_domain", "") or "")
            if plan.live is not None and plan.live.domain == "weather":
                # Weather decides how long the episode stays current (§194).
                notes.live_domain = "weather"
            elif (plan.live is not None and not notes.live_domain
                    and plan.live.outcome == live_facts.FACTS):
                # A scoreboard code routed to (§265) answered: the window is
                # the evidence's, so a sports update short of `final` is
                # never current - as it is when the brief named the domain.
                notes.live_domain = plan.live.domain
            notes.intent = str(getattr(plan.brief, "intent", "") or "")
            if plan.live is not None:
                notes.live_status = plan.live.status
                if notes.live_status == live_facts.FINAL and getattr(
                        getattr(plan.live, "facts", None), "moving", False):
                    # A league's latest results (§883 review): settled game by
                    # game, but the set is not - current only as long as a
                    # preview is, never a final's week.
                    notes.live_status = live_facts.SCHEDULED
                notes.live_outcome = plan.live.outcome

            # Everything that contributed, gathered in one place for the app.
            # The live provider is credited only when it actually answered -
            # one that failed or returned something too stale to use did not
            # contribute, and listing it would claim corroboration that never
            # happened.
            import provenance as provenance_mod

            if notes.provenance is None:
                notes.provenance = provenance_mod.Provenance()
            live_source = provenance_mod.from_live(plan.live)
            if live_source is not None:
                notes.provenance.add(live_source)
            players_source = provenance_mod.from_live(plan.players)
            if players_source is not None:
                notes.provenance.add(players_source)
            forecast_source = provenance_mod.from_live(plan.forecast)
            if forecast_source is not None:
                notes.provenance.add(forecast_source)
            for attached in provenance_mod.from_attachments(plan.attachments):
                notes.provenance.add(attached)
            # The live providers' data, for the history archive (§313):
            # final results, market states and player reports, kept once
            # the episode is cached (`history_archive.after_episode`).
            import history_archive

            live_kept = history_archive.live_records(plan.live, plan.players)
            if live_kept:
                carried = notes.archive or {
                    "subject": str(getattr(plan.brief, "subject", "") or ""),
                    "findings": []}
                carried["live"] = live_kept
                notes.archive = carried
            _publish_sources(notes)
            # A team the request left open, against the headlines (§1028).
            team_resolver.after_research(notes, plan.evidence)
            team_identity.file_again(notes, plan.query)
        # Which live provider this episode was routed to and what it said
        # (§264), one row for /admin. In memory; written off this path.
        live_routing.record(plan.query, plan.brief,
                            routed_miss if plan.live is None else plan.live)
        # The brief's framing (§603): finished beside the research, awaited
        # here, before anything reads it - the writer, Shakespeare, the
        # quality record. Usually already in; at once when there is none.
        if getattr(plan.brief, "framing_task", None) is not None:
            _mark(notes, "framing_wait")
            await episode_intelligence.finish(plan.brief)
            _mark(notes, "framing_ready")
        if notes is not None:
            notes.pending_brief = None
            # Which team is which, for whoever writes (§1029).
            plan = dataclasses.replace(plan, teams=team_identity.block(notes))
        # Shakespeare's plan (§437), once both packets are in.
        plan = await _with_editor(plan, notes)
        # The length a browse episode needs (rule:content-driven-length),
        # decided from the material, ahead of the tap. A legacy plan - every
        # search and Go Deeper - is returned as it came.
        return await self._with_length(plan, notes)

    # -- content-driven length (rule:content-driven-length) ---------------
    async def _with_length(self, plan: EpisodePlan,
                           notes: ScriptNotes | None = None) -> EpisodePlan:
        """The plan with the editor's beats and the budget they produce, for
        a content-driven episode written ahead of the tap. Unchanged for
        every other plan - searchFAM and Go Deeper are never content-driven -
        and for a tap, whose planner runs beside its writer (`_written`).
        Never raises."""
        if (getattr(plan, "length_mode", "") != "content_driven"
                or plan.length_plan is not None or not _length_ahead(notes)):
            return plan
        import length_planner

        lp = await length_planner.plan_length(self, plan, notes,
                                              plan.length_kind or "", tap=False)
        return _apply_length(plan, lp, notes, path="ahead")

    async def widen_for_length(self, plan: EpisodePlan,
                               notes: ScriptNotes | None, thin_reason: str = ""):
        """Phase 3B: one widened retrieval pass for a thin browse episode -
        EI's broader question over a wider window, for *real* information
        (what is scheduled next, the data point and how it compares, a
        reaction, the line of background the lead needs). The plan with the
        new material after the old, or None when it found nothing. One
        search, never a model call; metered; never raises."""
        try:
            brief = plan.brief
            subject = str(getattr(brief, "subject", "") or "").strip()
            wider = (str(getattr(brief, "broader", "") or "").strip()
                     or subject or plan.query)
            days = int(getattr(brief, "recency_days", 0) or 0)
            if brief is not None and days:
                brief = dataclasses.replace(
                    brief, recency_days=max(research_mod.retry_window(days) * 2, 14))
            backend = settings.research_backend
            with team_identity.screening(notes):
                packet = await self._retrieve(wider, brief, backend, plan.minutes)
            if notes is not None and packet is not None:
                if packet.backend in research_mod.WEB_BACKENDS:
                    notes.usage.add_research(packet.searches, packet.cost)
                if packet.provenance is not None:
                    if notes.provenance is None:
                        import provenance as provenance_mod

                        notes.provenance = provenance_mod.Provenance()
                    for item in packet.provenance.items:
                        notes.provenance.add(item)
            if not packet:
                log.info("LENGTH widened retrieval found nothing for %r (%s)",
                         plan.query, thin_reason)
                return None
            added = ("\n\nMore material, from a wider search"
                     + (f" (the first was thin: {thin_reason})" if thin_reason else "")
                     + f":\n{packet.context.strip()}")
            return dataclasses.replace(
                plan, evidence=(plan.evidence or "") + added,
                evidence_digest=((plan.evidence_digest + added)
                                 if plan.evidence_digest else ""))
        except Exception:  # noqa: BLE001 - a wider look never costs an episode
            log.warning("widened retrieval failed for %r", plan.query, exc_info=True)
            return None

    async def settle_length(self, plan: EpisodePlan, notes: ScriptNotes | None,
                            sentences: list) -> list:
        """Phase 5 for a script written ahead of the tap, before it is kept:
        the deterministic checks and, when one asks for it, the one combined
        repair - a whole rewrite by the episode's own writer, kept only when
        it is better. Sentences unchanged for a legacy plan. Never raises."""
        if (notes is not None and sentences
                and getattr(notes, "structured_stream", None) is not None):
            sentences = await self._settle_structure(plan, notes, sentences)
            sentences = await self._settle_teams(plan, notes, sentences)
            return await self._settle_facts(plan, notes, sentences)
        sentences = await self._settle_teams(plan, notes, sentences)
        lp = getattr(notes, "length_plan", None) if notes is not None else None
        if lp is None or not sentences:
            return sentences
        import episode_length as L

        try:
            text = " ".join(str(x) for x in sentences)
            checks = L.validate(text, lp)
            record = notes.length if isinstance(notes.length, dict) else {}
            record["checks"] = [c.name for c in checks]
            record["repairs"] = []
            ask = L.repair_instruction(checks, lp)
            budget_left = (int(L.config().get("max_llm_calls_per_episode", 4))
                           - int(lp.llm_calls) - 1)
            if ask and budget_left >= 1 and getattr(self, "client", None) is not None:
                repaired = await self._length_repair(plan, notes, sentences, ask, lp)
                if repaired:
                    after = L.validate(" ".join(repaired), lp)
                    asked = {c.name for c in checks if c.repair}
                    still = {c.name for c in after if c.repair}
                    if len(still & asked) < len(asked) and not (still - asked):
                        record["repairs"] = sorted(asked)
                        record["fixed"] = sorted(asked - still)
                        if "over_ceiling" in asked and "over_ceiling" not in still:
                            lp = L.apply_repair_outcome(lp, checks)
                            notes.length_plan = lp
                            record["held_beats"] = lp.held_record()
                            record["held"] = len(lp.held)
                        sentences, checks = repaired, after
                        record["checks_after"] = [c.name for c in after]
                    else:
                        record["repairs"] = sorted(asked)
                        record["repair_rejected"] = sorted(still)
            final = L.count_words(" ".join(str(x) for x in sentences))
            record["final_words"] = final
            record["estimated_sec"] = L.estimated_seconds(final)
            if any(c.name == "over_ceiling" for c in checks):
                # Plain text, streamed: no beat is dropped in code. Accepted
                # and logged (the spec's streaming exception).
                record["accepted_over_ceiling"] = True
            notes.length = record
            log.info("LENGTH checked %r: %s", plan.query,
                     {k: record.get(k) for k in ("status", "budget_words", "final_words",
                                                 "checks", "repairs")})
        except Exception:  # noqa: BLE001 - a check never costs an episode
            log.warning("length checks failed for %r", plan.query, exc_info=True)
        return sentences

    async def _settle_structure(self, plan: EpisodePlan, notes: ScriptNotes,
                                sentences: list) -> list:
        """A structured script written ahead (§882): its limits were held as
        it streamed - sentences past a section's limit unspoken, body
        paragraphs dropped from the bottom at the cap. When the script as
        written broke one, one revision, asked with the exact numbers, kept
        only when it breaks fewer and still has its lede and close; else the
        trimmed script stands. Never raises; never more than one call."""

        stream = notes.structured_stream
        record = notes.length if isinstance(notes.length, dict) else {}
        import script_edits

        try:
            # §1012: only the sentences at fault, or the whole script again.
            edits = script_edits.on() and stream.mode != "prose"
            ask = (script_edits.ask(stream) if edits
                   else structured_script.revise_instruction(stream))
            record["violations"] = stream.violations()
            record["revised"] = False
            if ask and getattr(self, "client", None) is not None:
                started = time.monotonic()
                beside = ""
                if edits:
                    # The live state, which the whole-script rewrite is not
                    # shown: it told a game in progress as a preview (§1012).
                    from agents import supervisor_facts

                    beside = supervisor_facts.beside(
                        getattr(notes, "length_source_plan", None) or plan)
                revised, again = await self._structured_revision(
                    plan, notes, sentences, stream, ask, edits=edits, beside=beside)
                if again is not None:
                    before, after = len(stream.violations()), len(again.violations())
                    whole = (again.sections["lede"].spoken
                             and again.sections["close"].spoken)
                    if revised and whole and after < before:
                        sentences = revised
                        record["revised"] = True
                        record["structure"] = again.record()
                        record["violations_after"] = again.violations()
                        notes.structured_stream = again
                    else:
                        record["revision_rejected"] = after
                # A paid rewrite that was thrown away was counted nowhere.
                stop = (record.get("revision") or {}).get("stop")
                pipeline_errors.step(
                    "rewrite", _writer_path(notes),
                    "ok" if record["revised"] else
                    "out_of_room" if stop == "max_tokens" else
                    "failed" if stop is None else "not_better",
                    time.monotonic() - started)
            import episode_length as L

            final = L.count_words(" ".join(str(x) for x in sentences))
            record["final_words"] = final
            record["estimated_sec"] = L.estimated_seconds(final)
            notes.length = record
            log.info("LENGTH structured %r: %s", plan.query,
                     {k: record.get(k) for k in ("final_words", "revised",
                                                 "revision_rejected")}
                     | {"violations": len(record.get("violations") or [])})
        except Exception:  # noqa: BLE001 - a check never costs an episode
            log.warning("structure checks failed for %r", plan.query, exc_info=True)
        return sentences

    async def _settle_teams(self, plan: EpisodePlan, notes: ScriptNotes | None,
                            sentences: list) -> list:
        """A script about the wrong team (§1030), rewritten once by its own
        writer and kept only when that mended it. The same list, and no call,
        for every other episode. Before the fact check, which then reads what
        this wrote. Never raises."""
        if notes is None or not sentences or getattr(self, "client", None) is None:
            return sentences
        try:
            sentences = team_gate.settle(sentences, notes)
            found = team_gate.check(plan, notes, sentences)
            if not found:
                return sentences
            stream, said = notes.structured_stream, [f"{f.what}: {f.detail}" for f in found]
            asked = team_gate.ask(found, notes)
            if stream is not None and stream.mode != "prose":
                from agents import supervisor_facts

                source = getattr(notes, "structured_plan", None) or plan
                revised, again = await self._structured_revision(
                    source, notes, sentences, stream, asked,
                    lead="An editor read it and found this fault:",
                    beside=supervisor_facts.beside(source), kept_as="team_revision")
                good = bool(revised and again is not None
                            and again.sections["lede"].spoken
                            and again.sections["close"].spoken
                            and len(again.violations()) <= len(stream.violations()))
            else:
                revised, again = await self._length_repair(
                    plan, notes, sentences, asked, None), None
                good = bool(revised)
            revised = team_gate.settle(revised, notes) if good else sentences
            good = good and not team_gate.check(plan, notes, revised)
            team_gate.note(notes, first=said, rewritten=good)
            team_gate.SINCE_BOOT["rewritten" if good else "not_mended"] += 1
            log.warning("teams: %r was rewritten (%s): %s", plan.query,
                        "mended" if good else "still wrong", "; ".join(said))
            if not good:
                return sentences
            if again is not None:
                notes.structured_stream = again
            # Named from what the first script turned out to be about.
            notes.title = team_identity.title(notes.title, notes, " ".join(map(str, revised)))
            return revised
        except Exception:  # noqa: BLE001 - a check never costs an episode
            log.warning("the team check failed for %r", plan.query, exc_info=True)
            return sentences

    async def _settle_facts(self, plan: EpisodePlan, notes: ScriptNotes,
                            sentences: list) -> list:
        """Mclovin's one read of the finished script against the packets, and
        what follows from it (§990, `agents/supervisor_facts.py`): the writer's
        rewrite, one more read, and a body sentence still unsupported left
        out. The same list while it is off, for a tap, and whenever anything
        goes wrong. Never raises, and never leaves an episode unkeepable."""
        from agents import supervisor_facts as facts

        if not (facts.switched_on() and _length_ahead(notes)
                and _agent_runs(notes, "supervisor")):
            return sentences
        if facts.allowed():
            facts.count("not_allowed")          # `/api/health` says why
            return sentences
        before, stream = sentences, notes.structured_stream
        started = time.perf_counter()
        record: dict = {"outcome": "failed", "flagged": []}
        try:
            # The plan the writer wrote from: a script streamed one at a time
            # is handed over with the plan from before anything was researched.
            source = getattr(notes, "structured_plan", None) or plan
            said = facts.lines(stream, sentences)
            found = (await facts.read(source, said, notes)
                     if said and str(getattr(source, "evidence", "") or "").strip() else None)
            if found is None:
                record["outcome"] = "unread"
                return sentences
            record["flagged"] = [{"text": line.text[:240], "part": line.part,
                                  "fault": note.fault, "verdict": note.verdict,
                                  "why": note.why[:300]} for line, note in found]
            wrong = [f for f in found if f[1].verdict == "unsupported"]
            record["outcome"] = "clean" if not wrong else "stands"
            if not wrong:
                return sentences
            revised, again, broke = await self._facts_rewrite(
                plan, notes, sentences, stream, said, wrong, source)
            if again is None:
                record["refused"] = [b[:200] for b in broke][:6]
            if again is not None:
                sentences, notes.structured_stream = revised, again
                record["outcome"] = "rewritten"
                left = await facts.read(source, facts.lines(again, revised), notes)
                record["read_again"] = left is not None
                # "Still not supported" (mclovin.md, always 10): one he was asked
                # about, or one the rewrite wrote. A sentence he let stand the
                # first time, unchanged, is not left out on a second opinion
                # the writer never saw (§992).
                stood = {x.text for x in said} - {line.text for line, _note in wrong}
                wrong = [f for f in left or [] if f[1].verdict == "unsupported"]
                record["second_thoughts"] = sum(f[0].text in stood for f in wrong)
                wrong = [f for f in wrong if f[0].text not in stood]
                record["still"] = [line.text[:240] for line, _note in wrong]
            kept, dropped = facts.leave_out(sentences, wrong, facts.lines(
                notes.structured_stream, sentences))
            if dropped and any(x.part == "body" for x in facts.lines(
                    notes.structured_stream, kept)) and not incomplete_reason(plan, notes, kept):
                sentences, record["left_out"] = kept, dropped
                if record["outcome"] == "stands":
                    record["outcome"] = "left out"
            return sentences
        except Exception:  # noqa: BLE001 - a read never costs an episode
            log.warning("Mclovin's read of the script failed for %r", plan.query,
                        exc_info=True)
            notes.structured_stream, sentences = stream, before
            record["outcome"] = "failed"
            return sentences
        finally:
            facts.count(record["outcome"].replace(" ", "_"))
            pipeline_errors.step("script read", "ahead", record["outcome"],
                                 time.perf_counter() - started)
            length = notes.length if isinstance(notes.length, dict) else {}
            length["facts"] = record
            if sentences is not before:
                import episode_length as L

                final = L.count_words(" ".join(str(x) for x in sentences))
                length.update(final_words=final, estimated_sec=L.estimated_seconds(final))
            notes.length = length

    async def _facts_rewrite(self, plan: EpisodePlan, notes: ScriptNotes, sentences: list,
                             stream, said: list, wrong: list, source) -> tuple:
        """The writer's rewrite of what the packets do not support: kept only
        whole, long enough to keep, breaking no more limits than the script it
        replaces, and with no new sentence Mclovin's own checks fail.
        `([], None, [why])` when neither try was."""
        import ear_rules
        from agents import supervisor_checks
        from agents import supervisor_facts as facts

        spoken = facts.as_said(stream, said)
        # A rule of rhythm (§980) never costs a true sentence: "these come after
        # accuracy" (`ear_rules.note`). The writer still has them in its rules.
        with ear_rules.using(False):
            limits, broke = len(spoken.violations()), []
        old = {" ".join(str(s).split()) for s in sentences}
        for _ in range(facts.REWRITES):
            revised, again = await self._structured_revision(
                source, notes, sentences, spoken,
                facts.ask_for(wrong, stream.s.max_sentence_words, broke),
                lead="An editor read it against the material and found these faults:",
                beside=facts.beside(source), timeout=facts.REWRITE_SECONDS,
                room={"max_tokens": facts.REWRITE_TOKENS,
                      "output_config": {"effort": "medium"}},
                kept_as="facts_revision")
            if again is None or not revised:
                broke = broke or ["It was not in the sections asked for."]
                continue
            with ear_rules.using(False):
                broke = again.violations()
            whole = again.sections["lede"].spoken and again.sections["close"].spoken
            fits = whole and len(broke) <= limits
            if not whole:
                broke = [*broke, "It had no lede or no close."]
            checker = supervisor_checks.Checker(source, None)
            for sentence in revised:
                if " ".join(str(sentence).split()) in old:
                    continue
                verdict = checker.check(str(sentence))
                if verdict.failing:
                    fits = False
                    broke.append(f'"{str(sentence)[:160]}": {verdict.reasons()}.')
            now, notes.structured_stream = notes.structured_stream, again
            short = incomplete_reason(plan, notes, revised)
            notes.structured_stream = now
            if short:
                broke.append(f"It was not whole: {short}.")
            elif fits:
                return revised, again, []
        return [], None, broke

    async def _structured_revision(self, plan: EpisodePlan, notes, sentences: list,
                                   stream, ask: str, *,
                                   lead: str = "It broke these limits:", beside: str = "",
                                   room: dict | None = None, timeout: float = 60,
                                   kept_as: str = "revision", edits: bool = False) -> tuple:
        """The one revision: the object as written, every limit it broke with
        its numbers, and the material. `(sentences, stream)` read by a fresh
        structured reader - so every guard runs again - or `([], None)`.
        `beside` is what the writer had next to the packets, for a rewrite
        asked about facts (§990); `room` what it may spend; `kept_as` where
        its record goes on `notes.length`. With `edits` the answer is only the
        sentences it changes, put in by code (§1012, `script_edits`)."""
        import json

        import script_edits

        model, _effort = writer_for(notes)
        source = getattr(notes, "length_source_plan", None) or plan
        credit = ""
        if sentences and "powered by Tiingo" in str(sentences[-1]):
            credit = str(sentences[-1])
        tags = getattr(stream, "format", "json") == "tags"
        material = (source.evidence_digest or source.evidence
                    or getattr(notes, "written_from", "") or "")[:24000]
        content = (
            ("You wrote this FAM episode, numbered here by part:\n<script>\n"
             + script_edits.numbered(stream.contract_script()) if edits else
             "You wrote this FAM episode in tagged sections:\n<script>\n"
             + stream.as_text() if tags else
             "You wrote this FAM episode as a JSON object:\n<script>\n"
             + json.dumps(stream.as_json(), ensure_ascii=False, indent=1))
            + "\n</script>\n\nThe material it was written from:\n<material>\n"
            + (beside + "\n\n" if beside else "")
            + material
            + f"\n</material>\n\n{lead}\n" + ask
            + ("" if edits else "\n\nReply with the revised tagged sections alone, the same six "
               "sections in the same order, nothing escaped: no notes, no markers, "
               "nothing after </close>. Never add anything that is not in the "
               "material." if tags else
               "\n\nReply with the revised JSON object alone, the same six fields "
               "in the same order: no notes, no markers, nothing after it. Never "
               "add anything that is not in the material."))
        try:
            message = await asyncio.wait_for(self.client.messages.create(
                model=model, system=writer_system(True),
                messages=[{"role": "user", "content": content}],
                **(room or _revision_room(_effort))), timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            log.warning("structure revision failed for %r: %s", plan.query, exc)
            return [], None
        if notes is not None:
            notes.usage.add_model_call(model, getattr(message, "usage", None))
        text = "".join(
            getattr(b, "text", "") or "" for b in (getattr(message, "content", None) or [])
            if getattr(b, "type", "") == "text")
        stop = str(getattr(message, "stop_reason", "") or "")
        edited: dict = {}
        if edits:
            held, edited = script_edits.rewritten(
                stream, text, f"{beside}\n{material}", cut_off=stop == "max_tokens")
            text = ("" if held is None else held.as_text() if tags
                    else json.dumps(held.as_json(), ensure_ascii=False))
        structured = source if getattr(source, "structured", False) else \
            dataclasses.replace(source, structured=True,
                                length_kind=getattr(plan, "length_kind", ""))
        reader = _ScriptReader(structured, None)
        out: list = []
        for start in range(0, len(text), _BATCH_SLICE):
            out.extend(reader.feed(text[start:start + _BATCH_SLICE]))
        out.extend(reader.finish())
        if notes is not None and isinstance(notes.length, dict):
            # Why a rewrite was refused could not be told from its record (§980).
            notes.length[kept_as] = {
                "stop": stop,
                "out": int(getattr(getattr(message, "usage", None),
                                   "output_tokens", 0) or 0),
                **({"edits": edited} if edits else {}),
                "words": count_words(" ".join(str(x) for x in out)),
                # No edit worth making: the script stands, and so do its faults.
                "left": (stream.violations() if edits and not text else
                         reader.structured.violations()
                         if reader.structured is not None else ["no script came back"])}
        if reader.structured is None or reader.structured.mode == "prose":
            return [], None
        if credit and out:
            out.append(credit)
        return out, reader.structured

    async def _length_repair(self, plan: EpisodePlan, notes, sentences: list,
                             ask: str, lp) -> list:
        """The one repair call: the script and every failed check together.
        Spoken sentences back, or [] (keep the original). Never raises."""
        model, _effort = writer_for(notes)
        source = getattr(notes, "length_source_plan", None) or plan
        # Tiingo's credit is code's, said last (§566): never handed to the
        # writer to keep or lose, put back after.
        credit = ""
        if sentences and "powered by Tiingo" in str(sentences[-1]):
            credit, sentences = str(sentences[-1]), list(sentences[:-1])
        content = (
            "You wrote this spoken FAM script:\n<script>\n"
            + "\n".join(str(x) for x in sentences)
            + "\n</script>\n\nThe material it was written from:\n<material>\n"
            + (source.evidence_digest or source.evidence
               or getattr(notes, "written_from", "") or "")[:24000]
            + "\n</material>\n\nRevise it once:\n" + ask
            + "\n\nKeep its voice, its opening sentence, its two closing sentences, "
            "and every sentence the fixes do not touch, word for word. Never add "
            "anything that is not in the material, never compress what remains, "
            "and never cut a sentence in half. Reply with the revised script "
            "alone: no notes, no markers.")
        try:
            message = await asyncio.wait_for(self.client.messages.create(
                model=model, max_tokens=4000, system=writer_system(),
                messages=[{"role": "user", "content": content}]), timeout=60)
        except Exception as exc:  # noqa: BLE001
            log.warning("length repair failed for %r: %s", plan.query, exc)
            return []
        if notes is not None:
            notes.usage.add_model_call(model, getattr(message, "usage", None))
        text = "".join(
            getattr(b, "text", "") or "" for b in (getattr(message, "content", None) or [])
            if getattr(b, "type", "") == "text")
        # Read by a fresh reader, so the rewrite passes every guard the first
        # script passed - the opening, the score and figure checks, repeats.
        # No notes: the title, summary and ways down stay the first script's.
        reader = _ScriptReader(source, None)
        out: list = []
        for start in range(0, len(text), _BATCH_SLICE):
            out.extend(reader.feed(text[start:start + _BATCH_SLICE]))
        out.extend(reader.finish())
        out = [x for x in out if isinstance(x, str) and x.strip()]
        if out and credit:
            out.append(credit)
        return out

    async def stream_sentences(
        self, plan: EpisodePlan, notes: ScriptNotes | None = None
    ) -> AsyncIterator[str]:
        """Yield speech-ready sentences as Claude writes them.

        Sentence granularity is deliberate: it is the largest unit that keeps
        time-to-first-audio low, and the smallest unit that still gives the TTS
        engine enough context for natural intonation.

        Research happens here rather than in the caller so that every entry
        point gets it - the pipeline, `write.py`, the top-up path. It finishes
        before the first token: what it costs is a wait in front of the first
        word, paid deliberately, because the alternative was an opening
        written without it (PROBLEMS.md §108).
        """
        plan = await self.prepare(plan, notes)
        plan = await self._result_needs_scoreboard(plan, notes)
        async for sentence in self.stream_prepared(plan, notes):
            yield sentence

    async def _result_needs_scoreboard(self, plan: EpisodePlan,
                                       notes: ScriptNotes | None) -> EpisodePlan:
        """A game card tapped once its game is over asks how it ended (§859):
        written only from a scoreboard that says final (§903). The lookup is
        asked once more when the first did not say so; still not, no episode
        (`NoScoreboard`), before a word. Every other plan passes untouched."""
        if str(getattr(plan, "game_state", "") or "") != "final" or _scoreboard_final(plan):
            return plan
        first = getattr(getattr(plan, "live", None), "outcome", "") or "no lookup"
        log.warning("a finished game's card has no final scoreboard (%s); "
                    "asking once more: %r", first, plan.query)
        again = plan
        try:
            again = await self.live_lookup(dataclasses.replace(plan, live=None), notes)
        except Exception:  # noqa: BLE001 - a second look never raises past here
            log.warning("the second scoreboard lookup failed", exc_info=True)
        if _scoreboard_final(again):
            pipeline_errors.record("live", "a finished game's scoreboard came on the "
                                   "second ask", f"first: {first}", plan.query,
                                   pipeline_errors.NOTICE)
            return again
        swept = _swept_final(plan)
        if swept is not None:
            # The sweep read this game final from the same provider (§903):
            # its line is the scoreboard - a college side the tap's lookup
            # could not resolve (§859) is still told with its result.
            pipeline_errors.record("live", "a finished game was written from the "
                                   "sweep's final", f"first: {first}", plan.query,
                                   pipeline_errors.NOTICE)
            return dataclasses.replace(plan, live=swept)
        second = getattr(getattr(again, "live", None), "outcome", "") or "no lookup"
        pipeline_errors.record("live", "a finished game's card had no final scoreboard",
                               f"first: {first}; again: {second}; no episode written",
                               plan.query)
        raise NoScoreboard()

    async def stream_prepared(
        self, plan: EpisodePlan, notes: ScriptNotes | None = None
    ) -> AsyncIterator[str]:
        """The writing half of `stream_sentences`, for a plan already prepared.

        Its own method so a batched edition that has to fall back to writing
        live (§179) does so from the brief and evidence it already paid for,
        rather than asking for them again.
        """
        written = self._written(plan, notes)
        said: list = []
        try:
            async for sentence in written:
                sentence = _gate(sentence, plan, notes)
                if not sentence:
                    continue
                said.append(sentence)
                yield sentence
        finally:
            await written.aclose()
        # An episode that came out short or lost its close is continued from
        # what was said, once, at a tap (§903) - never ahead, where a script
        # that is still incomplete is simply not kept.
        more = self._continue_if_short(plan, notes, said)
        try:
            async for sentence in more:
                sentence = _gate(sentence, plan, notes)
                if not sentence:
                    continue
                said.append(sentence)
                yield sentence
        finally:
            await more.aclose()
        _note_incomplete(plan, notes, said)
        # Tiingo's credit, last (§566): after every sentence the writer
        # said, a refusal included, on every path that streams.
        credit = market_credit(plan, notes)
        if credit:
            yield credit

    async def _continue_if_short(self, plan: EpisodePlan,
                                 notes: ScriptNotes | None,
                                 said: list) -> AsyncIterator[str]:
        """The episode a listener is hearing, continued once from what was
        said (§903), when it came out under its floor or without its close.

        The owner, over an episode that stopped at 0:20 of a minute and a
        half: "severe and unacceptable". The writer's own request is sent
        again - the same system block (cached), the same brief and material -
        with the script as heard after it and one ask: say what the material
        supports that was not said, end on a close. Read by a reader of its
        own with every guard, so a score it cannot vouch for is still never
        spoken. Never filler: with nothing more in the material, only a
        close. Only at a tap, only after a writer call that ended on its own
        (never one stopped at its budget, cut off or refused), and never in
        front of the first word: what was said is still playing while it
        is asked. A failure leaves the episode as it was."""
        if (notes is None or _writer_path(notes) != "search"
                or not settings.continue_short
                or getattr(self, "client", None) is None):
            return
        reader = getattr(notes, "writer_reader", None)
        request = getattr(notes, "writer_request", None)
        if reader is None or not isinstance(request, dict):
            return
        if getattr(reader, "outcome", "") != "ok" or reader.over_budget:
            return
        words = _said_words(said)
        if not words:
            return  # nothing said at all: the rescue lines own that
        stream = getattr(reader, "structured", None)
        close_lost = bool(stream is not None and getattr(stream, "close_lost", False))
        floor = floor_words(plan)
        if not close_lost and not (floor and words < floor):
            return
        why = "no close" if close_lost else "short"
        want, room = _continuation_words(plan, words)
        if room < 15:
            return
        heard = " ".join(str(getattr(s, "sentence", s)) for s in said)
        ask = CONTINUE_INSTRUCTIONS.format(
            why=("it stops before its close: nothing has landed it"
                 if close_lost else
                 f"it is {words} words, well short of what this episode is for"),
            words=want, close=the_close(getattr(plan, "length_kind", "") or "search"),
            limit=the_sentence_limit(getattr(plan, "length_kind", "") or "search"))
        request = dict(request)
        request["messages"] = list(request.get("messages") or ()) + [
            {"role": "assistant", "content": heard},
            {"role": "user", "content": ask}]
        model = request.get("model", "")
        # Its own reader: plain text, every guard, nothing kept on the notes
        # (the title and the ways down were settled by the first call).
        more = _ScriptReader(dataclasses.replace(plan, structured=False), None)
        more.budget = more.reserve = 0     # its own room is counted below
        # Told what was said, so a continuation that starts by saying it
        # again is not heard twice (`RepeatGuard`).
        for sentence in said:
            more.repeats.note(str(getattr(sentence, "sentence", sentence)))
        added = 0
        log.warning("continuing %r (%s): %d words said", plan.query, why, words)
        try:
            async with self.client.messages.stream(**request) as live:
                cut = False
                async for event in live.text_stream:
                    for sentence in more.feed(event):
                        sentence = str(getattr(sentence, "sentence", sentence))
                        n = count_words(sentence)
                        if added + n > room:
                            cut = True
                            break
                        added += n
                        yield sentence
                    if cut:
                        break
                final = await live.get_final_message()
                if not cut:
                    for sentence in more.finish(cut_off=getattr(
                            final, "stop_reason", None) == "max_tokens"):
                        sentence = str(getattr(sentence, "sentence", sentence))
                        n = count_words(sentence)
                        if added + n > room:
                            break
                        added += n
                        yield sentence
            metering.fold_call(notes, model, getattr(final, "usage", None))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the episode stands as it was
            log.warning("the continuation of %r failed: %s", plan.query, exc)
            pipeline_errors.record("writer", "the continuation failed",
                                   f"{type(exc).__name__}: {exc}", plan.query)
            return
        finally:
            notes.continued = why if added else ""
            notes.continued_words = added
        pipeline_errors.record(
            "writer", "an episode was continued at the tap",
            f"{why}: {words} words said, then {added} more", plan.query,
            pipeline_errors.NOTICE)

    async def _written(
        self, plan: EpisodePlan, notes: ScriptNotes | None = None
    ) -> AsyncIterator[str]:
        """`stream_prepared`'s sentences before the closing credit."""
        # A content-driven tap that found nothing written
        # (rule:content-driven-length): the editor plans beside the writer,
        # never in front of the first word. The writer opens choosing its own
        # beats by the same bar, and writes the rest from the editor's plan
        # once it is in.
        length_tandem = None
        planned_from = plan
        # A structured writer chooses its own points (`angle`, `body_points`)
        # and its reader holds the cap (§882): no editor beside it.
        if (getattr(plan, "length_mode", "") == "content_driven"
                and not getattr(plan, "structured", False)
                and plan.length_plan is None and not _length_ahead(notes)
                and getattr(self, "client", None) is not None):
            import length_planner

            length_tandem = asyncio.ensure_future(length_planner.plan_length(
                self, planned_from, notes, plan.length_kind or "", tap=True))
            plan = dataclasses.replace(plan, length_mode="content_driven_open")
        try:
            reader = _ScriptReader(plan, notes)
            opened = reader.opening()
            for sentence in opened:
                yield sentence

            _mark(notes, "writer_request")
            # The model is read once, from the request itself, and billed as
            # sent (review, §269): asking `writer_for` again after the call
            # could name a different one.
            request = self._request_kwargs(plan, notes)
        except BaseException:
            # The listener left during the opening, or the request could not
            # be built: the planner beside it is not left running and paid for.
            if length_tandem is not None:
                length_tandem.cancel()
            raise
        model = request["model"]
        if notes is not None:
            notes.writer_reader, notes.writer_request = reader, request
            notes.writer_model = model   # for the quality record (§309)
            notes.writer_effort = str(
                (request.get("output_config") or {}).get("effort") or "")
        if length_tandem is not None:
            def handover(lp):
                return _apply_length(planned_from, lp, notes, path="tap")

            inner = self._stream_tandem(plan, notes, reader, request, length_tandem,
                                        opened, handover=handover, label="length")
            try:
                async for sentence in inner:
                    yield sentence
            finally:
                await inner.aclose()
            return
        # Shakespeare on searchFAM, in tandem (§456): his plan starts once
        # the writer's request is built, beside it, never in front of the
        # first word. None when he does not work on this episode or
        # `EDITOR_TANDEM` is off.
        tandem = _tandem_plan(plan, notes)
        if tandem is not None:
            inner = self._stream_tandem(plan, notes, reader, request, tandem, opened)
            try:
                async for sentence in inner:
                    yield sentence
            finally:
                await inner.aclose()
            return
        path = _writer_path(notes)
        started = time.monotonic()
        first_word = None
        spoken = 0
        try:
            async with self.client.messages.stream(**request) as stream:
                stopped_early = False
                async for event in stream.text_stream:
                    if first_word is None and event:
                        first_word = time.monotonic() - started
                    for sentence in reader.feed(event):
                        if isinstance(sentence, Repair):
                            sentence = await self._repair(plan, notes, sentence)
                            if not sentence:
                                continue
                        spoken += 1
                        yield sentence
                    # Safety valve: a model that ignores the budget must not
                    # be allowed to produce an hour of audio for a 1-minute
                    # request.
                    if reader.over_budget:
                        stopped_early = True
                        break

                if stopped_early:
                    for sentence in reader.finish():
                        if isinstance(sentence, Repair):
                            sentence = await self._repair(plan, notes, sentence)
                            if not sentence:
                                continue
                        yield sentence
                    final = await stream.get_final_message()
                else:
                    # The stream has ended, so the final message is already
                    # here - read before the tail, because a script cut off
                    # by its ceiling must not speak half a sentence (§270).
                    final = await stream.get_final_message()
                    cut_off = getattr(final, "stop_reason", None) == "max_tokens"
                    for sentence in reader.finish(cut_off=cut_off):
                        if isinstance(sentence, Repair):
                            sentence = await self._repair(plan, notes, sentence)
                            if not sentence:
                                continue
                        yield sentence
        except Exception as exc:
            # Said on /admin's errors (§269), then raised exactly as before -
            # marked, so the episode or edition that catches it records a
            # notice rather than counting the same failure as a second error.
            pipeline_errors.record("writer", f"{model} failed",
                                   f"{type(exc).__name__}: {exc}", plan.query)
            pipeline_errors.mark_recorded(exc)
            _writer_ended(path, "failed", first_word, time.monotonic() - started)
            raise
        # The provider bills this organisation, not this listener, so if the
        # tokens are not attributed here they cannot be attributed anywhere.
        # Read from the final message rather than estimated from the text:
        # cache reads and writes are invisible in the output.
        metering.fold_call(notes, model, getattr(final, "usage", None))
        writer_warm.note_used(model, request["output_config"]["effort"])
        refused = _refusal_line(final)
        outcome = _writer_outcome(final, plan, notes, model,
                                  over_budget=reader.over_budget,
            emitted=reader.emitted_words)
        reader.note_if_short(outcome)
        _writer_ended(path, outcome, first_word, time.monotonic() - started)
        if refused:
            pipeline_errors.record("writer", "refused", refused, plan.query)
            # With its category and how far the episode got (§273): Haiku
            # has no server-side fallback, so this is what a retry on
            # another model would have to rescue.
            pipeline_errors.refusal("writer", model, path, plan.query, final,
                                    spoken=spoken)
            yield refused

    # -- Shakespeare in tandem on searchFAM (§456) --------------------------
    async def _stream_tandem(self, plan: EpisodePlan, notes: ScriptNotes | None,
                             reader: "_ScriptReader", request: dict,
                             tandem: "asyncio.Future", opened: list = (),
                             handover=None, label: str = "editor"
                             ) -> AsyncIterator[str]:
        """`stream_prepared`'s writing with Shakespeare planning beside it.

        The writer opens from the packets exactly as without him. Once a
        sentence and `EDITOR_TANDEM_OPENING_WORDS` are spoken (their audio
        covers the wait), it waits for his plan until
        `EDITOR_TANDEM_WAIT_SECONDS` from its start. A plan in time: the first
        call is no longer read, its unfinished sentence is set aside, and a
        second writer call writes the rest from the plan and what was spoken -
        read by the same reader, so every guard, Mclovin's checks and the word
        budget carry on. Late, empty or failed - or a second call that fails
        before it has said anything - the first call carries on as today.
        Each call is metered from its own final message; reading the first
        to its end for that never costs the episode (§459).

        The same hand-over serves content-driven length on a tap
        (`label="length"`, rule:content-driven-length): `tandem` is the
        length planner, `handover` turns its plan into the plan the second
        call writes from, and the length settings time it."""
        model = request["model"]
        path = _writer_path(notes)
        started = time.monotonic()
        spoken: list = list(opened)
        if label == "length":
            opening_words = max(1, int(settings.length_tap_opening_words))
            wait = float(settings.length_tap_wait_seconds)
        else:
            opening_words = max(1, int(settings.editor_tandem_opening_words))
            wait = float(settings.editor_tandem_wait_seconds)
        ctx = {"first_word": None, "over": False, "spoke": False, "final": None}
        state = "short"         # the episode ended before the hand-over point

        async def read(events, stop_at: int = 0):
            """Sentences from one call's text, as `stream_prepared` reads
            them; returns at the word budget, or once a sentence and
            `stop_at` words are spoken."""
            async for event in events:
                if ctx["first_word"] is None and event:
                    ctx["first_word"] = time.monotonic() - started
                for sentence in reader.feed(event):
                    if isinstance(sentence, Repair):
                        sentence = await self._repair(plan, notes, sentence)
                        if not sentence:
                            continue
                    spoken.append(sentence)
                    ctx["spoke"] = True
                    yield sentence
                if reader.over_budget:
                    ctx["over"] = True
                    return
                if stop_at and len(spoken) > len(opened) \
                        and count_words(" ".join(spoken)) >= stop_at:
                    return

        async def finish(stream_):
            """The tail, in the order `stream_prepared` keeps: past the
            budget it is read before the rest of the stream (and an
            unfinished one is never spoken, §921); otherwise after, so a
            script cut off by its ceiling does not speak half a sentence
            (§270)."""
            if ctx["over"]:
                tail = reader.finish()
            else:
                ctx["final"] = await stream_.get_final_message()
                tail = reader.finish(
                    cut_off=getattr(ctx["final"], "stop_reason", None) == "max_tokens")
            for sentence in tail:
                if isinstance(sentence, Repair):
                    sentence = await self._repair(plan, notes, sentence)
                    if not sentence:
                        continue
                spoken.append(sentence)
                ctx["spoke"] = True
                yield sentence
            if ctx["over"]:
                ctx["final"] = await stream_.get_final_message()

        try:
            async with self.client.messages.stream(**request) as stream:
                events = stream.text_stream
                async for sentence in read(events, stop_at=opening_words):
                    yield sentence
                handed = False
                if not ctx["over"] and len(spoken) > len(opened) \
                        and count_words(" ".join(spoken)) >= opening_words:
                    left = wait - (time.monotonic() - started)
                    if not tandem.done() and left > 0:
                        await asyncio.wait({tandem}, timeout=left)
                    block = _plan_of(tandem)
                    if block and handover is not None:
                        block = handover(block)
                        if getattr(block, "length_plan", None) is None:
                            block = ""
                    if block:
                        handed = True
                    else:
                        state = "late" if not tandem.done() else "no_plan"
                if handed:
                    if notes is not None:
                        # Where the second call took over, for `write.py --tap`
                        # and the record (§880): the sentences before it are
                        # the first call's, written without the plan.
                        notes.handover_after = len(spoken)
                    # The first call's unfinished sentence, and its place in
                    # a structured answer: the second answer starts its own.
                    set_aside = reader.new_call()
                    if handover is not None:
                        reader.plan = block     # its budget and its valve
                    second = self._continuation_kwargs(
                        block if handover is not None
                        else dataclasses.replace(plan, editor_outline=block),
                        notes, spoken, reader)
                    second["model"] = model     # the same writer, billed as sent
                    ctx["spoke"] = False
                    try:
                        async with self.client.messages.stream(**second) as stream2:
                            async for sentence in read(stream2.text_stream):
                                yield sentence
                            async for sentence in finish(stream2):
                                yield sentence
                        state = "handed_over"
                    except Exception:  # noqa: BLE001 - checked just below
                        if ctx["spoke"]:
                            raise              # it had begun: the episode is its
                        # Nothing said yet: the first call finishes the episode.
                        log.warning("Shakespeare's tandem: the second writer call failed "
                                    "before speaking; the first carries on", exc_info=True)
                        reader.restore(set_aside)
                        handed = False
                        state = "second_failed"
                    if handed:
                        # The first call's own tokens, read from its own answer;
                        # a failure here never costs an episode already spoken.
                        try:
                            first = await stream.get_final_message()
                            if notes is not None:
                                notes.usage.add_model_call(model, getattr(first, "usage", None))
                        except Exception:  # noqa: BLE001
                            log.warning("Shakespeare's tandem: the first writer call's usage "
                                        "could not be read", exc_info=True)
                if not handed:
                    if not ctx["over"]:     # past the budget, nothing more is read
                        async for sentence in read(events):
                            yield sentence
                    else:
                        state = "over_budget"
                    async for sentence in finish(stream):
                        yield sentence
        except Exception as exc:
            pipeline_errors.record("writer", f"{model} failed",
                                   f"{type(exc).__name__}: {exc}", plan.query)
            pipeline_errors.mark_recorded(exc)
            _writer_ended(path, "failed", ctx["first_word"], time.monotonic() - started)
            if label == "length":
                pipeline_errors.step("length tandem", "tap", "failed")
            else:
                _tandem_count("failed")
            raise
        finally:
            if not tandem.done():
                # Nothing waits on his plan any more: stop it spending.
                tandem.cancel()
        final = ctx["final"]
        if notes is not None:
            if label == "length":
                notes.length_tandem = state
                if state != "handed_over":
                    # The writer chose its own beats: on the record as such.
                    notes.length = {"length_mode": "content_driven",
                                    "episode_type": getattr(plan, "length_kind", ""),
                                    "status": "self_planned", "path": "tap",
                                    "tandem": state}
                    notes.length_plan = None
                else:
                    (notes.length or {})["tandem"] = state
            else:
                notes.editor_tandem = state
                if state != "handed_over":
                    # A plan that did not shape the episode is not on its record.
                    notes.editor = None
            notes.usage.add_model_call(model, getattr(final, "usage", None))
        if label == "length":
            pipeline_errors.step("length tandem", "tap", state)
        else:
            _tandem_count(state)
        writer_warm.note_used(model, request["output_config"]["effort"])
        refused = _refusal_line(final)
        outcome = _writer_outcome(final, plan, notes, model, over_budget=reader.over_budget,
            emitted=reader.emitted_words)
        reader.note_if_short(outcome)
        _writer_ended(path, outcome, ctx["first_word"], time.monotonic() - started)
        if refused:
            pipeline_errors.record("writer", "refused", refused, plan.query)
            pipeline_errors.refusal("writer", model, path, plan.query, final,
                                    spoken=len(spoken) - len(opened))
            yield refused

    def _continuation_kwargs(self, plan: EpisodePlan, notes: ScriptNotes | None,
                             spoken: list, reader: "_ScriptReader") -> dict:
        """The writer's second call (§456): its own request for this plan -
        Shakespeare's outline in it - with what was already spoken and how
        many words are left, under the same system block."""
        kwargs = self._request_kwargs(plan, notes)
        lp = getattr(plan, "length_plan", None)
        cap = int(lp.budget_words) if lp is not None else int(plan.max_words)
        stream = getattr(reader, "structured", None)
        if stream is not None and lp is None:
            cap = int(stream.s.target_words)
        left = max(0, cap - int(reader.read_words))
        block = kwargs["messages"][0]["content"][-1]
        kind = getattr(plan, "length_kind", "") or "search"
        block["text"] = block["text"] + TANDEM_CONTINUE.format(
            spoken=" ".join(spoken), words=left) + (
            f"\n\n{the_close(kind)} {the_sentence_limit(kind)}"
            + _parts_left(stream))
        return kwargs

    # -- the same writing, answered through the Batches API (§179) --------
    #
    # For the two editions only: they write before anybody taps, so the half
    # price is worth an answer that arrives within the hour rather than now.
    # Split in two because a batch is: everything before the writer runs per
    # episode (`batch_request`), the writers go out together, and each answer
    # is read back by the same `_ScriptReader` a stream feeds
    # (`sentences_from_message`) - so a batched episode is parsed, guarded and
    # budgeted exactly as a streamed one is.

    # -- Mclovin's one repair (§435) ---------------------------------------
    async def _repair(self, plan: EpisodePlan, notes: ScriptNotes | None,
                      item: "Repair") -> str:
        """The writer's one rewrite of a sentence Mclovin failed, or "" when
        it is left out (mclovin.md "always" 5, "never" 2 and 4).

        One small call to the episode's own writer - Mclovin gives verdicts,
        the writer writes - with the failing sentence, what is wrong with it
        and the packet sources most like it. The sentences behind it wait in
        order, never past `SUPERVISOR_REPAIR_TIMEOUT_SECONDS`; a rewrite that
        is late, empty, fails the guards or fails a check again is left out,
        and so is every failure past `SUPERVISOR_MAX_REPAIRS`. Never raises."""
        reader = item.reader
        checker = getattr(reader, "mclovin", None)
        summary = getattr(checker, "summary", None) or {}
        def dropped(why: str) -> str:
            summary.setdefault("dropped", []).append({"text": item.sentence[:240],
                                                     "failed": item.why, "why": why})
            log.warning("Mclovin: left out (%s; %s): %r", item.why, why,
                        item.sentence[:160])
            from agents import supervisor_checks

            supervisor_checks._count("repair_dropped")
            return ""
        if checker is None:
            return item.sentence
        if item.second_look:
            # Only the grounding checker's unsure band (§440, step 5): the
            # small model's one look, with the sources beside the sentence.
            from agents import grounding

            sources = "\n\n".join(b.text.strip()[:2500] for b in checker.nearest(item.sentence))
            # A prefetch warm is ahead of the tap too, whether or not
            # `ahead` is set (`ScriptNotes.ahead`).
            answer = await grounding.second_look(
                item.sentence, sources,
                ahead=bool(getattr(notes, "ahead", False) or getattr(notes, "prefetch", False)))
            summary.setdefault("second_looks", []).append(
                {"text": item.sentence[:240], "answer": answer or "unchecked"})
            if answer != "no":
                # Supported - or out of time or unsure: it plays, recorded
                # (decided item 32).
                return item.sentence
            item = Repair(item.sentence, "the sources do not support it", reader)
        if checker.repairs >= max(0, int(settings.supervisor_max_repairs)):
            return dropped("past the episode's rewrites")
        checker.repairs += 1
        from agents import supervisor_checks

        supervisor_checks._count("repair_asked")
        model, _effort = writer_for(notes)
        try:
            message = await asyncio.wait_for(self.client.messages.create(
                model=model,
                max_tokens=max(300, int(settings.supervisor_repair_max_tokens)),
                system=REPAIR_INSTRUCTIONS,
                output_config={"effort": _effort or "low"},
                messages=[{"role": "user", "content": supervisor_checks.repair_prompt(
                    checker, item.sentence, item.why)}]),
                timeout=max(0.1, float(settings.supervisor_repair_timeout_seconds)))
        except asyncio.TimeoutError:
            return dropped("the rewrite was late")
        except Exception as exc:  # noqa: BLE001 - a repair never costs an episode
            return dropped(f"the rewrite failed: {type(exc).__name__}")
        if notes is not None:
            notes.usage.add_model_call(model, getattr(message, "usage", None))
        text = clean_for_speech("".join(
            getattr(block, "text", "") or "" for block in (getattr(message, "content", None) or [])
            if getattr(block, "type", "") == "text").strip())
        if not text or text.strip(" .").upper() == "NONE":
            return dropped("the writer had no true version")
        # A reply cut at its ceiling, or one that does not end a sentence,
        # is half a sentence: never spoken (§921).
        if getattr(message, "stop_reason", None) == "max_tokens" \
                or not _TERMINATED.search(text):
            return dropped("the rewrite was cut off")
        if not reader.recheck(text):
            return dropped("the rewrite failed again")
        summary.setdefault("repaired", []).append({"text": item.sentence[:240],
                                                  "failed": item.why, "now": text[:240]})
        supervisor_checks._count("repair_kept")
        reader.emitted_words += count_words(text) - count_words(item.sentence)
        return text

    async def batch_request(self, plan: EpisodePlan,
                            notes: ScriptNotes | None = None
                            ) -> tuple[EpisodePlan, dict]:
        """Prepare one episode for a batch: the prepared plan, and the params.

        `prepare` runs here exactly as it does before a stream - brief,
        evidence, the refusal of a current question with none - so a batched
        episode is built from the same inputs. Raises what `prepare` raises.
        """
        plan = await self.prepare(plan, notes)
        _mark(notes, "writer_request")
        return plan, self._request_kwargs(plan, notes)

    def sentences_from_message(self, plan: EpisodePlan,
                               notes: ScriptNotes | None, message) -> list[str]:
        """The sentences a batched writer's `Message` holds, read as a stream.

        Fed through `_ScriptReader` in small slices rather than all at once,
        so the budget valve stops where a stream would have stopped it
        rather than after the whole text.
        """
        text = "".join(getattr(block, "text", "") or ""
                       for block in (getattr(message, "content", None) or [])
                       if getattr(block, "type", "") == "text")
        reader = _ScriptReader(plan, notes)
        if notes is not None:
            # For the quality record (§309): the model the batch answered with.
            notes.writer_model = (getattr(message, "model", None)
                                  or writer_for(notes)[0])
            notes.writer_effort = str(writer_for(notes)[1] or "")
        out: list[str] = list(reader.opening())
        opened = len(out)
        for start in range(0, len(text), _BATCH_SLICE):
            out.extend(reader.feed(text[start:start + _BATCH_SLICE]))
            if reader.over_budget:
                break
        cut_off = (not reader.over_budget
                   and getattr(message, "stop_reason", None) == "max_tokens")
        out.extend(reader.finish(cut_off=cut_off))
        # Mclovin's failures (§435) are `Repair`s here, for `settle_repairs`,
        # which the editions call next; with him off there are none.
        outcome = _writer_outcome(
            message, plan, notes, getattr(message, "model", None)
            or writer_for(notes)[0], batched=True,
            over_budget=reader.over_budget,
            emitted=reader.emitted_words)
        reader.note_if_short(outcome)
        _writer_ended("ahead", outcome, None, None)
        # The model the batch answered with, as the API says it.
        metering.fold_call(
            notes, getattr(message, "model", None) or writer_for(notes)[0],
            getattr(message, "usage", None), batched=True)
        refused = _refusal_line(message)
        if refused:
            pipeline_errors.record("writer", "refused (batch)", refused, plan.query)
            pipeline_errors.refusal(
                "writer (batch)", getattr(message, "model", None)
                or writer_for(notes)[0], "ahead", plan.query, message,
                spoken=max(0, len(out) - opened))
            out.append(refused)
        credit = market_credit(plan, notes)     # last, as a stream ends (§566)
        if credit:
            out.append(credit)
        gated = (_gate(s, plan, notes) if isinstance(s, str) else s for s in out)
        return [s for s in gated if s]


async def _demo() -> None:  # pragma: no cover - manual check
    plan = plan_episode("what is a heat pump", 2)
    gen = ScriptGenerator()
    async for sentence in gen.stream_sentences(plan):
        print(sentence)


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(_demo())


def _take_c3p0_title(notes: "ScriptNotes | None", brief) -> None:
    """Keep C3P0's title as the episode's (decided item 1, §375) - only
    while he works on this episode, so a brief he warmed earlier does not
    outlive his switch."""
    if (notes is None or not _agent_runs(notes, "contextualizer")
            or not settings.contextualizer_titles):
        return
    title = ((getattr(brief, "contextualized", None) or {}).get("title", "") or "").strip()
    if title:
        notes.c3p0_title = content_filter.scrub(title)
        # Kept as a step, never the words (§495): Keith checks his titles
        # carry no result against what he gave, not what the episode ended
        # up titled (a writer's or an admin's title is not his).
        try:
            from agents import contextualizer

            pipeline_errors.step("c3p0 title", _writer_path(notes),
                                 "result" if contextualizer.has_result(title) else "clean")
        except Exception:  # noqa: BLE001 - a count never stops an episode
            pass


def _publish_title(notes: "ScriptNotes | None", brief) -> None:
    """Put the brief's title, and its category, on the live track, before
    the first word (§127).

    Provisional: the writer's own `<<TITLE:>>` replaces it when the script
    finishes. Never raises, for the same reason `_publish_sources` does not.
    """
    try:
        title = getattr(brief, "title", "") if brief is not None else ""
        if notes is not None and notes.caption_key and title:
            live_captions.publish_title(notes.caption_key,
                                        content_filter.scrub(title))
        # What kind of thing it is, for the player's picture before the
        # writer's own `<<CATEGORY:>>` exists (`Brief.category`).
        category = getattr(brief, "category", "") if brief is not None else ""
        if notes is not None and notes.caption_key and category:
            live_captions.publish_category(notes.caption_key, category)
        # Who or what it is about, for "Follow this?" after a search (§696).
        subject = getattr(brief, "subject", "") if brief is not None else ""
        if notes is not None and notes.caption_key and subject:
            live_captions.publish_subject(notes.caption_key,
                                          content_filter.scrub(subject))
    except Exception:
        log.exception("could not publish a title; the episode is unaffected")


def market_credit(plan: EpisodePlan, notes: "ScriptNotes | None") -> str:
    """The closing credit Tiingo's licence asks for, or "" (§566).

    Spoken when Tiingo's data went into the episode: the sources panel's
    record says so (`provenance.credits_tiingo`), or - with no notes to
    hold that record - the plan's own live lookup Tiingo answered. Composed
    here, never by the writer, so it is the same words every time and the
    panel and the voice agree. Never raises.
    """
    import provenance as provenance_mod

    try:
        if notes is not None and notes.provenance is not None:
            used = provenance_mod.credits_tiingo(notes.provenance)
        else:
            source = provenance_mod.from_live(getattr(plan, "live", None))
            used = source is not None and provenance_mod.is_tiingo(source.label)
    except Exception:  # noqa: BLE001 - a credit never costs an episode
        log.warning("could not tell whether Tiingo's data was used", exc_info=True)
        return ""
    return provenance_mod.TIINGO_CREDIT if used else ""


def _publish_sources(notes: "ScriptNotes") -> None:
    """Make this episode's sources readable while it is still being spoken.

    Called wherever provenance changes rather than once at the end, because
    the two paths learn it at opposite moments: a retrieval packet is built
    before the first sentence, and the model's own tool search is only
    reported on the final message. One call site would have to be the later of
    the two, which would give back exactly the delay this removes.

    Never raises: the sources panel is not allowed to be the reason an episode
    stops playing.
    """
    try:
        if notes.caption_key and notes.provenance is not None:
            live_captions.publish_sources(notes.caption_key,
                                          notes.provenance.to_json())
    except Exception:
        log.exception("could not publish sources; the episode is unaffected")
