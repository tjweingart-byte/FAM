"""What searchFAM and Go Deeper send the models, as text (content-driven length).

The content-driven length work changes how browse episodes (myFAM, DailyFAM,
Trending, Start here, push) are planned and written. **Search and Go Deeper
must not change in any way**, so this module renders every prompt and request
those two build - the writer's system block, its user turn, the request
parameters, the brief's prompt and the cache key - for a fixed set of plans,
with the clock pinned. `tests/fixtures/legacy_prompts.json` holds the rendering
from before the change; `tests/test_episode_length.py` renders again and
compares byte for byte.

Regenerate only when a change to search or Go Deeper is *intended*:

    python -m tests.legacy_prompts --write
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest import mock

FIXTURE = Path(__file__).parent / "fixtures" / "legacy_prompts.json"

NOW = "Wednesday 9 December 2026 at 09:00 EST"

EVIDENCE = (
    "[1] Reuters, 8 December 2026 (grade A): The Federal Reserve held its "
    "benchmark rate at 4.25 percent on Tuesday, the third hold in a row.\n"
    "[2] Bloomberg, 8 December 2026 (grade A): Two governors dissented, "
    "favouring a cut.")

HEARD = ("The Fed held rates for a third straight meeting. Two governors "
         "dissented.")


def _plans():
    from script_generator import plan_episode
    import dataclasses

    out = {}
    for minutes in (1, 1.5, 3, 5):
        plan = plan_episode("why did the fed hold rates", minutes, search=True)
        out[f"search_{minutes}"] = dataclasses.replace(plan, evidence=EVIDENCE)
    go = plan_episode("the two governors who dissented", 1.5,
                      context="Why the Fed Held Rates Again", search=True)
    out["go_deeper"] = dataclasses.replace(go, evidence=EVIDENCE, heard=HEARD)
    go3 = plan_episode("the two governors who dissented", 3,
                       context="Why the Fed Held Rates Again", search=True)
    out["go_deeper_3"] = dataclasses.replace(go3, evidence=EVIDENCE)
    return out


def render() -> dict:
    """Every prompt search and Go Deeper build, as text."""
    import episode_intelligence as ei
    import listener_clock
    import pipeline
    import script_generator as sg

    # A model another test found refused is shared module state; the writer
    # it would fall back to is not part of the prompt being compared.
    with mock.patch.object(listener_clock, "now_line", lambda: NOW), \
            mock.patch.object(sg, "UNAVAILABLE_MODELS", set()):
        out = {"system": json.dumps(sg.writer_system(), sort_keys=True)}
        for name, plan in _plans().items():
            request = sg.ScriptGenerator.__new__(sg.ScriptGenerator)
            kwargs = request._request_kwargs(plan, None)
            out[f"{name}.prompt"] = sg.build_prompt(plan)
            out[f"{name}.request"] = json.dumps(
                {k: v for k, v in kwargs.items() if k != "system"},
                sort_keys=True, default=str)
            out[f"{name}.ei"] = ei.build_ei_prompt(
                plan.query, plan.minutes, plan.context, now=NOW,
                heard=plan.heard)
            out[f"{name}.key"] = asyncio.run(pipeline.key_for(plan, None))
            out[f"{name}.plan"] = json.dumps(
                {"minutes": plan.minutes, "target_seconds": plan.target_seconds,
                 "word_budget": plan.word_budget, "sections": plan.sections,
                 "min_words": plan.min_words, "max_words": plan.max_words},
                sort_keys=True)
    return out


if __name__ == "__main__":
    if "--write" not in sys.argv:
        print(__doc__)
        sys.exit(1)
    FIXTURE.parent.mkdir(exist_ok=True)
    FIXTURE.write_text(json.dumps(render(), indent=1, sort_keys=True) + "\n")
    print(f"wrote {FIXTURE}")
