# Voice quality: Phase 0 of the plan of 2026-12-21

What the voice quality plan asked to know before anything is changed: how the
audio is made today, a tool that measures it, first numbers, and three fixed
passages. Nothing a listener hears changed. PROBLEMS.md §977.

**Nobody has listened to anything here.** Every number is measured, not heard.

## What was found

1. **Most sentences are voiced alone, by accident.** FAM already has code that
   puts two or three sentences in one call. It holds back when the listener is
   about to run out of audio, and it works that out from the *tap*, not from
   the first sound (`pipeline.py:1404`). After a wait, it always believes the
   listener is running out. §602 corrected the same clock for the alarm
   (`note_headroom`, `pipeline.py:475`) and left this one.
2. **Three website samples need voicing again.** All three end on 2.9 to 6.5 s
   of silence, against the 1.5 s rule, and "Why Walking Might Be the Most
   Underrated Exercise" stops before its last sentence. The audio dates from
   before the fixes (§929, §931); a kept recording is never remade.
3. **"The angle." is a leaked label** (confirmed by the owner, 2026-12-21). `angle` is a planning
   field of the script marked "never spoken" (`structured_script.py:9`), and
   nothing stops the words if the writer types them.
4. **FAM hosts Chatterbox itself.** There is no Resemble API, so seed,
   temperature and FAM's own reference recordings are all available.
5. **1.2x is not a default.** The player starts at 1x and remembers a choice.

## The twelve questions

| # | Answer | Where |
|---|---|---|
| 1. Splitting | By whole sentences into chunks of 18-45 words, aiming at 28; the first sentence always alone; never across a section. Ships early after 2 s, or with under 3 s of audio in hand (finding 1) | `speech_assembly.py:75`, `:214`; `pipeline.py:1404`, `:1440` |
| 2. What is sent | Text, voice, the reference's fingerprint and the format, to FAM's own worker (Chatterbox English 0.1.7 on RunPod). The settings live on the worker: exaggeration 0.7, cfg 0.35, temperature 0.8, repetition penalty 1.2, min_p 0.05, top_p 1.0 | `remote_voice.py:588`; `voice_worker/synth.py`; `tts.py:343` |
| 3. Parameters | Seed: yes, set per chunk from the voice and the words, not per episode. Temperature: yes, fixed. Own reference: yes. Speed: none. Output: 24 kHz only. A call stops at 40 s of speech | `tts.py:393`, `:769` |
| 4. Joining | 0.12 s between chunks, **0.35 s between sections** (so 0.35 is not the sentence gap), up to 1.5 s at the end. Clips are **not** trimmed, faded or matched for loudness | `pipeline.py:320`, `:336`, `:1084`; `config.py:2754` |
| 5. `VOICE_REGISTER` | Built, off. A lively setting by category; a grave word forces the plain one for the rest of the episode | `voice_register.py:55`; `config.py:2716` |
| 6. Text | Respelled (`pronunciation.respell`), then written as said (`spoken_text.speakable`). Scores, money, percentages, dates and times are done. **A record is read as a score** ("They are 5-9" is said "five to nine") unless the words after it say record. SoFi is already respelled (`pronounce_data/audited.json:111`); Los Angeles is not, and the admin's own list is not visible from here. Labels: see below | `pronunciation.py:825`; `spoken_text.py:678`; `script_generator.py:4103` |
| 7. Tuning page | `/admin`, "How much feeling". It joins chunks without the 0.12 s and has no section gaps, so it does not sound quite like an episode | `expression_trial.py:245`; `app.py:7656` |
| 8. When | Streamed on tap; kept a week. An idle always-on worker voices scripts written ahead (at this check, none: "the always-on worker is busy"). The last measured wait in the log is one search at 18.5 s to first sound (§602); no fresh figure | `voice_ahead.py:260`; `pipeline.py:475` |
| 9. Player | Stretches time without changing pitch; untouched at 1x. Default 1x on web and iPhone | `static/index.html:17703` |
| 10. Voices | FAM's own uploaded clips: Arthur (default), Filip, Sinco, Tom, Ellie. No Resemble stock voices | `voice_bank.py:320` |
| 11. Cost | About half a cent of GPU for a 90 s episode (estimate: $0.58 an hour, 2.75x real time); one extra take costs its share | `metering.py:149`, `:159` |
| 12. Checks already here | A chunk said twice or squealing is taken again (§652, §856); chunk pace is evened out (`pace_level.py`); text that is not words is reported (§925); a phoneme recogniser for names (`voice_worker/hearing.py`). The "score check" is about sports scores in the text, not the sound | as named |

**Labels, tried one by one.** "Lede." and "Body." are stopped. "The angle.",
"Nut graf.", "The close." and "Angle: Dallas is back." all reach the voice.

## How often a sentence is voiced alone

`tools/chunk_plan.py` runs the app's own speaking path on a pretend clock over
the 14 example scripts (230 sentences). Simulated, one listener.

| Case | Alone today | Alone if counted from the first sound |
|---|---|---|
| Search, long wait, voice at 2.7x real time | 74% | 38% |
| Search, short wait, 2.7x | 66% | 38% |
| Tile written on tap | 59% | 38% |
| Kept script, voiced again | 53% | 28% |

**Corrected by §975.** This said the audio in hand never fell under 1.8 s.
That number is read after a chunk is added, so it hides a silence shorter than
the chunk. Counted when a chunk *arrives*, two of the 14 episodes already run
dry for a moment after the first sentence, and the change here makes it three.
See Packet 2.

## Real production audio: three samples, not the baseline

The website's three public samples, 2026-12-21. Hand-written; the site does not say which voice reads each.

| Episode | Sentences | Takes | Heard at a join | Carried by the clips | Pitch range | Takes within 1.5 semitones | Silence at the end |
|---|---|---|---|---|---|---|---|
| What Is FAM | 13 | 15 | 0.48 s, longest 1.00 | 0.26 s | 11.0 | 73% | 6.5 s |
| Why It Feels Like Time Moves Faster | 13 | 13 | 0.64 s, longest 0.78 | 0.47 s | 8.4 | 92% | 6.3 s |
| Why Walking Might Be... | 11, 10 said | 10 | 0.75 s, longest 1.11 | 0.61 s | 6.9 | 100% | 2.9 s |

About one take a sentence, as the plan heard. More than half the gap at a
join is silence the clips carry, not silence FAM adds: Packet 3 is real. Two
of the 15 takes may be a pause inside a clip rather than a join. No pace is
given: these were measured without caption times.

## The three passages, said each way

Chatterbox's own built-in voice, 0.7 / 0.35, one draw of each, on this
machine. **Not FAM's voices, and not listened to.**

| Passage | Cut | Takes | Length | Joins | Takes within 1.5 semitones | Takes within 10% pace | Pause inside a take |
|---|---|---|---|---|---|---|---|
| A race | a sentence at a time | 13 | 38.8 s | 12 | 46% | 62% | 0.24 s |
| | by thought | 3 | 34.6 s | 2 | 100% | 100% | 0.29 s |
| B collapse | a sentence at a time | 6 | 18.9 s | 5 | 0% | 83% | 0.24 s |
| | by thought | 2 | 18.8 s | 1 | 100% | 100% | 0.23 s |
| C canal | a sentence at a time | 9 | 36.3 s | 8 | 67% | 89% | 0.23 s |
| | by thought | 5 | 34.2 s | 4 | 80% | 80% | 0.30 s |

By thought there are far fewer joins, the takes sit closer together in pitch
on all three, and the voice makes its own full-stop pauses of 0.23-0.30 s,
inside the plan's 0.15-0.35 s. Pace was better on two and a little worse on C.
Do not read the percentages as the size of the gain: two or three long takes
cannot sit far from their own middle, and short takes vary more by nature.
The pitch range did not change with the cut. This supports testing Packet 2;
it does not settle it. Other settings were not run (Packet 5).

## Packet 1: on since 24 December (§974, §995)

`VOICE_SPEAKABLE_TEXT` (1; 0 is the way back) does two things. A script's part name typed as a
sentence is not said, captioned or kept ("Angle: Dallas is back." keeps its
sentence). A record is read as a record: "They are 5-9", "fell to 5-9", "a 5-9
start". A singular one ("Dallas is 5-9") is still read as a score: "the game
is 3-1" has the same shape.

Since §985 it also says right the figures the voice still misread: cents,
"Dec. 3", ranges of money, signs, fractions, averages, lap times and six
tickers. The table is in [`audio/RECON.md`](audio/RECON.md).

Always on, and silent: the exact text of every call to the voice is kept with
its audio, and `voice_measure.py --kept` uses it.

Before it went on, 3,229 sentences of scripts and notes were read with it off and
on: 118 changed, all for the better but one record it missed, since fixed. Still to
do for the packet's acceptance: twenty new episodes with no label in them, and the
owner's ear. Audio already kept with a
label in it stays as it is until it expires.

## Packet 2: on since 24 December (§975, §1002)

`VOICE_CHUNKING` has three values. `thought` is on: the owner compared them on
/admin and said it sounds better. `sentence` is how it was and the way back
("today" below). `joined` is those
chunks with finding 1 put right. `thought` is the plan's: a section is one
take, or takes of 200-350 characters when it is long, never across a section.
Simulated over the 14 examples, voice at 2.7x real time, one listener:

| Search, long wait | sentence | joined | thought |
|---|---|---|---|
| Sentences said alone | 74% | 38% | 29% |
| Sentences a take | 1.16 | 1.50 | 1.78 |
| Characters a take | 122 | 159 | 199 |
| Silences, all 14 episodes | 2 | 3 | 2 |
| Added wait for the first sound | - | none | none |

- **The first sentence still goes alone on a tap**, so the first sound is no
  later. The plan's "start when the whole lede is ready" would cost about 2 s.
  Audio made ahead gets the whole lede at once.
- **A take is sized to the audio in hand**: no bigger than can be made twice
  (the worker retakes a bad one) with two seconds to spare. On a slow or busy
  worker the takes shrink back towards today's. `joined` does not do this: at
  1.2x it makes 21 silences to today's 14.
- **Nothing was cut off.** A call may run to 40 s; the longest take here was
  15. Twenty long takes (passages A, B and C, at 0.7/0.35 and at 0.5/0.5, the
  built-in voice): a recogniser heard each to its last word. What it heard
  differently were names, "kerb", "a hundred and", and one "the" in passage
  A's last take at both settings, which needs an ear.
- **Pauses inside a take** were 0.23-0.32 s, inside the plan's 0.15-0.35.
- **At today's quicker pace** (§993) the silences are no more than before: 3 and 3
  at 2.7x, 1 and 1 at 4.6x.
- **Not done:** a whole real episode heard. /admin's How much feeling card says
  the same words each way ("Said").

## Packet 3: on since 24 December (§976, §993)

`VOICE_SEAMS=1` trims every clip to its speech, brings it to the level of the
episode's first, fades both ends over 8 ms, and makes the gaps the ones asked
for: `SEAM_GAP` 0.30 s, `SEAM_SECTION_GAP` 0.50 s, and 1.5 s after the last
word. The same 48 takes (built-in voice) joined each way, 39 joins:

| | Before | With it on |
|---|---|---|
| Heard gap within 0.05 s of 0.30 or 0.50 | 13 of 39 | 34 of 39 |
| Furthest from it | 0.35 s | 0.20 s |
| Loudness, furthest take from its episode's middle | 2.0 dB | 0.3 dB |

- **The five that miss carry sound, not silence**: a breath before "Half the
  track", or the last click of a consonant. The plan's 40 dB line keeps them on
  purpose; cutting deeper would cut words.
- **No words lost at the ends**: across the 38 takes at 0.7/0.35 a recogniser
  found none missing from either end.
- **Room tone** (the plan's hypothesis): the pauses inside a clip sit near -58
  dBFS, close to silence already. `voice_takes.py --rejoin DIR --out DIR --bed
  -58` makes the version with it, to be compared by ear.
- A kept script now remembers where its sections start, so one voiced again
  gets its 0.50 s too. Scripts kept before this have none until rewritten.
- To hear: /admin's Pauses card, "New, not on".

## Packet 4: built, switched off (§978)

`VOICE_GATE` holds every take against the ones before it in its episode. One
that is more than 1.5 semitones off in pitch, further off in pace than levelling
can bring back, has wrong words, or carries a stray sound at either end is read
again from another seed, twice at most (`VOICE_GATE_RETAKES`). The one with the
least wrong is used, and an episode that had to keep a failing take is on
/admin. `ahead` does this only when nobody is listening; `all` does it on a tap
too, but only while the audio in hand outlasts the retake, so never for the
first take.

90 takes of passages A, B and C, a thought at a time, three draws of each
(built-in voice). The gate rows play every order the draws could have come in,
the three passages weighted equally:

| | Takes read again | Extra voicing | Within 1.5 semitones | Within 10% pace |
|---|---|---|---|---|
| Today's seeds, no gate | 0 | 0 | 74% | 92% |
| One retake | 31% fail | 23% | 89% | 92% |
| **Two retakes** | 31% fail | 36% | **95%** | 93% |
| One seed an episode, no gate | 0 | 0 | 71% | 99% |
| Temperature 0.6, no gate | 0 | 0 | 80% | 95% |
| Temperature 0.6, two retakes | 24% fail | 34% | 100% | 93% |

- **One seed per episode does nothing for pitch** (71% against 74%, inside the
  noise). The same seed with different words is a different performance.
  `VOICE_SEED=episode` exists and is recorded with the audio; not recommended.
- **Temperature 0.6 may help a little** (24 of 30 takes against 22: also inside
  the noise), and its pitch range is no narrower. Whether it is duller is for
  the ear: "Variety" on /admin's "How much feeling" card.
- **Cost of two retakes**: about a third more GPU time. Audio is made ahead only
  on an always-on worker that is idle (`voice_ahead.py`), so there it adds no
  bill: about a quarter fewer episodes are made ahead in the same idle time. For
  an episode finished after its listener left, about 0.2 cents, in the ledger.
- **The plan's pop check fails nothing.** It marked 24 of the 48 earlier takes, and
  clean recordings of a person too. Pops are counted, not acted on.
- **Words**: nothing missing or said twice in any of the 90. In 7 the recogniser
  heard one word as another ("felt" as "installed", "Half the track" as "Off the
  track"). It cannot be said from here whether the voice slurred them or the
  recogniser misheard; with the word check on, each would be read again.
- **The word check needs a rebuilt worker** with
  `VOICE_TRANSCRIBER=openai/whisper-small.en`, about 1 GB more. RunPod builds
  from `Main` with no arguments, so that is the ARG's default in
  `Dockerfile.voice`: a one-line change once the gate is wanted. The
  retakes need any worker built from this commit. An older one ignores the seed;
  the gate notices and stops asking.
- **Not met yet**: the plan's acceptance is 20 real episodes in FAM's voices.
  `voice_measure.py --kept` prints what the gate did to each.

## Packet 5: the settings heard again (§979)

100 takes: passages A, B and C, a thought at a time, two draws at each setting,
first readings only (built-in voice; the passages weighted equally).
"Distance" is semitones from the middle of the take's own episode.

| Setting (exaggeration / cfg weight) | Within 1.5 semitones | Average distance | Within 10% pace | Pitch range |
|---|---|---|---|---|
| 0.5 / 0.5 (the old neutral) | 56% | 1.26 | 89% | 17.0 |
| 0.6 / 0.4 | 67% | 0.99 | 100% | 16.6 |
| 0.65 / 0.4 | 84% | 1.04 | 100% | 16.5 |
| **0.7 / 0.35 (today)** | 78% | 1.07 | 91% | 16.6 |
| 0.75 / 0.3 (Lively) | 79% | 0.98 | 88% | 16.6 |

- **Nothing here separates the settings.** Against today, no setting's average
  distance differs by more than 0.2 semitones, with a 95% interval of about
  0.6 either way; no pitch range by more than 0.6, about 1 either way. Twenty
  takes a setting would show a large difference and cannot show a small one.
- **"A calmer setting is more stable" is not supported.** The calmest was, if
  anything, the least steady.
- **Recommendation: stay at 0.7 / 0.35** unless the ear prefers another. If it
  wants a little less, 0.65 / 0.4 was at least as steady. Steadiness comes from
  Packets 2 to 4, not from this.
- **Keep `VOICE_REGISTER` off**: Lively measured no livelier than today, and it
  changes the setting inside an episode at the first grave sentence, which the
  plan rules out.

**To choose, in FAM's voices:** /admin, "How much feeling", with the card as it
opens: the three passages, a thought at a time, even gaps and re-reading on, the
plan's five settings ticked. One press says all fifteen. Each take shows its
pitch and pace, and the table adds up every voice tried, first readings only, so
retakes do not flatter a setting. It needs a voice worker built since §978 to
read a take again; an older one is said to be.

## Packet 6: write for the ear, on (§980, §981)

`WRITE_FOR_EAR=1`. The rules are in one place, `ear_rules.py`, said to every
writer, shown by ten rewritten examples (`examples/ear/`) and counted by code.

**Today's writing**, from 126 real episodes kept in the logs of earlier paid
runs (mostly sport; many written before figures went into digits):

| | Fixed-length writer (63) | Browse writer (63) | The plan's limit |
|---|---|---|---|
| Words a sentence | 15.8 | 15.2 | 14 |
| Episodes with a sentence over 24 words, or over 14 on average | 57 | 50 | 0 |
| Episodes with three long sentences in a row | 28 | 33 | 0 |
| Episodes with two figures in one sentence, or three close together | 47 | 43 | 0 |
| Sentences of six words or fewer, per episode | 1.2 | 0.4 | 4 (one in each part) |
| Dashes, semicolons or brackets | 1 | 1 | 0 |

The plan's figure was about 17 words a sentence; these say 15 to 16. The
browse writer is the one to change most: it almost never says anything short.

What the plan left open, and what was chosen:

- **"Long"** is over 14 words, the average it asks for.
- **A figure** is what a listener has to hold. Dates, years, clock times and
  names (Apollo 13) are not counted; a score or a range is one.
- **"Two per chunk"** is counted over any run of sentences up to 350 characters
  in one part, since a chunk can start anywhere.
- **More sentences in each part**, same words: the old counts would have cut
  short sentences off unspoken.
- **At a tap** nothing is rewritten: that would cost the listener a wait or a
  fact. Episodes made ahead already get one rewrite when they break a limit;
  these count towards it, so more of them will be rewritten.

**Found on the way, about Packets 2 and 3.** Where a new part of an episode
starts was being lost between the writer and the voice, so a tap would never
have had the longer pause between parts, nor thoughts cut at them. The trial
page was right; a real episode would not have been. Fixed for when those two
are switched on. Until then nothing sounds different. It also means the pause
between parts added on 16 December has never been heard.

**First ten episodes, written both ways (23 December): not good enough yet.**
Sentences fell from 15.7 words to 12.8 on average and lengths held (median 81
seconds, longest 89). But only two of ten passed all the rules that must always
pass. Most missed because some part had no short sentence. The writer was then
reminded beside each part, and the one rewrite made ahead was given more room.

**Second ten: closer, not there.** Six of the seven episodes made ahead kept
every rule. None of the three searches did, because a tap has no rewrite. The
six that passed average 9 words a sentence, and some short sentences are there
only for the rule ("Vasseur is gone."). The owner kept the rule: one short
sentence in every part. The writer is now told that one is enough, that it must
carry a new fact, and to keep the rest at 10 to 18 words.

**Third ten: better to read, fewer keep every rule.** 11.5 words a sentence and
only one choppy script, but 4 of 10 keep every rule. The six that do not are
missing a short sentence in the opening, the second part or the close. More
rewording trades one fault for the other, so two pairs were voiced in the
model's built-in voice for the owner to compare.

**Heard, 23 December.** The owner compared a spacewalk and a Fed episode, each
said both ways, and said "New rules sound better". It is on by default from
§981. That is the plan's own test of preference; its other one, every rule kept
on all ten, is not met and was accepted as it is. `WRITE_FOR_EAR=0` is the way
back. Heard only in the model's built-in voice: listen to a few in FAM's.

**A risk to listen for:** in §629 short-sentence before-and-after pairs were
marked lower for storytelling. The examples here mix long and short for that
reason. Prefer them by ear, not by the count.

**To test:** `tools/length_eval.py --arms ear`, through the Writing run
workflow. Ten episodes, each written both ways from one piece of research.

## Packet 7: the reference voice, ready to record (§982)

The recording needs a person, so it waits for one. Everything round it is done:

- `docs/REFERENCE_VOICE.md` is the sheet for the speaker and a draft of the
  written permission.
- /admin > Voice bank > **Try a new recording** takes the 8 to 10 takes. Each is
  trimmed to its first and last word and measured: length, clipping, long
  pauses, the room, evenness, and how far the voice moves in the first six
  seconds. Then the ticked ones are cloned on passages A, B and C, at 0.7 / 0.35
  and 0.5 / 0.5, beside a voice FAM has, with the plan's numbers in one table.
- A take is not a voice until it is added, and cannot be cloned at all without
  the three permissions ticked.

**What adding it does.** It joins the voices FAM has: listeners can pick it, and
new episodes are drawn from all of them. The plan says "one everyday
reference". Making it the only everyday voice means removing the others, which
is the owner's to decide.

**The lock** exists: a voice's recording cannot be replaced under its name, since
kept episodes would replay in another voice. A new recording is a new voice.

**Not built:** a second, livelier recording for sport. `VOICE_REGISTER` chooses
settings by category, not voices. It is worth building only once the first
recording has been heard and is not enough.

## Packet 8: the finish, on (§983)

`VOICE_FINISH` (1; 0 is the way back) puts every clip through rumble cut below 70 Hz, light 2:1 compression and one loudness, -16 LUFS. It runs clip
by clip, so a tap still streams, and no clip changes length. Four episodes in the
built-in voice:

| | Before | Finished |
|---|---|---|
| Loudness | -17.3 to -18.0 LUFS | -15.9 to -16.3 |
| First clip | | within 0.2 of the target |
| Time added | | 0.07 to 0.18 s a clip |

The meter agrees with ffmpeg's to 0.02 LUFS.

**Found: storing an episode dulls it.** Opus's speech mode, used since §237, hands
back 4 to 8 kHz 3 to 7 dB quieter: "s", "t", "f". More bitrate does not fix it (the
same at 48 kbps). `AUDIO_OPUS_MODE=clear`, now the default, keeps that band within half a dB for
8 to 21% more bytes. The plan guessed the voice itself was thin; part of it is this.

**To hear:** /admin's Finish card, one reading five ways. **Heard, 24
December:** of four clips the owner chose the finished, clearer one *without*
added warmth, so warmth is 0. Still to hear: FAM's own voices, and -16 against
other apps on a phone. An episode
is one channel and a phone plays it on both speakers, so -16 sounds a little louder
than a stereo podcast at -16.

Peaks leave the chain under -2 dB and come out of Opus between -1 and 0. The plan
asked for -1 at most: true before packing, not always after.

## Packet 9: pace at 1x, on (§984, §993)

**Chosen, 24 December.** Of four clips of one real FAM voice the owner said "Clip 3
feels right" (shorter pauses, 12% quicker) and then "Yes, switch it on". Per voice,
from the rates measured in production on 15 December:

| Voice | Words a minute, measured | Speed | About, with shorter pauses |
|---|---|---|---|
| Ellie | 131 | 1.22, as before | 171 |
| Tom | 161 | 1.12 | 193 |
| Filip | 162 | 1.12 | 194 |
| Arthur | 175 | 1.12 | 210 |
| Sinco | 206 | 1.0, the quickest already | 220 |

The last column is an estimate (7% for the pauses): measure it with
`python tools/length_calibrate.py --days 7` once a week of new audio is kept.

- **Episodes get shorter**, words unchanged: about a sixth for Tom, Filip and Arthur.
- **A little less in hand on a tap.** `chunk_plan.py`, 14 episodes: 3 short silences
  instead of 2 on a 2.7x card, 1 and 1 on a 4.6x one.
- **The way back:** `VOICE_SEAMS=0`, and the voice's line out of `voice_speed`.
- **This does stretch the voice** by 12% before it is kept, so the plan's "unstretched
  audio" is met for Sinco only. The Pace card's quicker recording is how the rest get there.

1.2x is nobody's default: the website and the iPhone app both start at 1x and
keep the listener's choice. The owner listens at 1.2x because the voices "feel
slow" (24 December), so the plan's second branch applies: fix it at the source.

**What makes it slow.** The three public samples, real FAM voices:

| Sample | Syllables a second, talking | Silence | Words a minute |
|---|---|---|---|
| What Is FAM | 5.6 | 21% | 204 |
| Why It Feels Like Time Moves Faster | 6.4 | 16% | 223 |
| Why Walking Might Be... | 5.8 | 18% | 182 |

- **Silence is a real part of it.** Holding every pause to 0.30 s takes 6 to 8% off
  an episode without touching a word. That is `VOICE_SEAMS` (Packet 3).
- **The voices differ**, so one speed for all is wrong. Ellie already plays at 1.22.
- **The feeling settings do nothing for pace**: 6.2 to 6.4 syllables a second at all
  five of Packet 5's.
- **A voice talks at its recording's pace, about half as strongly.** The built-in
  voice, copied from its own speech played at other speeds (pitch kept):

| Recording's speed | A race | B collapse |
|---|---|---|
| 0.75 | 5.4 | 5.4 |
| 1.0 | 6.1 | 7.0 |
| 1.2 | 6.8 | 7.8 |

  Syllables a second, two or three takes a cell: the direction is clear, the size
  is not exact. This is pace at the source: nothing made is stretched afterwards.

**To go further, a voice at a time:** /admin > Voice bank > Pace says one reading five
ways: now, as it was, shorter pauses only, shorter pauses with a 1.25x recording,
and 12% quicker than now. Prefer the recording way if it still sounds like the
voice. It would go in as a new voice, since a voice's recording is locked.

**The gaps** in Packet 3 (0.30 and 0.50 s) are for 1x, as the plan asks.

## The tools

| | |
|---|---|
| `tools/voice_measure.py` | The numbers, per take and per episode, as JSON and a readable summary. Reads kept episodes, a folder of takes, or one file. Pitch agrees with Praat within a semitone on 99.3% of frames |
| `tools/voice_takes.py` | The same words cut several ways at several settings, clip by clip |
| `tools/voice_passages.json` | The fixed passages: A a race, B a collapse (both from the tuning page), C the Suez Canal |
| `tools/chunk_plan.py` | The table above |

Limits. "Level" is average speech level; `lufs` is the whole episode's loudness. A "pop" is a hint: the
detector marks one in clean recordings of a person too. A take of one short
sentence naturally sits further from the episode's middle than a long one, so
the 1.5-semitone gate is stricter on short takes.

## Still owed: the baseline

The plan asks for ten current episodes across every voice. They are in
production's store, which this work could not reach. Once these files are on
the server, in the Render shell:

    python tools/voice_measure.py --kept 12 --out /tmp/baseline
    python tools/voice_takes.py --out /tmp/takes --voice arthur-english --voice ellie-scottish

The first only reads. It takes the newest episodes dealt round the voices, so
check that two grave and two sport stories are among them. The second uses a
few minutes of the voice worker.

## What this changes in the plan

- **Packet 1**: smaller than written. Block the labels, read records as
  records. SoFi is done; add Los Angeles only if the owner hears it wrong (a
  respelling that is not needed makes a name worse).
- **Packet 2**: built both ways, see above.
- **Packet 3**: built, see above.
- **Packet 4**: built, see above.
- **Packet 5**: the page is built and the settings measured, see above.
- **Packet 6**: on, see above.
- **Packet 8**: on, see above.
- **Packet 7**: ready to record, see above. **No reference has a rights record in
  this repository**, so the written permission comes first.
- **Packet 9**: the owner finds 1x slow; see above.

## For Brady

1. ~~Is "The angle." a leaked label?~~ Yes (2026-12-21).
2. Answered: 1.2x because the voices feel slow. Next: each voice's pace, by ear.
3. How much longer may a tap wait for better sound? Suggested: none.
4. ~~Does the gate run on a tap, or only for audio made ahead?~~ Ahead only
   (2026-12-22): `VOICE_GATE=ahead`, two retakes, once it has been heard.
5. ~~Is recording a purpose-made voice on the table now?~~ Yes (2026-12-24).
   Who is the speaker, and does the new voice join the others or replace them?
6. The loudness target: -16 LUFS is built. Right beside other apps?
7. The everyday setting. Recommended: stay at 0.7 / 0.35 (Packet 5, above).
