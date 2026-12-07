# More feeling in the voice: the levers, and how to pull each

PROBLEMS.md §790. The owner, 12.6: "a lot of the time it sounds pretty
monotone and there's not enough excitement in the voices". Nothing below has
been heard by the session that wrote it - there is no GPU in a build
container - so every step ends in listening, on /admin's **Voice bank ->
How much feeling**.

## Why it is flat

| Cause | Where |
|---|---|
| Every sentence is read at Chatterbox's neutral setting, `exaggeration` 0.5 and `cfg_weight` 0.5 | `tts.CHATTERBOX_GENERATION` |
| The delivery is copied from the **first six seconds** of each voice's recording (timbre from the first ten) | chatterbox 0.1.7, `ENC_COND_LEN`, `DEC_COND_LEN` |
| A colon, a semicolon, an ellipsis and a dash all reach the voice as commas; only `. , ? !` are performed | chatterbox `punc_norm`, `spoken_text._dashes` |
| The twelve house examples hold no `?` and no `!`, and eleven sentences past forty words | `examples/` |

## The trial (built; it changes nothing)

/admin -> Voice bank -> **How much feeling**. Pick a voice and a passage,
press **Hear them**: the same words at today's setting and three livelier
ones (0.65/0.4, 0.75/0.3, 0.9/0.3), plus any two numbers of your own. Each
passage comes **as written** (a house example) and **for the voice** (the
same facts in shorter sentences with a question in the middle), so the
writing lever can be heard too. A take is cut, respelled, seeded and
pace-levelled as an episode is, and kept nowhere.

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
3. In **How much feeling**, play the same passage at **Today** in the old
   voice and the new one.
4. Keep the better one and remove the other. Episodes already kept in a
   removed voice keep their audio; unheard ones draw again. The house voice
   is the oldest in the bank, so a new recording becomes the house voice
   only when the older ones are gone.

Workers are sent a new recording on the first request that needs it. Nothing
is deployed.

## Lever 2: the two settings (two numbers, after listening)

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

## Lever 3: more feeling for some episodes than others (not built)

One number for every episode is the limit of lever 2: what suits a final
score is wrong for a death. The engine and the wire already take a setting
per request (`ChatterboxEngine.synth(generation=)`, the worker's
`"generation"` field), and the prepared recording is cached per
exaggeration. What is left to build, once lever 2's listening says which
settings are safe:

1. a register per episode, decided in code from its category
   (`app._episode_category`): a short table, lively for sport and
   entertainment, today's for everything grave, nothing a model chooses;
2. `pipeline._synth` and `RemoteChatterboxEngine.synth` passing it on, and
   the echo check `trial` already makes;
3. the kept audio's key gaining the register, so a replay never mixes two.

## Not recommended

- **Temperature** above 0.8: more variety and more drift; the seed makes a
  bad take permanent.
- **Chatterbox Turbo**: it drops `exaggeration` and `cfg_weight` altogether;
  its tags are `[laugh]` and `[cough]`, not excitement.

## The writing (built, off, to be measured)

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
