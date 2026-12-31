# FAM episode structure: implementation plan

Status: ready for implementation in Claude Code
Date: 2026-12-30
Scope: how every FAM episode opens, holds attention, and ends. Covers Shakespeare's prompt, the script format, the trimmer, validators, an editor pass, and metrics.

## How to use this file

This plan was written without access to the repo. File names, function names and constants below are descriptions, not paths.

1. Start with Phase 0 (discovery) and report what you find before changing anything.
2. Where the repo already has a constant or a format for something named here, keep the repo's version and note the difference.
3. Every rule carries a "Why". Do not drop or soften a rule without flagging it, because the reasons are what stop these rules from being silently reverted later.
4. Work in a new branch. Keep the score check in its own separate branch, as already decided.

## The problem and the root cause

Two symptoms: episodes end abruptly, and intros do not feel like a real introduction to the topic.

Both come from the same cause. Scripts are built as a list of facts ("and, and, and") instead of one story with a promise, a turn and a payoff. Two mechanical causes make it worse:

- The close is written to follow the last body sentence. When the trimmer drops body sentences, the close lands on a detail that no longer exists or no longer matters.
- The lede restates the headline or warms up, so the first seconds carry no news.

The fix is structural: the lede makes a promise, the body delivers it in cut-safe pieces, and the close pays off the lede, not the last body sentence.

## Decisions already made (do not change)

- Four-part frame: lede, nut graf, body, close.
- Concise first. Target 1:30, cap 2:15, for every episode type including Search and Go Deeper.
- When a script runs long, drop body sentences and always say the close.
- Figures are written as digits in scripts and spoken as words by the voice.
- Structured scripts use tagged sections, not JSON.
- End-of-episode silence is 1.5 seconds.
- The title is the headline and must preview the episode.
- Voice pacing: Ellie 160 wpm, Sinco 180 wpm, length set so the median voice hits 1:30.

## Target structure

Budgets assume the median pace of 170 wpm, so 1:30 is about 255 words.

| Part | Sentences | Words | Job |
|---|---|---|---|
| Lede | 1-2 | 15-30 | The news, the stakes, or the direct answer. Makes sense with no card. |
| Nut graf | 2-3 | 35-55 | Why it matters and what the listener is about to get. First "but" appears here. |
| Body | 2-4 beats, 4-8 sentences | 130-170 | The explanation, in labeled, cut-safe beats. |
| Close | 2 | 20-35 | A cue sentence, then a short landing line that pays off the lede. |

- Target total: 240-270 words.
- Hard ceiling: 360 words, so the slowest voice (160 wpm) stays under 2:15. If the repo already defines a ceiling, keep it.
- Extra length goes only into the body. The lede and close never grow.

Why: a 10-second warm-up on a 90-second episode is proportionally a 2-minute intro on a 20-minute podcast, and platform data shows long intros shed listeners. The ending carries the most weight in how an episode is remembered, so it gets a fixed, protected slot.

## Rules for each part

### Lede

1. Sentence one states the news, the stakes, or the answer. No greeting, no "today we're talking about".
2. It must stand alone. A playlist listener never saw the card.
3. It must not reuse the headline's wording. Headline says what; lede says what plus why it matters or what is newest.
4. First sentence is 20 words or fewer, subject then verb early, no dependent-clause opener.
5. At most one figure, rounded.
6. No unknown name without a role ("a Texas judge", not a bare surname).
7. Search and Go Deeper: the answer goes in sentence one, always. Go Deeper links to the parent topic in one clause at most.

Why: the ear gets one pass. Anything not understood immediately is lost, and curiosity needs a concrete fact that implies a missing piece, not a vague question.

### Nut graf

1. Says why this matters to the listener.
2. Signals what they will get ("Here's what changed, and what it means for your mortgage").
3. Test: someone who stopped listening here would still know the story.

### Body

1. Written as beats of 1-3 sentences, each labeled, in this order:
   - CORE: the essential why.
   - TURN: the "but" or "therefore". Required in every episode.
   - CONTEXT: background that helps.
   - COLOR: the vivid detail or example.
2. No beat starts with "this", "that", "it" or "they" pointing at an earlier beat. Each beat names its subject.
3. One idea per sentence. Subject, verb, object. Active voice.
4. Attribution before the claim ("The Labor Department says..."), never after.
5. At most one figure per sentence, rounded, with what it means.
6. One sentence in the episode carries a single hard, concrete fact on its own.
7. Sentences connect with spoken connectors: but, so, that's because, which means. Never Moreover, Furthermore, Additionally.
8. Vary sentence length. No sentence over 25 words. No semicolons, no parentheses.
9. Contractions throughout.

Why: labeled, self-contained beats are what make trimming safe. Spoken connectors and a repeated key noun are what make TTS sound like one story instead of separate sentences, because the voice cannot supply that link by itself.

### Close

1. Exactly two sentences: a cue sentence, then a landing line.
2. The cue sentence tells the ear the end is coming and carries the value: a forward look, the takeaway, or a final resonant fact.
3. The landing line is 5-12 words, declarative, and ends on a strong noun or verb. Not a preposition, a figure, or "he said".
4. The close refers back to the lede's key noun or promise. It must make sense with every CONTEXT and COLOR beat removed.
5. No new facts in the landing line. No recap of the episode. No goodbye, no "thanks for listening".
6. Vary the cue wording. Do not start every close with "The bottom line".

Why: listeners detect an ending mainly from the words, and TTS does not reliably drop its pitch on the last sentence. So the script has to signal the end. Anchoring to the lede means the close survives any trim.

### Opening and closing menu by content type

Shakespeare picks one opening type and one closing type from this menu and records both.

| Content type | Openings | Closings |
|---|---|---|
| Hard news | Straight news; stakes | What to watch; telling fact |
| Markets and stocks | Tension; one number; stakes | What to watch (date or data); bottom line for the listener |
| Sports recap | The moment; result plus significance (score by sentence two) | Callback; what it means for the season; next game |
| Sports preview | Stakes | What to watch (matchup, time) |
| Explainer / general interest | Surprising fact; delayed lede (one sentence of delay); a real question | So-what; callback; telling fact |
| Search answer | Direct answer | Direct takeaway; earned open question |
| Go Deeper | Direct answer | Direct takeaway; optional next question |
| Developing story | Straight news, newest fact first | What is not known yet and when it will be |

Map FAM's existing episode types and categories onto these content types in Phase 0.

## Banned phrases

Hard ban in the lede: Welcome back, Welcome to, Hey there, Today we're talking about, In today's episode, In this brief, Let's dive in, Let's take a look, Have you ever wondered, In a world where, Buckle up, Picture this, Great question, "So" as the first word, Breaking news (unless the story is minutes old).

Hard ban in the close: Only time will tell, Time will tell, It remains to be seen, We'll have to wait and see, Stay tuned, That's all for now, Thanks for listening, Until next time, In conclusion, In summary, Ultimately, At the end of the day, One thing is for sure, One thing is clear, The future looks bright, "for now" as the final words.

Flag for rewrite anywhere: delve, crucial, pivotal, landscape, navigate, underscore, testament, tapestry, realm, intricate, showcase, foster, elevate, paramount, It's important to note, It's worth noting, Notably, Moreover, Furthermore, Additionally, In the ever-evolving world of, game-changer, sent shockwaves, It's not just X it's Y.

Keep these lists in one config file so they can grow without a prompt change.

## Implementation phases

### Phase 0: Discovery (no code changes)

Find and report:

1. Where Shakespeare's prompt lives and how it is assembled per episode type.
2. The current tagged-section script format and its parser.
3. The trimming code that drops body sentences, and where length limits are defined.
4. Any existing validators or the score check, and where they run in the pipeline.
5. How episode type and category are represented, and a proposed mapping to the content types above.
6. Where episode metadata is stored and what playback events are already logged.
7. How playlist and mix playback sequences episodes and inserts silence.

Deliver a short findings note and a list of anything in this plan that conflicts with the code.

### Phase 1: Script format

Extend the tagged-section format so each script carries a plan block and labeled beats. Adapt the tag names to the existing format. Example shape:

```
<plan>
focus: [who] does [what] because [why], but [complication]
abt: [setup] AND [setup], BUT [complication], THEREFORE [consequence]
content_type: markets
opening_type: tension
closing_type: what_to_watch
anchor: the Fed
hard_fact: the single concrete fact that gets its own sentence
</plan>
<lede>...</lede>
<nut>...</nut>
<body>
<beat type="core">...</beat>
<beat type="turn">...</beat>
<beat type="context">...</beat>
<beat type="color">...</beat>
</body>
<close>
<cue>...</cue>
<landing>...</landing>
</close>
```

- The plan block is never sent to the voice.
- The parser rejects a script with a missing lede, nut, turn beat, cue or landing.
- Store content_type, opening_type, closing_type and anchor in episode metadata.

Why: the plan forces one through-line before drafting, at almost no token cost because it is produced in the same call as the script.

### Phase 2: Shakespeare's prompt

Add the rules from "Rules for each part", the menu, and the banned lists to the prompt. Put the same limits in code (Phase 3), as already decided. Core instructions to include, adapted to the existing prompt style:

```
Write for one listener on the go, the way a well-informed friend would say it out loud. Use contractions.

Before the script, fill in the plan block. Every beat must serve the focus sentence.

LEDE: Sentence one states the news, the stakes, or the answer. It must make sense to someone who never saw the headline, and it must not reuse the headline's wording. 20 words or fewer. For a search or follow-up question, answer it in sentence one.

NUT: Say why it matters and what the listener is about to get.

BODY: Write 2 to 4 beats in this order: core, turn, context, color. The turn beat is required. Each beat names its own subject and never opens with "this", "that", "it" or "they". One idea per sentence. Attribution before the claim. At most one figure per sentence, as digits, rounded. Connect sentences with "but", "so", "that's because", "which means".

CLOSE: Two sentences. The cue sentence signals the end and gives the forward look, the takeaway, or one last resonant fact. The landing line is 5 to 12 words, ends on a strong noun or verb, and refers back to the anchor from the lede. No new facts in the landing line, no recap, no goodbye. The close must still make sense if the context and color beats are cut.

Pick the opening type and closing type from the menu for this content type. Do not use any banned phrase.
```

Add three or four short before/after pairs as examples, one per major content type. Label them as illustrations and tell the model to vary from them, so they are not copied.

Illustrative pairs:

- Markets lede. Before: "The S&P 500 closed at 5,214.08, down 1.2 percent, while the Nasdaq fell 1.8 percent." After: "Tech stocks dragged the market to its worst day in a month, and the trigger wasn't earnings. It was one line from the Fed chair."
- News close. Before: "The administration is reviewing its options. Only time will tell what happens next." After: "What to watch: a new plan is expected within weeks. Until then, 40 million borrowers are back where they started."
- Go Deeper lede. Before: "Great question! In our earlier episode about the Fed, we discussed interest rates." After: "If you're shopping for a mortgage, the Fed's pause means rates probably won't fall much before summer."

### Phase 3: Deterministic validators (code, no model calls)

Run on every script before voice generation. Each check returns pass or fail with the offending text.

Lede:
- First sentence 20 words or fewer; lede 30 words or fewer.
- No banned lede phrase. First word is not "So".
- Headline echo: fail if the first sentence shares any 3-word sequence with the title, or more than 60% of the title's content words. Treat both thresholds as starting values to tune.
- At most one figure.

Body:
- A turn beat exists.
- No beat opens with this, that, it, they, these, those.
- No sentence over 25 words. No semicolons or parentheses.
- At most one figure per sentence.
- Flagged words counted and reported.

Close:
- Exactly two sentences.
- Landing line 5-12 words; last word is not a preposition, a figure, or said/says.
- No banned close phrase.
- Anchor check: the close contains the anchor from the plan, or a listed variant of it.
- No figure in the landing line that does not appear earlier in the script (new-information check).

Whole script:
- Word count within target and under the ceiling.
- Report the ratio of "but" to "and" (times 100) as a drift metric only. Do not gate on it.

On failure: send only the failing part back for a rewrite (Phase 5), up to two attempts. If it still fails, ship the best-scoring version and log the failure. Never block an episode from being generated.

### Phase 4: Beat-aware trimming

Replace sentence-dropping with beat-dropping:

1. Cut order: COLOR, then CONTEXT, then trailing sentences of CORE.
2. Never cut the lede, the nut graf, the TURN beat, or the close.
3. After any cut, rerun the close validators. Because the close is anchored to the lede, it should pass unchanged.
4. If the script is still over the ceiling after all allowed cuts, log it and regenerate with a tighter budget rather than cutting the close.
5. Add a test that removes each droppable beat in turn and confirms the remaining script has no dangling opener and a passing close.

Why: this is the direct fix for abrupt endings. The existing rule "drop body sentences and always say the close" stays; this makes it safe.

### Phase 5: Editor pass (the first seat in the writers' room)

One model call per episode, after the validators. It sees the title, the plan and the full script. It scores, and rewrites only the lede and the close.

Rubric: write the reasoning first, then the score. 0, 1 or 2 per item.

Opening (12 points, ship at 9 or more, no zero on starred items):
1. *Stands alone: names the topic and delivers news, stakes or the answer without the card.
2. *No greeting, warm-up or headline echo.
3. Concrete: a specific fact, figure, name with role, or moment.
4. Ear-friendly: short, subject and verb early.
5. Promise: opens a specific gap or says why it matters, and the nut says what the listener gets.
6. Fit: opening type suits the content type, and the body delivers what the lede promised.

Closing (12 points, ship at 9 or more, no zero on starred items):
1. *Signalled: the cue sentence tells the ear the end is coming.
2. *No banned phrase, no new information in the landing line.
3. Anchored to the lede's key noun or promise.
4. Landing line is short, declarative, ends on a strong word.
5. Value: forward look, takeaway, callback or resonant fact, not a recap.
6. Playlist-safe: no goodbye; works whether or not another episode follows.

Rules for the editor:
- It edits, it does not regenerate. The nut and body are left alone.
- Rewrites go back through the Phase 3 validators.
- Put the pass behind a config flag with a sample rate, so cost can be reduced later by running it only on validator failures or on a sample.

Why: the product FAM uses as its voice reference pairs a writers' room with generation, and multi-agent script systems have beaten single-prompt generation in published tests. A narrow editor adds that benefit while keeping token spend small and the voice consistent.

Later seats, not in this build: an ear editor for TTS rendering issues and a promise-and-fact checker.

### Phase 6: Playlist and hand-off

1. No spoken sign-off in any script. Any "next up" bridge is generated by the app, never written into a script.
2. Keep the 1.5-second end silence.
3. When generating an episode for a mix, pass in the opening type and cue wording of the previous episode and ask Shakespeare to choose a different one where the menu allows.

Why: back-to-back goodbyes sound like a broken loop, and three identical opening shapes in a row sound formulaic.

### Phase 7: Metrics

1. Log per episode: content_type, opening_type, closing_type, validator results, rubric scores, beats trimmed, final word count.
2. Log per play: whether it was skipped within 5, 10 or 15 seconds, completion, and whether a Go Deeper followed.
3. Build one report: completion and early-skip rate by opening type and by closing type.

Why: published industry figures on early drop-off are mostly unverifiable. FAM's own curve is the only reliable guide to which openings and closings work for its listeners.

### Phase 8: Tests and rollout

1. Unit tests for every validator, with a passing and a failing fixture each.
2. Trimming test from Phase 4.
3. A fixture set of 20 real past scripts across content types, including known bad ones (the mid-sentence ending, generic openers). Run old and new pipelines and save a side-by-side report.
4. Ship behind a flag. Listen to 10 rendered episodes in each voice before turning it on for everyone.
5. After launch, a weekly listen-back of 10 random episodes, with failures turned into new validator rules or banned phrases.

## Acceptance criteria

- Every generated script has a plan block, a turn beat, and a two-sentence close.
- No shipped episode contains a banned lede or close phrase.
- Removing any droppable beat leaves a script that passes all validators.
- No episode ends on a body sentence. The landing line is always the last thing said.
- On the 20-script fixture set, opening and closing rubric scores average 9 or more.
- Median length stays at about 1:30 and nothing exceeds 2:15.

## Open decisions for Brady

1. Sonic sting between episodes: a sub-2-second FAM sound before the silence would mark "story over" without words. Needs an audio asset and an A/B test against silence alone. Not in this build unless approved.
2. Editor pass coverage: every episode, or validator failures plus a sample. Every episode is recommended until the metrics show where it is needed.
3. Go Deeper invite in the close: the research supports ending some episodes on one specific unanswered question, only after the main story is resolved, roughly one episode in three or four, and never on tragedy. Decide whether the script says it or the UI surfaces it.
4. Existing kept episodes: decide whether to rescore them with the new validators and retire or regenerate the failures.

## Research basis

Main sources behind the rules, from the deep-dive report:

- NPR Training, how to write a newscast spot: https://training.npr.org/2020/03/13/the-haiku-of-radio-journalism-how-to-write-a-newscast-spot/
- NPR Training, from print to radio storytelling: https://www.npr.org/sections/npr-training/2025/05/30/g-s1-65814/the-journey-from-print-to-radio-storytelling-a-guide-for-navigating-a-new-landscape
- NPR Training, story structure in 4 drawings: https://www.npr.org/sections/npr-training/2025/05/29/g-s1-66327/understanding-story-structure-in-4-drawings
- Alex Chadwick on radio writing (Transom): https://transom.org/2015/alex-chadwick/
- Transom, "Fill Your Pockets with Endings": https://transom.org/2025/fill-your-pockets-with-endings/
- Mervin Block, top tips: https://mervinblock.com/top-tips-of-the-trade/
- BBC News Styleguide: https://www.peteburns.com/downloads/BBC%20news%20styleguide.pdf
- Spotify for Creators, understanding episode performance: https://creators.spotify.com/resources/understanding-your-episode-performance
- Radio news pace and recall (Rodero study summary): https://journalistsresource.org/media/radio-news-pace-words/
- Zeigarnik and Ovsiankina meta-analysis: https://www.nature.com/articles/s41599-025-05000-w
- PodAgent multi-agent podcast generation: https://arxiv.org/abs/2503.00455
- ElevenLabs text-to-speech best practices: https://elevenlabs.io/docs/overview/capabilities/text-to-speech/best-practices

Limits to keep in mind: most opening and ending guidance is practitioner consensus, not controlled experiment; the psychology findings are applied by analogy; TTS advice comes from other engines and needs checking against FAM's voice. That is why Phase 7 measures results on FAM's own listeners.
