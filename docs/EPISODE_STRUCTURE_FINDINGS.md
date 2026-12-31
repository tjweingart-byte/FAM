# Episode structure: Phase 0 findings

2026-12-30, on `Main` at 2ba26b1. The discovery note `docs/EPISODE_STRUCTURE_PLAN.md`
asks for before anything is changed. No code was changed.

**Evidence.** The code; and the 30 scripts "for the ear" (today's writing, §980)
that the three December comparison runs wrote (51239829745, 51407968146,
51420666096), read from their job logs. They came from an evaluation, not from
production: ten questions, asked three times, written by the production writer
without Shakespeare or Mclovin. Nothing was listened to.

> Steps 1 to 3 of section 7 were built the same day, behind `STORY_FRAME` (off), and
> compared on ten questions: PROBLEMS.md §1011.

## 1. The short version

1. **Most of the plan's frame is already here.** Lede, nut graf, body and close;
   the limits in one config; a parser; checks; a close that is always kept; one
   rewrite ahead of the tap; 1.5 s of silence; a store of how far people listen.
2. **The abrupt endings are real, and on browse episodes the trimmer is not the
   main cause.** Something was left out for length in 2 of the 30. By my reading
   about half of the 30 closes stop on a schedule, a price or a side fact:
   "Holiday trading is thin.", "Christmas Day brings Miami.", "Coverage begins at
   6 a.m. Eastern." The explainers land; the news does not.
3. **The writer is doing what it is told.** Its instruction for the close is "a
   last concrete detail, or a next step already scheduled ... no fact or figure
   already said: a close that repeats the lede is a recap"
   (`script_generator.structured_length_blocks`). That forbids the callback this
   plan asks for. It is the first thing to change.
4. **The plan's code checks cannot tell a good close from a bad one.** Six of
   the 30 pass all of them, "trading is thin" and "Coverage begins at 6 a.m."
   among them. "The families in those tents are still waiting." fails. They catch
   faults of form; only the words, the examples and an ear will fix the rest.

## 2. What the plan asks Phase 0 to find

| Asked | Found |
|---|---|
| 1. The prompt | `script_generator.py`: `SYSTEM_PROMPT` (house rules), `ear_rules.note()`, and per episode `structured_length_blocks` (browse), `selected_structure` (search, Go Deeper), `roundup_how` (a topic's top five), `TANDEM_CONTINUE` and `CONTINUE_INSTRUCTIONS`. The close is defined once, in `CLOSE_WHAT` / `the_close`. **Shakespeare is not the writer here**: he is the editor agent who may outline ahead of it. "Shakespeare's prompt" in the plan means the writer's. |
| 2. The format | Browse kinds answer in JSON (`angle, lede, nut_graf, body_points, body, close`), read by `structured_script.StructuredStream`. The tagged form is built (`TaggedStream`) and **off** (`STRUCTURED_FORMAT=json`): it waits for the examples to be rewritten in tags and a paid latency run (§930, P4.2 and P4.6). Search and Go Deeper write prose with blank lines between the parts. |
| 3. The trimmer | Browse: `StructuredStream._paragraph` drops whole paragraphs from the bottom and holds room for the close. Search: `episode_length.keep_close` drops sentences from the bottom and keeps the last one or two. Numbers: `episode_length_config.json`. |
| 4. The checks | `episode_contract.check` is the one place a script's shape is judged ([one-contract]); `ear_rules.check` adds the rhythm. Ahead of the tap a failure asks for one rewrite of the script (`_settle_structure`). At a tap it is only recorded: the words are already being spoken. The score check is `score_guard.py` and is left alone. |
| 5. Types | See section 3. |
| 6. Stored | `episode_quality.py`: one row an episode (`measures.length` holds the parts, trims and violations) and `listens` (furthest second heard, by listener). The report counts leaving before 20 s and hearing 85%. |
| 7. Playlists | Each episode is written alone and shared by everyone under one key ([prefetch-same-key]). The 1.5 s is `pipeline.MAX_TAIL_SILENCE`. No script signs off. |

## 3. Content types, mapped

FAM already picks a story shape per episode (`Brief.structure`), and each shape
already says what to open and land on. Use those keys, not a second list.

| Plan | FAM shape |
|---|---|
| Hard news | `breaking` |
| Markets and stocks | `business`, or `_is_markets_episode` |
| Sports recap / preview | `sports_recap` / `sports_preview` |
| Explainer / general interest | `explainer`, `historical`, `trend`, `profile`, `comparison`, `general` |
| Developing story | `in_progress` (reached only from evidence, never picked) |
| Search answer, Go Deeper | Not a shape: the kinds `search` and `go_deeper`, laid over any shape |
| *Not in the plan* | A topic's daily top five (`roundup`): five stories cannot share one turn. Local news and weather openings, composed in code. |

## 4. Where the plan and FAM disagree

"Signed" means the words are in `docs/journalism_playbook.md`, whose hash the
owner signs; changing that file without a new signature holds Shakespeare.

| Plan | Here | Proposed |
|---|---|---|
| The close calls back to the lede | The writer is told not to repeat it | **Follow the plan.** Callback allowed, recap still not. |
| "What to watch" closes | Signed shapes: "never end on what happens next, a forecast"; the prompt allows a step already scheduled | Allow it only with a date or event the material states |
| Search may close on an open question; "what is not known yet" for a developing story | [endings-do-not-tease], [never-withhold]; a closing question is a contract violation | Keep FAM's rule: unresolved things are said in the body |
| "Bottom line" closes | "The bottom line" is banned and counted as a recap | Give the takeaway, keep the phrase banned |
| TURN beat required in every episode, or the script is rejected | [depth-not-words]: a part with nothing behind it is dropped, because a required slot made the writer invent. 17 of the 30 hold a "but", "yet", "still" or the like | Ask for a turn, record when it is missing, never reject |
| Reject a script with a part missing | [cutoff-guards]: it is heard once and not kept | Keep FAM's |
| Landing line always last | Tiingo's licence credit is the last sentence of a markets episode ([tiingo-credit]) | The landing is last before the credit |
| Close is exactly two sentences, landing 5-12 words | The owner, 12.23: one sentence of six words or fewer in every part. The count is 1-3 | Two sentences, one of them six words or fewer |
| Lede at most 30 words | 40. 18 of 30 are within 30 | Lower to 30 |
| Seven-line plan block before the script | At a tap only the angle (about 35 tokens) stands before the first word ([structured-scripts]). Planning the story first has been tested four times with no clear gain (§437, §527, §530, §988) | Whole block ahead of the tap; at a tap the angle plus the closing type |
| Two rewrites, then ship the best | One, ahead only; a tap cannot unsay | Keep one until its record says two would help |
| Headline-echo check | The writer names the episode *after* the script; browse tiles and C3P0's titles exist before it | Check it ahead of the tap, against whichever title is known |
| Vary openings within a mix | An episode does not know which mix will play it or what played before | Vary across one edition as it is written. `remember_opener` was meant for this and nothing calls it |
| 160 and 180 wpm; the median voice lands on 1:30 | ellie 160. sinco stays near 206: the owner heard it slowed and refused (§973). Budgets still count 150 wpm; tom, filip and arthur now play at an estimated 180-196 | See section 5 |
| Ceiling 360 words | 300 | Keep 300, as the plan says to |
| Editor call on every episode | Impossible at a tap without a wait. A close relative was tried (§988): hook, flow and storytelling did not move, +$0.0041 an episode | Ahead of the tap only, last, and only if a trial shows it helps |
| Skips within 5, 10, 15 s | Positions are sent about every 15 s, so 5 and 10 cannot be told apart | Needs a small client change, iPhone included |

## 5. Length

The 30 scripts have a median of 194 words. At the pace the voices now play that
is about 1:05, not 1:30. The plan's 240-270 words is the right size for 1:30 at
today's pace, but the writer already stops short of the 225 it is given, and
nothing may be padded to reach a number ([duration-ceiling]). So the target is
left alone until the new structure has been heard, then moved by itself.

## 6. The plan's rules against the 30 scripts

| Rule | Held |
|---|---|
| Lede's first sentence at most 20 words / lede at most 30 | 25 / 18 |
| At most one figure in the lede | 24 |
| No banned lede phrase / no banned close phrase | 30 / 29 |
| Nut graf 35-55 words | 18 |
| "But" in the lede or nut graf | 0 |
| Close is exactly two sentences / landing 5-12 words | 16 / 17 |
| Close shares a content word with the lede | 24 |
| No new figure in the landing line | 25 |
| All the close rules together | 6 |
| 240-270 words | 1 |

Sharing a word is too weak to be the anchor check: "He blamed his personal
failings." passes, because the close names Huang as the lede did.

Two ledes did not stand alone: "Jensen Huang said so on a podcast released
Tuesday." and "All four came in December." The second lost its opening to the
score check's "Trail Blazers" fault, fixed in §980; the first is unexplained.

## 7. Proposed order

1. **The close and the lede, in words** (plan Phase 2), behind a switch: the one
   close definition, the writer's prompts, and the closes of the house examples in
   `examples/ear/`, which teach harder than any rule ([examples-lever]).
2. **The checks** (Phase 3) in `episode_contract`: new codes and one phrase
   list. No second checker.
3. **Compare**: ten questions written both ways from one retrieval. The last
   three such runs cost $0.12-0.14 each of model calls, web searches not
   counted. The owner reads and hears pairs; that decides.
4. **Labelled beats and tags** (Phases 1 and 4). Dropping from the bottom is
   already colour, then context, once the beats are written in the plan's order;
   what is new is protecting the turn.
5. **Metrics** (Phase 7): opening and closing type on the quality row, and the
   report split by them.
6. **The editor** (Phase 5), as a trial.
7. **The playbook's wording**, proposed for signature once the new endings win.

## 8. Not verified

- Production's own endings: these 30 are an evaluation's. `tools/script_audit.py`
  on Render would show how often browse and search are trimmed there. For search
  it was common in December (median 243 words written against 225).
- Which closes are weak is one reader's judgement of the text, not a listener's.
- The speeds after §993 are estimates; no voice has been measured since.
