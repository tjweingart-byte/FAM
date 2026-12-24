"""Shakespeare ahead of the tap: no editor, Haiku 5.5 high, Sonnet 5.5 (item 37, §437).

    AGENTS=1 EDITOR_AGENT=1 python tools/editor_eval.py --freeze   # research once
    AGENTS=1 EDITOR_AGENT=1 python tools/editor_eval.py --run      # write and score
    python tools/editor_eval.py --report                           # the table again

    # §521: the taught arms, on the same frozen packets
    AGENTS=1 EDITOR_AGENT=1 python tools/editor_eval.py --run --arms none_matched,haiku_taught

The owner decides Shakespeare's model ahead of the tap on this comparison
(decided item 37): about fifty fixed edition questions - Trending-style news,
DailyFAM subjects across the categories, evergreen - **researched once and
frozen**, then written three ways with the same writer:

* `none` - no editor; the writer reads the packets, as today;
* `haiku` - Shakespeare on `EDITOR_SEARCH_MODEL` (Haiku 5.5) at high effort;
* `sonnet` - Shakespeare on Sonnet 5.5 at high effort (pinned here: since
  §440 `EDITOR_MODEL` is Haiku).

Two more arms (§521), so the teaching is measured against §437's own results:

* `none_matched` - no editor; the writer's request names the house examples
  of the episode's facet (`EXAMPLE_MATCHING`);
* `haiku_taught` - Shakespeare on Haiku 5.5 high with his worked plans
  (`EDITOR_WORKED_PLANS`), the writer matched as in `none_matched`.

And `none_low` (§527): no editor, the writer at low effort as before §522,
to measure what `AHEAD_WRITER_EFFORT` (medium since §654) buys against `none`.

The first three arms run with both switched off, so they stay §437's
comparison whatever the deployment's defaults are now.

Two more (§627), which measured what §626's adoption bought (§629):
`none_unpaired` - no editor, the before-and-after pairs switched off
(`TEACHING_PAIRS`); and `none_before_625` - that, and the examples §626
added hidden. **Since §630 took that adoption back out, both write exactly
as `none` does**; they are kept for the record of that run and mean
something again only while an example named in `ADOPTED_626` or a pair is
committed. Compare any two arms with:

    python tools/editor_eval.py --compare none,none_before_625

prints the paired difference by question on the grader's mean of six and on
each metric, with a 95% bootstrap interval. A question a pair was made from
is left out of that table and counted beside it: the writer has been shown
its answer.

And `none_candidates` (§633), for measuring **before** anything is adopted:
no editor, with every example and pair in `examples/candidates/` put in
front of the writer for that arm only - in file-name order among the
examples, and no more pairs than it would ever be shown, as adopting them
would. Nothing is moved and nothing a listener hears changes:

    python tools/editor_eval.py --freeze --dir ~/.fam/<a new folder>
    python tools/editor_eval.py --run --arms none,none_candidates --dir ...
    python tools/editor_eval.py --compare none_candidates,none --dir ...

And two for the voice (§790), each measured the same way before anything
is switched on: `none_voice_note` - no editor, `VOICE_SHAPE` on, so the
writer is told what the voice can perform (a turn in its own sentence,
short sentences where the piece turns, a question in the middle);
`none_voice` - that, and the one candidate example written to show it
(`examples/candidates/2-miracle-on-ice.txt`), with no other candidate and
no pair:

    python tools/editor_eval.py --run --arms none,none_voice_note,none_voice --dir ...
    python tools/editor_eval.py --compare none_voice_note,none --dir ...
    python tools/editor_eval.py --compare none_voice,none --dir ...

`none_candidates` shows every candidate, that example among them.

And the writers' room (§982), the audio quality plan's two ideas that had
not been tried: editors who give notes on the finished script, and a choice of
three pitches before it. Three arms written together, as a myFAM tile ahead of
the tap - `today`, `today_notes`, `room` (`tools/writers_room.py` says what
each does):

    python tools/editor_eval.py --freeze --room --at-once 4 --dir writing-run/room
    python tools/editor_eval.py --compare today_notes,today --dir writing-run/room

Beside the grade it counts the one contract's breaches (§930), words, and what
the room did: its notes, rewrites, dropped sentences and failed calls. A script
the notes left alone keeps `today`'s grade. When `--dir` is inside the
repository, the frozen packets are kept in `~/.fam/` instead: they hold
provider text, and the Writing run workflow attaches that folder.

**A new folder each time.** A run re-uses the scripts it finds, and a script
written from other instructions under the same arm's name would be compared
as if it were this one. Each result records a mark of the instructions it
was written from, and `--run` says so and leaves it alone when they differ.

Each script is scored on what needs no person (decided item 30):
`episode_quality.measure`'s six code measures; Mclovin's sentence checks
(§435), every check counted, none enforced, so the arms are compared on what
the writer wrote; a blind 1-5 grade by Opus (`QUALITY_GRADER_MODEL`, so Sonnet
never grades itself), which sees the question, the evidence and the script
and never which arm wrote it; each arm's cost and time per episode; and,
for an arm with an editor, whether the writer followed his plan
(`episode_quality.plan_following`: opening, parts, order, landing).

One event loop for the whole run (§388). Frozen packets and results are kept
in `~/.fam/editor_eval/` (`--dir` to change), never in the repository: they
hold provider text. A run re-uses what is already written, so it can be
stopped and resumed. Needs `ANTHROPIC_API_KEY` and a search key.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import os
import pathlib
import pickle
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: The frozen questions: (group, question). Editions are 1.5 minutes
#: (`BROWSE_MINUTES`); the evergreen ones are the bank's kind of question.
QUESTIONS = [
    # Trending-style news
    ("news", "what did the Federal Reserve decide at its latest meeting"),
    ("news", "what is happening with the war in Ukraine this week"),
    ("news", "what is the latest on the US government budget fight"),
    ("news", "what happened in the latest Israel Gaza ceasefire talks"),
    ("news", "what is going on with tariffs between the US and China"),
    ("news", "what is the latest on the UK economy"),
    ("news", "what did the Supreme Court rule on this week"),
    ("news", "what is happening with oil prices"),
    ("news", "what is the latest on artificial intelligence regulation in Europe"),
    ("news", "what is happening with the housing market in the US"),
    ("news", "what is the latest news from the Bank of Japan"),
    ("news", "what happened at the latest climate negotiations"),
    ("news", "what is the latest on the measles outbreaks"),
    ("news", "what is going on in French politics"),
    ("news", "what is the latest on immigration policy at the US border"),
    ("news", "what happened with the latest US jobs report"),
    ("news", "what is the latest on NATO defence spending"),
    ("news", "what is happening with India's economy"),
    # DailyFAM subjects, across the categories
    ("sports", "how are the Philadelphia Eagles doing this season"),
    ("sports", "what is the latest on the Los Angeles Lakers"),
    ("sports", "how is Manchester City doing in the Premier League"),
    ("sports", "what is the latest in Formula 1"),
    ("sports", "what happened in college football this weekend"),
    ("sports", "how are the New York Yankees' offseason moves going"),
    ("sports", "what is the latest in women's tennis"),
    ("money", "how is Nvidia stock doing"),
    ("money", "what is happening with bitcoin"),
    ("money", "what is the latest on Tesla"),
    ("money", "how did the stock market do this week"),
    ("tech", "what did Apple announce recently"),
    ("tech", "what is the latest from OpenAI"),
    ("tech", "what is happening with SpaceX's Starship"),
    ("tech", "what is the latest on quantum computing"),
    ("science", "what has the James Webb Space Telescope found lately"),
    ("science", "what is the latest research on weight loss drugs like Ozempic"),
    ("health", "what is the latest on bird flu"),
    ("culture", "what are the biggest movies in theaters right now"),
    ("culture", "what is the latest on Taylor Swift"),
    ("culture", "what albums came out this week"),
    ("culture", "who won the latest major book prize"),
    # Evergreen
    ("evergreen", "how do noise cancelling headphones work"),
    ("evergreen", "why did the Roman Empire fall"),
    ("evergreen", "how does the Federal Reserve set interest rates"),
    ("evergreen", "what caused the 2008 financial crisis"),
    ("evergreen", "how do vaccines train the immune system"),
    ("evergreen", "why is the Suez Canal so important"),
    ("evergreen", "how does a marathon get its distance"),
    ("evergreen", "what makes the sky blue"),
    ("evergreen", "how did the Apollo 13 crew get home"),
    ("evergreen", "how do passkeys replace passwords"),
]

ARMS = ("none", "haiku", "sonnet", "none_matched", "haiku_taught", "none_low",
        "none_unpaired", "none_before_625", "none_candidates",
        "none_voice_note", "none_voice")
#: The arms written with `VOICE_SHAPE` on (§790): the note alone, and the
#: note with the one candidate example written to show it.
VOICE_ARMS = frozenset({"none_voice_note", "none_voice"})
#: The candidate examples one arm is shown, by file name; every other arm
#: that shows candidates shows them all.
ARM_CANDIDATES = {"none_voice": ("2-miracle-on-ice",)}
#: What `--arms` runs when it is not given: §437's three.
DEFAULT_ARMS = ("none", "haiku", "sonnet")
#: The editor each arm runs, or none.
ARM_EDITOR = {"haiku": "haiku", "sonnet": "sonnet", "haiku_taught": "haiku"}
#: The arms taught as §521 teaches: the writer's examples matched to the
#: story and Shakespeare's worked plans. Every other arm has both off.
TAUGHT_ARMS = frozenset({"none_matched", "haiku_taught"})
#: The arms that write without the before-and-after pairs (§627).
UNPAIRED_ARMS = frozenset({"none_unpaired", "none_before_625"})
#: The examples §626 added, hidden from `none_before_625`.
ADOPTED_626 = ("3-virus-and-bacteria",)
CANDIDATES = pathlib.Path(__file__).resolve().parent.parent / "examples" / "candidates"


def candidate_examples(only: tuple = ()) -> list:
    """`examples/candidates/*.txt` as (query, script, file name without .txt);
    `only` keeps the files so named."""
    found = []
    for path in sorted(CANDIDATES.glob("*.txt")):
        if only and path.stem not in only:
            continue
        head, _, body = path.read_text(encoding="utf-8").partition("\n\n")
        if head.strip() and body.strip():
            found.append((head.strip(), body.strip(), path.stem))
    return found


def candidate_pairs() -> list:
    """`examples/candidates/pairs/*.txt`, as the writer's own reader parses
    them, at most as many as it would ever be shown."""
    import script_generator

    pairs = [script_generator.parse_pair(p.read_text(encoding="utf-8"))
             for p in sorted((CANDIDATES / "pairs").glob("*.txt"))]
    return [p for p in pairs if p][:script_generator.MAX_TEACHING_PAIRS]
#: Each editor's model setting for Shakespeare (always at high effort, ahead).
ARM_SETTING = {"haiku": "editor_search_model", "sonnet": "editor_model"}
#: The model each editor runs, whatever the deployment's defaults are now: the
#: owner chose Haiku for `EDITOR_MODEL` on this comparison (§440), so the
#: Sonnet arm pins its own model to stay the same comparison.
ARM_MODEL = {"haiku": "anthropic:claude-haiku-5-5", "sonnet": "anthropic:claude-sonnet-5-5"}


class _Settings:
    """The arm's settings, put in place for one script and taken back after:
    the switches §521 added, and the editor's pinned model."""

    def __init__(self, arm: str) -> None:
        import config

        changes = {"editor_worked_plans": arm in TAUGHT_ARMS,
                   "example_matching": arm in TAUGHT_ARMS}
        if arm == "none_low":
            # The writer as it was before §522: low effort ahead of the tap,
            # to measure what high effort buys (§527).
            changes.update(ahead_writer_effort="low", edition_writer_effort="")
        if arm in UNPAIRED_ARMS:
            changes["teaching_pairs"] = False
        editor = ARM_EDITOR.get(arm)
        if editor:
            changes[ARM_SETTING[editor]] = ARM_MODEL[editor]
        self.hide_examples = arm == "none_before_625"
        self.candidates = arm == "none_candidates"
        if self.candidates:
            changes["teaching_pairs"] = True
        # §790: what the voice can perform, said to the writer - and, for
        # `none_voice`, the one example written to show it, without the
        # other candidates or any pair.
        changes["voice_shape"] = arm in VOICE_ARMS
        self.only = ARM_CANDIDATES.get(arm, ())
        self.replaced = dataclasses.replace(config.settings, **changes)

    def __enter__(self):
        import config
        import script_generator
        from agents import models as agent_models

        self.modules = [config, script_generator, agent_models]
        self.kept = [m.settings for m in self.modules]
        self.examples = script_generator.STYLE_EXAMPLES
        self.pairs = script_generator.TEACHING_PAIRS
        self.minutes = dict(script_generator.EXAMPLE_MINUTES)
        try:
            for m in self.modules:
                m.settings = self.replaced
            if self.hide_examples:
                script_generator.STYLE_EXAMPLES = [
                    (query, script) for query, script in self.examples
                    if script_generator.EXAMPLE_STEMS.get(query) not in ADOPTED_626]
            if self.candidates or self.only:
                # What adopting them would put in front of the writer, for
                # this script only (§633): the examples in file-name order,
                # and never more pairs than the writer is shown.
                extra = candidate_examples(self.only)
                named = [(script_generator.EXAMPLE_STEMS.get(q, ""), q, s)
                         for q, s in self.examples] + [(stem, q, s) for q, s, stem in extra]
                script_generator.STYLE_EXAMPLES = [(q, s) for _, q, s in sorted(named)]
                for query, _, stem in extra:
                    head = stem.split("-", 1)[0]
                    if head.isdigit():
                        script_generator.EXAMPLE_MINUTES[query] = script_generator.as_minutes(head)
                if self.candidates:
                    script_generator.TEACHING_PAIRS = (
                        self.pairs + candidate_pairs())[:script_generator.MAX_TEACHING_PAIRS]
        except BaseException:
            # Half-swapped state would be written under every later arm's name.
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc) -> None:
        import script_generator

        script_generator.STYLE_EXAMPLES = self.examples
        script_generator.TEACHING_PAIRS = self.pairs
        script_generator.EXAMPLE_MINUTES.clear()
        script_generator.EXAMPLE_MINUTES.update(self.minutes)
        for m, kept in zip(self.modules, self.kept):
            m.settings = kept


def instructions_mark(arm: str) -> str:
    """A short mark of the instructions an arm writes from, kept in each
    result so a script written from other instructions is never taken for
    this arm's (§633)."""
    import hashlib

    import script_generator

    with _Settings(arm):
        return hashlib.sha256(script_generator.system_prompt().encode("utf-8")).hexdigest()[:12]


MINUTES = 1.5


def _dir(arg: str) -> pathlib.Path:
    path = pathlib.Path(arg).expanduser() if arg else pathlib.Path.home() / ".fam" / "editor_eval"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _packets(out: pathlib.Path) -> pathlib.Path:
    """Where the frozen packets go: beside the results, but never inside the
    repository, whose `writing-run/` the workflow attaches to a public run."""
    root = pathlib.Path(__file__).resolve().parent.parent
    if root not in out.resolve().parents:
        return out
    path = pathlib.Path.home() / ".fam" / "editor_eval_packets" / out.name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _slug(i: int) -> str:
    return f"q{i:02d}"


# ------------------------------------------------------------------ freeze
async def freeze(generator, out: pathlib.Path, only: list, at_once: int = 1) -> None:
    """Research every question once, as an edition does (ahead, Haiku's
    brief at the ahead ceilings), and keep the prepared plan."""
    gate = asyncio.Semaphore(max(1, at_once))

    async def one(i: int, group: str, question: str) -> None:
        async with gate:
            await _freeze_one(generator, _packets(out), i, group, question)

    await asyncio.gather(*(one(i, g, q) for i, (g, q) in enumerate(QUESTIONS)
                           if not only or i in only))


async def _freeze_one(generator, out: pathlib.Path, i: int, group: str,
                      question: str) -> None:
    from agents import netenyahu
    from script_generator import ScriptNotes, plan_episode

    path = out / f"{_slug(i)}.plan.pickle"
    if path.exists():
        return
    notes = ScriptNotes()
    notes.ahead = True
    notes.edition = True
    # No agent works on the freeze: the packets are the same for every arm.
    notes.agents = netenyahu.OFF
    started = time.perf_counter()
    try:
        plan = await generator.prepare(plan_episode(question, MINUTES), notes)
    except Exception as exc:  # noqa: BLE001
        print(f"  {_slug(i)} could not be researched: {type(exc).__name__}: {exc}")
        return
    import metering

    sources = (plan.evidence or "").count("\nSOURCE ") + (plan.evidence or "").startswith("SOURCE")
    dollars = metering.price_of(notes.usage).total
    with path.open("wb") as f:
        pickle.dump({"group": group, "question": question, "plan": plan, "dollars": dollars,
                     "seconds": time.perf_counter() - started}, f)
    print(f"  {_slug(i)} frozen: {sources} sources, ${dollars:.4f}, "
          f"{time.perf_counter() - started:.1f}s  - {question}", flush=True)


# ------------------------------------------------------------------ one arm
async def write_arm(generator, frozen: dict, arm: str) -> dict:
    import metering
    from agents import editor, supervisor_checks
    from script_generator import ScriptNotes

    plan = frozen["plan"]
    notes = ScriptNotes()
    notes.ahead = True
    notes.edition = True
    started = time.perf_counter()
    editor_seconds = 0.0
    with _Settings(arm):
        if ARM_EDITOR.get(arm):
            t = time.perf_counter()
            block = await editor.outline(plan, notes, ahead=True,
                                         model_setting=ARM_SETTING[ARM_EDITOR[arm]])
            editor_seconds = time.perf_counter() - t
            if block:
                # His shape, as the editions apply it (§524).
                import script_generator

                plan = script_generator._with_shape(plan, notes)
            plan = dataclasses.replace(plan, editor_outline=block)
            if not block:
                print(f"    ({arm}: no plan - the writer read the packets)")
        sentences = [s async for s in generator.stream_prepared(plan, notes)]
    seconds = time.perf_counter() - started
    import episode_quality

    followed = episode_quality._plan_measure(notes, sentences, plan.query)

    measured = episode_quality.measure(sentences, plan.query, plan.evidence,
                                       getattr(plan, "word_budget", 0))
    # Mclovin's checks, every one counted, none sent back.
    checker = supervisor_checks.Checker(plan, notes)
    checker.enforce = frozenset()
    fails: dict = {}
    for sentence in sentences:
        for c in checker.check(sentence).checks:
            if c.result == "fail":
                fails[c.check] = fails.get(c.check, 0) + 1
    cost = metering.price_of(notes.usage)
    return {"arm": arm, "instructions": instructions_mark(arm),
            "sentences": sentences, "seconds": round(seconds, 2),
            "editor_seconds": round(editor_seconds, 2), "dollars": round(cost.total, 5),
            "planned": bool(ARM_EDITOR.get(arm) and getattr(plan, "editor_outline", "")),
            # Without the sentences he chose: those are provider text.
            "editor": {k: v for k, v in (getattr(notes, "editor", None) or {}).items()
                       if k != "plan"} or None,
            "plan_following": followed,
            "scores": measured.get("scores", {}),
            "ear": (measured.get("ear") or {}).get("score"), "mclovin": fails}


async def grade(client, frozen: dict, result: dict) -> dict:
    import episode_quality

    plan = frozen["plan"]
    graded, model, dollars, failed = await episode_quality.grade_script(
        client, plan.query, int(plan.minutes), "", plan.evidence, result["sentences"])
    return {"grade": graded, "grader": model, "grade_dollars": round(dollars or 0.0, 5),
            "grade_failed": failed}


def _marks_of(result: dict) -> list:
    """Every grade a script was given: the second and later ones are in
    `more_grades` (§982)."""
    return [g for g in [result.get("grade"), *(result.get("more_grades") or [])] if g]


async def grade_times(client, frozen: dict, result: dict, times: int) -> dict:
    """`times` grades of one script, each asked on its own. One grade of a 1-5
    scale is mostly the grader's luck on a close call."""
    got = await asyncio.gather(*(grade(client, frozen, result) for _ in range(max(1, times))))
    got = sorted(got, key=lambda g: not g["grade"])     # a failed one is never the first
    return {**got[0], "more_grades": [g["grade"] for g in got[1:] if g["grade"]],
            "grade_dollars": round(sum(g["grade_dollars"] for g in got), 5)}


async def run(generator, out: pathlib.Path, only: list, arms: list, no_grade: bool) -> None:
    import random

    for i in range(len(QUESTIONS)):
        if only and i not in only:
            continue
        path = _packets(out) / f"{_slug(i)}.plan.pickle"
        if not path.exists():
            continue
        frozen = pickle.loads(path.read_bytes())
        # The order the arms are written and graded in is shuffled per
        # question, so neither the writer's cache nor the grader sees a pattern.
        order = list(arms)
        random.Random(i).shuffle(order)
        for arm in order:
            done = out / f"{_slug(i)}.{arm}.json"
            if done.exists():
                was = json.loads(done.read_text()).get("instructions")
                if was != instructions_mark(arm):
                    print(f"  {_slug(i)} {arm}: kept, but written from other instructions "
                          f"({was or 'unmarked'}) - compare it with nothing; use a new --dir")
                continue
            try:
                result = await write_arm(generator, frozen, arm)
                if not no_grade:
                    result.update(await grade(generator.client, frozen, result))
            except Exception as exc:  # noqa: BLE001
                print(f"  {_slug(i)} {arm} failed: {type(exc).__name__}: {exc}")
                continue
            result.update({"group": frozen["group"], "question": frozen["question"]})
            done.write_text(json.dumps(result, indent=1, default=str))
            print(f"  {_slug(i)} {arm:6} {len(result['sentences']):2} sentences "
                  f"${result['dollars']:.4f} {result['seconds']:.1f}s  {frozen['question']}")


# ------------------------------------------------------------------ the room
def _load(name: str):
    """A sibling tool, by path: `tools/` on the import path would let its
    `trending_bank.py` shadow the app's module."""
    import importlib.util

    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, pathlib.Path(__file__).resolve().parent / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def room_mark(room) -> str:
    """The room's instructions and the writer's, in one short mark."""
    import hashlib

    import script_generator

    text = "\n".join((script_generator.system_prompt(True), room.PITCH, room.PICK,
                      room.EAR, room.FACTS))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


async def _room_one(generator, out: pathlib.Path, i: int, frozen: dict, room,
                    mark: str, grades: int) -> None:
    import episode_contract
    import episode_length
    import episode_quality

    written = await room.write(generator, frozen["plan"])

    async def finish(arm: str) -> None:
        got = written[arm]
        if got.get("error") or not got["sentences"]:
            print(f"  {_slug(i)} {arm} failed: {got.get('error') or 'nothing written'}", flush=True)
            return
        plan, sentences = got.pop("plan"), got["sentences"]
        # The grader reads all the writer read: an injury from the league's own
        # report is not an unsupported claim.
        plan = dataclasses.replace(plan, evidence="\n\n".join(
            x for x in (room.beside(plan), plan.evidence) if x))
        measured = episode_quality.measure(sentences, plan.query, plan.evidence,
                                           getattr(plan, "word_budget", 0))
        words = episode_length.count_words(" ".join(sentences))
        got.update({
            "arm": arm, "instructions": mark, "group": frozen["group"],
            "question": frozen["question"], "editor_seconds": 0.0, "words": words,
            "estimated_sec": episode_length.estimated_seconds(words),
            "contract": episode_contract.codes(episode_contract.check(
                episode_contract.from_sentences(sentences), room.KIND)),
            "scores": measured.get("scores", {}),
            "ear": (measured.get("ear") or {}).get("score")})
        if grades and not got.get("unchanged"):
            got.update(await grade_times(generator.client, {"plan": plan}, got, grades))

    # `today` first: `today_notes` takes its grade when the notes changed nothing.
    await asyncio.gather(*(finish(arm) for arm in room.ARMS))
    same = written["today_notes"]
    if same.get("unchanged") and "arm" in same:
        same.update({k: written["today"][k] for k in ("grade", "more_grades", "grader",
                                                         "grade_failed")
                     if k in written["today"]}, grade_dollars=0.0)
    for arm in room.ARMS:
        got = written[arm]
        if "arm" not in got:
            continue
        (out / f"{_slug(i)}.{arm}.json").write_text(json.dumps(got, indent=1, default=str))
        did = got.get("room") or {}
        blockers = sum(n["level"] == "BLOCKER" for n in did.get("notes") or [])
        print(f"  {_slug(i)} {arm:12} {got['words']:3} words ${got['dollars']:.4f} "
              f"+ ${got.get('grade_dollars', 0):.4f} graded, {got['seconds']:.0f}s"
              + (f", {blockers} must fix, {'revised' if did['revised'] else 'kept'}"
                 if did else "") + f"  {frozen['question']}", flush=True)


async def run_room(generator, out: pathlib.Path, only: list, at_once: int,
                   grades: int = 1) -> None:
    """The three arms for every frozen question, several questions at once:
    they share one set of settings, so nothing is swapped under another."""
    room = _load("writers_room")
    gate = asyncio.Semaphore(max(1, at_once))

    async def one(i: int, frozen: dict, mark: str) -> None:
        async with gate:
            try:
                await _room_one(generator, out, i, frozen, room, mark, grades)
            except Exception as exc:  # noqa: BLE001 - one question is not the trial
                print(f"  {_slug(i)} failed: {type(exc).__name__}: {exc}", flush=True)

    with _Settings("none"):
        mark, jobs = room_mark(room), []
        for i in range(len(QUESTIONS)):
            path = _packets(out) / f"{_slug(i)}.plan.pickle"
            if (only and i not in only) or not path.exists():
                continue
            done = [out / f"{_slug(i)}.{arm}.json" for arm in room.ARMS]
            if all(f.exists() for f in done):
                if any(json.loads(f.read_text()).get("instructions") != mark for f in done):
                    print(f"  {_slug(i)}: kept, but written from other instructions - use a new --dir")
                continue
            jobs.append(one(i, pickle.loads(path.read_bytes()), mark))
        await asyncio.gather(*jobs)


async def run_facts(generator, out: pathlib.Path, only: list, at_once: int,
                    ceiling: float, own: bool = False) -> None:
    """One script a frozen question, read by Mclovin and by the trial's fact
    checker, and their flags judged (§983); or, with `own`, production's own
    read of it and what became of each flag (§986). Kept in `facts/`, beside
    the arms."""
    trial, room = _load("fact_check_trial"), _load("writers_room")
    kept = out / "facts"
    kept.mkdir(parents=True, exist_ok=True)

    def keep(slug: str, got: dict) -> None:
        (kept / f"{slug}.json").write_text(json.dumps(got, indent=1, default=str))
        print(f"  {slug} {len(got['flags'])} flags, "
              f"{'judged' if got.get('judged') else 'not judged'}"
              f"{'  ' + got['error'] if got.get('error') else ''}  {got['question']}", flush=True)

    frozen = []
    for i in range(len(QUESTIONS)):
        path = _packets(out) / f"{_slug(i)}.plan.pickle"
        if (not only or i in only) and path.exists() and not (kept / f"{_slug(i)}.json").exists():
            frozen.append((_slug(i), pickle.loads(path.read_bytes())))
    with _Settings("none"):
        await trial.run(generator, frozen, room, at_once, ceiling, keep,
                        trial.one_read if own else None)
    results = [json.loads(p.read_text()) for p in sorted(kept.glob("q*.json"))]
    print(json.dumps((trial.read_table if own else trial.table)(results), indent=1))


def _room_counts(results: list) -> dict:
    """What the room did, and what the contract counts, over one arm."""
    entry: dict = {}
    if any("contract" in r for r in results):
        entry["words"] = _mean([r.get("words") for r in results])
        entry["contract_clean"] = sum(not r.get("contract") for r in results)
        entry["grade_dollars"] = _mean([r.get("grade_dollars") for r in results])
    did = [r["room"] for r in results if r.get("room")]
    if did:
        notes = [n for d in did for n in d.get("notes") or []]
        calls = [c for d in did for c in d.get("calls") or []]
        entry.update({
            "room:revised": sum(bool(d.get("revised")) for d in did),
            "room:left_alone": sum(not d.get("revised") and not d.get("dropped") for d in did),
            "room:sentences_dropped": sum(int(d.get("dropped") or 0) for d in did),
            "room:must_fix_ear": sum(n["level"] == "BLOCKER" and n["editor"] == "ear" for n in notes),
            "room:must_fix_facts": sum(n["level"] == "BLOCKER" and n["editor"] == "facts"
                                       for n in notes),
            "room:failed_calls": sum(not c.get("ok") for c in calls),
            "room:unread_lines": sum(int(c.get("unread") or 0) for c in calls)})
    return entry


# ------------------------------------------------------------------ the table
def _mean(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(statistics.mean(xs), 3) if xs else None


def report(out: pathlib.Path) -> dict:
    import episode_quality

    rows = {arm: [] for arm in ARMS}
    for path in sorted(out.glob("q*.*.json")):
        data = json.loads(path.read_text())
        rows.setdefault(data["arm"], []).append(data)
    table = {}
    for arm, results in rows.items():
        if not results:
            continue
        entry = {"episodes": len(results),
                 "planned": sum(1 for r in results if r.get("planned")),
                 "dollars_per_episode": _mean([r["dollars"] for r in results]),
                 "seconds_per_episode": _mean([r["seconds"] for r in results]),
                 "editor_seconds": _mean([r["editor_seconds"] for r in results])}
        for metric in episode_quality.METRICS:
            entry[f"code:{metric}"] = _mean([(r.get("scores") or {}).get(metric)
                                             for r in results])
        entry["code:ear"] = _mean([r.get("ear") for r in results])
        graded = [g for r in results for g in _marks_of(r)]
        for metric in episode_quality.METRICS:
            entry[f"opus:{metric}"] = _mean([((g.get(metric) or {}).get("score")
                                              if isinstance(g.get(metric), dict)
                                              else g.get(metric)) for g in graded])
        entry["opus_graded"] = len(graded)
        # Claims the grader found no support for in the evidence, per episode.
        entry["opus_unsupported_claims"] = _mean([len(g.get("unsupported_claims") or [])
                                                  for g in graded])
        checks: dict = {}
        for r in results:
            for check, n in (r.get("mclovin") or {}).items():
                checks[check] = checks.get(check, 0) + n
        followed = [r.get("plan_following") for r in results if r.get("plan_following")]
        if followed:
            for part in episode_quality.PLAN_PARTS + ("score",):
                entry[f"plan:{part}"] = _mean([f.get(part) for f in followed])
        entry["mclovin_fails_per_episode"] = {c: round(n / len(results), 2)
                                              for c, n in sorted(checks.items())}
        entry.update(_room_counts(results))
        table[arm] = entry
    return table


def print_table(table: dict) -> None:
    keys = []
    for entry in table.values():
        keys += [k for k in entry if k not in keys]
    arms = list(table)
    print(f"{'':32}" + "".join(f"{a:>14}" for a in arms))
    for key in keys:
        cells = []
        for arm in arms:
            value = table[arm].get(key)
            if isinstance(value, dict):
                value = ", ".join(f"{k} {v}" for k, v in value.items()) or "-"
                cells.append(f"  {value}")
            else:
                cells.append(f"{'-' if value is None else value:>14}")
        print(f"{key:32}" + "".join(cells))


# ------------------------------------------------------------------ two arms
def seen_questions() -> set:
    """The frozen questions a before-and-after pair was made from, committed
    or still a candidate: an arm that shows the pair shows the answer, so a
    comparison leaves those questions out."""
    import script_generator

    asked = {" ".join(p["query"].lower().split())
             for p in script_generator.TEACHING_PAIRS + candidate_pairs()}
    return {i for i, (_, q) in enumerate(QUESTIONS) if " ".join(q.lower().split()) in asked}


def _graded(result: dict) -> dict:
    """The grader's marks on one script: each metric, their mean, and the
    count of claims it found no support for. {} when it was not graded. Given
    more than one grade (§982), the mean of those that hold all six."""
    each = [m for m in (_graded_once(g) for g in _marks_of(result)) if m]
    if not each:
        return {}
    marks = {k: statistics.mean(m[k] for m in each) for k in each[0]}
    marks["code: ear"] = result.get("ear")
    return marks


def _graded_once(grade: dict) -> dict:
    import episode_quality

    marks = {}
    for metric in episode_quality.METRICS:
        v = grade.get(metric)
        v = v.get("score") if isinstance(v, dict) else v
        if isinstance(v, (int, float)):
            marks[metric] = float(v)
    # All six or none (§633): the grader drops a mark whose quote is not in
    # the script, and a mean of the five left is not the same measure.
    if len(marks) != len(episode_quality.METRICS):
        return {}
    marks["mean of six"] = sum(marks.values()) / len(marks)
    marks["unsupported claims"] = float(len(grade.get("unsupported_claims") or []))
    return marks


def compare(out: pathlib.Path, a: str, b: str, leave_out: set = frozenset(),
            draws: int = 5000) -> dict:
    """`a` minus `b`, paired by question: the mean difference on each
    measure, a 95% bootstrap interval over questions, and how many
    questions were better, worse and level. Questions in `leave_out`, or
    with either script short of all six marks, are not in it; a measure
    taken on fewer questions than the rest says how many."""
    import random

    import episode_quality

    pairs = []
    for i in range(len(QUESTIONS)):
        if i in leave_out:
            continue
        files = [out / f"{_slug(i)}.{arm}.json" for arm in (a, b)]
        if not all(f.exists() for f in files):
            continue
        marks = [_graded(json.loads(f.read_text())) for f in files]
        if all(marks):
            pairs.append(marks)
    table: dict = {"questions": len(pairs)}
    if not pairs:
        return table
    rng = random.Random(621)
    # Fewer claims the grader could not support is the better script.
    lower_is_better = {"unsupported claims"}
    for measure in (*episode_quality.METRICS, "mean of six", "unsupported claims", "code: ear"):
        diffs = [x[measure] - y[measure] for x, y in pairs
                 if isinstance(x.get(measure), (int, float))
                 and isinstance(y.get(measure), (int, float))]
        if not diffs:
            continue
        means = sorted(statistics.mean(rng.choices(diffs, k=len(diffs))) for _ in range(draws))
        table[measure] = {"difference": round(statistics.mean(diffs), 3),
                          "low": round(means[int(0.025 * draws)], 3),
                          "high": round(means[int(0.975 * draws) - 1], 3),
                          "better": sum((d < 0) if measure in lower_is_better else (d > 0)
                                        for d in diffs),
                          "worse": sum((d > 0) if measure in lower_is_better else (d < 0)
                                       for d in diffs),
                          "level": sum(d == 0 for d in diffs)}
        if len(diffs) != len(pairs):
            table[measure]["questions"] = len(diffs)
    return table


def print_comparison(table: dict, a: str, b: str) -> None:
    print(f"{a} minus {b}, paired by question ({table.get('questions', 0)} questions)")
    for measure, row in table.items():
        if isinstance(row, dict):
            fewer = f"  (on {row['questions']} questions)" if "questions" in row else ""
            print(f"  {measure:20} {row['difference']:+.3f}  [{row['low']:+.3f}, {row['high']:+.3f}]"
                  f"  better {row['better']}, worse {row['worse']}, level {row['level']}{fewer}")


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--arms", default=",".join(DEFAULT_ARMS))
    ap.add_argument("--only", default="", help="question numbers, e.g. 0,1,2")
    ap.add_argument("--no-grade", action="store_true")
    ap.add_argument("--room", action="store_true",
                    help="write and grade the writers' room's three arms (§982)")
    ap.add_argument("--facts", action="store_true",
                    help="Mclovin and the trial's fact checker on the same scripts (§983)")
    ap.add_argument("--read", action="store_true",
                    help="production's own read of the finished script, judged (§986): needs "
                         "AGENTS=1 SUPERVISOR=1 SUPERVISOR_FACT_CHECK=1")
    ap.add_argument("--ceiling", type=float, default=1.0,
                    help="dollars, for --facts and --read: no new script is judged past it")
    ap.add_argument("--grades", type=int, default=1,
                    help="grades of each script, for --room; their mean is used")
    ap.add_argument("--print", action="store_true", dest="show",
                    help="every result as one line of JSON, for a run read from its log")
    ap.add_argument("--at-once", type=int, default=1,
                    help="questions at once, for --freeze and --room")
    ap.add_argument("--compare", default="", help="two arms, e.g. none,none_before_625")
    ap.add_argument("--dir", default="")
    args = ap.parse_args()
    out = _dir(args.dir)
    only = [int(x) for x in args.only.split(",") if x.strip()]
    if args.read:
        why = _load("fact_check_trial").ready()
        if why:
            print(f"nothing was spent: {why}")
            return 2
    if args.freeze or args.run or args.room or args.facts or args.read:
        from anthropic_client import build_async_client
        from script_generator import ScriptGenerator

        if args.room or args.facts or args.read:
            # The live providers the server registers at startup (§883).
            import live_sources

            for problem in live_sources.install().get("problems") or ():
                print(f"  live config: {problem}")
        generator = ScriptGenerator()
        generator.client = build_async_client()
        if args.freeze:
            await freeze(generator, out, only, args.at_once)
        if args.run:
            await run(generator, out, only, [a for a in args.arms.split(",") if a in ARMS],
                      args.no_grade)
        if args.room:
            await run_room(generator, out, only, args.at_once,
                           0 if args.no_grade else args.grades)
        if args.facts or args.read:
            await run_facts(generator, out, only, args.at_once, args.ceiling, args.read)
    if args.show:
        for path in sorted([*out.glob("q*.*.json"), *out.glob("facts/q*.json")]):
            print(f"RESULT {path.name} " + json.dumps(json.loads(path.read_text())), flush=True)
    table = report(out)
    (out / "table.json").write_text(json.dumps(table, indent=1))
    print_table(table)
    if args.compare:
        a, _, b = args.compare.partition(",")
        seen = seen_questions()
        print()
        print_comparison(compare(out, a, b, leave_out=seen), a, b)
        if seen:
            print(f"\nand on the {len(seen)} question(s) a pair was made from, apart:")
            everything = set(range(len(QUESTIONS)))
            print_comparison(compare(out, a, b, leave_out=everything - seen), a, b)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
