# Body storytelling: Phase 0 findings

2026-12-31, on `Main` at 4a066e8. The report `docs/BODY_STORYTELLING_PLAN.md`
asks for before anything is changed. No code was changed and nothing was spent.

> **Later the same day:** the owner answered decision 1, "Loosen the body only".
> Steps 1 to 3 of section 8 are built behind `BODY_BEATS` (off): PROBLEMS.md §1041.
> Decisions 2 to 5 are open; what was built takes this report's proposal on 4 and 5
> and changes nothing on 2 and 3.

**Evidence.** The code, and 50 scripts in today's writing (`WRITE_FOR_EAR`, on
since 12.24) read from the logs of five December comparison runs (51239829745,
51407968146, 51420666096, 52866014895, 52884281664). They are an evaluation's:
ten questions asked five times, by the production writer without Shakespeare or
Mclovin. The Bengals script is not in the repository or in reach from here; only
the lines the plan quotes were read. Nothing was listened to.

## 1. The short version

1. **The problem is real.** About 3 in 10 body sentences share nothing with the
   one before (a rough count, section 5), and the runs of them read as the plan
   describes.
2. **Part of it is what the writer is told.** Its instruction for the body is
   "Each stands alone, so any paragraph can be cut from the bottom without
   breaking what comes after it" (`structured_length_blocks`). Cutting from the
   bottom only needs a paragraph never to lean on a *later* one. "Each stands
   alone" also forbids leaning on the one before, which is the link this plan wants.
3. **The plan's worked example breaks the rhythm rules adopted on 12.23.** Run
   through today's checks it has seven faults, all of rhythm. Ahead of a tap the
   automatic rewrite would be asked to split it up again. This has to be settled first.
4. **About half of the plan is built**: the angle, a list of points, the checks,
   the one rewrite, stripping of planning text, trimming by whole paragraph.
5. **A tap cannot be rewritten.** The words are already being spoken. Checks and
   rewrite reach only episodes written ahead; at a tap the prompt is all there is.

## 2. What the plan asks Phase 0 to find

| Asked | Found |
|---|---|
| Shakespeare's prompt | The writer's prompt is in `script_generator.py`: `SYSTEM_PROMPT`, `ear_rules.note()`, then per episode `structured_length_blocks` (browse) or `selected_structure` (search, Go Deeper). **In FAM, Shakespeare is a different agent**, who may outline ahead of the writer. "Shakespeare" in the plan means the writer. |
| The four-part frame in code | `episode_contract.check` is the one judge of a script's shape ([one-contract]); numbers in `episode_length_config.json`; `StructuredStream` holds the limits as the script streams. |
| Tagged sections | **Not what runs by default.** Browse kinds answer in JSON (`STRUCTURED_FORMAT=json`); the tagged reader is built and off, waiting for its examples and a paid latency run (§930). Search and Go Deeper write plain prose. |
| TTS payload | The reader hands on only the lede, nut graf, body and close, so a planning field is not spoken. `leaks_structure` is the last gate, added after a scrap of JSON was spoken (§1005). |
| Trimming | Browse drops whole paragraphs from the bottom and keeps the close (`StructuredStream._paragraph`). Search and Go Deeper drop *sentences* from the bottom (`episode_length.keep_close`). |
| Cost, baseline | Writing with its rewrite: **$0.0054-0.0056 an episode** (runs 51420666096 and 52884281664, before the cheaper rewrite of §1012). Research and planning: about $0.005 more, web searches not counted. The logs do not give the writer's tokens; a rewrite is about 1,960 out (§1012). Production's own figures are on /admin, not reachable from here. |

## 3. Episode types against the plan's shapes

FAM has two lists: where an episode is asked from (its kind), and the story shape
the brief picks. The plan's order belongs to the shape.

| FAM shape | Plan's shape |
|---|---|
| `sports_preview` | Preview |
| `sports_recap` | Recap |
| `breaking` | Developing news |
| `business`, or a markets question | Markets / stocks |
| `explainer` | Explainer |
| `historical`, `trend`, `profile`, `comparison`, `general` | **None fits.** They have signed outlines of their own (`general` has none) |
| `in_progress` (a game or event under way) | **None fits.** Neither a preview nor a recap, and must not claim an outcome |

By kind: myFAM, DailyFAM, Trending, Start here and push take the order of their
shape. Search and Go Deeper do too: "why did the Fed raise rates" is not always an
explainer. **A topic's daily top five (`roundup`) fits nothing here**: five stories
cannot be three beats of one angle. Proposed: leave it out.

## 4. Where the plan and FAM disagree

"Signed" means the wording is in the journalism playbook, which only the owner's
signature can change.

| Plan | Here | Proposed |
|---|---|---|
| Linked sentences, as in the worked example (16.7 words a sentence) | Average at most 14, a sentence of 6 or fewer in **every** part ("Keep one per part", 12.23), never three long ones running | **A decision**, section 7 |
| Up to 2 figures a sentence | 1, a score counting as one (`ear_figures`) | Keep 1: stricter, already checked, and the example passes it |
| 3 beats of at most 3 sentences | Paragraphs of up to 5, because sentences got shorter. 19 of the 50 bodies are over 9 sentences | 3 beats of at most 5. The word limits already hold the length |
| A new angle and beats block before the lede | The angle is already first; the points come *after* the nut graf so that nothing else delays the first word | Turn the points into beats **where they are now**. Before the lede they would cost a tap about a second (estimated: ~180 tokens; the angle's 35 take 0.2 s) |
| The example names three players out, and puts Jackson's injury second in the body | [sports-injuries-last], the owner, 12.11: never list injuries; one short sentence near the end, a leading player only | **A decision.** Proposed: a leading player's absence may sit where it explains the matchup; the list stays out |
| Search opens its body on the direct answer | The lede already answers, and a body that says it again is a `repeat` | How it works, an example, the caveat |
| The "which means" test | [depth-not-words]: a slot that must be filled gets something invented in it | Keep the test. A fact with no meaning *in the material* is cut |
| A script failing L1 is sent back to be linked | Same risk: asked for a "because", a writer supplies one | The rewrite may link by order, subject or contrast, or cut. **It never adds a cause the material does not give** |
| Markets end on "what to watch" | No forecasts; Tiingo's credit is the last line | Only a dated event the material states |
| The close pays off the angle | Built as `STORY_FRAME` (§1011), off until compared by ear | Use that; do not build a second one |
| A rewrite of the body only | One rewrite of the faulty sentences in any part, ahead of the tap (§1012) | Keep the one call and add the body's faults. A second call would break the plan's own budget |
| Rewrite can fix order | It edits, splits or cuts sentences; it cannot move them | L2 and "explain before you use" are fixed in the prompt, or counted only |
| L8, planning text reaching the voice blocks the episode | The gate knows JSON and the old field names. Tried here: given `<angle>` or `<beats>` text it takes the tag off and would **say the words** | Teach it the tags, with the test: that text is dropped, the rest of the episode goes on |
| Log the angle and beats | Only whether there was an angle, and how many points | Keep the text on the quality row |

## 5. The plan's checks against 50 scripts of today's writing

A scratch version of each check. "Linked" is generous: any connective, a pronoun
near the start, or a shared word or name.

| Check | Scripts it would fail |
|---|---|
| L1, three unlinked joins running | 7 |
| L3, more than 2 figures in a sentence | 9 (over 1, today's rule: 15) |
| L4, a lede *figure* again in the close (venues not checked) | 3 |
| L9, a body over 9 sentences | 19 |
| L1, L3 and L4 all pass | 34 pass (68%) |
| Those and L9 | 21 pass (42%) |

- L1's hits are nearly all real when read: "The terms were not disclosed. / Boston
  has not lost a game this month. / Christmas Day is Friday." One is false ("The
  stockpile figure was the driver." / "...a rise in US crude inventories"): it
  cannot see that two words mean the same thing.
- **Did the short sentences cause it? Not shown.** On 30 questions written both
  ways, 24% of joins were unlinked before and 30% after: +6 points, 95% interval
  -3 to +16. It leans that way and could be chance.
- **The worked example passes** L1, L3, L4 and L9 (as two beats). Today's contract
  gives it one `ear_average`, four `ear_short` and two `ear_run`.
- L2, L5, L6 and L7 were not measured. L2 needs to know what a sentence is about; a
  capitalised-word guess will be rough, so it should only count.

## 6. What to expect

- Planning the story before the draft has been tested four times here with no
  clear gain (§437, §527, §530, §988). Those were **separate** outlines or
  pitches. Beats made by the writer in its own answer were not tested, so this is not
  ruled out, but the prompt and the examples are the likelier lever ([examples-lever]).
- **12 to 15 fixtures cannot show that all five rubric scores improved.** At 50
  questions these comparisons could see about 0.15 of a point (§530); at 15 it is
  about twice that. The rubric can catch a collapse. Listening decides.
- Cost: the beats add about 180 output tokens, under $0.0001 an episode. More
  scripts failing a check means more rewrites, at about $0.001 each. Both estimated.

## 7. Decisions

The plan names Brady; decisions 1 and 2 change something the owner settled.

1. **Rhythm against flow.** Proposed: keep the 24-word limit, one figure and the
   short sentence in the lede, nut graf and close; in the **body** drop the forced
   short sentence and the limit on three long ones running, and let the episode
   average rise from 14 to about 17. The plan's example then needs only a short
   sentence in each of the other three parts.
2. **Injuries**: may a leading player's absence sit in the matchup beat?
3. **Trimming (4.8)**: browse already does it. Yes or no is only for search and Go
   Deeper, where a whole beat dropped may leave the episode shorter than the time
   the listener picked.
4. **The rewrite (4.7)**: keep today's one call, ahead of the tap only, with the
   body's faults added.
5. **The mapping**: leave out the top five, and keep the signed outlines where no
   shape fits.

## 8. Proposed order

1. **Prompt and examples**, behind `BODY_BEATS` (off): the "stands alone" line
   replaced by "may lean on what came before it, never on what comes after"; points
   become beats; the sentence rules that are new; three examples rewritten to match.
   Tag stripping and its test.
2. **Checks** as new codes in `episode_contract`, with a phrase file, not a second
   checker. The Bengals script as the failing fixture, the rewrite as the passing one.
3. **Rewrite**: the new codes, and the rule against invented causes.
4. **Compare** ten questions written both ways from one retrieval, as §1011 did:
   about $0.15 of model calls, web searches not counted. Pairs to read and hear.
   The 15-fixture rubric is about $1.60 more at §629's price a grade (estimated).

**Needed for fixture 1:** the full Bengals script and, if it can be had, what it was
written from. "In his place" and "the Bengals are favored" can only be checked
against that.

## 9. Not verified

- How production's own scripts score, or which switches are set there: Render's
  settings are not in the repository.
- Whether the Bengals episode was written ahead or at a tap.
- The link count is a word match, and one reader read its hits.
