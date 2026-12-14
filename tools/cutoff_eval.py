"""The §903 cut-off guards, judged on real episodes. Not production code;
spends the owner's key, so it runs from the "Writing run" workflow on the
owner's yes (`[no-api-key]`).

    python tools/cutoff_eval.py                  # the built-in cases
    python tools/cutoff_eval.py --only 4         # the first four
    python tools/cutoff_eval.py --cases my.txt   # "kind|minutes|question" lines

Each case is written once, as a listener's tap writes it (`stream_sentences`:
the brief, the search, the writer, every guard, and the continuation when
the episode came out short or without its close). For each it reports what
§903 changed, so the open questions can be read off a real writer:

- the structure record: whether the close was lost, and any section the
  writer named that the reader does not know (`unknown_sections`);
- the score guard: sentences removed, and sentences mended (a score or
  period taken out, the rest spoken);
- the floor, the words said, and whether the episode was continued - with
  the continued sentences marked, to be read for whether they are the rest
  of the same piece or padding;
- whether it would be kept (`notes.incomplete`), and its cost.

Written to `writing-run/cutoff_eval.md`; a summary prints at the end.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: (kind, minutes, question). A kind is a browse tile tapped before it was
#: written ahead (content-driven length) or `search` (the selected length).
#: Sports recaps exercise the score guard; thin subjects the floor.
CASES = (
    ("myfam", 1.5, "How did the Bills and Packers game on Sunday night end"),
    ("search", 1.5, "Bills vs Packers Sunday night recap"),
    ("dailyfam", 1.5, "What's new with the Philadelphia Eagles"),
    ("myfam", 1.5, "What's going on in the NBA this week"),
    ("search", 3, "How did the Lakers do last night"),
    ("trending", 1.5, "The biggest world news story today: what is happening and why it matters"),
    ("myfam", 1.5, "What did the Federal Reserve decide this week and what does it mean"),
    ("search", 3, "What's new with Esperanto"),
    ("search", 5, "What's new with competitive Scrabble this week"),
    ("dailyfam", 1.5, "What's new with the Wichita State Shockers baseball team"),
    ("startup", 1.5, "What happened in curling this weekend"),
    ("search", 2, "Why is the stock market moving today"),
)


def cases_from(path: str) -> list:
    out = []
    for line in Path(path).read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            kind, minutes, question = line.split("|", 2)
            out.append((kind.strip(), float(minutes), question.strip()))
    return out


async def one(kind: str, minutes: float, question: str) -> dict:
    import dataclasses

    import episode_length
    import pipeline_errors
    import prefetch
    import research
    import script_generator as sg
    from anthropic_client import build_async_client

    plan = sg.plan_episode(question, minutes)
    if kind != "search":
        plan = episode_length.apply_mode(plan, kind)
    generator = sg.ScriptGenerator()
    generator.client = build_async_client()

    # The continued sentences, marked: the same method, watched.
    continued: list = []
    original = generator._continue_if_short

    async def watched(p, n, said):
        async for sentence in original(p, n, said):
            continued.append(str(getattr(sentence, "sentence", sentence)))
            yield sentence

    generator._continue_if_short = watched
    notes = sg.ScriptNotes()
    pipeline_errors._PENDING.clear()
    started = time.perf_counter()
    said, refused = [], ""
    try:
        async for sentence in generator.stream_sentences(plan, notes):
            said.append(str(getattr(sentence, "sentence", sentence)))
    except research.NoEvidence as exc:
        refused = str(exc)
    except Exception as exc:  # noqa: BLE001 - one case never ends the run
        refused = f"{type(exc).__name__}: {exc}"
    seconds = time.perf_counter() - started
    stream = getattr(notes, "structured_stream", None)
    record = stream.record() if stream is not None else {}
    words = sg.count_words(" ".join(said))
    floor = sg.floor_words(plan)
    errors = [(r["stage"], r["kind"], r.get("detail", ""))
              for r in list(pipeline_errors._PENDING)]
    pipeline_errors._PENDING.clear()
    try:
        dollars = round(float(prefetch._dollars(notes) or 0.0), 4)
    except Exception:  # noqa: BLE001
        dollars = None
    return {
        "kind": kind, "minutes": minutes, "question": question,
        "refused": refused, "said": said, "continued": continued,
        "words": words, "est_seconds": round(words / 150 * 60),
        "floor": floor, "structured": stream is not None,
        "close_lost": bool(record.get("close_lost")),
        "unknown": list(record.get("unknown_sections") or ()),
        "record": record,
        "score_drops": list(getattr(notes, "score_drops", ()) or ()),
        "why_continued": getattr(notes, "continued", ""),
        "continued_words": getattr(notes, "continued_words", 0),
        "incomplete": getattr(notes, "incomplete", ""),
        "errors": errors, "dollars": dollars, "seconds": round(seconds, 1),
        "title": getattr(notes, "title", "") or "",
    }


def report(rows: list) -> str:
    out = ["# The §903 cut-off guards on real episodes", ""]
    written = [r for r in rows if not r["refused"]]
    lost = [r for r in written if r["close_lost"]]
    unknown = [r for r in written if r["unknown"]]
    cont = [r for r in written if r["continued_words"]]
    notkept = [r for r in written if r["incomplete"]]
    mended = sum(1 for r in written for d in r["score_drops"]
                 if d.startswith("mended, kept"))
    dropped = sum(1 for r in written for d in r["score_drops"]
                  if not d.startswith(("mended, kept", "reworded, kept")))
    short = [r for r in written if r["floor"] and r["words"] < r["floor"]]
    total = sum(r["dollars"] or 0 for r in rows)
    out += [
        "## Summary", "",
        f"- cases: {len(rows)} ({len(rows) - len(written)} refused)",
        f"- close lost (after any continuation): {len(lost)}",
        f"- a section the reader did not know: {len(unknown)}"
        + (f" - {sorted({u for r in unknown for u in r['unknown']})}" if unknown else ""),
        f"- continued at the tap: {len(cont)}"
        + (f" ({', '.join(r['why_continued'] for r in cont)})" if cont else ""),
        f"- still under the floor when done: {len(short)}",
        f"- would not be kept: {len(notkept)}",
        f"- score guard: {mended} sentence(s) mended, {dropped} removed",
        f"- cost: ${total:.4f}", "",
        "| # | kind | min | words | ~s | floor | close lost | continued | kept | $ |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        if r["refused"]:
            out.append(f"| {i} | {r['kind']} | {r['minutes']} | refused | | | | | | {r['dollars']} |")
            continue
        out.append(
            f"| {i} | {r['kind']} | {r['minutes']} | {r['words']} | {r['est_seconds']} "
            f"| {r['floor']} | {'yes' if r['close_lost'] else 'no'} "
            f"| {r['continued_words'] or '-'} | {'no: ' + r['incomplete'] if r['incomplete'] else 'yes'} "
            f"| {r['dollars']} |")
    out.append("")
    for i, r in enumerate(rows, 1):
        out += [f"## {i}. {r['question']}", "",
                f"{r['kind']}, {r['minutes']} min, {r['seconds']}s to write"
                + (f" - title: {r['title']}" if r["title"] else ""), ""]
        if r["refused"]:
            out += [f"**Refused:** {r['refused']}", ""]
            continue
        out += [f"- words {r['words']} (~{r['est_seconds']}s), floor {r['floor']}",
                f"- structure: {r['record']}" if r["structured"] else "- plain script",
                f"- continued: {r['why_continued'] or 'no'} ({r['continued_words']} words)",
                f"- kept: {'no - ' + r['incomplete'] if r['incomplete'] else 'yes'}"]
        for d in r["score_drops"]:
            out.append(f"- score guard: {d}")
        for stage, kind, detail in r["errors"]:
            out.append(f"- /admin: [{stage}] {kind} - {detail}")
        out += ["", "**Script** (continued sentences marked »):", ""]
        tail = set(r["continued"])
        for s in r["said"]:
            out.append(("» " if s in tail else "") + s)
        out.append("")
    return "\n".join(out)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="")
    ap.add_argument("--only", type=int, default=0)
    ap.add_argument("--out", default="writing-run/cutoff_eval.md")
    args = ap.parse_args()

    import live_sources
    import pipeline_errors

    # Held, never flushed: each case reads what it recorded.
    pipeline_errors.FLUSH_SECONDS = 10 ** 9
    for problem in (live_sources.install().get("problems") or ()):
        print(f"  live config: {problem}")
    cases = cases_from(args.cases) if args.cases else list(CASES)
    if args.only:
        cases = cases[:args.only]
    rows = []
    for kind, minutes, question in cases:
        print(f"\n=== {kind} {minutes} min: {question}", flush=True)
        row = await one(kind, minutes, question)
        rows.append(row)
        if row["refused"]:
            print(f"  refused: {row['refused']}")
            continue
        print(f"  {row['words']} words (~{row['est_seconds']}s), floor {row['floor']}, "
              f"close lost {row['close_lost']}, unknown {row['unknown'] or '-'}, "
              f"continued {row['continued_words']}, kept "
              f"{'no: ' + row['incomplete'] if row['incomplete'] else 'yes'}, "
              f"${row['dollars']}")
        for d in row["score_drops"]:
            print(f"  score guard: {d[:200]}")
    text = report(rows)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text)
    print("\n" + text.split("## 1.")[0])
    print(f"written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
