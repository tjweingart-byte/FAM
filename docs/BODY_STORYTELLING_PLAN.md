# FAM: Body Storytelling Plan (all episode types)

**For:** Claude Code, working in the FAM repo
**Owner:** Brady
**Date:** 2026-12-31
**Scope:** The body section of every episode script written by Shakespeare. Sports is the worked example, not the target.

Read the whole file before changing anything. Each rule carries its reason. If a rule seems to conflict with existing code, stop and report it. Do not silently drop or soften a rule.

---

## 1. The problem

Episodes open and close acceptably. The middle fails in two ways:

1. **The body is a fact list.** Sentences report retrieved facts in roughly the order they arrived. Many do not serve the story the lede and nut graf set up.
2. **Sentences do not connect.** Each one starts a new subject with no bridge from the one before, so the audio sounds like separate statements read aloud.

### Evidence: the Bengals–Ravens preview

| Line in the script | What is wrong |
|---|---|
| "Joe Burrow has 36 touchdown passes this season." | Orphan fact. No link to the sentence before or after, and no stated meaning for tonight. |
| "Baltimore beat Cleveland 23 to 20 last Sunday, and it was their first win in a long stretch." | Subject jumps from Bengals to Ravens with no bridge. "A long stretch" is vague. |
| "Jacoby Brissett has thrown 12 interceptions..." then, two sentences later, "Lamar Jackson is listed on injured reserve" | Explanation arrives after the thing it explains. The script never says which team Brissett plays for or why he matters. |
| "Bozeman, Cedric Johnson and Shemar Stewart are all listed out for the Bengals." | A list with no consequence. One player has no first name or position. |
| Team order across the body: Ravens, Bengals, Bengals, Ravens, Ravens, Bengals, Ravens | Ping-pong. The listener has to re-orient on almost every sentence. |
| "It is Week 17, and the game has not been played yet." | Meta statement. Verb tense should carry this. |
| Close repeats the 8:15 kickoff and the venue from the lede | The close spends its time on logistics instead of paying off the stakes. |

The story is there: Cincinnati can take the division tonight against an eliminated rival. The body never organises itself around it.

---

## 2. Root cause

Shakespeare is asked for a body of variable length and handed a set of facts. Nothing forces a choice of angle, a decision about which facts earn a place, or an order. The four-part frame fixed the outside of the script. This plan gives the body an inside.

---

## 3. What does not change

- The four-part frame: lede (1–2 sentences), nut graf (2–3), body (variable), close (1–2).
- Length: 1:30 target, 2:15 cap, concise first.
- Figures as digits in scripts.
- Tagged sections (not JSON).
- Voices, TTS settings, titles, retrieval.
- No new facts. Shakespeare may only connect and order what the source data supports.

---

## 4. The fix

Three layers, in this order: plan before writing, rules for writing, cheap checks after writing.

### 4.1 Angle first

Before any script text, Shakespeare writes one sentence naming the angle: the tension or question this episode answers.

- Bengals example: *Can Cincinnati lock up the division tonight against a rival with nothing left to lose?*
- For Search and Go Deeper, the angle is the user's question.

The nut graf must state the angle in listener-facing words. **Why:** every later decision (which facts, what order, how the close lands) needs something to be measured against. Without an angle there is no test for relevance.

### 4.2 Fact triage

Each candidate fact gets one role relative to the angle, or is cut:

| Role | Meaning |
|---|---|
| STAKES | What is won or lost |
| CAUSE | Why the situation is what it is |
| EVIDENCE | Supports the expected outcome or main claim |
| COMPLICATION | Cuts against it |
| CUT | True, but does not move the angle |

**The "which means" test:** a fact enters the body only if Shakespeare can finish the sentence "...which means ___ for [the angle]". If the clause cannot be written from the source data, the fact is cut.

**Why:** relevance has to be decided before drafting. A model that drafts first will find a way to include everything it was given.

### 4.3 Body is built from beats

The body is 2–3 beats. A beat is 1–3 sentences: a claim, its evidence, and what it means. Hard limit of 3 beats and 3 sentences per beat.

Beat order comes from the episode's shape:

| Shape | Beat order |
|---|---|
| Preview (event not yet happened) | What favours the expected outcome → what could upset it → what decides it |
| Recap (event finished) | Turning point → why it went that way → what it changes |
| Developing news | What is new → why it happened → who it affects |
| Explainer / Search / Go Deeper | Direct answer → how it works or an example → the caveat |
| Markets / stocks | The move → the driver → what to watch |

Map these shapes to the episode types that exist in the repo. Report any type that does not fit one. Do not invent a mapping.

**Why:** a beat keeps a fact attached to its meaning, and a fixed order per shape removes the "arrival order" problem.

### 4.4 Sentence rules for the body

Add these to Shakespeare's prompt, each with its reason, plus one short before/after pair.

1. **Start from what the listener already has.** Each sentence opens on something already said and ends on the new information. *Why: a listener cannot re-read. Old-to-new is how the ear follows.*
2. **Every sentence links to the one before** by cause (so, because, which means), contrast (but, yet, still), consequence, or the same subject. *Why: this is the difference between a story and a list.*
3. **Group by subject.** Finish one side, person or idea before moving to the next. One bridged switch per beat. *Why: stops ping-pong.*
4. **Explain before you use.** If fact B only makes sense because of fact A, A comes first. *Why: the Jackson/Brissett order.*
5. **At most 2 figures per sentence.** A score such as 23-20 counts as one. *Why: audio listeners drop numbers fast.*
6. **Lists become consequences.** Three or more names in a row must be attached to what their absence or presence means, or be reduced to a count plus the most relevant name. *Why: a bare list is the purest form of the problem.*
7. **Specific or cut.** No vague quantities ("a long stretch", "a number of", "in recent weeks"). Use the figure or drop the clause.
8. **First mention of a person:** full name, and their role if the source has it.
9. **No meta statements** about the episode or the timeline ("the game has not been played yet"). Tense does that work.
10. **Vary the shape.** No three sentences in a row built as name + is/has + stat.
11. **The close pays off the angle.** It does not repeat figures, times or places from the lede.

### 4.5 Output format

Add two planning tags ahead of the existing sections:

```
<angle>one sentence</angle>
<beats>
1. [ROLE] claim | facts used | which means ___
2. ...
</beats>
<lede>...</lede>
<nut>...</nut>
<body>...</body>
<close>...</close>
```

- `<angle>` and `<beats>` are stripped before TTS and before anything is shown to a user. **A planning tag reaching the voice or the UI is a blocking failure.** Add a test for it.
- Log both tags with the episode for debugging.
- This is the same call, not a new one. It adds output tokens; measure how many and report it.

### 4.6 Code checks

The rules live in the prompt and in code, as with the four-part frame. These checks are deterministic. They add no model calls.

| ID | Check | On hit |
|---|---|---|
| L1 | 3 consecutive body sentences with no link (no connective, no shared entity or key noun with the previous sentence, no back-referring pronoun) | Fail |
| L2 | Primary subject switches more than (beats + 1) times in the body | Warn |
| L3 | More than 2 figures in one sentence | Fail |
| L4 | A figure, time or venue from the lede appears again in the close | Fail |
| L5 | 3 consecutive sentences opening name + is/are/has/have | Warn |
| L6 | Phrase from the vague/meta list (config file, not hard-coded) | Fail |
| L7 | Person first mentioned by surname only | Warn |
| L8 | Planning tags present in the TTS payload | Block |
| L9 | More than 3 beats, or a beat longer than 3 sentences | Fail |

Use entity data from the retrieval step if it exists. Otherwise use a simple capitalised-token heuristic and say so in the report.

### 4.7 One conditional revise

- **Pass path:** zero extra model calls.
- **Fail path:** one revise call, body only, given the angle, the beats and the specific lint hits. Never rewrite the lede, nut graf or close in this pass. Never run it twice.
- If the script still fails, ship the better of the two by lint score and log it. Do not block an episode on style.

**Why:** cost per episode is already above estimate. This is a hard budget, not a suggestion.

### 4.8 Trimming for length

When a script runs long, drop the lowest-priority **whole beat**, not individual sentences, and always keep the close. Beat priority is the reverse of the beat list order.

**Why:** cutting a sentence out of a beat breaks the links this plan creates. Note: this refines the earlier rule "drop body sentences and always say the close". Confirm with Brady before changing the existing trim code.

---

## 5. Worked example

Rewritten using only facts in the original script.

> The Cincinnati Bengals can wrap up the division tonight. They host the Baltimore Ravens at Paycor Stadium in Week 17, with kickoff at 8:15 Eastern.
>
> Cincinnati comes in as the AFC's fourth seed, and a win puts the division in hand with a week to spare. Baltimore, at 5-9-1, is already eliminated, so the only thing the Ravens can win tonight is the role of spoiler.
>
> The matchup tilts toward the home team. Joe Burrow has thrown 36 touchdown passes this season, and he faces a Ravens side without Lamar Jackson, who is on injured reserve. In his place, Jacoby Brissett has thrown 12 interceptions, and those are the openings Cincinnati's defense will be hunting. But the Bengals are not at full strength either: Bozeman, Cedric Johnson and Shemar Stewart are all listed out. And Baltimore does not arrive flat, after beating Cleveland 23-20 last Sunday.
>
> So the Bengals are favored, and the division is theirs to take. The question is whether a shorthanded Cincinnati can finish the job against a rival with nothing left to lose.

Same facts, about the same length. What changed: one angle, two beats (why Cincinnati should win, what could stop them), Jackson before Brissett, each sentence tied to the one before, and a close that lands the stakes.

**Two things the rewrite exposes. Treat them as rules, not one-offs:**

- "In his place" assumes Brissett is starting for Jackson. The original implies it and never says it. Shakespeare may make a link like this only when the source data supports it. If it does not, the two facts stay unlinked or one is cut.
- "Bozeman" has no first name or position in the source, and "a long stretch" has no number. Both are data gaps. The writer should use the full detail if retrieval has it, and cut the fact if it does not.

---

## 6. Implementation phases

**Phase 0: Discovery (read-only). Report before editing.**
- Where Shakespeare's prompt lives and how the four-part frame is enforced in code.
- The list of episode types and which shape in 4.3 each maps to.
- Where tagged sections are parsed and where the TTS payload is built.
- Where length trimming happens.
- Current average tokens and cost per episode, as the baseline.

**Phase 1: Prompt.** Add 4.1–4.5 to Shakespeare's prompt. Keep the reasons in the prompt text. Add the tag stripping and its test.

**Phase 2: Lint.** Implement 4.6 as one module with a config file for word lists and thresholds. Unit tests for each check, using the original Bengals script as a failing fixture and the rewrite as a passing one.

**Phase 3: Revise and trim.** Implement 4.7. Implement 4.8 only after Brady confirms.

**Phase 4: Evaluate.** See section 7. Ship behind a flag. Turn it on per episode type as each one passes.

Work on a new branch. One commit per phase.

---

## 7. Evaluation

Build a fixture set of 12–15 real past scripts covering every episode type, with their source facts. The Bengals script is fixture 1.

For each fixture, generate before and after, and record:

- Lint hits per check.
- Word count and estimated runtime.
- Tokens in and out, model calls, cost.
- A rubric score from a judge prompt (dev only, never in production), 1–5 on each of:
  1. Can the angle be stated in one sentence after listening?
  2. Does every body sentence serve the angle?
  3. Does each sentence follow from the one before?
  4. Is anything explained after it was needed?
  5. Does the close pay off the angle without repeating the lede?

**Acceptance:**
- L1, L3, L4, L6, L9 failures at zero on the pass path for at least 80% of fixtures without a revise.
- Median runtime stays at or under 1:30. Nothing over 2:15.
- No added model calls on the pass path. Report the average cost change per episode. Brady decides if it is acceptable.
- L8 never fires.
- Rubric average improves on every one of the five criteria. Send Brady the three biggest improvements and the three weakest results as before/after text so they can be checked by ear.

---

## 8. Out of scope

- Voice model, pacing and Chatterbox settings.
- Titles, thumbnails, retrieval quality.
- A writers' room. If it is built later, the angle and beat step in 4.1–4.3 is where an editor role would plug in.

---

## 9. Decisions for Brady

1. Confirm the trim change in 4.8 (drop whole beats rather than single sentences).
2. Confirm the revise budget in 4.7 (one body-only call on failure), or set it to zero and rely on the prompt alone.
3. Confirm the shape-to-episode-type mapping once Phase 0 reports it.
