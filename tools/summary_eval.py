"""A candidate wording for the card's one line, beside today's (PROBLEMS.md §760).

    python tools/summary_eval.py                 every question, both wordings
    python tools/summary_eval.py --only 1,4      two of them
    python tools/summary_eval.py --list          the questions and both wordings; free

The owner, after §759: an episode's title and description "should be concise
and informative, but also intriguing enough to be clicked on". The title's
instruction already says so ("clear first, curious second"). The summary's
asks for "the subject and the angle, no tease", which reads as a caption.
This tries one other wording **without moving it in**: nothing here changes
what a listener's episode is written from.

How: each question is prepared once (brief, search, live facts), then the
production writer writes it twice from that same material, once under each
wording. The only difference between the two calls is the summary's
instruction - in the user prompt and on its line in the house rules. Titles
and summaries are printed side by side for the owner to read; the scripts
are written to `--dir` and not printed. The length (six to ten words, the
owner's in §747) is the same in both.

Costs the owner's key: per question one brief, one search and two writers at
`BROWSE_MINUTES`. It prints what the writers cost. Run it in the Writing run
workflow (`rule:no-api-key`).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

#: The summary's instruction as the writer is given it today, in the request
#: and in the house rules. The tool refuses to run when either is not found
#: word for word: a comparison against wording nobody ships is no comparison.
CURRENT_REQUEST = (
    "Say in one short plain sentence what the episode is, for somebody deciding from\n"
    "a list whether to come back to it - the subject and the angle, no tease, no\n"
    "question, nothing the title already says:\n")
CURRENT_RULE = "<<SUMMARY: one short plain sentence, at most 52 characters>>"

CANDIDATE_REQUEST = (
    "Then the one line that sits under that title on a card, for somebody deciding\n"
    "from a list whether to press play. Give them the single most surprising\n"
    "concrete thing the episode establishes - a name, a figure, a turn - stated\n"
    "plainly as a fact, so that knowing it makes them want the why, which the\n"
    "episode holds. Never a tease, never a question, never \"this episode\", never\n"
    "what the title already says, and nothing the episode did not say:\n")
CANDIDATE_RULE = ("<<SUMMARY: the most surprising concrete fact in it, plainly, "
                  "at most 52 characters>>")

#: Across the facets a card shelf holds; the first is the kind of request
#: §759's card came from, built as `mixes` builds it.
QUESTIONS = (
    "@typed Trending Stock/Finance",
    "what happened in the NFL this week",
    "why is everyone talking about the fed",
    "how does a heat pump work",
    "what's the story behind the Panama Canal",
    "latest on the Lakers",
    "is creatine actually worth taking",
    "what is going on with AI chip export rules",
)


def question(entry: str, today: date) -> str:
    """The request as the app would send it. `@typed X` is a playlist topic
    somebody typed, dated today."""
    if entry.startswith("@typed "):
        import mixes

        return mixes.prompt_for(mixes.custom_item(entry[len("@typed "):]), today)
    return entry


class candidate_wording:
    """The writer under the candidate wording, inside a `with`. Raises
    `LookupError` when today's wording is not where it is expected."""

    def __enter__(self):
        import script_generator as sg

        self.sg, self.build, self.rules = sg, sg.build_prompt, sg.SYSTEM_PROMPT
        if CURRENT_RULE not in sg.SYSTEM_PROMPT:
            raise LookupError("the house rules no longer hold today's summary line")

        def build(plan):
            text = self.build(plan)
            if CURRENT_REQUEST not in text:
                raise LookupError("the request no longer holds today's summary wording")
            return text.replace(CURRENT_REQUEST, CANDIDATE_REQUEST)

        sg.build_prompt = build
        sg.SYSTEM_PROMPT = sg.SYSTEM_PROMPT.replace(CURRENT_RULE, CANDIDATE_RULE)
        return self

    def __exit__(self, *exc):
        self.sg.build_prompt, self.sg.SYSTEM_PROMPT = self.build, self.rules
        return False


async def _write(generator, plan):
    import metering
    from script_generator import ScriptNotes

    notes, sentences = ScriptNotes(), []
    async for sentence in generator.stream_prepared(plan, notes):
        sentences.append(sentence)
    return notes, sentences, metering.price_of(notes.usage).claude


def _words(text: str) -> int:
    return len((text or "").split())


async def run(only: set, out: Path) -> int:
    import research
    from anthropic_client import build_async_client
    from config import BROWSE_MINUTES
    from script_generator import ScriptGenerator, ScriptNotes, plan_episode

    generator = ScriptGenerator()
    generator.client = build_async_client()
    out.mkdir(parents=True, exist_ok=True)
    today, total, rows = date.today(), 0.0, []
    for n, entry in enumerate(QUESTIONS, 1):
        if only and n not in only:
            continue
        asked = question(entry, today)
        print(f"\n[{n}] {entry}", flush=True)
        try:
            plan = await generator.prepare(plan_episode(asked, BROWSE_MINUTES),
                                           ScriptNotes())
        except research.NoEvidence as refused:
            print(f"    REFUSED: {refused}")
            continue
        row = {"n": n, "entry": entry, "query": asked,
               "brief_title": getattr(plan.brief, "title", "") or ""}
        for arm in ("current", "candidate"):
            try:
                if arm == "candidate":
                    with candidate_wording():
                        notes, sentences, cost = await _write(generator, plan)
                else:
                    notes, sentences, cost = await _write(generator, plan)
            except LookupError:
                raise
            except Exception as exc:  # noqa: BLE001 - one writer failing is a finding
                print(f"    {arm:9}  FAILED - {exc}")
                continue
            total += cost
            row[arm] = {"title": notes.title, "summary": notes.summary,
                        "script": " ".join(sentences), "dollars": round(cost, 4)}
            print(f"    {arm:9}  {notes.title or '(no title)'}")
            print(f"    {'':9}  {notes.summary or '(no summary)'}"
                  f"   [{_words(notes.summary)} words]", flush=True)
        rows.append(row)
    (out / "summary_eval.json").write_text(json.dumps(rows, indent=2))
    print(f"\nwriters cost ${total:.4f} (briefs and searches not included); "
          f"scripts in {out / 'summary_eval.json'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", default="", help="question numbers, e.g. 1,4")
    ap.add_argument("--list", action="store_true", help="print and spend nothing")
    ap.add_argument("--dir", default="writing-run")
    args = ap.parse_args()
    if args.list:
        for n, entry in enumerate(QUESTIONS, 1):
            print(f"[{n}] {entry}")
        print("\ncurrent:\n" + CURRENT_REQUEST + CURRENT_RULE)
        print("\ncandidate:\n" + CANDIDATE_REQUEST + CANDIDATE_RULE)
        return 0
    only = {int(x) for x in args.only.split(",") if x.strip()}
    return asyncio.run(run(only, Path(args.dir)))


if __name__ == "__main__":
    sys.exit(main())
