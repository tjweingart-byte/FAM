"""Respellings worth a listen (PROBLEMS.md §707).

`/admin` lists every respelling on file - 1,800 of them - and the owner's
ear is the only thing that can rule on one. This module decides **which to
listen to first**, and keeps what the ear said. It never changes how a name
is said: nothing here calls the lexicon's `set`, `learn` or `remove`, or the
bank's `learn_pronunciation` or `forget_pronunciation` (a test reads this
file for those words). A flag is a row beside the respelling; fixing it is
the admin's Edit or Remove, as before.

Three readers flag, each under its own name (`BY`):

* **code** - free, and run on every look. An everyday dictionary word a
  model respelled (most of §677's findings); a respelling that hands the
  voice the same letters; a hyphen or an "oow" that reaches the voice, both
  heard wrong (§679); a respelling without a stress; Wikipedia disagreeing.
* **heard** - the production voice says the name respelled and as spelled,
  and the phoneme recogniser hears both (`voice_check.py`). Flagged when the
  respelling was heard differently from what was meant, or when the plain
  spelling was heard as close. Bare words only: in a sentence the recogniser
  hears the sentence, so the *listening* is in a sentence
  (`hear_in_sentence`) and the *scoring* is not.
* **agent** - Hermione (role `pronunciation`, `docs/agent_rules/hermione.md`,
  signed in §708), one call per batch of names through
  `agents/models.py`. It reads what code and the recogniser found, the
  sentence the name was met in and every verdict the owner has given, and
  says which to listen to and why, from a closed list of reasons. Its answer
  has no field for a respelling and one that suggests one is sent back.

**The owner's verdict is the ruling** (`verdict`): "right" retires every
flag on that respelling for good; "wrong" keeps it in the queue until the
respelling changes. Verdicts are also what Hermione learns from, and what
the recogniser's thresholds are measured against (`calibration`).

A flag, a read and a verdict all belong to one (name, respelling): when the
respelling changes, they stop counting and the name is read afresh.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Iterable, Literal, Optional

import pronunciation

log = logging.getLogger("pronounce_flags")

CODE, HEARD, AGENT_BY = "code", "heard", "agent"
BY = (CODE, HEARD, AGENT_BY)

RIGHT, WRONG = "right", "wrong"
VERDICTS = (RIGHT, WRONG)

#: Why a respelling is worth a listen: the one vocabulary code, the heard
#: check and Hermione share, each with the sentence /admin shows.
REASONS = {
    # code
    "dictionary_same": "An everyday dictionary word, and the respelling says the "
                       "same as the dictionary: the voice probably reads the plain "
                       "spelling right, and better.",
    "dictionary_differs": "The pronouncing dictionary says this word differently "
                          "from the respelling.",
    "does_nothing": "The voice is handed the same letters with or without this "
                    "respelling.",
    "pause": "A hyphen reaches the voice, and it reads a hyphen as a long pause.",
    "oo_w": "A \"w\" after \"oo\" before a vowel reaches the voice; that join was "
            "heard wrong twice (Duet, Fuad).",
    "no_stress": "The respelling marks no stressed syllable, so the joining rules "
                 "cannot tell which vowel is short.",
    "wikipedia_differs": "Wikipedia says this name differently.",
    # heard
    "heard_differs": "The recogniser heard the voice say something else.",
    "plain_as_close": "The recogniser heard the plain spelling as close to what "
                      "was meant as the respelling.",
    # Hermione
    "ordinary_word": "An ordinary English word or a famous name English already "
                     "spells as it is said.",
    "wrong_sound": "The letters the voice is handed would be read as a different "
                   "sound from the one meant.",
    "wrong_stress": "The stress looks to be on the wrong syllable.",
    "wrong_person": "The sentence is about somebody or somewhere else that this "
                    "spelling is said differently for.",
    "bad_join": "The voiced form has a join like one the owner heard go wrong.",
    "letters": "Capitals or letters' names the voice would be better left to "
               "spell out.",
    # not flags
    "fine": "Nothing found.",
    "unsure": "Unsure.",
}
#: The reasons each reader may give.
CODE_REASONS = ("dictionary_same", "dictionary_differs", "does_nothing", "pause",
                "oo_w", "no_stress", "wikipedia_differs")
HEARD_REASONS = ("heard_differs", "plain_as_close")
AGENT_REASONS = ("ordinary_word", "wrong_sound", "wrong_stress", "wrong_person",
                 "bad_join", "letters")
NOT_FLAGS = ("fine", "unsure")

#: Sources whose respelling a model wrote; the dictionary checks are theirs
#: alone - the seed and an admin respelled a dictionary word on purpose (Iran).
MODEL_SOURCES = ("brief", "writer")
#: Least trusted first: the order names are heard and read in.
_TRUST = {"brief": 0, "writer": 1, "wikipedia": 2, "seed": 3, "admin": 4}

_OO_W = re.compile(r"oow[aeiouy]", re.I)


# --------------------------------------------------------------------------
# What code can say for free
# --------------------------------------------------------------------------

def handed(name: str, say: str, source: str) -> str:
    """The letters the voice is handed in place of `name`, or "" when the
    lexicon does not use this respelling at all: a name on the plain list
    that no admin respelled, a row stored the wrong way round, or capitals
    whose respelling is only their letters' names, which `spoken_text`
    spells out itself (`pronunciation.Lexicon.reload`, `_said`). Judge and
    hear this, never `voiced(say)`: for ASML that is "Ayessemel", which is
    never spoken."""
    if pronunciation.looks_respelled(name):
        return ""
    if name in pronunciation.PLAIN and source != "admin":
        return ""
    said = pronunciation._said(name, say, name.isupper() and " " not in name)
    return "" if said == name else said


def _words(name: str, say: str) -> list[tuple[str, str]]:
    """(word, its respelling) pairs when the two have as many words."""
    a, b = name.split(), say.split()
    return list(zip(a, b)) if len(a) == len(b) else []


def _dictionary(name: str, say: str) -> str:
    """"dictionary_same", "dictionary_differs" or "" - only when the
    dictionary has every word of the name."""
    import hard_words
    import voice_check

    pairs = _words(name, say)
    if not pairs or not hard_words.available():
        return ""
    scores = []
    for word, word_say in pairs:
        expected = hard_words.expected(word)
        if not expected:
            return ""
        scores.append(voice_check.similarity(word_say, expected))
    if any(s is None for s in scores):
        return ""
    return "dictionary_same" if min(scores) >= voice_check.MATCH else "dictionary_differs"


def code_reasons(name: str, say: str, source: str, wikipedia: str = "") -> list[str]:
    """Every reason code has to listen to this respelling, worst first.
    An admin's own respelling is never flagged by code: they heard it."""
    if source == "admin":
        return []
    voiced = handed(name, say, source)
    if not voiced:
        return []       # not used: nothing of it reaches the voice
    out = []
    if voiced.replace(" ", "").lower() == name.replace(" ", "").lower():
        out.append("does_nothing")
    if source in MODEL_SOURCES:
        found = _dictionary(name, say)
        if found:
            out.append(found)
    if "-" in voiced and "-" not in name:
        out.append("pause")
    if _OO_W.search(voiced):
        out.append("oo_w")
    if any("-" in w and w == w.lower() for w in say.split()):
        out.append("no_stress")
    if wikipedia == "differs" and source != "wikipedia":
        out.append("wikipedia_differs")
    return out


def run_code(bank) -> dict:
    """Read every respelling with `code_reasons` and keep what it found.
    Cheap enough to run on a button: no model, no voice, no network."""
    try:
        checks = {c["name"]: c.get("status") or "" for c in bank.pronunciation_checks()}
    except Exception:  # noqa: BLE001 - advice
        checks = {}
    # Only what changed is written: a second look at 1,800 rows is then a
    # read, not 1,800 writes.
    kept = {f["name"]: (f["say"], f["reason"], f["why"])
            for f in bank.pronunciation_flags() if f["by"] == CODE}
    flagged = total = 0
    for row in bank.pronunciations():
        total += 1
        reasons = code_reasons(row["name"], row["say"], row["source"],
                               checks.get(row["name"], ""))
        flagged += bool(reasons)
        now = (row["say"], reasons[0] if reasons else "fine", ",".join(reasons[1:]))
        if kept.get(row["name"]) != now:
            bank.keep_flag(row["name"], CODE, now[0], bool(reasons),
                           reason=now[1], why=now[2])
    STATE["code"] = {"at": time.time(), "read": total, "flagged": flagged}
    return dict(STATE["code"])


# --------------------------------------------------------------------------
# The list as /admin draws it
# --------------------------------------------------------------------------

def _current(bank) -> dict:
    return {r["name"]: r for r in bank.pronunciations()}


def _ruling(row: dict, verdicts: dict) -> str:
    """The owner's verdict on this row, "" when there is none - or when the
    letters the voice is handed are no longer the ones they heard (the
    joining rules or the plain list changed under the same respelling)."""
    v = verdicts.get((row["name"], row["say"]))
    if not v:
        return ""
    return v["verdict"] if v["voiced"] == _spoken(row) else ""


def _spoken(row: dict) -> str:
    """What the voice is handed for a row: its respelling as joined, or the
    name itself when the respelling is not used."""
    return handed(row["name"], row["say"], row["source"]) or row["name"]


def attach(bank, rows: list) -> dict:
    """Put `flags`, `flagged` and `verdict` on each of /admin's rows, and
    return the counts. Never raises: a flag is advice, never the list."""
    try:
        flags = bank.pronunciation_flags()
        verdicts = {(v["name"], v["say"]): v for v in bank.pronunciation_verdicts()}
    except Exception:  # noqa: BLE001
        log.exception("pronounce_flags: the flags could not be read")
        return {"flagged": 0, "wrong": 0, "right": 0}
    by_name: dict = {}
    for f in flags:
        by_name.setdefault(f["name"], []).append(f)
    counts = {"flagged": 0, "wrong": 0, "right": 0}
    for row in rows:
        ruling = _ruling(row, verdicts)
        found = []
        for f in by_name.get(row["name"], ()):
            if f["say"] != row["say"] or not f["flag"]:
                continue
            reasons = [f["reason"]] + [r for r in f["why"].split(",")
                                       if f["by"] == CODE and r in REASONS]
            for reason in reasons:
                found.append({"by": f["by"], "reason": reason,
                              "text": REASONS.get(reason, reason),
                              "why": f["why"] if f["by"] != CODE else ""})
        row["flags"] = found
        row["verdict"] = ruling
        # Said to the page so a dead respelling is not mistaken for a live one.
        row["used"] = bool(handed(row["name"], row["say"], row["source"]))
        # The ear rules: "right" retires every flag on this respelling;
        # "wrong" keeps it in the queue until the respelling changes.
        row["flagged"] = row["verdict"] == WRONG or (bool(found) and row["verdict"] != RIGHT)
        counts["flagged"] += row["flagged"]
        if row["verdict"] in counts:
            counts[row["verdict"]] += 1
    return counts


def verdict(bank, name: str, said: str) -> dict:
    """Keep what an admin heard of `name`'s respelling as it stands now.
    "" takes a verdict back. Raises `ValueError` for a name not on file."""
    row = _current(bank).get(name)
    if row is None:
        raise ValueError(f"{name} has no respelling on file.")
    if not said:
        bank.forget_verdict(name, row["say"])
        return {"name": name, "say": row["say"], "verdict": ""}
    if said not in VERDICTS:
        raise ValueError(f"A verdict is one of: {', '.join(VERDICTS)}.")
    heard = next((c for c in bank.voice_checks() if c["word"] == name), None) or {}
    # Only a hearing of this respelling says anything about it.
    fresh = heard.get("expected") == row["say"]
    bank.keep_verdict(name, row["say"], _spoken(row), said,
                      heard_say=heard.get("heard_say", "") if fresh else "",
                      machine=heard.get("verdict", "") if fresh else "")
    return {"name": name, "say": row["say"], "verdict": said}


def calibration(bank) -> dict:
    """How often the recogniser and the owner's ear agreed, over every
    verdict given on a respelling the recogniser had heard. The thresholds
    in `voice_check` are a first guess until this says otherwise."""
    out = {"both_right": 0, "both_wrong": 0, "ear_right_machine_wrong": 0,
           "ear_wrong_machine_right": 0}
    for v in bank.pronunciation_verdicts():
        if not v["machine"]:
            continue
        machine_right = v["machine"] == "matches"
        if v["verdict"] == RIGHT:
            out["both_right" if machine_right else "ear_right_machine_wrong"] += 1
        else:
            out["ear_wrong_machine_right" if machine_right else "both_wrong"] += 1
    out["judged"] = sum(out.values())
    out["agreed"] = out["both_right"] + out["both_wrong"]
    return out


# --------------------------------------------------------------------------
# Heard: respelled and plain, by the production voice
# --------------------------------------------------------------------------

#: Runs in progress and the last of each. One voice: one run at a time.
STATE: dict = {
    "code": {"at": 0.0, "read": 0, "flagged": 0},
    "heard": {"running": False, "done": 0, "total": 0, "flagged": 0,
              "finished": 0.0, "error": ""},
    "agent": {"running": False, "done": 0, "total": 0, "flagged": 0,
              "finished": 0.0, "error": "", "cost_usd": 0.0},
}
_TASKS: set = set()
#: Names one heard run says twice each - a few seconds of GPU a name.
HEAR_PER_RUN = 150


def _unread(bank, by: str) -> list[dict]:
    """Rows `by` has not read at their present respelling, that the owner
    has not ruled on and that the lexicon uses, least trusted source first."""
    read = {(f["name"], f["say"]) for f in bank.pronunciation_flags() if f["by"] == by}
    verdicts = {(v["name"], v["say"]): v for v in bank.pronunciation_verdicts()}
    rows = [r for r in bank.pronunciations()
            if (r["name"], r["say"]) not in read and not _ruling(r, verdicts)
            # A respelling the lexicon does not use has nothing to hear or read.
            and handed(r["name"], r["say"], r["source"])]
    return sorted(rows, key=lambda r: (_TRUST.get(r["source"], 0), r["name"].lower()))


def heard_reason(respelled: Optional[float], plain: Optional[float],
                 verdict_word: str) -> str:
    """What two hearings of one name say, "" when they say nothing."""
    import voice_check

    if plain is not None and respelled is not None \
            and plain >= voice_check.UNSURE and plain >= respelled:
        return "plain_as_close"
    if verdict_word in (voice_check.DIFFERS, voice_check.UNSURE_):
        return "heard_differs"
    return ""


async def hear_pair(bank, row: dict) -> dict:
    """Say one name respelled (kept as its voice check) and as spelled, hear
    both, and keep what the pair says. Raises what the voice raises."""
    import voice_check
    import wiki_pronounce
    from spoken_text import speakable

    name, say = row["name"], row["say"]
    plain_text = speakable(name).strip()
    respelled = await voice_check.check(name)
    if respelled.get("sent") == plain_text or respelled.get("expected") != say:
        # The lexicon did not hand the voice this respelling (it changed, or
        # is not used): there is no pair to compare, and saying so is all.
        bank.keep_flag(name, HEARD, say, False, reason="fine",
                       why="not compared: the voice was not handed this respelling")
        return {"name": name, "reason": "", "why": "not compared"}
    reply = await voice_check.say_and_hear(plain_text)
    plain_say = wiki_pronounce.ipa_to_respelling((reply.get("heard") or "").replace(" ", ""))
    plain = voice_check.similarity(say, plain_say) if plain_say else None
    reason = heard_reason(respelled.get("score"), plain, respelled.get("verdict", ""))
    why = (f"respelled heard {respelled.get('heard_say') or 'nothing'}"
           + (f" ({round(respelled['score'] * 100)}% alike)" if respelled.get("score") is not None else "")
           + f"; as spelled heard {plain_say or 'nothing'}"
           + (f" ({round(plain * 100)}% alike)" if plain is not None else ""))
    bank.keep_flag(name, HEARD, say, bool(reason), reason=reason or "fine", why=why)
    return {"name": name, "reason": reason, "why": why}


def hear_in_background(bank) -> int:
    """Hear the unheard, least trusted first, as a task on the running
    loop. 0 when a run is going (this one or `voice_check`'s) or nothing is
    left. Stops at the voice's first failure: a worker that is down fails
    every name."""
    import voice_check

    state = STATE["heard"]
    wanted = _unread(bank, HEARD)[:HEAR_PER_RUN]
    if state["running"] or voice_check.STATE["running"] or not wanted:
        return 0
    state.update(running=True, done=0, total=len(wanted), flagged=0, error="")

    async def run() -> None:
        # One name the voice chokes on must not hold the queue for good, and
        # a voice that is down must not mark every name as tried: a failure
        # is written off only once a later name has been heard.
        failed: list = []
        try:
            for row in wanted:
                try:
                    result = await hear_pair(bank, row)
                except Exception as exc:  # noqa: BLE001 - the voice's own words
                    state["error"] = f"{type(exc).__name__}: {exc}"[:300]
                    failed.append(row)
                    if len(failed) >= 2:
                        return
                    continue
                for bad in failed:
                    bank.keep_flag(bad["name"], HEARD, bad["say"], False, reason="unsure",
                                   why="could not be heard: " + state["error"][:200])
                failed, state["error"] = [], ""
                state["done"] += 1
                state["flagged"] += bool(result["reason"])
        finally:
            state.update(running=False, finished=time.time())

    task = asyncio.get_running_loop().create_task(run())
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return len(wanted)


async def hear_in_sentence(name: str, cache=None) -> dict:
    """One name in a sentence, as an episode would say it: the sentence it
    was last met in when there is one, else the carrier. The audio to judge
    by; nothing is scored and nothing is kept."""
    import base64

    import pronounce_review
    import voice_check
    from spoken_text import speakable

    found = await asyncio.to_thread(pronounce_review._contexts, cache, [name])
    sentence = (found.get(name) or ("", ""))[0] or pronounce_review.CARRIER.format(name)
    sent = speakable(pronunciation.respell(sentence)).strip()
    reply = await voice_check.say_and_hear(sent)
    return {"name": name, "sentence": sentence, "sent": sent,
            "audio": "data:audio/wav;base64," + base64.b64encode(
                voice_check.wav(reply["pcm"], reply.get("rate") or 24000)).decode("ascii")}


# --------------------------------------------------------------------------
# Hermione
# --------------------------------------------------------------------------

AGENT = "pronunciation"
AGENT_NAME = "Hermione"
RULE_BOOK = "hermione.md"
TASK = "read respellings"
#: Names a call, and calls a run: 400 names for a few cents on Haiku.
BATCH = 20
CALLS_PER_RUN = 20
#: The owner's verdicts it is shown, newest first.
TEACHING_VERDICTS = 80

#: The task's fixed instructions, after the preamble and its rule books.
INSTRUCTIONS = """FAM's voice reads English spelling and nothing else. A hard name is
respelled before it is spoken, and the respelling's syllables are joined into
one word: the "voiced form" is the exact letters the voice is handed. Each
name in the <evidence> tags has its respelling, its voiced form, who wrote
the respelling, and where there is one: the pronouncing dictionary's
reading, Wikipedia's, and what a phoneme recogniser heard the voice say. A
sentence the name was met in may be in the <script> tags. The <teaching>
tags hold what FAM's owner heard, by ear, of other respellings.

For every name given, say whether a person should listen to it:
- flag: true when you have a reason from the list to think a listener would
  hear the name wrong, or would hear it better as plainly spelled.
- reason, when flag is true: ordinary_word, wrong_sound, wrong_stress,
  wrong_person, bad_join or letters (rule book "always" 3).
- reason, when flag is false: fine, or unsure when you cannot tell.
- why: one plain sentence a person can check by listening. Quote the voiced
  form if it helps. Never write a respelling of your own (rule book
  "never" 2).

Judge the voiced form, read as an English reader would read it aloud - never
the respelling as it was meant. Answer for every name given, each once,
spelled exactly as given, and no others.
"""

try:
    from pydantic import BaseModel, ConfigDict, Field

    class Finding(BaseModel):
        model_config = ConfigDict(extra="forbid")
        name: str = Field(..., max_length=60)
        flag: bool
        reason: Literal["ordinary_word", "wrong_sound", "wrong_stress",
                        "wrong_person", "bad_join", "letters", "fine", "unsure"]
        why: str = Field(..., max_length=300)

    class Review(BaseModel):
        """Hermione's answer for one batch of names."""
        model_config = ConfigDict(extra="forbid")
        findings: list[Finding]
except ImportError:  # pragma: no cover - pydantic is a dependency
    Finding = Review = None  # type: ignore

#: A respelling inside a sentence: syllables on hyphens, each lower case or
#: all capitals, at least one in capitals ("jem-ih-NEE"). Not "T-shirt",
#: "X-ray" or "al-Assad".
_RESPELLING = re.compile(r"\b(?:[a-z]+|[A-Z]{2,})(?:-(?:[a-z]+|[A-Z]{2,}))+\b")


def agent_status() -> dict:
    """Whether Hermione may read now, and why not, in /admin's words."""
    from agents import names, roster

    if AGENT not in names.AGENTS:
        return {"name": AGENT_NAME, "may_run": False,
                "why_not": f"waiting for the owner's signature on {RULE_BOOK}"}
    try:
        status = roster.status(AGENT)
        return {"name": AGENT_NAME, "may_run": bool(status["may_run"]),
                "why_not": status["why_not"]}
    except Exception as exc:  # noqa: BLE001
        return {"name": AGENT_NAME, "may_run": False, "why_not": str(exc)[:200]}


def _line(text: str, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def material(rows: list[dict], teaching: Iterable[dict] = ()) -> tuple:
    """What Hermione reads: the names with what FAM's code and the recogniser
    found (`evidence`), the sentences they were met in (`script` - the
    writer's words, never a listener's: a query is never among them) and the
    owner's verdicts (`teaching`). `rows` carry `name`, `say`, `source` and
    optionally `dictionary`, `wikipedia`, `heard`, `context`."""
    lines, sentences = [], []
    for r in rows:
        parts = [f"name: {r['name']}", f"respelling: {r['say']}",
                 f"voiced form: {_spoken(r)}",
                 f"written by: {r['source']}"]
        for key, label in (("dictionary", "dictionary says"),
                           ("wikipedia", "Wikipedia says"),
                           ("heard", "recogniser heard")):
            if r.get(key):
                parts.append(f"{label}: {_line(r[key], 120)}")
        lines.append(" | ".join(parts))
        if r.get("context"):
            sentences.append(f"{r['name']}: {_line(r['context'], 240)}")
    out = [("evidence", "\n".join(lines))]
    if sentences:
        out.append(("script", "\n".join(sentences)))
    taught = [f"{v['name']} = {v['say']}, voiced \"{v['voiced']}\": the owner heard it "
              f"{v['verdict']}"
              + (f" (the recogniser heard {v['heard_say']})" if v.get("heard_say") else "")
              for v in list(teaching)[:TEACHING_VERDICTS]]
    if taught:
        out.append(("teaching", "\n".join(taught)))
    return tuple(out)


def request(rows: list[dict], teaching: Iterable[dict] = ()):
    """Hermione's one call for a batch, through `agents/models.py`."""
    import config
    from agents import models

    return models.AgentRequest(
        agent=AGENT, task=TASK, switch_setting="pronunciation_agent",
        model_setting="pronunciation_model", rule_book=RULE_BOOK, schema=Review,
        instructions=INSTRUCTIONS, material=material(rows, teaching),
        timeout=float(config.settings.pronunciation_timeout_seconds),
        max_tokens=int(config.settings.pronunciation_max_tokens), effort="low",
        surface="background")


def refused(rows: list[dict], review) -> str:
    """Why code sends its answer back, "" when it stands."""
    given = {r["name"]: r for r in rows}
    seen = [f.name for f in review.findings]
    if sorted(seen) != sorted(given):
        return "its answer does not cover exactly the names given, each once"
    for f in review.findings:
        if f.flag != (f.reason not in NOT_FLAGS):
            return f"{f.name}: a flag needs a reason from the list, and no flag needs fine or unsure"
        row = given[f.name]
        # Quoting what it was handed - the row's own respelling, word by
        # word, or the dictionary's, Wikipedia's or the recogniser's - is
        # not writing one.
        ours = {w.lower() for key in ("say", "dictionary", "wikipedia", "heard")
                for w in str(row.get(key) or "").split()}
        for m in _RESPELLING.finditer(f.why):
            word = m.group(0)
            if word.lower() in ours or word == word.lower():
                continue  # handed to it, or an ordinary hyphenated word
            return f"{f.name}: its sentence writes a respelling ({word}); it flags, a person fixes"
    return ""


def _evidence_rows(bank, rows: list[dict], cache=None) -> list[dict]:
    """`rows` with what code and the recogniser already know of each."""
    import hard_words
    import pronounce_review

    try:
        wiki = {c["name"]: c for c in bank.pronunciation_checks()}
        heard = {c["word"]: c for c in bank.voice_checks()}
    except Exception:  # noqa: BLE001 - advice
        wiki, heard = {}, {}
    contexts = pronounce_review._contexts(cache, [r["name"] for r in rows])
    out = []
    for r in rows:
        said = [hard_words.expected(w) for w in r["name"].split()] \
            if hard_words.available() else []
        h = heard.get(r["name"]) or {}
        out.append({**r,
                    "dictionary": " ".join(said) if said and all(said) else "",
                    "wikipedia": (wiki.get(r["name"]) or {}).get("say") or "",
                    "heard": h.get("heard_say", "") if h.get("expected") == r["say"] else "",
                    "context": (contexts.get(r["name"]) or ("", ""))[0]})
    return out


async def read_batch(bank, rows: list[dict], teaching: list, ask=None) -> tuple:
    """One batch: its call, and one retry when code sends its answer back.
    Returns `(flagged, dollars, why_not)`. An answer sent back twice flags
    nothing: the batch is kept as "unsure" and the run goes on. `why_not`
    is for an agent that cannot answer at all, which stops the run. Never
    raises but cancellation."""
    dollars = 0.0
    try:
        if ask is None:
            from agents import models

            ask = models.ask
        built = request(rows, teaching)
        why = ""
        for _attempt in range(2):
            result = await ask(built)
            dollars += float(result.cost_usd or 0.0)
            if not result.ok:
                return 0, dollars, f"{AGENT_NAME} did not answer ({result.status}: {result.reason})"
            why = refused(rows, result.value)
            if not why:
                break
        else:
            # Written off as unsure, so one awkward name cannot hold the
            # same twenty at the head of the queue on every run.
            for r in rows:
                bank.keep_flag(r["name"], AGENT_BY, r["say"], False, reason="unsure",
                               why=_line(f"not read: answer sent back twice ({why})", 300))
            return 0, dollars, ""
        says = {r["name"]: r["say"] for r in rows}
        flagged = 0
        for f in result.value.findings:
            bank.keep_flag(f.name, AGENT_BY, says[f.name], f.flag, reason=f.reason,
                           why=_line(f.why, 300))
            flagged += f.flag
        return flagged, dollars, ""
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - a flag is advice
        log.warning("pronounce_flags: %s's read could not run: %s", AGENT_NAME, exc)
        return 0, dollars, f"{AGENT_NAME}'s read could not run"


def _start_read(bank) -> list[dict]:
    """The names a run will read, marking the run as going; [] when a run
    is going or nothing is left (and then nothing is marked)."""
    state = STATE["agent"]
    wanted = _unread(bank, AGENT_BY)[:BATCH * CALLS_PER_RUN]
    if state["running"] or not wanted:
        return []
    state.update(running=True, done=0, total=len(wanted), flagged=0, error="",
                 cost_usd=0.0)
    return wanted


async def _read(bank, wanted: list[dict], cache=None, ask=None) -> None:
    """One run over `wanted`, batch by batch, into `STATE["agent"]`. Stops
    at the first batch it cannot answer and says why. Never raises but
    cancellation."""
    state = STATE["agent"]
    try:
        teaching = bank.pronunciation_verdicts()
        for i in range(0, len(wanted), BATCH):
            batch = await asyncio.to_thread(
                _evidence_rows, bank, wanted[i:i + BATCH], cache)
            flagged, dollars, why = await read_batch(bank, batch, teaching, ask)
            state["cost_usd"] += dollars
            if why:
                state["error"] = why[:300]
                return
            state["done"] += len(batch)
            state["flagged"] += flagged
    except Exception as exc:  # noqa: BLE001
        state["error"] = f"{type(exc).__name__}: {exc}"[:300]
    finally:
        state.update(running=False, finished=time.time())


def read_in_background(bank, cache=None, ask=None) -> int:
    """Have Hermione read the names it has not, least trusted first: at most
    `CALLS_PER_RUN` calls of `BATCH` names. Returns how many were queued; 0
    when a run is going or nothing is left. Stops at the first batch it
    cannot answer and says why."""
    wanted = _start_read(bank)
    if not wanted:
        return 0
    task = asyncio.get_running_loop().create_task(_read(bank, wanted, cache, ask))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return len(wanted)


# --------------------------------------------------------------- her night
#: Hermione's nightly read (§860, Netenyahu's `pronunciation:read`, `SCHEDULE`):
#: the same run as Ask Hermione, over the names she has not read at their
#: present respelling - so a night with no new respelling calls nothing.
NIGHTLY = ("pronunciation", "read")
#: The script cache her sentences are read from, set by `register`.
SCRIPT_CACHE: list = [None]


async def nightly(task: str = "", bank=None, ask=None) -> dict:
    """One nightly read, awaited. Returns what it did. Raises when she could
    not answer, so the task is recorded as failed and Keith sees it; a run
    already going (the button's) or nothing new is not a failure."""
    status = agent_status()
    if not status["may_run"]:
        log.info("Hermione's nightly read not run: %s", status["why_not"])
        return {"read": 0, "why": status["why_not"]}
    if bank is None:
        import voice_bank

        bank = voice_bank.bank()
    wanted = _start_read(bank)
    if not wanted:
        return {"read": 0, "why": "a run is going" if STATE["agent"]["running"]
                else "nothing new to read"}
    await _read(bank, wanted, SCRIPT_CACHE[0], ask)
    state = STATE["agent"]
    if state["error"]:
        raise RuntimeError(f"Hermione stopped after {state['done']} of "
                           f"{state['total']} names: {state['error']}")
    log.info("Hermione read %s names overnight, flagged %s, $%.4f",
             state["done"], state["flagged"], state["cost_usd"])
    return {"read": state["done"], "flagged": state["flagged"],
            "cost_usd": state["cost_usd"]}


def register(script_cache) -> None:
    """At startup, with `AGENTS=1`: the cache, and her nightly task."""
    from agents import netenyahu

    SCRIPT_CACHE[0] = script_cache
    netenyahu.HANDLERS[NIGHTLY] = nightly


def state(bank) -> dict:
    """Everything /admin's bar says about the three readers."""
    try:
        marks = calibration(bank)
    except Exception:  # noqa: BLE001
        marks = {}
    return {"code": dict(STATE["code"]), "heard": dict(STATE["heard"]),
            "agent": {**STATE["agent"], **agent_status()}, "calibration": marks}
