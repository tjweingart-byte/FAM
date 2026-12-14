"""Go Deeper's lines, filled in when the writer left them out (§807).

The owner, 12.7: "Right now the recommended go deeper prompt is very similar
to the first prompt, uses the same sources, and mostly just recycles old
information." The prompt on screen was "What's the bigger story behind
<title>?" - not the writer's line at all but the clients' stand-in for an
episode that had none, and a request for the episode just heard. §710's
eval found a third of scripts ending with no `<<NEXT:>>` line (8 of 18, on
calls that ended `ok`), and `settle_ways_down` drops more.

So once an episode is stored without one, **one small call reads the
finished script** and writes the way down and the other threads, in the
writer's own form, held to the writer's own checks
(`script_generator.settle_ways_down`), and stored beside the script
(`ScriptCache.set_ways_down`) only while the row still holds that script.

- After the store, as a task: nothing a listener waits on calls it, and the
  stream's end is not held for it. `/api/next` reads the lines when they
  land, as it always did; until then Go Deeper offers the box alone.
- Never the listener's words: the call is shown the script and the title,
  both the model's own writing (`rule:app-review-safety`).
- The title is not touched: an episode is still named with no extra call
  (`rule:title-from-content`).
- The one-line summary too (§902): a writer that skipped its
  `<<SUMMARY:>>` line - or every closing line - left catalogue and history
  rows drawing the script's cut first sentence. The same call writes it,
  held to the writer's cap (`startup.MAX_CARD_LINE`) and the writer's check
  (`episode_title.line`), stored by `ScriptCache.set_summary` only while the
  row holds that script and no summary. When the way down is missing too it
  is one call, not two.
- Off with `GO_DEEPER_FILL=0`, with no key, and on staging (no key there,
  `rule:zero-spend-staging`). Every call is counted (`metering.count_call`),
  and a fill that failed is a notice on /admin.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

log = logging.getLogger("fam.go_deeper")

#: Tasks in flight, so none is collected before it finishes.
_PENDING: set = set()

#: What every answer is told, whatever it is asked for.
_ABOUT = """\
You read a finished audio episode's script and write the short lines that \
sit beside it in the app."""

#: The way down (§807).
_WAYS = """\
"next": where a listener who wants more goes down from it: the one \
narrower thing the script said only in passing that has a \
story of its own - a person, a mechanism, a precedent, a number, a place, \
an earlier event. Narrower than the episode, never broader, never the same \
subject again, never simply what happens next to the same story. Written \
as a headline in sentence case, six to twelve words, capitals only on \
names - "The vaccine mandate that ended Rolovich at Washington State", \
"How the Fed's dot plot gets drawn". It is shown on a button and becomes \
the next episode's request, so it promises something the script did not \
already tell.

"threads": two or three more such loose ends, each a different thing the \
script named without explaining, in the same headline form."""


def _summary_rule() -> str:
    """The writer's own summary instruction, with the writer's own cap
    (`startup.MAX_CARD_LINE`), so a filled line reads like a written one."""
    from startup import MAX_CARD_LINE

    return (
        '"summary": one short plain sentence saying what the episode is, for '
        "somebody deciding from a list whether to come back to it - the "
        "subject and the angle, no tease, no question, nothing the title "
        f"already says. At most {MAX_CARD_LINE} characters.")


_NAMED_ONLY = """\
Name only what the script itself named, as it named it: never a person, \
place, date, year or figure it did not give."""

#: What a fill may be asked for: the way down, the summary, or both.
WAYS, SUMMARY = "ways", "summary"


def system(need=frozenset({WAYS})) -> str:
    parts = [_ABOUT]
    if WAYS in need:
        parts.append(_WAYS)
    if SUMMARY in need:
        parts.append(_summary_rule())
    parts.append(_NAMED_ONLY)
    return "\n\n".join(parts)


def schema(need=frozenset({WAYS})) -> dict:
    properties, required = {}, []
    if WAYS in need:
        properties.update(next={"type": "string"},
                          threads={"type": "array", "items": {"type": "string"}})
        required += ["next", "threads"]
    if SUMMARY in need:
        properties["summary"] = {"type": "string"}
        required.append("summary")
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


#: The way down alone, as §807 asked for it.
SYSTEM = system()
SCHEMA = schema()


def will_call() -> bool:
    """Whether a missing line would be filled now: switched on, with a key."""
    from config import settings

    if not settings.go_deeper_fill:
        return False
    import credentials

    return bool(credentials.active("ANTHROPIC_API_KEY"))


def _line(text) -> str:
    """One line of the answer, safe inside a marker: no angle brackets (the
    markers stop at one), no separator (`extract_threads` splits on | and ;),
    at most `MAX_LINE` characters (the markers' own limit is wider)."""
    text = " ".join(str(text or "").split())
    for mark in "<>|;":
        text = text.replace(mark, " ")
    return " ".join(text.split())[:MAX_LINE].strip()


#: The longest line kept, as `extract_thread` cuts the writer's.
MAX_LINE = 160


def as_lines(answer: dict) -> str:
    """The model's answer as the writer's trailing lines, so it is cleaned
    and checked by exactly the code that checks the writer's."""
    if not isinstance(answer, dict):
        return ""
    lead = _line(answer.get("next"))
    rest = [_line(t) for t in (answer.get("threads") or []) if isinstance(t, str)]
    rest = [t for t in rest if t][:3]
    out = []
    if lead:
        out.append(f"<<NEXT: {lead}>>")
    if rest:
        out.append("<<THREADS: " + " | ".join(rest) + ">>")
    return "\n".join(out)


#: At most this many fills at once (the 05:00 edition stores dozens of
#: episodes together); one per event loop, as a semaphore belongs to one.
CONCURRENCY = 4
_GATES: dict = {}


def _gate() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    gate = _GATES.get(id(loop))
    if gate is None or getattr(gate, "_fam_loop", None) is not loop:
        gate = asyncio.Semaphore(CONCURRENCY)
        gate._fam_loop = loop
        _GATES.clear()
        _GATES[id(loop)] = gate
    return gate


def _usd(model: str, usage) -> float:
    """What one answer cost, at the prices the day's figure uses; 0 when
    unpriced or unreadable."""
    try:
        import metering

        call = metering.Usage(
            model=model,
            input_tokens=metering._int_attr(usage, "input_tokens"),
            output_tokens=metering._int_attr(usage, "output_tokens"),
            cache_read_tokens=metering._int_attr(usage, "cache_read_input_tokens"),
            cache_write_tokens=metering._int_attr(usage, "cache_creation_input_tokens"))
        if metering._token_lines(call) is None:
            return 0.0
        return float(metering._claude_list_cost(call))
    except Exception:  # noqa: BLE001 - a price is never worth an error
        return 0.0


def prompt(script: str, title: str = "") -> str:
    head = f"The episode is titled: {title}\n\n" if title else ""
    return f"{head}<script>\n{script}\n</script>"


async def ask(script: str, title: str = "", charge=None,
              need=frozenset({WAYS})) -> Optional[dict]:
    """The model's answer for `script` - `{"next", "threads"}`, with
    `"summary"` when `need` holds `SUMMARY` - or None; never raises.
    `charge(usd)` is told what the answer cost, for a caller with its own
    ceiling (prefetch)."""
    from config import settings

    if not will_call() or not (script or "").strip():
        return None
    import credentials
    from anthropic_client import build_async_client

    try:
        client = build_async_client(credentials.active("ANTHROPIC_API_KEY"))
        response = await asyncio.wait_for(
            client.messages.create(
                model=settings.go_deeper_fill_model,
                max_tokens=settings.go_deeper_fill_max_tokens,
                system=system(need),
                output_config={"effort": "low",
                               "format": {"type": "json_schema",
                                          "schema": schema(need)}},
                messages=[{"role": "user", "content": prompt(script, title)}]),
            timeout=float(settings.go_deeper_fill_timeout_seconds))
    except Exception as exc:  # noqa: BLE001 - the chip is never worth an error
        _failed(f"{type(exc).__name__}: {exc}")
        return None
    import metering

    metering.count_call("go deeper fill", settings.go_deeper_fill_model,
                        getattr(response, "usage", None))
    if charge is not None:
        try:
            charge(_usd(settings.go_deeper_fill_model, getattr(response, "usage", None)))
        except Exception:  # noqa: BLE001 - a ceiling's book is never worth the line
            log.exception("go_deeper: could not charge the fill")
    try:
        text = next(b.text for b in response.content if b.type == "text")
        answer = json.loads(text) or {}
    except (StopIteration, AttributeError, ValueError, TypeError) as exc:
        _failed(f"unreadable answer: {exc}")
        return None
    return answer if isinstance(answer, dict) else None


def _failed(detail: str) -> None:
    log.info("go_deeper: could not fill the lines: %s", detail)
    try:
        import pipeline_errors

        pipeline_errors.record("go deeper", "could not fill Go Deeper's lines",
                               detail[:300], "", pipeline_errors.NOTICE)
    except Exception:  # noqa: BLE001 - reporting never fails anything
        pass


def summary_of(answer: dict, title: str = "", query: str = "") -> str:
    """The answer's summary, cleaned and checked as the writer's is: through
    `extract_summary` (its marker's cleaning and the slur filter) and
    `episode_title.line` (nothing that only says the title or the request
    again). "" when it does not pass."""
    if not isinstance(answer, dict):
        return ""
    import episode_title
    from script_generator import extract_summary

    # Only the angle brackets go (the marker stops at one); a summary may
    # keep the semicolon a way down may not.
    text = " ".join(str(answer.get("summary") or "").replace("<", " ")
                    .replace(">", " ").split())[:MAX_LINE]
    if not text:
        return ""
    return episode_title.line(extract_summary(f"<<SUMMARY: {text}>>"), title, query)


async def fill(cache, key: str, sentences: list, query: str = "",
               context: str = "", title: str = "", charge=None,
               need=frozenset({WAYS})) -> tuple:
    """Ask, check and store what `need` names. `(thread, threads)` stored,
    or ("", ()) - a summary is stored beside them and not returned."""
    from script_generator import settle_ways_down

    need = frozenset(need or ())
    if not need:
        return "", ()
    script = " ".join(str(s) for s in (sentences or ()))
    async with _gate():
        answer = await ask(script, title, charge, need=need)
    if not answer:
        return "", ()
    if SUMMARY in need:
        _store_summary(cache, key, sentences, summary_of(answer, title, query), query)
    if WAYS not in need:
        return "", ()
    thread, threads = settle_ways_down(as_lines(answer), script, query, context)
    if not thread:
        log.info("go_deeper: the filled lines did not pass the checks for %r",
                 query)
        return "", ()
    writer = getattr(cache, "set_ways_down", None)
    if writer is None or not writer(key, list(sentences), thread, tuple(threads)):
        return "", ()
    log.info("go_deeper: filled the way down for %r: %r", query, thread)
    return thread, tuple(threads)


def _store_summary(cache, key: str, sentences: list, summary: str, query: str) -> bool:
    if not summary:
        log.info("go_deeper: the filled summary did not pass the checks for %r", query)
        return False
    writer = getattr(cache, "set_summary", None)
    if writer is None or not writer(key, list(sentences), summary):
        return False
    log.info("go_deeper: filled the summary for %r: %r", query, summary)
    return True


def fill_after_store(cache, key: str, sentences: list, thread: str,
                     query: str = "", context: str = "", title: str = "",
                     charge=None, summary=None):
    """Called beside every `cache.put` of a written script: when it was
    stored without a way down, or without a summary, fill what is missing in
    one task. `summary` is what was stored: None for a caller that does not
    say, which is never filled. Returns the task, or None when nothing is
    needed or nothing can be asked. Never raises."""
    try:
        need = set()
        if not thread:
            need.add(WAYS)
        if summary is not None and not str(summary).strip():
            need.add(SUMMARY)
        if not need or not cache or not key or not sentences or not will_call():
            return None
        loop = asyncio.get_running_loop()
    except Exception:  # noqa: BLE001 - no loop, no key: nothing to do
        return None
    task = loop.create_task(fill(cache, key, list(sentences), query, context,
                                 title, charge, need=frozenset(need)))
    _PENDING.add(task)
    task.add_done_callback(_PENDING.discard)
    return task
