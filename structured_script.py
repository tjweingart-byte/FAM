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
            self.mode = "prose"
            text, self.pre = self.pre, ""
            return text
        if self.mode != "json":
            return ""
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
            return ch
        if self.mode == "post":
            return self._post(ch)
        if self.mode == "pre":
            return self._pre(ch)
        return self._json(ch)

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
        structure (§921): `}`, `]` or `:`, or a `,` before `"`, `{` or `[`.
        Anything else - a word, a full stop - and it was a quotation mark
        the writer did not escape, kept in its sentence. News quotes people,
        and one unescaped mark used to cost the rest of the episode."""
        self.quote += ch
        rest = self.quote[1:].lstrip()
        if not rest:
            return ""
        if rest[0] == ",":
            after = rest[1:].lstrip()
            if not after:
                return ""
            ends = after[0] in '"{['
        else:
            ends = rest[0] in "}]:"
        held, self.quote = self.quote[1:], ""
        out = [self._string_end() if ends else self._string_text('"')]
        for c in held:
            out.append(self._char(c))
        return "".join(out)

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
            return self._flush(section, final=False)
        self.token += text
        return ""

    def _string_end(self) -> str:
        self.in_string = False
        value, self.token = self.token, ""
        if self.string_is_key:
            if len(self.stack) == 1:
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
        section.spoken.append(sentence)
        self.emitted_words += words
        return sentence + " "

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
        return text + " "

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
        out["trimmed"] = bool(self.trimmed) or any(
            s.dropped for s in self.sections.values())
        out["long_sentences"] = len(self.long_sentences())
        out["repeats"] = len(self.repeats())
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
        limit. Prose has one: it was not built in sections."""
        if self.mode == "prose":
            return ["It was not written as the JSON object asked for."]
        found = []
        names = {"lede": "The lede", "nut_graf": "The nut graf", "close": "The close"}
        for name in _STREAMED:
            limit = self.s.section(name)
            raw = self.sections[name].raw
            count = len(split_sentences(raw))
            words = L.count_words(raw)
            if count < limit.min_sentences or count > limit.max_sentences:
                found.append(f"{names[name]} is {count} sentence"
                             f"{'' if count == 1 else 's'}; it must be "
                             f"{limit.min_sentences} to {limit.max_sentences}.")
            if words > self.s.section_word_limit(name):
                found.append(f"{names[name]} is {words} words; the most is "
                             f"{limit.max_words}.")
        body_words = sum(L.count_words(p) for p in self.paragraphs)
        frame = sum(L.count_words(self.sections[n].raw) for n in ("lede", "nut_graf"))
        room = self.s.body_room(frame)
        if body_words > room:
            found.append(f"The body is {body_words} words; the most it can be "
                         f"beside this lede and nut graf is {room}.")
        low, high = self.s.paragraph_sentences
        for n, paragraph in enumerate(self.paragraphs, 1):
            count = len(split_sentences(paragraph))
            if paragraph and count > high:
                found.append(f"Body paragraph {n} is {count} sentences; the most "
                             f"is {high}.")
        if self.lede_lost:
            found.append("The lede was not spoken: a fact check removed it, "
                         "because it gave a score or figure the live data does "
                         "not confirm. Write a lede that says what happened "
                         "without that score or figure.")
        if self.close_lost:
            found.append("The close was not spoken: it was missing, past its "
                         "limits, or a fact check removed it. Write a close of "
                         "one or two sentences that gives no score or figure "
                         "the material does not state.")
        for sentence in self.repeats()[:4]:
            found.append(f'This sentence retells what was already said; cut it '
                         f'or say something new: "{sentence[:120]}"')
        for sentence in self.long_sentences()[:4]:
            found.append(f'This sentence is {L.count_words(sentence)} words; none '
                         f'may pass {self.s.max_sentence_words}: "{sentence[:120]}"')
        return found

    def as_json(self) -> dict:
        """The script as the writer wrote it, every sentence included, for a
        revision to start from."""
        return {"angle": self.angle,
                "lede": " ".join(self.sections["lede"].raw.split()),
                "nut_graf": " ".join(self.sections["nut_graf"].raw.split()),
                "body_points": list(self.points),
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
            "never by squeezing the same content into denser sentences. Keep "
            "every sentence the fixes do not touch, word for word.")


def new_stream(plan) -> Optional[StructuredStream]:
    """A stream for a structured plan, or None for every other plan."""
    if not getattr(plan, "structured", False):
        return None
    try:
        return StructuredStream(L.structure(getattr(plan, "length_kind", "") or ""))
    except Exception:  # noqa: BLE001 - a broken config is plain text
        log.warning("could not start the structured reader; plain text",
                    exc_info=True)
        return None
