# Audio deep dive 2: recon

Step 1 of `FAM-audio-quality-implementation-plan.md` (22 December 2026), whose
section 3 asks these questions before anything is changed. The plan was written
without sight of the repository. Read at `a1e9e02`. PROBLEMS.md §985.

Labels: **code** (read here), **measured** (a real run or bill, with its §),
**live** (production's `/api/health`, read once on 22 December at about 18:40
UTC, 18 hours after it started), **estimate**, **owed** (needs production's
database or the owner). Nobody listened to anything for this.

> **Since then, on `Main` (24 December):** scripts are written for the ear, on
> (§980, §981); every episode is finished to -16 LUFS and packed clearer, on
> (§983); joins are made on purpose and three voices are 12% quicker, on (§993), so
> Packet 3 below is no longer off; a new voice's recording can be tried on /admin (§982). So "nothing
> measures or sets LUFS" and D7 below are as they were on 22 December. The trials
> on this branch (§988, §989, §992) were run on the writing before that.

## What the plan did not know

1. **There is no Resemble service to lose.** FAM runs the open Chatterbox model
   (`chatterbox-tts` 0.1.7, weights baked into its own image) on a card it rents
   from RunPod. Resemble's closing does not switch FAM off. What is true is
   narrower: nobody maintains the model any more, so its faults are ours to fix.
2. **An episode costs about 1.2 cents, not 4.6.** The plan priced a Resemble bill
   and one small Claude call. The voice is $0.0053; the words, $0.0065, are three
   brief calls, a search and a writer (`docs/FINANCIAL.md` 0.2, estimate). So the
   plan's stacks B and C do not halve the cost of an episode: with the room they
   come to 3.3 and 3.5 cents, about three times today's.
3. **But the card is paid for whether anyone listens.** One always-on worker is
   about $420 a month (measured, §784). Below roughly **23,000 new episodes a
   month Voxtral would cost less than that worker**, and below 20,000 Fish would.
   **Live, FAM is far below that:** 217 episodes' audio was kept, and audio is
   kept a week, so about 900 a month are voiced, those voiced ahead included (a
   rough figure: one reading, and a full store drops the oldest). At 900 a
   month Voxtral is about $16, Fish $19 and even ElevenLabs v4 $100. Above the
   crossover FAM's card is the cheaper one, and the gap grows with size.
   `python tools/cost_model.py` prints both.
4. **The writers' room is partly built, on in production, and measured.**
   Shakespeare is not the writer. He is the editor in chief who plans the piece
   (`agents/editor.py`); a separate Haiku call writes it; Mclovin
   (`agents/supervisor.py`) checks every sentence against its sources and sends
   a bad one back. Planning before the draft was compared with no plan three
   times, 50 questions each, graded blind: **+0.03, +0.07 and +0.03 out of 5,
   none of them clear of chance** (§437, §527, §530).
5. **Most of workstream D exists**, much of it built this week and switched off
   until it is heard (§974-§978).

## The questions

| Question | Answer |
|---|---|
| The writer's prompt, and what calls it | `script_generator.SYSTEM_PROMPT` (`script_generator.py:880`), `writer_system` and `build_prompt`; called by `PodcastPipeline` in `pipeline.py`. "Shakespeare" is the planner in front of it |
| Its model | **Haiku 5.5** (`WRITER_MODEL`): low effort on a tap, medium when written ahead, and then through the Batch API at half price (`writer_for`, `script_generator.py:4163`). $0.10 in, $0.50 out per million |
| What the research packet looks like | Dated, graded passages, never the site's name. Shakespeare and Mclovin read it numbered by sentence (`P2.3`, `A1.1`): that is the "fact sheet with IDs". Search is Perplexity, then Parallel, then GDELT; **Exa was removed** (§274). Scores and prices arrive as live facts with a time |
| Chatterbox variant | The original English model, not Turbo or HD: `exaggeration` and `cfg_weight` both take effect (`tts.py:329`) |
| Settings per voice | One pair for every voice and category, **0.7 / 0.35, chosen by the owner by ear** (§854). Temperature 0.8. Seeded from the voice and the words. Never varied by section; a by-category register is built and off (§792) |
| One request or chunks | Chunks of whole sentences. Today mostly **one sentence a call**, by accident (§977). A call may run to 40 s and none here was cut off, so long requests are not what ended episodes mid-sentence; those causes were in the text and are fixed (§903, §921, §929) |
| How chunks are joined | 0.12 s, 0.35 s between sections, up to 1.5 s at the end; not trimmed, faded or matched. Packet 3 does all of that: built, off (§976) |
| Ellie and Sinco's recordings | Uploaded through `/admin` into the voice bank's database, with a rights record of three yes/no fields: consent, commercial use, synthetic voice cleared (`voice_bank.RIGHTS_FIELDS`). **Nothing says who recorded them or whether another company may clone them: owed, D2.** Five voices are in the bank, not two: Arthur, Filip, Sinco, Tom, Ellie |
| What Resemble bills | Nothing. RunPod billed $13.75-14.00 a day from 22 November to 4 December (measured, §784) |
| Checks already there | See the next table |
| Episode types | On a tap: search, Go Deeper, a myFAM tile. Written ahead: Trending and Start here (05:00 and 17:00 ET), DailyFAM's subjects (05:00), prefetch. Of those, scripts are voiced ahead too, only on the always-on worker's idle time (`voice_ahead.py`, §610, §783) |
| Caching | **Shared between listeners since the start.** The key is question, length, context and whether it searched (`pipeline.key_for`), never the listener; audio is kept per voice. Kept a week. So "write per topic and time window" is already how it works |
| Volumes | Live: 781 scripts and 217 episodes of audio kept; since it started, 10 searches and 27 scripts ahead of a tap. A real month is **owed**: in a Render shell, `python tools/usage_report.py --days 30`. `docs/FINANCIAL.md` 0.6 estimates about 3,300 new episodes a month at 100 listeners |
| What is switched on live | Agents all on (Shakespeare, his tandem draft, C3P0, Mclovin); one always-on voice worker, idle-time voicing on; writer Haiku, low on a tap and medium ahead. Live runs `10d0e2a`, from before Packet 4. **The voice packets' switches are not in `/api/health`**, so "off" in the next table is the code's default, not a reading |

## What the plan asks for that already exists

| The plan | Here | State |
|---|---|---|
| Producer, pitches | Shakespeare's plan; C3P0 and the brief choose the angle and the searches | On. Three pitches and a pick: not built |
| Fact checker | Mclovin: quotes, dates, superlatives, advice and mixed stories enforced; figures caught 85% with 1.48% false alarms, so counted only (§440). `figure_guard`, `score_guard` | On |
| Linter | `episode_contract.check` (the four parts, sentence and word limits, recap, question, repeats), `episode_quality.measure` | On |
| Gate: cut the body, keep the close | §929; one rewrite ahead of the tap | On |
| Ear editor, notes after the draft | Nothing reads the whole draft and gives notes | **Not built, not measured** |
| Category playbooks | `docs/journalism_playbook.md`, part 4, signed by the owner | On |
| Gold set and blind judging | `tools/editor_eval.py`: 50 frozen questions, paired, Opus blind | Built; costs $5-9 a comparison |
| Standing room | Mclovin's nightly review; `tools/drop_off.py`, `tools/editor_trial.py` | Partly |
| Tagged sections, not JSON | `STRUCTURED_FORMAT=tags` (§930) | Built, off: waits for the examples |
| Normaliser | `spoken_text.py`, `pronunciation.py`: about 1,800 respellings | On; what it still misread is fixed here, on since §995 (below) |
| Provider interface | `tts.TTSEngine`; `remote_voice.py` is one | On |
| Chunks of 2-3 sentences | `VOICE_CHUNKING=thought` (§975) | On since §1002, chosen by ear |
| Trims, pauses, fades | `VOICE_SEAMS=1` (§976) | On since §993 |
| Two takes, choose the closest | `VOICE_GATE=ahead` (§978): a second take only when the first is off. 95% of takes in range for 36% more voicing, where two of everything costs 110% more | Built, off, unheard |
| Transcript check | `voice_worker/transcribe.py`, Whisper on the same card | Built, not in the image |
| -16 LUFS mastering | **Nothing measures or sets LUFS** | Not built. An episode streams as it is made, so its loudness cannot be known before it plays: this needs a level per voice, not a master per episode |
| Last five words of the audio | Checked in the text, not in the sound | Not built |

## Where the plan disagrees with something the owner has decided

Nothing here was changed. Each needs a yes before it is.

| The plan | What stands |
|---|---|
| A hosted voice in production | "No hosted voices" (`[op-voice]`): per-character billing was judged to break writing ahead. Finding 3 is a real argument for looking again |
| L7: Ellie 160 wpm, Sinco 180 | The owner heard both on 21 December: Ellie sped up is on; **Sinco slowed "does not sound good" and stays as voiced**, about 206 (§973) |
| Exaggeration 0.6 and 0.55, cfg 0.35 and 0.4 | 0.7 / 0.35, by ear (§854) |
| Two takes on a tap | "Ahead only" (22 December, §978) |
| L11: audio only when someone taps | Written-ahead episodes are voiced ahead on idle time, by the owner's direction (§610) |
| E10: the close looks forward | "No forecasting", no tease, last line concrete (`[endings-do-not-tease]`) |
| E8: the nut graf ends on a road map | "No orienting" (`[speak-from-inside]`) |
| Lane 3: an editor between draft and voice on search | The first sentence is spoken while the rest is being written. Notes after the draft mean holding all of it: the first word is ready after 9.5 s today and the whole draft after 19.0 s (live, medians of 10 searches), so about 10 s more silence before the editor has even started |
| D6: withhold an episode | Nothing is refused for want of evidence (`[always-researched]`); the one exception is a game with no final score |
| 7.1, step 8: never voice a leftover symbol | Reported, still voiced: losing a sentence costs more than a symbol (`[voice-text-is-words]`) |

E1 and E5 are tighter than today (22 words a sentence against 25; three figures
an episode against two a sentence). They are not conflicts, but they change what
every episode is written to, so they are measured first.

## Done on this branch

- This file.
- `tools/cost_model.py`: the plan's Appendix A with FAM's figures, read from the
  code that owns them. The hosted prices are the plan's and were not re-checked.
- The plan's normaliser examples were run through `spoken_text.py`. Most were
  already right. These were not, and are now, **behind `VOICE_SPEAKABLE_TEXT`,
  on since §995**:

| Written | Said today | With the switch |
|---|---|---|
| $0.35 | zero dollars thirty-five | thirty-five cents |
| Dec. 3 | December three | December third |
| $3-$4 billion | three dollars-four billion dollars | three to four billion dollars |
| a $4.2 billion deal | ...billion dollars deal | ...billion dollar deal |
| -0.4% | "-zero point four percent" | minus zero point four percent |
| .25 percent | ".twenty-five percent" | point two five percent |
| hit .312 | ".312", unread | three twelve |
| #1, 4½, 1:27.4, CO2, 35¢ | symbols reach the voice | said |
| NVDA, AAPL, TSLA, GOOGL, MSFT, AMZN | letter by letter | the company |

Other tickers are still spelled: "ALL", "CAR" and "V" are companies and words.

## What should happen next

**1. Hear what is built.** Four packets are switched off waiting for an ear, and
they answer the plan's "choppy, not one story" directly. They are also arm A1 of
the bake-off: comparing a new voice with today's unfixed one would flatter it.

**2. The voice bake-off**, once the owner says a hosted voice may be considered.
It needs a key for each provider, and D2's answer for the cloned half.

**3. The writers' room: measure before building.** Planning ahead of the draft
has had three fair tests. What has not is notes *after* it, and three pitches
instead of one. Both fit `tools/editor_eval.py` as one more arm, for episodes
written ahead only, at about $7-9 on the owner's key. Build the room if it wins.

> **Done, 23 December (PROBLEMS.md §988):** it did not win. Notes +0.03 and the
> full room +0.07 out of 5 over 50 questions, neither clear of chance; accuracy
> alone rose, +0.17, with the notes. The room is not built. It added 0.65 cents
> an episode, not the 0.8 estimated here.
> Mclovin catches none of what its fact checker finds (§989); adopting that one
> part is the owner's decision, and needs his rule book changed. **Built and switched
> off (§990); the rule book was signed the same day (§991). Measured
> on 50 scripts (§992): 15 of the 16 real mistakes it found put right, $0.0019 a script.**

## Decisions

| | Question | What the repository says |
|---|---|---|
| D1 | Ceiling per listener a month | At 3 new episodes a day each: today $1.06, room + Voxtral $2.93. Shared episodes bring both down |
| D2 | Rights to clone the voices elsewhere | Not recorded. Until they are, preset voices only |
| D3 | A larger writer for shared episodes | Not compared yet. A Sonnet writer adds about 2-3 cents a batched script (`docs/FINANCIAL.md` 0.3) |
| D4 | Time to first sound | Search waits for its research, by decision; one was measured at 18.5 s (§602). The plan's 1.5 s is possible only where the audio is ready |
| D5 | One persona or two hosts | FAM writes one voice of prose and draws from five speakers; the script is shared between them. A host per voice would mean a script per voice, up to five times the writing |
| D6 | Withhold, or serve with a flag | Conflicts, above |
| D7 | Figures an episode | Today two a sentence, no limit an episode |
| D8 | Who listens | The owner's |
