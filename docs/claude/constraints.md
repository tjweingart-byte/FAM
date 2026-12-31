# Settled constraints

> Moved verbatim from `CLAUDE.md` (2026-09-28, PROBLEMS.md §168). `CLAUDE.md`
> keeps one line per rule and loads every session; this file keeps the
> reasoning and history and is read on demand. Each rule starts at a
> `<!-- rule:ID -->` marker, and `CLAUDE.md` cites the same ID in brackets -
> `grep -n 'rule:ID' docs/claude/*.md` jumps to it.
> `tests/test_claude_md.py` fails if the two sets of IDs ever disagree.

## Constraints that are settled — do not undo without discussing

<!-- rule:no-audio-files -->
> **Current (PROBLEMS.md §983):** `AUDIO_OPUS_MODE=clear` packs with libopus's `lowdelay` mode instead of `voip`, which gives back 4 to 8 kHz 3 to 7 dB quieter; same bitrate, 8 to 21% more bytes. The default since the owner heard both; kept episodes stay as packed. `VOICE_FINISH` (on; 0 is the way back) finishes every clip before it is streamed or kept, so a tap and its replay sound alike.
> **Current (PROBLEMS.md §294):** a player that cannot decode an Opus stream
> but can decode a whole Ogg Opus file (`decodeAudioData`, Safari mostly -
> probed once with 0.1 s of silence) asks `fmt=pcm&link=1` and is handed the
> same signed link; it streams PCM when there is no file, and its fallback
> is PCM. A replay still streamed as PCM is counted in `/api/health` →
> `audio.links.pcm_replays`.
>
> **Current (PROBLEMS.md §293, at the owner's direction):** nothing of an
> episode's audio is written to the server once the bucket holds it. With
> `AUDIO_STORE=r2`, `episode_audio` keeps the object's name, sentences,
> starts and length - never the bytes; the hot copy is gone. A streamed
> replay reads the object and writes nothing back. An upload is tried three
> times (`cache.UPLOAD_RETRY_SECONDS`); one that still fails keeps nothing,
> is recorded on /admin, and the episode is voiced again on its next play.
> The hourly sweep uploads any row from before and empties every local copy
> of audio the bucket holds. With no bucket (staging, a laptop) the row is
> still the only place audio can live. Statements below about a hot copy
> are superseded.
>
> **Current (PROBLEMS.md §252, at the owner's direction):** "no audio files
> to the client" is reversed for replays. The owner's reasoning: the rule
> was made before the backend was understood, and its guardrails cost more
> than they protect. A client that decodes Opus asks with `link=1`; a replay
> whose Opus is in the bucket is answered with JSON - a link signed for
> `AUDIO_LINK_SECONDS` (300) to the Ogg Opus file, its true length, its
> sentences and starts - and reads the file from R2, which charges nothing
> to send, instead of through Render, which charges $0.15 a GB. The gate,
> the allowance, the play and the ledger happen before the link is made,
> exactly as before a stream; what is given up is that, for its few
> minutes, whoever holds the link can read that one file, and a device can
> keep it. A **first play still streams as it is voiced** - there is no file
> until the episode is whole - and that is what remains of §1. `fam-audio.js`
> turns the file into the stream's own packets (`oggOpus`), so seek, speed,
> captions and the offline shelf cannot tell the two apart; a link that will
> not play before its first sample is streamed instead and counted
> (`link_failed`, `/api/health` → `audio.links`). `AUDIO_LINKS=0` streams
> everything as before. Statements below that no URL to an object is ever
> handed to a client are superseded.
>
> **Current (PROBLEMS.md §242, at the owner's direction):** a client that can
> decode Opus asks for it (`/api/audio?fmt=opus`) and receives "fam-opus v1":
> length-prefixed Opus packets as they are encoded, then an end marker with
> the episode's true length (`audio_codec.py` has the format; `fam-audio.js`
> decodes it with WebCodecs). A kept Opus episode is **passed through as
> stored** - no decode, no re-encode, no second generation of loss - and
> anything else is encoded at the edge 20 ms at a time, so first audio is not
> delayed. About a sixteenth of PCM's bytes. It is still a stream, decoded as
> it arrives, and nothing is written - which is what this rule protects (§1,
> §239). `fmt=pcm` is unchanged and remains what every installed client and
> every client that cannot decode Opus gets; a rate Opus cannot carry, a
> server without PyAV, or `AUDIO_STREAM_OPUS=0` answers a request for Opus
> with PCM and without `X-FAM-Audio-Format: opus`, and the player follows the
> header. This supersedes "the client still receives raw PCM and nothing
> else" below; the iOS app reads the same format (`IOS_APP.md`).
>
> **Current (PROBLEMS.md §237, at the owner's direction):** kept audio is
> packed as **Opus at 24 kbps** (32 until the owner chose 24) (`audio_codec.py`; `AUDIO_CODEC=zlib`
> restores §132's packing) and decoded back to the same PCM, a slice at a
> time, before it is streamed - the client still receives raw PCM and nothing
> else. With `AUDIO_STORE=r2` it lives in a **Cloudflare R2 bucket**
> (`audio_store.py`, AUDIO_STORE.md): `episode_audio` keeps the object's name
> and a hot copy under `AUDIO_CACHE_MAX_MB`, a row is written only after its
> upload, and every way a row is dropped queues its object's delete
> (`_forget_audio`). **Every episode's audio is kept a week**
> (`AUDIO_RECENT_DAYS`); then audio somebody saved, shared or vibed is copied
> to `kept/` in Infrequent Access and its script pinned, and everything else
> is deleted. The bucket's own rule (`deploy/r2-lifecycle.json`) deletes
> `recent/` a day after that as a backstop and never deletes `kept/`. The
> server always reads the object and streams it; no URL to an object is ever
> handed to a client. This narrows §173's "a heard episode is kept": its
> *script* is kept for the history's two weeks, its audio for one.
> **Opus, not MP3, for storage** (the owner's decision, §239): what this rule
> protects is streaming as it is voiced (§1), not a ban on a format. Opus
> carries speech cleanly at 24 kbps where MP3 needs about 48-64, and MP3's
> one advantage - every device plays it - does not apply to a file only the
> server reads. What format reaches a client is decided with the iOS audio
> path (`ios-pressures`), where compatibility does matter.
- **No MP3, no audio files.** Raw PCM streams from the TTS engine to the browser
  and is played as it arrives. This is the core of the product. Compression
  (Opus over a stream) is compatible with it and is the right answer at scale;
  writing a *file* is not.
  **The server keeps a cached episode's audio now, at the owner's direction**
  *(PROBLEMS.md §132, reversing "nothing anywhere keeps audio").* The voice
  runs on RunPod, and re-voicing a cached script on every play made the GPU
  the largest line on the bill. So the first time an episode is spoken in a
  production voice its PCM is kept in `scripts.db` (`episode_audio`, beside
  the script, keyed on script and voice), and every later play - a search
  hit, an Explore card, a shared link - is read from there and **never
  reaches the voice engine**; `/api/audio` does not even wake the GPU for
  one. What this does not change is the subject of the rule: it is raw PCM
  in a database row, zlib-compressed, streamed as raw PCM exactly as it was
  the first time. No audio *file* is written, and nothing is sent to the
  listener as one. Four rules keep it honest: the audio is readable only
  while its script is, and a re-written script drops it; only a production
  voice is ever kept (`TTSEngine.keeps_audio`), because a placeholder tone
  written there would outlive the outage that produced it (§51); only a
  whole episode is kept, never an abandoned stream; and it has a ceiling
  (`AUDIO_CACHE_MAX_MB`, 512 by default against a 1 GB disk), least recently
  played out first, evicting only audio - an evicted episode keeps its
  script and costs one re-voicing. **§134 widened what is kept, inside those
  rules**: a request that names no voice keys its audio as the default
  voice's own id (a shared link and the app were storing one episode twice);
  a script that makes no claim about a window of time (no recency window,
  no result-dependent question, no fixture yet to happen) has its life slide
  forward on each *play* - never on a look - up to `CACHE_MAX_AGE_SECONDS`, so a popular episode
  keeps its audio; a re-write with identical words keeps the audio; and a
  near match with kept audio does not wake the GPU. `AUDIO_CACHE=0` restores re-synthesis on
  every play exactly. Downloads as a *button* are still **removed**, and
  `saved.py` still holds pointers and only pointers - **but the device now
  keeps what it finished** *(§161, at the owner's direction)*: an episode
  whose whole stream arrived is kept as raw PCM in the page's IndexedDB
  (`OfflineShelf`, bounded, emptied on log-out), so it plays offline, and
  `static/sw.js` keeps the app shell. Still no audio file and no MP3.
<!-- rule:duration-ceiling -->
> **Current (PROBLEMS.md §836):** browse episodes no longer have a fixed length to be a ceiling of - their length is what the planned beats need, between 45 and 135 s (`rule:content-driven-length`); nothing is padded and the voice is not cut at the old minute and a half. Search and Go Deeper are unchanged.
> **Current (PROBLEMS.md §286):** still a ceiling, and nothing is padded or topped up. On a Haiku writer episodes ran a minute short, so the prompt now says resolving early is rare and to look again at the evidence before stopping well under the budget; the two-minute `DEPTH_BANDS` line no longer counts facts; a dropped beat's time goes to the others; and a finished script under 70% of its budget is a notice on /admin's errors (`SHORT_SCRIPT_SHARE`), report only.
- **Duration is a ceiling, not a quota.** *(Revised.)* The selected length still
  caps the episode and over-runs are trimmed, but a script that runs out of
  substance now ends early instead of being padded. Enforcing the number in both
  directions is what produced filler: it made the model pad. The top-up and
  `ALLOW_TOPUPS` were deleted (PROBLEMS.md §921, the owner's yes): there is
  no setting that pads.
<!-- rule:content-driven-length -->
> **Current (PROBLEMS.md §882, the owner, 2026-12-11):** browse episodes ran to 2:58 because the valve sat at 446 words and the voice stop at 178 s. Now: target 1:30, hard cap 2:15, and the cap is held in code (`rule:structured-scripts`). The writer is a structured one (`STRUCTURED_SCRIPTS=1`): it chooses its own points, so the length planner no longer runs beside it at a tap - ahead of the tap it still runs, for widening and as candidate points. The one-sentence open and two-sentence close are replaced by the lede, nut graf and close. Search and Go Deeper *are* now touched, at the owner's direction: their prompt has the four parts and their body is the selected time (`rule:selected-length-holds`).
- **A browse episode's length is an output of what is worth telling, never an
  input to the writer** *(PROBLEMS.md §836, the owner, 2026-12-09)*. myFAM,
  DailyFAM, Trending, Start here and push episodes are planned before they are
  written: one Haiku call (`length_planner.py`) reads the retrieved material and
  lists the beats worth telling, with a priority, a size and why each matters;
  `episode_length.py` turns that into a word budget in code -
  `hook + sum(beat costs) + close`, clamped to a floor of 45 s and a ceiling of
  135 s (target 90 s, a calibration point that is never shown to the writer).
  Over the ceiling, whole beats are held back by priority, never the lead and
  never squeezed; thin, retrieval is widened once (ahead of the tap only) and
  planned again; still thin, the episode is written short and marked
  `insufficient_material` - never padded. One sentence opens it and two close
  it (what it adds up to, never a retelling - the owner's shape for browse
  episodes only). Numbers live in `episode_length_config.json`; words are
  counted one way (`episode_length.count_words`) for budgets, checks and WPM
  calibration (`tools/length_calibrate.py`). Ahead of the tap the plan runs in
  `prepare`; on a tap that found nothing written it runs **beside** the writer,
  which opens on the lead and writes the rest from the plan
  (`LENGTH_TAP_WAIT_SECONDS`) - never in front of the first word. A script
  written ahead is checked and repaired at most once; held beats are stored on
  the quality row, not wired into Go Deeper. **Search and Go Deeper are never
  touched**: `tests/test_episode_length.py` pins their prompts byte for byte
  (`tests/fixtures/legacy_prompts.json`). The key keeps `BROWSE_MINUTES`, so an
  edition, a tile and a tap still find each other. `LENGTH_MODE=legacy` puts
  every type back at once; `length_mode_by_type` one at a time.
<!-- rule:section-gap -->
> **Current (PROBLEMS.md §993):** `VOICE_SEAMS=1` is the default since 2026-12-24, so the heard gaps are 0.30 s inside a section and 0.50 s before a new one, on every episode voiced from then. `VOICE_SEAMS=0` is the old delivery.
> **Current (PROBLEMS.md §980):** the section start never reached the voice from the real writer: the last gate before the pipeline (`script_generator._gate`) dropped the mark, so `SECTION_GAP` has not been heard on any episode. It is handed on with `VOICE_SEAMS=1` or `VOICE_CHUNKING=thought`; with neither, today's sound (0.12 s everywhere) stands until the owner has heard the change.
> **Current (PROBLEMS.md §976):** with `VOICE_SEAMS=1` (on since §993) the gaps are what is *heard*: every clip is trimmed, levelled and faded (`seams.py`), then `SEAM_GAP` 0.30 s inside a section, `SEAM_SECTION_GAP` 0.50 s before a new one, 1.5 s after the last word. `SECTION_GAP` is not read. Section starts are stored with a script now (`cache.sections`), and used only with this or `VOICE_CHUNKING=thought`.
> **Current (PROBLEMS.md §1002):** `VOICE_CHUNKING=thought` is the default since 2026-12-24, the owner's choice by ear; `sentence` is the way back. A take's fit counts one gap, not one a sentence.
> **Current (PROBLEMS.md §975):** with `VOICE_CHUNKING=thought` (on since §1002) a section is what one call to the voice holds, or takes of 200-350 characters when it is long. It still never crosses a section start, and on a tap the first sentence still goes alone so the first sound is no later.
- **The structure is heard** *(PROBLEMS.md §931, Phase 5 of
  `docs/EPISODE_QUALITY_PLAN.md`)*. A sentence that opens a section - the nut
  graf, a body paragraph, the close, or after a blank line in a prose script -
  reaches the pipeline as a `SectionStart` (a `str` that rides the stream as
  `Repair` does). `SpeechAssembler` never merges a chunk across one, and the
  pipeline puts `SECTION_GAP` (0.35 s, the owner tunes it by ear on /admin's
  Pauses card) before it instead of the 0.12 s sentence gap, never before the
  first word. A close said after a cut body is its own section. An episode
  ends on a breath: `MAX_TAIL_SILENCE` 1.5 s, not up to 6 s (decision D9), and
  `non_script_audio_seconds` is 5, not 8, so the words got the time back.
  `SECTION_GAP=0.12` is the old delivery. A script replayed through the voice
  from the cache has no section starts (they are not stored).
<!-- rule:close-is-kept -->
- **The close is kept, in code** *(PROBLEMS.md §929, Phase 3 of
  `docs/EPISODE_QUALITY_PLAN.md`)*. A prose script (search, Go Deeper) that
  runs past its words loses the bottom of its body, never its close: past
  `budget - reserve` words `_ScriptReader` holds every sentence that passed
  the guards, and at the end `episode_length.keep_close` says the body from
  the top while it fits and then the last one or two sentences. The opening
  is never held; a close too long to fit is dropped and the last body
  sentence ends it. The budget is the plan's `word_budget` - the number the
  prompt names, which tells the writer exactly this - and the reserve the
  close's `max_words`. The word valve only stops reading (twice the budget).
  A kept script replayed in a slower voice is trimmed the same way before
  its first chunk (`pipeline._kept_close`, `episode_length.voice_rate`), only
  for a voice whose rate is measured - a guessed rate trims what the clock
  fits; the row is never rewritten. `trimmed_words` and the prose frame
  (`structured_script.prose_record`) are on the quality row. With it on, the
  clock cutting is an error. Structured and content-driven episodes keep
  their own closes and are untouched. `CLOSE_RESERVE=0` restores the ceiling.
<!-- rule:cutoff-guards -->
> **Current (PROBLEMS.md §932, D11):** the mend is whole or not made: only a score the scoreboard cannot vouch for is cut, and only after a result word, as a result's size, as a label before a team, or set off by commas after one; a period phrase is not cut when the words after it belong to it ("of the season"); a cut that leaves a clause ending on "it", "are", "at" and the like removes the sentence. Every sentence removed or altered is kept on the quality row (`measures["score_check"]`, `tools/score_check_report.py`), and the `/admin` notice counts both.

> **Current (PROBLEMS.md §921):** half a sentence is never spoken: a tail is dropped when the writer was cut off *or* stopped at its word valve, and the one-sentence rewrite is left out when it ended on its ceiling or without a full stop. A quotation mark the writer did not escape no longer ends a structured episode, a stray `<<` costs its line not the rest, a pronunciation line in any form is taken out, and `speakable_sentence` keeps anything that is not a sentence from the voice. The top-up is deleted.
> **Current (PROBLEMS.md §914):** the score check's mend never leaves a count without its number: a removed score followed by points, goals, seconds and the like drops the sentence ("he is points ahead" was about to be spoken). And "one hundred and sixty-eight" is one number, not a 160-8 score.
- **An episode that stops early is a failure, never a finished episode**
  *(PROBLEMS.md §903, the owner, 2026-12-14, over "Bills and Packers on
  Sunday Night", which stopped at 0:20 of a 1:30 tile: "this is severe and
  unacceptable")*. Five guards, one per way an episode can end short:
  1. **The reader knows the writer's other words for a section**
     (`structured_script.ALIASES`: `closing`, `nut graf`, `paragraphs`...) and
     reads a body paragraph written as an object; a section it still does not
     know is recorded, and **a close that was never spoken is an error**
     (`close_lost`), named with why (none written, past its limits, a check
     removed it).
  2. **A short or unclosed script is never kept** (`script_generator.not_kept`,
     `incomplete_reason`): no close, or under `KEEP_FLOOR_SHARE` (60%) of the
     floor, is heard once and not written to the cache - at the tap, in an
     edition, the Trending bank and prefetch alike - so one bad write is not
     what everyone hears for a week. `/admin` -> Pipeline errors -> **Retire an
     episode** moves a kept one to its archive key (history still replays it)
     and frees the key.
  3. **ScoreGuard removes the claim, not the sentence** (`without_claims`,
     `ScoreGuard.mend`): a score or period it cannot vouch for is cut out and
     what is left is spoken if it still opens on its subject and keeps five
     words. **A finished game's card is not written without a final
     scoreboard** (`_result_needs_scoreboard`): the lookup is asked again, then
     the sweep's own final (`_swept_final`), else `NoScoreboard` (503, refund,
     "We can't confirm how this game ended right now").
  4. **A stream that breaks is aborted, never ended cleanly**: `/api/audio`
     raises past the first byte; the web player (`pumpOpus(..., needsMarker)`)
     and the iPhone (`Player.brokeOff`) require the Opus end marker and say
     the episode broke off when it is missing.
  5. **A short episode at a tap is continued, not padded**
     (`_continue_if_short`, `CONTINUE_SHORT=1`): when the writer ended under
     the floor or without its close, the same writer is asked once to carry
     on from what was said - no repeats, no filler, close last - inside the
     room the cap leaves. At every tap a listener is waiting on - a search,
     Go Deeper, and a tile tapped before it was written ahead
     (`_writer_path == "search"`); a written-ahead episode is never
     continued, it is not kept instead (2). Not a cold open and not filler
     (`rule:no-filler`): it is the rest of the same piece, from the same
     material, and nothing plays until it is written.
<!-- rule:structured-scripts -->
> **Current (PROBLEMS.md §1041):** a planning tag (`<angle>`, `<beats>`, `<points>`) is
> never speech either: whole blocks are taken out before a script is read, whatever
> format the writer was asked for, and the last gate refuses a sentence holding one.
> With `BODY_BEATS` on (off) `body_points` are `beats`, in the same place, and a
> paragraph may lean on what came before it, never on what comes after.
> **Current (PROBLEMS.md §1005):** a tile written by two calls (the tandem's
> hand-over, §456) has two objects: the reader starts the second from its
> beginning with what was said still counted (`new_call`), and the second call is
> told which parts were heard. A piece of the script's JSON is never speech
> (`leaks_structure`): refused by the last gate, the episode not kept, and kept
> ones that hold it retired at boot.
> **Current (PROBLEMS.md §980):** `WRITE_FOR_EAR` (on since §981) lays `structure_for_ear`
> over `structure`: the same words in each part and the same cap, in more and
> shorter sentences (24 words at most), because a sentence past its part's
> count is not spoken.
> **Current (PROBLEMS.md §903):** the floor is now enforced, not only reported: see `rule:cutoff-guards`.
- **A browse episode is a lede, a nut graf, a body and a close, under a hard
  cap held in code** *(PROBLEMS.md §882, the owner, 2026-12-11: "Concise first,
  insightful second. An episode under target is a success. An episode over the
  cap is a bug.")*. One config (`episode_length_config.json`, `structure`) is
  the only source of every number; `episode_length.Structure` derives the
  rest: target words (1:30), the script cap ((2:15 - safety margin -
  non-script audio) x WPM), body target and body maximum. myFAM, DailyFAM,
  Trending, Start here and push writers answer **one JSON object, angle
  first** - `angle`, `lede` (1-2 sentences), `nut_graf` (2-3), `body_points`,
  `body` (paragraphs of 1-3 sentences, each standalone, most to least
  important), `close` (1-2, leaning only on the lede and nut graf); `angle` and
  `body_points` are never spoken. JSON at a tap too, not only ahead: it is
  read as it streams (`structured_script.StructuredStream`, inside
  `_ScriptReader`, so every guard is unchanged), the lede sentence by
  sentence, so only the angle (~35 tokens, ~0.2 s) stands in front of the
  first word - planning the whole piece first would cost 0.6-1.2 s, waiting
  for the whole object 2-3.5 s. In code: a sentence past its section's limit
  is not spoken; a body paragraph that does not fit beside the room kept for
  the close is dropped, and every one after it; nothing past the cap is ever
  handed to the voice, whose stop is the cap itself. Ahead of the tap a script
  that broke a limit is revised **once**, with the exact numbers ("cut the
  lowest-value points, never compress"), and kept only if it breaks fewer;
  at a tap, enforcement is code only. Prompt rules are rendered from the
  config; the examples are `examples/structured/` (short, no word counts). A
  writer that answers in prose is spoken as prose, never lost.
  `STRUCTURED_SCRIPTS=0` restores the plain-text content-driven writer;
  `tools/length_report.py` measures what was heard.
<!-- rule:selected-length-holds -->
- **A length the listener selected is the length they hear** *(PROBLEMS.md
  §882, the owner: "Search and go deeper are already a selected length, so
  they should not be able to drift off of the selected time")*. Their prompt
  has the same four parts with the same frame limits, and the body is what
  the selected time leaves; the voice stops at the selected time; and a kept
  script that would run more than 10% past it (a browse row under the same
  words) is not played for them - they write their own
  (`pipeline._runs_past_selected`). Replays of a heard episode and replay
  surfaces play what was kept.
<!-- rule:mix-top-five -->
- **A followed playlist topic's daily episode is its top five**
  *(PROBLEMS.md §877, the owner, 2026-12-12: "Each category in the myFAM page
  should have one episode at the top everyday that has the top 5 stories in
  that topic. This should be 1 minute and 30 seconds total, and should
  briefly cover all five")*. The prompt says so (`mixes.ROUNDUP_MARK` in
  `DAILY_ENDINGS`; the head "The latest on X as of <date>" is unchanged
  because the web, the categorizer and the edition cache read it), and the
  words decide the length kind: `episode_length.kind_for` makes a DailyFAM
  plan whose words `mixes.is_roundup` the kind `roundup`. The editor picks
  at most five distinct stories, one beat each, the day's top story first
  (`length_planner.ROUNDUP_NOTE`); each costs `roundup.story_words` (35), so
  five come to 225 words, 90 s at `voice_wpm`, under a 60-90 s floor and
  ceiling; the writer tells each in two or three sentences, no countdown
  (`script_generator.ROUNDUP_HOW`). Fewer stories in the material are told
  short and marked `insufficient_material` - never split, never padded. A
  typed topic keeps its own prompt and length. `length_mode_by_type.roundup`
  set to `legacy` turns it off alone.
<!-- rule:trending-pick -->
- **A playlist's "Trending in <subject>" is a pick, popular but still
  relevant to the listener** *(PROBLEMS.md §914, the owner 12.14.26: "Define
  'Trending': popular, but still relevant to ME. We want myFAM playlists to
  provide good, relevant stories over 90% of the time")*. An item
  `t:<catalogue id>` (`mixes.trending_item`); a typed topic asking for a
  catalogue subject's trending or top story becomes one, stored or new
  (`mixes.trending_subject`). The pick (`mix_trending.pick`, per viewer in
  `app._mix_trending`, in code, no model call): candidates are the Trending
  edition's stories in the subject (popular: chosen by coverage, already
  written ahead); ranked by naming something chosen (a chosen name, a row of
  the same playlist, a chosen team named second in the same league), then a
  chosen catalogue subject, then taste for the best tag, then coverage; a
  heard story never again. The row's `prompt` and `minutes` become the
  pick's, so a tap is a cache hit; the order is personal, the inventory
  shared. With nothing in the subject it plays the subject's top five
  (`mixes.daily_prompt`), shared with the subject's followers, and only then
  does the playlist edition write it.
<!-- rule:transport -->
> **Current (PROBLEMS.md §769, the owner: "If you swipe to the left on a myFAM playlist i want it to go to the next episode"):** a sideways swipe on the player is the transport's own skip (right to left) or previous (left to right) - it presses that button, so it does nothing where the button is not drawn - never the drag from the left edge that goes back, never on the bar. The two gestures below are unchanged.
> **Current (PROBLEMS.md §190):** the full player minimises with a down arrow top left (`#playerDown`), not an X; it still never stops.
> **Current (PROBLEMS.md §250):** the mini bar's X stops the episode as well as hiding the bar (`dismissNowBar` calls `stopSpeech`), at the owner's direction: with the bar gone, audio it had left playing had no control left to stop it. Leaving the player (the down arrow, a tab) still never stops it; `placeNowBar` still moves the one bar.
- **Transport: two gestures, and both stay.** *(PROBLEMS.md §71.)* The
  progress bar is draggable on all three listening surfaces, and the
  fifteen-second buttons are untouched. They answer different questions - the
  buttons "say that again", the drag "get me to roughly there" - so neither is
  a replacement for the other, and removing either would be a regression. The
  drag clamps at what has actually been written, because the episode is still
  being generated while it plays.
  **And one episode has one transport** *(§97).* Four controls pause the same
  `FamAudio` - the search player, play-all, Explore's reel and the mini bar -
  and each used to keep its own boolean and redraw only its own icon, so
  pausing on one left the others drawing a pause button over stopped audio.
  `setPlayState` is the only thing that moves the audio now; everything else
  delegates to it and it redraws all four. Adding a fifth player is one line
  there, never a fifth idea of whether something is playing. The mini bar was
  the case that proved it: its button returned early whenever `isActive()` was
  false, which is exactly the state that bar is in most often - still on
  screen after the episode finished, with a play button that did nothing.
  **And leaving the player never stops it** *(§142).* The player's X
  minimises (`minimizePlayer`), and neither `goBack` nor `setTab` stops an
  episode that is already playing - both used to, a leftover from the
  prototype's speech player. The mini bar is still one element, moved by
  `placeNowBar` above the tab bar of whichever tab is showing (never
  Explore's), so the episode follows the listener and tapping it brings the
  full player back mid-sentence.
<!-- rule:nothing-before-material -->
- **Nothing speaks before the thing it is about has arrived, and no setting
  buys that back.** *(PROBLEMS.md §108, at the owner's explicit direction.)*
  Twice now this product has tried to spend the opening on latency: the cold
  open filled the wait with contentless speech, and the answer-first cover
  filled it with an answer written by a call that had been given no brief and
  no evidence. Both were deleted rather than switched off, both had to be
  deleted twice because a knob left behind was turned back on - an example
  file the first time, `Dockerfile.gpu` the second.
  So the rule is on the *order*, not on any one mechanism: **the writer holds
  the brief and the evidence before its first token, and has the budget to
  decide what the whole episode is before it writes the first sentence of
  it.** Retrieval before writing on both backends, no tools on the call that
  speaks, episode intelligence on every episode. *(The writer's thinking
  budget is `EFFORT=low` since §129, at the owner's direction: §108 set it to
  `high` in the same commit that deleted the cover, so what effort bought was
  never separated from what the deletion bought, and `high` is expected to be the
  largest wait on search (unmeasured). It is a budget, not an order - the rule below stands.)* A change that
  reintroduces a text produced before its material is a regression however
  much time it saves, because the first ten seconds are the only part a
  listener uses to decide whether there will be an eleventh.
  What may still be spent on latency: anything **before** the tap. That is
  what prefetch is, and it is why the browse surfaces get to be instant while
  search waits.
<!-- rule:no-filler -->
> **Current (PROBLEMS.md §903):** continuing a short episode at the tap (`rule:cutoff-guards`) is not filler: the same writer finishes the same piece from the same material.
- **No filler, ever, and no setting for it.** The cold open was deleted, not
  disabled - a knob left behind is an invitation to turn it back on, and this
  one was turned back on by an example file. Nothing plays until the real
  briefing does. The interface says what it is waiting for and how long it has
  been waiting; a wait you were warned about is a different experience from the
  same wait unexplained.
<!-- rule:slurs-only -->
> **Current (PROBLEMS.md §1020):** the owner, 31 December 2026: "leave out the
> refused lines for now". Mistral's own filter will not read some factual lines
> (slavery, genocide, self-harm). With no voice behind it, that one line is not
> heard and the episode goes on; FAM removes nothing itself, the kept script and
> the captions still hold the line, and /admin counts each one. "For now": the
> owner has asked Mistral to change the filter for this account. Never reword a
> line to get it past the filter.
>
> **Current:** since §224 (the owner's decision for App Store 1.2) the same
> rule covers everything one listener writes for another to read - display
> names, group and mix names, messages, comments, captions - and a handle
> with a slur in it is refused, since "a slur" is not a handle. A name or
> handle that swears is kept and marked E, like an episode. Images get their
> own narrow check (`image_check.py`): nudity, sexual content, graphic
> violence, hate symbols, anything sexualising a minor - nothing else.
- **Slurs are the one thing taken out; swearing stays and earns an E**
  *(PROBLEMS.md §171, at the owner's direction: "we don't want any censorship
  from any media sources or speech options. The only thing we want to filter
  out are any words that could be considered slurs, or were made to be
  hateful to a specific group of people ... Cuss words are ok to be in the
  episodes, but if they are in an episode, there should be an explicit
  symbol").* `content_filter.py` holds both lists. A slur becomes "a slur"
  in `clean_for_speech` (the one door every writer's sentences pass through),
  in the title, summary and `<<NEXT:>>` lines, and on the way out of the
  cache for rows written before the filter - whose kept audio is dropped and
  voiced again, since audio cannot be scrubbed. It is code, not a prompt
  rule: the prompt is at its size guard and the writing is unchanged. Swearing is never touched; `is_explicit` reads it off the script, and
  the player, the mini bar and Explore draw an E before the title
  (`explicit` on `/api/next` and `/api/explore`). **Overfiltering is the
  failure to guard against**: whole words only, never substrings; a word is
  listed only when its dominant use is contempt for a group; one that is
  also a surname, food, sport, clinical term or history goes in
  `DELIBERATELY_ABSENT` with why, and an idiom that contains a listed word
  goes in `EXCEPTIONS`. Mild words (damn, hell, crap, ass) carry no E. Add to
  the lists with a test of an innocent sentence beside each addition.
<!-- rule:always-researched -->
> **Current (PROBLEMS.md §766, the owner 12.4: "Hand write them both"):** three questions are answered at 1.5 minutes by words written by hand, with no search: "what is FAM" (§734) and the website's other two samples, "why does it feel like time moves faster as you get older" and "why is walking the most underrated exercise" (`house_episodes.py`). The exception is those keys only - any other length or wording is researched as every episode is - and a figure in them changes only with its source in hand (§766 lists them).
> **Current (PROBLEMS.md §357, at the owner's direction):** the configured backend is **Perplexity** (`RESEARCH_BACKEND=perplexity`), and **Parallel** is the second look and the first rung below it (`RESEARCH_SECOND_LOOK=parallel`); GDELT stays the floor. `FALLBACK_RUNGS` lists both web backends and `ladder()` skips the configured one, so the other index always comes next. Chosen on the §356 comparison (equal evidence and grades, half the search time) and because Perplexity's terms let FAM keep what it returns and Parallel's do not (`docs/PROVIDER_TERMS.md`). A retired `RESEARCH_BACKEND` (`claude`, `exa`) now runs as `perplexity`. Wherever the notes below name Parallel as the configured backend and Perplexity as the second look, read them the other way round.
> **Current (PROBLEMS.md §280, at the owner's direction):** API-Sports is removed from the code entirely; BALLDONTLIE (`balldontlie_scores`, `balldontlie`) is the only sports source. Wherever the text below lists API-Sports among an episode's sources, read BALLDONTLIE.
> **Current (PROBLEMS.md §279, §281):** `RESEARCH_BACKEND=exa` still runs as `parallel` and says so (`research.backend_replaced`), and `RESEARCH_SECOND_LOOK=exa` runs as `same`, so a dashboard that still names the vendor boots; nothing reads or warns about `EXA_*` names. Remove them from any environment that still sets them.
> **Current (PROBLEMS.md §274, at the owner's direction):** Exa is deleted, not kept selectable: its backend, fallback rung, `exa_py` requirement, `setup_key.py --exa` and `EXA_API_KEY` are gone. `RESEARCH_BACKEND=exa` runs as `parallel` and says so, as `claude` does (§135); the packet sizes are `SEARCH_NUM_RESULTS`, `SEARCH_PACKET_SOURCES`, `SEARCH_HIGHLIGHTS_PER_SOURCE` and `SEARCH_DATED_PACKET` (the old `EXA_*` names are no longer read and say so at startup). Wherever the text below says Exa, read Parallel, then Perplexity.
> **Current (PROBLEMS.md §258, at the owner's direction):** Exa is replaced. The configured backend is **Parallel** (`RESEARCH_BACKEND=parallel`); the one retry on a thin packet goes to **Perplexity**, a second index, without the window (`RESEARCH_SECOND_LOOK`, falling back to the same backend when Perplexity has no key); the rungs below are **Perplexity, then GDELT**, and a rung that already ran as the second look is not asked again. Exa stays selectable for comparison. Wherever the text below says Exa, read the configured search backend.
> **Current (PROBLEMS.md §256, at the owner's direction):** nothing is refused for want of evidence any more. The §109 `NoEvidence` refusal ("FAM could not reach a single source ... not going to guess") and the §194 local one are deleted with `_refuse_without_evidence`: the owner saw it as a popup on a Trending tile and wants the episode written. The ladder below is unchanged; an empty one now goes to the writer like any thin packet. `research.NoEvidence` stays as a class, so its handlers still word one if anything raises it.
> **Current (PROBLEMS.md §211):** the GDELT rung is a read of GDELT's export copy on disk (rule:gdelt-exports), not "one HTTP call" - no request reaches GDELT from an episode.
> **Current (PROBLEMS.md §194, at the owner's direction):** a question about one town (`Brief.place`) does not take this ladder. It takes the local one (rule:local-news-ladder): the town's own outlets, its county's, then Exa limited to their known outlets, and **never GDELT**. A weather question (`live_domain == "weather"`) searches no index at all; the forecast is its evidence. Everything below still governs every other question.
- **Every episode is researched. (Reversed — this used to say the opposite.)**
  *(PROBLEMS.md §76.)* `SEARCH_MODE=always` is the production default and the
  question no longer gets a vote. The old rule was "search is opt-in, and the
  question opts in": `auto` read the query with the cache's freshness keywords
  and answered everything else from memory. That was correct arithmetic against
  research that cost **10-25 seconds** — the model's own `web_search` tool.
  `RESEARCH_BACKEND=exa` retrieves in about **half a second**, and at that price
  the guess only ever loses: a question it gets wrong is answered from memory
  that may be a year stale, and one it gets right saves nothing a listener can
  hear. Production proved it on `49ers game last night`, logged as *"nothing in
  it reads as time-sensitive"*. A keyword list can always be widened by one more
  word, and the next question it misses is already written.
  `auto` and `never` are kept and are **not production** — offline `write.py`,
  `tools/compare_search.py`, a deployment with no Exa key. `search=1`/`search=0`
  on a request still wins. This no longer has to defend the one-sentence spec
  either way: §108 amended it, and research is now openly one of the things
  paid for in front of the first word.
  **And an empty search is a ladder, never a shrug** *(§109, §110).* The
  rungs, in cost order, stopping at the first with evidence: the configured
  backend, the same backend with the recency window dropped, then **GDELT**
  (keyless, one HTTP call - promoted from additive cross-check to a retriever
  of its own). **Nothing below GDELT** *(§135, at the owner's direction)*:
  the model's own search was the last rung and is **deleted**, not switched
  off - everything an episode is written from comes from **Exa, GDELT,
  API-Sports, Finnhub and Polymarket** (since §418: the search backends,
  GDELT, BALLDONTLIE, Tiingo and Polymarket), and the model never searches the web
  for FAM. A deployment still setting `RESEARCH_BACKEND=claude` runs on Exa
  and says so at startup and on `/api/health` - replaced rather than refused,
  so merging the removal cannot stop a server booting.
  `research.ladder()` is the **one** definition of that order and it lists
  only rungs that can actually serve - a GDELT switched off is not a rung -
  and the runtime, `/api/health` and the startup warning all read it rather
  than keeping a second copy. Every rung that runs is metered even when its
  packet is discarded, every rung gets the same sufficiency check, and
  evidence means a source was *read*: a model's prose about having found
  nothing is not a packet. **No rung may
  raise** - `research.retrieve` raises whatever the vendor raised, and with one
  stream that is the whole episode, so a 502 at a search vendor used to be a
  listener hearing nothing. Every fallback is recorded (`fell_back_from` on the
  packet, `notes.research` on the episode): the rule was never "do not fall
  back", it is **never fall back silently**.
  At the bottom, `research.NoEvidence` refuses the episode rather than writing
  it from memory - **and only when the question turns on something current**,
  by the precedence `cache.ttl_for` already uses: a live state ends the
  question, then `outcome_dependent`, then any recency window, then the keyword
  floor for a degraded brief. An evergreen question is never refused, because
  there the model's knowledge is accurate and a refusal is the worse answer.
  The check lives in `prepare`, not `research`, because that is the first point
  where the live lookup and the retrieval have both answered - a score from a
  provider answers the question whether or not an article exists yet. And a
  refused episode is refunded whatever was billed, the one exception to
  `_refund_if_unspent`'s rule: the spend was FAM's decision, not the
  listener's. An **attachment is evidence** and is never refused - the
  listener supplied the document the episode is built on.
  **And EI is where an empty search is cheapest to prevent** *(§110).* It is
  a model call that is already being made, so it writes a second, broader
  query in the same breath as the precise one (`Brief.broader`, which every
  rung after the first asks), and sets the recency window to the widest span
  that is still honest, with `RECENCY_FLOOR_DAYS` as the floor - the window
  is a filter, so one that is too narrow returns nothing while one that is
  too wide costs nothing. That is the only latency this layer may spend on
  the problem: a handful of output tokens, never a second call.
  **And the research finishes before the writing starts — on both backends**
  *(§108, replacing §77's "a tool is not an instruction").* When no evidence
  packet came back — `RESEARCH_BACKEND=claude`, or Exa finding nothing usable
  — the `web_search` tool used to be attached to the **writing** call, so the
  model searched while it wrote and the first sentence was composed before
  anything had been read. §77 made the prompt ask it to search first, which is
  a mitigation of an ordering. The ordering was fixed by making the model's
  own search a retrieval of its own, and §135 then deleted that too: **the
  call that speaks carries no tools at all**, and a packet from Exa or GDELT
  (plus a live fact) is the only way evidence reaches the writer.
<!-- rule:ei-before-search -->
> **Current (PROBLEMS.md §260):** the brief also writes what the search engine reads - Parallel gets EI's `search_objective` (the subject, the moment as dates, which sources answer it), with `must_establish` and the window's opening date added in code, and the precise query plus up to two `search_angles` in one request. Evergreen questions are never told to want recent reporting.
- **Something decides what to search for, before the search.** *(PROBLEMS.md
  §82.)* `episode_intelligence.py` runs one model call between the typed
  question and Exa and produces a `Brief`: intent, resolved subject, a why-now
  hypothesis with its confidence, the query to actually run, what the evidence
  must establish, how fresh it has to be, the story shape, and what the writer
  must not assume. One call feeds both halves — `research` reads the retrieval
  fields, `build_prompt` reads the rest.
  **It is before retrieval because a gate after it is worthless**: a critique
  downstream of Exa can only judge an episode built on whatever the packet
  happened to hold, and if the query was wrong the evidence is already the
  wrong evidence. It is also why the brief **never asserts a fact** — nothing
  has been retrieved when it runs, so it produces cautions and questions, and
  event status is settled downstream from dated evidence.
  The rule it adds, which generalises: **a layer that adds quality must not be
  able to subtract availability.** Every failure — no key, a timeout, a
  refusal, unreadable JSON, a gate that trips — falls back to the raw query,
  which is exactly what FAM did before it existed, and says so in
  `Brief.degraded`, the log and `/api/health`. An EI that had quietly stopped
  running would look identical from outside to one that was working.
  > **Current (PROBLEMS.md §602):** slowness is no longer a failure: the
  > brief has no time limit by default, so a slow brief is waited for, and
  > only an error, refusal, unreadable answer or no room degrades it.
  >
  > **Current (PROBLEMS.md §796):** ahead of the tap, a call the connection
  > or the service failed is asked again (`EI_AHEAD_RETRIES`, after 15 s,
  > 1 min, 3 min) before it degrades; never on searchFAM, where a listener
  > waits.
<!-- rule:recency-credibility -->
> **Current (PROBLEMS.md §320):** the window is checked in code as well as asked of the vendor: `research.within_window` drops a dated result older than the window (a day's grace; undated kept), and the thin-packet retry **widens** the window (`retry_window`: 3x, at least a week) instead of dropping it. A window longer than a week on a question about no particular moment is removed (`episode_intelligence.time_bound`, in the gate); a week or less is EI's own "a moment" and is never removed. Parallel's objective names EI's `source_kind`; Perplexity reads it as `search_mode`.
> **Current (PROBLEMS.md §178):** before anything is graded, `research.screen_results` drops a simulated or video-game league's page (a Madden league's "result" for a game not yet played) unless the question is about one, and on a sports question (`live_domain == "sports"`) drops unknown outlets once two known ones answered. The writer never argues a factual disagreement aloud: it says the better-supported reading and nothing about the sources.

- **Recency filters; credibility sorts.** *(§82.)* Two mechanisms doing two
  jobs, rather than a weighted score nobody can reason about. The window
  (`start_published_date`, from the brief) decides what is eligible, so nothing
  stale is considered however well linked it is; `rank_results` then orders
  what survives by publisher grade, newest first within a grade. A question
  about last night is therefore answered from last night, by a wire service
  rather than by whoever published fastest.
  Two details are load-bearing. **The packet carries the date and the grade and
  never the hostname** — a domain in the packet is a domain the voice can read
  out, and the model needs to know it is reading a wire service in order to
  weigh it, not a way to say "reuters dot com" aloud. And **the relative phrase
  is computed in code**, not left to the model: "yesterday" is subtraction, and
  the failure it replaces was an episode asked to date events from evidence
  that carried no dates at all.
  A thin packet buys **one** more search — on the resolved subject, window
  dropped, never a model call to rephrase — and a retry that still misses
  returns its evidence anyway, with the gap *named* to the writer so it is said
  plainly rather than filled from memory in the same confident voice.
<!-- rule:listener-clock -->
> **Current (PROBLEMS.md §1027, the owner 12.31.26: "I never want to see anything displayed in UTC"):** no time is shown in UTC, to a listener or on /admin. A game's held line stays "Starts 01:00 UTC", because one line is kept for everybody and `score_card` reads it back; `balldontlie_scores.shown_line` puts it on the clock in force where it leaves the server, so an installed app needs no update. With no zone named, the edition's stands in and says so ("8:00 PM EST"). A limit's sentence is on the reader's clock too; /admin and Keith's notes use the edition's zone (`listener_clock.house`). What is *counted* by the UTC day still is, and is described as ending at 7 PM Eastern.
- **An episode is written on the listener's clock, never the server's** *(the
  owner's 10.1 packet, PROBLEMS.md §186).* The server runs in UTC, and the
  writer's "It is currently", EI's `now`, the packet's "today/yesterday" and a
  live fact's "observed at" all read it - so a game that ended at 8:30pm in
  California was "last night" by the time anybody there asked. They read
  `listener_clock` now. The zone comes from the **device**, never a location:
  the client sends its IANA zone as `X-FAM-TZ` on every API call (a browser and
  an iPhone know it without a permission prompt), and Settings' **Time zone**
  row can pin another (kept on the device, `fam.prefs.time_zone`). Work written
  for everybody - prefetch cycles, the DailyFAM and Trending editions - resets
  to the edition's zone (`DAILY_EDITION_TIMEZONE`), so a listener's clock never
  leaks into a shared script. **The zone is not in `key_for`**, deliberately:
  it is part of *when* an episode was written, like the moment itself, which is
  not in the key either; the volatile window (`ttl_for`, 2h) bounds a stale
  "tonight", and a per-zone key would stop Explore and a shared link finding
  the episode somebody else made.

<!-- rule:started-not-finished -->
- **Started is not finished, and nothing upstream of the evidence may claim
  otherwise.** *(PROBLEMS.md §88.)* FAM wrote a final score for a game in its
  third quarter, and the chain that let it starts with a label: `recap` used to
  mean "something finished", which is a claim about the world made by the one
  layer forbidden to make claims, about the one thing it cannot know. What EI
  may decide is **whether the answer they want is a result** - a property of the
  request, decidable with nothing retrieved - and `Brief.outcome_dependent` is
  that. Whether the result *exists* is settled downstream, from dated evidence,
  and nowhere else.
  Three things follow and are load-bearing. **There are three states, not two**
  - not started, under way, finished - and the third shape (`in_progress`) has
  to be *named*, because "drop a beat you have nothing for" cannot apply to the
  result of a recap: that beat is what the shape is for, so dropping it deletes
  the episode and the model fills it instead. **A packet of previews is
  evidence of no outcome**, not thin evidence of one - odds, projected
  line-ups, "expected to", "how to watch" are all written before the thing
  happens. And **a contradiction is information**: an episode given a standing
  its own claimed result would have changed must take the smaller true reading,
  never invent a reconciliation, which is what "that's just a rounding
  artifact" was.
<!-- rule:missed-not-absent -->
> **Current (PROBLEMS.md §256, at the owner's direction):** the §245 exception below is **reversed** - no `limited_material`, no `<<LIMITED>>`, no "that's all we found" sentence, and a thin episode is cached and shared like any other again. Only its prompt bullet stays: finding little never means a thing does not exist.
> **Superseded (PROBLEMS.md §245):** a second exception, for a whole subject rather than one missed part. When the research came back with nothing, or with none of what the brief needed (`script_generator.limited_material`), or the writer judged the material thin and wrote `<<LIMITED>>`, the episode says everything it can stand behind about *their* subject, does not reach for a neighbouring one, and then says once, plainly, that this is all it could find - a sentence about the search, after the material, never in the opening (`OpeningGuard` still drops it there). It is never served to anyone else: the pipeline writes it straight to its archive slot (its listener's history replays it, nothing else finds it), and the Trending bank, DailyFAM editions and prefetch do not write it at all. Nothing is ever said not to exist because little was found - "no company called General Atomics" was the episode that prompted this.
> **Current (PROBLEMS.md §194, at the owner's direction):** one exception, and only one. When a local question's town has no news, the episode **opens with a sentence composed in code** (`local_news.gap_line`): "We couldn't find any recent news reports out of San Anselmo. Here's the weather there, and the closest news we have, from across Marin County." It is about our search, never the world; it promises only what follows it; the writer never writes, repeats or rephrases it. Everywhere else the gap is still never announced.
- **A search that missed something has established nothing about the world.**
  *(§88.)* `thin_on` used to instruct the writer to "say plainly that that part
  is not yet reported" - converting a fact about one retrieval into a claim
  about the world, and then usually into the last line. For a volatile thing
  the two nearly coincide; for a settled one they do not, and FAM told a
  listener next week's fixture "hasn't been pinned down" when it had been
  public for months. So the two are split by hand: something that **changes** is
  never supplied from memory, something **already settled** may be and is
  otherwise left out entirely, and the gap is never announced and never the
  thing an episode ends on.
<!-- rule:situate -->
> **Current (PROBLEMS.md §914, the owner over a slalom whose episode never said where Val d'Isère is):** situating includes **where**, when the place is part of what happened: the plan's slots are who, what, when and `where` (`OUTLINE_SCHEMA.opening_where`), and when the plan fills `where`, its note tells the writer to place what listeners cannot place - a venue or competition gets its country or region and what kind of event it is, the first time it is named. In the plan note, not `SYSTEM_PROMPT`, which is at its ceiling.
- **Situate, never orient, and do it in the first two sentences.** *(§88.)*
  "Speak from inside" bans explaining why a subject matters; it was read as
  permission to open anywhere, and produced a 2017 draft anecdote in front of a
  live game. Situating is different from orienting: it says where the listener
  is standing - who, what, when, in particulars - and it is required. History
  earns its place by explaining the present rather than preceding it.
<!-- rule:opening-last -->
> **Current (PROBLEMS.md §628, §630, §632):** the check behind this rule is wider. `MaterialGuard` drops the writer's talk of its own access anywhere in the piece - "the latest price we have", "the last price we can date", a late "I don't have a confirmed result" - while sentences about the world ("the best evidence we have suggests") pass and are tests; `OpeningGuard` is asked first and counts such a sentence as a disclaimer; an apostrophe inside a word is no longer read as a quote mark. The writer is told to give a moving figure its own time as a fact ("it closed Friday at ninety-five"); "the newest information you can establish" is gone from its instructions.
> **Current (PROBLEMS.md §194):** `_ScriptReader.opening` speaks the local gap sentence before the writer's first word, outside `OpeningGuard`, which still drops every disclaimer the writer produces.
> **Current (PROBLEMS.md §270, at the owner's direction):** a plan of the piece is made before the evidence - the brief's third part (`EI_OUTLINE=1`), from the question alone: beats, what the first two sentences must pin down as slots ("the team", "the day it was played"), and what the ending lands on. It states no fact (a line with a digit is dropped in code) and the writer is told it is a shape to check against the evidence, not evidence. **The opening is still decided last**, by the writer, from the evidence; the plan only names what it has to situate.
- **The opening is written last in the order that matters: nothing is spoken
  until the writer holds the whole picture.** *(PROBLEMS.md §94, and §108,
  which fixed its cause rather than its symptom.)* A researched episode's
  first words used to be produced while the sources were still being read - by
  the answer-first cover half, which had no packet by construction, or by a
  model that had not yet called the search tool. Asked what happened last
  night while holding nothing about last night, a lone answerer should say so,
  and one of them did, on air.
  §94 told it that it was not a lone answerer. **§108 stopped putting it in
  that position**: the cover is deleted, retrieval (Exa or GDELT - the
  model's own search went in §135) finishes first, and the writing call reasons before its first token
  (at `EFFORT=low` since §129) - so it decides what the whole episode is, from the brief
  and the evidence, and *then* opens. The prompt says exactly that, and adds
  the test the opening has to pass: read the first two sentences back against
  what the listener typed, and if they would also open an episode about
  something else, it has not started yet.
  The line this all respects, because §88 was paid for in a wrong final score:
  **where something stands in the world is the episode - "the game is in the
  seventh" - and where it stands in our notes never is.** Not having something
  is a fact about our own reading.
  And `OpeningGuard` stays, because a packet can still come back thin. It
  looks only at the head of a stream, switches off permanently once one real
  sentence is through, takes a dangling justification with the disclaimer it
  belongs to, ignores quoted speech, and **speaks a half that is nothing but
  disclaimer rather than leaving silence**. Every drop is logged, carried on
  `ScriptNotes.meta_openings` and printed by `write.py` - and now means
  something sharper than it did: the retrieval came back thin, not that the
  writer was guessing.
<!-- rule:live-captions -->
- **Live captions are live now, and so are the sources.** *(§107, revising
  §104's "captions read the cache", `live_captions.py`, `PROVENANCE.md`.)*
  §104 wired both panels to the script cache. That was right for a replay and
  wrong for a first listen, and the difference is when the cache is written:
  **once, at the end.** So on a fresh episode the sentences did not exist
  under that key until after the last word had been spoken, which is the one
  moment a caption panel is no use - and the interface papered over it by
  polling six times over twelve seconds and then saying "no transcript for
  this one", a sentence about attachments, under every researched episode
  anybody read along with.
  **The bug was not the poll count.** Polling a place the answer is not yet in
  cannot be fixed by polling it more, and the tempting one-line non-fix
  (raise the count) would have made it rarer and no less wrong.
  `live_captions.py` publishes each sentence as it is handed to the voice, so
  the transcript builds up while the episode plays, and `/api/transcript`
  reads that first and the cache behind it. Three things keep it small: it is
  **in-process with nothing behind it** (a live track describes a generation
  in *this* worker, and by the time another could read it the cache has it);
  it is keyed on the **cache key**, so a live track and the cached script are
  the same episode by construction and an attachment - which has no key - has
  no captions, one rule rather than a special case; and it says **`done`**,
  because "still being written" and "that is the whole thing" are different
  answers and a poll count was a guess at which.
  The rule that makes it affordable is unchanged: **it never generates.**
  Captions that could trigger a write would be a second full Claude call for
  every episode somebody chose to read along with. **Which sentence is shown
  is measured now** *(§127)*: the speaking path publishes where each sentence
  starts in the audio (`pipeline._sentence_starts` - the chunk's start and
  length are measured, only the split inside one synthesised chunk is by
  characters), `/api/transcript` returns `starts`, and the panel shows that
  one sentence alone, cross-fading to the next. The old estimate divided by
  the *planned* length, and an episode usually runs under its ceiling, so it
  ran about a sentence behind; it survives only as the fallback for a script
  read from the cache with no live track.
  The sources cluster shows **three** marks, overlapped, in the player's
  corner, an empty answer never clears a strip already showing publishers, and
  it is published to the same live track: on the retrieval path the evidence
  packet exists *before the first sentence*, so keeping it only in the cache
  meant a panel that could not appear until the episode had finished.
<!-- rule:provenance-all-paths -->
> **Current (PROBLEMS.md §258, §279; recorded in §970):** there is no Exa packet - §258 replaced Exa with Parallel and Perplexity, and §279 removed the last of it from the code. Provenance is built from the search packet, whichever rung of `research.ladder()` answered (Perplexity, Parallel, GDELT; `provenance.from_results`, which records the rung as the retriever), the archive recall, the Wikipedia and Wikidata reference (`from_reference`, §278), a town's local news, the live lookups - scores, players and the forecast (`from_live`) - and attachments (`from_attachments`).
- **Every way an episode is researched records who it read.** *(§107.)*
  Provenance is built from the Exa packet, the GDELT packet, live facts and
  attachments - which since §135 is every way there is. §107's
  `provenance.from_web_search` read the model's own search results off the
  final message; it went with the search itself.
<!-- rule:player-no-autogen -->
- **Nothing on the player generates an episode except a button.** *(§104.)*
  `.mini-stage` is `flex:1`, so it is most of the player, and it carried a tap
  handler that jumped to the next episode in the album or - with no album -
  generated a **random** myFAM topic: an episode nobody asked for, costing a
  model call and a GPU, in place of whatever was playing. Removed with nothing
  in its place; the swipe-up gesture still moves through an album and is the
  one the `next-hint` label actually advertises.
<!-- rule:score-guard -->
> **Current (PROBLEMS.md §1042):** a rising range joined by "to", after a word that asks for a quantity (or with a verb of its own, where it opens its clause) and before what it counts ("a department of 12 to 15 full-time racing stewards"), is not a score (`_counts_things`); a contest's word, a team or a scoring unit in its sentence makes it one, and so does anything no list knows. "The Celtics have not lost since Nov. 29" is no loss only as the whole sentence (`_DENIED`); a shared career record ("tied with Harold Carmichael at 589 catches") is not a level game; a period that began or ended is never cut out of its sentence.

> **Current (PROBLEMS.md §996):** the day and the time a game started, in the scoreboard's own sentence, vouch for no score.

> **Current (PROBLEMS.md §980):** "Trail" in the Portland Trail Blazers is a name, never who is ahead.

> **Current (PROBLEMS.md §952, the owner 12.17: "Each kept score should be attached to the time of the game"):** a live score is handed to the writer, and kept, in one sentence with its moment of the game (`balldontlie_scores.game_time`: "at halftime", "at the end of the 3rd quarter", "with 5:21 left in the 2nd quarter"), read from the provider's fields only; a word in the clock field ("Half") is a break, never time left. The board's quarter implies its half and halftime the first half (`score_guard._halves_of`), so a halftime score is never said in the second half.

> **Current (PROBLEMS.md §946, the branch review):** a trailing "with" is no record word; a decided game is never a perfect tense or a look ahead; a source's score belongs to its own clause; a past lead is never history on a board not final or about a board side by any name; on a question about tonight or now no report makes a period or lead history; a competition, linking word or possessive day is no side, and a sentence naming a side of another game is that game's.

> **Current (PROBLEMS.md §945, D11 S5):** a perfect-tense result ("has lost seventeen of its twenty-six") is a record, not tonight's, unless its own clause says tonight; "Under X, Dallas is 1-2" is a record; "a 4-2 win at Arsenal" reports a finished game; a lead told in the past tense ("Madrid restored the lead") about a game a dated report gives as decided is history - never as now, never on a board not final, never a one-game board's own sides.

> **Current (PROBLEMS.md §944, the owner 12.16: "It shouldn't need agreeing final reports"):** with no scoreboard, one dated source of an accepted grade stating a result vouches for it, the asked team's own final included - §880's and §935's two wire reports, and §943's narrowing of them, are superseded. Only the score a report gives; a scoreboard that answered overrules every report; the game's state is never taken from articles. A sentence naming no team is about the last that named one (§943, confirmed).

> **Current (PROBLEMS.md §943, D11 S5):** §880's two wire reports hold only for the team the question names; a round-up's game takes one dated report of an accepted grade. A sentence naming no team is about the last that named one (a player adds, never replaces). Overtime finals are finished; a period's cut takes its adverb and its share ("just", ", fifteen of them", "alone"). The live state stays the scoreboard's.

> **Current (PROBLEMS.md §942, D11 S5):** a season record said as one ("went 12-1", "finished 6-6 this season", "a 6-6 record") is judged by the reporting whoever's sentence it is - for the major-league team named, or, naming none, any dated source; a result naming no team on a board not final is another game's; "still on injured reserve" and a run "still going" are not a game under way.
> **Current (PROBLEMS.md §941, D11 S5):** a mend never leaves a word waiting for its object ("fell to in that same game" is refused); "four wins" is a record, never a win or tonight's result; a season's lead (said of a stretch to come), a table's "leads at 18-8" and a lead beside a result are not who is ahead; a season that "got under way" and "still on the roster" are not a game under way.
> **Current (PROBLEMS.md §940, D11 S5):** a lead said as a thing in a table's sentence or a finished game's story is not who is ahead, unless the sentence says now, carries a score or names a part; a result in a clause naming an earlier day is that day's, not tonight's; a bracket's "first round" is not a period; "at three-thirty" is a clock.
> **Current (PROBLEMS.md §938, D11 S4):** with no scoreboard the writer is never asked to say what FAM lacks - it writes what is established and leaves the rest out; a sports game the dated reporting states as decided, asked about with no word of tonight or now, may be told as that day's result (`score_guard.reported_finished`, the check's own test); a current state never; the block says in one line that a score is said only for a team the reporting gives it for.
> **Current (PROBLEMS.md §937, D11 S3):** the scoreboard's own game is held to it however it is said: a side's number said alone ("Rams 27, Bills 20", "scored 31 and Buffalo managed 10") must be that side's score on the board, two numbers said alone must be a pair it holds, and on a final the loser is never the subject of a win nor the winner of a loss, anywhere in the sentence ("won the toss" is not a win). A final's live block hands the writer the result in words to use as written and every pair the board states.
> **Current (PROBLEMS.md §935, D11 S2, the owner 12.16: SD1, SD2, SD5 as recommended):** a score about another game or team stands when one dated source of a search grade states it for that team (`score_guard.Reporting`); the night's own final with no scoreboard still needs two wire reports (§880); inside a final game, a score the feed does not give stands when reporting states it, never the result; a period of a game reporting says is over may be told, a live state never.
> **Current (PROBLEMS.md §934, D11 S1.3):** only a sentence about the scoreboard's own game is judged by it (`ScoreGuard.owns`: it names a side; or, naming no other major-league team, says tonight or sits on a one-game board); any other sentence is judged as with no scoreboard - its live state never spoken, a period still held. The owner, 12.16 (§936): a period with no scoreboard stays held unless reporting says the game is over - "Keep it held."
> **Current (PROBLEMS.md §933, D11 S1.2):** a pair before a counted noun (games, points, starts...) or a position ("the 6-8 forward"), a series' count and a tennis set are not scores; "the first half of the season" and "a second round pick" are not periods; "leads the MVP race", "up to fourth", "down to their third-string", "tied for eighth" and "in front of a home crowd" are not who is ahead.
> **Current (PROBLEMS.md §932, D11):** the mend is whole or not made: only a score the scoreboard cannot vouch for is cut, and only after a result word, as a result's size, as a label before a team, or set off by commas after one; a period phrase is not cut when the words after it belong to it ("of the season"); a cut that leaves a clause ending on "it", "are", "at" and the like removes the sentence. Every sentence removed or altered is kept on the quality row (`measures["score_check"]`, `tools/score_check_report.py`), and the `/admin` notice counts both.
> **Current (PROBLEMS.md §903):** an unvouched score or period is cut from its sentence, not the sentence from the episode (`ScoreGuard.mend`); a finished game card is not written without a final scoreboard (`rule:cutoff-guards`).
> **Current (PROBLEMS.md §883):** a table is a season, not a game: "Arsenal lead the Premier League", "lead the table", "top of the table" are no longer read as who is ahead or as an inning ("top of the" is an inning only before an ordinal or "inning"). A score is still held to the scoreboard; §883's league lookup is what vouches for a league's results.
> **Current (PROBLEMS.md §880):** the scoreboard also gives the league's word for a game's parts and, where the provider's rows carry per-part figures (BALLDONTLIE's NBA rows do), the score at the end of each finished part and who led at each (`balldontlie_scores.flow_facts`); those lines are history, never where the game stands now. ScoreGuard puts another sport's word right ("three periods" of an NBA game is "three quarters") and removes "led for much of the night" about a side that led at no break. On a hand-over (`TANDEM_CONTINUE`) what was spoken stands: the second call never corrects it aloud. With no scoreboard at all, a final score two wire-graded reports state as a result, under different titles, stands (`score_guard.wire_finals`, the owner 12.12), though the game's state is never taken from it; a scoreboard that answered still overrules every article. Two named teams resolve to their game or none, never a game only one of them plays.
> **Current (PROBLEMS.md §280):** API-Sports is removed; the scoreboard is BALLDONTLIE's (`balldontlie_scores.ScoreBoard`), whose sentences keep the shapes ScoreGuard reads and whose stuck-feed check is `believable`. The account hold below (`AccountRefused`, `ACCOUNT_RETRY_SECONDS`, the red `/admin` line) went with API-Sports: a key BALLDONTLIE refuses raises `balldontlie.AccountRefused`, recorded as a failed provider (rule:failures-visible), and a plan refusal is not asked again that day.
- **A score is checked before it is spoken, in code, against the scoreboard**
  *(PROBLEMS.md §259, `score_guard.py`)*. The owner (10.13), after an episode
  said a finished Bills-Rams game was in the first quarter: "I don't want it
  to be possible for the score to be wrong." The live block already said every
  score came from the feed; that night API-Sports had suspended the account,
  the lookup failed, and the writer took the period from a live blog. A prompt
  is a request, so on every sports question (`live_domain == "sports"`) each
  sentence passes `ScoreGuard` before the voice: a score must be one the
  scoreboard's own sentences hold; a current period, "under way" or who is
  ahead only while the scoreboard says in progress, and only as it says; a
  result only when final, the right way round; a side is its city and its
  nickname. With no scoreboard none of them is spoken, and a game is
  resolved by the most whole words of the question it names, never the
  first row sharing one. History ("in 2022", "last season") is not a score of this
  game. Removed sentences are logged and kept on `ScriptNotes.score_drops`;
  an episode of nothing else says one fixed line. The feed is held to the
  clock too: "live" past `Sport.max_live_hours` or "not started" four hours
  after kick-off is `unknown`, and `unknown` carries no score. A refused
  API-Sports account (`AccountRefused`) is held for `ACCOUNT_RETRY_SECONDS`,
  shown red on /admin and in `/api/health`, and never remembered as a
  refused catalogue. Narrowing any of this needs the owner.
  > **Current:** a market figure is held to its material the same way
  > (PROBLEMS.md §269, `figure_guard.py`): on a markets episode (the brief's
  > domain, the lookup's, or §265's code route) a money amount, percentage
  > or number of points said about now must be one the live block, the
  > evidence, the forecast or an attachment states, rounded as a person
  > rounds; history is left alone; removed sentences are kept on
  > `ScriptNotes.figure_drops` and counted on `/admin`.
<!-- rule:sports-balldontlie -->
> **Current (PROBLEMS.md §816, the owner 12.8.26: "Go with TheSportsDB"):** team logos are TheSportsDB's, on its premium key (`SPORTSDB_API_KEY`, V2 API, `X-API-KEY` header; a paid key staging never holds). `team_logos.py` looks each side up once, in the background, when a card carrying it is sent out - never on the page's path - and keeps the 100-pixel badge in FAM's picture store (kind `logo`), served at `/api/team-logo/<id>.png`; no client loads a logo from TheSportsDB. A match is exact and in the card's own league (a college side by its school, a club by any of its names); anything else keeps the initials, because a wrong logo is worse than none. A miss is asked again after 30 days, a failure after 6 hours, at most `SPORTSDB_DAILY_LOOKUPS` new teams a day. BALLDONTLIE stays the only source of scores.
> **Current (PROBLEMS.md §419):** the BALLDONTLIE plan bought is ALL-ACCESS ($299.99/mo: every sport, every endpoint - not priced per sport), set as `BALLDONTLIE_TIER=all-access`; it reaches everything GOAT does and is paced at 600 a minute.
> **Current (PROBLEMS.md §418, at the owner's direction, 11.02):** BALLDONTLIE and Tiingo are paid for, and API-Sports and Finnhub are removed from the pipeline entirely: `api_sports.py` is deleted with every call site (`Router`, `SHADOW_TEAMS`, `aps:` ids, `API_SPORTS_*`), and Finnhub's source, sweep and settings (`FinnhubSource`, `FinnhubSignals`, `FINNHUB_KEY`, `FINNHUB_PLAN`, `quotable`, the refused-symbol day) with it. BALLDONTLIE is the only sports provider, on the plan `BALLDONTLIE_TIER` names; Tiingo is the only markets provider (`tiingo.TiingoSource` on `live_sources.MarketsSource`, which keeps the shared sentences), on the plan `TIINGO_PLAN` names (free | power | commercial | redistribution), which sets FAM's own stops on the free plan only - a paid plan has none in code (§421; `TIINGO_HOURLY_REQUESTS` / `TIINGO_DAILY_REQUESTS` set one). The licence is not the plan: Power and Commercial are internal use, so `/admin` flags Tiingo red until `TIINGO_PLAN=redistribution`. The §290 note below is history.
> **Current (PROBLEMS.md §290, at the owner's direction, temporary until FAM goes commercial):** BALLDONTLIE is priced per sport, not one flat plan, and its free plan (five a minute, no standings) cannot carry development. With `API_SPORTS_KEY` set, the team leagues in `api_sports.LEAGUES` are answered by API-Sports' free plans (100 requests a day per sport) while BALLDONTLIE is absent or on Free (`API_SPORTS_LEAGUES` names them instead), through `api_sports.Client` under BALLDONTLIE's own scoreboard: rows translated into BALLDONTLIE's shape, so ScoreGuard, the stuck-feed check and the tiles are unchanged; a `Router` sends each league to one provider, never both; `aps:` ids never reach the player reports; the free plan's season limit is a `TierRefused` said on /admin, never a quiet day. Formula 1, UFC and player reports stay BALLDONTLIE's. Removing it is deleting `api_sports.py` and its call sites.
> **Current (PROBLEMS.md §280, at the owner's direction):** API-Sports is removed from the code entirely, and this rule with it: BALLDONTLIE is FAM's only sports provider - one flat plan for every league (`BALLDONTLIE_TIER`: free, all-star or goat; an endpoint above the plan is never asked), paced to the plan's per-minute limit, its requests counted on `/admin` with a row per league (`provider_usage`, `balldontlie/<league>`). The per-sport budgets, tiers, `API_SPORTS_*` settings and account panel below are gone; the text is kept as history.
- **API-Sports is a plan per sport.** *(PROBLEMS.md §180, at the owner's
  direction.)* API-Sports sells and limits each sport as its own subscription
  on one key, so FAM keeps a budget per sport (`live_sources.budget_for`), a
  plan per sport (`API_SPORTS_TIER` for all, `API_SPORTS_TIERS` for the ones
  that differ; everything `free` until something is bought), and a row per
  sport under API-Sports on `/admin` (`provider_usage.record(..., detail=)`).
  The provider's own `x-ratelimit-requests-*` count bounds ours and flags a
  plan it does not report. Buying is done on API-Sports' dashboard first;
  the setting only says what was bought (`docs/SCALING_TIMELINE.md` section 6
  has the steps). Ten products are wired; a status code not listed for a
  sport is `unknown` and says nothing, so an unverified mapping costs a silent
  game, never a wrong one.

<!-- rule:tiingo-credit -->
- **Tiingo is credited wherever its data was used.** *(PROBLEMS.md §566, at the
  owner's direction, 11.12.)* An episode whose provenance names Tiingo - a
  live lookup Tiingo answered (`provenance.from_live` credits a provider only
  on facts), or Tiingo's figures recalled from FAM's archive - ends with the
  sentence `provenance.TIINGO_CREDIT`, "Market data powered by Tiingo.", the
  very last thing spoken. It is composed in code (`script_generator.market_credit`),
  never written by the model, and added after everything the writer said, a
  refusal included, on both write paths: `stream_prepared` (so every stream:
  searchFAM, prefetch, the editions' live fallback, `write.py`) and
  `sentences_from_message` (the batched editions). It is stored with the
  script, so replays and captions carry it. It is the one sentence after
  "land it and stop" [speak-from-inside]: a licence credit, not a summary or
  a tease. Tiingo is also listed in the player's sources, and first:
  `Provenance.as_dict` puts it ahead of every other source, so it is one of
  the three marks the corner draws rather than hidden behind "+N". Both read
  the same record, so the voice and the panel cannot disagree; a failed
  Tiingo lookup is in neither.
<!-- rule:sweep-on-demand -->
> **Current (PROBLEMS.md §917, the owner 12.16.26: "Need the betting lines on sports episodes"):** a pregame card's Polymarket prices are kept fresh **until the game starts**, not only while a sweep reads the league: every sports tick starts an odds pass (`balldontlie_scores.start_odds_pass`) for the held cards' games not yet started within a day whose prices are older than two hours. It asks BALLDONTLIE nothing (the held card's rows) and Polymarket only for a game on the card - something to see - never by a page. §747's "for the games it just read" below is narrowed by this.
> **Current (PROBLEMS.md §911, the owner 12.14.26, with Netflix's and Tesla's stock pages still saying "The chart arrives with the next markets read": "use the 15-minute job"):** a stock page's lines are read for **every company a price card can show** (`TiingoSignals.chart_symbols`: the watchlist, the followed, anything the sweep priced), not only the followed, and by a **chart job every `STOCK_CHARTS_SECONDS` (15 min), whoever is looking** (`story_sources.fill_charts_forever`); the markets sweep itself is one request again. It asks only what is due - a company's six months of closes once a UTC day, its in-day line when the sweep's price has moved past it - so a round with nothing due asks nobody; nothing a listener does starts it, and a page still never asks Tiingo. On the free plan `STOCK_HISTORY_PER_SWEEP` still caps a round; on a paid plan everything due is read (`stock_history_cap`). Staging reads nothing (`STOCK_HISTORY_PER_SWEEP=0`).
> **Current (PROBLEMS.md §853, at the owner's direction: a picked league "should show every teams next game within the week"):** the sweep also reads each swept league's **week to come** (`balldontlie_scores.league_week` into `WEEK`: tomorrow to `WEEK_DAYS` days out, up to `WEEK_PAGES` pages), **inside a sweep already running, after every day card, one league at a time, at most once every `WEEK_SECONDS` (a day) a league whatever it said**, an hour after a read that raised, never by a page; a week is asked only while the minute holds `SWEEP_RESERVE` plus its `WEEK_PAGES`, so it never costs the sweep or a listener's question. A tournament with no date filter is cut from the season rows its sweep already read, at no request. `WEEK` is kept apart from `CARDS`, whose days tell `Signals.due` what is still to read. Cost: one to ten requests a league a day on top of the day card.
> **Current (PROBLEMS.md §769, at the owner's direction: "NCAAW(Womens basketball)"):** `SWEPT` gains women's college basketball, **for its card alone** (`balldontlie_scores.CARD_ONLY`): a followed team's or league's games are read off it and none of its games is offered to the story pool. A college league's weekly poll (`RANKED`, `league_rankings`) is read inside a sweep already running, at most once a day whatever the read said, never by a page.
> **Current (PROBLEMS.md §747):** Polymarket's prices for a game not yet started (`game_odds.py`) are asked on the sports sweep's clock, for the games it just read, each at most every two hours and eight a sweep, never by a page; `GAME_ODDS=0` and staging (`spend_guard.FORCED`) turn it off. Pages keep scores and prices current by asking FAM, never a provider: `/api/live/now` reads memory, every minute while DailyFAM or Explore's live rails are in front.
> **Current (PROBLEMS.md §712):** one asker is on a clock whoever is looking: the watcher asks GNews, Tiingo's news and the web search about followed subjects, each under a daily ceiling and a per-subject gap (`rule:watcher`). The sweeps below are unchanged. (§713: not Tiingo, which has prices and no news.)
> **Current (PROBLEMS.md §709, at the owner's direction, 11.30: "there are supposed to be live updates for events that are active, but not sweeps when events aren't happening"; a full NFL Sunday drew 22 requests):** a followed league is swept every `STORIES_SPORTS_INTERVAL_SECONDS` (15 min) **while one of its games is on or within 15 minutes of starting, whoever is looking**, and not at all otherwise; its card is still read once a UTC day to know what is on. The demand gate (`Signals.idle` asking `stories.recent_demand`) is removed from the sweep, and with it §563's finals-followers exception (`publish_finals_followed`, `stories.finals_followed`, `balldontlie_scores.followed_game`), which only narrowed a sweep that now watches every game. `note_demand` still starts a refresh on the first look after a quiet spell. "Only if myFAM was drawn recently" and the §563 note below are history.
> **Current (PROBLEMS.md §563, at the owner's direction, 11.12: "sweep scores for followers with finals on"):** somebody with finals notifications on (and somewhere to receive them) is demand too, **for their own teams' games only**. The push loop hands the sweep the team names those people *chose* to follow (`push_stories.publish_finals_followed`, every 5 min; stale after 15, so a stopped loop stops the sweep it asked for). With nobody drawing myFAM, `Signals.idle` lets the sweep run while that list is non-empty, and `Signals.due` reads a league only for a game on or about to start that names one of those teams (`balldontlie_scores.followed_game`; a soccer row whose teams are not named yet counts), until the sweep sees it final. Each league's card is still read once per UTC day to know what is on - about a dozen requests a day with nobody looking - and myFAM demand keeps the old rule (every game on is watched). "Only if myFAM was drawn recently" below is history.
> **Current (PROBLEMS.md §418):** the markets sweep is Tiingo's alone (`story_sources.TiingoSignals`): the watchlist (`MARKETS_WATCHLIST`, was `FINNHUB_WATCHLIST`) in one request every two hours, swept only while Tiingo is the markets provider. Read "Finnhub" below as the markets sweep.
> **Current (PROBLEMS.md §290, temporary):** a league API-Sports answers is swept on API-Sports' own day: the sweep stops while `API_SPORTS_LOOKUP_RESERVE` of the sport's requests are left, so listeners' questions keep the end of the day (`api_sports.Client.sweep_may`). With `TIINGO_API_KEY` set, markets are Tiingo's and its sweep (`story_sources.TiingoSignals`) is one request for the whole watchlist; only the markets provider the episodes read is swept.
> **Current (PROBLEMS.md §280, at the owner's direction):** API-Sports is removed. The sweep is BALLDONTLIE's (`balldontlie_scores.make_signals`): it follows only `balldontlie_scores.SWEPT` (NFL, college football, NBA, men's college basketball, WNBA, MLB, NHL, Champions League, Premier League, La Liga, Bundesliga, World Cup), reads a league's card when due (`Signals.due`, `watching`), only while one of its games is on or about to start and only if myFAM was drawn recently (`Signals.idle`); an endpoint BALLDONTLIE refused is not asked again that day (`balldontlie.Client.refused`). `SWEPT_LEAGUES`, `ApiSportsSignals` and the per-sport budgets below are gone.
- **The outside services are asked when somebody is looking and there is
  something to see, never on a timer all day.** *(PROBLEMS.md §191, at the
  owner's direction, reversing §135's "spend the whole API-Sports allowance
  every fifteen minutes".)* The first day of `/admin` counts showed 86-172
  requests a day per sport and 1,392 Finnhub quotes with almost nobody
  listening. Now:
  * **API-Sports sweeps only the leagues the owner named**
    (`story_sources.SWEPT_LEAGUES`): NFL and NCAA football; NBA, NCAA and
    WNBA; MLB and NCAA baseball; NHL; Champions League, Premier League,
    La Liga, Bundesliga and the World Cup; every Formula 1 race; numbered UFC
    cards (not Fight Nights). Volleyball, rugby, AFL and every other league
    are never swept - an episode that asks looks them up on demand.
  * **Only when there is something to watch** (`story_sources.watching`): a
    sport's card is read once per UTC day, then again only while a followed
    game is under way or within `WATCH_LEAD_SECONDS` of starting, at most
    every `STORIES_SPORTS_INTERVAL_SECONDS`; yesterday's card while a game
    that began before UTC midnight is unfinished. All final, or none
    followed: nothing more that day.
  * **Only on demand** (`ApiSportsSignals.idle`, `stories.note_demand`):
    nothing is swept unless an account drew myFAM in the last
    `STORIES_DEMAND_SECONDS`; the first look after a quiet spell starts a
    sweep (scheduled, never awaited) and sees the fresh tiles next load.
  * **Finnhub every two hours, round the clock**
    (`STORIES_MARKETS_INTERVAL_SECONDS`): large moves are what matter, and
    markets are moving to 24-hour trading, so it is not tied to the session.
  * A team catalogue the provider refused is not asked again that UTC day
    (`live_sources.TEAMS_REFUSED`).

<!-- rule:gdelt-exports -->
> **Current (PROBLEMS.md §763):** in production the copy is a SQLite file on
> the web machine (`GDELT_EXPORT_LOCAL=1`, `gdelt.local()`), not a schema in
> the listeners' Postgres: it was that database's busiest writer and the one
> store nothing is lost by losing (the boot downloads it again). Readers
> still use the copy and nothing a listener does reaches GDELT.
- **GDELT is read from its export files, never its search API** *(PROBLEMS.md
  §211, at the owner's direction: "We must be able to keep GDELT under its
  limit, and not have scaling put any extra pressure on it").* The DOC API
  allows one request every five seconds per address and Render's address is
  shared: 384 of 384 failed on 1/10, and §207's breaker only limited what the
  refusals cost. So **one background job** (`gdelt.run_forever` -> `sync`)
  reads `lastupdate.txt` every `GDELT_EXPORT_POLL_SECONDS` and downloads each
  new 15-minute GKG file into a copy on the data disk (`GDELT_EXPORT_DB`,
  `GDELT_EXPORT_KEEP_HOURS`) - about 200 requests a day, the same whatever the
  traffic. **Everything else reads the copy**: the story sweep, the theme
  volumes, the Trending registry, the episode ladder's GDELT rung and the
  cross-check. **Nothing a listener does may reach GDELT** - a new reader
  goes through the copy, never a new request. The pacer, the breaker and the
  static-IP proxy are deleted, not switched off: with nothing calling the
  search API they would be controls with nothing behind them. An empty or
  stale copy is an outage (`ExportStale`), never a quiet news day; the story
  source idles until the first file lands rather than being stamped swept.
  > **Current (PROBLEMS.md §220):** polls land on GDELT's clock
  > (`GDELT_EXPORT_POLL_OFFSET_SECONDS` past each quarter hour, never a sleep
  > after the sync); a file `lastupdate.txt` named is *waited for*, never
  > written off for an hour; a timeout, drop or passing 5xx is asked once more;
  > one file's failure stops nothing else; every failure is counted with its
  > reason on the admin page.
  > **Current (PROBLEMS.md §289):** 5,700 requests a day where 200 was the
  > design: a file that kept failing was asked twice at every poll for two
  > hours. A file is now written off after `GDELT_EXPORT_FILE_TRIES` failed
  > syncs, a timed-out GKG file is not asked twice in one sync, a named file
  > gets `GDELT_EXPORT_MAX_WAITS` quick looks, failing syncs back off up to
  > two hours, and the services page counts requests by the file they fetched.

<!-- rule:forecast-beside -->
> **Current (PROBLEMS.md §747):** a scheduled game's card carries Polymarket's spread, favourite's chance and total (`card.odds`), labelled Polymarket - a forecast beside the game, dropped the moment the card is live or final. Never evidence and never in a script.
- **A forecast beside every outcome-dependent question** *(PROBLEMS.md §211,
  at the owner's direction).* Polymarket was asked only when EI said
  `elections`, and then matched a shared word against the twenty busiest
  markets, so it was asked nothing. `live_facts.forecast` now asks every
  registered forecaster (`forecasts = True`) whenever the brief is
  `outcome_dependent` - except `elections` (already its live lookup),
  weather and a town's news - searching by the subject (`/public-search`,
  two shared words when the subject has two). It starts beside retrieval and
  is given `FORECAST_GRACE_SECONDS` (0.25) past the evidence, then dropped:
  it never holds the first word. The result is
  `EpisodePlan.forecast`: **beside `plan.live`, never in it** (a scoreboard
  says what happened, a market what people expect), rendered after it with
  the prediction-market block that says the articles win, credited as "a
  forecast, not a result", and **never evidence** - a forecast alone does not
  stop `NoEvidence`. "Forecast, never a result" is unchanged: every fact is
  `unknown`. On Made for you a market tile meets the §155 bar like any live
  story: it must name something the listener follows.

<!-- rule:live-facts -->
> **Current (PROBLEMS.md §938, D11 S4):** the no-scoreboard block no longer tells the writer to say the current state is not something FAM has (that broke "never say what you do not have"); with no scoreboard, a decided game the dated reporting states may be told as that day's result; a current state still never.
> **Current (PROBLEMS.md §734, the owner 12.1.26: "I want the stocks to display on dailyFAM and myFAM at all times"):** a followed company's card keeps its last swept price past `usable_sweep`'s window, up to four days from its own trade time, said only as a close with its day ("Fri close", `live_sources.shown_quote`) - never as a live price, and never as evidence for an episode, which `usable_sweep` still decides.
> **Current (PROBLEMS.md §418):** Finnhub is removed; markets are Tiingo's. Tiingo has no market-status endpoint, so the session is computed (`tiingo.session`: closed outside 9:30-16:00 Eastern on a weekday, open only with a minutes-old IEX sale, else unknown); read §267's "Finnhub's own status *closed*" as that computed *closed*.
> **Current (PROBLEMS.md §280):** API-Sports is removed; BALLDONTLIE supplies every league's game, both teams' records and places from the league's own standings, and their last and next games from their own schedules (`balldontlie_scores`, §277). Read the §178 note below with BALLDONTLIE in API-Sports' place.
> **Current (PROBLEMS.md §267):** with Finnhub's own status *closed*, a closing price stays fresh until the next open (`market_closed`, `CLOSED_MARKET_MAX_AGE_SECONDS` = 96h) and is said as the last close; and the story sweep's watchlist quotes (`live_sources.QUOTES`) are reused on a tap when the session is unchanged and the quote passes the same check.
> **Current (PROBLEMS.md §266):** a market price is fresh for an hour (`MAX_AGE_SECONDS["markets"]` = 3600s, was 300s), at the owner's direction; still withheld past it, still said with its time and delay.
> **Current (PROBLEMS.md §178):** for the NFL, API-Sports also supplies each team's record (counted in code from regular-season finals on the team's own schedule), last result and next game, beside the game; a game not on today's card is resolved from the teams' schedules by the provider's own team catalogue. A game that has not started never has a score. The live block tells the writer that every number comes from it and never to describe the sources.

- **An article index is the wrong instrument for a scoreboard, and the seam is
  now built out.** *(§82, §89, `live_facts.py`, `live_sources.py`,
  `LIVE_FACTS.md`.)* A game ends and the scoreboard knows instantly; the recap
  saying so is written, published and indexed later, so in between a search
  returns the *preview*. Same shape, shorter fuse, for a price; longer, for a
  vote count.
  **The rule the whole subsystem keeps, and the one that outranks every other
  line in this file: FAM must never confidently invent a current or recent
  fact it has no authoritative, sufficiently fresh evidence for.** With the
  corollary almost every mechanism there is a form of — **never infer a
  current-world fact from the absence of current-world evidence.** Our not
  having a scores provider is not the game having no score; a search that
  missed next week's fixture is not the fixture being unannounced; a provider
  that timed out is not an event that did not happen.
  Four things follow and are load-bearing. **Status is a closed vocabulary**
  (`scheduled`/`in_progress`/`final`/`unknown`) mapped at the provider
  boundary, because everything downstream switches on it and a free string
  misses every comparison silently — and `unknown` is not "probably fine", it
  is the state in which no result may be spoken. **Only evidence sets it**: EI
  may say the *request* wants a result (`outcome_dependent`) and may never say
  the *event* is under way or finished, which is why `BRIEF_SCHEMA` has no
  status field and a test says it never will. **Resolution comes from the
  provider's own catalogue, never from a model** — a hallucinated game id or
  ticker does not fail, it returns somebody else's state, fresh and
  authoritative and wrong, which nothing downstream can catch. And **a lookup
  reports which of seven things happened**, because "no provider", "provider
  broke" and "no such game" are three different sentences and
  `Optional[LiveFacts]` made them one.
  **Freshness is a check, not a label**: per-domain maximum ages, enforced in
  code before the writer sees anything, and data past it is *withheld* rather
  than annotated — a stale score is worse than none, since it arrives with a
  timestamp and outranks the packet. `delayed` is separate and is about design
  rather than age; a delayed feed says delayed and never "current".
  **Still nothing real is configured**, and that is deliberately not the same
  as nothing being here: three domains are declared, each reports exactly what
  it would need, `/api/health` distinguishes *operational* from *configured but
  unavailable* from *not configured*, and `python tools/verify_live.py` makes a
  real request rather than confirming a credential exists. Do not say FAM
  supports live scores until a real provider is returning them.
<!-- rule:sports-injuries-last -->
- **Injuries go last in a sports episode, and only a major player's**
  *(PROBLEMS.md §882, the owner, 2026-12-11: "it always starts with who is
  injured and what injuries they have, it should briefly mention that at the
  end but not say it unless a major player is out")*. Every sports episode's
  prompt carries `script_generator.SPORTS_INJURIES`: never open on the injury
  report, never list it; one short sentence near the end only when a side's
  leading player (by the figures, or as the sources single out) is out or
  doubtful; otherwise nothing. The player report's own rule says the same,
  and `SPORTS_DEPTH`'s preview outline puts the absence after the matchup.
  The injury report is still searched and read - it is how the writer knows
  whether a major player is out.
<!-- rule:player-facts -->
> **Current (PROBLEMS.md §857):** two teams of one league named is a **game**: its report is both sides' injury reports and, per side, the players its last game leaned on (that game's line, then their season figures). The scoreboard adds this season's earlier meetings and, for a game under way or final, each side's busiest players from the box score (NBA, NFL), said "so far in this game" - tonight's figures, which are the scoreboard's, never the report's. The deeper sports outlines are behind `SPORTS_DEPTH` (off until measured).
- **Player and team reports sit beside the scoreboard, never in it** (PROBLEMS.md
  §275, at the owner's direction; BALLDONTLIE is the provider, for every league
  it covers). `live_facts.players` is asked beside `lookup` on any sports
  question and lands in `plan.players`, its own block with its own rule
  (`live_facts.PLAYER_REPORT`): who plays where, season figures to date (labelled
  by season, so last season is never said as this one), and the league's
  injury report. A season average is never the state of tonight's game, and a
  player report never waits on one. The player is the one row of the league's
  own player search whose whole name the question names - two such rows is no
  answer, never a guess. **Someone not on the injury report is said as not on
  the report**, only when the report was read, and the writer is told never to
  call them healthy, fit or certain to play. An endpoint the plan
  (`BALLDONTLIE_TIER`) does not reach is never asked; one refused anyway is not
  asked again that day; requests are paced to the plan's per-minute limit and
  counted per league on /admin. ScoreGuard takes the report's own numbers as
  vouched for (a fighter's 12-3), never as the game's status.

<!-- rule:live-route -->
> **Current (PROBLEMS.md §883, the owner 12.12: "always look up the scoreboard for a named team or league"):** a league the scoreboard covers, named by its own name ("NFL", "Premier League", "college football", "Champions League" - never a sport's word alone, `live_route.leagues_in`), routes to `sports` too, and with no team of it named resolves to the league itself (`ScoreBoard` kind `league`): its finals of the last `RECENT_DAYS` days, newest `RECENT_FINALS` first, and the top `TABLE_TOP` of its table, in one dated request plus the standings. A team's lookup also carries its `EARLIER_FINALS` finals before its last one (`earlier_finals`). Asked on demand by a listener's question, so inside [sweep-on-demand]; the route still only asks.
> **Current (PROBLEMS.md §280):** API-Sports is removed. The roster's leagues are BALLDONTLIE's own keys (`nfl`, `nba`, `mlb`, `nhl`); `live_route.sport_of`/`LEAGUE_SPORT` and `live_sources.sport_for` are gone; a held catalogue is `balldontlie_scores.TEAMS`; a routed question spends BALLDONTLIE requests, paced to its plan's minute.
- **A provider is asked when the question names what it covers, whatever the
  brief said** *(§264, §265, `live_route.py`)*. `Brief.live_domain` is a
  model's judgement of what the answer turns on, and "how are the Eagles
  looking" came back empty on one tap and `sports` on the next, while a
  degraded brief never reached a provider at all. §264's per-episode record
  (`live_routing.py`, on `/admin`) is how this is measured. So code routes,
  spending nothing: a team in `live_route.ROSTER` (the four US major leagues;
  a nickname alone only where it means nothing but the team), a named slot, or
  a team in a catalogue already read routes to `sports`; a market word with a
  `live_entity` that could be a listing routes to `markets`. Only where a
  source here can serve.
  **The route only asks.** It sets `Brief.live_route`, never `live_domain`,
  because the domain also makes a question outcome-dependent, screens the
  packet for sim leagues and decides the cache window - none of which should
  change because code saw a team name. A routed lookup reaches the writer only
  when it answered; a miss is recorded and dropped, or it would bring the "no
  live state" block and the score guard. What the provider answers is resolved
  from its own catalogue, as ever. A catalogue already read counts a team by
  its full name only (`teams_named`'s last-word match routed "pay my bills"
  to the Buffalo Bills). A prefetch warm never routes (`ScriptNotes.prefetch`),
  and a routed question spends API-Sports requests from the sweep's daily
  allowance - on demand, so inside [sweep-on-demand].
  **Providers resolve a bare name** (`Brief.live_entity`, "Kansas City
  Chiefs"), then the subject once if that matched nothing: the subject is a
  description written for retrieval, and Finnhub's listing check refuses
  anything over five words or with a year; a forecast still searches by
  subject (§211). `sport_for` places a rostered team
  in its league before the deployment's default.
  **The lookup runs as long as the search beside it** (`LIVE_PATIENT_SECONDS`),
  and once the evidence is in it is waited for only until its old ceiling
  (`live_facts.budget_seconds`): the first word never waits longer than before.

<!-- rule:local-news-ladder -->
> **Current (PROBLEMS.md §320):** a rung whose stories name the place but cover none of what the brief asked for counts as empty (`local_news.relevant`, on the question's own words, two of them as GDELT asks), and the gap line then says "about this" rather than that the town had no reports; the web rung searches vetted outlets only, never `learned` ones; one specific happening in a town (an airshow, a game) is a news question on the general ladder.
> **Current (PROBLEMS.md §258):** the third rung searches the town's known outlets on the configured search backend (Parallel), not Exa; the record names the backend that searched.
- **A town's news comes from the town's own outlets, and its gap is said in
  words composed in code.** *(PROBLEMS.md §194, at the owner's direction;
  `local_news.py`, `places.py`.)* A national index weights a town's two or
  three outlets at nothing, so a question about San Anselmo came back with
  Marin County and San Francisco stories that never named it, and the writer
  filled the gap from memory - the §88 invention by a side door.
  **The order is fixed and the owner chose it**: (1) town items already
  collected from the town's outlets' RSS feeds, or from any outlet in its
  state that names it - a local database read, collected before anybody
  taps; (2) county items, from the county's outlets or naming the county,
  told to the writer as county news and never the town's; (3) Exa limited to
  the town's and county's known outlets (`include_domains`), avoided whenever
  1 or 2 answered; (4) nothing - the gap sentence and the weather. **No
  GDELT on this path.** A short episode is the right one (`duration-ceiling`).
  **Only what names the place is evidence about it** (`research.names_place`,
  `local_news.names`) - the fix that stops invention, on every rung. When
  the town had nothing, the episode opens with `local_news.gap_line`, which
  says what our search did not find, never what is not happening, and
  promises only the weather and county news that actually follow. With no
  news and no weather either, `NoEvidence` refuses in the same words.
  **The collector maintains itself**: conditional requests, a feed state
  machine (new, healthy, stale, broken - found again from the homepage -
  no_feed, blocked, disallowed by robots.txt, excluded on a publisher's
  request, retired after a month), polling paced by each outlet's own
  rhythm, and only for places asked about in the last 30 days. Outlets come
  from `local_outlets.json`, `tools/local_outlets.py` (Wikidata) and the Exa
  rung, which files any site it finds naming the town as a `mention` outlet
  (its stories count only when they name the place). `/api/admin/local-news`
  lists every feed and why it is in its state. **A listener's saved location
  never reaches this** (`preferences.Location`): the place is the one the
  question names, so the episode is shared with everybody who asks it.

<!-- rule:weather -->
- **Weather is the National Weather Service first, Open-Meteo second; fetched
  on demand, then swept twice a day per place; and a forecast is never an
  outcome.** *(PROBLEMS.md §194, at the owner's direction; `weather.py`.)*
  NWS for a US place - free, keyless, the forecaster's own forecast, with the
  official warnings; Open-Meteo for everywhere else and whenever NWS fails
  (logged, never silent), on `OPEN_METEO_API_KEY` ($29/month to 1M calls),
  keyless only under `OPEN_METEO_KEYLESS=1` because its free endpoint is
  non-commercial. Place names resolve through the outlet registry and then
  Open-Meteo's lookup, never a model.
  **When it is fetched, at the owner's direction:** a place's forecast is
  fetched the first time anybody asks about it, kept (`WeatherStore`), and
  refreshed at 05:00 and 17:00 *in that place's own time*
  (`WEATHER_SWEEP_HOURS`) while somebody asked about it in the last 30 days.
  What people ask for is the day - high, low, sky, chance of rain - and severe
  weather. **The one exception is warnings**: a US question asks NWS for the
  warnings in force at that moment (`WEATHER_LIVE_ALERTS`, one free call, not
  repeated within ten minutes), because a twelve-hour-old warning list is the
  stale fact that could hurt somebody; if that call fails, the swept warnings
  are used and the writer is told when they were checked.
  **Kept structured, said at question time** (`weather.render`): periods
  already over are left out, an expired warning is gone, an observation older
  than two hours is never "now". Facts are worded as what the forecast calls
  for; a warning is stated as official with its end on the listener's clock;
  `live_facts.WEATHER` replaces the result rule with the forecast rule and
  allows a forecast eighteen hours. An episode built on weather is current for
  an hour (`cache.WEATHER_TTL_SECONDS`) and never prefetched. Weather is not
  outcome-dependent. `tools/verify_weather.py` makes the real calls.

<!-- rule:bank-for-guests -->
> **Current (PROBLEMS.md §998):** the page draws two rails, Made for you and Trending, still eight each; a guest's page the same two (`rails`).
> **Current (PROBLEMS.md §803, the owner 12.7: "Take away the see more entirely. It should show all 8 episodes for each rail that they can scroll through. There are other places within the app to get other kinds of information"):** every rail shows **eight** (`SECTION_SIZE`), scrolled sideways, and no rail ends in "View more" - web and iOS. Made for you's floor (`RAIL_MINIMUM`) is eight; the crowd rows and friends still never invent a tile. A guest's page deals the bank evenly (`topics.guest_rail_size`: eight, or fewer when five rails of eight would put a tile on two rails - never under four). The section screens and `/api/myfam/section` stay for installed clients. "Every rail shows four" below is history.
> **Current (PROBLEMS.md §191):** sports are no longer asked every fifteen minutes with nobody looking: only followed leagues, only while one of their games is on, and only when somebody drew myFAM recently; Finnhub is every two hours (rule:sweep-on-demand). "Only sports and markets are asked that often" below is history.
> **Current (PROBLEMS.md §174):** Trending cards no longer say the place (the card shows its subject like every rail), and View more is grouped by **continent** - Worldwide, the listener's own, then the rest busiest first; no Antarctica (`geography.continent_for`). "Each card says the place" below is history.

- **The evergreen bank is for a listener with no account, and the crowd row
  claims only what it can back.** *(§125, `topics.browse_inventory`,
  `MYFAM.md`.)* Two rules from one instruction, both reversing something this
  file had recorded as deliberate.
  **Amended again by §134, at the owner's direction: every rail shows
  exactly four, and only the two that *choose* are topped up** - Made for
  you and What you missed. "What FAM can't stop listening to" and the friends
  rail never invent a tile (fewer than four is honest; four once they can),
  and **Trending holds live stories only** - ranked by popularity and the
  listener's country and nothing else of theirs (`topics.rank_world`),
  chosen before any personal rail, and never the bank or the startup set,
  which the owner calls dummy data. A deployment with no live source has an
  empty Trending row that says why; `render.yaml` turns GDELT on for that
  reason. "Different picks" is gone - View more holds the rest.
  **And Trending is the stories now, by place** *(§135, at the owner's
  direction).* GDELT used to hand the row fifteen fixed *themes* - "inflation",
  "sport" - so it read the same every day. The sweep now reads a few hundred
  recent headlines worldwide and from each region's own press
  (`gdelt.discover`), groups the ones that share their names and words into
  stories (`news_clusters`, no model), and counts the **distinct outlets**
  running each: that count is the popularity the row ranks on
  (`topics.trending_score`). `stories.corroborate` folds a matching news story
  into a game, a price or a market, so the ranking is across everything FAM
  reads rather than each feed alone. Every story knows **where it is
  trending** (`geography.scope_for` over its publishers' countries: worldwide,
  a region, or a country); the rail keeps up to two of its four places for
  the listener's own part of the world (`WORLD_LOCAL_SLOTS`) and each card
  says the place, and View more is the whole of it grouped Worldwide, then
  theirs, then everywhere else (`topics.trending_groups`). The pool refreshes
  itself every fifteen minutes with nobody looking
  (`STORIES_BACKGROUND_SECONDS`) - **but only sports and markets are asked
  that often** *(§156, at the owner's direction)*: GDELT's news sweep, the
  trending registry and Polymarket have a floor of two hours
  (`STORIES_NEWS_INTERVAL_SECONDS`), and what they found is carried between
  their sweeps. Nothing here has made a real request from
  the build container.
  **Amended by §127, at the owner's direction: every drawn rail except the
  friends one now has a floor** (`topics.RAIL_MINIMUM` - six for Made for you
  and Trending, four for the other two), topped up *after* each rail has
  chosen from `_rail_fallback`, never by weakening a ranking. What follows is
  still how each rail *chooses*; the floor is what fills the gap under it.
  **"What FAM can't stop listening to" fills from plays and from nothing
  else.** It used to top itself up from the bank so it was never empty, which
  is a true statement about the *content* and beside the point: the heading is
  a claim about this deployment's listeners, and twenty-eight tiles nobody has
  played do not support it. §89's rule, on the most checkable fact on the
  page. An unplayed row is empty and says so; `tools/seed_demo.py` fills it
  for a demo, the same bargain Explore already makes.
  **And `browse_inventory` is the one definition of what a rail may offer**:
  no account gets the live pool plus the bank, an account gets the live pool
  plus the startup set. The bank is a first impression for somebody FAM knows
  nothing about and can keep nothing for - downloaded the app, has not signed
  up - and twenty-eight standing explainers are the right answer to "show me
  what this is" and the wrong answer to "what should I hear today".
  **It is a swap and never a subtraction**, and that is the load-bearing
  half: removing the bank alone would empty Made for you on any deployment
  with no live provider - every deployment today - and `WORLD_FLOOR` reserves
  its four tiles on the stated premise that rail has somewhere else to go. It
  is replaced with the fresher inventory, which is also the whole answer to
  "make it up to date": a startup query asks what changed recently and
  `SEARCH_MODE=always` researches it on the tap, so the tile is current
  because it was *retrieved* rather than because somebody edited a string.
  Rewriting the bank to be about today was the other reading and is the wrong
  one - evergreen is the property that lets twenty-eight tiles serve everybody
  from one shared script.
  This does **not** make the startup set warm inventory for a guest: a guest
  who has played something keeps the bank, and the set still leads only for
  somebody who has said and done nothing, which is what `startup.py` says it
  is for.
  **And a guest's whole page is the bank now** *(§154, at the owner's
  direction)*: every rail, dealt by facet (`topics.guest_feed`), marked as a
  sample, with an example DailyFAM playlist beside it
  (`/api/mixes/sample`). **It costs nothing**: no sweep, no prefetch, and a
  guest's tap on a sample tile plays only an episode whose audio is already
  kept - anything else is a 403 that opens sign-up, before the GPU is woken
  (`app._guest_play_gated`). `tools/warm_guest_bank.py` makes the bank's
  episodes once, paid by whoever runs it.
  **Two exemptions, and they are decisions**: the DailyFAM mix picker
  (`rank_bank`) and Explore New (`rank_might_like`) keep the whole bank,
  because the rule is about what FAM offers *unprompted* and both are places
  a listener went looking. Gating the picker would also empty it for exactly
  the listeners who can save a mix, which is §123 one screen over.
  Every surface reads the one function - `build_feed`, `build_section` and
  `rank_next_up`, the last on both passes, because the popup starts its first
  tile by itself and is the last place that should have a back door. The flag
  comes off `request.state.listener.is_authenticated` via `app._has_account`
  and never from a parameter. It defaults to **False**, the generous answer,
  because a caller that was never taught about accounts does not know - and
  defaulting the other way would silently empty a surface, which is the
  failure that looks like a design decision rather than a bug (§119).
  **And the gate is on what FAM *offers*, never on what it *reports*.** The
  two crowd rows are measurements over the play log, so an account holder
  legitimately sees a bank tile in "What FAM can't stop listening to" when
  listeners really played it - hiding the most-played episode in the app
  because of who is looking would be this change's own over-claim in
  reverse. The rails the rule governs are the ones that choose for you.
  Checking that also turned up a rail nobody is looking at starving that
  row: `might_like` is `UNSHELVED` and fills before `most_played`,
  reserving tiles so the drawn rails do not show what Explore New would -
  right for a rail that chooses, wrong for one that reports. It was
  invisible while the bank filler existed and data-dependent once it did
  not, so `most_played` now ignores that reservation while still avoiding
  every drawn rail.
  Nobody has heard one of these episodes; the freshness claim is about the
  mechanism, not yet about the writing.

<!-- rule:tile-title-angle -->
> **Current (PROBLEMS.md §706):** one more exception to "a signal is never a result": a tile the watcher raises for a followed subject is titled by what the outlets' headlines say happened (`rule:watcher`), never a score or a figure. And the watcher's judge is a second small call per pass, for every follower of a subject at once - still nothing per listener, nothing on the page-load path.
> **Current (PROBLEMS.md §280):** API-Sports is removed; a game's `live_line` is written by BALLDONTLIE's sweep (`balldontlie_scores.live_line`).
> **Current (PROBLEMS.md §267):** the pool and its ledgers are saved after every refresh and restored at boot (`story_store.py`, `STORY_POOL_DB`), so a redeploy no longer forgets a story's clock.
- **A browse tile is a title and an angle; the script waits for the tap.**
  *(§102, `stories.py`, `MYFAM.md`.)* myFAM's inventory is now the evergreen
  bank **plus** a live story pool built from four sources, and the pool is the
  cheapest thing in the product per tile offered: one background sweep and
  **one small model call per refresh window, for every listener**, composing
  only what is new since the last one. Forty tiles cost one call, not forty.
  Four rules hold it up. **A signal is a measurement and never a result** -
  coverage volume, a traded price, a betting line, a fixture status - because
  a tile is written before anything is researched, so a result on one is §88
  with a larger audience. **One exception, at the owner's direction (§135)**:
  a game's score reaches the card as `live_line`, written in code from
  API-Sports' scoreboard on every sweep and drawn *beside* the title, never
  composed into it - a score re-read every fourteen minutes that says how old
  it is, not one frozen into a sentence. **How hard and how long to push** is written down
  (`DOMAIN_WEIGHT`, `DOMAIN_SHELF_LIFE`, a cooldown after expiry) rather than
  left implicit in a sort order, and `first_seen` is the clock, so a story
  that keeps being reported does not get to be new again. **Variety is capped
  twice** - in the pool and in each rail - and the cap is a cap on what is
  available, never a quota on what is not: a listener with one interest still
  gets a full rail. And **nothing on the page-load path awaits anything**, so
  there is no route from opening myFAM to generating anything; a test reads
  `build_feed`'s own source to keep it that way.
  One of those four has a general form worth carrying past this feature
  (§103): **an eviction that forgets is a creation.** The variety cap used to
  discard what it passed over, so the next sweep admitted the same subject as
  brand new, reset its clock, and paid for it again - a story that could never
  age, expire or cool off. The pool now keeps more than it offers and
  `_FIRST_SEEN` holds the clock independently of membership. Anything here
  with a lifecycle needs its clock kept somewhere that outlives its membership
  of the thing that shows it.
  What that costs, stated: a wrong guess about what is worth offering costs
  one composed tile nobody taps, which is a fraction of a cent. What it must
  never cost is availability - no key, a timeout, a refusal and a broken
  provider all fall back to a templated tile and say so, which is the same
  rule episode intelligence lives by.

<!-- rule:card-hook-startup -->
> **Current (PROBLEMS.md §1027, the owner 12.31.26: "Don't include the descriptions anymore. I think just have the headline"):** a tile carries **no description**: the subject, the title and, on a game, its line. DailyFAM's rails, their full view and the sign-up sample alike, web and iPhone; `seedHook`, `fitSeedWords` and iOS's `Tile.hook` are gone, and nothing replaces the line. This supersedes §899's four shared lines, §831's visible sentence and §116's hook below. A row is still one height (§899): every card is as tall as the tallest beside it, which two lines of title keep close. `angle`, `subtitle` and `card_angle` are still written, budgeted and sent - an installed iPhone app draws them until it updates - and Explore's and a playlist's rows keep their line.
> **Current (PROBLEMS.md §899, the owner 12.14: "go with option A, and build the levels of option E as well, character caps"):** every DailyFAM tile on a rail is one height. Its words are four lines, shared: the title at most two (clamped), the line the rest - three under a one-line title, two under a two-line one, one fewer for a score or filler line. Caps are in characters, because characters decide lines: a title `MAX_CARD_TITLE_CHARS` (38), a line `MAX_CARD_LINE` (52), or `MAX_CARD_LINE_LONG` (80) under a title of `TITLE_ONE_LINE_CHARS` (18) or fewer (`startup.card_line_limit`), each under the fit measured with the app's fonts. The writer, composer and watcher are asked in characters too. The page measures the drawn title and holds the line to the lines left (`fitSeedWords`); iOS uses the server's count. This supersedes §831's "whole angle for a cut line": the line is drawn as cut, and the clamp's "…" is only the net for words written before the caps.
> **Current (PROBLEMS.md §831, the owner 12.9: "the whole descriptive sentence should be visible ... capitalize the first letter"):** on DailyFAM's rail and its full view the hook is not clamped and its first letter is a capital; a `card_angle` that `short_hook` could only end with an ellipsis is not drawn - the whole `angle` is. `MAX_HOOK` still shortens the server's `card_angle`.
> **Current (PROBLEMS.md §747, the owner: "All of these thumbnails on dailyFAM are WAYYYY too wordy"):** every browse card's line is held to `MAX_HOOK` and its title to `MAX_CARD_TITLE_WORDS` (8) in code (`app._short_cards`, `startup.short_hook` / `short_title`): a line is cut at a clause, else at a word with an ellipsis; a title only at a clause, never mid-thought. The writer is asked for a title of three to six words and a summary of six to ten; the watcher's title six words and direction eight; the composer's title 3-6 and angle eight. The player still shows the whole title.
> **Current (PROBLEMS.md §811):** the §696 line below is no longer drawn on a followed topic's own card - only on one from the subject next door (`related`), see `mfy-topics`.
> **Current (PROBLEMS.md §696, the owner 11.26):** a Made-for-you card that is there for a followed topic also says so - "Because you follow X", a second line above the hook (`seedBecauseHTML`, the tile's `why`). The hook itself is unchanged and is still the episode's - see `follow-topics`.
> **Current (PROBLEMS.md §174):** the eight startup questions are written ahead at every Trending edition slot (`trending_bank.write_startup`, `STARTUP_WRITE_AHEAD`, needs no GNews key), rewritten each slot because they ask about *this week*, so a card carries the episode's own title (§161's `_name_written_tiles`) before anybody taps. The ninth, local question is never written ahead: it is personal. An outcome-dependent brief is still left for the tap.

> **Current (PROBLEMS.md §168):** `render.yaml` now turns GDELT on, so "`GDELT=1`, which no deployment has" below is stale.

- **A browse card's one line is about the episode, and a new listener's page
  is not four explanations.** *(§116, `startup.py`.)* Two halves of one
  mistake - a surface saying something true about *itself* where something
  useful about the *episode* belongs.
  The card said why the rail had chosen it ("Because of what you have
  played", "Playing across FAM now"). Accurate, and no help: somebody
  scrolling is deciding whether an episode is worth three minutes. The line
  is the episode's hook now - `angle`, then `subtitle` - and the bank's
  twenty-eight subtitles are rewritten from descriptions into hooks. The
  rail's reason survives only for a tile carrying neither, which nothing
  produces. **The rail and its "View more" screen draw it through one
  function**, because they were two and one tile had two different second
  lines depending on which drew it. It is clamped to two lines and the
  strings are budgeted in Python (`startup.MAX_HOOK`) rather than measured in
  a browser - a clamp is the one failure that hides itself, and §115 is what
  measuring text in this container buys.
  And a listener with no account and no chosen interests got **one row of
  content and four empty-state sentences**, because every rail is a query
  over an event log and there was nothing to rank. Not a bug in the ranker -
  a rail claiming relevance *should* be short rather than padded - so the fix
  is a third inventory rather than a weaker floor. `STARTUP_TOPICS` is **one
  time-anchored question per facet**, and the time-anchoring is the whole
  feature: `SEARCH_MODE=always` means the episode is researched on the tap,
  so the tile costs nothing at page load, needs **no live provider
  configured** (the story pool is off until `GDELT=1`, which no deployment
  has), and `research.NoEvidence` refuses rather than writing a stale one
  from memory. One per facet because the eight are the whole pickable
  vocabulary and a cold start knows nothing about which one this listener
  wants; which *leads* comes from `popular_facets`, like the first-run
  picker.
  Four rules hold it up. **A prior is not a taste**, so the heading is
  **Start here** rather than "Made for you" - the tiles are worth offering
  and the ordering is real, but it is what other people play; `taste_source`
  carries it and `build_section` carries it too, or "View more" would open on
  the empty list the rail exists to avoid. **Only that rail gets it** - the
  friends rail and "what went past you" are statements about a graph and an
  impression log that a prior cannot supply, so they stay empty and keep
  their sentences. **`cold` is derived, never stored** (`not profile`): a
  "they skipped the intro" flag cannot say whether behaviour has since
  arrived, and as it is, one play retires the whole thing - the algorithm
  *before* the algorithm, not a second one beside it. And **plays of the set
  never feed `popular_facets`**, or the prior would spend the deployment
  confirming its own opening guess, which is the feedback loop the impression
  rule already forbids arriving through a different door.
  A tile claims nothing about the world, because it is written before
  anything is retrieved - §88 and §102 one layer earlier, and a test bans
  results, outcomes and digits from the titles and hooks. **Nobody has heard
  one of these episodes**; there is no key here, and quality is the whole
  point of this set.

<!-- rule:heard-not-tapped -->
> **Current (PROBLEMS.md §639):** a heard listen also keeps the **day** it was heard on (`heard_days`, one row a listener a day), because `heard_listens` holds only the latest time a question was heard. /admin's "Listeners who came back" counts from it: who heard something in the last seven days and also in the seven before. Never read for taste or a crowd row; cleared with the log and on account deletion.
- **A listen is something heard, not a tap** *(§433, at the owner's
  direction; `topics.counts_as_heard`, `_heard_pairs`, `EventStore.note_progress`.)*
  The server writes a `play` the moment it begins sending audio - before a
  word is heard, and even when the episode then fails - and the crowd rows
  read nothing else, so a two-second tap, a skip and a failure each counted
  as a listen, and one person tapping an episode six times topped the row.
  Now **What FAM can't stop playing**, **What your friends are listening
  to**, the friends' faces on a card and **What you missed last week** count
  a listener only once they heard it: `HEARD_SECONDS` (30) in, or
  `HEARD_SHARE` (30%) of a shorter episode - the real length once the player
  has it, else the minutes - or a finish.
  * **The server's clock holds the position.** The player reports where it
    is (`/api/progress`, every fifteen seconds); `note_progress` keeps a
    heard listen in its own table (`heard_listens`, never read for taste)
    only when the time since the server began serving the play covers the
    threshold at `MAX_PLAYBACK_SPEED` (2x). A `complete` sooner than
    `MIN_HEARD_ELAPSED` after its play was scrubbed to and is not a finish.
  * **A skip below the threshold cancels the listen**, because nothing was
    heard to count; a play alone, or a play and a skip, is not on a tally.
  * **People before listens** (`_by_listens`): the most played row ranks by
    how many people heard an episode, total listens only the tiebreak.
    This narrows §181's "in order of total listens" at the owner's direction.
  * **A friend's creation is not a listen**: an episode a friend wrote counts
    on their rail only once they heard it.
  * The taste model still reads every `play` - a tap is a statement of
    curiosity - and nothing here changes its weights.
  * /admin shows **Tapped against heard** (`topics.listen_report`): per
    question, people served, people who heard it, people who finished.
    A wipe and an account deletion take `heard_listens` with the log.

<!-- rule:missed-rail -->
> **Current (PROBLEMS.md §998, the owner's screen reorganization):** off DailyFAM on both clients. The ranking stays and installed apps are still sent it.

- **The weekly recap is a rail, not a popup.** *(`topics.rank_missed`,
  `MYFAM.md`.)* It was one episode *about* somebody's week, fired on the first
  open on or after Sunday - so a thin week produced an episode about having had
  a thin week, in front of somebody who opened the app to listen to something
  else. **What you missed last week** is a shelf of episodes they can still
  have: what FAM put in front of them in the last seven days and they did not
  take.
  **Superseded by §141, at the owner's direction** - what follows is the
  history. The rail is now cached episodes other listeners played three to
  seven days ago that this one never heard, none written from a live feed,
  most-listened first, with no impressions, no story pool and no top-up.
  **What counts as "missed" is wider than what FAM showed you** *(§114, at
  the owner's direction, reversing the line below it).* It used to be the
  impression log and nothing else, and that made the rail a report on our own
  delivery: a listener who did not open myFAM last week missed nothing, by
  construction, however much happened. Membership is now three things, any of
  which qualifies - **offered to them**, **played by other listeners this
  week**, or **in the live story pool**. All three genuinely went past this
  listener in the last seven days, which is what keeps the heading true.
  **The standing bank is still not a source**: an evergreen explainer nobody
  was offered and nobody played did not happen last week, and putting one
  here to make the row look full is the padding this rail was built against.
  *(§127, at the owner's direction: that is still what the rail **chooses**,
  and the floor then tops it up to four from the rest of the inventory -
  which is exactly that padding, asked for knowingly.)*
  **And relevance is a floor, not just a sort.** "Only the ABSOLUTE MOST
  RELEVANT" is the whole of the instruction, so a tile this listener has no
  affinity for is not offered at all - short beats padded. With **no profile
  at all** it falls back to what it always was, offered-newest-first:
  impressions never reach `taste`, so every score is zero, and a floor over
  nothing would empty the rail for exactly the listener it is most use to.
  Two rules survive the widening unchanged, and the fill order does not.
  **An impression still never becomes taste**: it decides *membership*, which
  is a fact about the feed, and `_affinity` decides the *order*. And **it can
  only offer what it can still resolve** - the bank plus what the pool still
  holds - because a tile invented to stand in for an expired story is §102
  with a heading on it. What moved is that **trending is the rail's last
  source rather than its first**: `missed` still fills before the crowd rows,
  with the live pool excluded, and is topped up from the leftovers afterwards,
  because a brand-new story nobody has been shown is one *Made for you* exists
  to offer and a tile already on the page is not one anybody missed.
  The empty sentence claims none of the three nothings: somebody who was not
  here last week was offered nothing, somebody who played everything missed
  nothing, somebody for whom nothing was relevant is shown nothing, and the
  rail cannot tell them apart.
  What went with the popup: `/api/recap`, `topics.weekly_recap`, the
  scheduling in `preferences.py`, the Settings row that switched it off, and
  the two tiles above Your FAM's threads. The `weekly_recap` and `recap_week`
  *columns* stay, read by nothing, on the same reasoning as the language field
  - they are what a scheduled digest would read on the day there is one.
<!-- rule:trending-category-pin -->
> **Current (PROBLEMS.md §1022):** a composed tile is also held to **the teams its signal names** (`stories._teams_added`, `episode_logos.unsupported_teams`): an angle naming another is replaced by the signal's own line, a title or a question that does is templated. Sport only, in code, and it leans towards silence: a team counts as named by any of its names, its nickname with a capital, what the press shortens it to, or its place when one team in the league has it.

- **A composed story names its category and its anchors.** *(PROBLEMS.md
  §188, `stories.resolve_category`, `stories.pin_query`,
  `trending_bank.anchors_of`.)* The composer chooses the most specific
  category-tree node a story is about; it is resolved against the tree in
  code, corrects a news story's tags (`refine_tags`: other facets' tags
  dropped, its own facet's kept - a game or market move keeps its provider's
  filing), and decides the tile's picture and facet word ahead of the
  query's words - never the alphabetically first keyword tag. A GNews story's shared names travel as `Signal.anchors` and the query
  must name one, appended in code when the composer did not, so research
  searches for the event and not a theme it stands for. Names only, never a
  headline, and all of it inside `query` so `key_for` needs no new field.
<!-- rule:trending-floor -->
> **Current (PROBLEMS.md §499, the owner's 11.3 packet):** one personal exception joins the heard story (§136): a story the listener said "Not interested" to (a tile's ⋯) is not offered to them on Trending or its View more. It removes that one story for that one listener and changes nothing else in the world row's order - no taste, fatigue or engagement reaches it.
> **Current (PROBLEMS.md §168):** Since §134/§139 Trending is chosen first from its own GNews edition and never draws on the live pool, so the reservation below is history.

- **Trending keeps four tiles, and takes them before anything else chooses.**
  *(§114, `topics.WORLD_FLOOR`.)* It was filled **last**, from what the four
  personal rails had not claimed - and Made for you draws on the same live
  pool, so on a day the pool held five stories and a listener's taste matched
  four of them the world row got one. The floor is reserved before the fill
  loop runs. The trade, stated rather than buried: on a thin pool Made for you
  loses its best live tile. That is the right way round **only** because Made
  for you draws on both inventories and can never be empty - the bank is
  twenty-eight topics - while Trending draws on the live pool alone and has
  nowhere else to go. And the reservation happens only when it *buys* the
  floor: a pool of one cannot fill the row however it is shared out, so
  holding that story back would cost the personal rail its tile and still
  leave Trending short.
<!-- rule:ranked-lists -->
- **Explore's numbered lists are what people heard, in seven days** *(PROBLEMS.md
  §999, the owner's screen reorganization, phase 2; `/api/explore/ranked`,
  `topics.heard_tallies`, `topics.rank_heard`.)* Three kinds from one
  endpoint: **Most Played** (the owner's name for it, 2026-12-24, so it is
  never confused with Trending, the news), **What your friends are listening
  to**, and one for each category the server knows.
  * **Ranked by people**, on the existing listen (`rule:heard-not-tapped`):
    one listener is one however often they replay; then total listens; then
    the newer story. `RANKED_WINDOW` is the one window for all three.
  * **Ten are numbered and never one more**, and **nothing is numbered that
    nobody heard**. The spec's fallback, filling a short list from the day's
    news, is not built: the owner named the list Most Played, and a story
    nobody played is not that (`rule:two-crowd-rows`). What was asked for
    instead ("the next ones after that should still be there, but not
    numered") is `more`, `rank` 0: the eleventh on, then the rest of today's
    Explore in its own order, Trending's stories first.
  * **Friends' `more` is friends' only.** The heading is a claim about them.
    Friends are `social.circle_of`, without anybody in private mode; which
    friend, and how many people, never leave the server.
  * **An episode is its question, at any length it was made**, from the
    shared filing (`_filed_shelf`): two lengths are one place, follow-ups are
    never there, and one no category holds is on Most Played alone. The crowd
    rails still look only at the browse length; these do not.
  * **A search in other words counts for the episode it played**
    (`topics.heard_as_kept`): a near match records the words searched, and
    the history row's episode id says what was heard.
  * **Kept is enough; current is not asked.** It is a list of what was
    played, so an episode past its clock stays while it can be replayed, by
    its `episode` id (`rule:cache-week`). One a tap could not play is left
    out.
  * The same order for everybody: what a listener has heard keeps its place.
    `rank_most_played` and `rank_friends` are untouched: the website's
    samples and installed apps read them.
<!-- rule:two-crowd-rows -->
> **Current (PROBLEMS.md §998, the owner's screen reorganization):** "Most played episodes today" is off DailyFAM on both clients; Trending stays. The count behind it is kept for installed apps and the website's samples; Explore's "Most Played" (§999, `rule:ranked-lists`) is its own ranking, over seven days.
> **Current (PROBLEMS.md §267):** a tap still researches from scratch and `why_now` is still never evidence; research now also searches the tapped story's own outlets beside the first rung (never waited for) and appends the provider's dated measurement (`stories.context_for`), never the composer's words, never read by EI.
- **Two rows on myFAM, two questions, and they are not blended.** *(§90,
  `trending.py`, `TRENDING.md`.)* **"What FAM can't stop listening to"** is this
  app's own play counts over its own bank — it already existed under the key
  `trending`, which is why that key is now `most_played`: it was always FAM's
  popularity, never the world's. **"Trending"** is what the world is paying
  attention to, from an outside feed. They can disagree, and a listener reads
  them differently, so blending them into one ranking would lose both signals.
  **It is a different subsystem from live facts on purpose.** `live_facts`
  resolves an entity and fetches its state, in seconds, with a status
  vocabulary; trending has no entity and no status and moves in minutes. One
  changes what an episode *says*, the other what is *offered*. They compose
  without coupling: a trending tile about a game becomes an ordinary question
  when tapped, and `live_facts` answers it. **Trending feeds the bank; live
  facts feed the evidence.**
  The cost design is why it is worth having, and it is the inverse of live
  facts': **one fetch serves every listener**, so this is the cheapest place in
  FAM to add live data rather than the most expensive. That dictates the rest —
  the cache is global rather than per listener, `build_feed` reads it
  *synchronously* so the ranker stays a pure function of the log plus the cache
  (one that fetched could not be tested offline), and `/api/myfam` *schedules* a
  refresh rather than awaiting one, because the browse surfaces are where the
  wait must be zero.
  Three rules on what a source may return. A tile carries **a question worth an
  episode, never a headline** — a headline query produces an episode that
  restates the headline, and a score belongs to `live_facts` anyway. `why_now`
  is **a subtitle and never evidence**: tapping a tile researches the question
  from scratch, which is what stops a stale blurb becoming a stale episode, and
  a test asserts `build_prompt` never mentions trending. And an item's id is
  hashed from the **subject** rather than the query, so a rephrasing between
  refreshes does not mint a new tile that fatigue can never damp.
  **An empty row is a fact about this deployment and never a claim about the
  world** — the browse-surface form of §89, with a different sentence for each
  of the four ways it can come up empty, and a test that none of them says
  "nothing is trending". Nothing real is connected yet.
<!-- rule:cache-week -->
> **Current (PROBLEMS.md §612, at the owner's direction: "they should all be cached"):** a shared link is no longer written again past its window - see [sent-is-kept]. A tile past its window still is.
- **Every episode is kept a week and stamped with when it was sourced; how
  long it stays *current* is what `ttl_for` decides.** *(§143, at the owner's
  direction.)* `CACHE_LIFE_SECONDS` (a week) is how long a row lives, from
  `scripts.sourced_at`; `fresh_until` is how long a *new request* may be
  served it. Replay surfaces (Explore) play anything kept, labelled with its
  sourced time; every path that would write an episode asks `get(key)`,
  which is current-only, and writes a new one otherwise. So `0` below now
  means "never current", not "not written". Evergreen is current for the
  whole week. A shared link or a tile past its window is written again, as
  it was when the row simply expired. `CACHE_LIFE_SECONDS=0` with
  `CACHE_TTL_SECONDS=86400` restores the old cache exactly.
<!-- rule:sent-is-kept -->
- **A sent episode is kept as long as its message or link is, and replays by
  id** - and so is a saved or vibed one, as long as it is saved or vibed
  (`items.episode`, `echoes.episode`; same validation, same sweep). *(§612, at the owner's direction: "I just clicked on an episode sent
  to me and it generated a full new one. This is not acceptable.")* Every
  send names the episode (`episode` on a message and a share row); the
  server keeps a sender's id when it is this question's - plain key, a row
  written for this question, or still being written and in the sender's own
  history - never another question's. Each sweep, and boot before the purge,
  holds every named episode's script (`hold_episode`, the archive copy and a
  row past its clock included) a week and a day ahead; the sweep keeps an
  archive copy's audio only when an id names it (`named`). Held is never
  current. Lengths are read with `as_minutes`, never `int` (1.5 is a key).
<!-- rule:heard-is-kept -->
> **Current (PROBLEMS.md §998):** a history row also says where an unfinished episode was left, and carries on from there. Only within the episode the row names: a position in another day's answer to the same question is not used.
- **A heard episode is kept, and the same question is the same episode.**
  *(§173, at the owner's direction: "all episodes in recent listening history
  should be cached, there are no exceptions".)* Every served episode has an
  identity, `cache.episode_id` = its key plus when it was sourced, sent as
  `X-FAM-Episode`; the listening history stores it and replays with
  `/api/audio?episode=`, which plays that episode current or not and
  **never writes** (409 if gone). A key written again with different words
  moves the old row and its audio to `archive_key(key, sourced)` - never
  current, no vector, `origin = "archive"`, off every feed and rail - rather
  than overwriting it. A history row pins what it names (`keep_until`) for
  the history's two weeks. And the volatile window (`CACHE_TTL_VOLATILE`,
  also the scheduled-game window) is two hours, not fifteen and thirty
  minutes: "upcoming dodgers game" asked twice in an afternoon is one
  episode. `in_progress` is still never current. Kept audio is still under
  `AUDIO_CACHE_MAX_MB`; past it a heard episode replays its same script in
  its same voice, synthesised once more.
<!-- rule:ttl-from-evidence -->
> **Current (PROBLEMS.md §859, the owner 12.10: "if the game still hasn't started the preview episode should be cached as soon as one person listens to it. During the game, it should be cached for 15 minutes, then the follow up episode after the game should be cached as soon as the first person generates it"):** a **game card's tap** (a `topics.GAME_TILE_PREFIX` id) asks one question per phase (`topics.game_query`: a preview, the game, how it ended - three keys), and its window is the scoreboard's, read at the tap (`cache.game_ttl`): a preview until kick-off, the game under way `GAME_LIVE_CACHE_SECONDS` (900), the result the ordinary ceiling. It overrides `ttl_for` for those taps only; a typed search about a game in progress is still never current.
> **Current (PROBLEMS.md §359, at the owner's direction):** an **edition's** episode about a game in progress (DailyFAM's or the rails', `daily_edition._finish`) is current for `EDITION_IN_PROGRESS_SECONDS` (1800) instead of never, keeping its title, hook and category on the tile; a tap after the window writes a new one. `0` restores never current. `ttl_for` is unchanged, so a tap's own episode of a live game is still never current, and the rails edition joins DailyFAM's as the stated exception to "prefetch never warms an outcome-dependent script".
> **Current (PROBLEMS.md §320):** the one place question words touch the window: EI's gate removes a window **longer than a week** from a question nothing marks as a moment (`time_bound`), so such an episode is kept as long as any evergreen one. A window of a week or less - EI saying "a moment" - is never removed, so the volatile TTL is never lost to a word list.
- **How long a script stays current comes from what it was built on, never
  from the words of the question.** *(§89, `cache.ttl_for`.)* It used to be a keyword
  match, and `"Chiefs game"` — the reported case — contained no volatile word,
  so an episode about a game in progress was cached for **twenty-four hours**
  and, because `recent()` is the Explore feed, *published* as a finished one.
  **Do not fix this class of bug by adding keywords.** §76 settled that: a
  keyword list can always be widened by one more word, and "Chiefs", "game"
  and "score" would each have missed "how is the match going". The precedence
  is live status, then `outcome_dependent`, then the evidence window, then the
  keyword list as the floor for paths that have none of those — and `0` means
  do not cache, which is what `in_progress` returns, because no TTL is short
  enough for a score. Ordinary static content is untouched.
  > **Current:** in the **sports** domain a score or game update (EI's
  > `recap` or `update` intent) that is not `final` is never current either
  > *(§182, at the owner's direction: no cached scores or game updates)*;
  > domain and intent are EI's, carried on `ScriptNotes`, never the words.
  > Not keyed on `outcome_dependent`, which `gate` sets for every
  > live-domain brief - a preview keeps §173's two hours. The DailyFAM
  > edition passes neither, as the stated exception.
  The plumbing is the part that is not obvious: the pipeline holds the
  **unprepared** plan at the write site, so the volatility facts come home on
  `ScriptNotes` alongside `thread` and `research`.
  **Prefetch obeys two extra rules**: it never calls `live_lookup` at all (a
  warmed live fact is stale by definition, bought at full price), and it never
  warms a *script* for an outcome-dependent question — the brief is kept,
  because that is a claim about what is being asked and it keeps.
  **The DailyFAM edition is the stated exception to the second** *(§143)*: a
  "last 24 hours as of today" prompt at 05:00 asks about things that have
  happened, and it runs the live lookup as a tap would. A game still in
  progress at write time is kept and never current, so the tap writes it.
<!-- rule:depth-not-words -->
> **Current (PROBLEMS.md §219):** depth needs material: past `BROWSE_MINUTES` each extra minute adds a source to the evidence packet and four minutes or more a third highlight each (`research.packet_size`), out of the results the one search already returns. Two minutes and under is the configured packet unchanged. A five-minute search used to get two minutes' evidence and so ended near two.
- **Duration buys depth, not words.** *(§82, and this sharpens "duration is a
  ceiling".)* `DEPTH_BANDS` says what each band of minutes is *for* —
  orientation, understanding, depth, the full arc — described as content and
  never as a word count, and the band reaches the prompt. A story shape per
  episode type reaches it too, and **as a shape, never as boxes**: the prompt
  before the rewrite imposed the same five beats on every topic, so a golf
  recap had to invent something for "the main debate or open question".
  `build_structure_note` names the shape and, in the same breath, says a beat
  with nothing real behind it is dropped rather than filled. A test pins that
  wording, because losing it turns a structure back into a template.
<!-- rule:prefetch-same-key -->
- **Prefetch writes into the same cache, under the same key, as a live
  episode.** *(PROBLEMS.md §83.)* That is the whole design: nothing on the tap
  path changes, and a tap on a warmed tile is an ordinary cache hit. Which
  makes the key the ball game - two implementations agree today and drift the
  first time one gains a field, and the failure is silent and total (every
  speculative script paid for and never read, with the feed looking exactly as
  it did). So `pipeline.key_for` and `bucket_for` are module-level, the
  pipeline delegates to them, and a test reads the pipeline's own source to
  keep it that way. **If you add a field that changes what an episode is, it
  goes in there and nowhere else.**
  **Two warm levels**, which is the honest shape of "how much to prefetch":
  `brief` runs contextual relevance only and is the default - it removes the
  seconds EI costs for one small call - and `script` writes the whole episode,
  so the tap pays nothing and a wrong guess costs a full one. A warmed brief
  expires, because a brief is a claim about *now* and a stale one would make
  the episode confidently about the wrong day; a degraded brief is never kept
  at all, since that would be a tap silently skipping EI after paying for it.
  Four things it may never do: **compete with a live listener** (the serving
  path marks itself, prefetch stands aside, one warm at a time), **spend past
  its ceiling** (episodes, briefs *and* dollars - a 10-minute researched
  episode costs several times a 1-minute one and a brief a fraction of
  either, so one count for all three binds on the wrong thing: §105 found 50
  *briefs* being a whole day's warming with the dollar budget untouched), **warm anything personal** (the same
  `is_shareable` rule a live episode obeys), and **pretend it is paying** -
  warmed and taken are counted separately per source, recorded from the
  serving path with the key that actually hit, and reported as `None` rather
  than `0` when there is no data, because zero out of zero reads as failure and
  is actually silence. **Briefs are counted beside scripts** (§105), or the
  shipped level would report "no data yet" forever - counted on every tap that
  uses one rather than once per key, because the store is in-process, and never
  counted when the brief was degraded and therefore dropped.
  **It ships on at `brief`, and myFAM is what schedules it** *(§105, reversing
  §83's "it ships off").* `/api/myfam` calls `prefetch.schedule_cycle` when
  the page is drawn and never awaits it, the same shape as the story sweep
  beside it - for as long as this module existed nothing called `run_once` at
  all, so every source, budget and ledger in it was inert. Three things that
  scheduling had to bring with it, each of which would otherwise have made the
  warming worthless or expensive: a **per-listener cooldown**
  (`PREFETCH_CYCLE_SECONDS`), because a browse page is drawn far more often
  than it is acted on; the **length the surface is showing**, passed down to
  `Prefetcher.plan`, because minutes are in both keys and myFAM has had a
  length control of its own since §95; and a **skip for a brief already held**,
  because a brief keeps for an hour and a cycle can come round every five
  minutes. Warming whole scripts stays opt-in (`PREFETCH_LEVEL=script`) and
  still wants the hit rate first. `python tools/prefetch_report.py` shows what
  a deployment would warm without spending anything; `--live` reads the hit
  rate off a server.
  > **Current:** one stated exception, while it is a trial (PROBLEMS.md
  > §269): the editions' own writer (`EDITION_WRITER_MODEL`) changes the
  > words of an edition's episode and is deliberately *not* in the key, so a
  > tap hears what the edition wrote. Metering records the model each
  > episode was written on. Revisit if the editions' writer is kept.
<!-- rule:candidate-reason -->
- **A candidate says why it is a candidate.** *(§83, `prefetch_sources.py`.)*
  Every guess carries a reason in words - "#2 in trending, the same tile for
  everyone", "in their 'At the gym' mix (typed, so shared with nobody)" - and
  it survives to the report, because the only way to judge a prefetcher is to
  see which *kinds* of guess get taken. The source ordering is a **cost design,
  not a ranking one**: trending and the live story pool are identical for
  everybody so one warm serves every tap, a bank mix member is shared where a
  typed one is a script a day for one person, and a feed rail is the most
  personal and least shareable. **The story pool is the one with most to gain**
  (§105): a tile there is a title and an angle, so the subject is still
  unresolved at the tap, which is exactly the call a warmed brief has already
  made.
  Sources are **forbidden to call a model or the network** - one that costs
  money to *ask* turns a speculative saving into a certain spend - and a test
  reads the module rather than trusting the rule.
<!-- rule:small-calls-haiku -->
- **The small calls run on Haiku 5.5; the writer runs on `MODEL`.**
  *(PROBLEMS.md §227, at the owner's direction.)* The brief, the tile
  composer, the category placer and the thumbnail calls default to
  `config.SMALL_MODEL` (`claude-haiku-5-5`) and never follow `MODEL`; each
  has its own setting to move it back. The admin question box follows
  `MODEL`. Metering prices every call at its own model's rates, because one
  episode's calls run on different models; every model the code can name
  must be in `metering.PRICES`, or prefetch's dollar budget cannot see it.
  The brief's quality on Haiku is unmeasured until `tools/ei_eval.py` runs
  with a key.

  > **Current:** reversed by the owner (PROBLEMS.md §249): the brief,
  > composer, placer and thumbnails follow `MODEL` (Sonnet) again, each still
  > settable on its own. `config.SMALL_MODEL` names only the photo check
  > (§225), which stays on Haiku. What §227 added that is not about Haiku
  > stays: per-call pricing in metering, the 5.5 rows in `PRICES`, an empty
  > setting meaning the default, and the boot check of any model a call uses
  > besides `MODEL` (`credentials.models`).
  >
  > **Current:** the brief alone is back on Haiku 5.5, at **medium** effort,
  > at the owner's direction (PROBLEMS.md §261): `EI_MODEL` defaults to
  > `config.SMALL_MODEL` and does not follow `MODEL`; `EI_EFFORT` defaults to
  > `medium`. The writer, composer, placer and thumbnails are unchanged.
  > `EI_MODEL=claude-sonnet-5 EI_EFFORT=low` restores §249's brief without
  > a deploy of code. Watch `episode_intelligence.since_boot` in
  > `/api/health`: `timeout` above ~1% of briefs means drop to
  > `EI_EFFORT=low`; `out_of_room` above ~1% means raise `EI_MAX_TOKENS`.
  >
  > **Current:** the brief stays on Haiku at medium and is given the room
  > and shape it needs (PROBLEMS.md §268, at the owner's direction, after
  > `since_boot` read 5 timeouts in 11): it is **two calls at once**
  > (`PARTS`: one works out the request, one words the searches and names
  > the episode; `EI_SPLIT=0` sends the one call); briefs nobody waits on -
  > prefetch and the DailyFAM and Trending editions - get
  > `EI_AHEAD_TIMEOUT_SECONDS` (30), and only a listener in front of the
  > first word is held to `EI_TIMEOUT_SECONDS`; the instructions carry
  > *(both ceilings are gone since §602 - see the note below)*;
  > worked example briefs in one cacheable block (`EI_EXAMPLES`); and
  > `/api/health` counts and times briefs by path (`since_boot_by_path`,
  > `seconds_by_path`, `parts_since_boot`). `since_boot` stays the total.
  > **Current:** the brief is **three** calls at once since §270 (the third
  > plans the piece, `EI_OUTLINE`). And **the writer is on Haiku 5.5 at
  > `low`** (PROBLEMS.md §272, at the owner's direction): its own setting,
  > `WRITER_MODEL`, never `MODEL` - `MODEL` is in every episode's cache key
  > and stays the composer's, placer's and thumbnails'. Not in the key, so a
  > tap still finds what an earlier writer kept; an account without Haiku
  > writes on `MODEL` (boot check). The photo check stays on `SMALL_MODEL`.
  >
  > **Current:** where nobody waits - the editions, the write-ahead and
  > prefetch's script warms - the writer is Haiku 5.5 at **high**
  > (`AHEAD_WRITER_EFFORT`, PROBLEMS.md §522, at the owner's direction:
  > "for when nobody waits, it's supposed to be haiku high"), as Shakespeare
  > is there (§440). searchFAM stays at `EFFORT` (low), so the first word is
  > not moved; `EDITION_WRITER_EFFORT`, when set, still wins for an edition.
  >
  > **Current:** **medium, not high** (PROBLEMS.md §654, the owner,
  > 2026-11-18, after Claude per episode rose: "the writer for episodes
  > written ahead should be batched and on medium effort, not high").
  > `AHEAD_WRITER_EFFORT` defaults to `medium`; `high` restores §522. Only
  > the writer: the ahead brief (`EI_AHEAD_EFFORT`) and Shakespeare are
  > unchanged.
  >
  > **Current:** **the brief has no time limit** (PROBLEMS.md §602, at the
  > owner's direction: "Brief took too long shouldn't be an option, it
  > produces an empty episode. There shouldn't be a time limit on the
  > brief, but we first want to try to reduce the time"). `EI_TIMEOUT_SECONDS`
  > and `EI_AHEAD_TIMEOUT_SECONDS` default to `0`, none; a number puts §268's
  > ceiling back. A slow brief is waited for; only a call that fails
  > degrades it. C3P0's half gets the client's own ten-minute timeout
  > (`NO_BRIEF_LIMIT_SECONDS`), because the agent layer refuses a call
  > without one. The outline's grace on the search path is unchanged (it
  > never degrades the brief, only drops the plan). To reduce the time: the
  > brief's instructions are cached for an hour (`EI_PROMPT_CACHE_TTL`), and
  > `/api/health` -> `episode_intelligence.parts_usage` reports each part's
  > tokens written, tokens per second and cache hits, so the next lever is
  > chosen from where the seconds actually go.
  >
  > **Current:** **the brief made faster at the same effort** (PROBLEMS.md
  > §603, the owner choosing two of the options: "Do option 1 and option
  > 2", "ideally we don't drop to low effort"). (1) **The framing is its own
  > call** (`EI_FRAME_APART=1`, `FRAME_FIELDS`: `why_now`, `structure`,
  > `cautions`, read by the writer alone): the understanding part asks only
  > what research reads, and on searchFAM `prepare` takes the brief without
  > the framing and awaits it (`episode_intelligence.finish`) once the
  > evidence is in, before the writer. Ahead of the tap the brief is waited
  > for whole. A framing that fails never degrades the brief. (2) **A slow
  > part is asked again** (`EI_HEDGE_SECONDS`, 6): on searchFAM only, the
  > same call at the same effort, the first answer taken and the other
  > cancelled; never the outline; never C3P0's half (the agent layer allows
  > one call). `/api/health` reports `hedges` per part.
  >
  > **Current:** the category placer and auditor (`CATEGORIES_MODEL`) and
  > the category screen (`CATEGORY_SCREEN_MODEL`, its own setting) default
  > to `config.SMALL_MODEL` (Haiku 5.5) and no longer follow `MODEL`, at the
  > owner's direction after the cost audit (PROBLEMS.md §900), and so do
  > the thumbnails (`THUMBNAILS_MODEL`, priced at Haiku's 0.10 / 0.50). The
  > composer alone still follows `MODEL`: the owner kept it on Sonnet.
  > `CATEGORIES_MODEL=claude-sonnet-5` restores §249's placer without a
  > deploy of code.

<!-- rule:writer-savings -->
- **Savings on the writer never change what is written, and never cost an
  episode.** *(PROBLEMS.md §179, at the owner's direction.)* Two are in: the
  writer's instructions (house rules plus style example, ~2,500 tokens) are
  sent as one cacheable block (`PROMPT_CACHE=1`, `writer_system()`), so the
  prefix is byte-identical from call to call and everything that varies stays
  in the user turn; and the two editions - Trending and DailyFAM, which write
  before anybody taps - send their writer calls through the Message Batches
  API at half price (`EDITION_BATCH=1`, `claude_batch.py`). An edition
  prepares each episode exactly as before (brief, evidence, the refusal of a
  current question with none), sends the writers as **one** batch, and reads
  each answer with the **same `_ScriptReader`** a stream feeds - so a batched
  episode is parsed, guarded and budgeted as a streamed one is. A batch that
  cannot be created, errors a request, or has not ended by
  `EDITION_BATCH_WAIT_SECONDS` is cancelled and the rest are written live from
  the brief and evidence already paid for (`stream_prepared`), never prepared
  twice. The brief stays a live call (its 8 s timeout decides the research),
  and nothing a listener is waiting on is ever batched.
  > **Current (PROBLEMS.md §1040, the owner: "Build with the limit"):** the
  > mixes' edition, Trending and Start here batch their briefs too
  > (`EDITION_BATCH_BRIEFS=1`, `claude_batch.Lane`): the same requests, one
  > cap of 15 minutes for the whole edition, cancelling included, then live.
  > The first call of each kind goes live to warm the prompt cache, without
  > which half price saves almost nothing. A search, a tap, a prefetch warm
  > and a push story ask theirs live.
  `metering` records the
  discount beside the tokens (`Usage.batch_discount`).
  > **Current:** the editions may also have a writer of their own
  > (PROBLEMS.md §269): `EDITION_WRITER_MODEL` / `EDITION_WRITER_EFFORT`
  > reach only an episode Trending or DailyFAM writes (`ScriptNotes.edition`,
  > `script_generator.writer_for`), unset by default. Deliberately not in
  > the cache key, so a tap hears what the edition wrote; metering records
  > the model each episode was written on, and one the account cannot use
  > falls back to `MODEL`. `python write.py "<q>" --compare A,B:effort`
  > writes one prepared episode with each writer, for the listening test.
  > **Current (PROBLEMS.md §270):** two more, neither changing a word. The
  > writer's cache is warmed at the tap (`WRITER_WARM=1`, `writer_warm.py`):
  > a searched episode whose writer has not run for five minutes sends a
  > `max_tokens: 0` request beside its brief, only on the search path, never
  > on a timer. And the evidence may be cut to the sentences the episode can
  > use (`EVIDENCE_DIGEST`, off by default, `evidence_digest.py`): Haiku with
  > thinking off answers with sentence numbers only, so the writer reads the
  > sources' own words, fewer of them; every failure, and any cut that loses
  > what the brief asked to establish, leaves the packet whole, and the score
  > and figure checks always read the whole packet.
  > **Current (PROBLEMS.md §654, the owner):** **every writer written ahead
  > is batched**, not only the two editions: the rails edition and push
  > stories already were (both go through `daily_edition.run_slot`); the
  > "Start here" write-ahead now goes through `trending_bank.write_batched`
  > (with `rewrite`, so last slot's episode under the same key never sets an
  > answer aside), and prefetch's script warms go out as one batch per cycle
  > (`PREFETCH_BATCH=1`), finished apart from the cycle, one batch out at a
  > time (a cycle meanwhile warms briefs only, so the budget is overrun by at
  > most one cycle's writers). Same reader, same live fallback from what was
  > prepared, a tap's episode never written over. The write-ahead's batch
  > is waited for `STARTUP_BATCH_WAIT_SECONDS` (a third of the hour's
  > grace) and runs beside the Trending edition, not before it; a prefetch
  > warm the batch did not answer is written live only when `warm` would
  > be (quiet, inside both budgets, prefetch on) (§655).
<!-- rule:account-gates-kept -->
- **An account gates what is kept, never what is heard.** *(PROBLEMS.md §70.)*
  > **Current (§656, the owner 11.18):** a *plan* now gates some of what
  > is heard once quotas are on - the second half of a myFAM mix and a
  > second search or Go Deeper in a week. An account still gates nothing
  > more than it did.
  > **Current:** while `WAITLIST=1` the whole app is closed to anybody whose
  > account is not `active` - guests included - at the owner's direction
  > (§183, rule `waitlist-gate` below). Everything in this rule holds again
  > the moment the waitlist is switched off at launch.
  > **Current:** "Continue as guest" is withdrawn from the sign-in screen
  > until FAM is public, at the owner's direction (§197). `skipAccount` and
  > every guest rule stay; bringing the door back is one line of markup.
  Saved mixes, chosen interests and language, and Save for Later need an
  account; search, myFAM, DailyFAM's episodes, Explore, Go Deeper and the whole
  audio path do not. **The interaction log is inside the gate now** *(§127,
  at the owner's direction, reversing what this line used to say)*: everything
  the algorithm learns belongs to an account, a guest session is a device and
  not a person, so `app._remembers` keeps every event, play and impression of
  a guest out of the log, a guest's interests live in page memory only, and
  resume positions are a server table keyed on the account rather than
  `localStorage`. The cost, accepted: a guest's feed is the startup set every
  time.
  `ACCOUNT_REQUIRED` in `app.py` holds the reasoning beside the code that
  enforces it. Nothing is lost by signing up late: a mix made before the gate
  is still under the same id and appears the moment credentials are attached.
  **The app now *opens* on sign-up, and that is a trade rather than a
  contradiction** *(§107, at the owner's direction).* myFAM was the screen
  marked `active` in the markup, so it was drawn from the moment the page
  parsed - and who the listener is is not known until `/api/auth/me` answers,
  so somebody without an account saw it flash and be replaced. There is no
  default screen now; the splash is held until the answer arrives, and
  `bootToFirstScreen` sends a signed-in listener to myFAM and everybody else
  to the front door.
  What keeps the constraint above true is **the door**: "Continue as guest" is
  on that screen, it is one tap, and everything behind it still works with
  nothing signed in. What changed is which side of it the app opens on - not
  what an account is required for, which is unchanged. If it starts costing
  listeners, it is one branch in `bootToFirstScreen` and this is the line to
  read first.
  **The door is named for what it does** *(§114).* It said "Skip for now",
  which is still right on the two setup steps behind it - a step you skip
  comes back - and wrong here: this is a way of using the app, not a
  postponement, and somebody who takes it is a guest for as long as they like.
  **And the Profile tab is the one screen a guest does not get** *(§114, at
  the owner's direction).* It used to draw the whole page - name, counts,
  shelves, vibes - with a note at the bottom offering an account. Everything
  on it was true, which is why it lasted, and it is still the wrong screen: a
  profile is the one page that is *about* having an account, so drawing a
  full one for a guest invites them to furnish a room the app is about to say
  is not theirs. It is a door now, and it makes no request for a profile it
  is not going to draw. Nothing else moved behind the gate - everything in
  the paragraph above still works with nothing signed in.
  **And every gate in the app opens the same sign-up screen.** DailyFAM,
  messages, Settings and the profile all used to open `createAccount()` /
  `signIn()`, two chained modals asking for an address and then a password -
  a form that **cannot offer a phone number, Google or Apple**, all of which
  the real screen has. So a listener who reached an account from a gate and
  one who reached it from the front door were shown two different products.
  `gateActions()` is the one pair of buttons, `openAuth` already knew how to
  return to the screen it was opened from, and the makeshift pair is
  **deleted rather than left unused** - the Piper reasoning for the third
  time: a second sign-up form left standing is one somebody wires a new gate
  to by accident.
<!-- rule:waitlist-gate -->
> **Current (PROBLEMS.md §950, the owner 12.16: the sign-up once let in "is way too much work and very time dependent"; offered options, the owner chose "cut the dead steps and add the one-tap email sign-in"), reversing §619's email-alone sign-in and §606's first screen:** **the let-in link is the way in.** For an account with no password and no Google or Apple (`_password_needed`), `/claim/<code>` signs the browser in as before and goes straight into the first run - **no "Set your password" first** (web `routeFirstScreen`, the log-in and the door's account step no longer route on `password_needed`; iOS `beginEntry` no longer opens `.password`). On an iPhone with the app the same link is a **universal link** (`applinks` `/claim/*`): the app posts its code to `POST /api/auth/link` (open past the gate) and is handed a session, held until launch has asked who this is (`heldSignInCode`). **The email alone signs nobody in any more:** `/api/auth/login` for such an account mails the link again (`_email_sign_in_link`, one message per `SIGN_IN_LINK_EVERY` seconds per account, `waitlist_notify.sign_in_body`) and answers 401 "We've emailed you a link..."; without mail it says to open the let-in email's link. Admins are mailed it too and are never signed in by the email. A password is Settings' **Set a password**, whenever they like. The link stays what §606 made it: never a way into an account that has a password, Google or Apple (`/api/auth/link` answers 409 and says how that account signs in). `password_needed` stays on `/api/auth/me` for installed builds (`old-clients`), which still open their first-password screen. Below, §619's "the email alone signs in" and §606's "its first step is setting a password" are superseded.
> **Current (PROBLEMS.md §924, beta-invite-onboarding-spec.md phase 3, the owner 12.16: "Start phase 3"):** one **reminder email** follows the let-in notice, a day after being let in, to an account with no sign of itself since (no iPhone app open, no listen, no sign-in, no visit), let in within the last seven days, sent the let-in email, not suspended or a demo: queued by `app._queue_reminders` beside the notice drain, sent by the same outbox (`notify_reminder`), **once per account, ever**, and asked again just before it goes. Email only - the let-in text stays the one text (§597). `/admin/waitlist` shows the **invite funnel** (`/api/admin/waitlist/funnel`): each let-in account's furthest step, unclaimed invite visits, the headline (let-in accounts reaching a first listen, median time) over accounts let in since `invites.FirstRun.since()`, and the baseline from earlier accounts' first play. The let-in email's iPhone sign-in step names the app's first screen since §922 (Continue with Apple, Log in with email).

> **Current (PROBLEMS.md §963, signup-streamlining-spec.md phase 6):** the funnel has two steps inside the app between the first open and the first listen: **profile saved** (the first `/api/me` of an account) and **topics saved** (the first `/api/preferences` carrying a non-empty `topics`), from any client, set once, counted over accounts let in since `FirstRun.steps_since()` (earlier ones show "unknown"). The admin marks when a release reached people (`POST /api/admin/waitlist/release`, kept in `first_run_meta` as `release:<label>`); the funnel cuts the stamped let-in accounts by the day each was let in, one window per release, each with the share reaching each step, the share reaching a first listen, and the medians from first open and from let-in to first listen.
> **Current (PROBLEMS.md §791, the owner 12.7: "Add a phone number to the waitlist signup. This should have an email and an optional phone number"), narrowing §749's "the email and nothing else":** joining is **the email and an optional phone number** on the web: `/waitlist`'s form (`#joinPhone`, one box - ten digits are a US number, any other country is typed with its `+`), the app's Sign up and the door's account step while `AUTH.waitlist` (their country picker and number box, no longer hidden for a join). `/api/waitlist/join` takes `phone`, stored on the account in the INSERT (`sign_up(phone=...)`), so the let-in text (§587) reaches it; a number that will not do, or one another account holds, **refuses the join with a sentence about the number and makes nothing** - a refused join is never mistaken for "that email is already on FAM". **Every join's phone box carries §596's consent line** (one text, STOP/HELP, the Privacy Policy), because that number is texted; the app's other sign-ups do not, as before. Still no password, Terms box or profile. iOS's join sends no phone yet (`old-clients`: the field is optional). Below, §749's "no password, phone or Terms box" and "only those who add one in the app" are superseded for the phone.
> **Current (PROBLEMS.md §765, the owner 12.4):** the website's top bar (logo, How it works, Our story, Join the waitlist, Sign in) is **fixed** and sits outside the hero's layer. The hero says "Too much information and not enough time." and its playable episodes (§732) are listed beside **a phone that plays the one tapped, in place** - play/pause, the bar, back and forward 15 seconds; the first is loaded and waits, nothing starts itself; from 1000px the words are left and the phone and episodes right. §732's sheet, its `/s/<id>` address while playing, and the phone's two-second turn are gone. **A house episode (`house_episodes.py`, "What Is FAM") is read by the key its own words were put under, never by title** (`app._website_house_share`): a title of short words could not be searched for at all, and a namesake written at another length could have been shared in its place; new words replace the old on the same link once they have audio.
> **Current (PROBLEMS.md §749, the owner 12.3: "For the waitlist, I want to completely remove the step of adding someones information in. They should only have to put their email in, not agree to the terms and conditions in, and not put any other information in. This should all come once they are off of the waitlist and are into the setup page of the app"):** **joining is the email and nothing else**, everywhere it happens: `/waitlist`'s form (no Terms box; it goes straight to `/waitlist/me`, the place in line - the `?setup=1` profile, Skip for now, the required-fields popup and the status page's Edit profile are deleted, not hidden), the app's door account step and its Sign up while `AUTH.waitlist` (both now send the email alone to `/api/waitlist/join` - no password, phone or Terms box), and iOS's join (no box; Apple and Google no longer wait for one and send `accept_terms: false`). **`/api/waitlist/join` no longer requires `accept_terms`** from any client; one still sent is recorded as before (`old-clients`). **The Terms come once let in**, by the mechanism §228 already built for accounts made without the box: `checkTerms` (web `#termsOverlay`, iOS `TermsCard`) asks on the first screen when `/api/consent` says not accepted - and `/api/consent` is closed by the gate, so nobody waiting is asked. The age line ("13 or older") goes with it; the activation step's date of birth (13 and over) still runs after let-in. **The profile comes once let in** too: the app's first run already asks who they are (`afterAccount`, identity) and the activation step (date of birth, place). The let-in text message reaches only accounts that gave a phone, which is now only those who add one in the app. Below, §606's "the email and the Terms box", §228's box on the join, §215's profile straight after joining, §219's optional location and topics there, and §192's "Edit your profile" on the status page are superseded.
> **Current (PROBLEMS.md §743, the owner 12.3: "when someone presses create an account in the app on the original signup page, it redirects them to the website. This should not happen, it should stay within the app"; asked where a waitlisted account then lands, the owner chose "an in-app waitlist screen"):** **nothing in the web app sends anybody to the website.** While `WAITLIST=1`, the door's Get Started goes straight to its account step (topics, free ears and alerts read endpoints the gate refuses a guest - the iPhone's join does the same), Sign Up and Log In's "Create an account" open the app's own form, and an invite (`/app?invite=`, or a code typed at I Have an Invite) rides along as the account's `referral_code`. The account is `waitlisted` as before, and the app shows its **own waitlist screen** (`#screen-waitlist`, the iPhone's `WaitlistStatusPage`): the place, the Ambassador code (a right one opens the app), the invite link to copy and share, Check again, and a gear with Log out and Delete account - all endpoints already open past the gate. `showScreen` draws nothing else for an account in line. **On the server a waitlisted account is now served `/app` and `/index.html`** (a kept release, `/v/`, goes to `/app`; a playlist link is its own page, §741); every other API call is still refused, so the gate is unchanged. The website keeps its own join and `/waitlist/me` for people who arrive there, and a `?referralCode=` link still lands on the website. Below, §735's "Get Started and an invite link still go to `/waitlist`", §231's "Sign Up goes to `/waitlist`" and "sends a `waitlisted` one to `/waitlist/me`", and §192's "the app's Sign Up goes to `/waitlist`" are superseded.
> **Current (PROBLEMS.md §741, the owner 12.2):** a shared *playlist* link (`/m/<id>`) is no longer closed to a waitlisted account: it is the playlist's own page (`playlist-link`), on which one episode whose audio is already kept may be played (`_shared_mix_request`). "A shared episode plays for anyone (only it)" below now has that one exception.
> **Current (PROBLEMS.md §735):** the app's front door is the two doors (`two-doors`). While `WAITLIST=1`, Get Started and an invite link still go to `/waitlist` (an invite as `?referralCode=`), exactly as Sign Up did; with the gate off the whole of flow 01 and 06 runs in the app and the account is made at its account step (email and password). An account made either way while the gate is on is `waitlisted`, as before.
> **Current (PROBLEMS.md §719, the owner 30/11: "Familiarize.net should go to the website, and familiarize.net/app should go to the web version of the app, there should be no redirecting here"):** `/` is the website **for everybody** - signed in, let in, waiting or admin - served in place, never a redirect. Only an old link carrying something for the app (`/?person=`, `/?mix=`, `/?listen=`...) still forwards to `/app`; the server's own links point at `/app` directly. The §701 note below that sends a signed-in account from `/` to `/app` is superseded.
> **Current (PROBLEMS.md §701, the owner 27/11: "make the website be on familiarize.net and make the web version on familiarize.net/app"):** the bare address `/` **is the website** (`static/waitlist.html`, served in place) for anybody not signed in, waitlist on or off, and **`/app` is the web app**. §231 stands at `/app`: a guest there gets the app's own sign-in and sign-up, a waitlisted account goes to `/waitlist/me`. Nothing older breaks (`app._front_door`): a signed-in account the app is open to is sent from `/` on to `/app`, and so is any `/` link carrying something for the app (`/?person=`, `/?mix=`, `/?billing=`, `/?listen=`; only `referralCode`, `utm_*` and the click ids platforms add - `fbclid`, `igsh`, `gclid`, the rest of `app._TRACKING_PARAMS`, §774 - are the website's). `/waitlist` still serves the website and `/index.html` the shell. A session is minted for `/app`, never for `/`. Below, "typing the address opens the app's front door" now describes `/app`.
> **Current (PROBLEMS.md §619, the owner 16/11, narrowing §606's "typing the email alone never sets the password"):** let in, **the email alone signs in** - no link, no inbox. `/api/auth/login` with the email of a `_password_needed` account (let in, no password, no Google or Apple) signs it in whatever was typed as the password (`accounts.signed_in_by_email`) and answers `password_needed`; the app's first screen is then **You're in. Set your password**, which asks it **twice** (Password, Confirm password; "Those passwords don't match." before any request), **each box with its own show/hide eye** - web `#passwordFirstConfirm`, iOS `FirstPasswordFields`. Log in sends an empty password and says "Just off the waitlist? Leave the password empty - you'll set one next." (`#authLetInNote`). The owner chose this over a code or the link, knowing the trade: until the password is set, anyone who knows a let-in address can sign in as it. **Never an admin account** (`FAM_ADMIN_ACCOUNTS`): it keeps the link or Forgot password?. Once set, the email alone is "do not match" again; still waiting, a Google/Apple account and a phone sign-in are told how they get in. The let-in email and text say to sign in with the email; the link still claims the month (and still signs in, as before). Below, §606's link as the other device's way in, and "typing the email alone never sets the password", are superseded.
> **Current (PROBLEMS.md §606, the owner 13/11, reversing §571's password):** joining is **the email and the Terms box, nothing else** - on `/waitlist`, the app's Sign Up and iOS's join (which sends `password` empty); the owner: "a user should only have to put their email in ... you should not need to create a password for the waitlist". The status page's "Set a password" card is gone. **Let in, the account is recognised and its first step is setting a password:** `/api/auth/me` (and `/api/account`) `password_needed` is true for an account the app is open to (`active`, or any once `WAITLIST=0` - launch day) with no password and no Google or Apple (`app._password_needed`), and the app's first screen is **You're in. Set your password** (`#screen-password-first`, iOS `PasswordFirstView`; before the first run, no X, no skip). Another device gets in by the let-in link: `/claim/<code>` signs a `_password_needed` account in (a fresh session, 303 to `/`) - it reached their own address or number, as a reset code would - and once a password is set the link only claims the month again, never a standing way in. The let-in email and text say the link sets the password (`notice_view` `can_sign_in`: a password, or Google/Apple, which keep "sign in the way you joined"; the text still one segment). The date-of-birth activation card waits behind it. Typing the email at a sign-in is recognised, not "do not match" (`accounts.NoPasswordYet`, `_no_password_words`): waiting, "You're on the waitlist, so there's no password yet..."; let in, "Open the link we sent you when you were let in..." (plus Forgot password? when mail exists); a Google/Apple account is named. A join that still sends a password (§571's web page, iOS builds 6-7) is set in the INSERT as before (`old-clients`). Below, §571's "email, a password and the Terms box" and its status-page card describe a join no current client makes.
> **Current (PROBLEMS.md §571, the owner 11.12, reversing §296's email alone):** joining asks for the **email, a password and the Terms box, in one step** - on `/waitlist`, the app's Sign Up (which goes there) and iOS's join form. The password is the app's own rule (`accounts.check_password`, `MIN_PASSWORD` 8, "Use at least 8 characters for your password." on the page) and is stored in the INSERT that makes the account, so a refused password makes nothing. `/api/waitlist/join` still takes a join with **no** password (`old-clients`: an installed app from §296's weeks), made passwordless exactly as before. An account with none - those joins, Google, Apple - is offered the first one where it looks: the status page's card **Set a password so you can sign back in** (`details.has_password`), and Settings' row reads **Set a password** (not Change password) from `/api/auth/me` `has_password`, opening `/api/auth/password/set` directly. "Already registered" still opens the sign-in, now with the typed password carried. `/admin` shows whether "Forgot password?" exists (`mail.status()`: on, or off and why), since without mail the card is the only way back. Below, §296's "email alone" and "another device gets in by Forgot password?" describe a join no current client makes.
> **Current (PROBLEMS.md §302, the owner 10.22):** the status page (`/waitlist/me`) plays the same three sign-up samples, above the place card - the landing's section, moved there by `showStatus` - so somebody in line hears FAM, not only reads about it (App Review 2.1/2.2: a waiting person still gets the app's core). The gate already let a waitlisted account's sample replay through; nothing on the server changed.
> **Current (PROBLEMS.md §296, the owner 10.21):** joining at `/waitlist` is the **email alone** - no password; the account is made with none (`sign_up(..., passwordless=True)`, as Google/Apple ones are), and another device gets in by "Forgot password?", which sets the first. A join that still sends a password is the old join. The email is never a credential: an address with an account is refused and the page opens its sign-in; §233's admin preview is given only to a browser already signed in as that admin.
> **Current (PROBLEMS.md §282, the owner 10.15):** the status page searches the list for friends (`/api/waitlist/people`): by name or handle, or an email or phone number typed **whole** (a number without its code is tried as +1), returning only name, handle, face and whether they are friends - never what matched; **Add** is a follow (`/api/waitlist/add`), and both ways is Your FAM. This is the one door by which a waitlisted account is found by somebody outside its graph, at the owner's direction; the app's own discovery is unchanged. Only a waitlisted account or an admin may search or add (`_require_waitlist_searcher`); exact lookups are capped at `WAITLIST_EXACT_PER_DAY` terms a day. Nobody found is the **Invite** card. The unlock row ("1 more person until your next unlock") is gone - nothing is locked; `/api/waitlist/me` keeps `unlock` for installed clients. The sign-in has §244's **Forgot password?**, drawn only when mail is configured, as the app's is.
> **Current (PROBLEMS.md §233):** an admin who already has an account can type it into `/waitlist`'s join form: the right password signs them in and opens the admin preview (`_admin_previewing_join`), never the line; anyone else's existing email is still refused.
> **Current (PROBLEMS.md §231):** §219's redirect is reversed at the owner's direction, restoring §217: typing the address opens the app's front door for a guest, gate on or off; **Sign Up** goes to `/waitlist`; the app's **Sign In** lets an `active` account in and sends a `waitlisted` one to `/waitlist/me`. Only a waitlisted account and a `?referralCode=` link are redirected. The landing page keeps its "Already off the waitlist? Sign in here".
> **Current (PROBLEMS.md §219):** §217 is reversed at the owner's direction (10.7 packet): while `WAITLIST=1` runs, a guest typing the address is sent to `/waitlist` again (server and shell), and the landing page's foot carries **Already off the waitlist? Sign in here**, which opens its sign-in - a member is sent on to the app from there. The waitlist profile marks Location and interests **(Optional)** and has **View all topics**: the app's catalogue, searchable, anything typed added as it is, saved as `topics`.
> **Current (PROBLEMS.md §217):** a guest is never redirected off the front door - typing the address opens the app on its sign-in and sign-up, with every API call still refused; only a waitlisted account (to `/waitlist/me`) and a `?referralCode=` link (to `/waitlist`) are moved.
> **Current (PROBLEMS.md §216):** an admin account (`FAM_ADMIN_ACCOUNTS`) is never on the waitlist: joining or signing in leaves it `active` (`app._admit_admin`), the gate lets it through, and it is sent to `/waitlist/me` to see a member's page from `/api/waitlist/me`'s `preview`, labelled "Admin preview".
> **Current (PROBLEMS.md §215):** joining goes straight to the profile (`/waitlist/me?setup=1`, the app's sign-up fields plus date of birth and phone, **Skip for now** at the top right), never behind an "Edit your profile" card, which is gone; the status page's top right is a settings gear (it reopens the profile), and a Go Deeper-yellow **Learn more about FAM →** at its top shows the landing's "What is FAM" section again.
> **Current (PROBLEMS.md §214):** `/api/welcome`'s samples (the landing page and the sign-up screen) are only episodes with their **own** picture - none borrowed, none drawn - looked for `WELCOME_SCAN` times down the ranking. A signed-in account whose device never finished the first run - one let in off the waitlist - is sent through `afterAccount` (who you are and where, then interests), never the front door; the identity step is skipped only when name, handle and a place are all set (`identitySetUp`).
> **Current (PROBLEMS.md §192):** joining at `/waitlist` always starts the account waitlisted, gate on or off (the gate only decides whether the app is closed); the app's Sign Up goes to `/waitlist` (a preview, with no server, keeps its form); the form asks for the password twice; the status page shows the exact place, the invite link, and "Edit your profile" (name, handle, photo, date of birth, location, phone, interests; `birth_date` is on the account).
> **Current (PROBLEMS.md §190):** the landing page rotates the app's three sign-up samples, so `/api/welcome` and `/api/thumb/` are open past the gate and `/api/audio` is let through for exactly those samples as replays (`_welcome_sample_request`: `cached_only`, the browse length, nothing attached, no voice, a question that is one of today's samples).
- **Before launch the app is closed to everyone but `active` accounts, and the
  server enforces it.** *(PROBLEMS.md §183, WAITLIST.md, at the owner's
  direction.)* `WAITLIST=1` (set in the dashboard, never in `render.yaml`, so
  a merge cannot close the app by accident) sends guests and waitlisted
  accounts to `/waitlist` and answers their API calls 403 with
  `X-FAM-Waitlist`, from the session middleware (`_waitlist_refusal`) - a
  gate only in the interface is open to curl. **Anyone can listen to a shared
  episode, waitlist or not** (the owner, 01/10): `/s/<id>` stays open, and its
  audio passes only for exactly what was shared (`ShareStore.is_shared`), so
  a share is never a way into the rest of the app. Every account created while it
  is on starts `waitlisted`, written in the `INSERT`; existing accounts were
  backfilled `active` by the column default. **One database, one account:**
  a waitlist signup is the app's own sign-up, and granting access changes
  `status` and nothing else. Viral Loops is a supporting service and never
  the source of truth: place in line is counted in FAM (`waitlist.ordered`),
  every vendor call goes through the outbox, and **a vendor outage never loses
  a signup**. Waitlisted accounts are out of discovery (search, handle and id
  lookup, follow) except to people already in their graph, and cannot message
  or be messaged - **while the waitlist runs**: `WAITLIST=0` lifts both for
  everybody, so launch is one switch. One invite code credits at most
  `WAITLIST_REFERRALS_PER_HOUR` invites an hour, and a waitlisted account can
  always delete itself. Profile setup writes only `/api/me` and `/api/preferences`,
  which cannot reach `status`, `referred_by`, place or admin. Launch is
  `WAITLIST=0`.
<!-- rule:free-month -->
  > **Current (PROBLEMS.md §656, the owner 11.18: "every user's free trial
  > should start when the app is released, not just the beta version"):**
  > **every account** has the month - earned or not - from the admin-set
  > launch day (`free_month_starts`), or from the day the account was made
  > if that is later (`accounts._with_free_month`, `free_month_window`).
  > Nothing starts before the launch day is set, so the beta never spends
  > it. Five friends no longer change what anyone gets; the counter and
  > the stamp stay.
- **Five friends earn a free month** (PROBLEMS.md §577, the owner 13/11):
  friends count as invites do (`referred_by`); the fifth stamps
  `free_month_earned_at` once, never cleared; the month is "plus" from the
  admin-set launch day (`free_month_starts`) for 30 days, the same month for
  everyone; it only raises a plan. The page's "five" is pinned to
  `FREE_MONTH_INVITES` by a test.
<!-- rule:waitlist-notice -->
> **Current (PROBLEMS.md §950, the owner 12.16):** **the let-in notice is one tap, and the free month is nothing to claim.** For an account that joined with the email alone, the email's last step is **Open FAM**, the `/claim/<code>` link, which opens the app (or the web app) already signed in - "no password needed"; no Log In, no empty password, no picture of the door. An account with a password, Google or Apple keeps §744's "Open FAM and log in" to the web app. **The free month is said, never claimed:** every account has it from launch day (§656), so the email's month card has no button ("It's already on your account - nothing to claim"), the text says "Free month of Plus from ...", and **neither app draws a claim card** - web `#freeMonthCard` and iOS `FreeMonthCard` are gone. The web's slot is now `TimesCard`: a let-in member's run no longer asks free ears or alerts (it is "Who are you?" - now with the date of birth while the activation step is owed, so "A few things before you start" is not a second screen - and topics), and once they have finished an episode dailyFAM's first card offers "When do you have a free ear?", which opens those two steps (`Onboarding.editTimes`). **Merged with the beta invite spec for build 29 (§949):** on the iPhone the free ears are asked by §922's `FreeEarsSheet` after the first listen, for every run, so the iPhone has no times card; the web keeps `TimesCard`. An account with a password, Google or Apple is told the iPhone app's first screen (§922's Continue with Apple / Log in with email); an email-only account's iPhone step, in the let-in email and §924's reminder alike, is the link. The text is one segment for either kind of account. `/claim/<code>` still stamps `free_month_earned_at` and `POST /api/free-month/claim` stays for installed builds (`old-clients`). Below, §593's card and "Claim my free month" are superseded.
> **Current (PROBLEMS.md §744, the owner 12.3: the let-in email "is also very confusing and should be more enthusiastic and have more clear directions on how to download TestFlight and the app"; the tester, quoted: "from the time they get that email ... to them clicking on something in the email and then getting TestFlight and the app downloaded", "maybe we even include images with a step-by-step"):** the email is sent as **text and a drawn HTML version together** (`mail.send(..., html=)`, `multipart/alternative`; every other FAM email stays text). It opens "You're in!", then three numbered steps - **Get TestFlight**, **Join the FAM beta** (on the same iPhone; Accept, then Install), **Open FAM and log in** - each with a small picture of what to tap and one button (the App Store, `TESTFLIGHT_URL`, none), then the free month as its own card with **Claim my free month**, then the web app for anyone not on an iPhone. The pictures are drawn in tables and inline styles, **never images**, so nothing is held back or fetched. Step three says **tap Log In at the top right - not Get Started**, which made a tester a second account; an account with no password yet is told to leave it empty (§619). Without `TESTFLIGHT_URL` the email still names no iPhone app (§720): one step, Open FAM, to the web app. **Production had no `TESTFLIGHT_URL` on 12.3**, which is why the email the owner forwarded had no steps at all; it is set in the Render dashboard, not here.
> **Current (PROBLEMS.md §720, the owner 11.29: "change the 'you're off the waitlist' email to include the instructions and link to beta test flight"):** with `TESTFLIGHT_URL` set, the let-in email carries the iPhone beta's steps - install TestFlight (its App Store link), open the public link on the same iPhone and tap Accept then Install, open FAM and sign in - before the free month (`waitlist_notify.beta_steps`). Unset, it says nothing about an iPhone app. The text message is unchanged.
- **Letting somebody off the waitlist tells them** (PROBLEMS.md §587, the
  owner 13/11): `Waitlist.grant` queues `notify_email` (if the account has an
  address) and `notify_sms` (if it has a phone) in the waitlist outbox, beside
  Viral Loops' `flag`; `waitlist_notify.drain` sends them through `mail.py`
  (SMTP) and `sms.py` (Twilio, `TWILIO_ACCOUNT_SID`/`TWILIO_FROM`, the token a
  credential), each with `/claim/<code>`. A failed or unconfigured send is
  retried on the outbox's delays, never dropped; `/api/health` carries `sms`
  beside `mail`; staging sends neither. Each drain reads only its own actions
  (`due(actions=...)`). An admin let in at sign-up is not told. Only grants
  from §587 on are told - nobody already let in, at the owner's direction.
  **The claimed month is the launch month:** the link stamps the same
  `free_month_earned_at` five friends earn, so it runs from the admin-set day
  the real app is published (`free_month_starts`) and never applies to the
  beta (the owner: "it should not apply to the beta version"). The link is
  open past the gate, idempotent, and its code names one account.
  > **Current (PROBLEMS.md §593, the owner 13/11):** both apps show it too: a
  > let-in account's `/api/auth/me` carries `free_month` {claimed, starts,
  > ends} (absent for everyone else, and for accounts let in before §587),
  > and DailyFAM's first card claims it in place (`POST /api/free-month/claim`,
  > the link's same stamp) - web `#freeMonthCard`, iOS `FreeMonthCard`, the
  > same words; claimed, it says when the month runs and closes once per device.
  > **Current (PROBLEMS.md §597, the owner 13/11):** **one text per account,
  > ever** - only the let-in notice. `accounts.texted_at` is taken (an atomic
  > UPDATE, `take_text`) before the send, so a retry, a second process or a
  > second grant finds it gone; it is given back only when the send certainly
  > failed (`sms.NOT_SENT`: unconfigured, a 4xx, never connected). A timeout
  > or a 5xx (`sms.UNKNOWN`) may have been delivered and is never retried.
<!-- rule:ambassadors -->
- **A FAM Ambassador is made by a code an admin made** (PROBLEMS.md §648,
  the owner's 11.17 notes). `/admin/ambassadors` "Add new ambassador" mints
  `FAM-XXXX-XXXX` (`accounts.new_ambassador`; 31 unmistakable characters,
  never chosen by the client); the admin hands it over; the listener enters
  it in Settings ("FAM Ambassador code") or on the first-run profile step
  after being let in (`POST /api/ambassador`, an account's only, ten wrong
  codes an hour). One code holds one account and one account one code.
  Entered, `accounts.ambassador_at` is stamped, read with the session: the
  plan is **unlimited, free** (`_with_ambassador` only raises it), and
  `/api/auth/me` and `/api/person` say `ambassador`, which draws the "FAM
  Ambassador" tag under the name on both profiles. **Revoke** takes the tag
  and the plan back at the next request; a deleted account leaves its code
  on the admin's list **spent** - used once, never free for somebody else
  (§650). One live code per account is a unique index
  (`ambassadors_one_each`), not only a check.
  > **Current (PROBLEMS.md §649, the owner 11.18: "Yes, let them off of the
  > waitlist"):** **a code is a waitlist pass.** Entered by a waitlisted
  > account it lets them in at once (`app._admit_ambassador`: `grant` with
  > no let-in notice - they let themselves in - and Viral Loops told only if
  > it knew them). `/api/ambassador` is open past the gate; `/waitlist`'s
  > join form takes an optional code (`ambassador_code`; a wrong one joins
  > them anyway and says so, `ambassador_error`), and the status page
  > (`/waitlist/me`) and iOS's `WaitlistStatusPage` have "Have a FAM
  > Ambassador code?". This narrows [waitlist-gate]'s "a `/waitlist` join
  > is always waitlisted": not with a right code.
<!-- rule:tiers-off -->
- **The tier system is built, and switched off.** *(PROBLEMS.md §81.)*
  > **Current (§656):** there is a checkout now (rule `web-billing`), so an
  > enforced free tier has a door. Production stays `ENFORCE_QUOTAS=0`
  > until the owner turns it on at launch; every §656 gate (an ask a week,
  > no own mixes, half a mix) is off with it.
  > **Current (§519, the 11.9 packet):** switched **off again in production**
  > at the owner's direction - "until I change it, I want everyone to have
  > unlimited access." `render.yaml` sets `ENFORCE_QUOTAS=0` on `fam`
  > (explicitly, so turning it back on is one value); nobody sees the limit
  > screen. Everything §207 built - admin `unlimited`, `/api/admin/plan`, the
  > plans sheet worded from `/api/plans` `enforced` - stays.
  > **Current:** switched **on in production** at the owner's direction
  > (§207): `render.yaml` sets `ENFORCE_QUOTAS=1` on `fam`, so the worst
  > listener is bounded (5 episodes a day on free, ~$0.50) rather than ~$2 a
  > minute. The code default stays `0` (local runs, tests, staging). Still no
  > checkout: admin accounts (`FAM_ADMIN_ACCOUNTS`) are `unlimited` by
  > derivation in `app._tier`, `POST /api/admin/plan` moves any other account
  > between plans, and the plans sheet says the allowance comes back daily
  > rather than "everything is free" (`/api/plans` `enforced`, `checkout`).
  `ENFORCE_QUOTAS=0` is the default: every tier, limit, counter, reservation,
  refund and refusal exists and is tested, and none of them refuses anybody.
  The reason is not that limits are wrong, it is that **nothing sells a
  listener a way past one** - there is no checkout, so an enforced free tier
  is a wall with no door. One setting turns the whole of it on the day that
  changes, and `/api/health` reports which state a deploy is in, because an
  unenforced tier system looks exactly like an enforced one until somebody
  reaches a limit. The exposure this accepts, so it is a known trade: spend
  per listener is **visible** (`metering.py` records every episode) and not
  **capped**. Generation is still paced per listener.
  Note the counters do not run while it is off, so `/api/entitlements` reads
  0 used - the numbers for setting real limits come from `usage_report.py`,
  which is where CLAUDE.md always said they should come from.
<!-- rule:web-billing -->
  > **Current (PROBLEMS.md §658, the owner 11.18: "make students verify
  > with a .edu email"):** Student is sold only to an account with a
  > verified `.edu` address (`billing.is_edu`: the domain's last label is
  > `edu`, so `.edu.au` is not). `POST /api/billing/student` emails a
  > six-digit code (15 minutes, five tries, five codes an hour; 503 when
  > mail is down); `/confirm` verifies it for a year; one address verifies
  > one account at a time. Stripe checkout refuses Student without it (403,
  > `X-FAM-Student: verify`); the iPhone app asks before Apple's sheet, and
  > a Student purchase Apple reports without it is kept (Apple charged) and
  > logged. `/api/plans` carries `student`.
  > **Current (PROBLEMS.md §657, the owner 11.18: "add apple in-app
  > purchase for the iphone app too"):** the iPhone app sells the same
  > three plans through **StoreKit 2** (`ios/FAM/FAM/Store.swift`), so an
  > iPhone listener never leaves the app to pay; the web keeps Stripe.
  > `apple_iap.py` trusts a transaction only when its JWS chains to the
  > pinned Apple Root CA - G3 (`DEFAULT_ROOT_SHA256`, by fingerprint; the
  > leaf and intermediate must carry Apple's marker OIDs) and its
  > `appAccountToken` is the one the server issued this account
  > (`account_token`, a UUID5 of the id; `GET /api/billing/apple`). The app
  > sends every transaction to `POST /api/billing/apple` and finishes it
  > only once the server has it; App Store Server Notifications v2
  > (`/api/billing/apple/notifications`, open past the waitlist) carry
  > renewals, refunds (`revocationDate` -> cancelled) and grace periods
  > (`past_due` to the grace end). Both stores write one row
  > (`subscriptions.source` "stripe" | "apple"); an Apple subscription is
  > managed with Apple (`AppStore.showManageSubscriptions`), the sheet has
  > Restore purchases and the auto-renew terms (App Review 3.1.1, 3.1.2).
  > The iPhone app shows no Stripe link.
- **FAM is paid for on the web, never through the App Store** (PROBLEMS.md
  §656, the owner 11.18: "Ideally we have all payments be redirected to a
  website to avoid the 30% fee", answering "Stripe only"). `billing.py`:
  Stripe Checkout (`POST /api/billing/checkout`), Stripe's portal for
  changes and cancelling (`/api/billing/portal`), and the signed webhook
  (`/api/billing/webhook`, open past the waitlist, `verify_signature` with
  a five-minute tolerance, each event id applied once) - **the only thing
  that sets a paid plan**; the browser coming back proves nothing.
  - **Plans:** Student, Single and the FAM plan are all tier `plus`, which
    is unlimited (the owner: "All unlimited"); they differ in price and
    who may buy. **Prices live in Stripe** (`STRIPE_PRICE_*` are Price ids),
    read by `billing.prices()` and cached an hour; never written here.
  - **The FAM plan is four people** (the owner: "Up to 4, by invite"): the
    payer makes a one-use code (`/api/billing/fam/invite`), others join
    with it; a seat lasts as long as the payer's plan. Members are named to
    the payer by reference, never by id.
  - **Free after the month:** one `ask` (search or Go Deeper,
    `entitlements.resource_for`) a week; DailyFAM's tiles (code: myFAM) and
    every other episode uncapped; no mix of one's own (create, edit, copy:
    `_require_feature`, 403 + `X-FAM-Upgrade`); **half of any mix a day**
    (`billing.mix_allowance`: half its episodes rounded down, at least one,
    distinct episodes, the client sends `mix`). The owner: "Half the mix's
    episodes".
  - `past_due` keeps the plan while Stripe retries; a lapsed period or a
    deleted subscription ends it. Deleting an account does not cancel a
    card - the portal does.
  - **Staging can never sell**: `STRIPE_SECRET_KEY` and the webhook secret
    are `spend_guard.PAID_CREDENTIALS`. Without a key `/api/plans` says
    `checkout: false` and nothing is for sale.
  - **iOS (APP_STORE.md 3.1.1):** linking out is allowed on the US
    storefront only, and the commission Apple may charge on linked sales
    was still before the court in 11.2026; the native app must not show
    plans or link out anywhere else. Apple in-app purchase, if ever added,
    is another way into the same `BillingStore.record`, not a rewrite.
  - **The client's words never make a play free** (§659, the branch
    review): `app._spend_surface` counts a play as a browse episode only
    when the server can see it is one - an episode of the named mix (or of
    one of the listener's own mixes, for a client that sends no `mix`), a
    bank topic's own question, or, off the search bar, an episode already
    written (no model call). Anything else is an ask. `/api/script` is an
    ask too. What a crafted client can still do is replay already-written
    mix episodes past half way without naming the mix - no model call.
  - **One row, two stores, kept honest** (§659): an event is marked seen
    only after it is applied; each write is dated (`event_at`: Stripe's
    `created`, Apple's `signedDate`) and an older one is skipped; an ended
    subscription from one store never overwrites the other store's live
    one; Apple's grace period comes from the renewal info whatever the
    notification, and a restore cannot end it. `/api/plans` reads Stripe's
    prices off the event loop, and a failed read is remembered five minutes.
  - Only *adding* to a mix is paid (`_adds_topics`): renaming, sharing,
    reordering and removing stay free.
<!-- rule:refusal-wording -->
- **A refusal names what the listener was doing, not what the ledger calls
  it.** A resource is an accounting word: somebody told they are out of
  "episodes" goes looking for the episodes they apparently spent, where "your
  daily limit for searches" is about the thing they pressed.
  `entitlements.service_label` maps the surface the request already carries
  to that word, the verdict carries it, and the whole sentence is composed
  server-side so the web app and the iOS client cannot word it differently.
  The verdict travels in the response **body** as well as `X-FAM-Quota`,
  because a header is the one part of a response a client routinely cannot
  reach. The refusal raises a screen that says the limit, how much of it is
  gone, when it comes back **in the reader's own clock**, and opens the plans
  - a limit with no way past it is a dead end on a phone.
<!-- rule:tier-spend -->
- **A tier is what you may spend, never what you may reach.** *(ACCOUNTS.md.)*
  > **Current (§656, the owner 11.18, reversing this in two places on
  > purpose):** free listeners may not **make** myFAM mixes
  > (`FEATURES["mixes"]` at `plus`; `tests/test_entitlements.py`
  > `TAKEN_FROM_FREE` names it), and hear only **half of any mix** a day.
  > The free tier's ceiling is now an `ask` (a search or a Go Deeper), one a
  > week; its other episodes are uncapped.
  Three tiers - `free`, `plus`, `unlimited` - and the free one is a **daily
  ceiling on episodes**, not a smaller product: `entitlements.FEATURES` gates
  capabilities and today every tier has every one of them. The mechanism ships
  on and the policy ships empty, because taking away something every listener
  has always had is the "quietly worse than intended" failure again, with the
  twist that here they notice and are right. Moving a feature behind a tier is
  one line plus the test that fails when you do, which exists to make it a
  decision somebody wrote down.
  Two things counted separately, because they cost differently: an **episode**
  may write a script, an **Explore replay** provably cannot. A cache hit is
  still an episode - the listener heard one and the GPU made it. And the free
  quota is **a budget shaped like a limit, not a security control**: an
  anonymous session can be thrown away and a fresh allowance started, which is
  the price of not putting a login in front of the first word.
<!-- rule:save-pointer -->
- **Save for later is a pointer, and pressing save is the whole of it.**
  *(SHARING.md.)* Question, length, title - one row - and playing one needs
  the network like any other episode. It is a **toggle**: the icon turns
  green, pressing it again takes the episode off the shelf. Same shape as
  VIBE! and drawn the same way, by a `data-save` sweep rather than a list of
  ids, which is the mistake that once left the main player with no vibe
  button at all.
  **Download is gone** as a control *(§161 brought offline listening back
  automatically, with no button - see the audio constraint above)*, and gone rather than switched off: the endpoints, the
  store methods, the tier field, the offline IndexedDB layer, the second view
  of the shelf and the Downloads tile. What it cost was the thing the shelf is
  for - pressing save raised a question instead of saving. Its three columns
  stay in the schema, written by nothing, because dropping a column is a
  migration with no benefit.
  The folder chips came off the shelf in an earlier change (PROBLEMS.md §96)
  and have not come back: nobody had ever made a folder, so every listener was
  shown a fixture named "Commute" as though it were theirs, and **a control
  with nothing behind it is worse than no control**. `saved.py`'s filing is
  untouched, so putting folders back costs nothing anybody filed.
  **They came back in §162, at the owner's direction, as the listener's
  own**: folders are made, named, renamed and deleted by the listener on
  both Save for Later and My Vibes (`folders.kind`), each episode's folder is
  chosen from its row, and none is ever made for them.
<!-- rule:share-link -->
- **A shared link lands on one episode, and play is the only thing that
  works.** *(§106, `static/listen.html`, SHARING.md.)* `/s/<id>` used to
  redirect into the web app, so somebody sent one episode arrived at a search
  box, myFAM, Explore and a sign-up with their episode reduced to a query
  string. It now serves a page whose every other control - the wordmark, "Ask
  your own question", "Browse episodes", Get FAM - is a `data-door` to the App
  Store, routed by one delegated listener so a control added later is a door
  by default.
  Three things hold it up. **It traces back with no new concept**: an episode
  is identified by its cache key, `key_for` builds that key from the question
  and the length, and a share row holds exactly those - so the page asking
  `/api/audio` for them gets the sharer's own script out of the shared cache,
  and a test asserts the two keys are equal so a new `key_for` field fails
  loudly rather than silently costing a model call per open. **The head is
  rendered server-side**, because Facebook and LinkedIn read the page for
  their preview and run no JavaScript - until this existed every FAM link
  posted anywhere previewed identically - and `og:image` is claimed only when
  the card URL is absolute. And **the open count is reported by the page**,
  never by the serve, because those same crawlers fetch the link and opens are
  the only number sharing produces; the alternative is a user-agent list,
  which is the shape §76 settled against.
  `APP_STORE_URL` unset draws **no** non-listening control at all - not one
  that 404s, not one rerouted into the app - and `/api/health` says which
  state a deploy is in.
  > **Current:** one door is drawn either way *(§175, at the owner's
  > direction)*: "Want to hear more? Join FAM for free" goes to the App Store
  > when `APP_STORE_URL` is set and otherwise to this server's own front door
  > (`sharing.JOIN_PATH`), which opens on sign-up for a newcomer - a real page
  > on the host that served the link, so still never a control with nothing
  > behind it. Every other door still needs the App Store link.
  > **Current:** the note reads "Want to hear more? Be a part of the
  > conversation with FAM" and always links to the waitlist page
  > (`sharing.JOIN_PATH` = `/waitlist`), App Store or not *(§319, at the
  > owner's direction)*.
  > **Current (PROBLEMS.md §747, the owner's 12.2 packet):** the door reads
  > "Create your own episodes on FAM →" under "Want to hear more?" (the
  > link page, the website's episode sheet, the iPhone's shared listen); a
  > shared playlist opened by somebody who is not its owner ends in "Want
  > to hear more? Create your own playlist on FAM →" - a guest's goes to
  > the waitlist, a listener's opens New playlist. The payload carries no `user_id`: this is the one
  response in the app handed to people who are not listeners.
  **The link names a host now, and nobody has to set one** *(§114).* It read
  `PUBLIC_BASE_URL` and nothing anywhere prompts for it, so no deployment had
  it, so every share link was `/s/abc123` - a correct relative URL and a
  useless thing to send somebody. `app._public_base` reads the request
  instead, which is `/api/health`'s own rule: a request arrived, so this
  server has an address somebody outside it reached, and that address is in
  the request. `X-Forwarded-Proto` first, because behind Render's router the
  connection is plain HTTP and a link built from `request.url` would be
  `http://` on an HTTPS site. `PUBLIC_BASE_URL` still wins when set - it is
  the only way to name a host this server is *not* reached at - and a
  **loopback host is refused outright**: a link to `localhost` looks like a
  URL, so it gets posted, and it resolves on the recipient's machine to
  whatever they are running. `/api/health` reports `link_host` as `env`,
  `request` or `none`.
  **A story card is a file handed to the share sheet, never a tab.** *(§114.)*
  Instagram and Snapchat took `window.open(card)`, which is a blocked popup
  on every mobile browser, and when it did open it was an **SVG document in a
  tab** - neither platform accepts SVG, there is no "add to story" on a tab,
  and the wording was left behind in the page they came from. The card is
  fetched, rasterised to PNG in the page and passed to `navigator.share` as a
  file. In the page rather than on the server, because `sharing.story_card`
  is SVG precisely so it needs no image library and a browser already has
  one; through a `data:` URL rather than a blob URL, because Safari treats an
  SVG from a blob URL as cross-origin and taints the canvas, which is the one
  browser this feature is mostly used from.
  > **Current:** on iOS a story card goes **straight into Instagram's or
  > Snapchat's story editor** when the server has the platform's public id
  > (`INSTAGRAM_APP_ID`, `SNAPCHAT_CLIENT_ID`; `sharing.story_handoffs`,
  > §558): the PNG on the pasteboard under the platform's keys, then its
  > scheme. Still a hand-off with the person pressing share, still no token;
  > unset, or the app not on the phone, it is the share sheet as above.
  > A pasted link's preview is no longer the story card (§559): `og:image`
  > is a square JPEG of the episode's picture with a play button
  > (`link_preview`), because the SVG card was skipped by Messages.
<!-- rule:playlist-link -->
- **A playlist link is live for an account and one kept episode for anyone
  else** (PROBLEMS.md §741, the owner 12.2, answering four questions on a
  drawn brainstorm: "someone with no account cannot play a full playlist.
  They can play one episode that has already been cached, then it should
  direct them to 'hear more on FAM'"; "Keep it live, only if the person
  listening has a FAM account"; "make it public first"; "Use a badge in
  messages only"). `/m/<id>` sends somebody the app is open to
  (`app._app_open_to`: an account let in, any account once the waitlist is
  off, an admin) to `/app?mix=<id>`, which opens today's edition. Everyone
  else - a guest, a waitlisted account, every link previewer - gets
  `static/playlist.html`: the head rendered server-side
  (`sharing.playlist_head`, `og:type` `music.playlist`) with the playlist's
  own picture (`/api/mixes/<id>/preview.jpg`, or `wide.jpg` for Facebook's
  crawler: the owner's cover, else up to four of that day's episodes' **own**
  pictures as a grid, `link_preview.mosaic`, else the title cover; never a
  borrowed one, [link-picture]), and the body is **the edition the link was
  shared on** (`?d=`, stamped by `/api/mixes/<id>/share`; a day in the future
  or older than `CACHE_LIFE_SECONDS` reads as today), by its episodes' own
  titles. Only an episode whose **audio is already kept** carries its words
  and a play button; one may be played (remembered per device and edition),
  then every other row and the page's one door say "Hear more on FAM" and go
  to the waitlist. The server lets a non-member's `/api/audio` through only
  for exactly that (`app._shared_mix_request`: `cached_only`, the DailyFAM
  length, no voice, nothing attached, a kept episode of that public
  playlist on that day), so the page can neither write a script nor wake the
  voice. The payload names the owner by name and handle and carries no id.
  Sharing stays public-only ("make it public first" asks, as before).
  **Adding somebody's playlist tells them in Messages**: one system line in
  your conversation, "added your playlist “Gym”", which counts on the
  Messages badge and is never a banner or a push (`/api/notifications`
  leaves a one-to-one system line out). **Friend or not** (the owner: "It
  can be shared to non friends"): the line is FAM's notice, not a message,
  so the friends-only rule on sending stands - replying to a stranger is
  still refused. Never from somebody blocked either way, suspended or in
  private mode; once per person and playlist. In the app, a playlist a link opened says "<owner>
  shared this playlist", and a playlist's share sheet shows the playlist and
  **Share | Invite to edit**, because the two buttons under a playlist do
  different things. "Friends who have this" was drawn and left out: a copy
  starts private, so naming who added it would publish a private playlist.
  > **Current:** **only an admin shares a playlist outside FAM** (§752, the
  > owner 12.3: "Admin accounts only should be able to share playlists
  > through external links, especially on the instagram story"). For anyone
  > else `/api/mixes/<id>/share` answers `external: false` with no `url`, no
  > `card` and no `targets`, plus the `message` an in-app send carries; the
  > sheet then shows only people, with no "Anywhere else" heading over an
  > empty grid. Links already shared keep working. The page itself is option
  > 2 of the owner's five: the playlist's picture (its stored cover, else
  > the first episode's **own** picture, else its initial) beside the title,
  > every episode with its own picture (never a borrowed one, [link-picture];
  > `sharing._page_picture` admits only `/api/thumb/` and `/api/image/`),
  > and "Create your own playlist on FAM" to the waitlist pinned above a mini
  > player that keeps both transport gestures.
  > **Current (PROBLEMS.md §758, the owner's drawing):** the pinned door is
  > "Want to hear more?" over "Create your own playlist on FAM →", the same
  > two lines as a shared episode's "Create your own episodes on FAM →".
  > **Current (PROBLEMS.md §768, the owner 12.4, reversing 12.2's "one
  > episode" on a page where nothing would play):** "Similar to a sent
  > episode, you should be able to listen to the episodes of the sent
  > playlist without being redirected." **Every written episode of the
  > edition the link names plays on the page**, one after the next, with no
  > count and nothing remembered on the device. The server's gate
  > (`app._shared_mix_request`) is now "written", not "audio kept": the
  > request is still a replay (`cached_only`), so **the page can never have
  > a script written for it**, but a written episode nobody has heard is
  > voiced for the visitor, as a shared episode's is. An unwritten item
  > still says "Not written yet / On FAM". The door and its two lines stay.
  > Still live only for a member ("keep it live, only if the person
  > listening has a FAM account" was not withdrawn): the page is the day
  > the link names. **The story picture is the link's own card**
  > (`link_preview.card` / `story` with `PLAYLIST_LABEL`: the wide card a
  > pasted playlist link shows - picture, logo, "DAILY PLAYLIST", name,
  > play - over a **dark** strip with the name and the host, as Messages
  > drew it in the owner's screenshot; an episode's strip is dark too), at
  > `/api/mixes/<id>/story.jpg` and `sticker.png`, named by the share
  > answer as `story_image` / `story_sticker` like an episode's; the
  > words-only `card` stays for a client installed before them.

<!-- rule:logos -->
> **Current (PROBLEMS.md §1026, the owner's December packet: college games "should have the logos like the pro games do"):** a college game's tile takes its two sides from the game (its live line and subject, `topics.college_logos`), not from its words, because a school's nickname alone names no school. Both logos or neither; a pro game is read from its words as before.
> **Current (PROBLEMS.md §845, the owner 12.10: "Make sure nothing is left out"):** matching in (2) has two more steps, both exact. A college side no name reaches is tried by its **school** - its name less a one- or two-word mascot, in the same league (`episode_logos.match`, `how="school"`: the catalogue's "Abilene Christian Wildcats" is TheSportsDB's "Abilene Christian"); it never reaches a row another team is named outright, and two sides reaching one school wait for a person unless one dropped fewer words. A pro team or club its league's list no longer holds (relegated, moved) is **searched by name** (`pick_searched`: same sport, a current first team, one of its names or the club's), at most `SEARCHES_PER_RUN` a run and a miss not again for `SEARCH_AGAIN_DAYS`; a college side only when seeded. Everything still waits for approval.
> **Current (PROBLEMS.md §831, the owner 12.9):** on DailyFAM's rail and its full view the subject is no longer a chip on the picture - it is a gold mono line under it, above the title (`seedTopicHTML`) - so a tile's corner holds the team logos alone, still bottom left; friends' faces bottom right.
- **A team's logo is its real file, laid over the painting, never painted**
  (§818, §819, TEAM_LOGOS.md; the owner 12.8: "We want to use the logos of
  professional and NCAA sports teams in their thumbnails ... the logos
  immediately provide context to the user on what the episode is about").
  The paintings keep their rule: names are taken out of every scene and the
  checker still rejects a logo the image model draws (THUMBNAILS.md), so a
  painted near-miss never sits beside the real mark. The files:
  **(1) fetched in the background, stored by FAM** - `episode_logos.refresh`
  reads TheSportsDB's list per league weekly (`SPORTSDB_API_KEY`, production
  only; staging scrubs it) and downloads a badge only when its address
  changed, into the bucket as kind `logo`; nothing a listener does reaches
  TheSportsDB and nothing hotlinks it. **(2) Matched in code, never guessed** -
  a TheSportsDB row is one of ours only when its name is one of our team's
  names in the same league (`episode_logos.match`); two candidates, or one row
  two teams claim, is `ambiguous`, none is `missing`, and a person assigns
  the id by hand; a school is matched per sport, never across. **(3) Approved
  by a person once** on `/admin/episode-logos`; only `live` rows are ever read
  (`episode_logos.logo_for`), a rebrand waits beside the live file, and `blocked`
  is a takedown the refresh never touches. `EPISODE_LOGOS=0` reads none.
  **(4) At most two, from what the episode is about** (§820,
  `episode_logos.for_episode`, the one function every surface asks): a game's
  two sides, the one team its category is or its words name, two teams named
  in one sport as a game - else none (no sports category, three or more
  teams, two sports, a player alone). Names longest first, never
  overlapping; an everyday nickname counts only capitalised under its own
  league; a pair is both approved logos or neither.
  **(5) An API field before a screen** (§821): `logos` (`[{team, league,
  url}]`, `[]` for none) beside the picture on every tile, every screen of
  tiles (`thumbnails.spread` -> `episode_logos.attach`, which gives a game card
  its two sides), the player's card and the profile and post rows; the file
  at `/api/logo/<league>/<key>.png?v=<crc>`, approved only, a picture
  anybody shown it may fetch (`PICTURE_PREFIXES`).
  **(6) Drawn over the picture, never into it** (§822): each crest whole on
  a soft light disc with a dark ring, two overlapping for a game. The player
  draws `/api/episode/card`'s `logos` bottom left of its picture (hidden
  while captions are read there), the mini player in its picture's corner;
  every drawn share picture (`link_preview`: square, wide, post, sticker,
  story) composites the same logos, bottom left of a picture or top right
  of a title cover, the memo keyed on their crcs so a takedown redraws; the
  topic picker gives a team its logo (`/api/follow/tree`'s `logo`) and a
  league's teams are a grid, the name under each logo (the owner, 12.9). A
  file that fails draws nothing: a pair is both or neither.
  **(7) On a tile, a badge, never the picture** (§823; the owner 12.9: "The
  logos shouldn't populate the rails or replace the episode thumbnails"):
  the tile keeps its own picture and the logos sit bottom left over its
  subject chip, one stack (`seedCornerHTML`), on every rail, View more, the
  welcome samples, and as a small corner pair on Explore and catalogue rows.
  No rail, row or tile is ever made of logos.
  **The owner's exception:** a logo may repeat on one screen - §742's "no
  picture twice" binds the paintings, not the logos.
  **Not the score cards' logos** (§816, `team_logos.py`, `/api/team-logo/`):
  those are a separate, automatic lookup for the team strip; this rule's
  logos are `episode_logos.py`'s, approved, worn by episodes (§823).
  `/api/team-logo/` is a picture the waitlist gate lets through
  (`PICTURE_PREFIXES`, §830): the iPhone loads an image with no session.
  **A league wears its own mark** (§830, the owner 12.9 over ESPN's Browse
  page: "the logos of leagues should be used in this part of the app for
  NFL, NBA, etc"): `team_logos.LEAGUE_MARKS`, one TheSportsDB id per league
  written in code - nothing matched, nothing to approve - fetched in the
  background like a score card's logo and served from `/api/team-logo/`.
  > **Current:** a league's mark is approved like a team's (§842, the owner
  > 12.9: "The new logos for leagues haven't been showing up in the
  > database. I go into team logos to approve them. Make sure they are
  > popping up if we don't have them"). Every league in `LEAGUE_MARKS` is a
  > row of the Team logos review under `episode_logos.MARKS` ("leagues"),
  > read by its id with the teams' weekly refresh, and at once when a
  > league has no row yet; a missing badge is listed missing, assignable by
  > TheSportsDB's league id. Nothing draws until approved (the circle keeps
  > its drawing); approved marks are served from `/api/logo/leagues/`, and
  > the copies §830 kept in the score cards' store are never served.
  The picker's Sports tab is ESPN's page: Leagues then Sports, a circle
  each (a league's mark, else the sport's own drawing), a tap opens what is
  under it, the corner check follows.
  > **Current:** a sport is never followed whole (§841, the owner 12.9:
  > "When you click on a sport, display the subcategories. I don't want the
  > entire sport to be selected as a topic to follow"). A circle with
  > anything under it has no check and any tap opens it; opened, a sport
  > shows only what is under it, a league keeps its own row (every game of
  > it), and a sport followed before keeps its row only so it can be let go. A circle with nothing under it is still followed by a tap. Typing
  > a sport's name in the search box still follows it. A profile's interest pill wears its
  league's mark or its team's approved logo (`interests_shown[].logo`,
  `/api/person`'s `interest_logos`).

<!-- rule:sealed-invite -->
**An invite made for one person** (PROBLEMS.md §1008; the plan and its
decisions are `sealed-invitation-plan.md`, the owner 12.30). A member types a
friend's first name and sends `/i/<token>`.

- **The address is the token and nothing else**: no name, no id, never
  indexed. The sender's referral code still does the crediting.
- **The names are written by the server**, on the card and in the preview's
  picture, because the first painted frame is already the friend's. The
  sender signs with the first word of their name; with none there is no "by".
- **A typed name goes on a public page beside FAM's logo**, so it is letters,
  spaces, hyphens and apostrophes, at most 20, links out, and the one filter
  FAM has (`slurs-only`). A name the handwriting has no letters for is "for
  you"; one too long for the card at its smallest is the nameless card.
- **Never an error page.** An unknown token, a deleted sender, or an invite
  somebody else has joined by is the nameless card.
- **The envelope opens by itself, once** (§1016): 3.3 seconds from the first
  frame to moving on, which is the plan's ceiling; to shorten it, shorten the
  button's fill first, and never add a step. One storyboard of times at the
  top of `static/invite.html`, which the script reads. It ends exactly on the
  finished card, so taking the `opens` class away at any moment is that card:
  coming back, leaving part way, a computer and scripts off all show it.
  With motion switched off the card fades in and the button fills as before.
- **Only position, scale, rotation and opacity move, with no library, and the
  page waits for no font**: the address is a small picture of the preview's
  own handwriting, carried in the page.
- **The page moves on once per tab.** The button fills for 1.2 s, then goes to
  the App Store (an iPhone, once FAM is open) or gives way to the claim step
  on the same page (while the waitlist runs). Back, a reload, or leaving
  mid-fill finds the plain button. A computer is shown a code to scan and is
  never sent on. With scripts off the button is a real link.
- **The share sheet carries the link alone**: words beside it split the
  picture off it in Messages.
- **On the iPhone the envelope seals before the share sheet** (§1017): 1.1
  seconds, the plan's figure and the owner's exception to `motion`. The link
  is asked for the moment the name is confirmed, and the sealed envelope
  leaves only once it is in, so a slow server is seen waiting rather than
  hidden. A refusal goes back to the question with the name still typed.
- **The sender hears who came, once** (§1018): "TJ opened your invitation and
  joined the list." (or "FAM"), never "accepted your friend request", and the
  small envelope opens beside them in Your FAM when it is scrolled to. The
  server sends it until the page says `seen`. A friend with no name yet shows
  the one the sender typed, to that sender alone. In the app only until the
  iPhone app can receive a push (the owner 12.30).
- **A card that leads to the App Store carries a code**, six letters, typed at
  "I Have an Invite": the store hands nothing to the app. Any invite link
  pasted there works too. No code while the waitlist runs, where they claim on
  the page.
- **The envelope opens in front of somebody** (§1018): the page holds it at its
  first moment until the browser has shown a frame. A Safari still starting up
  showed a blank page while it played.
- **Its three measures are read before and after the envelope opened**
  (§1019, `InviteVisits.measures`, `/admin/waitlist`): a visit joins only when
  its claim made an account, a percentage always shows its count, and what FAM
  cannot see is said on the page.
- **Nothing untrue on the picture**: no badges, countdowns or "expires".
- **The seal carries the wordmark as it is** (copper, never recoloured) on
  dark wine wax, 72 units of a 280 envelope: the wax changes, not the logo.

Two exceptions the owner approved with the plan: the page is dark behind the
card although web pages are light (`typefaces`), and "Open" is drawn on the
picture although nothing on a picture can be pressed, because the whole
preview is tappable.

<!-- rule:link-picture -->
- **A link's picture is the episode's own or the title cover, and Facebook
  is named a wide one with the title on it** (§621, the owner's pick of two
  from five options, after a Facebook group's admin posted a FAM link that
  reached 168 people with no clicks). Two things, both in what a stranger
  sees before any word of the episode:
  **(1) `link_preview.wide`**, 1200x630, the shape Facebook draws a link's
  picture at. Facebook crops the square preview (§559) to that strip, which
  cut the logo and the play button off and left a picture with nothing
  saying it is audio. The wide card is **the picture beside the words**
  (the owner's pick of two drawn layouts): the picture, square and
  untouched, on the left; the logo, the length, the title and the play
  button on FAM's ground on the right. **A long title is cut with an
  ellipsis here** (four lines; three on the no-picture card) - the owner
  on one set small enough to fit: "way too much text". The drawings made for a feed (this, the
  photo and the clip) are the exceptions to §615; Facebook prints the
  whole title under the card. It is named only in the head
  served to Facebook's crawler (`sharing.wants_wide`, `WIDE_AGENTS`), and
  the page says `Vary: User-Agent`. Messages, WhatsApp, X and the rest keep
  the wordless square the owner picked in §559. This is not the user-agent
  list §76 settled against: that list decided what was *counted*, so a
  crawler it missed was a wrong number; a crawler this one misses gets the
  square every previewer got before. Do not widen it to make another site
  look better without asking - each previewer's shape is its own question.
  **(2) No borrowed picture on anything a share draws**
  (`app._preview_picture`: the square, the wide card, the sticker, the
  story). The player borrows up the branch and then the facet
  ([player-layout]) because one episode at a time should never play over a
  blank screen; a link is the opposite case, and a brain-implant story went
  out under the science facet's observatory. `fallback` from
  `thumbnails.pick_for_player` means borrowed, and a borrowed picture is
  replaced by the title cover. The owner was asked whether a no-picture
  episode should borrow again and did not say; it does not.
<!-- rule:post-photo -->
- **An episode can be had as a photo to post natively, and a person posts
  it** (§622, the owner's third pick from §621's five options).
  Facebook holds back a post that links out, whatever the link looks like -
  the group admin's link post reached 168 people where his posts reach
  thousands - so the better card of [link-picture] can raise clicks but not
  reach. `link_preview.post` is the episode as a photo, 1080x1350: the
  picture on top (its own or none, [link-picture]), then the length, the
  title (cut at three lines), the episode's one line (the cached summary a
  card draws, `app._share_hook`; never generated, omitted when there is
  none) and "Listen to the full episode / <host>", because the photo
  carries no link. `GET /api/share/<id>/post.jpg` (public behind the
  waitlist; `?download=1` saves it), named as `post` by `/api/share`. On
  `/admin/groups` a card with a link heard has **Photo for a post** and
  says why: send the admin the photo to post and the link for the first
  comment. **FAM still posts nothing** ([no-social-posting]): it is a
  file. Not built: the in-app share sheet does not offer it. The clip and
  the per-community link came after ([post-clip], [post-kit]).
  Whether a photo post actually restores reach is **unmeasured** - it is
  the test this was built to run.
<!-- rule:post-clip -->
- **An episode's opening can be had as a captioned video clip, cut from
  kept audio, and a person posts it** (§623, the owner's fourth pick from
  §621's options; the group admin's own request: "a quick 15-30 second
  audiogram/video clip (with captions and visuals) to post natively").
  `clip.py` -> MP4 (H.264/AAC through PyAV, already the Opus codec's
  dependency; 1080x1350, 10 fps): the picture ([link-picture]), the title,
  the words on screen as spoken, a bar that fills, then a 2.5s card saying
  where the whole episode is. Three things are settled:
  **(1) Nothing is voiced, written or guessed for it.** It reads
  `SCRIPT_CACHE.get_audio` and the sentence timings measured when that
  audio was voiced (`StoredAudio.starts`). No kept audio, or audio without
  timings, is a 409 that says so - never captions placed by estimate.
  Within a sentence the pieces share its measured span by their letters;
  no piece leaves its sentence's time.
  **(2) The opening, in whole sentences** (`clip.opening`): the last
  sentence that ends inside 30 seconds. No model picks an excerpt - the
  first sentences are the hook by the writing rules ([situate],
  [opening-last]). It may run under 15 seconds rather than stop mid-word;
  a first sentence longer than 30 is no clip.
  **(3) Admin only** (`GET /api/admin/share/<id>/clip.mp4`), where the
  photo ([post-photo]) is public: a clip is seconds of one core, so a
  stranger's request may not start one; one renders at a time and four
  are remembered. `/admin/groups` has **Video clip for a post**. FAM posts
  nothing ([no-social-posting]). Not built: the app's share sheet.
  Unmeasured: whether a clip
  post restores reach, and how the production voice sounds in one.
<!-- rule:post-kit -->
- **Each community has its own share link, so its opens are its own**
  (§624, the last of §621's five options). `/admin/groups` made one share
  owned by `communities.SHARER` for an episode, and a share is one row per
  (owner, question, length) - so every group offered the same episode got
  the same link, and "0 link clicks" was known only because an admin said
  so. `communities.sharer_for(lead)` owns one share per lead: same
  question and length, so **the same cached episode and no extra spend**,
  a different id. `opens` is the link's own count - reported by the page,
  never the serve ([share-link]), so a crawler is not an open - and the
  list says `own_link`; a link made before this is shared, and the card
  says its count is every group's together and that Listen again makes
  the community its own. **The kit** (`GET /api/admin/groups/kit`, admin,
  read only): that link, the photo ([post-photo]), the clip ([post-clip]),
  a suggested caption and the first comment. The caption is composed in
  code (`communities.caption_for`: title, the cached one line, "Link in
  the first comment") and **never contains the link** - a post that links
  out is held back; the link is the first comment. A person sends all of
  it; nothing here sends or posts ([community-outreach]). Opens are
  counted; plays, reach and anything Facebook knows are not - reach is
  still the admin's to report.
<!-- rule:ad-agent -->
- **The ad agent runs inside one hour and one token ceiling, and a person's
  exclusions come before any score** (§1006, the owner's direction; phase 1:
  `ad_candidates.py`, `ad_judge.py`, `ad_store.py`, `run_budget.py`,
  `/admin/ads`). It lists clips an ad could open on. It fetches no link,
  downloads no clip, renders nothing, posts nothing and writes to nobody;
  a place on the list is not permission to use a clip.
  - **A run stops at `AD_RUN_MINUTES` (never more than 60, whatever the
    setting says) or `AD_RUN_TOKENS`, whichever comes first**, saves, says
    what is unfinished and ends; the next one carries on with a fresh hour.
    A call's worst case is taken from the ceiling and saved *before* it is
    sent, because a ceiling checked afterwards is not one. A call nobody can
    price stays charged at its worst.
  - **No model call is repeated by itself.** Its answer is saved with the
    clips it was about. A run cut off in the middle of a call waits for a
    person to say "ask again": nobody can know what was answered.
  - **The exclusion list comes before scoring** (`EXCLUSIONS`: deaths and
    disasters, politics, medical claims, children as the subject, injuries,
    anything sexual, mocking a private person). Code cannot see a video, so
    a clip nobody has watched is held, whatever its numbers, and
    `ad_judge.request` refuses to build a call holding one that is not
    ready. Words in a caption only ever hold a clip; they never clear one.
    Pasting a clip again never clears it either.
  - **The Judge gives words; code gives figures and the ranking.** One
    batched call and one retry, from captions and numbers alone. It never
    reads who made a clip: handles, links, addresses and names the team
    wrote are taken out ([agent-model-layer], every-agent.md "never" 9).
    "Unsure" is an answer, shown as a question for a person.
  - **The list is never padded**, and an unrecorded number is shown as not
    recorded, never as 0.
  - Finding clips is a person's: the platforms' own trend screens have no
    API, and FAM signs in to no platform and scrapes none
    ([community-outreach]).
  - **Until the owner signs `judge.md`** (manifest version 12, waiting in
    `docs/agent_rule_proposals/`) the Judge is `agents.names.PROPOSED`,
    refused by the layer, and the page ranks by numbers and says so.
  - Later phases are not built and each needs the owner's approval first.
    Posting through a platform's API would undo [no-social-posting]; that
    is the owner's decision, not a phase's.
<!-- rule:no-social-posting -->
- **FAM posts nothing to anybody's social account, and holds no token.**
  *(SHARING.md.)* Every external destination is reached from the phone: the
  share sheet, or a platform SDK hand-off where their app does the posting with
  the person watching. The server produces the link, the wording and - for
  Instagram and Snapchat, which cannot carry a link as text - the story card.
  This is the correct shape rather than a stage: no OAuth to maintain, no
  tokens to leak, and nothing that can post while somebody is asleep.
  > **Current:** since §321 FAM held one read-only X search credential
  > (`X_BEARER_TOKEN`) for its own account's outreach, and still nothing
  > that could post. Since §579 nothing reads it: outreach is
  > [community-outreach], by web search, with no platform token at all.
  > Since §581 it is read again, beside Reddit's app-only
  > `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET`: read-only searches for
  > communities on `/admin/groups`. Still nothing that can post, message,
  > vote or follow.
<!-- rule:community-outreach -->
- **FAM reaches communities' admins through public channels, and a person
  does it** (§579, the owner's direction; `communities.py`,
  `/admin/groups`). Facebook groups, subreddits, X Communities, Discord
  servers and Slack communities about FAM's subjects are found by **web
  search through the research backends** (`research.WEB_BACKENDS`, held to
  each platform's domains), never by signing in to a platform, scraping it,
  or holding any platform's token. A card says **how to reach the admins
  through the community's own public channel** - the group's admin list,
  the subreddit's modmail, the community's moderators page, a server's
  rules - and a person messages them from FAM's account; nothing here sends
  anything. **No phone number is ever stored** (`strip_phones` over every
  text kept, the person's notes included); an email only when the
  community's own page publishes it as its contact, and an admin's name
  only when that page states it; nothing looks a person up elsewhere. Each
  card carries **three hypothesised episodes** (title, angle, why this
  community), never written, and a kept episode only when one matches; it
  is linked in a message only after a person heard it through its link.
  A fit under 3 is set aside for audit, never actionable. Searches are a
  button ([sweep-on-demand]), capped per run and per day; staging has no
  search key ([zero-spend-staging]); with no model key the pitches and the
  message are composed in code and the card says so. Each card carries its
  reason in words ([candidate-reason]). Untouched leads are kept 30 days.
  > **Current:** since §580 the fit, the pitches and the message are
  > **Egan's**, a full agent ([agent-model-layer]): one call per
  > community through `agents/models.py`, under his own rule book
  > (`egan.md`), off by default (`OUTREACH_AGENT`). He never reads about
  > a person (every-agent.md "never" 9): `communities.redacted` takes
  > names, handles, addresses and numbers out of his material, and code
  > sends back an answer that carries one, or a figure the material does
  > not, once, then composes in code. **Until the owner signs his book**
  > it waits in `docs/agent_rule_proposals/` with
  > `MANIFEST.pending.json` and he is `agents.names.PROPOSED`, refused by
  > the layer; an unsigned book in `docs/agent_rules/` would hold every
  > agent. **Signed by the owner** (manifest v9, §583): he is in
  > `agents.names.AGENTS` and the roster, off until `AGENTS=1` and
  > `OUTREACH_AGENT=1`.
  > **Current:** since §581 (the owner's direction) subreddits and X
  > Communities are found through **Reddit's and X's own APIs** when their
  > read-only keys are set (`community_sources.py`: subreddit search and
  > about pages, X's Communities search and lookup; never a moderator, a
  > member or a profile; adults-only subreddits never a card), falling back
  > to the web search; the rest stays web search. And **a person can send
  > a group to Egan** (`/api/admin/groups/send`, `communities.lookup`): its
  > link is read through its API or the web, its public contact route
  > worked out, Egan reads it with the person's note (redacted like the
  > rest) and it is kept to contact **whatever its fit** - a person chose
  > it - unless FAM does not pitch its subject (`AVOID`). A lookup is one
  > search against the day's ceiling.
  > **Current:** since §582 (a review): `scrub` keeps no email but the
  > community's published contact anywhere, phone numbers in international
  > shapes included; only a community's own page (`own_page`) gives a
  > description, contact or admin, never a member's post; a sent
  > adults-only community is refused; profile links, handles and the people
  > a team's note names are redacted before Egan; searches count as they
  > are made; a lead a person sent, moved or wrote on is never pruned; the
  > server enforces the page's status moves.
  > **History:** this replaced **FAM on X** (§321-§368, `x_threads.py`,
  > `outreach_intelligence.py`, `/admin/x`), which searched X's API for
  > threads one of FAM's episodes answered and drafted replies a person
  > posted through X's own compose box, under a relevance score and an
  > original-author test (§368). The owner removed it in §579; its rule text
  > is in git history before that change. LinkedIn's engine had gone in
  > §367. The listener's own share buttons are a separate feature and stay
  > ([share-link]).
<!-- rule:app-review-safety -->
- **Report anything, block both ways, and ask before a listener's words go to
  the AI** (App Store 1.2 and 5.1.2(i), §222). Every comment, message, vibe,
  profile and episode has Report; a report hides the thing from its reporter
  at once and removes nothing for anybody else until a reviewer decides on
  `/admin` (remove, suspend, dismiss), and the reporter is never shown. A
  block is silent, both ways and total - comments, messages, vibes, profile,
  searched episodes, follows - and every shelf of other people's episodes
  goes through `app._visible_episodes`. A search, Go Deeper question or
  attachment reaches Anthropic only after a yes kept on the server
  (`consent.py`, versioned); a client that knows to ask (`web/live`, `ios/*`)
  is refused with `X-FAM-Consent` without one, an older kept release is not
  (`old-clients`). Asked once, before a first search, never in front of an
  episode. The words of the notice and the report reasons are the server's.
  Profile pictures and mix covers are checked once by a model before
  strangers see them (`image_check.py`, §224); a check that cannot run lets
  the photo through and says so, and Report + Remove still covers it.
  The Terms and the Privacy Policy are agreed with an unticked checkbox at
  sign-up (clickwrap, §228), kept as a `terms` consent with its version; a
  client that draws the box (`web/live`, `web/waitlist`, `ios/*`) is refused
  without `accept_terms`, an older kept release is not and is asked on its
  first screen (`checkTerms`), and a bump of `consent.TERMS_VERSION` asks
  every account again. A no is not an answer: leaving is deleting the account.
  *(§295)* The terms were rewritten against YouTube's, Instagram's, Spotify's
  and OpenAI's (`TERMS_VERSION` 2): every section answers to something FAM
  does, so a feature that changes what is shared, kept, charged or
  generated changes the terms with it. Every box reads "Review the terms and
  conditions", those words the link to `/terms`.

  > **Current (PROBLEMS.md §962, D15):** during a first run, owed Terms are
  > a tick above Next on "Who are you?", in the card's words, sent through
  > the same accept call with the owed version before the step is left;
  > the Terms card is held until the run ends and opens only if they are
  > still owed. Still ticked before the first audio.
<!-- rule:authorship-provenance -->
- **Authorship is provenance, and never identity.** *(PROBLEMS.md §95.)* The
  shared cache records who first generated each script, so Explore can leave a
  listener's own episodes off their own feed - and that is the *only* thing it
  is for. It is stamped by `PodcastPipeline.author`, set per request from
  `_listener(request)`, and deliberately **not** a field on `EpisodePlan`: the
  plan is what an episode *is*, `pipeline.key_for` is built from it, and a
  listener id one field away from the key is one refactor away from being in
  it. At that point every listener has their own cache, the shared-cost design
  the whole app rests on is gone, and nothing fails - so a test reads
  `key_for`'s own body and fails if the word appears there.
  Two more rules keep it honest. **The first writer keeps it**: a re-write that
  extends a TTL must not hand authorship to whoever triggered it, so the
  upsert only fills an empty one. And **prefetch writes none at all** - a
  warmed script was nobody's tap, so it belongs to everybody, which is also
  what rows written before the column existed do.
<!-- rule:typefaces -->
> **Current (PROBLEMS.md §546, the owner 11.11):** in the iOS app **dark is the default theme** - a phone that never chose is drawn dark, and light is the choice in Settings ("Dark mode" Off), under the same key `fam.theme`; its launch screen is the dark page (#2A2733). The web keeps light as its default (§250) until the owner says otherwise.

> **Current (PROBLEMS.md §363, the owner 10.31):** the three tab headings are lower case - **daily**FAM, **my**FAM, **your**FAM - set by one rule (`.myfam-header h2, .yf-head .wordmark`: Bricolage Grotesque 500, 28px, which is how "my" was already drawn: `.myfam-header h2` outranked `.wordmark`'s 400) and centred over the page. The owner: "make them all look like my". exploreFAM's word on the reel is unchanged.

> **Current (PROBLEMS.md §250):** the words beside the FAM mark ("Daily", "my", "Your", "explore") are all Bricolage Grotesque at its regular 400, matching exploreFAM's, at the owner's direction (the 10.10 packet's picture); they had been 500 with tightened spacing. And **light is the default theme**: dark is the choice in Settings ("Dark mode"), kept on the device under `fam.theme`; a device that cannot store it gets light. Fraunces, Space Grotesk and JetBrains Mono are gone (§204).
- **The type is Bricolage Grotesque, Geist and Geist Mono.** *(§204.)* At the
  owner's direction, after a comparison of six type systems on every screen:
  Bricolage Grotesque for headings (it took Fraunces' place), Geist for body
  text (Space Grotesk's), Geist Mono for the small uppercase labels
  (JetBrains Mono's). The old trio was dropped because it read as an
  interface generated by a coding assistant. Every page a listener sees
  loads the same three from one Google Fonts link (`static/index.html`,
  `listen.html`; `waitlist.html` keeps Barlow Condensed beside them). The
  share story card names them too, but it is an SVG rasterised as an image,
  which cannot load web fonts, so it draws in the device's sans-serif
  (Helvetica/Arial) - its 18-character headline lines were measured to fit
  (§204). Headings are a sans now, so their fallback is
  `sans-serif`, never Georgia. `releases/web/<version>/` is an archive of
  what shipped and keeps the type it shipped with.

<!-- rule:large-text -->
> **Current (PROBLEMS.md §1001):** a line height in px is a fixed height too: on a score or price card it is a share of the letters' size, and those cards' widest width grows with the text. A row whose words run out of room wraps its last item under; it never splits a word (`.xp-top`, `ExploreCard`).
- **Larger text on the phone never breaks a screen** *(PROBLEMS.md §499, the
  owner's 11.3 packet: "When someone has their phone settings set so that the
  font of the text is bigger, the layout gets messed up on FAM. Please make
  sure this isn't a problem.")*. The owner's screenshot was "Made for you,
  Saturday afternoon" squeezed to a word a line by the exploreFAM pill sharing
  its row, the pill's words running into it. The rules that came out of it:
  a fixed height on anything holding words is a floor (`min-height`), never a
  ceiling - the "Pick up where you left off" cards were 80px/104px and cut
  their own time-left line; a heading positioned from the middle
  (`.myfam-header-fixed .wordmark`) is `white-space:nowrap`, or it may only use
  half the header and breaks "dailyFAM" over two lines; and no heading shares
  a row with a control that can squeeze it. Text is never locked against the
  setting (`-webkit-text-size-adjust:none` would refuse the listener's own
  choice). Checked by scaling every font on every `tools/shots.py` surface by
  1.35 and 1.7 and listing text that overlaps other text or leaves the screen;
  what remained at 1.7 were the small stacked friend faces, whose initials
  crowd but stay inside their circles.

<!-- rule:motion -->
> **Current (PROBLEMS.md §735):** the two doors move by the owner's motion spec on the same tokens (`--dur-line`, `--dur-line-stagger`, `--dur-notif-cycle` new): every move 450 ms or less but the lock screen's notification loop, a tap jumps every move to its end, and **with reduced motion each move is a 150 ms crossfade** (the spec's rule, for the door alone) and the loop never starts.
- **Motion never holds anything.** *(§292, the owner's picks from the motion
  options page, 10.20.)* Screens push in from the right and back out to it;
  tabs nudge toward the new tab's side; the player grows out of the tapped
  picture and shrinks into the mini player's; every button squeezes and
  springs back (one rule, `Motion` in `index.html`, replacing forty-four
  per-element `:active` scales); save, vibe and like burst (a ring and six sparks) and say "SAVED",
  "VIBED", "LIKED" - only when the listener turns one on; sheets and modals
  fade and lift; new rails arrive tile by tile; a queued episode flies to the
  queue, whose button counts it; Explore's reel snaps, then settles.
  What every one of them keeps to: the new screen is active and tappable
  from its first frame, audio starts on the tap, every movement is 450 ms or
  less (the "SAVED" label stays about a second, moving only as it comes and
  goes), and none of it stands in for a wait - `[latency-start-earlier]`
  still decides, and search's five loading steps are untouched. With the
  system's reduced motion on, a screen change is a 120 ms crossfade, a sheet
  fades in over 120 ms and closes at once, and nothing else moves.
  *Round two (§298, the owner's twelve picks, 10.21):* play and pause shrink
  and swap; the mini player rises from behind the tabs and drops back; the
  writer's title wipes in; pictures blur up as they land; a friend's story
  grows out of the face and closes into it, and the next friend's turns
  like a cube; new messages pop from their tail; unread counts pop, bump
  and shrink; private search falls like a blind and lifts; Follow changes
  on the tap with a tick; a removed row slides out and the gap closes; and
  sign-up's steps slide with three bars that fill. Each is drawn over a
  change already made - the icon, the bar, the badge, the list and the page
  are what they will be on the frame the movement starts, and anything
  shown leaving is an inert copy - so the rule above holds unchanged.
  *The bottom message (§299):* what an action did is a plain line - text
  under a short copper rule just above the mini player or the tabs, no box,
  no shadow - for both the old pill and the old Undo bar.
  > **Current:** round three (PROBLEMS.md §640, the owner's picks of 11.16
  > for what every page shares) changes several of these, still inside the
  > rule above - nothing held, 450 ms or less, the change made first.
  > Every curve and time is a named token (`--ease-out` .32,.72,0,1,
  > `--ease-in`, `--ease-in-out`, `--dur-*`, `--spring-*` on `:root`), read
  > alike by the CSS and `Motion`. **Tabs no longer slide the old tab out:**
  > it is gone on the first frame and the new tab's content nudges 12 px in
  > over 160 ms; the tab icon never pops. A drag from the left edge of a
  > screen with a back control goes back under the finger (1:1, a spring on
  > release, a flick over 0.1 px/ms) and never takes a rail's swipe.
  > **Sheets slide all the way up from the bottom edge (280 / 200 ms) and
  > centred popups grow from 97% and fade (220 / 160 ms)**, as transitions
  > that turn round when closed half open. **Save, vibe and like swap their
  > icon on a spring and say "SAVED" for 900 ms - no ring, no sparks.** Play
  > and pause cross at the same moment; the writer's title rolls up 8 px
  > over the old one; **a tile shows a colour at once and its picture fades
  > in over it (no blur)**; captions change colour only, the sentences already
  > spoken dimmed above the one being read (§637's stack); the player's picture flies by
  > transform (FLIP); a queued episode arcs and the count rolls; the bottom
  > line rises 16 px and an Undo stays five seconds. **With reduced motion
  > every one of these is off, fades included - a screen change and a sheet
  > are instant - and only loading indicators keep a gentle opacity pulse.**
  > A theme change turns every transition off for two frames. The press and
  > the opening intro are unchanged.
  > **Current:** dailyFAM's picks (PROBLEMS.md §641, the owner's 14 of
  > 11.16), on the same terms. **One picture from tile to player:** the
  > tapped tile's picture grows into DailyFAM's loader (300 ms) and the
  > loader's picture - not a second copy of the tile - flies on into the
  > player's when the audio is here (340 ms); the player opens under the
  > loader. A ready tile's picture is sharp in 420 ms, before the loader can
  > leave; an unwritten one keeps the 2.4 s develop, and its friends'
  > overshooting flight (a ready tile's faces are already in place) - the
  > owner's loader looks, which are a wait and not a movement. **New rails
  > rise 8 px out of a 2 px blur** (350 ms, headings 90 ms ahead, tiles 30 ms
  > apart, six at most, none below the fold or while the screen is moving).
  > Pick up and the faces row are drawn as last seen and only a changed card
  > moves; View more opens on the rail's own tiles; Refresh deals the next
  > page (out left, in from the right) with its spinner only after 300 ms;
  > a tile's save lights on the tap; a changed score or time left rolls its
  > digits and warms copper for a moment; a removed tile folds away and can
  > be undone for five seconds. A story's bar fills by scale; held, its
  > chrome hides in 150 ms and returns in 200 ms (at once with reduced
  > motion); it grows from the face's ring, **pulls down to close** and
  > **turns to the next friend under the finger** (springs of 400 ms, faces
  > shaded to 30% side-on); a sent reply's words rise out of the box.
  > **Current:** myFAM's picks (PROBLEMS.md §642, the owner's 14 of 11.16),
  > on the same terms. **Every edit on a mix changes on the tap and is put
  > back, moving, if the server refuses it** - Add topics' (+) and tick, a
  > recommended topic joining the list, Public / Private, a reorder, Follow
  > on a category; a mix's page is redrawn in place, never pushed onto
  > itself. **Back from a mix, from Add topics and New mix's X is a pop**,
  > not the tab's nudge. The glide hands the light on (the card heard steps
  > down and says Played as the next lifts to 1.05, the copper pill moves one
  > dot) by transform, landed inside the 450 ms a written-ahead episode is
  > shown, and the loader fades in over 120 ms and out over 150 ms. Mix cards
  > not seen this session are dealt (rise, then their pictures fan); a card
  > whose lead changed puts the heard picture behind the stack and raises the
  > new one, READY popping on. Mixes | Categories has one sliding underline
  > and the list nudges 18 px toward the side chosen; a tapped category chip
  > slides to its new place; the loading line comes only after 300 ms. A
  > dragged row lifts, tilts with its speed while the rest dims, rubber-bands
  > at the ends and settles from under the finger on a spring. Create turns
  > the named folder into the mix's cover (the page fades in, the name
  > travels to the title); Add to myFAM and Create are async buttons (a
  > spinner only past 300 ms, at least 500 ms). The morning dot pops like a
  > count; a finished mix files the day's cards onto one stack and draws a
  > check. Reduced motion: all of it instant, the spinner still turning.
  > **Current:** search's picks (PROBLEMS.md §643, the owner's 13 of
  > 11.16), on the same terms. **The loader opens on the press** - the
  > speller's wait runs under its first step, which is what the speller is
  > doing - fading in over the page while searchFAM's FAM glides into its
  > wordmark and the five rows rise; a cancel or a failure takes it down at
  > once and a copy fades, and Cancel puts the question back in the bar.
  > **Search's five steps keep their timing exactly** (`GEN_STEP_*`, the
  > server's marks, audio held to the fifth): only how a step checks off
  > changed - the circle fills, the tick draws in, a copper thread runs down
  > to the next circle, all inside the 400 ms last beat; the active ring
  > fires once a beat as the top chevron lands (one clock, transform and
  > opacity), and with reduced motion the chevrons are still and the ring
  > pulses. **The loader opens onto the player through a hole from its
  > chevrons** (340 ms; the player does not push under it). The mic and the
  > go arrow share one slot and cross on the icon swap; the bar's edge turns
  > copper on focus. Voice search grows out of the mic and shrinks back into
  > it; each word heard sends one ring out of the mark and nothing moves
  > between words (the arcs are gone); stopping Search now drains its fill
  > back to a pale button. Length and Voice act in their icons when the
  > choice changed, never printing it. Trending searches and the A-Z arrive
  > as the rails do, and "Searching..." waits 300 ms. Go Deeper's line
  > writes itself in, and **what the chip showed is what is sent** - no
  > swap under a finger. "Type your own" becomes the field in its own place;
  > a file being read has a moving line (kept with reduced motion); the
  > Private lock swaps on the icon spring.
  > **Current:** Messages' picks (PROBLEMS.md §644, the owner's 13 of
  > 11.16), on the same terms. **New messages no longer pop from their
  > tail:** when the reader is at the bottom the chat rises by the new
  > message's height (220 ms, 40 ms apart in a burst, nothing scaled or
  > faded), and **a chat follows a new message only when the reader was
  > already at the bottom** - anywhere else their place is kept. Their
  > message grows out of the typing dots, whose wave is opacity only and
  > keeps going with reduced motion. A send shows nothing until a second
  > has passed, then "Sending…" under it; **a send that fails stays in the
  > chat, faded, marked "Not sent · Tap to retry"**. **The unread count
  > rolls its number** (up as it grows, 300 ms) and fades in from .7 rather
  > than popping and bumping; a change made while its tab bar was out of
  > sight plays when that screen has landed, and the app's first paint is
  > still. A chat is read on the tap. A chat moving to the top of the list
  > glides there (280 ms) and a new one fades down into it - only for the
  > network's answer, never the search box's keys or a first draw, and
  > never under a finger. The header keeps its chips' room from the first
  > frame. **Delete chat and Leave group have no confirmation**: the chat
  > goes at once, slides out when the list has slid back, and Undo stays
  > five seconds before anything is sent (Block keeps its question). The
  > share sheet's own Cancel row becomes "Cancel | Share with @maya" in its
  > cell; a like on a vibe is a heart on the card's corner; New message's
  > picked faces arc into a stack beside "Group with…". Reduced motion:
  > all of it instant, the dots still pulsing.
  > **Current:** yourFAM's picks (PROBLEMS.md §645, the owner's 14 of
  > 11.16), on the same terms. **The hub is drawn once and reconciled**:
  > its first draw in a session builds top down (80 ms apart, tiles 40 ms,
  > 300 ms each); every later answer touches only what changed - a number
  > rolls (350 ms), a name cross-fades, a new photo develops (blur 8 -> 0,
  > 1.06 -> 1, 320 ms), interests arrive and leave - and an unchanged one
  > moves nothing. Vibes | Mixes is one sliding underline (250 ms) and the
  > grid nudges toward the side chosen, as the app's tabs did. **Follow
  > keeps §298's look on transforms**: the button is its new width at once
  > and its paint scales from the old one (260 ms), its neighbours glide;
  > Follow is filled copper and Following an outline with its tick in its
  > markup, everywhere; the line says nothing on success. A Friends row
  > glides to its new group when the server answers (320 ms), the counts
  > roll after it. A friend's page has its numbers and interests' rows from
  > the first frame (dashes, then values fading in), so Follow never moves.
  > **Settings opens whole**: its values are read at app open and sign-in,
  > rows are updated in place and never rebuilt under a finger; on/off rows
  > are switches (no chevron, the knob 200 ms, flipped on the tap). A saved
  > row and a My Vibes row go with Undo (five seconds, the request when the
  > line goes); a vibe deleted from the grid recedes on the confirm and the
  > grid closes over it. An episode filed in a folder arcs into its chip.
  > An interest floods copper from the tap with a fixed icon slot. **Edit
  > profile, Where you are and Your interests are page sheets** (up 300 ms
  > over a page receding to .97, down 220 ms). The story editor grows out of
  > the (+) or VIBE!, its panels are drawers, and **a post shrinks into your
  > photo and a ring draws round it** - two moves (380 + 400 ms) after the
  > post exists, the line at 780 ms. Reduced motion: all of it instant
  > (page sheets too, not B's 120 ms crossfade - the shared pick).
  > **Current:** sign-up and sign-in, round four (PROBLEMS.md §723, the
  > owner's picks of 12.1 from the sign-up motion deck: 1B 2A 3A 4B 5C on
  > the waitlist page, 6B-12A in the app), on the same terms - nothing
  > held, no move over 450 ms, every new time a named token, and all of it
  > off with reduced motion. **Waitlist:** the headline rises word by word
  > and the Join arrow nudges once; a join that succeeded turns its arrow
  > into a tick; the place number rolls like an odometer and the rail fills;
  > friends who joined since the last visit drop into the free-month dots
  > and squash as they land; "You're in." is behind a place card whose two
  > halves part. **App** (`SignupMotion` in `index.html`): the welcome
  > sample's dot is a clock that fills until the next sample slides in (held
  > under a finger, full once one plays); a wrong field gets a coral line
  > drawn under it and the focus, with the reason beside an icon - no shake;
  > the reset code is six boxes, three and three, over one real input
  > (pasted separators are read), turning green with a tick on the sixth
  > digit, which opens the new password; set-password says "Passwords
  > match" with a tick the moment they do, never red while typing; Who are
  > you? draws a card of how friends will see them from the fields alone;
  > a topic followed arcs into the Following row and the count rolls; and
  > Start listening gathers the picks into the button on the same frame
  > the wordmark's hand-off starts.
  > **Current:** a face travels to its profile (PROBLEMS.md §1037, the
  > owner's option A of five, 12.31.26), on the same terms. The picture that
  > was tapped lifts off its row, glides and grows into its place at the top
  > of the profile (360 ms, 10% off the page at its middle), which is open
  > and live from the first frame and fades in behind it (220 ms), its parts
  > rising 14 px one after another. **Back sends the same picture home** (270
  > ms); turned back half way it goes on from where it is; scrolled past, it
  > comes in over the top edge. It is their picture all the way, never
  > initials: the profile is drawn with the name and picture that were
  > tapped. A face in a sheet or a story, one that has scrolled away, and a
  > drag from the left edge use the ordinary push and pop. A face with a
  > ring still opens its story first (`friends-vibes-first`).
<!-- rule:speed-pitch -->
> **Current (PROBLEMS.md §993):** the owner finds the voices slow at 1x and chose shorter pauses at 1.12: tom, filip and arthur play at 1.12 beside ellie's 1.22; sinco, the quickest, as voiced. The player still starts at 1x.
> **Current (PROBLEMS.md §925, §973):** a bank voice may have its own playback speed (`voice_speed` in `episode_length_config.json`, set only once the owner has heard it): the same WSOLA stretch, multiplied into the pace leveller's correction and applied once, clamped to 0.75-1.35. The listener's speed control is unchanged. Since 12.21 ellie plays at 1.22 (heard, "sounds great"); sinco was heard at 0.87, rejected, and stays as voiced - its episodes may run a little short, which the owner accepts.
- **A speed change must not change the voice.** *(§95, `fam-audio.js`.)*
  `playbackRate` on a buffer source resamples, so 1.5x came back a fifth
  higher - the wrong trade on a voice this project spent a year choosing. The
  samples are time-stretched instead (WSOLA), and the buffer handed to Web
  Audio is already the right length, so the node plays at 1.
  The accounting above it is untouched, and that is the point: WSOLA advances
  its read pointer by exactly `rate * sampleRate` per second of output, so
  `positionSamples`, seek, the scrub bar and `TAIL_MARGIN` all keep working
  without knowing it exists. **At exactly 1x it is bypassed**, so the default
  costs nothing, and `setPitchLock(false)` restores the old behaviour for a
  device that cannot keep up with it.
  The default speed is **1x**, not 1.2x. A speed chosen on somebody's behalf,
  for a voice they have not heard yet, is a decision the product should not be
  making; once they change it, it follows them to the next episode.
<!-- rule:no-dead-controls -->
- **A control with nothing behind it is worse than no control.** Two were
  deleted rather than repaired in §95 - a share sheet's Audio/Transcript
  toggle that only changed a word in a toast, and a "search messages" bar that
  toasted "demo only". The same rule took the three invented contacts out of
  `index.html`: a social surface that fabricates people is a profile
  fabricating numbers with a worse failure mode, because it says a message was
  sent when none was.
<!-- rule:intro-not-on-stack -->
- **The intro screen is not on the navigation stack, and `goBack()` cannot
  reach it.** *(§96, §97, §98 - the same trap three times.)* It is drawn with
  `showScreen("intro")` by `afterAccount`, `restartFirstRun` and both settings
  entry points, and never pushed. So anything opened *on top* of it - a
  shelf, and the catalogue before §142 made the list the page - pops to
  whatever was underneath, which is SearchFAM,
  and the first run silently loses its remaining steps. Every one of those
  returns by *name* now, recorded when the screen was opened. If a fourth
  screen is ever shown that way, this is the line to read before wiring its
  back button.
<!-- rule:listener-id-server -->
> **Current (PROBLEMS.md §782):** a picture (`/api/thumb/`, `/api/image/`) is given no identity at all - no session is read and none is minted (`app.PICTURE_PREFIXES`). The iPhone's picture requests carry no token, so each one minted a session row under the accounts store's writer lock; a page of them took every request thread. A new handler under those prefixes must not call `_listener`.
- **A listener id is never accepted from the client.** It arrives from an
  HttpOnly session cookie the server minted, and `?user=` is ignored wherever
  it still appears. This replaced `famUserId()`, which made an id up with
  `Math.random()` and put it in every query string - so anyone who read or
  guessed one could take over that listener. Anonymous listeners still get a
  full identity, because requiring a login to hear an episode would break the
  one-sentence spec. If you add an endpoint that touches per-listener data,
  take the id from `_listener(request)` and never from a parameter.
  **Two carriers now, one rule.** A native client cannot rely on a cookie jar
  iOS clears without asking, so the same server-minted token is also accepted
  as `Authorization: Bearer` and stored in the Keychain. Nothing about the
  trust changes - a bearer token is the same unforgeable, revocable string the
  cookie holds - and a browser must never ask for one, because reading it in
  script is what HttpOnly exists to prevent.
<!-- rule:limit-episodes -->
- **A limit counts episodes, not requests.** The free tier's daily allowance
  was spent five times over on one episode, because every tap of it reserved a
  unit - and tapping the episode that is playing is something the interface
  invites (PROBLEMS.md §79). A spend carries the episode's cache key, the first
  one in a window takes the unit and the repeats ride on it. The same rule
  applies to the pace: a request that provably cannot spend a model call - an
  Explore replay, or an episode whose script is already cached, which is what
  makes a voice switch free - is not paced as a generation. And because this
  server has two reasons to answer 429, every refusal says which one it was.
<!-- rule:wipe-derived -->
- **A wipe enumerates what is *derived* from the thing it empties, not only
  what is stored beside it.** *(§124.)* `tools/wipe_demo_data.py --all` takes
  the script cache, the event log, the seeded listeners and the live story
  pool - and left the grown vocabulary (`categories.py`) standing, which is
  minted *from* that event log and is a ranking input. So a deployment taken
  back to a blank slate went on ranking its feed on subjects learned from
  episodes nobody could play any more, and nothing said so, because a tree is
  not a row anybody counts. Two smaller versions came with it: the
  module-level handle `topics.category_tree` caches per process, so clearing
  the table without dropping it is a destructive operation that reports
  success and changes nothing until the next restart; and the engagement
  table is held in process, computed from the impressions being deleted one
  line above. `demo_data._forget_what_the_log_taught` is the one place that
  knows this, it never raises, and the dry run counts the vocabulary because
  it is the item on the list nobody expects. Stores are the easy half -
  `storage_doctor` lists them and §107's test derives that list. What
  survives a wipe is whatever is neither a store nor a row.
  What it still does not remove, because none of it is an episode: a mix
  holds topic ids, a saved item and a vibe hold a question - pointers, which
  play again from a freshly written script. Accounts, credentials and the
  metering ledger are untouched in both scopes.
  **And what it puts back** *(§126)*: the starter vocabulary, re-applied
  immediately after the clear. That is this rule read the other way round
  rather than an exception to it - what goes is what the *log* taught, and a
  seed node was never taught by anything. A wiped deployment is exactly the
  deployment a seed exists for, and the next boot would mint it back anyway,
  so the only thing leaving it out would change is which page saw the tree
  half-built.
<!-- rule:failures-visible -->
> **Current (PROBLEMS.md §903):** a stream that breaks mid-episode is aborted, never ended like a whole one; a lost close, an unknown section, an incomplete episode not kept and a continuation are all on the errors page (`rule:cutoff-guards`).
> **Current (PROBLEMS.md §782):** a server that stops answering says why afterwards. Every wait over a second for a database connection or a store's writer lock is kept with the store, the code that waited and what every busy connection was doing (`db.waits_report`, in health as `database.waits`), and every request is timed by route (`request_times`: health's `requests`, with nobody named; `/api/admin/requests` adds who waited and each app's own launch timings, which the iPhone sends to `/api/client/launch`). A read's bookkeeping - a visit noted, a feed's impressions - is written only when its store is free (`execute_if_free`), never waited for.
> **Current (PROBLEMS.md §282, the owner 10.15):** an Instant feedback report filed on the player lists the **APIs used** beside its sources and transcript (`app._episode_services`): the search backends that contributed (provenance's `retrievers`), each live and reference source, every live provider the brief asked and what it answered (`live_routing`), and the models and voice configured when it was filed. **Names, never keys**: a credential's value is never read into a report.
- **Failures must be visible.** Silent success (empty audio, a placeholder tone,
  demo mode mistaken for live) has caused more lost time on this project than
  any real bug. Every fallback must announce itself. *(PROBLEMS.md §51: demo
  mode did announce itself, in an 8.5px chip, and still cost a whole session -
  and it was writing its canned script into the shared cache, so the failure
  outlived the run. Announcing is not enough if the thing keeps a record.)*
  > **Current (PROBLEMS.md §271):** the errors page also times every step -
  > the brief and its parts, the search, the live lookup, the evidence cut,
  > the writer's warm-up, first word and last, and the whole wait to first
  > audio - stored beside the errors (`pipeline_errors.step`), so every
  > worker's episodes are counted and a redeploy keeps them. A writer that
  > reaches `MAX_OUTPUT_TOKENS` is an error, and never speaks the
  > half-sentence it stopped in.
  > **Current:** every stage now says what went wrong in one place
  > (PROBLEMS.md §269, `pipeline_errors.py`): the brief, live providers,
  > research, the writer and its checks, the editions and the episode itself
  > record a row - error or notice - and `/admin`'s **Pipeline errors** page
  > counts them by hour, day and week and by kind, with a menu badge for
  > errors in the last hour. Recording never waits and never raises.
<!-- rule:keith-email -->
- **Keith emails only what is necessary** *(PROBLEMS.md §802, the owner
  12.07: "when an email comes from keith it is necessary")*. An urgent
  incident is emailed once it has lasted `EMAIL_AFTER_OPEN_SECONDS` and was
  found in the latest round; a cause at most once in
  `EMAIL_SAME_CAUSE_SECONDS`, clocked by the `incident_emails` send log,
  never the row a reopening rewrites; one email per round for everything
  due; at most `EMAILS_PER_DAY` a day, the rest waiting for the window. The
  pop-up still shows every alert at once: the email is paced, the alert is
  never silenced (keith.md never 6).

<!-- rule:cost-guards -->
- **What an episode costs is watched for a rise, and every Claude call is
  priced in one table** *(PROBLEMS.md §1039, the owner 12.31: "want to
  implement ways to prevent them from drifting up further")*.
  `cost_watch.trend` warns when Claude per episode over 7 whole days is
  `IT_COST_RISE` times the 7 before and dollars a day rose a tenth too, and names what
  grew; fewer episodes alone is volume, never a rise. Nothing is capped or
  held for it (decided item 21). A call to Claude added to the code needs a
  row in Appendix A of `docs/EPISODE_COST_PLAN.md`, or CI fails. A saving
  leaves every request an episode is written from as it was, or it is heard
  by the owner first; `EDITION_RESULT_FIRST` is the first kind.
  `PREFETCH_RESULT_BRIEFS` trades a listener's wait, so it is the owner's.

<!-- rule:server-says-build -->
- **A running server says which code it is running.** *(PROBLEMS.md §77.)*
  `/api/health` reports `build` (the commit, from `RENDER_GIT_COMMIT`,
  `FAM_COMMIT` or `git rev-parse`, and `"unknown"` rather than a guess) and
  `search_mode_source` (env var or code default). Both exist because a session
  went into inferring them: "the fix is pushed" and "the fix is live" are the
  same sentence from outside, and an env var beats a code default silently and
  outlives every push. Anything else that can be set in two places belongs
  here too.
<!-- rule:verify-not-inspect -->
- **Verify, do not inspect.** *(PROBLEMS.md §52.)* Four consecutive failures on
  a real machine all had the same shape: a check answered a cheaper question
  than the one being asked and then reported OK. "A key is set" is not "the key
  works"; "a cache is configured" is not "this generator may write to it". The
  server now asks Claude at startup whether the credential is actually accepted
  and says so on every tab. Anything that reports readiness must perform the
  real action, not confirm that it was configured.
<!-- rule:voice-address-discovered -->
> **Current (PROBLEMS.md §965):** at the owner's direction (2026-12-18) one
> module may write to RunPod: `pod_watchdog.py`, off unless `POD_WATCHDOG=1`
> with the hybrid on. A pod gone for `POD_WATCHDOG_MINUTES` by two witnesses
> (the lane does not answer; RunPod lists it not running, or the endpoint
> answers from the same server) is replaced from `POD_TEMPLATE_ID`, the
> endpoint held at one Active worker meanwhile (at most `POD_BRIDGE_HOURS`,
> once per incident), and the old `POD_NAME_PREFIX*` pod is terminated only
> after the new one registers ready at an address RunPod lists for it. One
> replacement per `POD_WATCHDOG_COOLDOWN_HOURS` (kept in the database), never
> a third pod, never on staging, nothing more on an answer it cannot read.
> Everything else still never starts, stops, resizes or pays for a worker; a
> test holds the other voice modules to reads. A worker with no reference
> fetches it from the app (`/api/voice/reference`, the minimal record only).

> **Current (PROBLEMS.md §793):** a check nobody answered (a timeout, no
> connection) is not a worker saying no. It does not drop an endpoint whose
> verification is inside `VOICE_VERIFY_TTL`, and it is a notice on /admin
> until `UNANSWERED_BEATS` (3) in a row, which is the error and the owner's
> email. A check answered "no" drops and reports at once, as before.

> **Current (PROBLEMS.md §783):** the endpoint's **worker counts** are
> discovered as well as its address: `runpod_endpoint` reads `workersMin`
> and `workersMax` from RunPod each supervisor beat, and while that read is
> believed (10 minutes) they replace `REMOTE_VOICE_ACTIVE_WORKERS` and
> `REMOTE_VOICE_FLEX_WORKERS`, so scaling is one change in the console. It
> is a read: nothing here starts, stops, resizes or pays for a worker,
> still without exception. The worker image carries Chatterbox's weights
> (`voice_worker/weights.py`), read offline; the voices stay on the volume.

> **Current (PROBLEMS.md §784):** with `REMOTE_VOICE_HYBRID=1` (off by
> default) two lanes are held at once: the pod the ladder finds is the
> always-on card, and the serverless endpoint, at Active workers 0, takes
> only a listener's chunk the pod cannot take in time (`voice_lanes.py`).
> Background voicing never leaves the pod; no wake is sent while it is up.
> Failover is unchanged. The pod is the owner's to deploy and replace by
> hand - a narrowing of §318 the owner accepted - and FAM still never
> starts, stops or pays for a worker.
- **The address of the voice is discovered, never written down twice.**
  *(PROBLEMS.md §112, `voice_control.py`, `REMOTE_VOICE.md`.)* `REMOTE_VOICE_URL`
  was a fact about somebody else's infrastructure kept in this app's
  environment, so every pod RunPod moved cost a chain nobody could shorten: a
  404 mid-episode, four consoles to bisect, an environment edit and a redeploy.
  FAM now walks a **ladder** - the pinned URL, then workers that registered
  themselves, then pods found by **name** through RunPod's API, then the
  serverless endpoint - and `voice_control.ladder()` is its one definition,
  read by the runtime, `/api/health`, the startup log and
  `tools/voice_doctor.py`.
  Four things hold it up. **A rung is used because a real call to it came back
  correct** (§52 again), held for `VOICE_VERIFY_TTL` so the synth path pays
  nothing, and the check is the *cheap* real call - waking a serverless worker
  to keep a health page green is a bill for a colour. **Failing over is not
  falling back**: every rung is the same worker image, the same weights and the
  same reference recording, a candidate whose sample rate disagrees with the
  header already written is refused rather than used, and when nothing can
  speak the episode still fails with the reason attached. **Every switch is
  recorded** - §109's rule, in a second place. And **the worker says where it
  is**, because only it can: RunPod gives the pod its own id and derives the
  proxy URL from it, so a replaced pod is back in service within one heartbeat
  with nothing edited. That registration is authenticated or it does not exist
  (`VOICE_REGISTRY_TOKEN` unset means the endpoint is absent), and it is a
  *claim* rather than a promotion - it makes a candidate, which is then
  verified like any other.
  The contract version the worker reports is **reported and never refused**: an
  older worker that still serves `/synth` is a working voice, and a version
  check that can take the voice away would be this layer causing the outage it
  exists to prevent.
  **And the mode is derived rather than remembered.** The worker image
  defaulted to the serverless handler, so a pod started without
  `VOICE_WORKER_MODE=http` opened no port at all - 404 on every path, which is
  indistinguishable from a missing route and is what §78 and this section were
  both paid for. `voice_worker/start.py` reads the platform instead
  (`RUNPOD_ENDPOINT_ID` means Serverless, `RUNPOD_POD_ID` alone means a pod and
  a port), the variable overrides it, and the first line of the pod's log says
  which half is running and why.
  What is automatic is the **address**. Nothing here starts, stops, resizes or
  pays for a pod, without exception: the nightly schedule that did is
  **deleted** at the owner's direction (§118) and **the pod runs
  continuously**. Deleted rather than disabled, on the Piper reasoning - a
  workflow with its cron commented out is one somebody re-enables by
  accident, and the voice vanishing at 23:00 for reasons nobody remembers is
  a day of diagnosis. A pod that is found and stopped is still *named* rather
  than skipped, and that note is sharper for the change: while the schedule
  existed "EXITED" was ambiguous between a clock and a fault, and now it is
  always a fault - RunPod evicted it, the account ran out, or somebody
  stopped it by hand.
  **And the address it finds has to be one a server can use** *(§117).* The
  ladder was discovering, registering and verifying
  `https://<pod>-<port>.proxy.runpod.net`, which is fronted by Cloudflare:
  it serves a browser and refuses a datacentre with a 403, so a pod that was
  healthy in a tab was unreachable from Render with nothing wrong on either
  machine, and the app reported the worker's 403 rather than the edge's.
  Discovering the wrong *kind* of address is still a fact about somebody
  else's infrastructure written into this app. A pod's **direct TCP
  mapping** - `RUNPOD_PUBLIC_IP` and `RUNPOD_TCP_PORT_<port>`, published to
  the container exactly as the pod id is - has nothing in front of it, and is
  now the preferred rung, with the proxy kept below it because failing over
  is not falling back. It is plain HTTP, so it is a **decision**, not a
  default: `VOICE_ALLOW_PLAIN_HTTP` is off, named in the 403's own message,
  reported on `/api/health`, and read by `voice_control.allow_plain_http()`
  from both the registry and the ladder - an address one accepts and the
  other refuses is a worker that registers successfully and is never used.
  Two things found with it that would have made the automation fail anyway:
  the worker announced **`$PORT`** rather than the port it was listening on,
  so on a pod running the app beside the voice it announced the app's
  address (§78 one layer up); and the nightly schedule carried the pod's
  **id** as a literal, which had gone stale for the second time, so it was
  starting and stopping a retired machine while the live pod ran unmanaged.
  Both are derived now - the port from what the process was told, the pod
  from its **name**.
  **And a mechanism is only built where every caller reads it** *(§119).*
  The ladder had one definition and four documented readers, and the fifth -
  the one that decides whether there is a voice at all - was still reading
  the variable the ladder replaced. `RemoteChatterboxEngine.available()`
  asked whether an address was *configured*, so a deployment set up exactly
  as `REMOTE_VOICE.md` documents (one `VOICE_REGISTRY_TOKEN`, pods that
  introduce themselves, deliberately no pinned URL) served a **placeholder
  tone by construction**: the code that walks the ladder lives inside the
  engine that had already been ruled out, so the registered rung could never
  serve anybody. Nothing failed, because falling back to a tone is a
  supported state - which is what made it survive two sessions about this
  seam. It asks the ladder now, and **being generous there costs no
  honesty**: `available()` has always meant *configured well enough to try*
  and never *reachable*, so §52's two questions stay two and the second is
  still answered by a real call. When nothing on the ladder can speak the
  episode fails with the reason attached, which is more honest than a tone -
  a tone is indistinguishable from a worker speaking badly.
  **And a refusal is told to somebody who can act on it.** Everything
  `POST /api/voice/register` rejects travelled only in the response body, to
  a GPU on somebody else's network, so a pod heartbeating every minute and
  being refused every minute looked from the app's logs exactly like no pod
  at all. Both refusals are logged now - the address and the reason for a
  422 (since §117, routinely `VOICE_ALLOW_PLAIN_HTTP=0` refusing the direct
  TCP address a pod correctly announced), and for a 401 the *name* of the
  variable whose two copies disagree and neither of the two strings.
  **And a discovered address is a host *and a port*** *(§120).* §112 got the
  host found rather than typed and §117 got the right *kind* of host; the
  port was still being guessed. `_http_port` ended in "the first http port
  the pod exposes", so on a pod running the app beside the voice - which is
  this project's, FAM on 8001 and Chatterbox on 8002 - FAM discovered **its
  own front door**, health-checked it through Cloudflare and reported the
  404 as a broken worker. Twice over: the default `VOICE_WORKER_PORT` is
  8001, so it matched the app by coincidence, and naming 8002 did not help
  because the fallback returned 8001 anyway. **A port chosen by something
  that cannot know is a guess**, and that one arrived dressed as a discovery,
  with a URL and a reason in words. It substitutes nothing now: a configured
  port the pod does not expose over HTTP yields no candidate and a sentence
  naming both numbers, while an *unconfigured* port still takes the single
  exposed one - "nothing was said" and "a port was named and the pod has not
  got it" are different states. And the direct rung **says when it passes an
  address over**: looking for 8001 on a pod that maps 22 and 8002 it used to
  return nothing silently, so the one address with no edge in front of it was
  skipped without a word. The honest fix for the port is the same as for the
  host and already exists - **a worker that registers itself announces the
  port it is listening on**, the only place that fact is known rather than
  declared. `RUNPOD_POD` plus `VOICE_WORKER_PORT` is the fallback for a pod
  that cannot reach this service, and it is declared in `render.yaml` now,
  because nothing anywhere prompted for it (§114's `PUBLIC_BASE_URL` finding
  in a second place).
  Nothing in it has made a real request to RunPod from the build container.
  `python tools/voice_doctor.py` against the running deployment is what turns
  that from careful into known.
<!-- rule:storage-durability -->
> **Current (PROBLEMS.md §876):** a second store in **MongoDB Atlas**, at
> the owner's direction: the matchup pages' figures (`matchup_store.py`,
> collection `matchup` in the archive's database), written behind
> `matchup`'s memory and read back at boot. Only where the archive is on
> Atlas (same `MONGODB_URI`); anywhere else it is off and the pages keep to
> memory, as before - never a file on the disk. No listener's data.
> Since §902 the same collection keeps the stock pages' lines and the
> markets sweep's prices (kinds `stock`, `quote`), read back at boot and
> for a page memory holds no chart for.
> **Current (PROBLEMS.md §763):** a second store does not go through
> `db.connect` when `DATABASE_URL` is set: GDELT's export copy
> (`gdelt.ExportStore`, `GDELT_EXPORT_LOCAL=1`) opens its file directly,
> because it holds no listener's data and is rebuilt at boot. It still gets
> its path from `data_path`. Every store that holds something a listener
> made stays in `db.connect`.
> **Current (PROBLEMS.md §308):** one store does not go through
> `db.connect`, at the owner's direction: the history archive
> (`history_archive.py`) lives in **MongoDB Atlas** in production
> (`ARCHIVE_BACKEND=atlas`, `MONGODB_URI`). Its local backend is still
> `data_path("ARCHIVE_DB", ...)` + `db.connect`, and is what tests, staging
> (forced by `spend_guard`) and a fresh clone use. Atlas without an address
> turns the archive off and says so; it never falls back to the disk.
>
> **Current (PROBLEMS.md §254):** a server pointed at Postgres compares the
> disk with the database at boot. Accounts in the file on the disk and none
> of them in Postgres (by id, `db.accounts_missing`) mean the copy never
> ran, and the boot is refused with a message
> saying so (`UncopiedDatabase`) - an app that seems to have lost every
> account is the same failure as a redeploy that erased them, said nowhere.
> Every store found in that state is listed in `/api/health` →
> `database.uncopied`; `DATABASE_ALLOW_EMPTY=1` starts empty on purpose.
>
> **Current (PROBLEMS.md §243):** every store opens through
> `db.connect(path)`, never `sqlite3.connect` - SQLite exactly as before with
> no `DATABASE_URL`, and a schema per store in Postgres with one. The path
> still comes from `data_path`, and names the schema (`db.schema_for`). With
> Postgres every store reports `persistence: "database"` and the boot-time
> warning about an image-local store is not raised.

- **A running server says whether a redeploy will erase its listeners.**
  *(§107.)* Every database is pinned to the mounted disk in the `Dockerfile`,
  and that list has now been incomplete twice - the second time it was
  messages, saved, shares and quotas, four stores added after it was written,
  so a deployment discarded every conversation, saved episode and share link
  on each push while the accounts beside them survived. Nothing said so,
  because from outside a wiped database and a new install look identical.
  Two things follow. The guard is **derived**: `tests/test_data_paths.py`
  reads every `data_path("VAR", ...)` call out of the modules rather than
  comparing the Dockerfile to a second hand-written list, because two lists
  somebody types agreeing with each other is the same mistake made twice and
  then compared to itself. That generalises past this feature: **a guard whose
  subject is enumerated by hand is decorative.**
  **And it is said out loud at boot now, because nobody reads a health page**
  *(§114).* The reported symptom was "the accounts and data are wiped every
  time a new Render deployment is made", which is exactly what the
  measurement below was built to answer - and it was answering to an empty
  room. `_announce_storage` logs it once at startup under a deliberately
  narrow condition: a store is ephemeral **and** its environment variable is
  set. That pair is the whole diagnosis - it means this deployment asked for
  a mounted disk and did not get one, which is a service created outside the
  blueprint, or a disk added without a redeploy. A laptop trips neither half,
  which is the point: a warning every developer sees on every run is a
  warning nobody reads, which is how this one got missed.
  `python tools/storage_doctor.py`, locally or `--url` against the running
  deployment, asks it on demand and prints the fix beside the answer.
  And `/api/health` reports `storage`, **measured rather than configured** -
  §52 applied to durability. A mounted volume is a different filesystem, so
  `st_dev` answers it: a database on the same device as the code is inside the
  image and goes when the image is replaced. Three states, because "could not
  tell" is real, and a store pointed at `/data` on a host with no disk
  actually attached reports `image` - which is exactly the case a settings
  check cannot see and the one somebody needs telling about.
<!-- rule:fam-home-dir -->
- **Per-machine state lives in `~/.fam/`, never in the project.** Voice models
  (`~/.fam/voices`) and the API key (`~/.fam/env`, written by
  `python setup_key.py`) are set once and found by every later copy of the app.
  A key in a project `.env` is lost on every new copy, and the workaround for
  that is pasting it again somewhere it should not go. The key is never written
  into source: a commit keeps it in history after the line is deleted.
<!-- rule:metering -->
- **What a listener costs is recorded when it is spent** *(§73).* The provider
  only ever sees one account, so "which listener produced which request" has to
  be answered at the moment of spend or not at all. `metering.py` appends one
  row per episode, tagged from `_listener(request)`; `python tools/usage_report.py`
  and the admin-gated `/api/usage` read it back. The load-bearing part is that
  it never reports one blended cost per user: Claude and Exa are **marginal**,
  the GPU is a **fixed floor** that exists before the first listener, and the
  shared cache is a **discount that grows with listeners** - averaged together
  they describe how many listeners there are rather than what one costs. Every
  number says whether it is billed, priced or assumed, and the median is printed
  next to the p99 and the max because on a measured run the worst listener cost
  68x the median. `METERING.md` is the whole of it - including what it
  deliberately does not do: no quota, no enforcement, no billing, and no
  automatic block on an abuse signal.
<!-- rule:credentials-fetched -->
- **A credential is never something a human types** *(extends the above; §72).*
  `~/.fam/env` solved this for one machine, and the demo does not run on one
  machine — a pod, a container and a CI runner each arrive with an empty
  `~/.fam`. `FAM_SECRETS` names a place the app fetches its own credentials
  from (`file:` or `cmd:`, so every secrets manager works and none becomes a
  dependency), and it is the one *non-secret* line a new machine needs. The
  order is process env > `FAM_SECRETS` > project `.env` > `~/.fam/env`, an
  explicit variable always wins, and a provider that is set and broken says so
  at startup, on `/api/health` and in the preflight rather than falling through
  to the canned script. `CREDENTIALS.md` is the whole of it — including what it
  deliberately does *not* buy: Anthropic's rate limits are per organisation, so
  a pool of keys is failover and not headroom, and the real ceiling on
  concurrency is the GPU, not the credential.
<!-- rule:zero-spend-staging -->
> **Current (PROBLEMS.md §243, at the owner's direction):** one exception -
> **staging's own database**. Option B moves the stores to Postgres, and
> staging has to test the database production runs, so the single address in
> `DATABASE_URL` is allowed: only when it resolves to a private or loopback
> address (Render's private network), and nothing else is. libpq opens its
> own sockets, which the network guard cannot see, so `db.connect` enforces
> the rule where the connection is made (`db.check_staging_address`) and the
> guard allows exactly that host and port for anything that goes through
> Python's sockets (`spend_guard._DATABASE`). `/api/health` says whether the
> exception is in force, never the address. The staging database is a cost
> the owner accepted; it buys nothing from any provider.

- **Staging spends nothing, and cannot be configured to** *(§172, at the
  owner's direction).* `FAM_ENV=staging` turns on `spend_guard.py` and no
  other variable turns it off. Every paid credential is removed before
  `Settings` is built (`PAID_CREDENTIALS`, plus each one's plural pool form),
  and every paid switch is forced off (`FORCED`). That includes the keyless
  sources - GDELT and Polymarket cost money at scale, which was the owner's
  ruling. `FAM_SECRETS` is not consulted, in `config.py` or in a later
  `credentials.refresh()`. And **nothing leaves the machine**:
  `socket.socket.connect` refuses every non-loopback address, which is the
  layer that is not a list and so the real guarantee. uvloop connects around
  it, so staging runs `UVICORN_LOOP=asyncio` and `check_loop` reports
  `network_guard: false` if that ever lapses.
  `tests/test_spend_guard.py` derives every credential-shaped name from the
  code and fails on one that is neither scrubbed nor in `NOT_SPEND`, and it
  boots the whole app as staging with every key set and asserts an episode is
  still made. An episode on staging is the sample script in a placeholder
  tone. Real content arrives only by replay (`/api/admin/episodes`,
  `tools/replay_episodes.py`): an import is refused unless the target is zero
  spend, `author` never travels, and `sourced_at`/`fresh_until` travel
  unchanged, so a replayed answer is never presented as newer than it is.
<!-- rule:old-clients -->
- **Every installed client keeps working** *(§172).* Clients send
  `X-FAM-Client: <platform>/<version>`. `releases/registry.json` gives each
  shipped release a status: `supported`, `deprecated` (served, with
  `X-FAM-Client-Status`), or `retired` (426 with a sentence, except
  `/api/health` and `/api/client-status`). An unknown version or a missing
  header is always served - never refuse what the registry does not list.
  Each release has a contract cut by `tools/cut_release.py`: the `/api/`
  routes read out of its code, and the JSON shape of each bare GET, recorded
  in a fresh process on empty databases. `tests/test_client_contracts.py`
  replays every non-retired contract as a superset check. A failure there is
  fixed by keeping the old field or route (or by moving a new shape to
  `/api/v2`), **never by editing the contract**. Web releases are kept whole
  and checksummed in `releases/web/<version>/` and served at `/v/<version>/`
  (manifest files only, no service worker). iOS binaries are not kept in git.

<!-- rule:agent-model-layer -->
> **Current (PROBLEMS.md §990, the owner 2026-12-23: "Build it switched off"):** a feature that needs a rule book to say something new asks the signed book for the words: `agents/supervisor_facts.py` (Mclovin's one read of a finished script, ahead of the tap only) runs only when the lock passes `mclovin.md` **and** that text holds its `CLAUSE`. Under a book without it `SUPERVISOR_FACT_CHECK=1` does nothing, and `/api/health` says why (v4, which has it, was signed 2026-12-23, §991; the switch is still 0). Never widen it by a setting.

- **An agent reaches a model only through `agents/models.py`** *(§347, the
  owner's decision of 2026-10-29).* FAM's own thin layer - no agent
  framework (not PydanticAI or LangGraph) and no gateway (not LiteLLM):
  `ask` sends one typed `AgentRequest` (a Pydantic schema that forbids extra
  fields, a time limit, a call size, material only inside `<request>`,
  `<evidence>`, `<archive>` or `<script>`) through one adapter per vendor on
  that vendor's official SDK - `anthropic` only so far; `google-genai` and
  `openai` each come as their own change with its package, its
  `metering.PRICES` rows and its `spend_guard.PAID_CREDENTIALS` key, asked
  of the owner first. It never raises: every way a call goes wrong is a
  status (`agents.models.STATUSES`) and anything but `ok` runs the step as
  FAM ran it before the agent. Each agent's model is its own setting
  (`agents/names.py`), a pinned `vendor:model-id` - never a moving alias,
  never `MODEL`, empty for code only - and must have a price; the layer
  checks the model each answer says it came from and never switches to
  another. **A request carrying a listener's words is refused for any
  vendor `consent.MODEL_VENDORS` does not list** (today Anthropic), and
  adding one there is new consent wording, never a line alone. Every call
  is written to `metering`'s `agent_calls` with the agent, the model, the
  rule-book version and the prompt's fingerprint, never who asked or what
  they said. `AGENTS=0` (the default) and each agent's switch keep all of
  it off. **And only under rule books the owner signed** *(§348)*:
  `agents/rulebooks.py` checks the owner's Ed25519 signature on
  `docs/agent_rules/MANIFEST.json` at boot and before every call, against
  the committed `owner.pub` - always the repository's, whatever
  `AGENT_RULES_DIR` names, and `AGENT_RULES_PUBLIC_KEY` may only match it,
  never replace it (§353) - and
  holds any agent whose book, `every-agent.md` or (Shakespeare) the
  journalism playbook does not hash as signed, or any book the manifest
  does not cover; no setting skips it, nothing writes a book, and until the
  owner signed the first manifest (2026-10-30, §352) every agent was held.
  A session writes the next manifest as `MANIFEST.pending.json` for the
  owner to sign, never over the signed one. The private key is
  never generated, held or asked for by a session or a server; tests make
  throwaway keys of their own.

> **Current (PROBLEMS.md §810, the owner 12.8: "It feels to me like they are not working" / "build both"):** **a hold ends only by the owner's Release on /admin** (`netenyahu.release`, `POST /api/admin/agents/{role}/release`), which also forgets the failure count in every process; the panel stays read-only for switches. **The vendor's passing state never holds an agent**: a lost connection, 408, 409, 429 or any 5xx is `unavailable` (the adapter's `transient`), a fallback and a ledger row outside `netenyahu.FAILING`; a 400/401/403/404 is still `failed`. A hold keeps the failure's own reason. A held agent that is switched on is an urgent incident (`held:<role>`), and so are the agents per episode under `IT_COST_WELL_BELOW` x their plan with `AGENTS` on (`cost:agents_below`).

<!-- rule:table-demo -->
**The table demo: a dummy account with no login, started by an admin and
erased when it ends** *(PROBLEMS.md §847, the owner 12.10, for a table in
downtown San Francisco: "we will ask them for three topics ... and we will
type them into the demo screen ... it should take us into a functional
version of the app whose made for you is based on those topics and that has
a playlist made up of those three topics"; then "can it be a dummy account
with no login that is deleted after exiting?"; "The episode we will be
showing them will be a searched episode"; "We will run it on an iPhone ...
Build the web route as well")*.

- **Made only at `/admin/demo`** (`POST /api/admin/demo/start`, admin
  credential): three typed topics, an exit PIN. `AccountStore.new_demo`
  writes an account row with **no email, phone, password or provider
  identity** - nothing can sign in to it; the session minted with it, or a
  one-use hand-off code (`/demo/claim?code=` in a browser, `fam://demo?code=`
  and `POST /api/demo/claim` in the iPhone app, fifteen minutes), is the
  only way in. `active` whatever the waitlist gate says, plan `unlimited`.
- **Past every first-run screen**: the topics are followed, a private
  playlist of them is made ("My topics"), `intro_done` and `tour_done` are
  set, the AI consent and the Terms are recorded (the admin typed the
  visitor's words and started it), and `/api/auth/me` answers `demo: true`,
  `activation_needed: false`, `password_needed: false`.
- **It is nobody**: `_remembers` is False for it, so nothing it does is in
  the event log (no crowd rail, Trending search, history or total learns
  from it); `_may_be_notified` is False (no push, and - the watcher asking
  the same question - no lookups for its topics, so a demo spends no
  GNews); `_discoverable` and `demographic_rows` leave it out; its playlist
  is private.
- **Only a search makes an episode** *(§849, the owner 12.10: "none of the
  episodes that come up should generate audio, and the RunPod worker should
  not be touched until the episode is searched. The trending episodes should
  be cached episodes that are clickable and don't newly hit RunPod. If there
  aren't enough of those that's ok, and there can be dummy episodes")*.
  `_demo_play_gated` refuses every play that is not a search - or a Go
  Deeper once the demo has searched (`demos.searched_at`) - unless its
  audio is already kept (403,
  `X-FAM-Refused-By: demo`, then `stored_only`), before the voice is woken;
  arriving does not wake it either (`_wake_for`). Every demo tile carries
  `playable` (`_mark_demo_tiles`, two SQLite reads); both clients refuse the
  tap themselves and say to search. Nothing is written ahead: the playlist
  is in no edition (`daily_edition.NEVER_AHEAD`), and Made for you's tiles
  and the playlist are titles and pictures.
- **The demo is the whole app, in dark, with dummy friends** *(§852, the
  owner 12.10, on the simplified shell §847 built from the board: "It
  should have all of the features of the whole app, with dummy accounts on
  top of the dailyFAM page where the friends are shown. Right now it looks
  bland and doesn't demonstrate what the actual app looks like ... dummy
  friends and go deeper. Also, have it be in dark mode")*. Nothing is
  hidden for a demo but the free-month card; `/demo` is dark whatever the
  device chose, and a theme picked there is not kept. **This is the one
  place people are invented** (`no-dead-controls` says never fabricate
  people; the owner asked for these, for the table): `_make_demo_friends`
  gives each demo six dummy friend accounts (`DEMO_FRIENDS`,
  `AccountStore.new_demo_friend`: a demo account with no credentials and
  no session, naming its demo in `demos.parent`), mutual follows, a story
  each (a vibe of one of the demo's dummy tiles, or a note) and two
  messages. **They exist for that demo alone**: `_demo_apart` keeps a
  demo's family (`demo_family`) and everybody else apart both ways in
  `_reachable`, `_without_apart`, `_discoverable`, people search, follow
  and messages - a demo account finds, follows and messages nobody real,
  and nobody real sees a dummy. They are erased with their demo
  (`_erase_demo`) and never swept before it. They log no plays, so no
  crowd row counts them. "Pick up where you left off" holds one dummy
  thread per topic (`_demo_threads`); a tap is a Go Deeper, refused until
  the visitor has searched.
- **Erased by `erase_listener` at three moments**: the exit control
  (`POST /api/demo/exit`, the demo's own session and the PIN, counted like
  a password try), the next demo started or claimed on the same device,
  and a sweep of demos idle past `DEMO_IDLE_HOURS` (2; a session's
  `last_used` is written hourly, so one can go an hour early, never sooner than an hour after its last request). The
  episodes it wrote stay in the shared cache like any search's.
- **A demo session carries no admin right.** The exit returns to
  `/admin/demo`, which asks for the admin sign-in like every admin page.
  On one browser the admin cookie is still there, so a visitor could type
  the address and reach **every** admin page, not only this one: use the
  iPhone app, or a hand-off link opened on a second device, which have no
  admin cookie at all. The link's page claims only when its button is
  pressed, so a message app's preview cannot spend the code.
- **In a browser the demo is `/demo`, on its own cookie** *(§851, the
  owner 12.10, seeing the demo at `/app` on the laptop it was started
  from: "familiarize.net/app should be the full web version of the app ...
  make this page familiarize.net/demo")*. A demo's session is `fam_demo`,
  read only for the demo page's requests (`_wants_demo`: the page, a
  request its scripts mark `X-FAM-Demo`, or one the browser makes for it
  and names it as referrer); starting, claiming and ending a demo never
  write the browser's own `fam_session`, so `/app` is that browser's own
  account throughout. `/demo` without a demo goes to `/admin/demo`. **So
  the one-browser route is for the admin's own machine**: a visitor handed
  that browser can open `/app` and be the admin's account. At the table,
  use the iPhone app or a hand-off link on a second device.
- `/api/health` -> `demo` says how many exist.

Do not let a demo account become a way to hold a real one: it never gains
credentials, never leaves the sweep, and `_erase_demo` refuses any account
that is not marked.
