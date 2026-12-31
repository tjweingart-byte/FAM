# FAM: Claude cost per episode

Implementation plan for Claude Code

**Version:** 1.5, 2026-12-31
**Owner:** Brady
**Status:** Phase 0 is done as far as this repository and the public health page allow; section 11 lists what still needs Brady's screenshots. Ahead of the phases, at Brady's request the same day, the savings and guards in 11.8 were built (§1037); they reach production with the next deploy.
**Written against:** `tjweingart-byte/FAM`, branch `Main`, commit `6859631` (merge of PR #611, 2026-12-31). Line numbers below are from that commit and will drift; function names are the stable reference.

---

## 0. How to use this file

You are Claude Code working in the FAM repository. This plan was written from a read-only clone of the repository and from one screenshot of `/admin`. It had **no production data, no API key and no access to the Render dashboard**. Every statement about the code was read from the code at the commit above. Every statement about what production is *doing* (which switches are on, what each source spends) is inferred from repo notes and must be confirmed in Phase 0.

Rules for working from this plan:

1. **Start with Phase 0 and stop when it is done.** Phase 0 is read-only. Report what you found and wait for Brady.
2. **Stop at the end of every phase** and show Brady what that phase's "Show Brady" line asks for. Do not roll two phases together.
3. **The quality rule outranks every saving in this file.** Brady's words: "Don't trim anything that isn't fully researched and you don't have full confidence that it won't change the episode quality." Section 5 turns that into a gate. Nothing in Class B (section 5.2) ships on the strength of this document, your own reading of the code, or an offline score alone.
4. **Read the repo's own rules first.** `CLAUDE.md` and the `docs/claude/*.md` text behind any rule ID you touch. In particular: paid runs go through `.github/workflows/writing.yml` on Brady's yes, each asked for with a cost estimate (`rule:no-api-key`); staging spends nothing; cost is "watched, never capped" (decided item 21) and this plan does not change that; agent rule books are signed by the owner and this plan changes none of them.
5. **Every change sits behind a setting that restores today's behaviour without a deploy of code**, as the repo already does (`EI_OUTLINE=0`, `EDITOR_AGENT=0`, `LENGTH_MODE=legacy` and so on). Add no change that cannot be turned back from the Render dashboard.
6. **Log the work the repo's way:** a new `PROBLEMS.md` section per phase, rule changes under `docs/claude/` with an ID, tests beside the code, and `docs/FAM_AGENTS.md`'s Cost table and `METERING.md` corrected where this plan shows they are stale.
7. **Keep this file current.** Append Phase 0 findings to section 11, mark section 9's decisions as they are made, and add a change-log line for every edit.
8. **If something here is wrong once you see the code or the data, say so and propose the change.** Do not quietly do something different.

---

## 1. What Brady asked for

Two open urgent alerts on every admin page (screenshot, 2026-12-31):

| Alert | Measured | Plan | Ratio | Open since |
|---|---|---|---|---|
| Claude per episode | 2.31¢ ($10.88 over 470 episodes, 7.8 days) | 1¢ (`IT_COST_PLAN_CLAUDE_CENTS`) | 2.3x | Dec 10, reopened 3x |
| The agents per episode | 0.77¢ ($3.62 over the same 470) | 0.45¢ (`IT_COST_PLAN_AGENTS_CENTS`) | 1.7x | Dec 22, reopened 6x |

Brady wants two things:

1. **The right limits.** What an episode really costs, stated accurately, and limits that mean something when they fire.
2. **Real savings with no noticeable change in episode quality**, starting with work that is done twice: once by an agent and once by Claude.

**Done means:**

- A per-episode cost figure Brady can trust, broken down by step, reconciled once against the Anthropic invoice.
- Limits set from measurement. An alert firing means something changed, and the alert says what.
- Every saving either changes nothing the writer reads (Class A) or has passed the quality gate with Brady's ear as the last word (Class B).
- A guard in CI so a future change cannot add a Claude call to the episode path without a row in the cost table.

---

## 2. What the two alerts measure (verified in code)

`cost_watch.py` (`report`, `by_day`, `findings`):

- **Claude per episode** = every Claude dollar counted in the day's spend table (`provider_usage.spend`), minus the nightly jobs, divided by **episodes written to the shared cache** over the last 7 whole UTC days.
- **The agents per episode** = every `agent_calls` row on the `search` and `ahead` surfaces, divided by the same count.
- Urgent at 1.5x the plan (`IT_COST_WELL_ABOVE`). Nothing is read under 50 episodes (`MIN_EPISODES`).

Three properties of that fraction matter for everything below:

1. **The top holds spend that writes no episode.** Prefetched briefs that expire in an hour, the story composer, Trending's work, push, topic titles, the photo check, community outreach, admin questions. `PROBLEMS.md` §654 and §900 both say this.
2. **The bottom counts episodes written, not episodes heard.** An edition or prefetch episode nobody ever plays lowers the figure. Private searches and attachments cost money and are not counted at all.
3. **At today's volume the fixed work dominates.** 470 episodes in 7.8 days is about 60 a day. §900 (2026-12-14) found that at ~75 a day "the fixed work alone is over 1¢ an episode, so the plan was not met before 12-09 either".

So the 1¢ figure has never been met, and a single all-in cents-per-episode number cannot tell "an episode got more expensive" from "fewer episodes were written today". That is why the alert has reopened nine times between the two.

---

## 3. Findings so far

> **Phase 0 corrected this section.** Read section 11 beside it: the cost table is rebuilt in 11.2, and what turned out wrong is in 11.6.

Each is marked **Verified** (read in the code or the repo's own measurements), or **To confirm** (depends on production switches or data this plan did not have).

### F1. The 1¢ plan is below what one episode costs by itself, before any fixed work. Verified from the repo's own measurements.

Built from figures already recorded in `PROBLEMS.md` and `docs/FAM_AGENTS.md`, at Haiku 5.5's list price ($0.10 in / $0.50 out per million tokens, checked against Anthropic's published pricing on 2026-12-31 and matching `metering.PRICES`):

| Step, for one browse episode written ahead of the tap | Cost | Basis |
|---|---|---|
| The brief: understand + search (C3P0) + frame + outline, four Haiku calls | ~0.30 to 0.40¢ | $0.003 measured for three calls, ~12.6k tokens in / 3.6k out (§423); a fourth part added since (§270, §603) |
| Shakespeare's outline, Haiku at high effort | 0.40¢ | $0.004 a plan, measured (§437, §530) |
| The length planner, Haiku at medium effort | ~0.15 to 0.30¢ | **Estimate, never measured.** Reads the whole evidence packet; up to four calls on a thin day |
| The writer, Haiku, batched, medium effort | ~0.10 to 0.20¢ | $0.0011 estimated at low (§423); medium since §654 |
| Nando's own call, Mclovin's screen, the Go Deeper fill | ~0.05 to 0.10¢ | Cost table estimates |
| **One episode, marginal** | **~1.0 to 1.4¢** | |

A searched episode with Shakespeare in tandem comes to roughly 0.8 to 1.0¢ the same way.

Sanity check against the alert: 60 episodes a day at ~1.2¢ is ~$0.72 a day; the alert's $10.88 over 7.8 days is $1.39 a day; the difference, **about $0.65 a day, is fixed and speculative work**. That gives ~2.3¢ at today's volume, which is what the alert reads.

Two things stand out:

- **The planning around the writer costs several times what the writer costs.** Shakespeare plus the length planner plus the brief's outline part is roughly 0.6 to 0.8¢. The writer is 0.1 to 0.2¢.
- **Input tokens are not where the money is.** At these prices a 12k-token prompt is about a tenth of a cent. The cost is the number of calls and the thinking each one does before it answers. Savings from trimming prompt text will be small; savings from removing a redundant call are large.

### F2. The same episode is planned up to four times. Verified in code.

For a browse episode (myFAM, DailyFAM, Trending, Start here, push, roundup). All six are `content_driven` in `episode_length_config.json`, and all but roundup use the structured writer (`structure.structured_output_by_type`, `STRUCTURED_SCRIPTS=1`):

| # | Who plans | Where | What it writes |
|---|---|---|---|
| 1 | The brief's **outline** part | `episode_intelligence.understand` (the `outline` task, `EI_OUTLINE=1`), from the question alone | Beats, the opening's slots, what the ending lands on. Reaches every writer prompt that has a brief, through `build_brief_block` → `build_outline_note`, whether or not a later plan exists |
| 2 | **Shakespeare** | `script_generator._with_editor` → `agents/editor.outline(ahead=True)`, from the evidence | Beats with numbered source sentences, and may change the story shape. Reaches the writer as `plan.editor_outline` |
| 3 | The **length planner** ("the editor's call") | `script_generator._with_length` → `length_planner.plan_length`, from the same evidence | Candidate beats, which clear the bar, the through-line, and a word budget. Reaches the writer in `structured_length_blocks` as "An editor has read the material and suggests these points" |
| 4 | The **writer itself** | The structured script's own `angle` and `body_points` fields | "Decide it first; everything after it serves it" and "the points the body will make" |

Steps 2 and 3 run one after the other at the end of `ScriptGenerator.prepare` (lines ~5652 to 5657: `plan = await _with_editor(plan, notes)` then `return await self._with_length(plan, notes)`). Both read the full evidence. Both choose beats. Both hand the writer a list of points.

The history explains how this happened. Shakespeare arrived on 2026-11-03 (§437). The length planner arrived on 2026-12-09 (§836), "after Shakespeare". The structured frame, where the writer picks its own angle and points under a fixed 225-word target, arrived on 2026-12-11 (§882). Each was added without retiring what came before.

**This is the work-done-twice Brady suspected, and it is the largest single item in the bill.** Which layers can go is a quality question, not a code question. It is tested in Phase 4, not assumed here.

### F3. Shakespeare has been compared with no editor three times and no difference was measured. Verified in `PROBLEMS.md` §530.

§530 (2026-11-10), on 50 frozen packets graded blind by Opus: "Shakespeare against no editor: no measurable difference, a third time... He costs $0.004 more an episode and 20 s more, ahead of the tap." The section's own conclusion was that offline grading cannot settle it and "the test that can decide is listening: the editions trial (`EDITOR_TRIAL=1`, §454)".

`docs/FAM_AGENTS.md` says Shakespeare is ~80% of all agent spend. Those comparisons predate the length planner and the structured frame, so they need running again on today's pipeline. **To confirm:** whether the listening trial was ever switched on in production and what `tools/editor_trial.py` reads now.

### F4. On a searched episode with `EDITOR_TANDEM=1`, the evidence is paid for three times. Verified in code.

`ScriptGenerator._written` → `_stream_tandem`: the writer's first call opens the episode; Shakespeare's outline runs beside it reading the same evidence; then `_continuation_kwargs` builds a **second full writer request** (same system block, same evidence, plus the outline and what was already spoken) to write the rest. Whatever the first call wrote past the hand-over point is paid for and discarded.

Searches are a small share of today's volume (§900: the `episodes` source was $0.04 to 0.22 a day), so this matters more as FAM grows than it does this week.

### F5. Nothing in front of the writer is batched. Verified in code.

Only the writer's request goes through the Message Batches API (`batch_request` in `script_generator.py`, called from `daily_edition.py`, `trending_bank.py`, `prefetch.py`). For every episode written ahead of the tap, the four brief calls, Shakespeare and the length planner all run live at full price inside `prepare`, although nobody is waiting. Anthropic's batch price is half. `docs/FAM_AGENTS.md` already lists "Batch everything nobody waits on" as a safe lever; it was only done for the writer.

### F6. Speculative work is paid whether or not anybody listens. Verified in code; the size is to confirm.

- **Prefetch** (`prefetch.py`): up to 6 warms a cycle, a cycle per listener every 5 minutes, ceilings of 400 briefs / 50 episodes / $2 a day. A warmed brief lives one hour (`PREFETCH_BRIEF_TTL_SECONDS`). `METERING.md` says production runs `PREFETCH_LEVEL=script`, so a wrong guess costs a whole episode.
- **C3P0 runs on every brief**, including every prefetched one (§900: "the count is the cost").
- **The story composer** runs on `MODEL`, which `render.yaml` sets to `claude-sonnet-5`. §900 put it at about 0.2¢ an episode. **Brady chose to keep it on Sonnet on 2026-12-14. This plan does not reopen that.**
- **A tap after a warmed brief has expired** pays for the brief again.

Whether prefetch pays for itself is one number, the hit rate per source, which `prefetch.report()` keeps in process and `/api/health` shows. Nobody has read it into a decision yet.

### F7. The cost figures themselves have errors. Verified in code.

1. **One-hour cache writes are under-priced in the ledger.** The brief's instructions are cached for one hour (`EI_PROMPT_CACHE_TTL=1h`), and Anthropic bills a one-hour write at 2x the input price. `metering.cache_write_multiplier()` prices every cache write by the *writer's* TTL (`PROMPT_CACHE_TTL`, default `5m`, 1.25x). Its comment, "Only the writer marks anything cacheable", stopped being true when the brief and every agent call were given `cache_control`. The dashboard therefore reads slightly low on brief cache writes.
2. **The Cost table's C3P0 row is wrong by an order of magnitude.** It assumes "~1,000 more tokens in and ~200 out inside EI's existing call", about 0.02¢. He is his own call (the search half, `contextualizer.search_half`), at medium effort ahead of the tap, on every brief written. §900 measured him at $0.43 to 0.58 a day. The 0.45¢ plan was built on the 0.02¢ row.
3. **The length planner is not an agent in the ledger.** It is a direct call (`length_planner.ask`), so it is in "Claude" and not in "the agents", although it does an editor's job. The two alerts split the planning cost between them in a way that hides it.
4. **The ledger has never been reconciled with an invoice.** `METERING.md`: "It has never run against a real bill."
5. **Unanswered and cancelled calls.** A cancelled tandem plan's tokens reach the model layer's ledger but not the episode's (§460). Hedged brief calls (`EI_HEDGE_SECONDS=6`) are both billed.

None of these explains the 2.3x. They are fixed first because the new limits have to be set from numbers that are right.

### F8. Smaller items, verified in code, each to confirm against production's settings

- `canonical_key_model` defaults to `claude-haiku-4-5` ($1 / $5 per million, ten times Haiku 5.5). It is only called when `CACHE_SEMANTIC_KEY=1`, which is off by default. Confirm it is off in production.
- `quality_grader_model` follows `MODEL` (Sonnet). `QUALITY_GRADE` defaults to `off`. Confirm.
- The Go Deeper fill (`go_deeper.py`) is a paid patch for the writer leaving out its `<<NEXT:>>` line, which §710 measured at a third of scripts. Fixing the cause would retire the patch, but that is a writer-prompt change (Class B).
- `CONTINUE_SHORT=1` (§903) re-sends the writer's whole request when an episode came out short. How often it fires is in `pipeline_errors` ("an episode was continued at the tap").

### Other places the same job may be done twice (to trace in Phase 0)

| Job | Who does it | Question for Phase 0 |
|---|---|---|
| The category | The brief's `category` field; C3P0 / Nando's node, with Nando's own Haiku call or `ask_tie` when unsure; the writer's `<<CATEGORY:>>` line | `app._episode_category` takes Nando's stored node, else the writer's. When Nando's node is stored, is anything else read? |
| The title | The brief's / C3P0's `title`; the writer's `<<TITLE:>>` | Which one is shown, and is the other ever used? |
| Pronunciation | The brief's `pronounce` field; the writer's `<<SAY:>>` lines | Are both consumed? |
| Reading the articles | Mclovin's source screen and `settle_unsettled` (Haiku on pages); Consuela's digest of new articles; the planner; Shakespeare; the writer | Which of these are on in production, and do any two judge the same thing? |
| Fields nobody reads | Every field each structured-output call is asked to write (for example C3P0's request for Sonic while `RETRIEVER` is off) | For each field, name the code that reads it under production's switches. A field with no reader is paid thinking with no effect |

---

## 4. The limits: what they should be

### 4.1 Why one number cannot work

"Cents per episode" mixes two different things: what one more episode costs (marginal) and what FAM spends each day whether or not anyone listens (fixed and speculative). At 60 episodes a day the second swamps the first. At 5,000 a day it disappears. A limit on the blend fires when volume dips and stays quiet when a real regression is hidden by a busy day.

### 4.2 The structure to build (Phase 2)

| Limit | What it measures | Alert when |
|---|---|---|
| **Marginal cost per episode, by path** (search tap / written ahead) | Dollars of the calls made *for that episode*, summed per episode from a per-episode, per-step record (Phase 1) | The 7-day median for a path is 1.5x its plan |
| **Fixed and speculative spend per day** | Everything that wrote no episode: the composer, Trending's upkeep, prefetch warms that were never used, push, titles, the rest | 7-day average is 1.5x its plan, in **dollars a day**, never per episode |
| **Unheard share** | Of episodes written ahead, the share never played within their lifetime; of briefs warmed, the share that expired unused | Shown first. A limit only after two weeks of readings |
| **All-in cents per episode** (today's figure) | Unchanged | Shown, **not alerted**, with the day's episode count beside it |

The alert text should name the step or source that moved, since the per-step record will know.

### 4.3 The numbers

Provisional, from section 3's reconstruction. Phase 1 replaces every one with a measurement and Brady approves the final figures.

| | Today, as built (estimate) | After this plan, if every Phase 4 test passes (estimate) |
|---|---|---|
| Marginal, written ahead | ~1.0 to 1.4¢ | ~0.5 to 0.8¢ |
| Marginal, search tap | ~0.8 to 1.0¢ | ~0.5 to 0.7¢ |
| Fixed and speculative | ~$0.65 a day (~$20 a month) | Unknown until the hit rates are read |
| All-in at ~60 episodes a day | ~2.3¢ (measured by the alert) | ~1.2 to 1.6¢ |
| The agents per episode | ~0.77¢ (measured by the alert) | ~0.25 to 0.45¢ |

**1¢ all-in is not reachable at 60 episodes a day** by anything in this plan, because roughly a cent of it is fixed work divided by a small number. It becomes reachable with volume.

### 4.4 Stopping the standing alerts now (Brady's decision, D1)

The alert itself asks for "a lever from the Cost table, or a new plan figure". An interim that needs no deploy of code, only two values on Render:

- `IT_COST_PLAN_CLAUDE_CENTS=2.3` and `IT_COST_PLAN_AGENTS_CENTS=0.75`

That resets the plan to what is being spent, so the alert fires only on a 50% rise from here (3.45¢ and 1.13¢), and the "are the agents working?" alert fires under 0.19¢. **Set them on `fam` and on `fam-worker`.** The alerts are raised on `fam-worker` (`worker_role.WORKER_LOOPS`, `agents`), which sees a value set on `fam` only if `render-worker.yaml` lists it, and it does not list these two. `/admin`'s cost card reads `fam`'s.

**It is a baseline, not a target.** Recommended only after Phase 0 confirms the by-day table shows a stable level and not a rise in progress, and to be replaced by section 4.2's limits in Phase 2. As savings land the agents' figure must be lowered in step, or the "well below" alert will fire.

---

## 5. The quality gate

### 5.1 Class A: changes that cannot alter what is written

A change is Class A only if **the model that writes or plans receives the same request** (same model, same effort, same text in the same order) and only the price, timing or bookkeeping differs. Examples: pricing fixes, exports, alerts, sending an identical request through the Batch API when nobody is waiting, a cache breakpoint that changes no token.

Gate: a test that proves the request is unchanged (compare the built request before and after, byte for byte, as `tests/test_prompt_cache_179.py` and the batch tests already do), plus the normal test suite.

### 5.2 Class B: changes that could alter what is written

Anything that removes a call, removes or reorders text the writer reads, changes an effort level, or changes a model. **Every item in Phase 4 is Class B.** Each must pass all four steps, in order, and stops at the first failure:

1. **Research note.** Before any run: what the call produces, every place its output is read, what the writer sees with and without it (show two real prompts side by side), and what the repo has already measured about it.
2. **Offline comparison on frozen packets.** The existing harness (`tools/editor_eval.py --freeze` / `--run --arms ...`, `tools/length_eval.py`, `tools/ei_eval.py`), at least 50 questions across categories, both arms written fresh, graded blind, plus the code measures (the episode contract's codes, length, close said last, unsupported claims). Pass means no measure worse beyond the run-to-run spread. §530 measured that spread at about 0.15 and showed a single measure can clear zero by chance, so **run the baseline arm twice** and treat anything inside the baseline-against-baseline gap as noise. This step can only catch a large regression. It cannot prove equality.
3. **Brady's ear, blind.** At least 12 pairs (same question, same evidence, same voice), order shuffled, across at least four categories including sports and a thin-news day. Brady marks each pair A better / B better / cannot tell. Pass: the cheaper arm is not picked as worse in more than chance would give, and no pair has a defect Brady calls unacceptable.
4. **Production trial by hash**, the way `EDITOR_TRIAL` already works (`editor_trial_arm`: the same story always lands in the same arm): half of eligible episodes each way for two weeks, read on listening (left in the first 20 seconds, heard 85%, mean share heard) by `tools/editor_trial.py` and `tools/drop_off.py`. At today's volume two weeks will not reach statistical significance (the tool's own note says a 5-point gap needs about a thousand listens an arm), so the rule is: **ship only if the cheaper arm is not visibly worse and steps 2 and 3 passed; revert on any doubt.** The switch stays in place afterwards.

Paid runs are asked for first with their cost. For scale: §530's 50-question, two-arm comparison cost $3.07, and a day of runs once cost about $10.50.

### 5.3 Not to be touched by this plan

- Retrieval and search (what is looked up, how many sources).
- Mclovin's code checks, the score guard, the figure guard, the episode contract.
- The writer's model, and the writer's effort on search.
- The brief's `understand` and `search` parts.
- The voice, pacing and audio pipeline.
- Any agent rule book or the signed manifest.
- The composer's model (Brady's decision of 2026-12-14).
- "Watched, never capped": no agent is held, slowed or switched off by a cost figure.

---

## 6. The work, in phases

### Phase 0: confirm and measure what is already there (read-only)

Nothing is changed. Nothing is spent.

1. Re-read sections 2 and 3 against the current `Main` and correct anything that has moved.
2. From Brady's inputs (section 7), fill in:
   - production's switches and efforts: `AGENTS`, `CONTEXTUALIZER`, `CATEGORIZER`, `EDITOR_AGENT`, `EDITOR_TANDEM`, `EDITOR_TRIAL`, `EDITOR_EFFORT`, `SUPERVISOR`, `HOUSEKEEPER`, `RETRIEVER`, `EI_OUTLINE`, `EI_FRAME_APART`, `EI_EFFORT`, `EI_AHEAD_EFFORT`, `AHEAD_WRITER_EFFORT`, `LENGTH_MODE`, `LENGTH_PLANNER_EFFORT`, `PREFETCH`, `PREFETCH_LEVEL`, the three prefetch ceilings, `AHEAD_DAILY_DOLLARS`, `EDITION_BATCH`, `PREFETCH_BATCH`, `QUALITY_GRADE`, `CACHE_SEMANTIC_KEY`, `STORIES_MODEL`, `GO_DEEPER_FILL`, `CONTINUE_SHORT`;
   - Claude dollars by source and by model for the alert's window, and the by-day table;
   - each agent's week: calls, dollars, fallbacks;
   - episodes written by origin (tap, prefetch, each edition);
   - prefetch's hit rate by source; the brief's cache hits against cache writes per part.
3. Rebuild section 3's table with real figures and say which findings held, which did not, and what was missed.
4. Trace the table at the end of section 3 ("Other places the same job may be done twice") and add what you find.
5. Do the **field audit**: for every structured-output call on the episode path (the brief's four parts, C3P0, Nando, Shakespeare, the length planner, Mclovin's screen), list each field asked for and the code that reads it under production's switches.
6. Check whether `EDITOR_TRIAL` has run in production and what `tools/editor_trial.py` would report.

**Show Brady:** the corrected cost table by step and source in dollars a day and cents an episode; the list of confirmed duplications ranked by dollars; fields with no reader; anything in this plan that turned out wrong.

**Stop.**

### Phase 1: make the numbers right (Class A)

No episode changes.

1. **Per-episode, per-step cost record.** Today `ScriptNotes.usage` folds an episode's calls into one total. Keep the breakdown: for each episode written, one row per step (`brief:understand`, `brief:search`, `brief:frame`, `brief:outline`, `editor`, `length_planner`, `writer`, `writer:second`, `repair`, `continue`, `nando`, `supervisor`, `go_deeper_fill`) with model, effort, tokens in / out / cache read / cache write, batched or not, dollars, and whether the call's answer was used (taken, late, cancelled, fell back). Stored with the quality record so a step's cost can be read beside the episode it produced. No listener id.
2. **Price cache writes at the TTL they were written under.** The API's usage reports 5-minute and 1-hour cache-creation tokens separately; record both and price each at its own multiplier. Remove the assumption in `metering.cache_write_multiplier()`.
3. **Re-check `metering.PRICES` and `CACHE_READ_PER_MTOK`** against Anthropic's published table, model by model, including each model's cache-read rate.
4. **Count the length planner with the agents** for the purposes of the cost figures (it is an editor's call), or show it as its own line. Either way it must be visible.
5. **A cost-only export.** `GET /api/admin/cost_audit?days=14` (admin only) and a button on `/admin`'s Cost per episode card that downloads it as JSON: spend rows (day, source, model, calls, each token type, dollars), `agent_calls` grouped by agent / surface / status / model, the per-step record above aggregated by step and path, episodes written by origin and day, and written-ahead episodes with whether each was ever played. **No listener ids, no searches, no account data**: this file is meant to be handed to a Claude Code session.
6. **Unheard share.** From existing tables: for each episode written ahead, was it ever played before it expired; for each brief warmed, was it used. Persisted, since `prefetch.report()` only lives as long as the process.
7. **Reconcile once.** Compare December in the ledger with Brady's Anthropic Console usage export (section 7) by day and model. Write the difference into `METERING.md` and fix what explains it.
8. Correct `docs/FAM_AGENTS.md`'s Cost table (C3P0's row first) and `METERING.md`'s stale lines.

**Show Brady:** one week of the per-step table from production; the invoice reconciliation; the unheard share.

**Stop.** Phases 2 and 3 use these numbers. Phase 4's ranking is redone from them.

### Phase 2: the limits (Class A)

1. Build section 4.2 in `cost_watch.py` and `/admin`: marginal by path from the per-step record, fixed and speculative in dollars a day, unheard share shown, the all-in figure shown without an alert.
2. Alert text names what moved: the step or source whose dollars rose most against the previous window.
3. New settings with measured defaults, each overridable on Render: the plan per path, the fixed daily plan, the well-above multiple.
4. Propose the plan figures from two weeks of Phase 1 data (the median, rounded up). **Brady approves the numbers** (D2).
5. Keep "watched, never capped". Keep the email. Keep the "well below" check for the agents, re-based.

**Show Brady:** the new card on `/admin` with real data, and the proposed figures.

**Stop.**

### Phase 3: savings that change nothing the writer reads (Class A)

In order of expected value. Each behind its own switch.

1. **Batch the brief ahead of the tap.** For editions, the write-ahead and prefetch's script warms: send every episode's brief calls as one batch, read the answers, then retrieve and continue as today. Same requests, half price. A batch that has not ended by a deadline falls back to live calls, exactly as `claude_batch.run` already does for the writer. C3P0's call goes through the agent layer, which already has batch support (`agents/models.py`, built for Nando's answer key in §502). Constraint: an edition must still finish before its slot (05:00 and 17:00 Eastern). Measure how long the extra batch round adds and start the edition earlier by that much; if it cannot finish in time, do not ship it. A brief is a claim about now, so cap the batch wait well inside the existing one-hour brief lifetime.
   *Expected: about half the brief's cost on every episode written ahead.*
2. **Do not batch the calls that sit between retrieval and the writer** (Shakespeare, the length planner) in this phase. A batch there adds up to an hour between fetching the evidence and writing from it, which makes news staler. That is a quality cost. Revisit only if Phase 4 leaves one of them in place.
3. **Stop paying for work that is thrown away, where it can be done without changing a request.** From Phase 1's "was the answer used" column: for example a tandem plan started and cancelled, or a brief part whose answer always arrives late. Fix the scheduling, not the prompt. Anything that would change what the writer reads moves to Phase 4.
4. **Prefetch, by its measured hit rate.** For each source, compare what was spent on warms with what was used. This does not change how an episode sounds; it changes **how long a listener waits** when a tile was not warmed. That trade is Brady's (D3). Bring him the table: per source, warms a day, share used, dollars a day, and the seconds a cold tap costs. Options to offer per source: keep, lower `PREFETCH_PER_CYCLE`, drop from `script` to `brief`, or off.
5. **Cache breakpoints, only where Phase 1 shows it is worth it.** Input is cheap on Haiku, so expect little. Candidates: the static per-part field guide the brief sends in its user turn on every call; the length planner's instructions (sent as a plain string today). Same tokens, same order.

**Show Brady:** for each item, dollars a day before and after from the export, and the test that shows the requests are unchanged.

**Stop.**

### Phase 4: removing duplicated work (Class B, one experiment at a time)

Every experiment follows section 5.2 in full. Run them in order of dollars from Phase 1's table. The order below is this plan's best guess.

**Experiment 1: how many plans does a browse episode need?** (Findings F2, F3.) **Not to be run: Brady keeps both planners (D4).**

Arms, all on the same frozen packets, same writer, same structured frame:

| Arm | Brief outline | Shakespeare | Length planner | Saves, per episode (estimate) |
|---|---|---|---|---|
| A. Today | on | on | on | baseline |
| B. No Shakespeare | on | off | on | ~0.40¢ |
| C. No length planner | on | on | off (length from the frame's own config, as `legacy_fallback` does today) | ~0.15 to 0.30¢ |
| D. Writer plans alone, with the brief's outline | on | off | off | ~0.55 to 0.70¢ |
| E. Writer plans alone | off | off | off | ~0.60 to 0.80¢ |

Run A twice for the noise floor. Read especially: thin-news days (the planner's `insufficient_material` and widened retrieval exist for these, and arm C/D/E lose the widening unless it is kept in code); episodes running long (Brady's standing rule: concise first, 1:30 target, 2:15 cap); sports previews and recaps; whether the close is said last.

Notes for the research step:
- The planner's widened retrieval (`widen_for_length`) is a search, not a model call. If the planner goes, decide separately whether thinness can be detected in code so the widening stays.
- Shakespeare may change the story shape (`_with_shape`, §524). Count how often he does and listen to those episodes specifically.
- All three switches already exist (`EI_OUTLINE`, `EDITOR_AGENT`, `LENGTH_MODE=legacy` or a per-type entry in `episode_length_config.json`). The production trial needs a hash arm for the planner like `editor_trial_arm`.
- Removing Shakespeare from the path changes no rule book. Switching an agent off is a setting.

**Experiment 2: Shakespeare in tandem on search.** (Finding F4.) Arms: tandem on (today) against the writer alone at the same effort. Saves a second full writer call plus his outline, roughly 0.3¢ a searched episode. §456 measured the tandem's effort levels against each other but the comparison with no tandem on today's pipeline is the one to run. Low priority while searches are a few percent of episodes.

**Experiment 3: effort levels where a call survives Experiment 1.** One at a time: `EDITOR_EFFORT` high → medium; `LENGTH_PLANNER_EFFORT` medium → low; `EI_AHEAD_EFFORT` (C3P0) already moved to medium in §900 with the effect "unmeasured", so measure it now rather than moving it again.

**Experiment 4: fields nobody reads.** From Phase 0's field audit. Removing a field from a schema changes the request, so it is Class B, but the offline step is `tools/ei_eval.py` on the brief alone and is cheap.

**Experiment 5: the Go Deeper fill.** Find why the writer leaves out `<<NEXT:>>` on a third of scripts. If the cause is mechanical (cut off by the cap, dropped by `settle_ways_down`), fixing it is Class A. If it needs prompt wording, it is Class B and probably not worth the risk for what the fill costs.

**Show Brady, per experiment:** the research note, the offline table with the noise floor, the listening pairs, then the trial's readout, with a plain recommendation: ship, do not ship, or cannot tell.

**Stop after each.**

### Phase 5: lock it in

1. Re-base the limits from two weeks after the last change. Brady approves (D2 again).
2. Rewrite `docs/FAM_AGENTS.md`'s Cost table and `METERING.md` from measured figures, with the date.
3. **A call-budget test.** `tests/test_model_spend_481.py` already lists every `.messages.create` / `.stream` / `.batches.create` call site. Extend it so each call on the episode path must name its row in the cost table and its expected calls per episode; a new call without one fails CI. This is what stops a fifth planner arriving unnoticed.
4. A short "what an episode costs" card on `/admin`: the steps, in order, with cents each, for the last week.

---

## 7. What is needed from Brady

**To start Phase 0 (about ten minutes, no deploy):**

1. **Four screenshots from `/admin`**, signed in, each scrolled so the whole table shows:
   - Cost per episode, including the day-by-day table under the tiles (dollars by source, episodes by surface);
   - "Claude's spend, by what spent it" (by source and by model);
   - "Written ahead today";
   - the Agents panel (each agent's switch, model, week's spend and fallbacks).
   Screenshots are asked for, not the page's raw data, because `/api/admin/tracker` also carries recent accounts and searches, which should not be uploaded.
2. **The health page as a file.** Open `https://<the production address>/api/health` in a browser and save it. It is the public status page (no listener data) and holds the switches in force, the brief's cache hits, and prefetch's hit rate. If production runs a separate worker service, the worker's `/api/health` too if it can be reached, since prefetch and the editions run there.
3. **The third open alert.** The screenshot shows "3 open alerts" and only two are visible.

**For Phase 1:**

4. **Anthropic Console usage export for December** (Console → Usage / Cost → export CSV by day and model). Used once, to check the ledger against the real bill.

**Decisions (section 9):** D1 now; the rest when their phase reaches them.

**For Phase 4, each experiment:**

5. A yes on the paid run, with the estimate shown first (expect a few dollars each).
6. **About 20 minutes of blind listening** per experiment: 12 or more pairs.
7. Two weeks of patience for each production trial.

**Not needed:** no rule book signing, no new vendor, no key in the build container.

---

## 8. What this plan does not promise

- It does not promise 1¢. See section 4.3.
- It does not promise any Phase 4 saving. Each is a hypothesis with a test. If the test cannot tell, the call stays.
- The estimates in sections 3 and 4 are built from measurements up to seven weeks old on a pipeline that has changed since. Phase 0 and Phase 1 replace them.

---

## 9. Decisions

| # | Decision | Whose | Status |
|---|---|---|---|
| D1 | Reset the two plan figures to today's baseline now (section 4.4), or leave the alerts standing until Phase 2 | Brady | **Decided 2026-12-31: reset now**, to 2.3 and 0.75. To be set on Render, on both services (4.4); not confirmed in force yet |
| D2 | The new limits' figures (Phase 2, again in Phase 5) | Brady | Open |
| D3 | Prefetch per source: keep, reduce, brief-only or off, given the hit rates and the wait a cold tap costs (Phase 3) | Brady | Open. The counter is fixed (11.8). The first choice to make is `PREFETCH_RESULT_BRIEFS` |
| D4 | For each Phase 4 experiment: ship, do not ship | Brady, after listening | **Experiment 1 decided 2026-12-31: Shakespeare and the length planner both stay.** The rest open |
| D5 | If the length planner goes: keep widened retrieval on thin days by a code check, or drop it | Brady, on Claude Code's research note | Closed: the planner stays |

---

## 10. Appendix A: every Claude call, and what it costs

One row for every place FAM asks Claude for something. `tests/test_episode_cost_1037.py` reads this table: a call added to the code without a row here fails CI. **When you add one, say what it costs an episode or a day.** Costs are section 11.2's; "not known" waits for Phase 1's per-step record. Rows below `The Go Deeper fill` are not part of writing one episode.

| Row | Spend source on `/admin` | Where | Model and effort (default) | Runs | Batched | Costs |
|---|---|---|---|---|---|---|
| The brief | the episode's own (`episodes`, `prefetch`, `edition:*`) | `episode_intelligence._ask`: `understand`, `search`, `frame`, `outline` | `EI_MODEL` (Haiku 5.5), medium | Every brief, 4 calls; a hedge after 6 s on search. **1 call** for a Trending or Start here story that will not be written (§1037) | The mixes' edition, Trending and Start here (§1038), through `claude_batch.Lane` | 0.32 to 0.37¢ with C3P0 |
| C3P0 | `agent:contextualizer` | `agents/contextualizer.search_half`, in place of the brief's search part | Haiku 5.5, `EI_AHEAD_EFFORT` medium ahead | Every whole brief while he is on | With the brief | ~0.12 to 0.14¢, inside the brief's |
| Nando | `agent:categorizer` | `agents/categorizer.ask_tie` | Haiku 5.5 | When nothing solid files the request | No | Not known |
| Shakespeare | `agent:editor` | `agents/editor.outline` | Haiku 5.5, high ahead, low on search | Editions and write-ahead, half of them while `EDITOR_TRIAL` is on; search with `EDITOR_TANDEM`; never prefetch | No | 0.40¢ |
| The length planner | the episode's own | `length_planner.ask` | Haiku 5.5, medium | Every content-driven episode written ahead; asked again when its answer fails | No | 0.18 to 0.22¢ |
| The writer | the episode's own | `ScriptGenerator._written`, `_stream_tandem` (twice), `batch_request` through `claude_batch` | Haiku 5.5, low on search, medium ahead | Every episode | Ahead only | ~0.16¢ batched, ~0.33¢ live |
| The rewrite | the episode's own | `_structured_revision`, `_length_repair` (§1012, §1030) | The writer's | 6 to 7 scripts in 10 written ahead | No | 0.17 to 0.29¢ |
| Repairs | the episode's own | `_repair`, `_continue_if_short` (§903), `writer_warm._warm` | The writer's | A failed sentence; a short episode; a cold cache at a tap | No | Not known |
| Mclovin's checks | `agent:supervisor` | `agents/supervisor.judge_unsettled`, `agents/grounding.second_look`, `agents/supervisor_facts.read` | Haiku 5.5 | Ahead, on pages code cannot settle; the fact read is off | No | Not known |
| The evidence digest | the episode's own | `evidence_digest.digest` | Haiku 5.5 | Off | No | 0 |
| The Go Deeper fill | `go deeper fill` | `go_deeper.ask` | Haiku 5.5 | After the store, when the writer left out its lines | No | Not known |
| The story composer | `story composer` | `stories.compose` | `STORIES_MODEL` (**Sonnet 5**) | Once per refresh window | No | ~$0.12 a day |
| The watcher | `watch judge`, `watch spec` | `watch.judge`, `watch.enrich` | Haiku 5.5 | Every 15 minutes, only on something new | No | Not known |
| Topic titles | `topic title` | `topic_title._ask_model` | Haiku 5.5 | A long topic added to a mix | No | Tiny |
| The category jobs | `category placer`, `category auditor`, `category screen:nightly` | `categories.place`, `category_gate.claude_auditor`, `category_screen.claude_screen` | Haiku 5.5 | Background | No | Not known |
| Pictures | `thumbnails`, `photo check` | `thumbnails.claude_writer`, `claude_checker`, `image_check.check` | Haiku 5.5 | Thumbnails off; a photo when somebody posts one | No | 0 with thumbnails off |
| The canonical key | `canonical key` | `cache.canonical_key` | **Haiku 4.5** | Off (`CACHE_SEMANTIC_KEY`) | No | 0 |
| The quality grader | `quality grader` | `episode_quality.grade_script` | `MODEL` (Sonnet 5) | Off unless `QUALITY_GRADE` is on | No | 0 |
| Nightly agents | `agent:*:nightly` | Mclovin's review (`agents/supervisor_training`), Nando's answer key (`agents/training`), Consuela (`agents/housekeeper`, `agents/dedupe`), Hermione (`pronounce_flags`) | Haiku 5.5 to Opus 5.5 | Nightly, any volume; not in the per-episode figure | Partly | Shown on `/admin` as dollars a month |
| Admin and outreach | `admin questions`, `community outreach`, the ad agent | `admin_tracker._model_sql`, `communities`, `ad_judge` | Haiku 5.5 / `MODEL` | When an admin asks, or by their own schedule | No | Not known |
| The agents' one door | each agent's own | `agents/adapters/anthropic_adapter.send` | | Every agent row above goes through it | | Counted in those rows |
| By hand | none in production | `compare_models`, `diagnose_api` | | An operator runs them | No | 0 |

## Appendix B: where the figures came from

- Alert figures: Brady's `/admin` screenshot, 2026-12-31.
- Prices: Anthropic's pricing page, read 2026-12-31 (https://platform.claude.com/docs/en/about-claude/pricing). Haiku 5.5 $0.10 in / $0.50 out per million tokens for prompts up to 100,000 tokens; 5-minute cache write 1.25x input, 1-hour cache write 2x, cache read 0.1x; Batch API half price, stacking with caching. Haiku 5.5's minimum cacheable prompt is 512 tokens (https://platform.claude.com/docs/en/models/haiku-5-5/overview).
- Measured call costs: `PROBLEMS.md` §423 (brief and writer sizes), §437 and §530 (Shakespeare), §455 and §456 (tandem), §502 (Nando), §654 and §900 (what made the figure rise), §836 and §882 (the length planner and the structured frame).
- Everything else: the code at commit `6859631`.

## 11. Phase 0 findings

Added 2026-12-31. Read-only: no code changed, no setting changed, nothing spent.

**What was read.** The code at `6859631`, which is still `Main` and is the build production reports. Production's public health page at 19:45 and 19:48 UTC. The logs of seven paid writing runs from 12 and 16 December, for token counts. **What was not:** the admin page, Render's settings, and the invoice. Every figure below says **measured** (production's own count, or a run's tokens at list price) or **estimate**.

Production had restarted at 18:37 UTC, so its "since boot" counts cover a little over an hour.

### 11.1 Production's switches

| | |
|---|---|
| On | `AGENTS`, `CONTEXTUALIZER`, `CATEGORIZER`, `RETRIEVER`, `EDITOR_AGENT`, `EDITOR_TANDEM`, **`EDITOR_TRIAL`**, `SUPERVISOR`, `HOUSEKEEPER`, `EI_OUTLINE`, `EI_FRAME_APART`, `EDITION_BATCH`, `PREFETCH_BATCH`, `PREFETCH` |
| Values | `EI_EFFORT` medium, `EI_AHEAD_EFFORT` medium, `PREFETCH_LEVEL=script`, 6 a cycle, 200 episodes / 400 briefs / $2 a day, `AHEAD_DAILY_DOLLARS=15`, the composer on Sonnet 5 |
| Off | `CACHE_SEMANTIC_KEY`, Mclovin's fact check, the evidence digest, thumbnails (none made in 24 h) |
| Not on the health page | `EDITOR_EFFORT`, `LENGTH_MODE`, `LENGTH_PLANNER_EFFORT`, `STRUCTURED_SCRIPTS`, `QUALITY_GRADE`, `GO_DEEPER_FILL`, `CONTINUE_SHORT`, `REWRITE_EDITS`. The code's defaults are assumed below; Render has the real values |

### 11.2 The corrected cost table

**By source, 31 December.** These dollars are Claude plus web searches, about 0.1¢ an episode.

| Source | Dollars | Episodes | Each | Basis |
|---|---|---|---|---|
| DailyFAM's mixes (05:00 edition and later) | $0.372 by 14:45 ET | 24 | 1.55¢ | Measured |
| Trending, one slot of two | $0.078 | 5 written, 5 stopped | 1.22¢ written, 0.34¢ stopped | Measured. About $0.16 a day |
| Prefetch | $0.249 by 14:45 ET | 11 | 2.27¢ for each episode written | Measured. About $0.4 a day, estimate |
| Start here, two slots | Not shown | 1 of 8 at 05:00 | | Counted inside `edition:trending` on /admin |
| Taps, the composer, the watcher, everything else | About $0.4 to 0.5 a day | | | Estimate: what is left of the alert's $1.39 a day |

**By step, one episode written ahead of the tap.** The day column assumes about 60 episodes and about 120 briefs a day; the brief count is an estimate.

| Step | Cents | Dollars a day | Basis |
|---|---|---|---|
| The brief, four calls | 0.32 to 0.37 | ~0.40 | **Measured** in production, on the five Trending stories that stopped there |
| Web search | ~0.1 | ~0.05 | List price. Not Claude |
| Shakespeare | 0.40 when he plans, ~0.2 on average | ~0.08 | The repo's own measurement (§437). The trial leaves him out of about half; he never runs on prefetch |
| The length planner | 0.18 to 0.22 | ~0.12 | Derived from 50 paired runs; never metered alone |
| The writer, batched | ~0.16 | ~0.10 | Measured tokens: 9,500 in, 4,111 out |
| **The rewrite** (missing from this plan) | 0.17 to 0.29 when it runs, 0.1 to 0.2 on average | ~0.09 | Measured tokens. Asked for on 6 to 7 scripts in 10 (§1011) |
| Not explained: Nando, the screen, the Go Deeper fill, repairs, planner retries | 0.2 to 0.3 | ~0.15 | The remainder |
| **One episode, all of it** | **1.2 to 1.55** | | **Measured** |

So the 1¢ plan is below the cost of one episode, as F1 says. The estimate of 1.0 to 1.4¢ was slightly low because it had no rewrite in it. **The brief is the largest step**, not Shakespeare, because it is also bought for episodes that are never written.

The agents' alert ($0.46 a day) is not fully explained: C3P0 and Shakespeare come to about $0.24 a day here. The Agents panel will say what the rest is.

### 11.3 Prefetch's hit rate counts prefetch itself

The health page says 5 of 15 warmed briefs were taken, 33%. **None of the five was a listener.**

- `ScriptGenerator.understand` looks for a warmed brief on every path, prefetch's own included, and `prefetch.warm_brief` counts each find as a tap.
- At `PREFETCH_LEVEL=script`, a question whose answer is a result stops after its brief. The next cycle warms it again, finds its own brief, counts it as taken, and counts it as warmed again.
- Production's numbers add up exactly: 16 passes (13 stopped, 2 written, 1 ambiguous) less 11 briefs bought leaves 5. No search or tap was written in that time.
- Reproduced here with a stand-in for the model: one brief, three cycles, no listener. The ledger read 3 warmed, 2 taken, 67%.

The script hit rate (0 of 2) is counted correctly. "Briefs today: 74" also includes these repeats; about 40 were bought (estimate). **D3 cannot be decided on this figure.** Phase 1 item 6 must count only a brief taken by a listener.

### 11.4 Duplicated and wasted work, by dollars

| # | What | Dollars a day | Certainty |
|---|---|---|---|
| 1 | **Briefs bought for questions that are then not written ahead**, because the answer is a result. 13 of 16 prefetch passes, 5 of 10 Trending stories. All four calls are sent together; the first alone says to stop. Trending's is thrown away, prefetch's is kept an hour for a tap | ~0.20 to 0.25 | Mechanism verified; dollars estimated |
| 2 | **The length planner**, choosing beats after the brief's outline and Shakespeare | ~0.12 | Verified; dollars derived |
| 3 | **The brief's outline**, sent to the writer even when a later plan exists | ~0.08 to 0.11 | Verified; dollars estimated |
| 4 | **The rewrite**, which reads the evidence and the script again | ~0.09 | Verified. It is a check, not a copy: a sign the first draft misses its frame |
| 5 | **Shakespeare** | ~0.08 with the trial, ~0.16 without | Verified |
| 6 | **Planner attempts that failed and were asked again** (cut off at 4,000 tokens, or two opening beats). 7 seen in the runs read | Not known | Seen in logs |
| 7 | **The tandem's second writer call** on search (F4) | Cents | Verified; few searches |

Rows 2, 3 and 5 are F2's four plans. They are not all removable, and which can go is still a listening question.

**The other jobs traced:**

- **Category:** not wasted. Nando's stored node wins; the writer's line is read only when there is none.
- **Title:** C3P0's is used when it passes the title check, else the writer's, else the brief's. The writer's is usually written and not shown, at a few tokens.
- **Pronunciation:** both are kept in the lexicon. Not a duplicate.
- **Reading the articles:** Shakespeare, the planner, the writer and the rewrite each read the evidence. Mclovin's screen judges a page's kind, which none of the others do.

### 11.5 Fields nobody reads

| Call | Field | What happens to it |
|---|---|---|
| C3P0 | `plugins`, up to seven at a time | Counted for a health figure; code does the routing. His signed rule book (rule 3) asks for it, so dropping it is Brady's decision and a signature |
| C3P0 | `entity_kind` | No reader |
| Shakespeare | `summary`, up to 24 sentence numbers | Resolved, then never shown to the writer |
| Shakespeare | `thin` | Recorded only |
| Length planner | `source_ids`, `assessment`, `held` | Kept in the quality record only |
| Length planner | `novelty` | Read only for "already covered" |
| Writer | `body_points` | No reader, but it is the writer's own plan, so it may help the script |

Every field of the brief has a reader, `search_angles` included. Nando's tie call asks for one field and Mclovin's screen for two; all are read. Removing any field changes a request, so each stays Class B (Experiment 4).

### 11.6 What in this plan was wrong or has changed

1. **F3: the listening trial is running.** `EDITOR_TRIAL` is on, so about half of eligible stories already have no Shakespeare. His remaining saving is about half of what section 6 states. When it was switched on, and its result, are only in production: `python tools/editor_trial.py`, or the agents' checks on /admin.
2. **Experiment 1's arms C, D and E have no switch.** `LENGTH_MODE=legacy` also turns off the structured writer, the cap and the rewrite. It would compare two different episodes. A new switch that skips only the planner has to be built first.
3. **F2: the planner's word budget is not used** for the five structured types; the frame's fixed target replaces it. What the planner still gives is the suggested points, the through-line, the "thin today" note and the wider search.
4. **The rewrite was missing** from F1 and Appendix A (`_settle_structure`, `_structured_revision`, §1012), as was the wrong-team rewrite (§1030). It runs live at full price.
5. **F6: the prefetch ceiling** is 200 episodes a day in production, not 50.
6. **Section 3's table: `RETRIEVER` is on,** so C3P0's request for Sonic is read.
7. **Appendix A (since corrected): the watcher spends as `watch judge` and `watch spec`,** not `watch`. Hermione's nightly read, the evidence digest (off) and Keith's calls are missing.
8. **Section 4.3's "after this plan" figure** for an episode written ahead (0.5 to 0.8¢) looks low. With half the brief's price and one planner gone, 0.7 to 0.9¢ is likelier (estimate).
9. **F7.1 is real but tiny.** Every brief call since the restart read the cache and none wrote it.

Held as written: section 2, F4, F5, F7.2 to F7.5, and F8 for the semantic key.

**Proposed, not done:**

- Phase 1 item 6 also fixes the hit rate (11.3).
- Phase 3 gains an item: ahead of the tap, send the brief's first call alone and buy the other three only if the episode will be written. For Trending no listener notices. For prefetch the first tap would wait for its brief again, so that half belongs to D3.
- Experiment 1 begins by building the planner's own switch, and treats the running trial as Shakespeare's arm.

### 11.7 Still needed

1. **The four /admin screenshots** (section 7, item 1). They settle the dollars by source and model, the by-day table, each agent's week, and episodes by origin.
2. **The Shakespeare trial's readout** from /admin.
3. **The third alert.** Health shows two urgent and one notice, not what the notice says.
4. **Why 7 of the 8 Start here episodes were not written** at 05:00. Health gives the count, not the reason.

**On D1:** Phase 0 recommended waiting for the by-day table. Brady decided to reset now (section 9). The table is still worth reading: a rise in progress would now stay quiet until 3.45¢.

### 11.8 Built the same day (§1037)

Brady: "want to implement ways to prevent them from drifting up further. Please look into ways to lower the cost." These change nothing an episode is written from.

| What | Saves (estimate) | Switch |
|---|---|---|
| Trending and Start here ask the brief's first call alone, and buy the other three only for a story that will be written. The requests for a written story are identical, held by a test | ~$0.03 to 0.07 a day | `EDITION_RESULT_FIRST=0` |
| Prefetch may do the same. **Off until Brady says**: a listener who taps such a tile within the hour would wait for its brief | ~$0.13 to 0.18 a day | `PREFETCH_RESULT_BRIEFS=0` turns it on |

| Guard | What it does |
|---|---|
| A rise is a warning | Claude per episode over 7 whole days at 1.2x the 7 before, with dollars a day up a tenth too, opens a warning on /admin that names the three sources that grew most. Fewer episodes alone is not a rise. `IT_COST_RISE` |
| The urgent alert says what grew | The same sentence, in the alert that is emailed |
| No call unnoticed | CI fails when a Claude call is added without a row in Appendix A |
| The hit rate | Counts a brief taken by a listener, and nobody else. This is the part of Phase 1 item 6 that was wrong rather than missing |

**What is left.** One planner instead of three is off the table: Brady keeps the length planner and Shakespeare (D4). While `EDITOR_TRIAL` is on, Shakespeare still sits out about half of the stories he could plan.

### 11.9 The editions' briefs at half price (§1038)

Phase 3 item 1, on Brady's yes ("Build with the limit", 2026-12-31). The mixes' edition, Trending and Start here send the brief's calls in a batch; the requests are the ones sent live, held by a test. One cap of 15 minutes for the whole edition (`EDITION_BRIEF_WAIT_SECONDS=900`), cancelling included; past it the rest are asked live. `EDITION_BATCH_BRIEFS=0` puts it back. An outside review found five faults before it merged, all fixed (§1038).

**It saves less than the ~$0.05 a day first said: at most ~$0.04, and as little as ~$0.01 if the cache misses.** A brief is ~0.29¢ live with its instructions cached. Half of that is ~0.15¢, but the instructions (~2,300 tokens a call, ~6,000 for C3P0) cost twenty times as much to write to the cache as to read, and Anthropic promises cache hits in a batch only as best effort (30 to 98% typically). So the first call of each kind goes live to warm the cache, and the edition's record says how many of the batched calls read it: `daily_edition.current.report.briefs.read_cached` in `/api/health`. **Below about half, switch it off.**

## 12. Change log

- 1.0, 2026-12-31: first version, written from a read-only clone and one screenshot.
- 1.1, 2026-12-31: Phase 0 done from the code, production's health page and December's run logs. Section 11 written; status, D1 and D3 annotated; a pointer added to section 3. Sections 1 to 10 are otherwise as written.
- 1.2, 2026-12-31: D1 decided, reset now. Section 4.4 corrected: the values are needed on both Render services.
- 1.3, 2026-12-31: 11.8 added; Appendix A rewritten as the table CI checks, with the calls 11.6 found missing.
- 1.4, 2026-12-31: D4's first experiment and D5 closed; Brady keeps Shakespeare and the length planner.
- 1.5, 2026-12-31: 11.9 added: the editions' briefs are batched, with what it really saves.
