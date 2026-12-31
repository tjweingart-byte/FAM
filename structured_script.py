"""A structured script, read as it streams (PROBLEMS.md §882).

A myFAM or DailyFAM writer answers with one JSON object, in this order:

    {"angle": "...", "lede": "...", "nut_graf": "...",
     "body_points": ["...", ...], "body": ["paragraph", ...], "close": "..."}

then its five closing lines (`<<TITLE:>>` ... `<<THREADS:>>`) as before, and
any `<<SAY:>>` lines before the object. `angle` and `body_points` are planning
fields: they make the writer choose what matters before it writes, and they
are never spoken. The angle comes first and the points after the nut graf
(the owner, 2026-12-11), so only the angle - about 35 tokens - stands in front
of the first word.

`StructuredStream` turns that JSON into the plain text `_ScriptReader` already
reads, so every guard - the opening, the material, the scores and figures,
repeats, Mclovin - is unchanged. On the way it holds, in code:

- the sentence limits of the lede, nut graf and close (a sentence past a
  section's maximum is not spoken);
- the word cap (`Structure.script_cap_words`), with no tolerance: each body
  paragraph is held until it is whole and spoken only if it fits beside the
  room kept for the close, so paragraphs are dropped from the bottom - the
  writer is told each stands alone, and the close leans on no paragraph;
- a record of what was written, what was spoken and what was dropped, which
  the checks ahead of the tap read (`violations`) to ask for one revision.

The lede streams sentence by sentence, so the first word waits only for the
angle and the lede's first sentence. A writer that answers in prose instead
is spoken as prose (`mode == "prose"`), never lost: a layer that adds quality
must not subtract availability ([ei-before-search]).

Pure: no I/O, no model. `tests/test_structured_script.py`.
"""
from __future__ import annotations

import copy
import logging
import re
from typing import Optional

import episode_length as L

log = logging.getLogger("fam.structure")

#: The fields that are spoken, and how: a streamed string section, or the
#: body's list of paragraphs.
_STREAMED = ("lede", "nut_graf", "close")
_BODY = "body"

#: The names a writer gives a section that are not the asked-for one
#: (§903): Haiku at low effort sometimes writes "closing" for "close" or
#: "paragraphs" for "body", and a section the reader did not know was lost
#: in silence - an episode that stopped on its body with no close. Matched
#: lower-case, spaces and hyphens read as underscores.
ALIASES = {
    "lede": "lede", "lead": "lede", "opening": "lede", "hook": "lede",
    "intro": "lede",
    "nut_graf": "nut_graf", "nutgraf": "nut_graf", "nut_graph": "nut_graf",
    "nut": "nut_graf", "nut_paragraph": "nut_graf",
    "body": "body", "paragraphs": "body", "body_paragraphs": "body",
    "body_text": "body",
    "close": "close", "closing": "close", "conclusion": "close",
    "ending": "close", "end": "close", "kicker": "close", "outro": "close",
    "closer": "close",
    "body_points": "body_points", "points": "body_points",
    "beats": "body_points",
    "angle": "angle",
}
#: Every key the reader knows; anything else written at the top is recorded
#: as a section it could not speak (`unknown`).
_KNOWN = frozenset(ALIASES.values())
#: A key the writer added for its own working ("lede_check", "_note"):
#: never a section, never an error (§921).
_OWN_KEY = re.compile(r"^_|_(?:check|note|notes|count)$")
#: How much of what was read an error about a lost place shows (§921).
_LOST_TAIL = 120

#: The field a body paragraph written as an object (`{"text": ...}`) is
#: spoken from, in order; failing all of them, its longest string.
_PARAGRAPH_FIELDS = ("text", "paragraph", "content", "body", "sentences",
                     "value")


#: The name of a field at the end of a value string, its opening quotation
#: mark still on it (§1005): `... first-round pick, "nut_graf` - the string
#: before it was never closed - or `This de{"angle`, an answer begun again
#: inside the one before it.
_KEY_TAIL = re.compile(r'(?P<lead>[{,\s]*)"(?P<key>[A-Za-z_][A-Za-z_ \-]{0,30})$')
#: Prose that turns into the object after all: `{ "angle":`, whole or so far.
_OBJECT_OPENS = re.compile(r'^\{\s*"([A-Za-z_][A-Za-z_ \-]{0,30})"\s*:$')
_OBJECT_MAY_OPEN = re.compile(r'^\{\s*(?:"[A-Za-z_ \-]{0,31}(?:"\s*)?)?$')
#: Fields no paragraph object has: met inside one, the answer began again.
_ONLY_TOP = frozenset(("angle", "lede", "nut_graf", "body_points"))
#: What only the script's own structure holds, never a sentence (§1005): a
#: brace, a field named where a field is named - first, or after a comma, with
#: its value opening - or a name only the script uses. A quotation is none of
#: these: `its "angle on the war"` and `"a mess": "never again," she said` are
#: speech, and a kept episode that says them is not retired.
#: A planning tag is one too (§1041): the gate took the tag off
#: `<angle>The lander had to ...` and said the words.
_LEAK = re.compile(r'[{}]|(?:^|,)\s*"[a-z_]+"\s*:\s*["\[]|\b(?:nut_graf|body_points)\b'
                   r'|</?(?i:angle|beats|points|body_points)(?![a-z])')


def leaks_structure(text: str) -> bool:
    """Whether `text` holds a piece of the script's JSON (§1005), which is
    never speech: the last gate before the voice, what may be kept, and the
    sweep of kept scripts all ask this one question."""
    return bool(_LEAK.search(str(text or "")))


class PlanningTags:
    """Takes `<angle>`, `<beats>` and `<points>` blocks out of a writer's text
    before it is read as speech (§1041), whoever wrote them and whatever it was
    asked for: only the tagged reader knows these tags, and it is off. The gate
    before the voice sees one sentence at a time, so it could drop the one with
    the tag in it and never the next.

    A block begins where a line or a sentence does: "scores <points> on every
    drive" is text. One left open ends at the next section's tag, at a blank
    line unless another beat follows, or after `MOST` characters; then only what
    reads as planning goes (`_left_open`) and the rest is given back, so a
    forgotten closing tag never costs the episode. The JSON answer is passed as
    it came, and what it says is read by a filter of its own (`decoded`). Text
    with no such tag passes too, held only while a "<" could still be the start
    of one."""

    NAMES = ("angle", "beats", "points", "body_points")
    #: More than any plan runs to: an angle, or three beats.
    MOST = 1500
    _LABEL = re.compile(r"(?:[-*\d.)\s]*)(?:STAKES|CAUSE|EVIDENCE|COMPLICATION)\b")
    _LABEL_MOST = 18
    _LISTED = re.compile(r"\s*(?:[-*•]|\d{1,2}[.)]\s)")
    _FIRST = re.compile(r"\s*.*?(?:\n|[.!?][\"'”’)]*(?:\s+|$)|$)", re.S)

    def __init__(self, decoded: bool = False) -> None:
        #: Reading what a JSON answer's fields say: a blank line is where the
        #: next field begins, and a tag in one may cost it a sentence only.
        self.decoded = decoded
        self.inside = ""            # the block being read
        self.tag = ""               # a "<..." that may be one of ours
        self.held = ""              # the block so far, in case it is left open
        self.gap = ""               # what follows a blank line inside a block
        self.newlines = 0
        self.dropped = 0
        self.before = "\n"          # the end of what was passed on
        self.json = False

    def feed(self, text: str) -> str:
        if self.json:
            return text
        if not (self.inside or self.tag or "<" in text or "{" in text):
            self._passed(text)
            return text
        out = []
        for i, ch in enumerate(text):
            if ch == "{" and not (self.decoded or self.tag) and (
                    re.search(r"\n\s*$", self.held or "\n") if self.inside
                    else self._line_starts()):
                self._close()                     # the answer itself begins
                self.json = True
                return "".join(out) + text[i:]
            said = self._char(ch)
            self._passed(said)
            out.append(said)
        return "".join(out)

    def finish(self) -> str:
        tag, self.tag = self.tag, ""
        if not self.inside:
            return tag
        gap = "" if self._LABEL.match(self.gap) else self.gap
        if gap and not self.decoded:
            self._close()
            return gap
        return self._left_open() + gap

    def _passed(self, text: str) -> None:
        self.before = (self.before + text)[-8:]

    def _line_starts(self) -> bool:
        return self.before.rstrip(" \t")[-1:] in ("", "\n")

    def _may_open(self) -> bool:
        return self._line_starts() or bool(re.search(r"[.!?>:][\"'”’)]*\s*$", self.before))

    def _close(self) -> None:
        self.inside = self.held = self.gap = ""
        self.newlines = 0

    def _left_open(self) -> str:
        """What a block nobody closed held that is not planning: past an angle's
        one sentence, or a list's own lines."""
        held, name = self.held, self.inside
        self._close()
        first = True
        while held.strip():
            if name != "angle" and (self._LABEL.match(held) or self._LISTED.match(held)):
                end = held.find("\n", len(held) - len(held.lstrip()))
                held = held[end + 1:] if end >= 0 else ""
            elif first:
                held = held[self._FIRST.match(held).end():]
                if name == "angle":
                    break
            else:
                break
            first = False
        return held.lstrip()

    def _char(self, ch: str) -> str:
        if self.tag:
            held = self.tag + ch
            if ch == ">":
                self.tag = ""
                return self._whole(held)
            if re.match(r"</?[A-Za-z_]*$", held) and len(held) < 16 and (
                    self.inside or any(n.startswith(held.strip("</").lower())
                                       for n in self.NAMES)):
                self.tag = held
                return ""
            self.tag = ""
            return self._kept(held) if self.inside else held
        if ch == "<":
            self.tag = ch
            return ""
        return self._inner(ch) if self.inside else ch

    def _whole(self, tag: str) -> str:
        name = tag.strip("</>").lower()
        if name in self.NAMES:
            if tag.startswith("</"):
                self._close()
                return ""
            if not self.inside and not self._may_open():
                return tag
            self._close()
            self.inside = name
            self.dropped += 1
            return ""
        if self.inside and canonical_key(name) in _KNOWN:
            self._close()                         # left open: a section begins
        return self._kept(tag) if self.inside else tag

    def _kept(self, text: str) -> str:
        """`text` read inside a block: "" until the block proves left open."""
        self.held += text
        return self._left_open() if len(self.held) > self.MOST else ""

    def _inner(self, ch: str) -> str:
        if self.newlines < 2:
            if not ch.isspace():
                self.newlines = 0
            elif self.held.strip():               # "<angle>" on a line of its own
                self.newlines += ch == "\n"
            return self._kept(ch)
        self.gap += ch
        if self._LABEL.match(self.gap):
            self.held += self.gap
            self.gap, self.newlines = "", 0       # another beat
        elif len(self.gap.lstrip()) > self._LABEL_MOST:
            gap = self.gap
            kept = self._left_open() if self.decoded else ""
            self._close()
            return f"{kept}\n\n{gap}" if kept else gap
        return ""


def canonical_key(key: str) -> str:
    """A top-level key as the reader reads it (§903)."""
    name = re.sub(r"[\s\-]+", "_", str(key or "").strip().lower())
    return ALIASES.get(name, name)


#: Prose that may sit around the object and is never spoken: a code fence.
_FENCE = re.compile(r"```(?:json)?", re.I)
_MARKER = re.compile(r"<<[^<>]*>>", re.S)

#: More than this many letters of prose before any "{" means the writer did
#: not answer in JSON: spoken as prose from there.
_PROSE_AFTER = 24
#: ... and only once a sentence of it has ended, or it runs this long: "Here
#: is the episode, as the JSON object:" is a preamble the object follows, and
#: deciding on it spoke the object aloud (§883 review).
_SENTENCE_DONE = re.compile(r"[.!?][\"')\]]*\s")
_PREAMBLE_MOST = 240


#: Words a repeat is not judged by (§882).
_STOP = frozenset("""a an and are as at be been but by for from had has have he
her his in into is it its of on or that the their them they this to was were
which who will with would than then there these those after before about over
under said says not more most also just only very what when where while why
how""".split())
#: A body or close sentence of at least `REPEAT_LEAST` content words, this
#: share of them already said, retells (§882: measured on the first five
#: structured episodes; the examples score under it).
REPEAT_SHARE = 0.65
REPEAT_LEAST = 6


def content_words(text: str) -> set:
    """The words a sentence's information is in: no stop words, no short
    words except numbers. Commas inside numbers are dropped first."""
    text = re.sub(r"(?<=\d),(?=\d)", "", str(text or "").lower())
    return {w for w in re.findall(r"[a-z0-9][a-z0-9'.]*[a-z0-9]|[a-z0-9]", text)
            if w not in _STOP and (len(w) > 3 or w[0].isdigit())}


def _sentence_end(text: str):
    from script_generator import find_sentence_end

    return find_sentence_end(text)


def repeats_in(frame: list, later: list) -> list:
    """Sentences of `later` that retell `frame` or an earlier one of `later`
    (§882; reused for prose, §929)."""
    seen = set()
    for text in frame:
        for sentence in split_sentences(text):
            seen |= content_words(sentence)
    found = []
    for text in later:
        for sentence in split_sentences(text):
            mine = content_words(sentence)
            if (len(mine) >= REPEAT_LEAST
                    and len(mine & seen) >= REPEAT_SHARE * len(mine)):
                found.append(sentence)
            seen |= mine
    return found


def prose_record(text: str, kind: str = "search", trimmed_words: int = 0) -> dict:
    """The frame of a prose script, measured as a structured one is (§929,
    P3.3): its paragraphs (blank lines) read as lede, nut graf, body and
    close - the first, the second, the last and what is between - with the
    sentences in each, the sentences over their limits, the repeats and the
    words left out to keep the close. A script with fewer than four
    paragraphs records what it has; `framed` says whether it had all four.
    Report only. Never raises."""
    try:
        s = L.structure(kind)
        text = re.sub(r"<<[A-Z_]+:.*?>>", "", str(text or ""), flags=re.S)
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        out: dict = {"mode": "prose", "paragraphs": len(paras),
                     "framed": len(paras) >= 4,
                     "trimmed_words": int(trimmed_words or 0)}
        if not paras:
            return out
        framed = len(paras) >= 4
        parts = {"lede": paras[:1], "nut_graf": paras[1:2] if framed else [],
                 "body": paras[2:-1] if framed else paras[1:-1],
                 "close": paras[-1:] if len(paras) > 1 else []}
        over = 0
        for name, texts in parts.items():
            sentences = [x for t in texts for x in split_sentences(t)]
            out[name] = {"sentences": len(sentences),
                         "words": sum(L.count_words(t) for t in texts)}
            section = getattr(s, name, None)
            if section is not None and texts and len(sentences) > section.max_sentences:
                over += len(sentences) - section.max_sentences
            over += sum(1 for x in sentences if L.count_words(x) > s.max_sentence_words)
        out["body"]["paragraphs"] = len(parts["body"])
        out["over_limit"] = over
        out["long_sentences"] = sum(
            1 for p in paras for x in split_sentences(p)
            if L.count_words(x) > s.max_sentence_words)
        out["repeats"] = len(repeats_in(parts["lede"] + parts["nut_graf"],
                                        parts["body"] + parts["close"]))
        import episode_contract

        # The contract's codes, counted as on every surface (§930).
        out["contract"] = episode_contract.codes(
            episode_contract.check(episode_contract.from_prose(text), kind))
        return out
    except Exception:  # noqa: BLE001 - a measure never costs an episode
        return {"mode": "prose"}


def split_sentences(text: str) -> list:
    """`text` cut where `_ScriptReader` would cut it - the same splitter, so
    a count here is the count the listener hears. The tail is a sentence."""
    out = []
    rest = " ".join(str(text or "").split())
    while rest:
        match = _sentence_end(rest + " X")  # a capital after: decide the last
        if match is None or match.end() > len(rest):
            break
        out.append(rest[: match.end()].strip())
        rest = rest[match.end():].strip()
    if rest:
        out.append(rest)
    return [s for s in out if s]


class _Section:
    """What one spoken section held, as written and as spoken."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.raw = ""                 # everything the writer wrote here
        self.pending = ""             # written, not yet cut into a sentence
        self.spoken: list = []        # sentences handed on
        self.dropped: list = []       # sentences past the limits
        self.closed = False

    @property
    def words(self) -> int:
        return sum(L.count_words(s) for s in self.spoken)


def _ended(text: str) -> str:
    """`text` with a full stop if it has no end of its own: a section or a
    paragraph written without one ran into the next as one sentence ("The
    Eagles won on Sunday they lead.", §883 review)."""
    stripped = text.rstrip()
    if not stripped or re.search(r"[.!?…][\"'’”)\]]*$", stripped):
        return text
    return stripped + "."


class StructuredStream:
    """JSON from the writer in, speakable text out (module docstring)."""

    #: What the writer was asked to answer in (§930): "json" or "tags".
    format = "json"

    def __init__(self, structure: "L.Structure") -> None:
        self.s = structure
        self.mode = "pre"             # pre -> json -> post, or prose
        self.pre = ""
        # The JSON reader's state.
        self.stack: list = []         # "{" or "["
        self.expect = "value"         # key, colon, value, comma
        self.key = ""                 # the top-level key being read
        self.in_string = False
        self.string_is_key = False
        self.escape = ""              # "" | "\\" | "\\uXXXX" being read
        self.token = ""               # a string or a bare word being read
        # What was written.
        self.sections = {name: _Section(name) for name in _STREAMED}
        self.paragraphs: list = []    # body paragraphs as written
        self.kept: list = []          # their indexes, spoken
        self.trimmed: list = []       # their indexes, dropped for the cap
        self.angle = ""
        self.points: list = []
        self.other: dict = {}
        self.stray = ""               # prose outside the object, not spoken
        self.emitted_words = 0
        self.body_words = 0
        self.post_open = False        # a "<<" seen after the object
        self.lede_lost = False        # a check removed every lede sentence
        #: No close sentence reached the listener (§903): none written, or
        #: every one removed by a limit or a check. Set by `note_heard`.
        self.close_lost = False
        #: Top-level keys the reader did not know, so did not speak (§903).
        self.unknown: list = []
        #: A body paragraph written as an object: its fields so far (§903).
        self.item: dict = {}
        self.subkey = ""
        #: A '"' met inside a value string, and what has followed it: held
        #: until it is clear whether it ends the string or is a quotation
        #: mark the writer did not escape (§921).
        self.quote = ""
        #: Everything the writer wrote, for the closing lines of an object
        #: that never closed, and for an error's context (§921).
        self.raw = ""
        #: Top-level "keys" that were only punctuation: the reader had lost
        #: its place in the JSON (§921), with what it had read.
        self.lost_place: list = []
        #: Sections a call before this one finished saying (§1005): whatever
        #: a later call writes in them is the same thing told again.
        self.done: set = set()
        #: How many answers this script was read from; >1 after a hand-over.
        self.calls = 1
        #: Prose held from a "{" until it is clear it opens the object.
        self.brace = ""

    # -- another answer (§1005) ----------------------------------------------
    def new_call(self, unsaid: str = "") -> dict:
        """Another writer call carries this script on (the tandem's
        hand-over, §456): its answer is a whole object of its own, so the
        reader starts one, with what was said still counted. Without this the
        second object was read *inside* the first one's half-written string -
        `This de{"angle.` was spoken, and the planning line after it.

        `unsaid` is text already handed on that never reached the listener.
        Returns what `restore` puts back if the second call never speaks."""
        before = copy.deepcopy(self.__dict__)
        self._take_back(unsaid)
        self._begin_again()
        self.calls += 1
        return before

    def restore(self, before: dict) -> None:
        """As it was before `new_call`: the first call carries on."""
        self.__dict__.clear()
        self.__dict__.update(before)

    def _take_back(self, unsaid: str) -> None:
        rest = " ".join(str(unsaid or "").split())
        for name in ("close", "nut_graf", "lede"):
            spoken = self.sections[name].spoken
            while rest and spoken and rest.endswith(spoken[-1]):
                gone = spoken.pop()
                rest = rest[: -len(gone)].rstrip()
                self.emitted_words -= L.count_words(gone)

    def _begin_again(self) -> None:
        """The reader's place in the JSON, back at the start; what was said
        and written stays. An unfinished sentence is set aside, never said."""
        said = {name: bool(s.spoken) for name, s in self.sections.items()}
        if said["lede"] or said["nut_graf"] or self.kept:
            self.done.add("lede")
        nut = self.sections["nut_graf"]
        if self.kept or (nut.closed and nut.spoken
                         and len(nut.spoken) >= self.s.nut_graf.min_sentences):
            self.done.add("nut_graf")
        for section in self.sections.values():
            section.pending = ""
            section.raw = "".join(x + " " for x in section.spoken + section.dropped)
            section.closed = False
        self.mode, self.pre, self.raw = "pre", "", ""
        self.stack, self.expect, self.key = [], "value", ""
        self.in_string = self.string_is_key = self.post_open = False
        self.escape = self.token = self.quote = self.subkey = self.brace = ""
        self.item, self.points = {}, []

    def _reopen(self) -> None:
        """An object that begins inside another (§1005): read as the answer."""
        log.warning("the writer's answer began again inside itself; reading "
                    "the new one: %r", self.raw[-_LOST_TAIL:])
        raw = self.raw
        self._begin_again()
        self.raw = raw
        self.mode, self.stack, self.expect = "json", ["{"], "key"

    # -- feeding -------------------------------------------------------------
    def feed(self, text: str) -> str:
        """The writer's next text; returns what may be read as speech."""
        out: list = []
        text = str(text or "")
        self.raw += text
        for ch in text:
            out.append(self._char(ch))
        return "".join(out)

    def finish(self) -> str:
        """The end of the writer's answer: what is still owed to the reader.
        A section cut off mid-sentence hands on its tail, and the reader's
        own `finish(cut_off=...)` decides whether half a sentence is said."""
        if self.mode == "pre":
            # No "{" ever came: whatever was written is the script.
            text, self.pre = self.pre, ""
            # A second call that answered nothing: the script is still the
            # first call's, so a close it lacks is still a lost one (§1005).
            self.mode = "post" if self.calls > 1 and not text.strip() else "prose"
            return text
        if self.mode != "json":
            return ""                 # a held "{" that opened nothing goes too
        out = []
        if self.quote:
            # The answer ended on a held '"': it closed its string.
            held, self.quote = self.quote[1:], ""
            out.append(self._string_end())
            for ch in held:
                out.append(self._char(ch))
            if self.mode != "json":
                return "".join(out)
        if self.in_string and not self.string_is_key and self.key in _STREAMED:
            out.append(self._flush(self.sections[self.key], final=True))
        # An object that never closed (§921): its closing lines, if the
        # writer wrote them, are still the episode's title and ways down.
        at = self.raw.rfind("<<TITLE")
        if at < 0:
            at = min((i for i in (self.raw.rfind("<<" + k) for k in
                                  ("SUMMARY", "CATEGORY", "NEXT", "THREADS"))
                      if i >= 0), default=-1)
        if at >= 0:
            out.append("\n" + self.raw[at:])
        return "".join(out)

    # -- the reader, one character at a time ---------------------------------
    def _char(self, ch: str) -> str:
        if self.mode == "prose":
            return self._prose(ch)
        if self.mode == "post":
            return self._post(ch)
        if self.mode == "pre":
            return self._pre(ch)
        return self._json(ch)

    def _prose(self, ch: str) -> str:
        """Prose, as it comes - until it turns out to hold the object after
        all (§1005), which is then read as one, never aloud."""
        if not self.brace and ch != "{":
            return ch
        held = self.brace + ch
        opens = _OBJECT_OPENS.match(held)
        if opens and canonical_key(opens.group(1)) in _KNOWN:
            self._reopen()
            return "".join(self._json(c) for c in held[1:])
        if _OBJECT_MAY_OPEN.match(held):
            self.brace = held
            return ""
        self.brace = ""
        if ch == "{":
            self.brace, held = ch, held[:-1]
        return held

    def _pre(self, ch: str) -> str:
        if ch != "{":
            self.pre += ch
            stripped = _FENCE.sub("", _MARKER.sub("", self.pre))
            if "<<" in stripped:
                stripped = stripped[: stripped.index("<<")]
            if len(re.sub(r"\s", "", stripped)) > _PROSE_AFTER and (
                    _SENTENCE_DONE.search(stripped)
                    or len(stripped) > _PREAMBLE_MOST):
                # Prose, not JSON: said as written, markers and all.
                self.mode = "prose"
                log.info("the writer answered in prose, not JSON; spoken as prose")
                text, self.pre = self.pre, ""
                return text
            return ""
        # The object opens: the <<SAY:>> lines before it go on to the reader,
        # anything else before it (a fence) does not.
        markers = "".join(m.group(0) + "\n" for m in _MARKER.finditer(self.pre))
        self.stray += _FENCE.sub("", _MARKER.sub("", self.pre)).strip()
        self.pre = ""
        self.mode = "json"
        self.stack = ["{"]
        self.expect = "key"
        return markers

    def _post(self, ch: str) -> str:
        if self.post_open:
            return ch
        if ch == "<":
            self.post_open = True
            return ch
        if not ch.isspace() and ch != "`":
            self.stray += ch
        return ""

    def _json(self, ch: str) -> str:
        if self.in_string:
            return self._string_char(ch)
        if ch.isspace():
            return ""
        if ch == '"':
            self.in_string = True
            self.string_is_key = (self.expect == "key" and self.stack[-1] == "{")
            self.token = ""
            return ""
        if ch == ":":
            self.expect = "value"
            return ""
        if ch == ",":
            self.expect = "key" if self.stack[-1] == "{" else "value"
            return ""
        if ch == "{" and len(self.stack) == 1 and self.expect != "value":
            self._reopen()            # between two fields: never valid JSON
            return ""
        if ch in "{[":
            self.stack.append(ch)
            self.expect = "key" if ch == "{" else "value"
            return ""
        if ch in "}]":
            out = ""
            if (ch == "}" and len(self.stack) == 3 and self.key == _BODY
                    and self.stack[1] == "["):
                out = self._item_paragraph()
            if self.stack:
                self.stack.pop()
            if not self.stack:
                self.mode = "post"
                return out
            self.expect = "comma"
            return out
        # A bare value (a number, true, null): read past, never spoken.
        return ""

    def _string_char(self, ch: str) -> str:
        if self.quote:
            return self._quoted(ch)
        if self.escape:
            return self._escaped(ch)
        if ch == "\\":
            self.escape = "\\"
            return ""
        if ch == '"':
            if self.string_is_key:
                return self._string_end()
            self.quote = ch
            return ""
        return self._string_text(ch)

    def _quoted(self, ch: str) -> str:
        """A '"' inside a value string ends it only when what follows is
        structure (§921): `}` or `]`, or a `,` before `"`, `{` or `[`.
        Anything else - a word, a full stop - and it was a quotation mark
        the writer did not escape, kept in its sentence. News quotes people,
        and one unescaped mark used to cost the rest of the episode.

        A `:` after it is structure of another kind (§1005): what stands
        between the two marks is a field's name, and the string before it was
        never closed, or an object began inside it. Neither is speech."""
        self.quote += ch
        rest = self.quote[1:].lstrip()
        if not rest:
            return ""
        if rest[0] == ",":
            after = rest[1:].lstrip()
            if not after:
                return ""
            ends = after[0] in '"{['
        elif rest[0] == ":":
            after = rest[1:].lstrip()
            if not after:
                return ""
            if after[0] in '"[{':
                held = self.quote[1:]
                out = self._field_inside()
                if out is not None:
                    self.quote = ""
                    return out + "".join(self._char(c) for c in held)
            ends = False              # "a mess": the words go on
        else:
            ends = rest[0] in "}]"
        held, self.quote = self.quote[1:], ""
        out = [self._string_end() if ends else self._string_text('"')]
        for c in held:
            out.append(self._char(c))
        return "".join(out)

    def _field_inside(self) -> Optional[str]:
        """The string being read ends in a field's name (§1005): what comes
        before the name ends its section, and the reader goes on from the
        field. None when it is not one of the script's fields."""
        section = (self.sections[self.key]
                   if len(self.stack) == 1 and self.key in _STREAMED else None)
        text = section.pending if section is not None else self.token
        match = _KEY_TAIL.search(text)
        if match:
            name, lead, at = match.group("key"), match.group("lead"), match.start()
        elif canonical_key(text) in _KNOWN:
            name, lead, at = text, "", 0      # `"lede": "nut_graf": ...`
        else:
            return None
        key = canonical_key(name)
        if key not in _KNOWN and not (_OWN_KEY.search(key) and lead.strip()):
            return None
        kept = text[:at]
        whole = bool(re.search(r"[.!?…][\"'’”)\]]*\s*$", kept))
        again = "{" in lead
        if again and not whole:
            kept = kept[: len(kept) - len(kept.lstrip())]   # half a thought
        if section is not None:
            section.raw = section.raw[: len(section.raw) - len(text)] + kept
            section.pending = kept
        else:
            self.token = kept
        out = self._string_end() if kept.strip() or not again else ""
        self.in_string, self.token = False, ""
        if again:
            self._reopen()
        self.stack = ["{"]
        self._name_key(name)
        self.expect = "colon"
        return out

    def _escaped(self, ch: str) -> str:
        if self.escape == "\\":
            if ch == "u":
                self.escape = "\\u"
                return ""
            self.escape = ""
            return self._string_text({"n": " ", "t": " ", "r": " ", "b": "",
                                      "f": ""}.get(ch, ch))
        self.escape += ch
        if len(self.escape) < 6:
            return ""
        code, self.escape = self.escape[2:], ""
        try:
            char = chr(int(code, 16))
        except ValueError:
            char = ""
        if 0xD800 <= ord(char or " ") <= 0xDFFF:
            char = ""                 # half a surrogate pair: not speech
        return self._string_text(char)

    def _string_text(self, text: str) -> str:
        if self.string_is_key or not text:
            self.token += text
            return ""
        depth = len(self.stack)
        if depth == 1 and self.key in _STREAMED:
            section = self.sections[self.key]
            section.raw += text
            section.pending += text
            if self.key in self.done:
                return ""             # said by the call before (§1005)
            return self._flush(section, final=False)
        self.token += text
        return ""

    def _name_key(self, value: str) -> None:
        """A top-level field's name, read."""
        self.key = canonical_key(value)
        # A key the writer marks as its own ("_note", "lede_check")
        # is never a section: not spoken, and not an error (§903's
        # eval, §921).
        if not re.search(r"[a-z0-9]", self.key):
            # Only punctuation: not a name the writer chose, but the
            # reader lost in the JSON (§921).
            self.lost_place.append(self.raw[-_LOST_TAIL:])
        elif (self.key not in _KNOWN and not _OWN_KEY.search(self.key)
                and self.key not in self.unknown):
            self.unknown.append(self.key)

    def _string_end(self) -> str:
        self.in_string = False
        value, self.token = self.token, ""
        if self.string_is_key and value.rstrip().endswith("{"):
            self._reopen()            # begun again inside a field's name: this
            self.in_string = self.string_is_key = True   # mark opens its first
            return ""
        if self.string_is_key:
            if len(self.stack) == 1:
                self._name_key(value)
            elif canonical_key(value) in _ONLY_TOP:
                self._reopen()        # an answer begun again as a value
                self._name_key(value)
            elif len(self.stack) == 3:
                self.subkey = value.strip().lower()
            self.expect = "colon"
            return ""
        self.expect = "comma"
        depth = len(self.stack)
        if depth == 1 and self.key in _STREAMED:
            section = self.sections[self.key]
            out = self._flush(section, final=True, ended=True)
            section.closed = True
            return out
        if depth == 1 and self.key == "angle":
            self.angle = " ".join(value.split())
        elif depth == 2 and self.key == "body_points" and self.stack[-1] == "[":
            self.points.append(" ".join(value.split()))
        elif depth == 2 and self.key == _BODY and self.stack[-1] == "[":
            return self._paragraph(value)
        elif depth == 1 and self.key == _BODY:
            # A body written as one string, not a list: one paragraph, never
            # lost (§883 review).
            return self._paragraph(value)
        elif depth == 3 and self.key == _BODY and self.stack[-1] == "{":
            # A paragraph written as an object (§903): held until it closes.
            self.item[self.subkey] = value
        elif depth == 2 and self.key in _STREAMED and self.stack[-1] == "[":
            # A lede, nut graf or close written as a list of sentences: each
            # is said as its section's, never lost (§883 review).
            section = self.sections[self.key]
            section.raw += value + " "
            section.pending += value + " "
            return self._flush(section, final=True, ended=True)
        elif depth == 1:
            self.other[self.key] = value
        return ""

    def _item_paragraph(self) -> str:
        """A body paragraph written as an object, spoken from its text field
        (or, failing every known one, its longest string) - never lost."""
        item, self.item, self.subkey = self.item, {}, ""
        texts = {k: v for k, v in item.items() if isinstance(v, str) and v.strip()}
        if not texts:
            return ""
        chosen = next((texts[f] for f in _PARAGRAPH_FIELDS if f in texts),
                      max(texts.values(), key=len))
        return self._paragraph(chosen)

    # -- holding the limits --------------------------------------------------
    def _flush(self, section: _Section, final: bool, ended: bool = False) -> str:
        """The complete sentences of a streamed section, each spoken only
        within its section's sentence limit and the cap."""
        out = []
        if section.name in self.done:
            # The call before said this section (§1005): told again, in other
            # words, it is not said - and it is not on the record as written.
            section.raw = section.raw[: len(section.raw) - len(section.pending)]
            section.pending = ""
            return ""
        while True:
            match = _sentence_end(section.pending)
            if match is None:
                break
            sentence = section.pending[: match.end()]
            section.pending = section.pending[match.end():]
            out.append(self._sentence(section, sentence))
        if final:
            tail, section.pending = section.pending, ""
            if tail.strip():
                # A section that closed is a whole thought, so its last
                # sentence gets an end (§883 review); a tail the answer was
                # cut off in stays as it is, for the reader's own
                # `finish(cut_off=...)` to judge.
                out.append(self._sentence(section, _ended(tail) if ended else tail))
        return "".join(out)

    def _sentence(self, section: _Section, sentence: str) -> str:
        sentence = " ".join(sentence.split())
        if not sentence:
            return ""
        limit = self.s.section(section.name)
        words = L.count_words(sentence)
        if (limit is not None and len(section.spoken) >= limit.max_sentences) \
                or self.emitted_words + words > self.s.script_cap_words:
            section.dropped.append(sentence)
            return ""
        # A section after the lede opens on a blank line, which the reader
        # passes on as a section start (§931, P5.1): a pause, its own chunk.
        lead = "\n\n" if not section.spoken and section.name != "lede" else ""
        section.spoken.append(sentence)
        self.emitted_words += words
        return lead + sentence + " "

    def _paragraph(self, value: str) -> str:
        """One body paragraph, whole: spoken if it fits the body's room
        beside the close, otherwise it and every one after it are dropped."""
        text = _ended(" ".join(value.split())) if value.strip() else ""
        index = len(self.paragraphs)
        self.paragraphs.append(text)
        if not text:
            return ""
        words = L.count_words(text)
        frame = self.sections["lede"].words + self.sections["nut_graf"].words
        room = self.s.body_room(frame)
        if self.trimmed or self.body_words + words > room:
            self.trimmed.append(index)
            return ""
        self.kept.append(index)
        self.body_words += words
        self.emitted_words += words
        return "\n\n" + text + " "      # a section of its own (§931)

    # -- what was written ----------------------------------------------------
    def record(self) -> dict:
        """The structure as written and as spoken, for the quality row and the
        log (`measures["length"]["structure"]`)."""
        out: dict = {"mode": self.mode if self.mode != "post" else "json",
                     "spoken_words": self.emitted_words}
        for name, section in self.sections.items():
            written = split_sentences(section.raw)
            out[name] = {"sentences": len(written),
                         "words": L.count_words(section.raw),
                         "spoken_sentences": len(section.spoken),
                         "spoken_words": section.words,
                         "dropped_sentences": len(section.dropped)}
        out["body"] = {"paragraphs": len(self.paragraphs),
                       "words": sum(L.count_words(p) for p in self.paragraphs),
                       "spoken_paragraphs": len(self.kept),
                       "spoken_words": self.body_words,
                       "trimmed_paragraphs": len(self.trimmed)}
        out["body_points"] = len(self.points)
        out["angle"] = bool(self.angle)
        import beat_rules

        if beat_rules.on():
            # What it planned beside what it wrote (§1041): cut to a length, it
            # is for reading back and never spoken.
            out["plan"] = {"angle": self.angle[:beat_rules.KEPT_CHARACTERS],
                           "beats": [p[:beat_rules.KEPT_CHARACTERS]
                                     for p in self.points[:8]]}
            if self.mode != "prose":
                out["beat_warnings"] = beat_rules.warnings(self.contract_script(),
                                                           self.s.kind)
        out["trimmed"] = bool(self.trimmed) or any(
            s.dropped for s in self.sections.values())
        out["long_sentences"] = len(self.long_sentences())
        out["repeats"] = len(self.repeats())
        if self.mode != "prose":
            import episode_contract

            # The contract's codes, counted as on every surface (§930).
            out["contract"] = episode_contract.codes(
                episode_contract.check(self.contract_script(), self.s.kind))
        out["lede_lost"] = self.lede_lost
        out["close_lost"] = self.close_lost
        if self.unknown:
            out["unknown_sections"] = list(self.unknown)
        if self.lost_place:
            out["lost_place"] = len(self.lost_place)
        if self.stray:
            out["stray_chars"] = len(self.stray)
        return out

    def note_heard(self, heard: list) -> None:
        """What the reader actually passed on, after its checks. A lede
        every sentence of which a check removed (a score no scoreboard
        confirms, §882's Eagles episode) leaves the nut graf opening on
        nothing: marked, for the one revision ahead of the tap."""
        said = [content_words(getattr(h, "sentence", h)) for h in heard or ()]

        def kept(sentence):
            mine = content_words(sentence)
            return not mine or any(len(mine & h) >= 0.8 * len(mine) for h in said)

        # The close (§903): an episode whose close never reached the voice
        # stops wherever its last surviving sentence was - the cut-off a
        # listener heard as the episode breaking. Only a JSON answer has one.
        if self.mode in ("json", "post"):
            close = self.sections["close"].spoken
            self.close_lost = not close or not any(kept(s) for s in close)
        lede = self.sections["lede"].spoken
        if not lede:
            return
        self.lede_lost = not any(kept(s) for s in lede)

    def repeats(self) -> list:
        """Body and close sentences that retell what was already said - the
        lede, the nut graf or an earlier paragraph (§882)."""
        return repeats_in([self.sections[n].raw for n in ("lede", "nut_graf")],
                          list(self.paragraphs) + [self.sections["close"].raw])

    def long_sentences(self) -> list:
        limit = self.s.max_sentence_words
        texts = [self.sections[n].raw for n in _STREAMED] + list(self.paragraphs)
        return [s for t in texts for s in split_sentences(t)
                if L.count_words(s) > limit]

    def violations(self) -> list:
        """What a revision is asked to fix, with the numbers: each a
        sentence the writer can act on. Empty for a script that held every
        limit. Prose has one: it was not built in sections. The checks are
        `episode_contract`'s (§930), the same on every surface."""
        if self.mode == "prose":
            return ["It was not written as the JSON object asked for."]
        import episode_contract

        return [v.message for v in episode_contract.check(self.contract_script(),
                                                          self.s.kind)]

    def contract_script(self):
        """This script as `episode_contract` reads it: the sentences as
        written, by part (§930)."""
        import episode_contract

        return episode_contract.Script(
            lede=split_sentences(self.sections["lede"].raw),
            nut_graf=split_sentences(self.sections["nut_graf"].raw),
            body=[split_sentences(p) for p in self.paragraphs],
            close=split_sentences(self.sections["close"].raw),
            lede_lost=self.lede_lost, close_lost=self.close_lost)

    def holding(self, texts: dict, paragraphs: list) -> "StructuredStream":
        """A copy holding other words, with the same limits and planning
        fields: what a rewrite of the script *as spoken* starts from (§990).
        `texts` is the lede, the nut graf and the close."""
        out = copy.copy(self)
        out.sections = {}
        for name in _STREAMED:
            section = out.sections[name] = _Section(name)
            section.raw = str(texts.get(name) or "")
            section.spoken = split_sentences(section.raw)
        out.paragraphs = [p for p in paragraphs if p]
        out.kept, out.trimmed = list(range(len(out.paragraphs))), []
        return out

    def as_json(self) -> dict:
        """The script as the writer wrote it, every sentence included, for a
        revision to start from."""
        import beat_rules

        points = beat_rules.field() if beat_rules.on() else "body_points"
        return {"angle": self.angle,
                "lede": " ".join(self.sections["lede"].raw.split()),
                "nut_graf": " ".join(self.sections["nut_graf"].raw.split()),
                points: list(self.points),
                "body": list(self.paragraphs),
                "close": " ".join(self.sections["close"].raw.split())}


def revise_instruction(stream: StructuredStream) -> str:
    """The one revision's request: every failed limit with its numbers, and
    how to fix it - cut the lowest-value points, never compress."""
    found = stream.violations()
    if not found:
        return ""
    return ("\n".join(f"- {line}" for line in found)
            + "\n\nFix these by cutting the lowest-value points and sentences, "
            "never by squeezing the same content into denser sentences. "
            + _for_the_ear(stream.s.kind) + "Keep "
            "every sentence the fixes do not touch, word for word.")


def _for_the_ear(kind: str = "search") -> str:
    """How a rhythm is fixed (§980): by splitting, never by padding and never
    at the price of a fact. "" while the switch is off."""
    import ear_rules

    if not ear_rules.on():
        return ""
    return ("Fix the rhythm by splitting a long sentence into two that say the "
            "same thing in no more words. Never cut a fact the story needs to "
            "fix the rhythm. Split only what the list below names: a sentence it "
            "does not name stays as it is. " + ear_rules.reminder(kind) + " ")


#: The tags a tagged script is written in (§930, P4.8), each read through
#: `ALIASES`; `p` is a body paragraph.
_TAG = re.compile(r"^</?([a-z_]+)>$", re.I)
_TAG_START = re.compile(r"^</?[a-z_]*$", re.I)
#: The closing lines that end a tagged script, even with a section left open.
_CLOSING_LINE = re.compile(r"<<(?:TITLE|SUMMARY|CATEGORY|NEXT|THREADS)\b")
_TAG_MOST = 24


class TaggedStream(StructuredStream):
    """A structured script written in tagged sections, not JSON (§930, P4.8,
    decision D12): `<angle>`, `<lede>`, `<nut>`, `<points>`, `<body>` of
    `<p>`s, `<close>`, then the closing lines. Nothing inside a section is
    escaped, so a quotation mark is text. It feeds the same section objects
    as `StructuredStream` - the sentence limits, the word cap, `body_room`,
    the record and the one revision are that code - and reads as the text
    streams: the lede sentence by sentence, each `<p>` when it closes.

    Forgiving by design: an opening tag closes a section left open; a tag
    name is read through `ALIASES`; `<angle>` and `<points>` are never
    spoken; an unknown tag's text is not spoken and its name is recorded;
    text outside every tag is not spoken; a `<` that opens no tag is text. A
    writer that answers in JSON anyway is read as JSON, one that answers in
    prose is spoken as prose."""

    format = "tags"

    def __init__(self, structure: "L.Structure") -> None:
        super().__init__(structure)
        self.section_name = ""        # the open section, canonical
        self.tag = ""                 # a "<..." being read
        self.text = ""                # the open angle/points/unknown/p text
        self.in_p = False
        self.loose = ""               # body text outside every <p>

    def _begin_again(self) -> None:
        super()._begin_again()
        self.format = "tags"
        self.section_name = self.tag = self.text = self.loose = ""
        self.in_p = False

    def _reopen(self) -> None:
        super()._reopen()
        self.format = "json"          # only an object begins again this way

    def _char(self, ch: str) -> str:
        if self.mode in ("json", "prose") or (self.mode == "post" and self.format == "json"):
            return super()._char(ch)
        if self.mode == "post":
            return ch                 # the closing lines, for the reader
        if self.tag or ch == "<":
            return self._tag_char(ch)
        if self.mode == "pre":
            return self._pre_tags(ch)
        return self._text(ch)

    # -- before the first tag ------------------------------------------------
    def _pre_tags(self, ch: str) -> str:
        if ch == "{" and not _MARKER.sub("", self.pre).strip():
            # A writer that answered in JSON anyway: read as JSON.
            self.format = "json"
            return super()._pre(ch)
        self.pre += ch
        stripped = _FENCE.sub("", _MARKER.sub("", self.pre))
        if "<<" in stripped:
            stripped = stripped[: stripped.index("<<")]
        if len(re.sub(r"\s", "", stripped)) > _PROSE_AFTER and (
                _SENTENCE_DONE.search(stripped) or len(stripped) > _PREAMBLE_MOST):
            self.mode = "prose"
            log.info("the writer answered in prose, not tags; spoken as prose")
            text, self.pre = self.pre, ""
            return text
        return ""

    # -- tags -------------------------------------------------------------------
    def _tag_char(self, ch: str) -> str:
        self.tag += ch
        tag = self.tag
        if tag == "<<" or tag.startswith("<<"):
            return self._marker()
        if tag == "<":
            return ""
        if ch == ">":
            self.tag = ""
            match = _TAG.match(tag)
            if match:
                return self._open_or_close(match.group(1).lower(), tag.startswith("</"))
            return self._as_text(tag)
        if _TAG_START.match(tag) and len(tag) < _TAG_MOST:
            return ""
        self.tag = ""
        return self._as_text(tag)

    def _marker(self) -> str:
        """A `<<` line: before the first tag (SAY lines) it goes on to the
        reader; a closing line ends the script, closing what is open; any
        other inside a section is the section's text, as in JSON."""
        tag = self.tag
        if not tag.endswith(">>") and len(tag) < 400:
            if self.mode != "pre" and len(tag) >= 7 and tag[2:3].isupper() \
                    and _CLOSING_LINE.match(tag + " "):
                self.tag = ""
                out = self._close_open()
                self.mode = "post"
                return out + "\n" + tag
            return ""
        self.tag = ""
        if self.mode == "pre":
            self.pre += tag
            return tag + "\n"
        if _CLOSING_LINE.match(tag):
            out = self._close_open()
            self.mode = "post"
            return out + "\n" + tag
        return self._text_run(tag)

    def _as_text(self, text: str) -> str:
        if self.mode == "pre":
            out = ""
            for ch in text:
                out += self._pre_tags(ch)
            return out
        return self._text_run(text)

    def _open_or_close(self, name: str, closing: bool) -> str:
        if self.mode == "pre":
            self.stray += _FENCE.sub("", _MARKER.sub("", self.pre)).strip()
            self.pre = ""
            self.mode = "tags"
        name = "p" if name in ("p", "paragraph") else canonical_key(name)
        if name == "p":
            out = self._end_p() if self.in_p else ""
            if not closing:
                if self.section_name != _BODY:
                    out += self._close_open()
                    self.section_name = _BODY
                self.in_p = True
            return out
        if closing:
            if name == self.section_name:
                out = self._close_open()
                if name == "close":
                    self.mode = "post"
                return out
            return ""                 # a stray closing tag: nothing to close
        out = self._close_open()
        self.section_name = name
        if name not in _KNOWN and not _OWN_KEY.search(name) and name not in self.unknown:
            self.unknown.append(name)
        return out

    def _close_open(self) -> str:
        """Close whatever section is open (an opening tag, a closing tag or
        the closing lines): its last sentence ended, its text filed."""
        name, self.section_name = self.section_name, ""
        out = ""
        if name in _STREAMED:
            section = self.sections[name]
            out = self._flush(section, final=True, ended=True)
            section.closed = True
        elif name == _BODY:
            out = self._end_p() if self.in_p else ""
            loose, self.loose = self.loose, ""
            for part in re.split(r"\n\s*\n", loose):
                if part.strip():
                    out += self._paragraph(part)   # never lost
        elif name == "angle":
            self.angle = " ".join(self.text.split())
        elif name == "body_points":
            self.points = [" ".join(x.split()) for x in re.split(r"[;\n]", self.text)
                           if x.strip()]
        self.text = ""
        return out

    def _end_p(self) -> str:
        self.in_p = False
        text, self.text = self.text, ""
        return self._paragraph(text)

    # -- text -------------------------------------------------------------------
    def _text(self, ch: str) -> str:
        return self._text_run(ch)

    def _text_run(self, text: str) -> str:
        name = self.section_name
        if name in _STREAMED:
            section = self.sections[name]
            section.raw += text
            section.pending += text
            if name in self.done:
                return ""             # said by the call before (§1005)
            return self._flush(section, final=False)
        if name == _BODY:
            if self.in_p:
                self.text += text
            else:
                self.loose += text
            return ""
        if name:
            self.text += text         # angle, points or an unknown tag
            return ""
        if not text.isspace():
            self.stray += text        # outside every tag: never spoken
        return ""

    def finish(self) -> str:
        if self.format == "json" or self.mode in ("prose", "json"):
            return super().finish()
        if self.mode == "pre":
            text, self.pre = self.pre + self.tag, ""
            self.tag = ""
            self.mode = "post" if self.calls > 1 and not text.strip() else "prose"
            return text
        out = ""
        if self.tag and self.mode != "post":
            tag, self.tag = self.tag, ""
            out += self._text_run(tag)
        if self.section_name in _STREAMED:
            # Cut off inside a section: the tail goes on unended, for the
            # reader's own `finish(cut_off=...)` to judge.
            section = self.sections[self.section_name]
            out += self._flush(section, final=True)
            self.section_name = ""
        elif self.section_name:
            out += self._close_open()
        return out

    def record(self) -> dict:
        out = super().record()
        if out.get("mode") in ("json", "tags", "pre") and self.format == "tags":
            out["mode"] = "tags"
        return out

    def violations(self) -> list:
        if self.mode == "prose":
            return ["It was not written in the tagged sections asked for."]
        return super().violations()

    def as_text(self) -> str:
        """The script as the writer wrote it, in its tags, for the revision."""
        body = "\n".join(f"<p>{p}</p>" for p in self.paragraphs if p)
        return (f"<angle>{self.angle}</angle>\n"
                f"<lede>{' '.join(self.sections['lede'].raw.split())}</lede>\n"
                f"<nut>{' '.join(self.sections['nut_graf'].raw.split())}</nut>\n"
                f"<points>{'; '.join(self.points)}</points>\n"
                f"<body>\n{body}\n</body>\n"
                f"<close>{' '.join(self.sections['close'].raw.split())}</close>")


def prose_stream(kind: str = "") -> Optional[StructuredStream]:
    """A stream for a writer asked for plain text (search, Go Deeper, a
    continuation): the text exactly as written, unless it turns out to be the
    JSON object after all (§1005), which was read aloud, braces and all.
    None when the config cannot be read."""
    try:
        import dataclasses

        s = L.structure(kind)
        # No limit of its own: a plain script's reader holds its budget.
        free = {n: dataclasses.replace(s.section(n), max_sentences=10**6)
                for n in _STREAMED}
        stream = StructuredStream(dataclasses.replace(
            s, hard_cap_seconds=10.0**6, **free))
    except Exception:  # noqa: BLE001 - a broken config is plain text
        log.warning("could not start the plain reader's check", exc_info=True)
        return None
    stream.mode = "prose"
    return stream


def tagged(cfg_format: str = "") -> bool:
    """Whether structured writers answer in tagged sections (§930,
    `STRUCTURED_FORMAT=tags`) rather than JSON. Never raises."""
    try:
        from config import settings

        return str(cfg_format or getattr(settings, "structured_format", "json")
                   ).strip().lower() == "tags"
    except Exception:  # noqa: BLE001
        return False


def new_stream(plan) -> Optional[StructuredStream]:
    """A stream for a structured plan, or None for every other plan."""
    if not getattr(plan, "structured", False):
        return None
    try:
        structure = L.structure(getattr(plan, "length_kind", "") or "")
        if tagged():
            return TaggedStream(structure)
        return StructuredStream(structure)
    except Exception:  # noqa: BLE001 - a broken config is plain text
        log.warning("could not start the structured reader; plain text",
                    exc_info=True)
        return None
