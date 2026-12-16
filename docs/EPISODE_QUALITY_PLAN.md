# Episode quality: audit and fix plan (the 12.15.26 packet)

**For:** a new Claude Code branch on `tjweingart-byte/FAM`. Commit this file as
`docs/EPISODE_QUALITY_PLAN.md`, then start the session with the prompt in
section 9. Delete the file when the last phase ships.

**Audited:** `Main` at `79ec30c` (PR #540, 2026-12-15), read in full along the
script-to-voice path, plus the two screenshots in the 12.15.26 packet ("Where
the Indoor Christmas Tree Began").

**Every line number below is at that commit.** Re-find by the quoted text if
`Main` has moved.

**Revised twice the same evening** with production's `length_report`,
`length_calibrate`, the `/admin` error counts and their detail rows, the
deployed settings and the owner's decisions. What the data changed is in
sections 1a and 1b; the decisions are in section 7. **Section 1b corrects
the first draft on the mid-word ending** and adds a defect it missed.

---

## 1. What this audit could and could not see

| Seen | Not seen |
|---|---|
| The whole writer, reader, length, pronunciation, spoken-text, assembly, pipeline and Chatterbox path in code | Production scripts, logs, quality rows, `/admin` errors, kept audio |
| The two reported episodes' captions | Any audio (nothing was listened to) |
| Local runs of `_ScriptReader`, `speakable` and the examples (no key, no GPU) | A paid writer run, a GPU, the RunPod worker |

**A note on names.** In the repo "Shakespeare" is the editor that outlines
a story (`agents/editor.py`), and he runs only where the agents are
switched on. The scripts themselves are written by "the writer"
(`script_generator.py`) and read by `_ScriptReader`. This plan is about the
writer, its reader and the voice; Shakespeare's outline appears in 5.1 as
one more structural input.

So: every defect below marked **reproduced** was reproduced by running the
repo's own code on this commit. How *often* each happens in production is not
known from here. Phase 0 builds the read-only scanner that answers that, and it
is the "audit of the episodes" this document could not do itself.

---

## 1a. What production says (12.15.26, pasted by the owner)

**Speaking rate, measured** (`tools/length_calibrate.py`; configured 150):

| Voice | wpm (median) | p10-p90 | A 1:30 holds | A median search script (243 words) takes |
|---|---|---|---|---|
| ellie-scottish | 131 | 112-149 | 197 words | 1:51 - cut by the clock every time |
| tom-south-african | 161 | 151-180 | 242 | 1:30 - the last sentence is a coin toss |
| filip-english | 162 | 146-177 | 243 | 1:30 - the same |
| arthur-english | 175 | 160-189 | 263 | 1:23 |
| reference_3 | 186 | 168-202 | 279 | 1:18 |
| sinco-aussie | 206 | 186-227 | 309 | 1:11 |
| all voices | 171 | | 256 | |

The fastest voice says 57% more words a minute than the slowest. One
script, one clock and six paces cannot all land.

**What it settles.**
- The 150 wpm everything is budgeted on matches none of the six voices,
  and the spread between them matters more than the average.
- The word valve (322 words for a 1:30) can only be reached inside the
  clock by sinco-aussie. It is a real defect and a rare one; section 1b
  shows it was not what ended the Christmas tree episode.
- A median search script does not fit 1:30 in the slowest voice at all, and
  only just fits in two more. "Stopped at its length before the script's
  end" was recorded **52 times in 7 days**, against about 25 searches
  written a week (50 in the 14-day report); the count includes kept scripts
  voiced again in another voice.
- Search lands on the clock almost every time: duration median 1:30, p90
  1:32, words median 243.5 against a budget of 225.

**The deployed settings.** `EDITOR_TANDEM=1` and `AGENTS=1` are set; every
other switch named in this plan is unset, so at its default (writer Haiku,
effort `low`, structured scripts on, top-ups off, `VOICE_SHAPE` off,
`TARGET_WPM` 150). So **a search episode in production is two writer calls**:
the first opens, and when Shakespeare's plan arrives the second writes the
rest (`_stream_tandem`, `TANDEM_CONTINUE`). The "tandem second call" row of
5.3 is the main search path, not an edge.

**New from the error counts (7 days / last 24 hours):**

| Notice | 7 d | 24 h | Reading |
|---|---|---|---|
| script well under its length | 80 | 38 | Two length systems disagreeing: see 1b. (P0.3, P4.7) |
| stopped at its length before the script's end | 52 | 5 | Finding 4, measured. (P3) |
| the score check removed a sentence | 52 | 2 | As frequent as the clock cut. Its own packet: `FAM_Score_Check_Packet_12.15.26.md`. |
| ended without its closing lines | 51 | 3 | A writer that stopped with no title or NEXT line. Cause unknown until the rows' detail is read. (P0.4) |
| the voice fell behind | 31 | 11 | Playback stalls. A capacity matter, outside this plan, but it is part of what a listener calls quality. |
| the writer named a section the reader does not know | 3 | 3 | Not a naming problem: the reader lost its place in the JSON. See 1b. (P1.7) |
| the episode ended without its close / continued at the tap | 2 / 2 | 2 / 2 | The same morning as the row above. |

**From the length report** (small counts, read as direction only):
- Structured myFAM episodes (5, none revised ahead): the frame held in 20%,
  and the median had **no body paragraph spoken**.
- Structured DailyFAM episodes (4, written ahead): the frame held in all,
  but 75% needed the one revision to get there; §882's bar was under 20%.
- The silence after the last sentence is a median of 4.8 to 6 s on browse
  episodes and 3.3 s on search. Most episodes end on five seconds of
  nothing. (P5.4)
- 11% of DailyFAM and 14% of Start here episodes ran past 2:15. The report
  cannot say whether those rows were written before §882's cap. (P0.3)

---

## 1b. What the detail rows showed (12.15.26, second paste)

**1. The mid-word ending was not the valve.** The "stopped at its length"
row for the Christmas tree question (Dec 15, 4:17 PM) reads `last said:
"Historians don't ...`. That notice is only written when a sentence *after*
the last one said did not fit, so the fragment was followed by more script.
The valve's tail is always the last thing in a script. The first draft's
explanation is wrong for this episode; the valve defect itself stands
(A.1) and P1.1 still fixes it.

What does put a mid-word fragment in the middle of a script: **the
one-sentence rewrite** (`ScriptGenerator._repair`, `:5681`). When Mclovin
fails a sentence the writer is asked to rewrite it with `max_tokens=300`,
no effort setting, and no look at how the call ended. If the reply stops at
its ceiling it stops mid-word, `clean_for_speech` passes it, `recheck`
passes it, and it is spoken in place. "Historians don't agree on who
first..." is exactly the kind of sentence a grounding check sends back.
The owner confirms `SUPERVISOR` and `EDITOR_AGENT` are both set in
production, so this path is live on every search. The call sets neither an
effort nor `thinking` (the repo's own `evidence_digest.py` has to turn
thinking off by hand, `:311`), so a 300-token ceiling shared with thinking
is the likely way it was cut. To see it: Mclovin's record for that episode
(the checker's `repaired` list, kept by `supervisor_training.note`) holds
the rewrite as it was spoken.

**2. A quotation mark the writer did not escape breaks a structured
episode. Reproduced.** The three "section the reader does not know" rows
name `{`, `,`, `],` and `lede_check`. Three of those are JSON punctuation:
the reader was no longer inside the string it thought it was in. Run on
this commit (`StructuredStream`, a six-section script, fed in slices):

| What the writer wrote inside a string | What was spoken |
|---|---|
| `called the stretch "concerning" in a radio interview` | "called the stretch. in a radio interview" - the quoted word is deleted and the sentence broken, with nothing recorded |
| `said "not today" to reporters.` (in the lede) | "left the field and said." - the rest of the sentence is gone |
| `The line moved to 3" on the spread.` (one stray mark) | the body stops there, then **`],. :.` is handed to the voice as a sentence**; no close; no title |
| `said "we are not good enough right now.` (never closed) | twenty words of a 130-word script, then `,. : [.` to the voice; unknown section `],`; no close; no title |

That one cause produces four of the notices in 1a at once, and their
timestamps agree to the minute (Bengals 8:08 AM, Boeing 11:13 PM): "named a
section the reader does not know", "ended without its close", "continued
at the tap", and "ended without its closing lines" (the object never
closes, so the title and NEXT lines never reach the reader). It is the best
explanation yet for §903's episode that stopped at 0:20, and for "the
median structured myFAM episode had no body spoken". News and sport quote
people in most scripts, and the house rules ask for exact quotes.
`lede_check` is a different, harmless thing: a field of the writer's own.

**3. "Script well under its length" is two length systems disagreeing.**
The rows read "176 of about 310 words", "163 of about 330", "214 of about
330". Those budgets are the *planner's* (hook + beats + close, up to its
337-word ceiling), written before §882. The structured writer is told
"about 225 words is normal... when in doubt, shorter" and is handed the
planner's five or six beats as candidates. So it either covers six points
in a body meant for three, or drops half of what the editor chose. Both
read as uneven. The planner is still planning 2:10 episodes for a writer
held to 1:30. (P4.7)

**4. "Ended without its closing lines", 51 in 7 days,** is partly item 2.
The rest are searches (the chess question, "What is Reid Moriarty known
for") whose writer ended with none of the five lines. With
`EDITOR_TANDEM=1` the likely place is the second call, which is asked to
"write the rest" and seems to stop at the script. Not confirmed: the
scanner (P0.1) splits these by path.

---

## 2. The findings in one page

1. **The leaked "SAY: Sélestat = say-lay-STAH" line is a parser gap, reproduced.**
   Only the exact form `<<SAY: Name = respelling>>` is recognised
   (`pronunciation.py:67`). Other forms are either spoken, captioned and
   cached, or (finding 2) take the rest of the episode with them. The voice
   was handed `S A Y: Sélestat = say-lay-S T A H`.
2. **A malformed `<<` marker in the middle of a script silently deletes the
   rest of the episode, reproduced.** It is a second, unreported cause of
   "the episode just stopped". (`script_generator.py:3435`, `:3744`.)
3. **Two places can speak half a sentence.** The word valve speaks the
   half-written sentence it stopped on (reproduced; three call sites,
   `script_generator.py:5402-5412`, `:5507-5520`, `:5790-5794`), and the
   one-sentence rewrite accepts a reply cut off at its token ceiling
   (`:5681`). Production's own notice rules the valve out for the "who first
   dec" episode and points at the rewrite (1b).
4. **On search and Go Deeper the ending is the part most likely to be lost.**
   The valve sits at 143% of the word budget, the clock at 100% of the time,
   and nothing reserves room for the close.
5. **Every length rests on one speaking rate, 150 wpm, and the six voices
   measure 131 to 206** (section 1a). The number is kept in two settings and
   was set before the voice's feeling was raised to 0.7 / 0.35, which
   Chatterbox's own README says tends to speed speech up.
6. **The writer is given two theories of structure in one call**, and the
   twelve house examples it is told to match break the structure rules it is
   given: 32% of their sentences are over the 25-word limit, none has the
   four-part frame, 27% hang on a dash, colon or semicolon the voice flattens
   to a comma.
7. **There are six writer contracts, not one** (search prose, browse JSON,
   top five, the tandem second call, the continuation, the top-up), each with
   its own wording of the rules and its own enforcement. In production a
   search is already two of them stitched together.
8. **The text handed to Chatterbox still has holes**: `48,712.35`, `Dec. 12`,
   `100m`, `€4.5bn`, `St. Louis`, `4.25%-4.50%` all reach the voice wrong.
9. **The structure is inaudible.** Lede, nut graf, body and close are voiced
   with the same 0.12 s gap and can share one synthesis call across a section
   boundary.
10. **A quotation mark breaks a structured episode** (1b, reproduced): a
    quoted word is silently deleted, and one stray mark ends the episode
    and sends JSON punctuation to the voice.

Phases 1-2 are small, code-only and server-side: no prompt change, no worker
rebuild (P2.4 is one check run on the worker), no paid run. They stop both
reported defects. Phases 3-5 are where
structure, consistency and writing quality are won, and they need the owner's
decisions listed in section 7.

---

## 3. The two reported episodes, traced

### 3.1 "SAY: Sélestat = say-lay-STAH" on screen and in the voice

**What the screenshot shows.** One caption unit holds the SAY line, a blank
line, then "Strasbourg Cathedral raised a tree in 1539." A blank line inside
one caption means plain prose (the JSON reader collapses whitespace,
`structured_script.py:430`, `:446`), so this was a search, a Go Deeper or a
legacy-length episode.

**Why it leaked.** Since §270 the writer is asked for each SAY line "on its
own line immediately before the first sentence that says it"
(`script_generator.py:2826-2838`). The reader takes a line out only when
`pronunciation.SAY_MARKER` matches, and that pattern requires `<<`, `=` and
`>>` exactly. Run on this commit (`_ScriptReader`, fed in 48-character slices):

| What the writer wrote | Spoken? | Learned? | Rest of the episode |
|---|---|---|---|
| `<<SAY: Sélestat = say-lay-STAH>>` | no | yes | spoken |
| `SAY: Sélestat = say-lay-STAH` | **yes** | no | spoken |
| `**SAY: Sélestat = say-lay-STAH**` | **yes** | no | spoken |
| `<SAY: Sélestat = say-lay-STAH>` | **yes** | no | spoken |
| `[SAY: Sélestat = say-lay-STAH]` | no (removed as a stage direction) | no | spoken |
| `<<SAY: Sélestat: say-lay-STAH>>` | no | no | **deleted** |
| `<<SAY: Sélestat (say-lay-STAH)>>` | no | no | **deleted** |
| `<<SAY: Sélestat = say-lay-STAH>` | no | no | **deleted** |

A SAY line has no full stop, so the sentence splitter joins it to the next
sentence, and `clean_for_speech` collapses spaces and tabs but not newlines
(`:3750`). That is the caption in the screenshot exactly.

**What the voice was handed** (`speakable(respell(...))`, run here):
`'S A Y: Sélestat = say-lay-S T A H\n\nStrasbourg Cathedral raised a tree in fifteen thirty-nine.'`
- capitals are spelled as letters, which is why it sounded like nothing a
person would say.

**The second half of the same bug (rows 6-8).** `_feed_text` holds back
everything from the first `<<` (`:3435`). A `<<` that never becomes a
recognised marker is held to the end, and `clean_for_speech` then removes
everything from it onward (`re.sub(r"<<.*$", ...)`, `:3744`). In the run
above, two sentences were spoken out of six and the title was still read.
The only trace is the general "script well under its length" notice (when
under 70% of budget), which does not say why. On a browse tile §903's "no
close" continuation would paper over it; on a search nothing acts unless
under half the selected length was said. **This is a live candidate for episodes that "cut off
abruptly", and it has never been named in PROBLEMS.md.**

Two smaller things the same episode shows:
- The SAY line was written for a name the script then never says ("A 1521
  town record..."). The writer avoided the hard name it had just respelled.
- A leaked line is stored with the script, so everyone who plays that kept
  episode for its week hears it. Fixing the reader does not fix kept rows
  (P1.5).

### 3.2 "Ended at exactly 1:30, mid-sentence"

**What the screenshot shows.** The last caption is `Historians don't agree on
who first dec`. Captions are whole sentences from the script, never revealed
word by word (`ios/FAM/FAM/Views/PlayerParts.swift`, `spokenLines`), so that
fragment was handed to the voice as a "sentence". The total reads 1:30
because the clock stopped the episode there with script still unsaid
(production's notice, section 1b).

**One way a fragment is made: the valve.** When the reader's word valve fires, the writer
stream is abandoned and `reader.finish()` is called *without* `cut_off=True`
(`:5402-5412`; the tandem's `finish`, `:5514-5520`; a batched answer,
`:5790-5794`, where `cut_off` is forced False when the valve fired).
`finish` then speaks whatever is in the buffer. The splitter only cuts a
sentence once the next one has started arriving (`find_sentence_end`:
`if not after: return None`), so the buffer **always** holds the start of
the next sentence at that moment. Run on this commit:

```
plan: 1.5 min  budget 225  valve 321 words
stopped by valve: True   emitted_words 336
finish() spoke: ['In the year fifteen 15 the town of St']
```

The max-tokens case was fixed in §270 with `cut_off`; the valve case was left
speaking the tail on purpose ("past the budget it is spoken before the rest
of the stream is read", `:5515`), and that sentence is the bug.

**Whether it was this episode: no (section 1b).** Production's notice for
the episode shows script after the fragment, which the valve's tail can
never have. The valve defect is real and is fixed in P1.1; the fragment the
owner heard most likely came from the one-sentence rewrite, which P1.1 now
covers too. One look settles it: whether `SUPERVISOR` is set in production.

**The larger problem with endings.** For a 1.5-minute search the valve is
`max_words x 1.35` = 321 words (`:3388`), the budget 225, the clock 90 s.
Any script between 100% and 143% of budget passes the valve and is cut by
the clock at whichever sentence is next (`speech_assembly.fit_to_budget`).
The close is written last, so the close is what goes. The prompt even says
so: "The time is a ceiling: the voice stops at it" (`:2262`). Browse
episodes got a reserved close in §882 (`Structure.body_room`); search and Go
Deeper never did.

### 3.3 The writing in those two screens

Read against the house rules, the visible sentences show four things:

| Line | Problem | House rule it breaks |
|---|---|---|
| 1521 record, then 1539, then the 1840s | The body is a timeline | "Because, therefore, but - not and then" |
| "A 1521 town record..." | The town is never named | "One concrete anchor beats three abstractions" |
| "...and the picture was copied across Britain and America" | "The picture" has nothing before it | every sentence carries information |
| The close, then "Historians don't agree on who first dec..." | It landed, then started again, on a hedge it had already used | "Land it, then stop" |

Two screens are not a sample. They are consistent with section 5's cause: a
body asked for as standalone points in order of importance comes out as a
list.

---

## 4. How Chatterbox receives a script here, and where it goes wrong

What the code does today, in order:

1. `_ScriptReader` yields sentences. `SpeechAssembler` groups them into
   chunks: the first chunk has no size rule, later ones are 18-45 words
   (`speech_assembly.py`, `AssemblyPolicy`). A chunk is sentences joined by
   one space. **Paragraph and section boundaries are gone by this point.**
2. Each chunk becomes `speakable(respell(text))` (`pipeline.py`,
   `_speak_chunk`): the lexicon respells hard names, then `spoken_text`
   turns digits and initials into words. Captions and cache keep the
   original.
3. The worker runs open-source chatterbox-tts 0.1.7, English model, at
   exaggeration 0.7, cfg_weight 0.35, temperature 0.8 (`tts.py:343`).
   `spoken_text._dashes` has already turned a dash into a comma, and
   Chatterbox's own `punc_norm` does the same to a colon, a semicolon and an
   ellipsis. There is no SSML, no phoneme input, no lexicon, no pause
   control, and `wpm` is ignored (`ChatterboxEngine` docstring). **Spelling
   and four punctuation marks are the whole interface.**
4. Each chunk is its own generation: 25 speech tokens a second, at most 1000
   tokens (40 s), seeded from voice + words. Prosody restarts at every chunk.
5. Chunks are joined with 0.12 s of silence (`SENTENCE_GAP`), levelled for
   tempo (`pace_level`), and retaken once if the reading ran 1.6x long or
   sang a note.

What follows from that:

**4.1 The speaking rate is assumed, not measured, and it is held in two
places.** `TARGET_WPM` (env, 150) sets search budgets (`:2070`) and the
"said twice" baseline; `voice_wpm` in `episode_length_config.json` (150,
"Provisional") sets browse budgets. `tools/length_calibrate.py` writes only
the second. The bank has several voices and each has its own rate, yet one
script is shared across them, so a script that fits a fast voice is cut by
the clock in a slow one. Chatterbox's README (Tips) says higher
exaggeration tends to speed speech up; FAM moved to 0.75 and then 0.7 on
12.8 and 12.10 (§812, §854) and the committed rate is still the provisional
150. One more consequence: "said twice" is judged as 1.6x the length the
words take *at 150 wpm* (`pace_level.said_ratio`), so in a voice that
really runs near 220 a true double reads as about 1.36 and is missed.

**4.2 Words are counted as written, not as said.** `count_words` splits on
whitespace (`episode_length.py:132`), so `48,712.35` is one word and nine
when spoken. The system prompt asks for numbers in words; both structured
examples and the reported episode use digits. Budgets, the valve and the
time fit all undercount on markets and sports scripts.

**4.3 `spoken_text` gaps, reproduced on this commit:**

| Written | Handed to the voice |
|---|---|
| `The Dow closed at 48,712.35` | `forty-eight,seven hundred twelve point three five` |
| `on Dec. 12` / `Jan. 6` / `Feb. 3rd` / `Sept. 11` | `Dec. twelve` / `Jan. six` / `Feb. third` / `Sept. eleven` |
| `100m in 9.58 seconds` | `one hundred m in ...` |
| `2.9s at 250 km/h` | `two point nine s at two hundred fifty km/h` |
| `2.5kg, 15 lbs, 6ft 2in` | `two point five kg, fifteen lbs, six ft two in` |
| `102°F` | `one hundred two°F` |
| `€4.5bn (£3.9bn)` | `€four point five bn (£three point nine bn)` |
| `31 pts`, `25bps`, `3x` | `thirty-one pts`, `twenty-five bps`, `three x` |
| `St. Louis`, `Mt. Everest`, `Gov. Newsom`, `Sen. Thune`, `Jr.` | unchanged |
| `4.25%-4.50%` | `four point two five percent-four point five zero percent` |
| `6'2"` | `six'two"` |
| a two- or three-letter word in capitals for emphasis (`NOT`) | `N O T` |

Money with `$`, scores, records, years, decades, times, Roman numerals,
`S&P 500`, `Q3`, `No. 1` and `vs.` all came out right.

**4.4 Nothing checks what finally reaches the voice.** The fixes logged so
far (§567, §569, §576, §663-§680) were each found by ear, one word at a
time. There is
no test of the form "after `speakable(respell())`, the text is letters,
apostrophes and four marks". Such a check would have flagged the SAY line
(`=`), and every row above, on the day it first happened.

**4.5 Accented letters are unverified.** `Sélestat` passes to the tokenizer
as written. Whether chatterbox 0.1.7's English tokenizer has `é` or maps it
to an unknown token was not checked here (no model). It is a one-line check
on the worker (P2.4).

**4.6 The structure cannot be heard.** A lede and a nut graf can be one
synthesis call; a close can share a call with the last body paragraph;
every join is 0.12 s. The four-part frame exists in the JSON and is erased
before the voice.

**4.7 A reading that comes out short is never caught.** A take that runs
1.6x long is retaken (`SAID_TWICE_RATIO`); a take that drops its last words
is not. Whether that happens at 0.35 cfg_weight is unknown; the logs can
say before anything is built (P5.3).

**4.8 `VOICE_SHAPE` is off.** The note that tells the writer the voice
performs only `. , ? !` exists (`VOICE_SHAPE_NOTE`) and defaults to off,
while 57 of the 209 example sentences turn on a dash, colon or semicolon.

---

## 5. The writer's contract: why structure and consistency drift

### 5.1 Two theories of structure in one call

| The house rules say (`SYSTEM_PROMPT`, `:865`) | The length passage says (`selected_structure` `:2234`, `structured_length_blocks` `:2331`) |
|---|---|
| "Do not state your conclusion in sentence one" | "the lede: the subject and what has happened, in particulars" |
| "Because, therefore, but - not and then... Each beat should feel like it had to follow the one before" | "body: ... most to least important. Each stands alone, so any paragraph can be cut from the bottom" |
| "Tension then release" | "the nut graf: why it matters now", then points by importance |
| "Land it, then stop, mid-stride" | browse close: "a last concrete detail, or a next step already scheduled"; top five and `CONTENT_OPENING`: "two closing sentences: what it all adds up to" |
| "Vary your sentence lengths" and long flowing examples | "No sentence over 25 words" |
| search: "resolving early is rare... look again at the evidence" | browse: "When in doubt, shorter: an episode under that is a success" |
| "never a word about [the passages]... not 'the sources say'" | "Attribute naturally ('according to Reuters')" |
| "Numbers in words, as said" | both structured examples use digits |

`CLAUDE.md` carries the same split: `[no-inverted-pyramid]` ("never
inverted-pyramid") beside `[structured-scripts]` (lede, nut graf, body by
importance). PROBLEMS.md §881 records the owner's 12.11 decision: "Lede /
nut graf / body / close wins for every episode". The house rules and that
older rule were never rewritten to match, so the writer is asked for both and picks per episode.
That is the inconsistency listeners hear.

On top of these two, the same call can also hold the brief's story shape
(`episode_intelligence.STRUCTURES`: opens on / moves / lands on), the
editor's beats and the planner's candidate points. The search writer reads
about 1,400 words of house rules, 4,400 words of examples and about 2,000
words of request around the evidence, with more than a hundred negative
instructions (never, do not, no, not) by a rough count, at effort `low`.

### 5.2 The examples teach the opposite of the rules

`CLAUDE.md`: "`examples/` is the strongest lever: add an example over a
rule." Measured on the twelve prose examples every search and Go Deeper
writer is shown (`style_example_block`, `:102`):

| Rule given to the writer | What the examples do |
|---|---|
| No sentence over 25 words | 67 of 209 sentences are over (32%); longest 57 words |
| Lede 1-2 sentences, nut graf 2-3 | None is built that way; first paragraphs run 1-4 sentences with no nut graf |
| Close 1-2 sentences, at most 35 words | Last paragraphs run 35-92 words, up to 4 sentences |
| Four marks only (if `VOICE_SHAPE` were on) | 27% of sentences hang on a dash, colon or semicolon |
| Default length 1.5 min, 225 words | One example at 168 words, nine at 277-392 ("2 minutes"), none at 1.5 |

A 48-57 word sentence is also larger than the 45-word chunk cap, so it is
voiced as one over-size call and read flat.

Browse writers see two structured examples, both explainers of history
(Apollo 13, Suez). There is none for a news day, a game, a markets close, a
thin day or the top five, which are most of what browse writes.
`examples/pairs/` is empty, `EXAMPLE_MATCHING` is off.

### 5.3 Six contracts

| Path | Format | Structure held by | Length held by | Revision |
|---|---|---|---|---|
| Search, Go Deeper | prose | prompt only | valve 143%, then the clock | none |
| Browse, written ahead | JSON | code (`StructuredStream`) | code, close reserved | one, effort medium, planner |
| Browse, tapped before it was written | JSON | code | code | none, effort low, no planner |
| Top five | prose | prompt only | valve, clock at 119 s | one ahead |
| Tandem second call, continuation | prose | `TANDEM_CONTINUE`, `CONTINUE_INSTRUCTIONS` restate the rules in their own words | own counters | none |
| Top-up (`ALLOW_TOPUPS`, off) | prose | none: no reader, no guards, no evidence, speaks an unfinished tail (`:5862`) | none | none |

The same tile is a different episode depending on whether it was tapped
before or after the write-ahead reached it. The top-up is a setting for
filler, which `[no-filler]` says must not exist.

### 5.4 What is not measured

`measures.length.structure` exists only for JSON episodes. For search and Go
Deeper nothing records whether the four parts were written, how many
sentences ran long, or whether the close was the last thing said. The
quality grader scores the script, not the text that reached the voice, and
nothing compares the two.

---

## 6. The work, in order

Each piece: why, what, where, tests, how to know it worked, the switch.
House rules apply throughout: read `docs/claude/*.md` for any rule touched,
log each phase as a new PROBLEMS.md section (next is §917), new rules get a
`<!-- rule:ID -->` in `docs/claude/` and one line in `CLAUDE.md`, a prompt
change regenerates `tests/fixtures/legacy_prompts.json` on purpose (and
changes `episode_quality.prompt_version()`, the hash reports compare by),
`./dev.sh check` before every push, paid runs only through `writing.yml` on
the owner's yes.

### Phase 0 - Count it (read-only, nothing changes for a listener)

**P0.1 `tools/script_audit.py`, new.** Reads the script cache, the quality
rows, `pipeline_errors` and `episode_audio` for the last N days
(`--days 14`), through `cache.recent`, which never lists a private search.
Never writes. Prints by origin (search, go deeper, myfam,
dailyfam, trending, startup, push), with the twenty worst keys per class so
they can be retired on `/admin`:

- marker residue in a kept sentence: `SAY`, `<<`, `>>`, a respelling token
  (`[a-z]+(-[A-Za-z]+)+` beside `=`), `=`, a newline inside a sentence;
- a last sentence with no terminal punctuation;
- writer outcome `over_budget`, `out_of_room`; "stopped at its length
  before the script's end"; "continued at the tap"; `close_lost`;
- words against budget, real seconds against selected or cap, WPM by voice
  (from `tools/length_report.py`'s join, reused not copied);
- prose episodes: sentences in the first, second and last paragraph,
  sentences over 25 words, and a rough timeline flag (three or more
  sentences in a row opening on a rising year or date);
- voice text residue: anything in `speakable(respell(sentence))` that is
  not a letter, an apostrophe, an in-word hyphen, a space or `. , ? !`, and
  any token from the abbreviation list in P2.1.

`--json` for the numbers. Tests: `tests/test_script_audit_917.py` on a
fixture store holding one of each defect.

**P0.2 The owner runs, on production, and pastes the output:**

```
python tools/script_audit.py --days 14
python tools/length_report.py --days 14
python tools/length_calibrate.py
```

Those three outputs set the order of everything after Phase 2. *(The second
and third were pasted on 12.15: section 1a.)*

**P0.3 Make three notices tell the truth.**
- "script well under its length" (`_note_if_short`, `:3667`): a structured
  plan is judged against its kind's floor (`limits_for(kind).floor_words`),
  not 70% of the planner's budget, which its prompt never shows it (1b).
  Search and Go Deeper keep today's rule.
- `tools/length_report.py`: `--since YYYY-MM-DD`, and every share printed
  for rows written before and after it, so "over 2:15" can be read for
  episodes written under §882's cap alone.
- The same report: how many times each kept script was voiced, and in
  which voices, so a cut can be told from a re-voicing.

**P0.4 Still wanted from the owner** (the four detail rows were pasted on
12.15: section 1b): the full DETAIL cell of one "ended without its closing
lines" row for a search, and Mclovin's record for the Christmas tree
episode (1b, item 1).

### Phase 1 - Stop the two reported defects (code only, server-side)

No prompt change, no fixture change, no worker rebuild.

**P1.1 A script FAM stopped itself never speaks its unfinished tail.**
*Why:* section 3.2. *What:* in `_ScriptReader.finish`, treat `self.over_budget` the
same as `cut_off`: an unterminated tail is dropped and logged. One line
covers all three call sites: `if (cut_off or self.over_budget) and tail and
not ...` at `:3481`. Tried here on a scratch copy: the fragment in A.1
disappears and the thirteen nearest test files (433 tests) pass with it.
Correct the comment at `:5515`. A tail with no terminal punctuation is
kept, with a full stop added, only when the writer ended on its own
(`stop_reason` not `max_tokens`, valve not fired). Also record the stop
itself with its question: `pipeline_errors.record("writer", "stopped at
its word valve", "<emitted> of about <budget> words", plan.query, NOTICE)`
- today it is a step count with no question attached.
**And the rewrite** (`_repair`, `:5681`): read `message.stop_reason`; a
reply that ended on `max_tokens`, or that does not end a sentence, is
dropped exactly as a late one is (`dropped("the rewrite was cut off")`),
never spoken. Give the call the same `output_config` effort as the writer
(`low`) and a ceiling that cannot be spent before the sentence
(`SUPERVISOR_REPAIR_MAX_TOKENS`, 1000). The same two checks on
`_continue_if_short`'s reader and anywhere else a model's reply becomes a
sentence.
*Tests:* `tests/test_endings_917.py`: the valve on a stream, in the tandem,
on a batched message; a normal end without a full stop is still said; a
rewrite whose message ended on `max_tokens` is left out; a rewrite with no
terminal punctuation is left out.
*Worked when:* `script_audit` counts zero unterminated last sentences on
episodes written after the deploy.

**P1.2 A pronunciation line is taken out in whatever form it was written.**
*Why:* section 3.1. *What:* in `pronunciation.py`, beside `SAY_MARKER`, a line
pattern and an inline pattern; `_take_pronunciations` uses all three, learns
the pair when `clean` accepts it and removes the text either way. A
reference pattern that passes all fifteen cases below is in Appendix B.
Order matters: run before `_MARKDOWN` and the stage-direction strip in
`clean_for_speech`, so `[SAY: ...]` and `**SAY: ...**` are learned, not
only removed.

| Input (each between two sentences) | Must |
|---|---|
| the eight forms in section 3.1, plus `< <SAY: X = y> >` | remove, learn, keep the rest |
| `SAY: Khan Younis = KAHN yoo-NEES` | learn both words |
| `One. SAY: Keawe = keh-AH-veh Next sentence.` | remove, learn |
| a SAY line as the very first thing | remove, learn, first sentence intact |
| `They say: nothing has changed. Critics SAY otherwise, and x = y is maths.` | leave untouched |
| `The sign read SAY NO TO DRUGS. Say it plainly: rates fell.` | leave untouched |

*Also:* collapse a newline inside a sentence to a space in
`clean_for_speech`, so a caption never carries a line break.
*Tests:* extend `tests/test_pronunciation_voice_edit_view_more_165.py`.

**P1.3 A stray `<<` in the middle of a script costs one line, never the
episode.** *Why:* section 3.1, rows 6-8. *What:* in `_feed_text`, hold back from
`<<` only while what follows is a prefix of a known marker
(`SAY|TITLE|SUMMARY|CATEGORY|NEXT|THREADS`). A `<<` line that is not one,
or a SAY marker that reaches its line end unclosed, is dropped as a line,
recorded (`pipeline_errors.record("writer", "a malformed marker was
removed", ...)`), and the text after it is read as speech. The closing five
lines are unchanged: once `<<TITLE` (or any closing keyword) is seen,
everything after is metadata as today.
*Tests:* the three "deleted" rows of section 3.1 now speak all six sentences; a
closing block with an over-long title still speaks nothing after it; a
marker split across stream events is still held.

**P1.4 One gate in front of the voice.** *Why:* the three bugs above are one
class: text that is not a sentence reached the voice, and nothing looked.
*What:* a pure function `speakable_sentence(sentence) -> (sentence, why)`
applied at the one place every sentence leaves the generator
(`stream_prepared`'s yields and `sentences_from_message`'s list, so a
rewrite, a continuation and a credit pass it too): ends in terminal
punctuation; holds at least two words of letters (`],. :.` does not);
holds no `<`, `>` or pronunciation-line remnant; is not only a marker. A
failure is mended when the mend is mechanical (strip the residue, keep the
sentence if five words remain), dropped otherwise, and always recorded on
`/admin` with the text. Report-first is not appropriate here: every case is
audible.
*Tests:* in `tests/test_endings_917.py`.

**P1.5 Kept episodes.** `script_audit --days 7` lists kept rows with residue
or a fragment. The owner retires them on `/admin` (§903's Retire) or the
tool gets `--retire` (dry run by default, the same `cache.retire`). Until
then the reported episode plays as it is for its week.

**P1.6 Delete the top-up path** (owner's yes, decision D4): `top_up`
(`:5820`), the loop at `pipeline.py:2138`, `ALLOW_TOPUPS`, its docs lines.
It has no reader, no guards and no evidence, speaks an unfinished tail, and
is the setting `[no-filler]` says cannot exist.

**P1.7 A quotation mark never costs a structured episode.**
*Why:* section 1b, item 2. *What:* in `StructuredStream`, a `"` met inside a
string ends it only when what follows is structure: after optional
whitespace, `}` or `]` or `:`, or a `,` whose next non-space character is
`"`, `{` or `[`. Anything else (a letter, a space and a word, a full stop)
and the mark is part of the sentence, kept as a quotation mark. The reader
holds the mark until the few characters that decide it have arrived, as
`find_sentence_end` already waits for the next word. Three things with it:
- a top-level key that is only punctuation is never recorded as a section:
  it raises one ERROR, "the reader lost its place in the script's JSON",
  with the last 120 characters read;
- a key the writer added for itself (`*_check`, `*_note`, `*_count`, or
  starting `_`) is ignored quietly; other unknown names are recorded as
  today;
- if the object has not closed when the answer ends, the reader still
  looks for the five closing lines in what was written, so a title and a
  NEXT line are not lost with it.
*Tests:* in `tests/test_structured_script.py`, the four rows of 1b: the
quoted word is spoken inside its sentence; the stray-mark and the
never-closed scripts speak every section and their close, record no
punctuation key, and hand nothing without letters to the voice. Known
limit, pinned as a test: `"no", "never"` written inside one sentence still
reads as two strings.
*Not done here:* dropping JSON for a format that needs no escaping. That
is P4.8; this fix stays, for the JSON reader that remains as the rollback
and for every script kept in it.

### Phase 2 - The text handed to Chatterbox (server-side)

`speakable` and `respell` run on the app server, so none of this needs the
worker rebuilt. Kept audio is keyed on script and voice, so no key changes;
kept audio keeps its old reading until re-voiced.

**P2.1 Close the gaps in section 4.3.** In `spoken_text.py`, each with its own
pattern and test, in the module's existing style:

- a number with thousands separators *and* a decimal part, with no `$`
  (the `forty-eight,seven hundred` bug: fix `_INTEGER` / `_DECIMAL` so the
  grouped integer and its fraction are read as one number);
- month abbreviations before a day or a year (`Jan.` ... `Dec.`, `Sept.`);
- titles and places: `St.` (Saint before a capitalised name, Street after
  one), `Mt.`, `Gov.`, `Sen.`, `Rep.`, `Gen.`, `Jr.`, `Sr.`, `Prof.`;
- units after a number: `m`, `km`, `km/h`, `mph`, `kg`, `g`, `lb(s)`, `ft`,
  `in`, `s`, `ms`, `pts`, `bps`, `x`, `°F`, `°C`, `°`;
- `€`, `£`, `¥` with `bn`, `m`, `k` and scale words, as `$` is read today;
- a range of percentages or figures joined by a hyphen or dash ("to");
- feet and inches (`6'2"`);
- `=` between words or figures, said "equals" (today it reaches the voice
  as a symbol);
- a two- or three-letter dictionary word in capitals that is not a listed
  initialism is said as the word (`NOT`, `ALL`, `NEW`), never spelled.

*Tests:* `tests/test_spoken_text_917.py`, one assertion per row of section 4.3,
plus the rows that were already right, pinned so they stay right.

**P2.2 The voice-text check** (`rule:voice-text-is-words`, new). After
`speakable(respell(chunk))` in `_speak_chunk` and `_speak_one`: if anything
remains that is not a letter, an apostrophe, an in-word hyphen, a space or
`. , ? !` (quotes and brackets allowed, they are silent), record a NOTICE
"voice text residue" with the token and the query, once per episode, and
voice the chunk as it is. Report only: it finds the next gap without anyone
having to hear it. `/admin` lists the tokens by count beside the hard-words
list.
*Tests:* a clean chunk records nothing; `=`, `°`, a digit and `€` each
record once.

**P2.3 Count words as they are said.** `episode_length.count_words` counts
`speakable(text)` (markers stripped first, as now), so one counter still
serves budgets, the valve, the time fit and calibration, and `48,712.35` is
nine words. `spoken_text` is pure and imports nothing from the app, so
there is no cycle. Re-run `tools/length_calibrate.py` after this ships:
measured WPM rises slightly because the same audio now holds more counted
words.
*Tests:* digits and their spelled form count the same; existing
`tests/test_episode_length.py` expectations updated on purpose.

**P2.4 Ask the tokenizer.** In `verify_voice.py` (worker): for every
distinct character in the last 14 days of voiced text
(`script_audit --characters` writes the list), report which the model's
tokenizer maps to its unknown token. If accented Latin letters are unknown,
fold them (`unicodedata` NFKD, marks dropped) in the voice's text only,
after `respell`, and add the folded names to the hard-words listing. If
they are known, write that down in `VOICE_OPTIONS.md` and change nothing.

**P2.5 Two voices brought in to the others** (the owner, 12.15: "Speed up
ellie's voice to 160 WPM and slow down sinco to 180").
- `episode_length_config.json` gains `voice_speed`:
  `{"ellie-scottish": 1.22, "sinco-aussie": 0.87}` (160 / 131.3 and
  180 / 206.3). Every other voice is 1.0 and is not touched.
- Applied in `pipeline._level_pace`, on the app server, with the WSOLA
  stretch `pace_level` already has, so pitch is unchanged
  (`[speed-pitch]`). One pass, never two: the voice's speed is multiplied
  into the leveller's own correction for the chunk and the product is
  stretched once, clamped to 0.75-1.35.
- Captions are timed from the stretched audio and kept audio is the
  stretched audio, as with levelling today. Audio kept before this for the
  two voices plays at its old pace until its week is up.
- The factors are fixed numbers, not derived on the fly:
  `tools/length_calibrate.py` reads kept audio, which after this is
  already stretched, so a derived factor would chase itself. The tool
  reports the *effective* rate per voice; the owner moves a factor if
  ellie does not read near 160 or sinco near 180.
- *Before it ships:* `/admin` plays the same three sentences in each of
  the two voices at 1.0 and at the new speed. 1.22 is past the 15% the
  leveller has ever applied (`PACE_LEVEL_MAX`), so the owner's ear decides
  whether ellie holds up there or stops at 1.15 (151 wpm).
- No worker rebuild. *Switch:* `voice_speed` emptied.
*Tests:* `tests/test_voice_speed_917.py`: a chunk for ellie comes out 1/1.22 of
its length at the same pitch; an unlisted voice is byte for byte
unchanged; levelling and voice speed make one stretch.

**P2.6 The median voice lands on 1:30** (the owner, 12.15; replaces the
"slowest" answer to D5).

| Voice | wpm after P2.5 | A 250-word script takes |
|---|---|---|
| ellie-scottish | 160 | 1:30, one body sentence trimmed (P3.1) |
| tom-south-african | 161 | 1:30, one body sentence trimmed |
| filip-english | 162 | 1:30, one body sentence trimmed |
| arthur-english | 175 | 1:27 |
| sinco-aussie | 180 | 1:25 |
| reference_3 | 186 | 1:22 |

The spread falls from 57% to 16%, and the median of the six is 168.6 wpm.
- One number: `voice_wpm` in `episode_length_config.json` becomes the
  median of the bank's effective rates (168.6 today), and
  `settings.target_wpm` reads it; env `TARGET_WPM` stays as an override
  for tests and is reported in `/api/health` when set
  (`[settings-copied]`). `voice_wpm_by_voice` holds the six effective
  rates. `length_calibrate --write` refreshes both; re-run it after P2.3.
- **What the writer is asked for** is the median: a 1:30 is
  (90 - the closing pause) x 168.6 / 60, about 250 words where it is 225
  today. Browse targets move the same way.
- **What the reader lets through** (P3.1) is what the voice that is
  speaking can say in the time: 236 words for ellie, 274 for reference_3.
  So a voice slower than the median loses a body sentence and keeps its
  close, a faster one ends a few seconds early, and the clock never cuts
  anyone.
- **The browse hard cap** is counted at the slowest effective rate (160),
  so no voice can run past 2:15.
- `pace_level.said_ratio` takes the speaking voice's rate, so "said
  twice" is 1.6x how that voice speaks, not 1.6x 150.
- Not in any cache key (`[prefetch-same-key]`).

### Phase 3 - Endings that land (search and Go Deeper)

**P3.1 Reserve the close, in code** (`rule:close-is-kept`, new; decision D1).
*Why:* section 3.2's larger problem. The reader is decoupled from the voice
(`_start_phase6`), so the writer's whole answer is read within seconds while
the voice is still on the opening. *What:* in `_ScriptReader`, for every
prose plan:

- `budget` = the plan's words at the measured rate; `reserve` =
  `Structure.close.max_words` (35).
- Sentences are passed on while `emitted_words + sentence <= budget -
  reserve`.
- From the first sentence that would cross that line, hold instead of
  speak, and keep reading to the end of the stream.
- At the end: if everything held fits in the room left, say it all (the
  script was within budget). Otherwise say the last one or two sentences
  (the close, at most `close.max_sentences`) if they fit, and drop what was
  held between. Record `trimmed_words` on `notes.length`.
- The valve becomes a stop on *reading* far past any plausible script
  (2x budget), never a stop that speaks.

This is `StructuredStream.body_room` for prose: the body is cut from the
bottom and the close is always the last thing said. The clock stays, as a
backstop that should now never fire; `_note_cut_at_length` becomes an ERROR.
*Switch:* `CLOSE_RESERVE=0` restores today's reader.
*Tests:* `tests/test_close_reserve_917.py`: a script at budget is said
whole; at 140% the middle goes and the close is last; a close that itself
does not fit is dropped and the previous sentence ends the episode; a Go
Deeper's `RetellGuard` still sees every sentence; the opening is never held.

It runs across the tandem's hand-over unchanged: both calls feed the one
reader, the second call's "about N more words" is counted from the same
budget, and only the second call's tail is ever held.

**P3.1b A kept script voiced in a slower voice keeps its close too.**
*Why:* a search is kept with its script, and "search plays its kept voice
unless picked" - a listener who picks ellie-scottish for a script written
for sinco-aussie gets 309 words against room for 197. Today the clock cuts
it wherever it runs out. *What:* in `_replay`'s path, before the first
chunk, when the script's words exceed what the playing voice says in the
plan's time: keep from the top, drop whole sentences from the bottom of
the body, keep the last one or two. The kept row is not rewritten. Same
switch and the same `trimmed_words` record as P3.1.
*Tests:* a 300-word kept script at 131 wpm ends on its own last sentence
inside the clock; at 206 wpm it is said whole.

**P3.2 Say the same thing to the writer** (prompt change, fixtures
regenerated). In `selected_structure`: replace "The time is a ceiling: the
voice stops at it" with what the code now does ("Past N words the body is
cut from the bottom; the close is always spoken, so it must lean only on
the lede and nut graf"). Ask for a blank line between the four parts. For 1
to 2 minute episodes, replace the "resolving early is rare... look again at
the evidence" paragraph with the browse wording, "about N words is normal,
not a minimum" (decision D3b).

**P3.3 Measure the frame on prose** the way JSON episodes are measured. With
the blank lines from P3.2 the reader knows the first, second and last
paragraph. Record on `measures.length.structure` for every search and Go
Deeper: sentences per part, sentences over the limit, repeats
(`StructuredStream.repeats`' measure, reused), `trimmed_words`. Report
only at a tap.

*Phase 3 worked when,* on `tools/length_eval.py` extended to search and Go
Deeper at 1, 1.5 and 3 minutes: no episode ends on anything but its written
close; none is cut by the clock; real length is within -25% / +3% of the
selected time; median `trimmed_words` under 10% of the script.

### Phase 4 - One contract for every writer

**P4.1 Settle the doctrine** (decisions D2, D3a). Recommended, following the
owner's 12.11 decision:

- The four-part frame is the skeleton everywhere. `[no-inverted-pyramid]`
  gets a `> **Current:**` note pointing at `[structured-scripts]`.
- Rewrite three passages of `SYSTEM_PROMPT` so they describe the frame
  instead of arguing with it: "The opening" (keep: concrete, in
  particulars, no throat-clearing; drop: "do not state your conclusion in
  sentence one"), "How it is built" (causation lives *inside* a paragraph
  and between lede and nut graf; body points stand alone), "How it ends"
  (one definition of the close, used by search, browse and the top five).
- One sentence on attribution that draws the line: name a publisher for a
  claim that is contested or only theirs; never speak of "sources" or
  "reports" in general.
- One rule for numbers (D2): figures in digits in the script, as a
  newspaper prints them; code says them. Captions read better, the score
  and figure guards parse digits exactly, and P2.1-P2.3 make the voice and
  the counter right. If the owner prefers words, the examples must change
  to words instead; either way prompt, examples and counter agree.

**P4.2 Rewrite the examples to obey the frame** (the strongest lever).
- Prose (search, Go Deeper): eight, at 1, 1.5 (three of them), 2, 3 and 5
  minutes, across news, sport, markets, science, a person, a "how do I".
  Each: four parts separated by blank lines; no sentence over the limit; no
  turn that hangs on a dash, colon, semicolon or bracket; a close of one or
  two sentences. Start from the existing twelve, whose facts are vetted.
- Structured: add a news day, a finished game, a markets close, a thin day
  (lede, nut graf, close, no body) and a top five.
- `tests/test_examples_obey_917.py`: every file in `examples/` and
  `examples/structured/` is held to `episode_length.structure()`'s numbers
  and to the four-marks rule. An example can never again teach what the
  rules forbid.
- Then turn `VOICE_SHAPE` on by default.

**P4.3 `episode_contract.py`, pure.** One function: the spoken sentences and
their paragraph map in, a list of violations out (frame counts, long
sentences, repeats, an unterminated end, a close that is a question, a
recap phrase, residue). Called by the browse revision (`violations()`
delegates to it), by the quality row at a tap, by `script_audit` and by the
evals. "Consistent" then means one thing and is counted one way on every
surface.

**P4.4 The small contracts point at the big one.** `TANDEM_CONTINUE`,
`CONTINUE_INSTRUCTIONS` and the top five's `ROUNDUP_HOW` render their limits
from `episode_length.structure()` and their close from the same sentence as
P4.1, instead of restating them.

**P4.5 SAY lines, per format.** JSON writers: "every SAY line goes before the
object" (today they are told both "before the object" and "immediately
before the first sentence that says it"). Prose writers: unchanged; P1.2
makes it safe.

**P4.6 A tile tapped before it was written** (decision D6). Measure first:
`tools/latency_probe.py` on a structured tap at effort `low` and `medium`,
and `episode_contract` violations for each. If `medium` costs under about
half a second to the first word and removes violations, use it for
structured taps; otherwise keep `low` and accept the gap, written down.

**P4.7 The planner plans for the episode that will be written.**
*Why:* section 1b, item 3. *What:* for a structured kind, `decide` holds
beats back until the plan fits the structure's body
(`Structure.body_max_words`), not the old 337-word ceiling: at today's
costs that is the lead and two or three more. The writer is shown only
those as candidates, in order; the held ones are stored as now.
`plan.word_budget` for a structured plan is the structure's target, so the
pacing, the notice in P0.3 and the prompt all read one number.
*Tests:* `tests/test_episode_length.py`: six standard beats in, the lead
and at most three more selected for a structured kind; the plain top five
is unchanged.

**P4.8 Structured scripts in tagged sections, not JSON** (D12: yes).
*Why:* section 1b, item 2. A writer at effort `low` cannot be relied on to
escape every quotation mark, and news and sport quote people constantly.
P1.7 makes the JSON reader survive a mark; this removes the need.
*What the writer answers:*

```
<<SAY: Name = respelling>>          (only if needed, before everything)
<angle>One sentence, never spoken.</angle>
<lede>One or two sentences.</lede>
<nut>Two or three sentences.</nut>
<points>the first point; the second; the third</points>
<body>
<p>One point, one to three sentences.</p>
<p>The next point.</p>
</body>
<close>One or two sentences.</close>
<<TITLE: ...>>  and the other four closing lines, as now
```

- Nothing inside a section is escaped. Quotation marks, apostrophes and
  brackets are text.
- `TaggedStream`, beside `StructuredStream` and feeding the same section
  objects, so the sentence limits, the word cap, `body_room`, the record
  and the one revision are the code that runs today. It reads as the text
  streams: the lede is spoken sentence by sentence, each `<p>` when it
  closes. Only the angle stands before the first word, as now.
- Forgiving by design: an opening tag closes the section before it if that
  one was left open; a tag name is read through `ALIASES`; `<angle>` and
  `<points>` are never spoken; an unknown tag's text is not spoken and is
  recorded with its name; text outside every tag is not spoken; a `<`
  that does not open a known tag is text.
- A writer that answers in JSON anyway is read by `StructuredStream`, and
  one that answers in prose is spoken as prose, exactly as today.
- `STRUCTURED_FORMAT=tags|json` (default `tags` once P4.2's examples are
  in). `json` is today's prompt and reader, unchanged, as the rollback.
- `structured_length_blocks` renders the tagged form from the same config;
  `examples/structured/` is rewritten in it as part of P4.2, so the
  examples and the format change together and are evaluated once (D8).
- P4.5's rule becomes "every SAY line before `<angle>`".
*Tests:* `tests/test_tagged_script_917.py`: the four rows of 1b are spoken
whole, quotation marks and all; every test in
`tests/test_structured_script.py` that feeds a script has a tagged twin
with the same expectation; a missing `</body>`, a `<closing>` alias and a
stray `<note>` each behave as listed above.

### Phase 5 - Make the structure audible

**P5.1 Chunks stop at section boundaries.** The reader passes on where a
paragraph starts (a small `str` subclass with `starts_section`, as `Repair`
already rides the same stream). `SpeechAssembler` never merges across one,
and the close is always its own chunk. The pipeline puts `SECTION_GAP`
(start at 0.35 s; the owner tunes it by ear on `/admin`) between sections
and keeps 0.12 s elsewhere. Count the added silence in
`non_script_audio_seconds`.
*Switch:* `SECTION_GAP=0.12` is today's delivery.
*Tests:* `spoken_matches_source` still holds; no chunk spans a boundary; the
first chunk still has no size rule.

**P5.2 Short chunks, measured before anything is built.** From the worker's
logs: retakes and squeals by chunk word count. If chunks under five words
carry more than their share, let `flush` merge a final fragment under five
words into the chunk before it when that chunk is not yet voiced.

**P5.3 A reading that came out short.** After P2.5, so the ratio is against
the voice's own rate. Report first: log `said_ratio` under 0.6 as "a
reading ran short" (worker-side, so it reaches production at the next
worker build). If it happens, retake once exactly as §652 does for a
long one.

**P5.4 End on a breath, not five seconds of nothing** (D9: yes).
*Why:* section 1a - the pad after the last sentence is a median 4.8 to 6 s
on browse and 3.3 s on search, because `_finish` pads toward the clock by
up to `MAX_TAIL_SILENCE` (6 s) and a browse clock is always far away.
*What:* `MAX_TAIL_SILENCE` 1.5 s (the owner tunes it by ear), and
`non_script_audio_seconds` lowered to match, which gives the words back
about 4 s. *Switch:* the constant. *Tests:* `tests/test_duration_contract.py`
updated on purpose.

### Phase 6 - Keep it fixed

- `tools/length_eval.py`: add search and Go Deeper arms, the contract's
  violation counts, residue counts, endings (close said last: yes / no),
  and a set of hard-name questions (Sélestat, Sagapolutele, Nguyen,
  Draisaitl, Wojciechowska, Khan Younis) whose SAY lines must be learned
  and never voiced.
- A listening sheet for the owner: twelve episodes, four per surface, the
  same six questions each time (opened on the subject, could repeat it to a
  friend, heard the parts, ended on purpose, any word said wrong, any
  noise). Kept with `episode_quality.label`, so the grader is calibrated
  against it (`[episode-quality]`).
- `script_audit.py` weekly on production, pasted into PROBLEMS.md.

---

## 7. Decisions for the owner

Answered on 12.15.26:

| | Decision | Answer |
|---|---|---|
| D1 | When a search script runs long, drop body sentences from the bottom and always say the close (P3.1) | **Yes** |
| D2 | Figures: digits in scripts, words in the voice | **Digits, after P2.1-P2.3** |
| D3a | The four-part frame replaces the "never inverted-pyramid" wording in the house rules and in `CLAUDE.md` (P4.1) | **Yes** |
| D3b | One length doctrine, "concise first", on search and Go Deeper too (P3.2) | **Yes** |
| D4 | Delete top-ups (P1.6) | **Yes** |
| D6 | Effort for a tile tapped before it was written | **After P4.6's measurement** |
| D7 | Retire kept episodes the scanner finds (P1.5) | **Yes** |
| D8 | Paid runs: `length_eval` on the new arms after Phases 3 and 4 | **Yes, priced from five first** |

| D5 | Whose rate sets the budget | **The median voice lands on 1:30 (P2.6)** |
| D10 | The two outlying voices | **ellie-scottish up to 160 wpm, sinco-aussie down to 180 (P2.5)** |
| D9 | The silence after the last sentence | **1.5 s (P5.4)** |
| D11 | The score check | **Its own packet: `FAM_Score_Check_Packet_12.15.26.md`** |
| D12 | Structured scripts move off JSON to tagged sections | **Yes (P4.8)** |

Nothing is open. D6 is decided by P4.6's measurement when it is run.

---

## 8. Not verified

- **How often the reader defects happen** (the leaked line, the deleted
  rest, the fragment). The pasted reports count lengths and notices, not
  these; P0.1's scanner does.
- **Why the searches among the 51 ended without their closing lines**
  (1b, item 4).
- **The length report's small counts**: five structured myFAM and four
  structured DailyFAM episodes.
- **That the rewrite cut the reported sentence short.** The notice rules
  the valve out and the rewrite is the only path found that can put a
  mid-word fragment in the middle of a script, and `SUPERVISOR` is set in
  production, but whether a 300-token ceiling is really spent before the
  sentence was not run here. P1.1 and P1.4 stop a spoken
  fragment whichever path made it.
- **How ellie sounds 22% faster.** Nothing was listened to.
- **The exact text that broke the three structured episodes.** The keys
  recorded match what an unescaped mark produces here; the scripts
  themselves were not seen.
- **Which malformed form the writer actually wrote** for Sélestat. Bare,
  bold and single-bracket all produce that caption.
- **How chatterbox 0.1.7's tokenizer treats accented letters** (P2.4).
- **Whether short takes happen** (P5.3) or short chunks misread (P5.2).
- **Nothing was listened to**, and no script beyond the two screens was
  read. The writing findings in section 5 come from the prompts and
  examples, which were measured, not from a sample of episodes.
- **The reference patterns in Appendix B** pass the cases listed and
  nothing else has been tried against them.
- **The iPhone app** needs no change for any phase; the Swift was read, not
  built.

---

## 9. Opening prompt for the branch

> Build `docs/EPISODE_QUALITY_PLAN.md`, phases in order, one PROBLEMS.md
> section and one push per phase. Read first: `CLAUDE.md`,
> `docs/claude/constraints.md` (`duration-ceiling`, `structured-scripts`,
> `selected-length-holds`, `cutoff-guards`, `no-filler`, `live-captions`),
> `docs/claude/product.md` (`no-inverted-pyramid`, `examples-lever`,
> `writing-is-the-problem`), `docs/claude/open-problems.md` (`op-voice`),
> and PROBLEMS.md §165, §270, §288, §693, §879, §881, §882, §903 through
> `PROBLEMS_INDEX.md`. Check CI on `Main` before starting.
>
> Start with P0.1 and Phase 1 (P1.1-P1.4). They need no prompt change and
> no paid run. Reproduce each defect with a failing test
> before fixing it; the inputs are in sections 3.1 and 3.2 and Appendix A.
> Then stop and tell me what to run on production (P0.2, P1.5).
>
> Phase 1 also holds P1.6 (the decision is yes) and P1.7, and Phase 0
> holds P0.3. P1.1's rewrite fix and P1.7 come first of all: they are the
> two defects production's own rows point at. Do Phase 2 next, then Phase
> 3; the decisions they need are answered in section 7. Before P2.5 ships,
> give me the two voices at both speeds to hear. Phase 4.2 (the examples) waits for the episodes I mark as good
> and bad. Do not change the
> voice's generation settings anywhere in this work. Where the plan and the
> code disagree, the code wins: say so and carry on.

---

## Appendix A - Reproductions

Run from outside the repo, with the repo on `sys.path` and
`ANTHROPIC_API_KEY=x` (nothing is called).

**A.1 The valve speaks a fragment.**

```python
import script_generator as sg
plan = sg.plan_episode("where did the indoor christmas tree begin", 1.5)
reader = sg._ScriptReader(plan, sg.ScriptNotes())
text = " ".join(
    f"In the year fifteen {i} the town of Strasbourg kept a record of fir "
    "trees cut for the winter feast and sold at market." for i in range(1, 20))
for i in range(0, len(text), 48):
    reader.feed(text[i:i + 48])
    if reader.over_budget:
        break
print(reader.finish())      # ['In the year fifteen 15 the town of St']
```

**A.2 SAY forms.** Build `HEAD + form + REST` where `HEAD` is two
sentences, `REST` is four sentences and the five closing lines, and `form`
is each row of the table in 3.1 followed by a blank line. Feed in
48-character slices, then `finish()`. Today: rows 2-4 hold `SAY` in a
spoken sentence; rows 6-8 return two sentences instead of six.

**A.3 What the voice is handed.**

```python
from spoken_text import speakable
speakable("SAY: Sélestat = say-lay-STAH\n\nStrasbourg Cathedral raised a tree in 1539.")
# 'S A Y: Sélestat = say-lay-S T A H\n\nStrasbourg Cathedral raised a tree in fifteen thirty-nine.'
speakable("The Dow closed at 48,712.35, up 1.2%.")
# 'The Dow closed at forty-eight,seven hundred twelve point three five, up one point two percent.'
```

**A.4 The examples against the rules.** For each `(query, script)` in
`script_generator.STYLE_EXAMPLES`: `split_sentences(script)`, count those
with `episode_length.count_words(s) > 25` (67 of 209), and those matching
`\s[-–—]\s|;|:` (57 of 209).

## Appendix B - Reference patterns for P1.2

Tested on the fifteen cases in P1.2 only. Adapt to the module's style.

```python
_OPEN = r"(?:[<«\[(*_`>][ \t]*){0,4}"
_CLOSE = r"(?:[ \t]*[>»\])*_`]){0,4}"

#: A pronunciation line on a line of its own, in any form a writer drifts into.
SAY_LINE = re.compile(
    r"(?m)^[ \t]*" + _OPEN + r"[ \t]*SAY[ \t]*[:=][ \t]*"
    r"(?P<name>[^\n<>=:(\[\]]{1,80}?)[ \t]*(?:=|:|->|→|\(|\bas\b)[ \t]*"
    r"(?P<say>[A-Za-z][A-Za-z'\- ]{1,159}?)[ \t]*\)?[ \t]*" + _CLOSE
    + r"[ \t]*(?:\n+|\Z)")

#: The same thing run into a sentence. The respelling must look like one
#: (hyphenated syllables), so ordinary prose with "SAY" and "=" is left alone.
SAY_INLINE = re.compile(
    _OPEN + r"\s*\bSAY\s*[:=]\s*"
    r"(?P<name>[A-ZÀ-Þ][^\s=:<>]{1,40}(?: [A-ZÀ-Þ][^\s=:<>]{1,40}){0,3})"
    r"\s*(?:=|:|->|→)\s*"
    r"(?P<say>[A-Za-z]+(?:-[A-Za-z]+)+(?: [A-Za-z]+(?:-[A-Za-z]+)+){0,3})\s*"
    + _CLOSE)
```

`SAY` is matched in capitals only and never case-insensitively: that is
what keeps "They say: ..." out. While streaming, a line that has started
with `SAY` and has not yet reached its newline is held, as an unfinished
`<<` marker is held today.
