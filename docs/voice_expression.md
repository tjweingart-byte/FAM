# More feeling in the voice: the levers, and how to pull each

PROBLEMS.md §790. The owner, 12.6: "a lot of the time it sounds pretty
monotone and there's not enough excitement in the voices". Nothing below has
been heard by the session that wrote it - there is no GPU in a build
container - so every step ends in listening, on /admin's **Voice bank ->
How much feeling**. Checked against the code 2026-12-13 (§790-§879):
today's setting is **0.7 / 0.35** (§854), the register table and the
writing note are still off.

## Why it is flat

| Cause | Where |
|---|---|
| Every sentence was read at Chatterbox's neutral setting, `exaggeration` 0.5 and `cfg_weight` 0.5 (0.75 / 0.3 from §812, 0.7 / 0.35 since §854) | `tts.CHATTERBOX_GENERATION` |
| The delivery is copied from the **first six seconds** of each voice's recording (timbre from the first ten) | chatterbox 0.1.7, `ENC_COND_LEN`, `DEC_COND_LEN` |
| A colon, a semicolon, an ellipsis and a dash all reach the voice as commas; only `. , ? !` are performed | chatterbox `punc_norm`, `spoken_text._dashes` |
| The twelve house examples hold no `?` and no `!`, and eleven sentences past forty words (§790's count; a plain split on `. ? !` finds 18 on 2026-12-13) | `examples/*.txt` |

## The trial (built; it changes nothing)

/admin -> Voice bank -> **How much feeling**. Pick a voice and a passage,
press **Hear them**: the same words at today's setting and the
`expression_trial.STEPS` that differ from it - the old neutral 0.5/0.5,
0.6/0.4, 0.65/0.4, 0.75/0.3 and 0.9/0.3 (not ticked) - plus any two numbers of your own inside
`tts.GENERATION_BOUNDS` (exaggeration 0.25-1.5, cfg_weight 0-1). "Variety"
says every take in the run at a calmer temperature (0.8 today, §978). Each
passage comes **as written** (a house example) and **for the voice** (the
same facts in shorter sentences with a question in the middle), so the
writing lever can be heard too. A take is cut, respelled, seeded and
pace-levelled as an episode is, and kept nowhere.

Since §979 the card opens on the voice plan's test: its three passages in one
press, a thought at a time, with even gaps and a take that does not match read
again (`VOICE_CHUNKING=thought`, `VOICE_SEAMS`, `VOICE_GATE`, whatever the
server has them set to). Pitch and pace are measured beside each take and added
up per setting. What was measured: `docs/VOICE_QUALITY.md`, Packet 5.

It needs a voice worker built from this commit: an older one ignores the
settings, and the page says so instead of playing four identical takes.
RunPod rebuilds the worker when the change reaches `Main`.

Listen for three things, in more than one voice:

1. the race result lifts;
2. the collapse does **not** sound cheerful - one setting is applied to
   every episode, including the grave ones;
3. no word slurs, repeats or changes accent (§176, §652 are what higher
   settings put at risk), and the words-a-minute figure has not run away.

## Lever 1: the recordings (no code, probably the largest effect)

Chatterbox takes how a voice *delivers* from the first six seconds of its
recording. A calm read there gives calm episodes at any setting.

1. Record 15 to 20 seconds. Start speaking at once. Read something in the
   register episodes should have - the trial's race passage "for the voice"
   is a good script - with the energy you want back.
2. /admin -> Voice bank -> **Add a voice**, under a **new id** (`maya-lively`),
   so the old one stays to compare with. A Voice Memo is fine; the page
   trims the silence and levels it.
3. In **How much feeling**, play the same passage at today's setting in the
   old voice and the new one.
4. Keep the better one and remove the other. Episodes already kept in a
   removed voice keep their audio; unheard ones draw again. The house voice
   is the oldest in the bank, so a new recording becomes the house voice
   only when the older ones are gone.

Workers are sent a new recording on the first request that needs it. Nothing
is deployed.

## Lever 2: the two settings (two numbers, after listening)

**Pulled, 12.8 (PROBLEMS.md §812):** the owner heard the trial and adopted
"Lively", 0.75 / 0.3, for every voice. **Eased, 12.10 (§854):** 0.7 / 0.35,
Lively being "just a little too excited" - today's value in
`tts.CHATTERBOX_GENERATION`. Step 4 below (every name heard again at the new
setting) has no section recording it.

1. Choose the setting in the trial, across every bank voice and all three
   passages.
2. Change `exaggeration` and `cfg_weight` in `tts.CHATTERBOX_GENERATION`,
   and the same two numbers where tests pin them
   (`tests/test_voice_expression_790.py`, `tests/test_chatterbox_engine.py`).
3. Ship it to `Main`. **The worker holds the numbers** - an episode's
   request carries none - so the change is heard when RunPod has rebuilt
   the worker, not when the app restarts.
4. Afterwards: /admin -> How names are said -> **Hear every name**, since
   about 1,800 respellings were tuned by ear at 0.5; and
   `python verify_voice.py --fingerprint` on the card for drift.

Audio kept before the change stays as it was for its week; nothing is
re-voiced.

## Lever 3: more feeling for some episodes than others (built, off)

`voice_register.py` (§792). A table in code maps an episode's category to a
**register**: sport (the whole branch) and entertainment (film, television,
music industry, celebrity, video games, performing arts) are *lively*; every
other category is today's. No model chooses it: the category is the one the
episode already has (Nando's placement or the brief's while it is written,
the stored node on a replay of a kept script).

Grave wins and stays. A death, an assault or a funeral in the question, the
title, the brief's subject or any sentence puts the episode in today's
register from that sentence to its end (`GRAVE_WORDS`, whole words, with a
short list of everyday phrases such as "sudden death" taken out first).

To turn it on, after listening on the trial card:

1. Pick the step you liked for the race passage: `warmer` (0.65 / 0.4),
   `lively` (0.75 / 0.3) or `most` (0.9 / 0.3) (`expression_trial.STEPS`).
   Today's base is already 0.7 / 0.35 (§854), so `warmer` is now *less*
   lively than the base in exaggeration.
2. Set `VOICE_REGISTER=<that step>` on the server (Render, `fam`), and
   redeploy. Empty is off, and off the voice is called exactly as before.
3. The voice worker must be the image built after §790 (it reads the
   `generation` field). An older one ignores it and speaks today's settings;
   the server notices, logs it once, and stops asking for ten minutes
   (`remote_voice` `GENERATION_IGNORED_SECONDS` 600).

The trial card on /admin says whether it is on, at which numbers, and which
categories are lively.

What it does not do: re-voice audio already kept. An episode is voiced once,
whole, and kept whole for a week, so a replay is always the one register it
was made in and the kept audio's key did not need to change; episodes kept
before the switch play as they were until they expire.

## Not recommended

- **Temperature** above 0.8: more variety and more drift; the seed makes a
  bad take permanent.
- **Chatterbox Turbo**: it drops `exaggeration` and `cfg_weight` altogether;
  its tags are `[laugh]` and `[cough]`, not excitement.

## The writing (built, off, to be measured)

> **Current (PROBLEMS.md §980):** `WRITE_FOR_EAR` covers this and more, and wins
> when both are on. See `docs/VOICE_QUALITY.md`, Packet 6.

`VOICE_SHAPE=1` adds one format rule to the writer's instructions
(`script_generator.VOICE_SHAPE_NOTE`): the four marks the voice performs, a
turn in its own sentence, short sentences where the piece turns, a question
in the middle, a rare exclamation mark. `examples/candidates/2-miracle-on-ice.txt`
is an example written that way. Neither is in front of the writer. Measure
first, in a new folder, through the Writing run workflow:

    tools/editor_eval.py --freeze --dir writing-run/voice
    tools/editor_eval.py --run --arms none,none_voice_note,none_voice --dir writing-run/voice
    tools/editor_eval.py --compare none_voice_note,none --dir writing-run/voice
    tools/editor_eval.py --compare none_voice,none --dir writing-run/voice

each with `AGENTS=1 EDITOR_AGENT=1` in the workflow's settings box. The
grader marks the writing, not the sound: the trial's two wordings are how
the sound is judged.

## Related since

- A loud, high note sung after an episode's words: found, retaken or
  silenced (§856); a written "Hmm." and a sung note that broke (§879).
  Rule `[voice-expression]`.
