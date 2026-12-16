"""Content-driven length, judged on real episodes (rule:content-driven-length,
Phase 7). Not production code; spends the owner's key, so it runs from the
"Writing run" workflow on the owner's yes (`[no-api-key]`).

    python tools/length_eval.py                       # the built-in topics
    python tools/length_eval.py --topics my.txt       # "kind|thin|question" lines
    python tools/length_eval.py --only 3              # the first three
    python tools/length_eval.py --skip 5              # all but the first five

For each topic the brief and the evidence are prepared **once**, then the
episode is written twice from that same retrieval: legacy (the fixed minute
and a half) and content-driven (the planner, the budget, the checks and the
one repair). A content-driven thin case may widen retrieval; the report says
when it did. Written to `writing-run/length_eval.md`:

- per topic: both scripts side by side, word counts, estimated seconds, the
  selected and held beats, the assessment, the checks that fired, tokens and
  the time the planning added;
- a summary: whether length varies with the material (thin shorter, rich
  longer - lengths clustered at the target mean the target is still steering
  the writer), padding-phrase hits, floor and ceiling respected or marked
  `insufficient_material`, cost and time against legacy;
- the regression check: searchFAM's and Go Deeper's prompts byte for byte
  against `tests/fixtures/legacy_prompts.json`.

Read or listen to the examples; the numbers are not the point on their own.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: (kind, expectation, question). Thin: niche, slow, briefed yesterday. Rich:
#: a big day with several developments. Edit freely; `--topics` overrides.
TOPICS = (
    ("dailyfam", "rich", "What happened in the markets today and why"),
    ("trending", "rich", "The biggest world news story today: what is happening and why it matters"),
    ("myfam", "rich", "What did the Federal Reserve decide this week and what does it mean"),
    ("myfam", "rich", "The NFL's biggest storylines this week"),
    ("dailyfam", "normal", "What's new with the Philadelphia Eagles"),
    ("myfam", "normal", "What's new with Nvidia this week"),
    ("trending", "normal", "What is happening with the Premier League title race"),
    ("startup", "normal", "What is going on with AI regulation this week"),
    ("dailyfam", "normal", "What's new in Formula 1"),
    ("myfam", "thin", "What's new with the Faroe Islands football league"),
    ("dailyfam", "thin", "What's new with competitive Scrabble this week"),
    ("myfam", "thin", "What's new with the Wichita State Shockers baseball team"),
    ("dailyfam", "thin", "What's new with Esperanto"),
    ("push", "normal", "Why is the stock market moving today"),
    ("startup", "thin", "What happened in curling this weekend"),
    # §882: to 28, so the acceptance numbers are read off more than a handful.
    ("myfam", "rich", "What's going on in the NBA this week"),
    ("dailyfam", "normal", "What's new with the Boston Celtics"),
    ("myfam", "normal", "What's new with Tesla this week"),
    ("trending", "rich", "What is happening with the US government budget fight"),
    ("dailyfam", "normal", "What's new with the Dallas Cowboys"),
    ("myfam", "thin", "What's new with the Vermont Green FC"),
    ("startup", "normal", "What is new in space exploration this week"),
    ("push", "rich", "What happened with oil prices today"),
    ("dailyfam", "normal", "What's new in college football this week"),
    ("myfam", "normal", "What's new with Apple this week"),
    ("trending", "normal", "What's happening in the Champions League"),
    ("myfam", "thin", "What's new in competitive chess this week"),
    ("dailyfam", "rich", "What's new with interest rates and mortgages"),
)


def topics_from(path: str) -> list:
    out = []
    for line in Path(path).read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            kind, expect, question = (p.strip() for p in line.split("|", 2))
            out.append((kind, expect, question))
    return out


async def one(gen, kind: str, question: str) -> dict:
    import episode_length as L
    import prefetch
    from config import BROWSE_MINUTES
    from script_generator import ScriptNotes, plan_episode, settle_length

    base = plan_episode(question, BROWSE_MINUTES)
    shared = ScriptNotes()
    shared.ahead = True
    began = time.monotonic()
    prepared = await gen.prepare(base, shared)
    prepare_seconds = time.monotonic() - began

    async def write(plan, notes) -> tuple:
        started = time.monotonic()
        sentences = [s async for s in gen.stream_prepared(plan, notes)]
        sentences = await settle_length(gen, plan, notes, sentences)
        return sentences, time.monotonic() - started

    def notes_like() -> "ScriptNotes":
        notes = ScriptNotes()
        notes.ahead = True
        notes.edition = True
        return notes

    legacy_notes = notes_like()
    legacy, legacy_seconds = await write(prepared, legacy_notes)

    content_notes = notes_like()
    # The arm production writes (§882): structured where the config says,
    # the plain-text content-driven writer otherwise (`STRUCTURED_SCRIPTS=0`).
    content = dataclasses.replace(prepared, length_mode="content_driven",
                                  length_kind=kind,
                                  structured=L.structured_output(kind),
                                  target_seconds=L.valve_seconds(kind))
    planning = time.monotonic()
    content = await gen._with_length(content, content_notes)
    plan_seconds = time.monotonic() - planning
    written, content_seconds = await write(content, content_notes)

    def usage(notes) -> dict:
        u = getattr(notes, "usage", None)
        if u is None:
            return {}
        return {"in": getattr(u, "input_tokens", 0), "out": getattr(u, "output_tokens", 0),
                "calls": getattr(u, "model_calls", 0),
                "dollars": round(float(prefetch._dollars(notes) or 0.0), 4)}

    def checked(notes) -> list:
        # What the score check did to this script (D11, S5): every sentence
        # removed or altered, with its class. Empty before S0.1.
        return [dict(d) for d in getattr(notes, "score_check", ()) or ()]

    lp = content.length_plan
    words_legacy = L.count_words(" ".join(legacy))
    words_content = L.count_words(" ".join(written))
    return {
        "kind": kind, "question": question,
        "legacy": {"script": legacy, "words": words_legacy,
                   "estimated_sec": L.estimated_seconds(words_legacy),
                   "padding": L.padding_hits(" ".join(legacy)),
                   "contract": _contract(legacy),
                   "write_seconds": round(legacy_seconds, 1),
                   "score_check": checked(legacy_notes),
                   "usage": usage(legacy_notes)},
        "content": {"script": written, "words": words_content,
                    "estimated_sec": L.estimated_seconds(words_content),
                    "padding": L.padding_hits(" ".join(written)),
                    "contract": _contract(written),
                    "record": content_notes.length or {},
                    "selected": [b.as_dict() for b in lp.selected_beats] if lp else [],
                    "held": lp.held_record() if lp else [],
                    "plan_seconds": round(plan_seconds, 1),
                    "write_seconds": round(content_seconds, 1),
                    "score_check": checked(content_notes),
                    "usage": usage(content_notes)},
        "prepare_seconds": round(prepare_seconds, 1),
        "live": live_said(prepared),
    }


def _contract(sentences) -> dict:
    """The one contract's codes for a written script (§930), counted as on
    every other surface."""
    import episode_contract

    return episode_contract.codes(episode_contract.check(
        episode_contract.from_sentences(sentences)))


def live_said(plan) -> dict:
    """What the scoreboard or market lookup did (§883): its domain, outcome,
    detail, each provider tried, and how many facts reached the writer - the
    record the logs at warning level never showed."""
    brief = getattr(plan, "brief", None)
    live = getattr(plan, "live", None)
    facts = getattr(live, "facts", None)
    return {"brief_domain": str(getattr(brief, "live_domain", "") or ""),
            "route": str(getattr(brief, "live_route", "") or ""),
            "outcome": str(getattr(live, "outcome", "") or "none"),
            "detail": str(getattr(live, "detail", "") or "")[:200],
            "attempts": [list(a) for a in (getattr(live, "attempts", None) or [])],
            "facts": list(getattr(facts, "facts", []) or [])[:20]}


def regression() -> tuple:
    from tests import legacy_prompts

    saved = json.loads(legacy_prompts.FIXTURE.read_text())
    now = legacy_prompts.render()
    changed = sorted(k for k in saved if now.get(k) != saved[k])
    return not changed and sorted(now) == sorted(saved), changed


def acceptance(rows: list) -> list:
    """The owner's acceptance criteria (§882), from the estimated seconds
    (words at the configured WPM - the voice's real rate is
    `tools/length_report.py`'s to measure): none over 2:15, median 1:15-1:40,
    80% under 1:50, the frame's sentence counts held, a revision on under
    20% and a trim on under 5%."""
    import episode_length as L

    done = [r for r in rows if "content" in r]
    if not done:
        return []
    secs = sorted(r["content"]["estimated_sec"] for r in done)
    cap = L.structure("myfam").hard_cap_seconds
    records = [r["content"]["record"] or {} for r in done]
    shaped = [rec.get("structure") or {} for rec in records]
    s = L.structure("myfam")

    def held(st):
        return all(s.section(n).min_sentences <= (st.get(n) or {}).get("sentences", -1)
                   <= s.section(n).max_sentences for n in ("lede", "nut_graf", "close"))

    def pct(n):
        return f"{100 * n / len(done):.0f}%"

    median = statistics.median(secs)
    under = sum(1 for x in secs if x < 110)
    revised = sum(1 for rec in records if rec.get("revised"))
    trimmed = sum(1 for st in shaped if st.get("trimmed"))
    frame = sum(1 for st in shaped if st and held(st))
    over = sum(1 for x in secs if x > cap)
    clean = sum(1 for r in done if not r["content"].get("contract"))
    rows_ = [
        ("none over 2:15", over == 0, f"{over}"),
        ("median 1:15-1:40", 75 <= median <= 100, f"{median:.0f}s"),
        ("80% under 1:50", under >= 0.8 * len(done), pct(under)),
        ("frame sentence counts held", frame == len(done), pct(frame)),
        ("revised under 20%", revised < 0.2 * len(done), pct(revised)),
        ("trimmed under 5%", trimmed < 0.05 * len(done), pct(trimmed)),
        ("contract clean (§930)", clean == len(done), pct(clean)),
    ]
    out = ["## Acceptance (§882)", "", "| criterion | met | measured |", "|---|---|---|"]
    out += [f"| {name} | {'yes' if ok else '**no**'} | {got} |" for name, ok, got in rows_]
    return out


def report(rows: list, expectations: dict) -> str:
    import episode_length as L

    lim = L.limits_for("myfam")
    out = ["# Content-driven length: evaluation", "",
           f"Floor {lim.floor_sec:g}s / target {lim.target_sec:g}s / ceiling "
           f"{lim.ceiling_sec:g}s at {lim.wpm:g} WPM "
           f"({lim.floor_words} / {lim.target_words} / {lim.ceiling_words} words).", ""]
    ok, changed = regression()
    out += [f"**Search / Go Deeper regression:** {'byte-identical' if ok else 'CHANGED: ' + ', '.join(changed)}", ""]
    content = [r["content"]["estimated_sec"] for r in rows if "content" in r]
    legacy = [r["legacy"]["estimated_sec"] for r in rows if "legacy" in r]
    by = {"thin": [], "normal": [], "rich": []}
    for r in rows:
        if "content" in r:
            by.setdefault(expectations.get(r["question"], "normal"), []).append(
                r["content"]["estimated_sec"])
    out += ["## Summary", "", "| | legacy | content-driven |", "|---|---|---|"]
    if content and legacy:
        out.append(f"| mean seconds | {statistics.mean(legacy):.0f} | {statistics.mean(content):.0f} |")
        out.append(f"| spread (stdev) | {statistics.pstdev(legacy):.0f} | {statistics.pstdev(content):.0f} |")
        out.append(f"| padding hits | {sum(len(r['legacy']['padding']) for r in rows if 'legacy' in r)} | "
                   f"{sum(len(r['content']['padding']) for r in rows if 'content' in r)} |")
    out.append("")
    for name, values in by.items():
        if values:
            out.append(f"- {name}: mean {statistics.mean(values):.0f}s over {len(values)}")
    near = [s for s in content if abs(s - lim.target_sec) <= 8]
    if content and len(near) >= 0.6 * len(content):
        out.append(f"- **Warning:** {len(near)} of {len(content)} land within 8s of "
                   "the target. The target may still be steering the writer.")
    broken = [r["question"] for r in rows if "content" in r
              and r["content"]["words"] > lim.ceiling_words * 1.1]
    short = [r["question"] for r in rows if "content" in r
             and r["content"]["words"] < lim.floor_words * 0.9
             and (r["content"]["record"] or {}).get("status") != L.STATUS_INSUFFICIENT]
    out.append(f"- over the ceiling: {len(broken)}; under the floor without "
               f"`insufficient_material`: {len(short)}")
    out += [""] + score_check(rows)
    out += [""] + acceptance(rows)
    out.append("")
    for r in rows:
        out += [f"## {r['question']}", f"*{r['kind']}, expected "
                f"{expectations.get(r['question'], '?')}*", ""]
        if "error" in r:
            out += [f"Failed: {r['error']}", ""]
            continue
        rec = r["content"]["record"]
        out += [
            f"- legacy: {r['legacy']['words']} words, ~{r['legacy']['estimated_sec']}s; "
            f"content-driven: {r['content']['words']} words, ~{r['content']['estimated_sec']}s",
            f"- status {rec.get('status')}, assessment {rec.get('assessment')}, "
            f"budget {rec.get('budget_words')}, widened {rec.get('widened_retrieval')}, "
            f"checks {rec.get('checks')}, repairs {rec.get('repairs')}",
            f"- structure {rec.get('structure')}; revised {rec.get('revised')}; "
            f"violations {rec.get('violations')}",
            f"- live lookup {r.get('live', {}).get('outcome')} (brief "
            f"{r.get('live', {}).get('brief_domain')!r}, route "
            f"{r.get('live', {}).get('route')!r}): {r.get('live', {}).get('detail')}; "
            f"{len(r.get('live', {}).get('facts') or [])} facts; tried "
            f"{r.get('live', {}).get('attempts')}",
            f"- planning added {r['content']['plan_seconds']}s; usage legacy "
            f"{r['legacy']['usage']} / content {r['content']['usage']}",
            "", "**Score check**", ""]
        for arm in ("legacy", "content"):
            for d in r[arm].get("score_check", []):
                out.append(f"- {arm}, {d.get('outcome')} ({d.get('reason')}, "
                           f"board {d.get('board')}): {d.get('sentence')!r}"
                           + (f" -> {d.get('became')!r}" if d.get("became") else "")
                           + f" - {d.get('why')}")
        if not any(r[arm].get("score_check") for arm in ("legacy", "content")):
            out.append("(nothing removed or altered)")
        out += ["", "**Selected beats**", ""]
        out += [f"{i}. {b['summary']} ({b['size']}, p{b['priority']}) - {b['why_it_matters']}"
                for i, b in enumerate(r["content"]["selected"], 1)] or ["(none)"]
        out += ["", "**Held**", ""]
        out += [f"- {b['summary']}" for b in r["content"]["held"]] or ["(none)"]
        out += ["", "| legacy | content-driven |", "|---|---|",
                "| " + " ".join(r["legacy"]["script"]).replace("|", "/") + " | "
                + " ".join(r["content"]["script"]).replace("|", "/") + " |", ""]
    return "\n".join(out) + "\n"


def score_check(rows: list) -> list:
    """Removals and alterations per episode (D11, S5): the numbers to set
    beside a run on Main, whose job log counts the same from its warnings."""
    out = ["## Score check", "", "| | episodes | removed | altered |", "|---|---|---|---|"]
    for arm in ("legacy", "content"):
        done = [r[arm] for r in rows if arm in r]
        ds = [d for a in done for d in a.get("score_check", [])]
        out.append(f"| {arm} | {len(done)} | "
                   f"{sum(d.get('outcome') == 'removed' for d in ds)} | "
                   f"{sum(d.get('outcome') == 'altered' for d in ds)} |")
    return out


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--topics", default="")
    parser.add_argument("--only", type=int, default=0)
    parser.add_argument("--skip", type=int, default=0,
                        help="leave out the first N topics (run 6-28: --skip 5)")
    parser.add_argument("--out", default="writing-run/length_eval.md")
    args = parser.parse_args()
    topics = topics_from(args.topics) if args.topics else list(TOPICS)
    if args.skip:
        topics = topics[args.skip:]
    if args.only:
        topics = topics[:args.only]
    from script_generator import ScriptGenerator

    # The live providers the server registers at startup (§883, as `write.py`
    # §857): without this every sports episode here had no scoreboard, and
    # the score guard removed every score in §882's runs.
    import live_sources

    for problem in live_sources.install().get("problems") or ():
        print(f"  live config: {problem}")
    gen = ScriptGenerator()
    rows = []
    for kind, expect, question in topics:
        print(f"... {kind} ({expect}): {question}", flush=True)
        try:
            rows.append(await one(gen, kind, question))
        except Exception as exc:  # noqa: BLE001 - one topic is not the eval
            rows.append({"kind": kind, "question": question,
                         "error": f"{type(exc).__name__}: {exc}"})
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    # The rows first: what was paid for is kept even if the report fails.
    (out.with_suffix(".json")).write_text(json.dumps(rows, indent=1, default=str))
    # In a thread: the regression check renders prompts with its own
    # `asyncio.run`, which cannot run inside this loop.
    text = await asyncio.to_thread(report, rows, {q: e for _k, e, q in topics})
    out.write_text(text)
    print(text)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
