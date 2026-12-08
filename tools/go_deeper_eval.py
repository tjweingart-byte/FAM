"""Does Go Deeper go deeper? Write episode-and-follow-up pairs and measure (§710).

    python tools/go_deeper_eval.py                       # the default questions, 2 min
    python tools/go_deeper_eval.py --minutes 3 --questions "why the fed held rates" "how mrna vaccines work"
    python tools/go_deeper_eval.py --no-seen             # without putting the parent's articles last
    python tools/go_deeper_eval.py --score parent.txt child.txt   # free: score two scripts you have

A tester heard a Go Deeper as "just rephrasing what it said in the previous
episode" (§693), and §710 changed four things: the `<<NEXT:>>` line names a
narrower thing the episode touched in passing, `<<THREADS:>>` offers more of
them, the follow-up's search puts the parent's own articles last, and
`RetellGuard` drops a sentence that tells the parent again. None of it had
been heard. This is the measurement.

For each question it writes the episode through the production path
(`ScriptGenerator.prepare` and `stream_sentences`, as `write.py` does), then
taps its Go Deeper exactly as the app would - the NEXT line as the request,
the episode's title as `context`, its script as `heard`, its articles as
`heard_sources` - and writes that. Then, in code and for nothing:

* **new words** - the share of the follow-up's content words the parent
  never used. Rephrasing scores low; a new layer scores high.
* **near retell** - the share of the follow-up's spoken sentences that still
  share at least half their content words with one parent sentence (the
  guard drops three quarters and over, so this is what got past it).
* **retell drops** - how many sentences `RetellGuard` dropped while it was
  written. Any is a writer that tried to tell the parent again.
* **new articles** - the share of the follow-up's sources the parent did not
  read. With `--no-seen` this shows what putting them last buys.
* **narrower** - whether the NEXT line names something the parent's request
  and title did not (`circles_back` is False), and how many THREADS it wrote.
* **filled** (§807) - an episode the writer left without a NEXT line has
  one filled in by `go_deeper`'s small call, as production does after the
  store, and is marked `*` in the table; without it the pair is an error.

It costs what two episodes cost per question: a brief, a search and a writer
call each - no grader. Paid runs go through the "Writing run" workflow
(`tools/writing_run.py`, §688). `--score` calls nothing and costs nothing.
Writes a JSON record beside its table (`--out`).
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import logging
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: Evergreen on purpose: a question that turns on today's facts measures the
#: news cycle as much as Go Deeper. One per broad kind of subject.
QUESTIONS = (
    "why the federal reserve sets interest rates",
    "how mrna vaccines work",
    "the history of the panama canal",
    "what caused the 2008 financial crisis",
    "how the james webb telescope finds exoplanets",
    "why pickleball got so popular",
)

#: A spoken sentence sharing this much of its content with one parent
#: sentence is counted as a near retell (the guard itself drops at
#: `RetellGuard.SHARE`).
NEAR = 0.5


def _content(text: str) -> set:
    import script_generator

    return script_generator.RetellGuard.words(text)


def score_pair(parent: str, child: str, parent_urls=(), child_urls=()) -> dict:
    """The code's measures of one follow-up against the episode it follows.
    Pure: no model, no network. Shares are 0-1; None where nothing to measure."""
    import script_generator

    parent_words = _content(parent)
    child_words = _content(child)
    new_words = (round(len(child_words - parent_words) / len(child_words), 3)
                 if child_words else None)
    guard = script_generator.RetellGuard(parent)
    sentences = script_generator.split_sentences(child)
    near = 0
    for sentence in sentences:
        mine = guard.words(sentence)
        if len(mine) >= guard.MIN_WORDS and any(
                len(mine & theirs) / len(mine) >= NEAR for theirs in guard.parent):
            near += 1
    import research

    parent_set = {research._address(u) for u in parent_urls if u}
    child_set = {research._address(u) for u in child_urls if u}
    new_articles = (round(len(child_set - parent_set) / len(child_set), 3)
                    if child_set else None)
    return {
        "new_words": new_words,
        "near_retell": round(near / len(sentences), 3) if sentences else None,
        "sentences": len(sentences),
        "new_articles": new_articles,
        "articles": len(child_set),
    }


#: As much of the parent as the app shows a Go Deeper (`app.HEARD_CHARS`;
#: a test holds the two together - importing the app here would start it).
HEARD_CHARS = 7000


def _urls(notes) -> list:
    """Every article address the episode read, as `app._parent_episode`
    reads them: each outlet's line and its other articles (`also`)."""
    prov = getattr(notes, "provenance", None)
    out = []
    for item in getattr(prov, "items", []):
        out += [u for u in [getattr(item, "url", "")]
                + list(getattr(item, "also", []) or []) if u]
    return out


async def _write(generator, plan, notes) -> str:
    plan = await generator.prepare(plan, notes)
    out = []
    async for sentence in generator.stream_sentences(plan, notes):
        out.append(getattr(sentence, "sentence", sentence))
    return " ".join(str(s) for s in out)


#: How each writer call ended (`_writer_outcome`: ok, over_budget,
#: out_of_room, refused), appended as they end. An episode with no NEXT line
#: or no title is told apart by this: `over_budget` is FAM stopping the
#: writer at its word ceiling before the trailing lines.
OUTCOMES: list = []
#: The trailing marker lines each episode's writer actually wrote, verbatim,
#: so an episode with no NEXT line shows whether the writer left it out or
#: a check removed it.
MARKERS: list = []


def _watch_outcomes() -> None:
    import script_generator

    # Each wrapped once, however often this is called.
    if not getattr(script_generator._writer_outcome, "watched", False):
        real = script_generator._writer_outcome

        def watched(*args, **kwargs):
            outcome = real(*args, **kwargs)
            OUTCOMES.append(outcome)
            return outcome

        watched.watched = True
        script_generator._writer_outcome = watched

    reader = script_generator._ScriptReader
    if getattr(reader.finish, "watched", False):
        return
    real_finish = reader.finish

    def finishing(self, *args, **kwargs):
        out = real_finish(self, *args, **kwargs)
        written = getattr(self, "written", "") or ""
        MARKERS.append([line.strip() for line in written.splitlines()
                        if "<<" in line][-8:])
        return out

    finishing.watched = True
    reader.finish = finishing


async def fill_missing(parent: str, question: str, title: str) -> tuple:
    """`(thread, threads)` from `go_deeper`'s call when the writer wrote no
    NEXT line, checked as the app checks it, or ("", ())."""
    import go_deeper
    from script_generator import settle_ways_down

    answer = await go_deeper.ask(parent, title)
    if not answer:
        return "", ()
    return settle_ways_down(go_deeper.as_lines(answer), parent, question, "")


async def one(generator, question: str, minutes: float, seen: bool) -> dict:
    import script_generator
    from script_generator import ScriptNotes, circles_back, plan_episode

    started = time.perf_counter()
    notes = ScriptNotes()
    OUTCOMES.clear()
    MARKERS.clear()
    parent = await _write(generator, plan_episode(question, minutes), notes)
    parent_ended = list(OUTCOMES)
    parent_markers = [m for batch in MARKERS for m in batch]
    title = notes.title or question
    parent_urls = _urls(notes)
    thread, threads = notes.thread, tuple(notes.threads)
    # No way down from the writer: filled in as production now does after
    # the store (§807), by the same call and the same checks.
    filled = False
    if not thread:
        thread, threads = await fill_missing(parent, question, title)
        filled = bool(thread)
    record = {"question": question, "title": title, "parent": parent,
              "next": thread, "threads": list(threads), "filled": filled,
              "narrower": bool(thread) and not circles_back(thread, question, title),
              "parent_ended": parent_ended, "parent_markers": parent_markers}
    if not thread:
        record["error"] = "the episode wrote no NEXT line, and none was filled"
        return record

    drops = []
    allow = script_generator.RetellGuard.allow

    def counting(self, sentence):
        ok = allow(self, sentence)
        if not ok:
            drops.append(sentence)
        return ok

    script_generator.RetellGuard.allow = counting
    OUTCOMES.clear()
    try:
        child_notes = ScriptNotes()
        plan = dataclasses.replace(
            plan_episode(thread, minutes, context=title),
            heard=parent[:HEARD_CHARS].strip(),
            heard_sources=tuple(parent_urls) if seen else ())
        child = await _write(generator, plan, child_notes)
    finally:
        script_generator.RetellGuard.allow = allow
    record.update({
        "child_title": child_notes.title, "child": child,
        "retell_drops": drops,
        "child_ended": list(OUTCOMES),
        **score_pair(parent, child, parent_urls, _urls(child_notes)),
        "seconds": round(time.perf_counter() - started, 1),
    })
    return record


def table(records: list) -> str:
    def pct(v):
        return "  -  " if v is None else f"{v * 100:4.0f}%"
    lines = [f"{'question':42} {'narrow':>6} {'threads':>7} {'new wds':>7} "
             f"{'near rt':>7} {'drops':>5} {'new art':>7}"]
    for r in records:
        if "error" in r:
            lines.append(f"{r['question'][:42]:42} {r['error']}"
                         + (f" (writer: {', '.join(r['parent_ended'])})"
                            if r.get("parent_ended") else ""))
            continue
        lines.append(
            f"{r['question'][:42]:42} "
            f"{('yes' if r['narrower'] else 'NO') + ('*' if r.get('filled') else ''):>6} "
            f"{len(r['threads']):>7} {pct(r['new_words']):>7} "
            f"{pct(r['near_retell']):>7} {len(r['retell_drops']):>5} "
            f"{pct(r['new_articles']):>7}")
    done = [r for r in records if "error" not in r]
    if done:
        def mean(k):
            vals = [r[k] for r in done if r.get(k) is not None]
            return sum(vals) / len(vals) if vals else None
        lines.append(
            f"{'mean of ' + str(len(done)):42} "
            f"{sum(r['narrower'] for r in done):>4}/{len(done)} "
            f"{sum(len(r['threads']) for r in done) / len(done):>7.1f} "
            f"{pct(mean('new_words')):>7} {pct(mean('near_retell')):>7} "
            f"{sum(len(r['retell_drops']) for r in done):>5} "
            f"{pct(mean('new_articles')):>7}")
    return "\n".join(lines)


def _default_out() -> pathlib.Path:
    run = ROOT / "writing-run"
    base = run if run.is_dir() else pathlib.Path.home() / ".fam"
    return base / "go_deeper_eval.json"


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--questions", nargs="+", default=list(QUESTIONS))
    ap.add_argument("--minutes", type=float, default=2)
    ap.add_argument("--no-seen", action="store_true",
                    help="do not put the parent's articles last (for comparing)")
    ap.add_argument("--score", nargs=2, metavar=("PARENT", "CHILD"),
                    help="score two script files; calls nothing")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    if args.score:
        parent, child = (pathlib.Path(p).read_text(encoding="utf-8") for p in args.score)
        print(json.dumps(score_pair(parent, child), indent=2))
        return 0

    # The writer's own warnings (a guard's drop, a NEXT line dropped) go
    # to the run's log beside the table.
    logging.basicConfig(level=logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    from anthropic_client import build_async_client
    from script_generator import ScriptGenerator

    _watch_outcomes()

    generator = ScriptGenerator()
    generator.client = build_async_client()
    records = []
    for question in args.questions:
        try:
            record = await one(generator, question, args.minutes, not args.no_seen)
        except Exception as exc:  # noqa: BLE001 - one question never ends the run
            record = {"question": question, "error": f"{type(exc).__name__}: {exc}"}
        records.append(record)
        for line in record.get("parent_markers", []):
            print(f"  [{question[:30]}] wrote: {line[:240]}")
        if "error" not in record:
            print(f"\n=== {question}\n--- {record['title']}\n{record['parent']}\n"
                  f"NEXT: {record['next']}\nTHREADS: {' | '.join(record['threads'])}\n"
                  f"--- {record.get('child_title', '')}\n{record['child']}")
            for line in record["retell_drops"]:
                print(f"  RETELL DROPPED: {line}")
            print(f"  writer ended: parent {record['parent_ended']}, "
                  f"follow-up {record['child_ended']}")
    print("\n" + table(records))
    if any(r.get("filled") for r in records):
        print("* the NEXT line was filled in after the writer left it out (§807)")
    out = pathlib.Path(args.out) if args.out else _default_out()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"minutes": args.minutes, "seen": not args.no_seen,
                               "records": records}, indent=2), encoding="utf-8")
    print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
