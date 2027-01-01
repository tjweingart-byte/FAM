# Open problems, in the order they hurt

> Moved verbatim from `CLAUDE.md` (2026-09-28, PROBLEMS.md §168). `CLAUDE.md`
> keeps one line per rule and loads every session; this file keeps the
> reasoning and history and is read on demand. Each rule starts at a
> `<!-- rule:ID -->` marker, and `CLAUDE.md` cites the same ID in brackets -
> `grep -n 'rule:ID' docs/claude/*.md` jumps to it.
> `tests/test_claude_md.py` fails if the two sets of IDs ever disagree.

## Open problems, in the order they hurt

<!-- rule:op-voice -->
> **Current (PROBLEMS.md §1010):** the owner, 31 December 2026: "Build it switched
> off", of Mistral for everybody. `MISTRAL_LISTENERS=1` (with `MISTRAL_API_KEY`)
> puts `mistral_voice.ListenerVoice` in the one production slot; off, everything
> below stands. On, the owner's ten Mistral voices (§1013; `MISTRAL_VOICES`
> replaces the list) are the bank every surface lists and draws
> from, its audio is kept and replayed under `mistral:` ids, and audio kept in
> the voice before is still played. FAM's own voice (`VOICE_BACKEND`) is then the
> spare: it reads the rest of an episode Mistral fails in, is never kept as
> Mistral's, and /admin says so; with neither, the episode stops and says so.
> **Told before switched**: `MISTRAL_NOTICE=1` changes /privacy and the AI notice
> and asks everybody again; the policy promises that. **Private searches and
> attached files go too** (the owner, §1014, 31 December 2026; previews may learn
> from what they are sent, and the notice says these are included);
> `MISTRAL_PRIVATE=0` keeps them with FAM's own voice, or refuses them in words
> once it is gone. Voicing ahead is paid by the word, so it has its own
> allowance (`MISTRAL_AHEAD_DOLLARS`, $2 of the $25 a day, which FAM and
> fam-worker share). **On since 31 December 2026** (the owner, in Render). **FAM's own
> voice is going** (§1015, the owner: "I am going to remove chatterbox now"):
> `VOICE_BACKEND=none` is no voice of FAM's own, so nothing asks RunPod and
> Mistral has no spare. Chatterbox's code stays, unused, as the way back.
> A line Mistral's filter refuses is left out and the episode goes on (§1020).
>
> **Current (PROBLEMS.md §1009):** the owner, 31 December 2026: "we want to go
> with mistral", and then "Swap Fish for Mistral" in what was built switched
> off. `mistral_voice.py`, and nothing else in the app, may ask Mistral: off
> unless `MISTRAL_VOICE=1`, and then only for the plays of an admin who chose it
> on /admin/voices. Nothing it says is kept or served to anybody else, private
> searches and attachments never go to it, a day's dollars are capped, and FAM's
> own voice reads on when it fails. The switch for listeners is §1010's. It waits for
> Mistral's written terms on the text it is sent (its models are previews), a
> listening test, and what listeners are told about who reads their words.
> FAM's own recordings are never sent to a service to be copied. This narrows
> §986 and §997 below by that one file.
>
> **Current (PROBLEMS.md §979):** 0.7 / 0.35 was measured against four other
> settings with takes a thought long: none steadier or livelier. It stays until
> the owner picks another by ear on /admin.
>
> **Current (PROBLEMS.md §997):** /admin/voices plays recordings of hosted
> voices beside FAM's own, at the owner's direction. The server is brought the
> recordings; it still never asks a hosted voice, and no listener hears one.
>
> **Current (PROBLEMS.md §986):** the owner, 22 December 2026: "Build the
> bake-off". Hosted voices may be asked in a **listening test only**
> (`tools/bakeoff/`, `docs/audio/BAKEOFF.md`). Everything below still governs
> what a listener hears: Chatterbox, or nothing and everything says so. The app
> may not import the test or hold a hosted voice's address
> (`tests/test_bakeoff_986.py`), and it refuses to run on a deployed service.
> Adopting one is a decision nobody has made.
>
> **Current (PROBLEMS.md §978):** two switches, both off, change how a take is
> seeded. `VOICE_SEED=episode` reads a whole episode from one seed (measured: no
> better). `VOICE_GATE=ahead|all` holds each take against its episode's others
> (`take_gate.py`) and reads a failing one again from another seed, twice at
> most, never at the cost of silence. Off, a chunk is seeded from voice + words
> as below.

1. **Voice quality — answered, and unheard.** **Chatterbox is the production
   voice and the only one.** Piper is gone: engine class, configuration,
   `piper-tts` dependency, `setup_voices.py` and the interim slot itself. It
   was removed rather than switched off because it reached listeners three ways
   nobody chose — `build_engine` fell through to it, `engine_for_voice` fell
   back to it, `list_voices` offered it whenever the production slot was empty
   — and an app that quietly sounds worse than intended is the failure this
   project has lost the most time to. A knob left behind is an invitation to
   turn it back on, and this one turned itself.
   There are now exactly two honest states: Chatterbox speaks, or nothing does
   and everything says so — `/api/health` reports `interim: true`,
   `build_engine` logs why Chatterbox was unavailable, `demo.sh` refuses to
   start quietly broken, and playback is a **placeholder tone**, not a lesser
   voice. A tone cannot be mistaken for FAM; a flat neural voice can.
   Hosted neural voices were not adopted: WellSaid was removed after **two
   episodes exhausted a month's quota** — a seat product used as an API, not a
   voice that was too expensive (PROBLEMS.md §61) — and per-character billing
   breaks the "audio is nearly free" premise the prefetch plan rests on
   (`VOICE_OPTIONS.md` has the arithmetic). Chatterbox has open weights and no
   quota, and clones a reference recording in the same shared per-user folder
   (`~/.fam/voices`, see `voice_store.py`) that Piper's models used, for the
   same reason: a new copy of the app must find it already there.
   *Nobody has heard a FAM episode in this voice.* The build container has no
   GPU, so `RUNPOD_PRODUCTION.md` is the procedure that closes that gap and
   `python verify_voice.py` is the check that says whether a given machine can
   speak at all. **That listening test is the next move.**
   > **Current (PROBLEMS.md §969, at the owner's direction; §635, §678-679,
   > §812, §854, §861):** the voice has been heard. Production speaks in
   > Chatterbox on RunPod (§651), and the owner has listened to episodes in
   > it - about thirty in two weeks by §635, none stopped early - and tuned
   > it by ear: the respellings (§678-679), the feeling (§812, then 0.7 /
   > 0.35 in §854), a preview's length (§861). What is still owed is a
   > recorded listening test: a set of episodes heard against a written
   > checklist, with the result kept. `verify_voice.py` still says whether a
   > machine can speak at all.
   > **Current:** the voice drifted between episodes and between sentences
   > *(§175, §176)*. Each chunk is now seeded from the voice and its words
   > (`CHATTERBOX_SEEDED`), the recording is prepared once per fingerprint,
   > workers report and are refused on `VOICE_REFERENCE_FINGERPRINT`,
   > `chatterbox-tts` is pinned, the bank refuses a recording that opens in
   > silence or is quiet (`tools/master_reference.py` fixes one), and
   > `python verify_voice.py --fingerprint` measures whether every chunk
   > sounds like the recording and like each other.
   > **Current (PROBLEMS.md §328, at the owner's direction):** the admin
   > page's upload no longer refuses a recording for opening in silence or
   > being quiet - `voice_bank.prepare_upload` trims and levels it with the
   > same function as `tools/master_reference.py` and the page says by how
   > much. A recording that passes as it is is kept byte for byte.
   **Hard names are respelled for the voice** *(§165, `pronunciation.py`)*:
   EI's brief and the writer's `<<SAY: Name = respelling>>` lines (written
   *before* the script) feed one lexicon in the voice bank's database, an
   admin fixes any name on /admin and is never overridden, and only the text
   handed to the voice changes - captions, cache and titles keep the real
   spelling. Unheard.
   > **Current (PROBLEMS.md §289, at the owner's direction: "Wikipedia is
   > very good with pronunciation and should help to correct pronunciations
   > that are already in the admin page and produce new ones"):** every name
   > a model adds is looked up on Wikipedia in the background
   > (`wiki_pronounce.py`, never on an episode's path) - the article's own
   > `{{respell}}`, else its IPA turned into a respelling, else Wikidata's
   > P898 - resolved by an exact Wikidata match only. Wikipedia ranks under
   > an admin and over the writer and the brief (`pronunciation.SOURCES`):
   > a model's guess it disagrees with is replaced; an admin's is only shown
   > beside it on /admin, which also checks the whole list on request.
   > **Current (PROBLEMS.md §324):** a template counts only when it
   > follows the name in the lead (`says_name` - "Count Dooku, also known
   > as Darth Tyranus (/tɪˈrænəs/)" is Tyranus's), and only when it says
   > the whole name, one word per word (`fits`); a reading near neither the
   > name's spelling nor the guess it would replace is only shown
   > (`resembles`); Wikipedia's own readings that fail these are withdrawn.
   > **Current (PROBLEMS.md §325):** every word is checked, not only
   > names: `hard_words.py` lists words in recent episodes outside the CMU
   > Pronouncing Dictionary (vendored data, BSD) and the lexicon, and
   > `voice_check.py` has the production voice say a word while a phoneme
   > recogniser on the same card hears it back (`"hear": true` on the wire,
   > never on an episode's chunks). Its verdict is a hint with the audio
   > beside it; nothing changes the lexicon by itself.
   > **Current (PROBLEMS.md §549, at the owner's direction):** the list goes
   > out to another reader and comes back as proposals
   > (`pronounce_review.py`): /admin downloads every respelling with
   > Wikipedia's reading and a sentence it was heard in, a fixed prompt goes
   > with it, and an uploaded reply **changes nothing** - each correction is
   > shown beside what it would replace and saved, as an admin's, only when
   > accepted. Never accept a whole file blind: an admin's respelling is never
   > replaced afterwards. `voiced` hands the voice no stress; "Hear 4 ways"
   > and `tools/stress_trial.py` compare four spellings by ear before it changes.
   > **Current (PROBLEMS.md §567, at the owner's direction):** words in
   > capitals are said as words when the CMU dictionary has them as one (from
   > four letters: NASCAR, NVIDIA) and spelled when it has them as their
   > letters' names or not at all (ESPN, UCLA); two or three letters are
   > spelled unless listed. The dictionary loads at boot in a thread and is
   > never waited for (`hard_words.peek`). A word goes to the voice in
   > ordinary case ("Nascar"; `WORD_CASE`), captions keep the capitals;
   > `SAID_AS` holds part-letter forms (USAID "U S Aid"). /admin's "Words in
   > capitals" box hears any word five ways.
   > **Current (PROBLEMS.md §576):** no dash reaches the voice as a hyphen:
   > a respelling's syllables are joined ("Sahgahpohlootehleh", a hyphen kept
   > only where joining makes a new sound), and a dash used as punctuation is
   > a comma (Chatterbox's `punc_norm` turned "won—again—on" into
   > "won-again-on").
   > **Current (PROBLEMS.md §663, the owner: "even with names as similar as
   > the country name 'Iran'"):** famous names no model lists and the CMU
   > dictionary holds - Iran, Iraq, Qatar, Niger, Kyiv, Xi, Venezuela, Caribbean - are seeded
   > (`pronunciation.SEED`, source `seed`, under an admin and over Wikipedia
   > and the models), written to the table once per process so /admin shows
   > and hears them. An admin's respelling replaces a seed; the seeds are
   > unheard.
   > **Current (PROBLEMS.md §664, the owner: "iran sounds weird"):** a
   > joined syllable's vowel-marking h was breathed ("Ihrahn" heard as
   > "eef-rahn") or said ("Kehahveh"); `_joined` drops it - doubling the
   > consonant after "ih"/"eh" ("Irrahn"), writing an unstressed "uh" as "a"
   > ("Abdulkareem"), keeping a hyphen before a vowel ("Ke-ahveh"). 395 of
   > the owner's 1,781 entries had it; unheard.
   > **Current (PROBLEMS.md §676-§677):** the whole list was audited; the
   > joining rules double only on a stressed syllable, glide between vowels,
   > and leave famous names plain (`pronunciation.PLAIN`). **How to write or
   > edit a pronunciation is the `pronunciation` skill**
   > (`.claude/skills/pronunciation/SKILL.md`) - read it first.
   > **Current (PROBLEMS.md §707, the owner: "it should not be able to
   > correct it itself, but should flag the word on the admin page so we can
   > hear and fix it ourselves"):** a respelling is **flagged, never fixed**
   > (`pronounce_flags.py`). Code, the heard-back comparison (respelled
   > against plain) and Hermione, the pronunciation agent, each say which
   > respellings are worth a listen and why; none of them writes the
   > lexicon. The admin's ear is the ruling: "Sounds right" retires every
   > flag on that respelling for good, "Sounds wrong" keeps it under /admin's
   > "Worth a listen" until it is edited or removed, and a flag, a read and
   > a verdict all belong to one (name, respelling). Verdicts are what
   > Hermione is shown and what the recogniser is measured against. Judge by
   > "In a sentence", never the word alone.
<!-- rule:voice-expression -->
> **Current (PROBLEMS.md §879, the owner 12.12: "random loud noises come up in the episodes somewhat consistently"):** two causes in two recordings. (1) The writer wrote **"Hmm."** as a sentence and the voice sang it: `script_generator.drop_sounds`, in `clean_for_speech`, drops a sentence that is only a sound (hmm, mm, uh, um, ah, oh, huh...) and cuts one leading a sentence ("Hmm, ..."); words ("No." "Wow." "Well,") and quotes stay. (2) A run-on note that **breaks and slides** escaped §856's unbroken 0.2 s run: `squeal.find` also takes a strict core of `CORE_SECONDS` grown through frames above the pitch line at `LOOSE` tonality, across breaks of `GAP_SECONDS`. Do not lower `TONAL` instead: a low voice's octave slips would read as notes.
> **Current (PROBLEMS.md §856, the owner 12.10: "the voice randomly makes a loud, high pitched noise. It doesn't show up in the script"):** at Lively the voice sometimes runs on past a sentence's words into half a second of one held vowel at twice its speaking pitch, clipping. `squeal.py` finds it (nearly pure tone, ≥1.7x the chunk's own pitch, ≥0.2 s); the worker takes that chunk again from a second seed and keeps the take without it, and when both sing silences the note (same length, nothing said in its place). `CHATTERBOX_SQUEAL_RETAKE=0` turns it off; `/health` counts `squeal_retakes` and `squeals_silenced`. Thresholds are from the owner's phone recordings, unmeasured on the worker's own output. Frequent catches are a reason to revisit §812 with the owner, not to loosen the check.
> **Current (PROBLEMS.md §854, the owner 12.10, after hearing "Your own" at 0.7 / 0.35 on the trial card: "We want to switch the chatterbox voice weighting to these values (0.7 and 0.35). The other one was just a little too excited"):** `tts.CHATTERBOX_GENERATION` is **0.7 / 0.35**, every episode, voice and category. Where §812 below says 0.75 / 0.3, that is history; "Lively" stays a step on the card, now one past today's, so `VOICE_REGISTER=lively` would again change something - it stays off. Heard once RunPod rebuilds the worker from `Main`.
> **Current (PROBLEMS.md §812, the owner 12.8, after hearing the trial card: "We want to change all voices in the app to the lively settings on chatterbox (exaggeration=0.75 and cfg=0.3)"):** `tts.CHATTERBOX_GENERATION` is **0.75 / 0.3** for every episode, every voice and every category, the grave ones included - lever 2 of `docs/voice_expression.md`, pulled. Where the text below says episodes are read at the neutral 0.5 / 0.5, that is history; the trial card keeps "The old neutral" as a step to hear beside today's. The register (`VOICE_REGISTER`) stays off: its "lively" step is now today's, so turning it on changes nothing. The worker holds the numbers, so it is heard once RunPod has rebuilt the worker from `Main`; respellings were tuned at 0.5 and want hearing again.
> **Current (PROBLEMS.md §792, the owner 12.7: "build this", on the per-episode lever):** an episode's **register** is chosen by a table in code (`voice_register.BRANCH_REGISTER`), never a model: sport and the entertainment nodes are lively, every other category is today's, and anything grave (`GRAVE_WORDS`, in the question, title, subject or any sentence) is today's from there to the end, never back. **Off until a setting has been heard** (`VOICE_REGISTER` empty; it names the trial step used for lively). Off, the voice is called exactly as before. Kept audio's key is unchanged on purpose: an episode is voiced once and kept whole, so a replay cannot mix two. A worker that ignores the field is noticed and the asking stops. Do not add a category to the table, or turn it on, before it has been listened to.
>
> **How much feeling the voice has (PROBLEMS.md §790, the owner 12.6: "a lot of the time it sounds pretty monotone and there's not enough excitement in the voices").** Every sentence is read at Chatterbox's neutral setting (`tts.CHATTERBOX_GENERATION`: exaggeration 0.5, cfg_weight 0.5), the delivery is copied from the first six seconds of each bank recording, and only `. , ? !` survive to the voice. /admin's **How much feeling** (Voice bank page; `expression_trial.py`, `/api/admin/voice/expression`) says a passage at today's setting and livelier ones, as written and rewritten for the voice, made as an episode is and kept nowhere. **It changes nothing a listener hears.** A trial may ask for exaggeration and cfg_weight only, inside `tts.GENERATION_BOUNDS`, refused rather than clamped; the worker echoes what it used, and one built before the trial is said to be. An episode's request carries no settings: the worker holds them, so adopting new ones is two numbers changed on purpose after listening, shipped to the worker, with the respellings heard again (`docs/voice_expression.md` is the procedure, lever by lever). The writer's half - `VOICE_SHAPE` (one format rule: a turn in its own sentence, short sentences where the piece turns, a question in the middle, a rare exclamation mark) and the candidate example `2-miracle-on-ice` - is **built and off until `tools/editor_eval.py --arms none,none_voice_note,none_voice` has measured it** (§629 is why). Unheard: there is no GPU where it was built.
<!-- rule:voice-text-is-words -->
> **Current (PROBLEMS.md §995):** `VOICE_SPEAKABLE_TEXT` is on by default since 2026-12-24, at the owner's word; both notes below apply to every episode voiced since. 0 is the way back.
> **Current (PROBLEMS.md §985):** the same switch, `VOICE_SPEAKABLE_TEXT=1`, also says right the figures the voice still misread: "$0.35", "Dec. 3", "$3-$4 billion", "a $4.2 billion deal", ".25 percent", an average, a minus sign, "#1", fractions, lap times, CO2, and six tickers as their companies. Each is a rule with its test in `spoken_text._still_misread`. The switch stays off until the owner has heard it. Do not add a ticker that is also a word or a name ("ALL", "CAR", "V").
> **Current (PROBLEMS.md §974):** with `VOICE_SPEAKABLE_TEXT=1` (off until the owner has heard it) one kind of sentence *is* dropped: a script's own part name typed as a sentence ("The angle."), because it is not the story. `pipeline._without_labels` does it once, where every new and kept sentence passes on its way to the voice, and records each. A team's record is read "five and nine". Everything else is still report only. What the voice was sent is kept with the audio (`cache.sent`).
>
**What reaches the voice is words** (PROBLEMS.md §925, from the owner's episode-quality plan, P2.2). After `speakable(respell())`, the text handed to Chatterbox should hold only letters, apostrophes, in-word hyphens, spaces and `. , ? !`; quotes and brackets are silent, and colons, semicolons and ellipses become pauses in Chatterbox's own `punc_norm`. Anything else - a digit, `=`, `°`, `€`, `+` - is a reading the voice guesses at. `spoken_text.residue` names those tokens and `pipeline._note_voice_residue` records one NOTICE, "voice text residue", once an episode, with the tokens and the question; /admin's **Symbols the voice was handed** lists them by episodes over two weeks. **Report only**: the chunk is voiced as it is, because dropping a sentence for a symbol costs more than the symbol. A token that recurs gets its own rule and test in `spoken_text.py` (the §925 gaps were found this way, by reproduction rather than by ear). Do not widen the allowed marks to quiet the report.
<!-- rule:op-voice-bank -->
> **Current (PROBLEMS.md §982):** a recording can be heard cloned on /admin
> before it is in the bank (`voice_bank.trying`): held for the one call, in no
> table, catalogue or draw, and refused without the same rights record.

> **Current (PROBLEMS.md §703, at the owner's direction, 11.27):** the original voice - the recording every worker is built with, shown as "Ian" - is **not part of the bank** ("That was the original voice and should no longer be a part of the app"). The bank is its stored voices only: nothing lists, offers or draws the original. No voice named means the **house voice** (`voice_bank.house_slug`, the bank's oldest), under whose name that audio is kept. The last voice cannot be removed; the built-in recording speaks only while the bank is empty. Wherever "the default voice" is written below, read the house voice.
> **Current (PROBLEMS.md §702, at the owner's direction, 11.27):** "the voice it was already made in" is asked of the episode the search will be *answered from*, not only its exact key: a reworded search served by a near match (`CACHE_VECTOR`) plays the voice the neighbour's audio is kept in (`app._served_keys`), and a cached episode with no audio kept is voiced in the voice beside its script (`voice_of`) before the listener's standing choice. Only a voice picked for that search (`voice_picked=1`) overrides it.
> **Current (PROBLEMS.md §693, at the owner's direction, 11.24):** the player has no Voice row, on the web or the iPhone ("You shouldn't even have the option to switch voices mid episode"). A pick there re-made the searched episode playing from its start. A voice is picked on the search page or in Settings, for the next search; wherever "or in the player" is written below, it is history. **And Length, 11.25** ("take length off the player too"): the Playback modal is Speed alone; `regenerateAtNewLength` and the iPhone's `lengthItems` are deleted, and a length picked on the search page is for the next search.
> **Current (PROBLEMS.md §447, at the owner's direction, 11.04):** every
> search whose voice was not picked *for that search* - left at the default
> or at the voice last picked - plays in the voice its audio is already kept
> in (`cache.audio_voices`), so it is a replay, not a second voicing; with
> nothing kept it is voiced in the standing choice. A voice picked on the
> search page or in the player since the last search (`voice_picked=1`, sent
> once) is honoured exactly, the default included. A pick in Settings is a
> standing choice, not a pick. This replaces §294's "any choice is honoured".
>
> **Current (PROBLEMS.md §333):** when the bank's voices change, every
> episode with no audio kept in any voice forgets its drawn voice and draws
> again from the new bank (`redeal_voices`, at boot and after /admin adds or
> removes one); a search's voice is a choice and is never re-dealt. A worker's reply names the recording it cloned
> (`voice_sha`): another recording is a failure, none named plays but is
> never kept under the voice's name and is put on /admin once.
>
> **Current (PROBLEMS.md §294, at the owner's direction):** a search by a
> listener who has **never picked a voice** is spoken in the voice the
> episode's audio is already kept in (`cache.audio_voices`, last played
> first), so it replays instead of being voiced again on the GPU; the
> default when nothing is kept. Any choice - the default included, kept as
> a row in `voice_bank.choices` - and any voice the request names other than
> the default is honoured exactly as before. An unreadable choice counts as
> a choice. The player's voice switch waits for the choice to be kept
> before it plays again.
>
2. ~~**Voice selection**~~ — *done, and a bank now* (§147). `voice_bank.py`
   keeps several cloned voices, each a recording plus its rights record, in
   the app's database; a worker without one is sent it once. **Only searchFAM
   picks a voice** - a chip on the search page and a row under Listening in
   Settings, kept per listener. Every other surface draws one from the bank
   per episode and keeps it beside the script, so replays hit kept audio.
   Note: voice is deliberately **not** part of the script cache key, because a
   voice changes the audio and not the words. Switching voice therefore reuses
   the cached script — measured at ~90 ms and zero API cost. The *audio* kept
   since §132 is keyed on the voice as well, so a new voice is voiced once and
   kept like any other.
<!-- rule:op-cold-open-gone -->
3. ~~**The cold-open → script gap**~~ — *dissolved, not fixed* (PROBLEMS.md
   §55). Two sessions went into making the opener cover the research wait, and
   heard on a real machine it was 3-5 seconds of contentless speech in front of
   a 30-45 second silence. Five does not cover forty-five, and the opener was
   prompted to state no facts, so what it did cover was worthless. **The whole
   feature is deleted** - not switched off - along with `tools/gap_probe.py`,
   which existed only to measure it. The interface now shows an honest wait
   that names what it is waiting for and counts the seconds.
<!-- rule:op-myfam -->
> **Current (PROBLEMS.md §998, the owner's screen reorganization):** both clients draw two of the five rails, Made for you and Trending, and ask for them by name: `/api/myfam?rails=from_history,world_trending`. A rail not asked for chooses no tiles (`topics.rails_wanted`): `missed` fills before Made for you, so hiding it on the client alone would have taken Made for you's tiles off the page. No `rails` is all five, which installed apps are still sent. The other three rankings are kept and nothing was deleted from them.
> **Current (PROBLEMS.md §837, the owner 12.9: "make it leave after 50% listened"):** "heard", for no repeats on every rail and View more (`EventStore.heard`, `topics.is_repeat`), is a finish or **half the episode** (`RAIL_HEARD_SHARE` 0.5, the real length once the player has it, else the minutes), never the tap a `play` records. Half is measured from the player's progress reports and held to the server's clock at `MAX_PLAYBACK_SPEED` (`half_heard`), kept in `rail_heard` with the play's tile id, and wiped and deleted with the log. Both clients mark a tile played at the same share (`RAIL_HEARD_SHARE`, `railHeardShare`) or at the end, never on the tap, so a tile started and left early stays where it was and one half heard leaves as you come back (§835). The taste model still reads every `play`; the crowd rows keep §433's threshold.
> **Current (PROBLEMS.md §803):** rails are eight with no View more (`rule:bank-for-guests`); Trending's continent-grouped View more is no longer reachable from a rail. `MAX_PER_FACET` is still two on Made for you (`rule:mfy-field-variety`); Trending's one-per-heading cap is topped back up from what it passed over, so eight places hold every heading.
> **Current (PROBLEMS.md §712):** GNews is now spent for Made for you in one place: the watcher asks it about followed subjects, under its own daily ceiling (`rule:watcher`). The live pool still never reads it, and Trending's edition is unchanged.
> **Current (PROBLEMS.md §669):** the friends rail's ending is a card while the listener follows fewer than three - who to follow and how far to go (`rule:find-friends`) - and the "Find new friends" pill from three on. It is still never strangers' episodes: the card offers people, not tiles.
> **Current (PROBLEMS.md §499, the owner's 11.3 packet):** one personal exception joins the heard story (§136): a story the listener said "Not interested" to (a tile's ⋯) is not offered to them on Trending or its View more. It removes that one story for that one listener and changes nothing else in the world row's order - no taste, fatigue or engagement reaches it.
> **Current (PROBLEMS.md §280):** API-Sports is removed; the live pool's sports source is BALLDONTLIE's sweep (`balldontlie_scores.make_signals`). Wherever the text below names API-Sports, read BALLDONTLIE.
4. **myFAM is finished, and the bank is no longer the whole of it**
   *(PROBLEMS.md §102, `stories.py`, `MYFAM.md`).* The page was four rankings
   of twenty-eight evergreen topics, and none of them could answer what a
   browse page is actually asked - *what should I hear about today*. There is
   now a second, **live** inventory beside the bank: a shared story pool built
   from four live sources (GDELT, Finnhub, Polymarket, API-Sports), refreshed
   in the background once for everybody.
   **A tile is a title and an angle; the script is written on the tap.** That
   is the whole cost argument: deciding an episode is worth writing costs one
   small model call per refresh window for the entire deployment, and only the
   stories that are *new* since the last window are composed. myFAM's four
   rails are now **Made for you / Trending / What FAM can't stop listening to
   / What your friends are listening to**, in that order - the crowd row that
   always has something in it above the one that is empty until somebody
   follows anybody.

   > **Current:** since §181 the crowd row is **"Most played episodes
   > today"** - total listens in the last **24 hours** - and a fixed
   > one-tile rail, "What users are searching", sits under Made for you and
   > opens Explore.
   **Every choosing rail runs one path** *(§136)*: taste, then the tiles
   whose script is already written first (`ready_first`, `READY_REACH` deep,
   never a filter), then **no repeats** against everything the listener has
   ever heard on any surface (`topics.is_repeat`). A heard evergreen tile is
   replaced by the next-best topic; a heard startup question may come back
   only as a different episode - a day later, and remade or unwritten. **A
   heard live story is never offered as itself on any rail, Trending
   included** (the owner's direction): it becomes a "what's new since you
   listened" follow-up if it is still being reported six hours on
   (`topics.trending_for`, applied to the pool before any rail sees it), and
   otherwise the next story takes its place. Trending's order is still
   popularity and country alone.
   **Trending is an edition now** *(§139, at the owner's direction)*: built
   at 05:00 and 17:00 Eastern from **GNews** (`trending_bank.py`,
   `gnews.py`), ten stories with their ten episodes written into the shared
   cache before anybody taps, **no fallback source**, and **never the
   live pool** - that is Made for you's, and GNews is never spent on it. A
   bank episode keeps for as long as its edition can be shown, which is the
   one place `cache.ttl_for` is overridden - see
   TRENDING.md, "The trending bank".
   **Made for you draws on both inventories** and Trending draws on neither
   of them since §139 - it was the live pool alone before, because answering "what is trending" with what FAM's listeners
   have already played would make it a laggier copy of the row below it. The
   two crowd rows lead with tiles whose script is already written - a sort and
   never a filter, since an expired cache would otherwise empty a row and call
   it a fact about what people are playing.
   **The three crowd rails hold cached episodes only** *(§141, at the owner's
   direction)*: "What FAM can't stop listening to" ranks by total listens
   (thirty days - **twenty-four hours since §181** - a finished listen counted once, by question so a search
   counts); the friends rail is what friends listened to *or created*
   (`scripts.author`); and "What you missed last week" is what other
   listeners played three to seven days ago that this one never heard, with
   no live-feed episode (Polymarket, Finnhub, API-Sports), nothing from the
   story pool or Trending, and no top-up.

   > **Current:** since §433 (`[heard-not-tapped]`) all three count only a
   > *heard* listen - 30 seconds, or 30% of a shorter episode, on the
   > server's clock, or a finish - never a bare `play`; the crowd row ranks
   > by people first, total listens as the tiebreak; and a friend's
   > creation counts only once that friend heard it.
   **"What your friends are listening to" now reads the follow graph.** It
   was co-listener overlap under a heading that said "your circle", on a card
   that said "people you follow" about strangers; `social.circle_of` is
   friends first, then anyone they follow, and an empty circle returns nothing
   rather than strangers. The overlap ranking still tops up the post-episode
   popup, where nothing claims those people are friends.
   **How hard to push a story and for how long is written down** rather than
   left implicit in a sort order - `DOMAIN_WEIGHT`, `DOMAIN_SHELF_LIFE` and a
   36-hour cooldown after expiry - and `first_seen` is the clock, so a story
   that keeps being reported does not get to be new again. Variety is capped
   twice, in the pool and in each rail, and the cap is **a cap on what is
   available and never a quota on what is not**: a listener with one interest
   still gets a full rail.
   Nothing live is configured by default, the same way `live_facts` and
   `trending` ship; `GDELT=1` is the one line that makes it live, and
   `python tools/stories_report.py` is what says a machine can actually reach
   the sources. Nothing here has made a real request from the build container.
<!-- rule:op-taste-vocab -->
> **Current (PROBLEMS.md §704, a tester's ask, "so you don't have to type in three boxes"):** "Where you are" is **one box** on the web and the iPhone, at sign-up and in Settings. Typing a town lists the places it could be (`GET /api/places/suggest`, `places.suggest`: the Open-Meteo catalogue `places.geocode` already asks, towns only, each answer kept a month by its typed letters, a ceiling of catalogue calls per account per day, the outlet registry when the catalogue cannot be asked); picking one fills the same `city`/`region`/`country` this rule describes, and the ranker still reads the city and the region and never the country. With nothing picked, what was typed is saved split on its commas - the box works with no list behind it, as on staging, where the catalogue is never asked.
> **Current (PROBLEMS.md §202):** weights moved again (see `mfy-field-variety`), interests are constant (`interests-constant`) and taste is a tree (`taste-tree`).
> **Current (PROBLEMS.md §187):** the weights are the owner's - search 2, play 1, finishing 2, skip -0.5, save 2, vibe 2.5 - so "share and vibe weigh the same" and "between a play and a completion" below are history. "The country is stored and never ranks" is narrowed: it never boosts, but it excludes minor-league games from other continents on Made for you (`mfy-field-variety`).

5. **The taste model is crude, and the vocabulary is no longer the ceiling.**
   *(§121. Four changes, in the order they were asked for, and the fourth is
   the one that removes a limit rather than tuning under it.)*
   **Three signals were being collected and thrown away.** `app.py` has
   recorded a `share` event since the messages feature shipped; `EVENT_KINDS`
   never listed the kind, so `EventStore.record` dropped every row with a
   warning nobody read. A **vibe** and a **save** were never written at all.
   All three are what somebody does about an episode *after* hearing it -
   arguably the strongest taste signal in the app - and none of them reached
   the ranker. They now sit between a play and a completion, and `share` and
   `vibe` weigh the same because a rule making either worth more would need a
   number nobody can tune.
   **The data for "will they tap it" already existed and nothing read it.**
   Every impression carries the listener, the tile, the rail and
   `ALGO_VERSION`; every play carries the listener and the tile. That is a
   click-through rate thirty days deep. `tools/ctr_report.py` prints it and
   `ENGAGEMENT_WEIGHT` uses it - **global per tile, never per listener**,
   because per (listener, tile) there is nothing to measure and per
   (listener, facet) is a noisier copy of `taste`. Bounded to [0.6, 1.5],
   shrunk so a new tile scores exactly 1.0, and applied to two rails only:
   `rank_most_played` must never have it or that row would be what everybody
   plays twice, and `rank_missed` would count one passing-over from two
   angles.
   **Location is stored and drives two things.** `preferences` gained
   `city`/`region`/`country` as free text validated against nothing - there
   is no list of the world's towns both complete and short enough to ship.
   Two mechanisms, deliberately separate: a listener's place joins
   `familiar_words`, so a story about their own town stops being damped by
   `BROAD_MATCH_PENALTY` for being a subject they never typed (living
   somewhere answers that question), and `LOCAL_BOOST` lifts a live story
   that names it. **The country is stored and never ranks** - boosting every
   US story for every US listener is a different global sort order wearing
   personalisation's name. The best use of it is the cold start:
   `startup.LOCAL_TOPIC` is a ninth question about their own town, offered to
   somebody we otherwise know nothing about, and it goes *through* the
   startup sort rather than jumping it so fatigue still reaches it.
   **And the vocabulary grows itself now** *(`categories.py`, `CATEGORIES=1`).*
   `TAG_WORDS` was thirty-seven hand-written keyword lists two levels deep,
   and it was the binding constraint rather than the scoring - `SUBTAG_WEIGHT`,
   `BROAD_MATCH_PENALTY` and `familiar_words` all exist to work around what it
   cannot say, and the last of those gives up on it entirely and reads the raw
   search text. `categories.db` is a tree with **no depth limit**, minted from
   what listeners search for, the live pool's own subjects, and what people
   type into the catalogue: `sports -> american football -> nfl -> cincinnati
   bengals` is four levels and `topics.tag_weight` scores the leaf 5.4x the
   root, because it is that much more specific a claim about an episode.
   `SUBTAG_WEIGHT` turns out to be that at one level and is now defined as it.
   Two halves, and the keyless one always runs: a phrase's parent is the facet
   its own sightings were tagged with, deepened by containment, and **a model
   places it properly** in one call per sweep for the whole deployment -
   which is the only way the levels *nobody typed* ("American Football",
   "NFL") exist at all. No key means a real, shallower tree and every node
   says so, which is `episode_intelligence`'s rule applied to a vocabulary.
   The failure worth knowing about, because it is not obvious and it made the
   first tree useless: **n-gram explosion.** Every sub-span of a phrase is
   seen by exactly the people who saw the phrase, so a listener threshold
   alone mints ten nodes for one four-word run - thirty-nine nodes from eight
   seeded queries, mostly "reserve interest rate" and "league title". Two
   filters took the same eight queries to four real subjects: a phrase must
   appear in **more than one wording**, because people ask about a subject
   several ways and about a fragment only one; and a phrase whose support is
   identical to a longer phrase containing it is the same subject with a word
   missing. `taste` re-reads an event's own text against the current tree
   while keeping its stored tags, so a node minted today makes last month's
   history legible instead of taking a month to be worth anything.
   `python tools/categories_report.py --tree --dry-run` is what says whether
   a deployment's vocabulary is full of subjects or full of noise, and it
   spends nothing. **Nothing here has been run against a real event log** -
   the seeds above are synthetic, and what the tree looks like on real
   searches is the first thing to look at.
   **And it no longer starts from nothing** *(§126, `category_seed.py`).*
   Everything about growing a vocabulary out of real searches was right
   except its first day: `MIN_LISTENERS` is three, so a deployment with no
   traffic has **no vocabulary at all** and ranks on the eight facets this
   module exists because of. 180 hand-written nodes, two levels under each
   facet, applied at boot and after a wipe. It buys two things - resolution
   in a listener's *profile* from their first search rather than their
   third, and the intermediate levels containment can never invent, so a
   phrase a placer sees lands under "american football" instead of under
   "sports". **A floor, never a ceiling**: the sweep is untouched, `mint`
   still adds what nobody declared, a re-seed never reparents what a model
   has since moved and never refreshes `last_seen` on a node it did not add
   (which would make the whole tree immortal), and a seeded node claims zero
   listeners because `MIN_LISTENERS` is the spam control and inflating it
   would be lying about the one number that decides what gets in. `prune`
   exempts it: `NODE_TTL` asks whether an *observation* went quiet, and on
   the deployment a seed exists for every leaf of it looks stale by
   construction.
   **And the join that was missing** - `topics.topic_tags`. The tree could
   already see "college football" in a tile's question and `_affinity` read
   the tile's hand-written tuple, so a listener whose whole history was
   college football scored the bank's college-football tile *below* its golf
   tile. A tile is now scored as though somebody had typed onto it every tag
   the tree finds in its query - the same treatment a subtag already gets,
   numerator and denominator both - which is what makes a vocabulary visible
   on a browse page at all. A tile the tree says nothing about comes back as
   the identical tuple, so an empty tree ranks exactly as it did before any
   of this existed. Memoised on the tree's generation, because §122.
   **And `_is_broad_match` is the same join a second time**, which is the
   half that is easy to miss: `BROAD_MATCH_PENALTY` decided "specific" by
   looking for a subtag in the declared tuple, so a live story about college
   football was still cut to 0.3 for a listener whose profile says `college
   football` - by the mechanism that exists *because* the vocabulary could
   not say it, at the moment it could. `_is_specific` is now read by both
   that and `tag_weight`, and a test says they agree. **`diversify`
   deliberately keeps the declared tags**: it caps tiles per *heading*, and
   `facet_of` returns an unknown tag unchanged, so a category would arrive
   as a facet of its own and the variety cap would stop binding.
   **And §122 is what happened when the work was checked rather than
   re-read.** Four defects, three of them §121's own, none visible to any
   test in the suite, all four found by running the thing at a realistic
   size: `storage_doctor` did not list the new store (and the guard that
   should have caught it compared one hand-written list to another, which is
   §107's finding made inside the test enforcing it); the sweep's
   subsumption pass was 91 *seconds* on a full window, inside a
   `create_task`, so once an hour every request on that worker stopped;
   `taste` cost 134ms on the browse path because a property was re-splitting
   a phrase a million times; and the fix for the second made a latent race in
   `reload` reachable. All fixed, and three tests now assert a **bound**
   rather than a result, because nothing about correctness says how big the
   input gets. The lesson is §52's in a different register: a test that never
   runs at production scale is inspecting rather than verifying.

<!-- rule:op-empty-deployment -->
> **Current (PROBLEMS.md §168):** Since §134 only Made for you is topped up (`RAIL_MINIMUM`); "the first two are then topped up" below is stale.

5a. **What a deployment with nothing in it shows** *(§124, measured on an
   emptied database rather than reasoned about).* Signed out with an empty
   log, `taste_source` is `startup` and the first rail is §116's
   time-anchored starter set under the heading **Start here**; Trending,
   "What you missed last week" and the friends rail *choose* nothing and have
   their own sentences, and Explore says "Nothing here yet". **Since §127 the
   first two are then topped up to `RAIL_MINIMUM`** at the owner's direction,
   so on screen only the friends rail is empty. Once there is
   listening, `taste_source` becomes `taste` and the rail is "Made for you",
   ranked. **The switch is on having a profile, not on being signed in** -
   §116's decision, not an oversight: a brand-new account has nothing to
   personalise on, so it gets the prior too, and one play retires it.
   The one row that over-claimed on a blank slate was
   **"What FAM can't stop listening to"**, which filled from the bank when
   nothing had been played ("a stable slice beats an empty section, and beats
   a random one"). §124 left it alone and said reversing a documented
   decision belonged in a change about that decision; **§125 is that change,
   at the owner's direction.** The row holds plays and nothing else now, an
   unplayed row is empty and says so, and `tools/seed_demo.py` is what fills
   it for a demo - the same bargain Explore already makes.

<!-- rule:home-playlists -->
> **Current (PROBLEMS.md §1048, the owner, on seeing it: "That is good, make the heading font smaller and the tiles all shrunk down a little"; then "add a what your friends are listening to as one of the top 8 things that redirects them to the explore page that has that"):** a tile is **46 tall, not 52**, its name 12. Under **All** the playlists are followed by **What your friends are listening to** and then three categories, four beside an odd number of playlists. The iPhone has the same grid.
> **Current (PROBLEMS.md §1046, the same plan's Phase 3):** the grid is shared: under **All**, four categories follow the playlists, five beside an odd number of them so there is no hole, and a third chip, **Categories**, holds up to eight and then **Explore** (`rule:your-categories`). What this entry says of the playlists stands.
> **Current (PROBLEMS.md §1045, the owner's landing page plan, after comparing the page with Spotify's home: "Two obvious things are the gaps and the size of the playlist tiles"):** on the web the four are **small tiles** (floor 52, the picture 52 square at the left, the name beside it) in a grid under a row of chips. **All** is the same four, picked the same way; **Playlists** holds up to eight, the ones past the four newest made first, then **See all playlists**, which is only there. The "Your playlists" heading is gone and **the date is at the right of the chips**. The chip is held in the page, never kept: All on every open. "A tile opens, never plays" and "no Create tile after one to three" stand. The iPhone has it since §1048; categories joined it in §1046.
> **Current (PROBLEMS.md §1026, the owner's December packet: "Add today's date", then "just to the right of 'playlists'"):** the heading says today beside it, "Your playlists  Tuesday December 29", by the device's clock; it turns at midnight and on coming back. The tiles say no date.
> **Current (PROBLEMS.md §1021, the owner: "Remove 'create playlist' from the daily fam page"):** one to three playlists are drawn alone on both clients; no Create playlist tile follows them. Somebody with none still gets "Create your first playlist". New playlists are made in myFAM.
- **Your playlists lead DailyFAM** *(PROBLEMS.md §998, the owner's screen reorganization, answers of
  2026-12-24.)* Under the friends' stories and above every rail, both clients
  show four of the listener's playlists, two by two: the picture the playlist
  has everywhere (its cover, else today's lead picture, else its colour under
  the folder) and its name, two lines at most. **A tile opens the playlist's
  page; it never starts it.** "See all playlists" at the top right opens
  myFAM's Playlists.
  - **Which four** ("count plays and use how recently they made it as the
    backup weight if 4 haven't been played"): most played by this listener in
    the last 30 days, the one played latest ahead on a tie, then the unplayed
    by the newest made. The server decides (`MixStore.top_for_user`) and sends
    each playlist's place (`/api/mixes` `top`, 1 to 4), so the phone and the
    web show the same four.
  - **One listen is one play.** The apps report a play at every episode of a
    playlist, so plays of it within an hour of each other
    (`mixes.PLAY_GAP`) are one row of `mix_plays`; without that a playlist of
    seven topics would beat one of two played three times as often. Plays are
    the listener's own, in a joint playlist too. A playlist played before
    counting began has its `played_at`, read as one play.
  - **Never an empty slot dressed as a playlist.** One to three playlists are
    followed by one Create playlist tile; none is one full-width "Create your
    first playlist"; loading is the rails' own placeholder blocks; a failure
    says so and a tap asks again, with the title and See all still there. A
    guest's Create playlist opens the sign-up gate.
  - It is a section, not a rail: "no new rails, ever" (`rule:mfy-topics`)
    stands.

<!-- rule:pick-up-rail -->
> **Current (PROBLEMS.md §1003, the owner: "Yes, add them", asked whether an unfinished episode begun in Explore should be in Recently listened):** `/api/history` with no surface adds the places kept in `progress` that no history row holds (`SavedStore.left_unlisted`), as surface `explore`, shown as "Explore & more" under All. **Only while unfinished**: §142's decision that nothing heard in Explore is kept still stands, so `note_listen` refuses `explore` as before and a finished one leaves no row. It covers Search DailyFAM's episodes too, which are played the same way. A place pins its episode for two weeks (`progress_write`).
> **Current (PROBLEMS.md §998, the owner's screen reorganization: "You should be able to listen to the episodes you didnt finish in the recently listened episodes in YourFAM"):** Pick up is off DailyFAM on both clients. A row of the listening history (`/api/history` `seconds`, `duration`) says how much is left of an unfinished episode, and a tap carries on from there, by the episode's id. yourFAM has a **Recently listened** row that opens it, above Listening | Rankings; it was only behind Settings. A position is kept up to **85% heard** (`SavedStore.FINISHED_FRACTION`, what counts as finished everywhere else), not 60%, for as long as the history shows the episode. `/api/godeeper` still answers installed apps under the 60% and one-day rules below. The Go Deeper prompts of finished episodes, the other half of Pick up, have no place on the new page.
> **Current (PROBLEMS.md §824, the owner 12.8.26: "just have the title, not the descriptive sentences"):** a card is its title and its time; `summary` is still sent, never drawn.
> **Current (PROBLEMS.md §734, the owner 12.1.26: "it doesn't let you continue the episode you were listening to. It simply creates a new episode"):** a part-heard row keeps which episode it was (`progress.episode`, else the latest `history` row's), and its card replays that episode by id where it was left (`?episode=`, `askIfGone`), never writing one.
- **"Pick up where you left off" is a day, and under 60%** *(PROBLEMS.md
  §174, the 9.29 packet, at the owner's direction: "If more than 60% of the
  episode is finished, then don't display it in Pick up where you left off.
  Additionally, only display an episode there for no more than 24 hours.")*
  Its two sources are unchanged - episodes started and not finished, and the
  Go Deeper prompt of an episode finished - but both now come from the last
  24 hours (`app.GO_DEEPER_WINDOW_SECONDS`, a week before), and a part-heard
  episode more than `SavedStore.RESUME_MAX_FRACTION` through is finished: its
  position is deleted on write and never returned on read, which covers rows
  written before the rule. "Through" is measured against the episode's real
  length when the player has all of it (`/api/progress` `duration`), because
  the requested minutes are a ceiling and an episode that ran short would
  otherwise never reach 60%. A tile leaves after a day and the next one that
  qualifies takes its place; nothing tops the section up.

<!-- rule:no-not-interested -->
> **Current (PROBLEMS.md §641, the owner's motion pick remove-tile: B):** the tile still leaves the page at once (it folds away and the rest close in), but the line under it offers **Undo for five seconds** and `not_interested` is recorded only when that line goes without it - its time is up, another line replaces it, or the page is hidden. A tile waiting on its Undo is kept off redraws (`notInterestedPending`). Pick up's X works the same way: the dismiss is sent when its Undo line goes, and the section is not asked for again after it.
> **Current (PROBLEMS.md §499, the owner's 11.3 packet, reversing §171 for one place):** a DailyFAM tile's ⋯ menu ends in **Not interested**. It records `topics.NOT_INTERESTED` (`not_interested`, weight -1.5, three skips deep) with the tile's id and question; `EventStore.not_interested` reads every such choice and `not_wanted` keeps that tile - by id or by question, and a crowd rail's `ep-…` tile by its recorded id - off every rail, beside "no repeats" in `build_feed` and `build_section`; off Trending and its View more (the same personal exception as a heard story, §136 - nothing else of the listener reaches Trending's order); and off the post-episode grid (`rank_next_up`, its last-resort fill included), which starts its first tile by itself. The client also drops it from `railTiles`, so "See all" does not draw it again. It teaches no familiar word and mints no subject. The tile leaves the page at once; a guest's choice is dropped like every guest event (§127). Still no button on the card, and `hide` stays retired: its old rows are not revived, since they were choices made under a control that was then withdrawn.
- **There is no "not interested"** *(PROBLEMS.md §171, at the owner's
  direction: "This button and function should not be a feature. The
  algorithm should work naturally to put episodes the user is interested
  in").* The card button, `notInterested()` and `EventStore.hidden` are gone;
  `hide` is no longer an event kind, so a new one is refused. Rows written
  while it was one stay in the table and are read by nothing that ranks
  (`for_user` skips them). What a listener does not want is shown the way
  everything else is: skips, plays never made, and impression fatigue. Do
  not add a dismiss-a-tile control back to any surface without asking. (Go
  Deeper's X, which closes a suggested follow-up, is a different thing and
  stays.)

  > **Current (PROBLEMS.md §195, the 10.2 packet):** Explore's
  > "Interested?" row is not this. Its ✕ records a `skip` - the signal
  > leaving an episode early already sends - and deals the next card; its ✓
  > records a `pick`. Neither hides anything or excludes a tile, and no
  > event kind was added.

<!-- rule:mfy-field-variety -->
> **Current (PROBLEMS.md §499):** a ninth weight, `not_interested` -1.5 (three skips), from a tile's ⋯ menu - see `no-not-interested`.
> **Current (PROBLEMS.md §202):** the weights are search 1.5, play 1, finish 1.5, skip -0.5, pick 2.2, share 2, save 2, vibe 2.5, and adding to a mix (`mix_add`) 2.

- **Made for you: subjects are filed by field, variety never gives way, no
  far minor league, markets on a money taste** *(PROBLEMS.md §187, at the
  owner's direction, after one search about a flight to Israel filled the
  rail with Middle East sport).* A search is filed under the fields it is
  about (`TAG_WORDS` travel/places/sports, `_names_a_sport`, seeded leagues
  and Middle East subjects). A subject vouches for a live story only in its
  own field: `topic_tags` adds tree matches inside the tile's declared
  headings only, `_is_broad_match` reads `_in_field`, a sports signal is
  filed under sport alone and a market move as `money/markets/stock market`.
  `familiar_words` files each word under its event's fields; a word from an
  unplaceable event vouches anywhere but sport; place words everywhere; a
  semantic near-match only in a field the listener has taste for. A game
  outside `MAJOR_LEAGUES` on another continent than the listener's is never
  offered unless they follow a subject on it (`_far_minor_league`; unknown
  continent = none). `diversify(strict=True)` and a capped top-up hold the
  rail (and its View more) to `MAX_PER_FACET` per heading. A market move is
  on subject for any positive `money` taste (`_follows_markets`), and the
  rail ranks every story the pool holds (`made_for_you_candidates`), not
  only what the shared cap shows.

<!-- rule:mfy-chosen-only -->
> **Current (PROBLEMS.md §1055, the owner: "Steer Made for you"):** "the interests the user has selected in their bio" includes every interest ticked in Edit profile, all twelve, not only the five their profile shows (`rule:op-profile-hub`). Nothing read off their listening is ticked for them.
> **Current (PROBLEMS.md §894, the owner's 12.13.26 packet II: "Every time I've opened the app today, these have been the episodes that have been displayed. I haven't clicked on them ... Develop some way of the app, knowing when to recommend new episodes if the person isn't clicking on them when they open the app for a new time"):** §747's removal also reaches **earlier opens today**: a tile Made for you showed at least `PASSED_OVER_GAP` (30 min) ago today and never played is left off (`build_feed(skipped=...)`, from `EventStore.passed_over(ordered=True)`). Unlike an earlier day's, it is a soft removal: when nothing new is left to reach the rail's floor, these come back, the one shown longest ago first, rather than a short rail. Still a removal or a rotation, never a reason to bring a tile in.
> **Current (PROBLEMS.md §847, the owner 12.10: "it can be filled with dummy episodes title and thumbnails on the topic if need be"):** for a table demo's dummy account only (`rule:table-demo`), the rail is handed tiles of its own for each typed topic (`topics.demo_topics` through `build_feed(own_tiles=...)`): `interest_topics`' tile and two more angles, ordinary tiles that write on a tap. `INTEREST_TILES_ON_RAIL` stays off for every real listener (§720), and a test pins that.
> **Current (PROBLEMS.md §747, the owner: "I didn't listen to these episodes yesterday, don't recommend them to me again today"):** a tile Made for you showed on an earlier day of the listener's clock, within `PASSED_OVER_DAYS` (7), and never played (`EventStore.passed_over`) is left off that rail, ranked or topped up. A removal like no repeats - it never brings a tile in.
- **Made for you is ranked on the topics a listener chose, and on nothing
  else** *(PROBLEMS.md §705, the owner 11.30: "Right now it is influenced by
  a lot different things (what you've listened to, vibed, etc) and not
  enough by the interests you choose. This should be entirely determined by
  the interests the user has selected in their bio, and not by any other
  source")*. `topics.chosen_taste(interests)` is the rail's whole input:
  `taste` over no events, and a `FamiliarWords` holding only the followed
  names. `build_feed` and `build_section` (View more) hand
  `rank_from_history`, `lead_with_interests` and the top-up exactly that.
  **Off this rail**: every `EVENT_WEIGHT` signal (search, play, finish,
  skip, pick, share, save, vibe, mix add, and `not_interested` as a
  weight), the words of what they searched or played (`familiar_words`),
  where they live (`LOCAL_BOOST`, place words), the crowd's tap rate
  (`engagement`), the fitted order (`learned_rank`) and the meaning match
  (`taste_vectors`). **Still applied**, because they remove or rotate a
  tile and never bring one in: no repeats (`is_repeat`), a tile waved off
  with Not interested, fatigue for a tile shown and never taken,
  `ready_first`, freshness, the variety cap, `_far_minor_league`. **Nothing
  chosen is the cold start**, whatever has been played: `cold` is "no
  chosen profile and no composed tile", so that listener's rail is headed
  **Start here** and ordered by the prior (which still leads with their
  town's question) - never "Made for you" over an order their listening
  made. This narrows `rule:mfy-field-variety` (its weights no longer reach
  this rail; its field, variety and far-league rules stand),
  `rule:op-taste-scoring` (`familiar_words`, the semantic near-match and
  place no longer vouch for a live story here - a followed subject or name
  does), `rule:dec-embedding` (the semantic term and `learned_rank` reach
  the post-episode grid only) and `rule:op-empty-deployment` ("one play
  retires it" - a chosen topic does, a play does not). The listening
  profile is unchanged everywhere else: What you missed, Explore New, the
  post-episode grid, mix recommendations, the profile's ranked interests.
  Do not let a signal back onto this rail without asking.

<!-- rule:watcher -->
> **Current (PROBLEMS.md §1022, the owner 12.29.26, over "Why the Lakers traded Anthony Davis to Warriors" - Washington traded him; the owner: "Build team matching fix"):** a spec's people are a model's **memory**, so a person's name only *finds* a story; something current must **tie** it to the subject (`watch._prove`, kept on the event as `matched`): enough outlets' headlines naming the subject itself (`name`), else BALLDONTLIE's player list having them on that team (`roster: ...`; asked only about somebody a headline just named, once a day, `ROSTER_PER_PASS` a pass), else - a coach, an executive, anybody the list does not hold or could not be asked about - a headline or an article's own description naming the subject (`article`). **A player the league lists on another team, which the coverage names, is not theirs**, whatever one "former" headline says; the list goes back to 1946 and does not say who still plays, so another team nobody names is a coach's old one and settles nothing. Nothing tied is not judged, not remembered, and counted (`untied` in the pass's report). **A tile names no team its headlines and descriptions do not** (`_only_what_was_said`, `episode_logos.unsupported_teams`, code): the direction is dropped, the question is asked in the leading headline's words, a title makes no tile. The question is never pinned to somebody only remembered. A model's list is made again after `SPEC_LIFE_SECONDS` (30 days), from the code's names. The judge and the list's prompt are told the date and that their memory is out of date; `former` (there only as the past) is a no. An event keeps the headlines it was judged on. A told story from before this whose title does not name its subject is dropped once. The cost, accepted: a true story whose coverage never names the team, about somebody the list does not hold, is not told.
> **Current (PROBLEMS.md §848, the owner 12.10: "We need to limit GNews use for anything outside of trending, there should be enough for trending everyday"):** the watcher's GNews ceiling is no longer beside Trending's, it is **inside the day's `GNEWS_DAILY_REQUESTS`, after `GNEWS_TRENDING_RESERVE`** (80: three editions). `watch._ceiling` is the lesser of `WATCH_GNEWS_DAILY` and `trending_bank.gnews_room_outside()` (the allowance less Trending's reserve, or less what Trending has spent where that is more), so on a short day the watcher is refused and Trending never is; Trending's own limit is the allowance less what the others spent (`gnews_trending_limit`). Every other asker's ledger line is listed in `trending_bank.GNEWS_OUTSIDE` - a new one adds its line there, and a test pins the watcher's. A refused watcher says so in its own words, not Trending's. A table demo's topics are never watched (`rule:table-demo`). This reverses §712's "its own ledger line beside the Trending bank's".
> **Current (PROBLEMS.md §716, the branch reviewed):** "watched" (`watch.alive`) is stricter than the text below says: a subject is checked only when the copy was read **or a service answered about it** inside the longest gap between looks, and never while one of its stories is unjudged (past the pass's ceiling, in an unanswered batch, or left out of the judge's answer - which is skipped, not kept as a no). Stories are told apart on what their headlines say **besides the subject's name** (`watch._split`). Looks go longest-waiting first, an even share of the day a pass. Quiet topics are left out of today's order, the cover, the counts, the daily reminder, prefetch and a non-owner's copy of a mix; an event's title is set after `_mix_today`. Only let-in accounts' topics are watched.
> **Current (PROBLEMS.md §715, the owner 11.30: "A follower should hear about smaller moves in their own companies, but should be more clearly alerted about larger moves in the same companies"):** a followed company has two bars of its own. A move of `WATCH_MOVE_PERCENT` (1.5; never above the page's `STORIES_MARKET_MOVE_PERCENT`, 3) is a story **for its followers only** - filed `story_sources.FOLLOWED_ONLY`, which `topics._follows_markets` refuses, so it reaches a rail by naming what they follow and never by a money taste. Every followed company's story carries Tiingo's figure beside its title (`move_line`: "Up 2.1% today"). A move of `WATCH_BIG_MOVE_PERCENT` (6) says "Big move · up 7.5% today" there and, with `PUSH_MOVES`, is told to its followers' phones (`push_stories.note_moves`, kind `move`, under the "breaking" switch): once a company a day, written before it is told, and only within `FRESH_SECONDS` of the sweep that saw it - a notification held by quiet hours is dropped rather than say "today" tomorrow.
> **Current (PROBLEMS.md §714, the owner 11.30: "Tiingo should be able to support market episodes though"):** Tiingo's prices do what its news could not. A followed subject the spec calls an organisation is looked up once in Tiingo's listing search (`watch.resolve_listings`, five a pass; only a row named for the subject or carrying it as the ticker is taken, `rule:live-facts`; "nothing listed" is believed a week), and its ticker joins the markets sweep's one request (`watch.listings` -> `story_sources.TiingoSignals.watchlist`, at most `WATCH_LISTINGS` 40, most followed first). A move past the sweep's threshold is a market story titled with the name the listener follows, so it leads their rail (`followed_name`). A pass that could only look up tickers marks nothing "checked": no playlist goes quiet on it.
> **Current (PROBLEMS.md §713, the owner 11.30: "Tiingo does not have news, just ticker prices"):** the Tiingo look described in the next note is removed, with its two settings. The watcher asks GNews and the web search, and reads the copy.
> **Current (PROBLEMS.md §712, the owner 11.30: "we can definitely utilize GNEWS to fuel more of the dailyfam stories, on top of that Perplexity, Parallel, and Tiingo news should be used to fuel the headlines and directions for these stories"):** step 2 also **asks** (`watch.looks`): GNews `search` for each subject's name, most followed first; Tiingo's news for a subject in money, business or technology or one the spec calls an organisation; and Perplexity and Parallel, taking turns, only for a subject nothing else found anything about. Each has its own requests-a-day ceiling (`WATCH_GNEWS_DAILY` 600, `WATCH_TIINGO_DAILY` 500, `WATCH_SEARCH_DAILY` 100; 0 never asks), its own ledger line beside the Trending bank's, an even share a pass, and a gap before one subject is asked about again (3, 2 and 8 hours). What comes back is headlines, read by the same `_about`, clustering and judge as the copy's; an undated page is never new; a headline is never evidence. A name that may not leave (`sendable`) is asked of nobody. A Tiingo endpoint the plan refuses is not asked again that day. The watcher no longer needs `GDELT=1`: a pass runs while it can read the copy or ask at least one service. This narrows `rule:op-myfam` ("GNews is never spent on" Made for you) and `rule:sweep-on-demand` (these are asked on a clock, for what is followed, whoever is looking) for the watcher only.
- **The watcher: news about what somebody follows, found as it emerges**
  *(PROBLEMS.md §706, the owner's board of 11.30: "Is it something that runs
  in the background and knows when new, relevant information emerges ...
  This is how it should work and it's not", with Cal Football and its head
  coach's firing as the example; and of playlists, "random house fire with
  zero relevance to anyone ... if there is no relevance, then there is no
  value"; then, of the six steps proposed, "do 1, 2, 3, 5, 6")*. `watch.py`:
  1. **A spec per subject, once, shared** - its names from the tree in code
     (`code_spec`), plus one small model call for the people it turns on and
     the look-alikes to leave out (`enrich`).
  2. **Detect, free**: every `WATCH_SECONDS` each spec is matched against the
     last `WATCH_WINDOW_HOURS` of headlines in the GDELT copy
     (`ExportStore.naming` - a local read, `rule:gdelt-exports`) and the
     matches clustered; a story needs `WATCH_MIN_OUTLETS` outlets.
  3. **Judge, one call a pass**: code first - the subject is in the
     *headline* (`_about`), and the story was neither told nor turned down
     before (`same_story` over a week) - then the model: about, matters, new,
     and the tile's title, direction and question. **A no makes nothing; a
     judge that cannot be asked makes nothing and remembers nothing**, and
     says so on /api/health (`watch`) and in the pipeline's errors.
  4. *Not built, on purpose*: nothing is written ahead for the rail. An
     event is a title and a direction (`rule:rails-edition`'s note).
  5. **Place**: `topics.watched_events` / `lead_with_events` put a chosen
     subject's events first on Made for you and its View more, with "Because
     you follow X", in place of that subject's standing tile; a heard one
     returns only as "what's new since" once the story kept being reported
     (`trending_for`, on the event's `last_seen`). A playlist item following
     the subject plays the event's own question (`daily_edition.prompt_for`)
     - the key the rail's tile computes, so one script serves both - and an
     active playlist's is written ahead when the event appears
     (`app._watch_made`).
  6. **Quiet says so**: a watched subject with nothing new carries `quiet`
     and `quiet_since` on its playlist row, is drawn "Nothing new since
     Tuesday", is not played and is not written by the edition.
  **It never subtracts availability**: quiet needs a watcher that is
  demonstrably working for that subject (`watch.alive`: checked within two
  and a half intervals, judgeable, last model call answered); anything less
  and the item is its daily episode exactly as before, as it is for a typed
  question, a bank episode or a whole heading. **A name only a listener
  typed reaches a model only when somebody following it said yes**
  (`app._watch_subjects`' `sendable`; `rule:app-review-safety`); FAM's own
  vocabulary is FAM's. **A title says what the outlets' headlines say
  happened** - the board's "Cal fires Tosh Lupoi after 1 year" - which
  narrows `rule:tile-title-angle` ("a signal is never a result") for these
  tiles only; `stories._safe` still refuses the words of a score or result,
  and the episode is researched on the tap like any other. Off on staging
  (`spend_guard.FORCED`), in demo mode, without `GDELT=1`, and with
  `WATCH=0`. The standing tile ("X: What's New This Week") stays for a
  subject with no event. Not on the iPhone yet: an older client plays a
  quiet item's daily words on the tap.

<!-- rule:mfy-topics -->
> **Current (PROBLEMS.md §895, the owner 12.14.26, over "Auburn Tigers face Alabama State Hornets", a college basketball game shown to a Lakers follower: "This happens most consistently with ncaa sports. Because the team names are the same for different sports, investigate potential solutions to this"; the owner chose fixes 1 and 2):** (1) **a game is tagged within its own league**: a BALLDONTLIE card's tags are the sports tags inside the branch of the league its provider names (`balldontlie_scores.game_tags`, `topics.league_node`, `within_league`), and a game's question read against the tree adds no sports tag outside its declared league (`topic_tags`, `game_leagues`) - a nickname the tree files under another league ("hornets" under the Charlotte Hornets) is a coincidence of words. (2) **The check reads the story, not the misfiling**: `wrong_sport`'s evidence never counts the checked tag's own branch (`_story_evidence`), and **a game at the other level is neither theirs nor next door** (`wrong_level`: a pro subject - under the NBA, WNBA, NFL, MLB or NHL - is never offered a college game, `level_of`); games only, since a news story may name a college and a pro side at once. `off_subject` is both, read by `misfiled_for` and `_kin_tag`.
> **Current (PROBLEMS.md §886, the owner's 12.13.26 packet, over a Florida Gulf Coast Eagles basketball game shown to a Philadelphia Eagles follower: "This is not closely enough related. Also, remove the 'because you follow' line", and "I no longer want 'Follow ____?' popups to be anywhere in the app"):** (a) **a story filed under a followed subject but played in another sport is neither theirs nor next door** (`topics.wrong_sport`, `misfiled_for`): the subject's sport (`sport_of`: the tree's sport node above it, else its name) must be among the story's own, read from its other tags; a bare "football" (soccer in the tree, but in every American football question) never outvotes American football; a story or subject with no sport is untouched. (b) No card draws "Because you follow" - `related` is no longer sent and neither client draws it; the filler's words stay. (c) **"Listening may ask" is withdrawn**: `follow_ask` is always `{}` (`topics.FOLLOW_ASKS`, False); `listening_suggestion` is kept behind the switch.
> **Current (PROBLEMS.md §824, the owner 12.8.26: "A because you listened should only be directly adjacent, and a users interests should have priority over the because you listened episodes"):** at most `RELATED_MAX` (2) tiles from the subject next door, after every tile of their own (`related_last`); the floor's filler takes the rest. A story filed under a followed subject itself (`own_subject_tags`) is never next door and never capped. A school's side ("Cal Football", `_college_side`) is followed by its name, and its subject next door is its college sport alone (`ChosenSubject.near`) - never the tree's `football`, which is soccer.
> **Current (PROBLEMS.md §811, the owner 12.8: "Don't have it say 'Because you follow...' on each tile. Only have it display that when it recommends a topic/episode you don't follow"):** item 3's labels are redrawn by both clients: a tile of a topic they follow (`why`) shows no line - `why` is still sent, never drawn; a tile from the subject next door (`related`) reads "Because you follow X" in place of "Related to X"; the filler's words are unchanged.
> **Current (PROBLEMS.md §747, the owner: "If I go on the app more than once and don't click this stop recommending it"):** the "Follow X?" card is drawn on at most two visits (a page load, or coming back after half an hour away: `FOLLOW_ASK_VISITS`, `followAskVisits`); on the third it is put away as a "Not now", on the device, and never asked again.
> **Current (PROBLEMS.md §734, the owner 12.1.26, over a "More Netflix" row: "Do not add new rails at all ever. The rails are already established"):** the "More X" rows below are off whatever a client asks (`topics.SUBJECT_SHELVES`, False); neither client asks for them. The page's rails are fixed - a change that would add one is the owner's to make.
- **Made for you stays inside the topics somebody chose, and says so**
  *(PROBLEMS.md §713, the owner 11.30: "Make sure that made for you is
  accurately placing episodes within topics (if there is no cal football, it
  should be able to go to another football story rather than a generic
  episode). Have story priority ordered effectively based on someone's
  interests", and, choosing from the list of ideas: the "Follow X?" prompt
  from listening, the top-up under a different label, and shelves per
  topic)*. Four things:
  1. **The subject next door before anything generic.** `topics.chosen_kin`
     is each chosen subject's own tags and the one subject above them - Cal
     Football is football, the Celtics the NBA, college football American
     football - never a root heading, and **one step and no further**
     (§155's Division II fixture reached an Eagles listener through
     "American football"; it still cannot). `rank_from_history(kin=)` no
     longer turns such a live story away as "off subject" (`_kin_tag`);
     never a `minor_league` fixture, and `_far_minor_league` stands. It is
     scored like any tile, so the nearer subject ranks first. The ranking
     keeps the variety cap; what the cap took off comes back in the top-up
     ahead of every generic tile (`kin_spare`, `theirs`) - more of what they
     follow beats a tile chosen for nobody, and a second interest keeps its
     place. **This narrows §155** ("a live story is offered only when it
     names something they follow") for a chosen subject's nearest heading.
  2. **The order**: the watcher's events; stories that say a chosen name;
     the chosen subject's standing tile; everything the chosen profile
     ranks (nearest subject first); the subject next door the cap held
     back; and only then the generic top-up. Interests are dealt one at a
     time in the order they were chosen.
  3. **A card says why it is there.** `why` ("Because you follow X") as
     before; `related` ("Related to X") for a story from the subject next
     door; `filler` (`FILLER_LABEL`) for a tile that only filled the floor -
     never on the cold start, which is headed Start here.
     > **Current:** `FILLER_LABEL` is empty (§910, the owner 12.14.26:
     > "Take out the 'More to explore' it cuts off the descriptive
     > sentence"); the field is still sent so installed apps draw nothing.
     A tile under a heading they chose carries none: it is theirs.
  4. **A row per topic**: `subject_shelves` gives each chosen subject, in
     order, a section "More X" (`key` `shelf-...`, `shelf: true`) of what
     the page does not already show - its events, stories that name it,
     stories next door - when there are `SHELF_MINIMUM` (2), for at most
     `SHELF_COUNT` (3) subjects. Sent only when asked (`/api/myfam?shelves=1`,
     which the web client sends), so an installed client gets the sections
     it was built for; a shelf has no View more.
  And **listening may ask, never rank**: `listening_suggestion` names the
  one unfollowed subject heard in `FOLLOW_ASK_PLAYS` (3) different episodes
  inside `HALF_LIFE` - a team named, else the deepest tree subject, never a
  heading - as `follow_ask` on the page; the client asks "Follow X?" with
  the same card a search uses (`rule:follow-topics`), one question at a
  time, "Not now" remembered. `rule:mfy-chosen-only` is unchanged by it.
  Not on the iPhone yet.

<!-- rule:team-registry -->
**What a team is lives in `team_registry.py`, once** (PROBLEMS.md §1025,
Phase 1 of the team identity plan, the owner 12.31.26: "move on to the next
phase"). Every team has a `team_id` naming its league and itself
("ncaaf-california"); a school's three sides are three teams of one club. It
is read from the tables that already held teams (`category_seed`,
`college_conferences`, `followable_teams`): add a team there, never in a new
list. An id is never reused or dropped (`team_ids.json`, tested); a team that
changes its name keeps its id through `KEPT_IDS`. Which names several teams
share is derived (`Registry.shared`, `docs/team-names-shared.md`), never
listed by hand. `mentions` says every team a name may mean and never picks
one: `team_resolver.py` does (§1028, the owner 12.31.26: "merged, start
Phase 2"). **It decides on evidence, never on which team is better known**:
rules in code take candidates away, a name with more than one left stays
`ambiguous`, and a school whose sport is not said is known as the school and
no more, never assumed the men's side. "Draft" is not evidence of either
level. A model's expansion of a name (the brief's "Chicago Bears" for
"Bears") is a guess: kept as `leaning`, never used. It runs on the request,
then on the headlines the episode is written from for what was open, makes
no call, and is kept with its reasons beside the script (`scripts.teams`).
`tools/team_resolution_report.py` says how much is left open. **Nothing after
it decides again** (§1029, the owner 12.31.26: "start the next phase"): the
brief, the searches, the article screen, the writer, the script's first
mention, the title and the category all ask `team_identity.py`, and a new
stage does too. It acts only on look-alikes - a team that shares a nickname
with one of the episode's - never on an opponent. A script's first mention of
a team says the city or school: asked of the writer, made so in code
(`Namer`, which adds a name and removes nothing). The picture follows the
episode's one category (rule:one-category), so that is what is corrected. **The
finished script is read once more before it is kept** (§1030, `team_gate.py`,
the owner 12.31.26: "Then start with phase 4"): one that names a look-alike
and never its own team, says words only the other level has, or settles an
open name its material never settles is rewritten once ahead of the tap, and
still wrong is not kept, a tap's included. A composed tile is held to the
teams its own headlines name before it is shown. **An
open name is searched as the listener said it**: searching for the famous
team would find it, and its headlines would then settle the name. **A typed
question is asked about first** (§1032, `team_follows.py`, the owner 12.31.26:
"then move to phase 5"): "Which one do you mean?", in code, only where two
teams FAM offers anybody have the name ("Lakers" is Mercyhurst's too and is
not asked). Exactly one of them followed is taken unasked, through the
episode's `reading` - never silently in the shared script. **A follow is
stored as its words and read as a `team_id`** (`team_follows.ids`), never kept
twice; the scores row goes by the id. A follow that is only a shared nickname
keeps working and is asked about once, in Settings' Topics you follow and
nowhere else (§886: no follow popups). **Episodes kept before all this are put
through the same checks by hand** (§1033, `tools/team_backfill.py`, the owner
12.31.26: "Start Phase 6"): a list first, done only when its SHA-256 is given.
A look-alike's category moves; a script about a look-alike is retired, and
still replays for whoever heard it, saved it or was sent it (rule:heard-is-kept).

<!-- rule:taste-tree -->
> **Current (PROBLEMS.md §1024, the owner 12.31.26, over "Cal QB Plans Transfer Portal Entry" wearing the Chicago Bears: "Yes, build Phase 0.5"):** **a nickname several teams share is never another name for one of them either, whoever loaded it.** §895 exempted the owner's reviewed tree, which held 66 ("bears" for `chicago bears`); that exemption is gone for aliases. They stay on disk, are not read (`CategoryStore.unread_aliases`), and setting one is refused with the reason. **A school's side is read before anything inside its name** (`college_conferences.school_spans`): "California Golden Bears" is neither the Chicago Bears nor the state - it is the school's own node, else `college sports`. The same two rules hold in the vocabulary, the clash table and the scoreboard's `teams_named`. In a sports question a nickname alone that a college shares is a tie (sports), unless its league is named or the mix's subject is that league. "Quarterback" decides nothing between the NFL and a college. The owner's reviewed *nodes* are still exempt.
> **Current (PROBLEMS.md §895, the owner 12.14.26, over a college basketball game filed under the NBA because a grown "hornets" node sat under the Charlotte Hornets: "Because the team names are the same for different sports, investigate potential solutions to this"; the owner chose this as fix 3):** **a nickname several teams share is never a node alone** (`category_seed.shared_nicknames`: "tigers", "hornets", "wildcats", "bulldogs"). Derived, never listed by hand: every known team's nickname - the four major leagues', the WNBA's, the power conferences' mascots - counted, kept where two teams share it or it is also an everyday subject (`followable_teams.EVERYDAY`). Like §513, a grown node that is only one is refused at mint and left out of the tree as read (`categories._silenced`; the row stays, `silenced()` and `categories_report.py --alone` list it); its school or city with it ("alabama state hornets") is a team and stays; the seed's and the owner's nodes are exempt. Nor is one ever an alias (the owner 12.14.26: "Remove bruins and oilers from the seed aliases"; a test holds `ALIASES` off the list).
> **Current (PROBLEMS.md §511, the owner 11.9):** an everyday word that is a subject only inside a phrase is **never a node on its own** (`category_seed.NEVER_ALONE`: `lead` and, §512, thirty-seven more - a word a headline uses every day whose subject senses sit on different facets): never minted alone, and a one-word node already grown under it never matches (`CategoryStore.match`), so a deployed tree needs no migration. **§513, the owner 11.9: nor is any grown phrase holding one** ("world record", "power grid", "lead poisoning" - "not important categories to have"): refused at mint and left out of the tree as read (`CategoryStore.reload`; no match, no `get`, not offered by `category_near`), the row kept on disk so taking a word off the list restores them; the seed's own phrases ("super bowl", "world cup", "stock market", "supreme court"; §514 adds "nfl draft", "trade deadline", "salary cap"; §515 "world cup qualifiers", "power outage"; §516 "power grid", "world record"; §517 "nfl trade rumors") and its aliases are exempt, by name - a phrase worth keeping is seeded. `tools/categories_report.py --alone` lists the one-word nodes a deployment grew and every phrase the check leaves out.
> **Current (PROBLEMS.md §507, the owner 11.9):** a node may also be matched by **another name** (`category_seed.ALIASES`: "lakers", "pga tour", "senate"), answered as the node with its ancestry and never a node itself. The rule for teams holds for aliases: a short name only where it means nothing but the team or subject - no "kings", "eagles", "spurs", "packers", "governor", "shutdown", and no initials another field owns ("atp", "ucl", "mls", "midterms") - and a test holds the everyday phrases out.
- **Taste is a subject tree** *(PROBLEMS.md §202, at the owner's direction:
  "If I consistently listen to content about the Cincinnati Bengals, that
  should be under [sports, american football, bengals] ... relate that to the
  sport of football as a whole. It should prioritize the more specific
  subtopics")*. `topics.tag_shares`: an event's most specific tags take its
  whole weight, each heading above `ANCESTOR_SHARE` per level; `taste_tree`
  draws it and `/api/profile` serves it. Scoring keeps `tag_weight`'s
  specificity, so the specific story wins when one exists. The four major
  North American leagues' teams are seeded under their leagues so one fan's
  team is a subject from the first search - a nickname alone only where it
  means nothing else, and no seed for a team whose name is also weather,
  nature, a place or the news (`category_seed.LEFT_TO_GROW`), because a node
  matches any text holding all its words and the deepest match wins.

<!-- rule:chosen-subjects -->
> **Current (PROBLEMS.md §746, the owner 12.3: "do both"):** a follow is also read as a team by a nickname that names one team and no everyday word (`followable_teams.follow_nicknames`: "Celtics", "Cowboys"; never "Heat" or "Eagles"), and clubs, WNBA teams and every college are teams (`followable_teams.known`). Following only: tile matching keeps §739's strict names.
> **Current (PROBLEMS.md §739):** a team is read by its full name, by a short name that means nothing but it (`category_seed.team_short_names`: `ALIASES`' teams and the nicknames seeded alone), or either after a city's initials ("LA Lakers") - never "Kings", "Heat" or "Jazz". A followed team is matched on tiles by those short names too.
> **Current (PROBLEMS.md §720, the owner 11.29: "This is NOT the solution to displaying the topics people are interested in ... This should not be the way to do it on 'made for you' or 'myFAM playlists'"):** the composed tiles ("X: What's New This Week") are off Made for you and its View more (`topics.INTEREST_TILES_ON_RAIL`, False). A chosen subject reaches the rail only as what is held about it - the watcher's events, stories naming it, the subject next door (`rule:mfy-topics`) - then the floor's filler. `interest_topics` is still composed: it decides `cold` (a listener who chose something is never Start here) and an installed client's old `int-` id still plays. The first mix ("My topics") follows each subject by its name, so its daily prompt is today's episode of it, never "what is the latest news on X this week".
- **What a listener chose reaches Made for you, whatever they chose**
  *(PROBLEMS.md §695, the owner 11.26, relaying a first-week listener: "He's
  a diehard Boston sports fan and hasn't gotten a single Boston sports
  episode recommended for him ... This section should feel very personalized
  as soon as someone opens the app"; then "investigate how this bug works
  with all topics")*. "Boston sports" reached `taste` as no tags, so the
  rail was the Start here set; so did 94 of 208 plausible typed interests,
  and 19 of the 73 listed ones were a bare heading. Now:
  `topics.chosen_subjects` reads every chosen interest as subjects - a city
  with "sports"/"teams" is its major-league teams (`category_seed.teams_of`,
  `HOME_OF`, `METRO`), one the tree leaves out (`LEFT_TO_GROW`) included, by
  full name only and never as a node. A tile that **says a chosen subject in
  order** (`followed_names`, `FamiliarWords.names`) is on subject in any
  field and scored `FOLLOWED_NAME_AFFINITY`. Every chosen subject has a
  composed tile (`interest_topics`: a title and a question built in code as
  `local_startup_topic` is, no model, no digits, researched on the tap,
  cached under the question for everyone who chose it, back after
  `REMAKE_AFTER` like a startup question). `lead_with_interests` puts real
  stories naming a chosen subject first (≤`MAX_PER_FACET` per name), then
  composed tiles - the whole rail before a first play, `INTEREST_LEAD` (2)
  after, never one damped under `INTEREST_LEAD_DAMP` - and the top-up reads
  the rest before anything generic. **This narrows two rules for chosen
  subjects only**: the variety cap never drops one (`diversify(keep=)`, so
  four Boston games are four tiles; everything unchosen is still capped),
  and they stand ahead of `ready_first`. A whole heading names no subject.
  A listener's own composed tile is a served tile (`_served_tile_query`).

<!-- rule:follow-topics -->
> **Current (PROBLEMS.md §920, the owner 12.16.26, a plan with an audit of 152 schools; "Go with recommendations"):** College Football and College Basketball are one **College Sports** circle (`college_sports.py`, the `college` block in `/api/follow/tree`; the old circles stay in the tree for installed clients and `college.replaces` names them). Schools sit under conference headings; a school's (+) opens its own sports and follows nothing by itself; a follow is (school, sport) as the topic "Alabama softball"; all 366 Division I schools stay (the 214 outside the audit offer football and basketball). Old follows migrate at boot, idempotently: a school's full name to its football and men's basketball, the league names to the national follows. A circle without a logo shows initials.
> **Current (PROBLEMS.md §901, the owner 12.14.26: "It doesn't seem like we have every college sports team within the app right now. For all college sports, it should be broken down by conference when you are looking through any sport. For example, San Diego State is not in the app right now"):** College Football and College Basketball open to **every Division I school** (`college_conferences`: 2026-27 membership, 365 basketball schools in 32 conferences, the 138 FBS schools and the FCS), **a heading per conference** - the SEC, Big Ten, Big 12 and ACC first (then the Big East in basketball, the FBS before the FCS in football), the rest A to Z, each conference's schools A to Z (`conference`, `conference_rank` on each side). A school's conference is the sport's: Notre Dame is an FBS independent and ACC in basketball, Gonzaga has no football row. The team search (§769) lists every school with its conference per chip (`conferences`; `conference` kept for installed clients), offers every conference as a filter, and under a college chip with none picked lists the schools conference by conference. A school is one team by any of its names (`college_conferences.canonical`: "San Diego St Aztecs" is the "San Diego State Aztecs" followed), and a school whose name alone is an everyday word ("Army", "Liberty") is never followed by that word. **`power_conferences` stays the rail's gate**: who anybody is *offered* is unchanged; who can be *followed* is every school. The power four's schools are read from it, never copied.
> **Current (PROBLEMS.md §894, the owner's 12.13.26 packet II: "There's no way to pick the team/school within each category. The leagues displayed here shouldn't be either you click it or you don't... they should be you click it and it shows the teams in that category", and "all of the teams in that league (in alphabetical order, with the teams logo on the left)"):** on the Sports tab every **league** circle opens, on the web and the iPhone, whether or not the tree holds its teams: its own row on top (to follow every game of it), then its sides A to Z, **one row each with the logo on the left** - this replaces §822's three-column grid on the opened page. `/api/follow/tree` lists the sides the tree does not hold (`followable_teams.dress_follow_tree`): the WNBA's and the soccer leagues' from `SEEDED` and the provider's catalogue, the power-conference schools for college football and basketball, and `PICKER_SEEDED` for MLS, Formula One, IndyCar, NASCAR, the IPL, the EuroLeague and UFC's divisions (picker-only: never read as a fixture's side). A sport is still never followed whole (§841).
> **Current (PROBLEMS.md §886, the owner's 12.13.26 packet: "Remove this recommended popup entirely. I no longer want 'Follow ____?' popups to be anywhere in the app"):** "Follow this?" after a search is gone: `/api/follow/suggest` answers `{"topic": ""}` while `topics.FOLLOW_ASKS` is False, so installed iPhones draw nothing too; the web card and its code are removed and the iPhone no longer draws `FollowAskCard`. Following from the topics step, Settings, the live cards and `POST /api/follow` is unchanged. The "Because you follow X" line is gone with it (`rule:mfy-topics`).
> **Current (PROBLEMS.md §720, the owner 11.29: "Is it displayed on DailyFAM or myFAM? Can we display live scores? ... can we display stocks that they choose to follow? And then if they click on the score or stock, then it goes into an episode about it"):** `/api/follow/preview` is `topics.follow_preview` - the watcher's events and live stories naming a chosen subject, empty when nothing is held ("Stories about what you follow show up here as they happen."). The strip above the rails (the first tab, shown as DailyFAM) draws each game as a score card - `teams[].card`, read back off `live_line` by `balldontlie_scores.score_card`; a live score older than `topics.SCORE_CARD_MAX_AGE` (30 min) is withheld - and each followed company the watcher resolved a ticker for (`watch.symbol_for`) with the markets sweep's price (`quotes`, `topics.followed_quotes`, only while `live_sources.usable_sweep`). A price card plays the held market story about the company, else `quote_query` under a `quote-<SYMBOL>` id `_served_tile_query` answers from the listener's own subjects. The iPhone draws games only until its build (PARITY.md).
> **Current (PROBLEMS.md §700, iOS build 13):** all of this is on the iPhone as well - the two-page step (`InterestsView`), the preview row, "Follow this?", "Because you follow X", "Your teams" and the first mix - function for function after the web; the differences are in `ios/FAM/PARITY.md`'s row.
- **"What topics do you want to follow", and following from inside the
  app** *(PROBLEMS.md §696, the owner 11.26, choosing from the ten designs:
  "We like the flow of number 3 and the instant creation of the made for you
  sections shown in number 7 ... the second screen should act as a dropdown
  that displays larger subtopics ... then teams drop down that they can type
  into or select ... reword this to be like 'what topics do you want to
  follow' rather than it seeming like people entering what their interests
  are", then of the six further ideas: "we want to implement all of
  them")*. The step is two pages on `screen-intro`: the eight headings as
  the listener names them (`topics.FOLLOW_WORLDS`), then one section per
  chosen heading whose chips are the tree's subjects under it; a subject's
  first tap follows it and opens a drawer of everything beneath it (its own
  subjects, then theirs - leagues, then teams, the `LEFT_TO_GROW` ones by
  name) with a box that narrows them or follows what is typed. The search
  box above both pages finds across all of it and follows anything typed.
  `/api/follow/tree` is built from the category tree (`topics.follow_tree`),
  so it grows with it; a followed label is stored as the topic and read
  back by `follow_node`. **This supersedes the A to Z list** (§142, §170)
  and the 73-entry catalogue on this screen; `/api/preferences` still
  serves the catalogue for installed clients. The wording is *follow* on
  the step and its Settings row ("Topics you follow"); a profile's line is
  still labelled Interests. **The Made for you row is drawn as topics are
  chosen** (`/api/follow/preview` = `topics.interest_topics`, the rail's own
  tiles - never a mock-up). **Inside the app**: after a search that is not
  private, `/api/follow/suggest` names the one subject worth following - a
  team or the deepest tree subject the words name, else the brief's own
  `Brief.subject` (`live_captions.publish_subject`, served by `/api/next`
  while the track lives, never stored) when it is a short name - and
  DailyFAM asks "Follow X?" until answered; "Not now" is remembered on the
  device; `POST /api/follow` adds one topic. Never a guest, never one
  already followed, no model call. **On the page**: a Made-for-you card
  that is there for a followed topic carries `why` and draws "Because you
  follow X" on a line of its own above the hook, which stays the episode's
  (`rule:card-hook-startup`); `team_scores` reports every held game naming
  a followed major-league team as a strip above the rails - whatever a
  rail took or was heard, empty when none is held, never a made-up line.
  **A first mix**: finishing the step makes the chosen subjects a mix,
  "My topics" (`/api/follow/mix`), once and only for a listener with no mix
  - the one mix made for a listener rather than by them
  (`rule:mix-made-by-naming`). **Public, as every new mix is - but for
  followers only while its owner is in private mode** *(§697, the owner:
  "make my topics public (but only visible to someone who follows if
  someone is on private mode in settings)")*: it is marked
  `mixes.FROM_FOLLOWS` in `source_id`, and `app._mix_shown_to` hides that
  one mix from anybody who does not follow a private-mode owner - on their
  profile, in mix search, by its id, as a copy, a card or a play - as a mix
  that does not exist. It fails closed (`private_among`). Every other
  public mix of a private listener is as public as it was
  (`rule:private-mode`: "public mixes stay"). A suspended account's is made
  private; its subjects are written ahead as any saved
  mix's are, inside the existing ahead budget. **The daily reminder** names
  the first followed subject an active mix holds ("Boston Celtics: your
  myFAM is ready", `push.message_for(followed=)`), else says what it did.
  Not built: the native iOS step (`ios/FAM/PARITY.md`).

<!-- rule:interests-constant -->
- **Chosen interests never fade** *(PROBLEMS.md §202, at the owner's
  direction: "A person's selected interests SHOULD NOT fade in weight at any
  point in time ... the only part that they have intentional influence
  over. Make interests chosen at sign-up much more weighted")*. Added after
  normalisation at `INTEREST_WEIGHT` (2.0, twice the strongest listening),
  never decayed, never lowered by a skip; facets and named subjects
  (`preferences.topics`) both count, through the tree; two interests on one
  heading take the larger. This reverses "a starting position that real
  listening outvotes" (§121 and before).

<!-- rule:op-taste-scoring -->
> **Current (PROBLEMS.md §836):** non-search episodes are still *keyed* at `BROWSE_MINUTES` (1.5), but their length is decided by their material, 45-135 s (`rule:content-driven-length`).
> **Current (PROBLEMS.md §764):** impressions are kept 14 days
> (`IMPRESSION_KEEP_DAYS`; it was 30), so fatigue, the engagement table and
> the learned order read 14 days, and a tile shown twice in one
> `FATIGUE_BUCKET` hour is written once - it was always counted once.
> **Current (PROBLEMS.md §363, the owner 10.31):** View more and its Refresh deal **sixteen** (`topics.VIEW_MORE_PAGE`, `SECTION_PAGE`), not eight. Where the text says eight, read sixteen.

> **Current (PROBLEMS.md §305, the owner 10.23):** `BROWSE_MINUTES` is **one** - myFAM, DailyFAM, the Trending and DailyFAM editions, the startup write-ahead and prefetch all write and play one-minute episodes. Search and Go Deeper still offer 1-5. Where the text below says two, read one.

> **Current (PROBLEMS.md §332, the owner 10.28):** `BROWSE_MINUTES` is **a minute and a half** (1.5) - one felt too short, two too long. Every surface above writes and plays 1.5-minute episodes; lengths are held to the half minute (`config.as_minutes`). Where the text above or below says one or two, read 1.5.
> **Current (PROBLEMS.md §286, the owner 10.16):** Made for you's View more opens on the rail's own tiles (the client holds them), and everything it deals after them - the rest of the first page and every Refresh - is an episode already written (`cycle=cached`); when none is left it says "You're all caught up" with a way back to the top, never the first eight again. Every other rail still deals eight and wraps (§165).
5b. **The taste model is crude, and less crude than it was.**
   *(§114 sharpened the scoring itself, which nothing before it had touched.
   Three changes, all in `topics.py`. `_affinity` was **blind to subtags** -
   `sports` and `sports-drama` counted the same, so the resolution §80 added
   to the *vocabulary* was being thrown away by the *ranking*; `SUBTAG_WEIGHT`
   is the other half of that change. `RELEVANCE_FLOOR` replaces `> 0` in
   `rank_from_history`, which every tile sharing one barely-touched facet
   cleared, so "Made for you" was very nearly the bank, sorted, under a
   heading claiming it had been chosen. And `BROAD_MATCH_PENALTY` answers the
   case the vocabulary **cannot express**: there is no tag for the NFL and
   none for college football, both are `sports`, and no weighting
   distinguishes them. What is knowable without inventing a vocabulary is
   whether this listener has ever *said* the words on the tile -
   `familiar_words` reads their own searches and plays out of the event log -
   so a live story matching only a whole facet, on a subject they have never
   been near, is damped. It damps and never excludes, and only live stories:
   a rule would empty a new listener's rail in the name of relevance, and the
   bank's twenty-eight subjects are broad on purpose.)*
   *(**Reversed by §155, at the owner's direction: it excludes now.** One
   Eagles question still put *Wofford vs Mercer* and a Division II fixture on
   Made for you - the 0.3 cut cleared the floor, the floor's top-up put back
   what the ranking dropped, and `football` counted as both "specific" (a
   depth-1 seed node) and "familiar" (a word they typed). A live story is
   offered only when it names something they follow: a subtag or a category
   at least two levels deep (`SUBJECT_DEPTH`), a word they used that is not a
   field's own name, their place, or a near paraphrase
   (`SEMANTIC_NEAR_COSINE`). The floor since §127 is what makes excluding
   safe - it tops up from evergreen tiles, never from the live pool.)*
   *(**Superseded by §147**: there is no length control on myFAM any more -
   every episode that is not a search is `BROWSE_MINUTES`, two. What follows
   is the history.)* *(Two things on the surface changed in §95. The header's right-hand slot is
   now an **episode-length control of its own**, deliberately separate from the
   search player's: the length you want for a question you have just typed and
   the length you want for a tile you are scrolling past are different
   appetites, and one shared number meant setting either silently reset the
   other. And each rail ends in a chevron only while there is something left
   to scroll - at the end it becomes **View more**, which opens the whole of
   that section. That screen is the same ranking at full length, with the
   tiles whose script is already written marked and sorted to the front; it
   generates nothing, because the rail was showing six of something that
   already had twenty-eight. *Since §165 it shows eight at a time, and
   Refresh deals the next eight of that ranking not yet shown, starting
   again from the top when they run out.*)*
   `topics.py` ranks a *shared* bank of ~28 topics **four** ways (history /
   exploration / co-listener / trending) from an append-only event log. Tags
   still come from keyword matching, not a classifier - but there are now
   **two levels** of them (PROBLEMS.md §80), and that was the binding
   constraint rather than the scoring. Eight tags over twenty-eight topics
   gave the bank twenty distinct signatures, so a listener with one facet of
   history got three *identically* scored candidates and a grid ordered by
   `topic.id`. Twenty-nine subtags under the same eight facets take the bank
   to 27 distinct signatures. **The eight facets are unchanged and are still
   the only pickable vocabulary** - the intro picker is built from
   `TAG_LABELS`, and the resolution is for the ranker, not for the listener.
   **There is no language picker** *(§100).* It was the first run's second
   page, was never wired to generation, and its only honest companion was a
   note saying so - a question in front of the product that answers to nothing
   is worse than no question. The *field* stays: still stored, still accepted
   on `/api/preferences`, still validated against `preferences.LANGUAGES`,
   because that is what per-language generation reads on the day it exists and
   dropping a column is a migration with no benefit. What went is the screen.
   A subtag always carries its facet, so nothing that matched before matches
   less. Anything a listener *reads* goes through `facets_only`.
   **There is no wheel any more** *(§142, at the owner's direction).* §99
   drew the first run as six facet discs orbiting a "View more" hub, §100
   fixed their labels tilting, and §107 made the Settings copy a reflection of
   what the listener chose. All of it is deleted - the orbit, `syncWheelPhase`,
   the separate catalogue screen behind the hub. **The interests page is the
   long list itself**, on the first run and from Settings: search it, tick
   what you like, add anything typed. Facets chosen on the old wheel are still
   stored and are shown as removable pills above the list rather than kept or
   dropped in silence. From Settings it is an editor: Save keeps, the X puts
   back what was there (`introSnapshot`). `popular_facets` still orders the
   facets `/api/preferences` serves, and `my_facets` is still served as
   `interests_yours`; nothing draws either today.
   **And what somebody chose is stored now, which it was not.** Adding a
   catalogue topic wrote a `pick` event into the append-only log and kept no
   list, so the choice taught the ranker something and left nothing to show,
   nothing to remove, and nothing for a wheel meant to reflect it to draw
   from. Both happen now - `preferences.topics` is the statement, the event is
   the behaviour, and `topics.py` stays a pure query over the second. The
   catalogue's search can add **whatever was typed**, because seventy-three
   strings somebody wrote down is not the set of things a person can be
   interested in, and a search that can only fail is the worst control on the
   one screen whose job is collecting interests. `interests_yours_source` says
   which of the three decided it, and only the Settings editor carries a line
   of copy - one that changes on its own without a word reads as the app
   having lost somebody's answer. **And there is no cap on how many
   interests somebody has** - it was six, it made a listener with seven pick
   which to lie about, and nothing counts them now. No cap is not no
   validation: every value must be a facet and duplicates collapse, so eight
   is the ceiling, as a fact about the vocabulary rather than a rule anybody
   is told.
   **The picker shows six of the eight, and they are the six being played**
   *(§98, `topics.popular_facets`).* Global play counts, like
   `rank_most_played` and for the same reason: the first run asks this of
   somebody with no history, so the only honest signal is everybody else's,
   and one count serves every listener. This narrows the *screen* and not the
   vocabulary - the two that miss out are carried by the catalogue's
   interests, and `interests_all` is served beside `interests_available` so
   Settings can still read back a stored interest that did not make the grid.
   `PICKER_DEFAULT_ORDER` is what an empty log gets, and `interests_source`
   says `"default"` rather than `"played"` when it does, because a declared
   order and a measurement look identical on screen and calling the first one
   "most popular" would be inventing a number.
   **Impressions now feed the ranking, in exactly one direction.** A tile
   shown on several separate occasions and never played is damped
   (`FATIGUE_WEIGHT`). The existing rule stands and is enforced: an impression
   must never become *taste* - that is a feedback loop where the feed teaches
   itself its own preferences. Fatigue is per-topic, never per-tag, and can
   only push a tile down, which is what makes it safe. Trending is exempt: it
   is the same list for everyone, which is what makes it cheapest to serve.
   **The second slot is now "Trending", and Explore New came off the page**
   *(PROBLEMS.md §96).* `rank_might_like` is still computed, still takes its
   turn in `FILL_ORDER`, and still serves the Explore New *screen* - it is in
   `topics.UNSHELVED`, which is the difference between a ranking that is not
   drawn and a ranking that was deleted. What moved is what the second rail
   *says*: the world row was at the bottom of four, under two forms of "what
   you already like", which is the worst place on the page for the one row
   that is about today. (§102 then reordered and renamed the two crowd rails
   and gave the top two a live inventory - see above.)
   The cost of it, stated so it is a known trade: adjacency is no longer
   offered unprompted, so the page is now two personal rows and two crowd
   rows, and nothing on it reaches outside an established taste until the
   listener opens Explore New themselves. `UNSHELVED` exists so putting it
   back is one tuple entry. Anything that iterates `FILL_ORDER` and then looks
   the key up in the drawn sections must skip `UNSHELVED`, or it is a
   `KeyError` rather than a finding.
   The intro's chosen interests now seed `taste`, so "Made for you" is no
   longer honestly empty on a listener's first open, and
   `INTEREST_CATALOGUE` is the long list that is the interests page itself
   since §142 - **73 named subjects, not 73 new tags.** Each carries facets from the same eight, so
   the settled constraint above is untouched: an interest is something a
   listener recognises, a tag is what the ranker scores, and the picker is
   still built from `TAG_LABELS`.
   The cost design is the load-bearing part: **one bank for
   everyone, personalisation in the ordering, not the inventory** - so two
   people tapping a tile share one script through `cache.py`. That is
   unchanged by the live pool, which is shared for exactly the same reason.
<!-- rule:op-dailyfam-mixes -->
6. **playFAM is built as its own tab.** *(§137 changed what a mix holds:
   followed catalogue subjects, narrowed or whole, rather than bank episodes -
   the picker below now lists subjects, and bank ids survive only in older
   mixes. The dated prompt is the server's, so prefetch warms what a tap
   sends.)* `mixes.py` stores named daily mixes -
   a mix holds *topic ids*, never audio, so "At the gym" is the same subjects
   every day and a different set of episodes. Members are validated against the
   same shared bank, which is what keeps the cost design intact.
   Two things the picker got wrong are now right. Its heading said
   **"Suggested topics"** over the bank in `topic.id` order, which is
   alphabetical by slug; `/api/topics?ranked=1` orders it with
   `topics.rank_bank`, the same taste model every rail uses. That ranking is
   **a sort and never a filter** and **does not exclude what they have
   played**, which is where it parts company with a rail: the picker *is* the
   list, and wanting a mix of subjects you already like is the entire point of
   a mix. The heading reads `personalised` rather than asserting, because a
   declared order and a measurement look identical on screen.
   And the **privacy switch means public** *(§153, at the owner's direction,
   reversing the old "means private")*: on is Public with an open lock, off is
   Private with a closed one, and **a new mix is public by default** so other
   listeners can find it in DailyFAM search. A copy added from somebody else's
   mix still starts private - republishing another person's mix is not the
   copier's call to have made for them.
   **And the picker can be given a topic somebody typed again** *(§111).* It
   could not, for as long as the interests catalogue has existed: both screens
   declared a top-level `addTypedTopic`, the later one won, and every tap on a
   typed row in the picker ran the catalogue's function against a search box
   that is not on that screen. Legal JavaScript, so nothing threw and nothing
   failed - the button was simply inert. The names say which screen they serve
   now, and `tools/check_js.py` fails on any top-level name declared twice,
   because every control in this interface is an inline `onclick` naming a
   global and nothing else can see one being quietly replaced.
   **And it could not be given one logged out, for a different reason**
   *(§123).* `loadMixes` asks `/api/mixes` and `/api/topics` at once and
   returned on the 401 from the first **before** taking the bank off the
   second - which is not account-gated and had answered perfectly. An empty
   `topicBank` is what the picker reads as "Could not load the topic list",
   so searching it offered nothing and the (+) after a search had nothing to
   add. A fact about the listener's account, reported as a fact about the
   server: §89's rule about empty rows, one screen over. The bank is taken
   before the branch now, and a test reads `loadMixes`'s own source, because
   the failure renders a plausible sentence and throws nothing.
   **And the (+) that opened it is not offered to somebody who cannot keep a
   mix.** It was in the markup unconditionally, so it opened a naming modal
   and a whole picker and refused only at the save - two screens to say what
   the screen behind it already says with a Sign up button on it. Hidden
   until `/api/mixes` answers, shown by `renderMixList`, and hidden to start
   rather than shown and taken away, because a control that appears and then
   vanishes reads as a fault.
> **Current (PROBLEMS.md §498, the 11.7 myFAM packet, at the owner's
> direction):** the picker described above is gone - "too overcomplicated".
> See the three rules below; `rank_bank` still answers `/api/topics` for
> installed clients.

<!-- rule:mix-made-by-naming -->
> **Current (PROBLEMS.md §953, the owner 12.18):** **a playlist's page opens on its own details** - cover, name, Change, who is in it, "8 BRIEFINGS · DAILY · PUBLIC", share and invite - then the Play pill and today's stories, then Add topics; reversing §691's "opens on what plays" with the details under the stories. Empty or not, the order is the same (web `renderMixBody`, iOS `MixView`); Edit topics still shows only the edit bar and the list.
> **Current (PROBLEMS.md §696, §697, the owner 11.26):** one mix is made *for* a listener: finishing the follow step makes their chosen topics a public mix, "My topics" (`/api/follow/mix`), once, and only when they have no mix - see `follow-topics`.
> **Current (PROBLEMS.md §694, the owner's 11.25 packet):** a playlist's header is "myFAM Playlist" with no line under it (the name, date and story count went); a playlist with no topics yet opens on its picture and name, with the empty note and **Add topics** under them, not above.
> **Current (PROBLEMS.md §691, the owner's 11.24 mock):** the listener reads **playlist** for a mix on these screens (the tab, "New playlist", "Add topics to playlist", "myFAM Playlist"); code, ids and these docs keep "mix". **A playlist's card** is one row - today's lead picture or its own photo, its name, "7 BRIEFINGS · DAILY" (then "Trending" / "Major update" when §545 has one), its topics in today's order ("Startups, AI, NBA and 4 more") and a play button that starts it from the top - replacing §616's stacked deck and reversing §544's "no briefing count, no topic line". Making one is a dashed **+ New playlist** under the cards (still hidden without an account); the public search sits under that. **A playlist's page** opens on what plays: "myFAM Playlist" over "MORNING · NOV 23 · 7 STORIES", sliders top right for the menu the three dots opened, one outlined pill ("Play Morning · 7 stories", "Start with what changed", or - while it plays - "Playing Morning · 2 of 7", which pauses), then today's stories in the order they play: **heard** (one quiet line with a tick), **now playing** (a card, pause on its picture), **up next**, each today's title over its one line (`episode_hook`, the stored summary) with a **heart that is Saved for Later** (`save-pointer`; never a like, shown to nobody). The page follows the player (`refreshMixPlaying`). Add topics, the cover and name, share and invite, Recommended topics, the listen time and Public/Private follow under the stories; **dragging to reorder moved into Edit topics**, with the X. The page carries the tab bar, so the mini player is on it; in a playlist the mini player says "2 of 7 · NBA" and adds the heart and a next - **its X stays** (`[transport]`).
> **Current (PROBLEMS.md §637, the owner's 11.16 notes):** a mix's three dots offer **Edit topics** (owner and joint-mix member): the mix page with an X in place of each topic's play button, and Done. An X removes that topic (`PATCH /api/mixes/{id}` with the remaining `topic_ids`); nothing plays from the page while it is being edited. **The "Sat: ..." / "Today: ..." bubbles under a changed topic are gone** (§545's Q5); the "Trending · since you last listened" tag, the outline and "Start with what changed" stay.
> **Current (PROBLEMS.md §616, the owner 11.14):** a mix **plays in today's
> order, best stories first** - "so you don't hear the same order every
> day" - and its cover's tiles follow it. `mix_today.order` scores each item
> on measurements only (a result in, trending, outlets carrying today's
> story, written today, the listener's `taste`), heard-today last, ties in
> the owner's order turned one place a day. `/api/mixes` serves it beside
> `items` as `today_order`, with `headline` and `thumbs`; `items` stays the
> owner's order (what they drag, what a reorder sends). A mix with no photo
> of its own draws `thumbs[0]`, today's lead picture, never the folder when
> there is one. "or play all from the top" still plays the owner's order.
> The list's card is **option A, the stacked deck** (the owner's pick of
> six): the mix's colour with today's first three stories fanned on it, best
> on top (`cover_tiles`), the name on the cover, today's headline under it;
> a photo of its own fills the square and the stack takes its corner.

> **Current (PROBLEMS.md §570, the owner 11.12):** on a mix's page each row
> is called by today's episode (`episode_title`, the writer's title, read from
> the cache), the topic under it; the topic alone until today's is written.
> `title` stays the topic's, so a reorder never renames it.

> **Current (PROBLEMS.md §545, the owner 11.11):** a mix whose followed topic
> is trending or has a major update since the listener last heard it shows R5
> on its card (the story's picture, the mix's cover in its corner, one line,
> a "Trending"/"Major update" pill) and Q5 inside (then -> now bubbles, "Start
> with what changed"). `signals.py`; measurements only; quiet once heard.

> **Current (PROBLEMS.md §544, the owner 11.10):** in the mixes list a mix
> card is its cover, its name and a right arrow - no briefing count, no
> "daily", no public/private, no owner or joint label, no topic line. All of
> it is still on the mix's own page; search results keep their owner line.

**A mix is made by naming it, then filled from its own page** *(PROBLEMS.md
§498, the 11.7 packet, Spotify's flow)*. The mixes screen's circled (+) is a
**Create new mix** pill under the myFAM wordmark (still hidden until
`/api/mixes` answers). The naming screen is the only step - a cover, a name,
Create - and **Create makes the mix at once, empty**, and opens it. Topics go
in from the mix's page, Spotify's playlist layout: the name with a **Change**
pill, whose mix it is, share and invite, a **+ Add topics to mix** pill over
the list, and **Recommended topics** with a (+) that adds at once. The
recommendations are ranked **by what the listener plays**:
`/api/mixes/recommended` is `topics.rank_catalogue` over the same `taste`
profile every rail reads - a sort, never a filter, the catalogue's own order
for somebody with no history. "+ Add topics to mix" is a search: teams and
companies inside subjects ("eagles" -> NFL · Eagles), matching subjects, and
whatever was typed, each saved the moment it is tapped (a tick takes it back
out). **A (+) or a tick is an operation, never the whole list**: PATCH
`add` / `remove`, merged by the server into the mix as it stands when it
writes, so two quick taps, or two people on a joint mix, never undo each
other. A whole `topic_ids` list is still taken (a reorder; older clients). The player's "Add to myFAM Playlist" is the third way in, unchanged.
The second step - a picker of every subject with interest filters and an
"anything specific?" panel under each - is removed, and with it the panel a
recommendation's (+) used to open; a narrowed subject is one search away.

<!-- rule:mix-topic-title -->
**A long typed topic is shown under a short name, never whole** *(PROBLEMS.md
§498, the owner's "most important thing" in the packet)*. "positive story of
the day of things happening in the world" goes into the mix as **"Daily
positive story"**; the prompt is still what the edition asks every morning.
A client asks for a name by sending a typed entry **with no title**
(`{"query": ...}`); `app._title_typed_topics` names it with
`topic_title.short_title`: four words or fewer is its own title; otherwise one
Haiku call (`TOPIC_TITLE_MODEL`, JSON, checked - at most five words, never
the prompt back) **only where the listener's words may reach Anthropic**
(`consent.py`), and a rule in code (`topic_title.heuristic`) whenever the
call is not made or fails. An entry that carries a title keeps it - a reorder
or edit never renames anything. Costed per listener (`topic_title` surface,
spend but not an episode), paced like a paid call when one will be made, and
at most `MAX_MODEL_PER_SAVE` named by model per save (the rest by rule). Not
on a listening path.

<!-- rule:joint-mixes -->
**Joint mixes are Spotify's collaborative playlists** *(PROBLEMS.md §498)*.
The owner's "Invite collaborators" makes one link (`/j/<token>`, the same
every time); whoever opens it signed in joins (`POST /api/mixes/join`), and
the mix sits in their myFAM beside their own. A **member may add, remove and
reorder topics and nothing else** - name, cover, visibility, listen time,
invites and deletion stay the owner's (403 `JOINT_OWNER_ONLY`). Each item
stores who added it (`MixItem.added_by`, **stored, never served**); responses
carry `people` faces (name, handle, picture, never an id) and an index per
item, drawn as Spotify's face on each track. Still one mix: the edition
writes it once, a member's play keeps it active, the push stays the owner's.
"Make it yours alone" turns the link off and removes members; a member can
leave; what anyone added stays. An erased member's items read as nobody's
(`FORMER_MEMBER`, found in every mix their id is written into, including
ones they left); a copy carries nobody's name. Up to `MAX_COLLABORATORS`. A
suspended account cannot join, nor anybody blocked either way by the owner
or any member (`moderation.is_apart`) - answered like a link turned off; a
block made after joining stops the member's edits, and nobody is shown a
face they are blocked from. **Joined mixes are listed only to a client that
asks** (`/api/mixes?joint=1`): an older installed client would draw owner
controls on them. A member's delete is a 403 that says to leave instead. Signed out, the
invite waits and joins after the account's first steps (`finishEntry`).

<!-- rule:friends-listened -->
**Friends' faces on a card** (PROBLEMS.md §363, the owner's 10.31
notebook: social proof makes somebody "more inclined, more comfortable
listening to an episode"; §393, faces in place of the count at the owner's
direction). Every DailyFAM rail card and View more card whose episode a
**friend** played in `FRIENDS_WINDOW` shows who, bottom-right of the picture,
opposite the subject: drawn the way the player's sources are - up to three
overlapped faces (picture, else initials on `personHue`), newest listen
first, then "+N"; tapping them opens who listened - every friend, each row
their profile (§394) - and never plays the card. Friends are the mutual case
(`social.friends`), never `circle_of`. People, not plays; by question as well
as tile id (`topics.friends_who_listened`). Each face is name, handle and
picture only - what a friend's profile already shows a friend - listed once
per response (`friend_faces`, tiles carry every friend's index), **never an id**; the
count (`friends_listened`) stays for installed clients and the "+N". A tile
with none carries no field, so no card shows an empty row. Guests have no
friends and get none.

<!-- rule:op-follow-graph -->
> **Current (PROBLEMS.md §747, the owner: "Turn follow into friend request. Then also create a place where they can view their friend requests"):** a follow that is not followed back **is a friend request**, still derived from `follows` and never stored apart - so every follow an installed client sends is one, unchanged. Confirm follows back (`/api/friends/requests/accept`); Delete removes their follow (`/decline`); Remove friend deletes both directions (`/api/friends/remove`), so a removed friend never reappears as a request; cancelling is the old unfollow. `SocialStore.relation` answers `friends` / `requested` / `requested_you` / ""; `/api/friends` carries `requests` and `requested`, and the Friends page has a Requests tab beside Friends. **Only friends are in the circle** (`circle_of`, the YourFAM faces, the friends rail, profile rankings): a request nobody answered opens nothing. The button reads Add friend / Requested / Accept / Friends. "No request, no accept, no pending state" below is reversed.
7. ~~**"What your followers are listening to" has no follow graph behind it.**~~
   - *done, on both halves* (`SHARING.md`, PROBLEMS.md §102). Follows are
   asymmetric, like the copy always said, and a **friend is the mutual case,
   derived and never stored** - no request, no accept, no pending state to get
   wrong. And the rail reads it now: `social.circle_of` is friends first, then
   anyone they follow, which is what stops a listener who has just followed six
   people getting an empty rail on the day it should have filled. The worry
   that kept this open - a new listener follows nobody, so a rail backed only
   by follows is empty on the day it matters most - was answered by admitting
   it rather than papering over it: the rail is **honestly empty and names the
   two taps that fix it**, because the alternative was what it did before,
   which was to show strangers under a heading that said "people you follow".
<!-- rule:op-friend-profile -->
> **Current (PROBLEMS.md §665, the owner's ask):** following somebody from their profile slides open **Suggested for you** - people *they follow* - under the buttons. `/api/friends/suggested?handle=` answers only once the asker follows them (an empty list before), and only with people search would already show: a handle, not blocked either way, suspended or waitlisted. The friends *list* below stays friends-only.
> **Current (PROBLEMS.md §285, the 10.16 packet):** `/api/person` also carries `friend_count` (how many friends they have - the size of the circle, like `follows`) for anyone who may open them, and `friends` - name, handle, face, whether you follow them; never an id - **only to a friend of theirs** (`null` otherwise), without you, anyone handle-less, blocked either way, suspended or waitlisted. A row opens that profile by handle, and Follow goes by handle. The page reads "Ian's Shelf" on its own line, "Public mixes" under it, and View more at the foot of each list.
> **Current (PROBLEMS.md §219):** the place a listener gave (city, state, country as typed, whichever parts) is printed under their name on their own page (`/api/profile` `location`) and on the page a friend opens (`/api/person` `location`): putting it on the profile is publishing it, at the owner's direction.
7b. **A friend's profile is its own screen, and it shows what they published.**
   *(§104, `SHARING.md`.)* The navigation bug the packet reported had four
   symptoms and one cause: somebody else's profile was drawn into
   `screen-profile` with a variable deciding whose it was. So back from the
   friend popped to Friends, back again showed that screen still holding the
   *friend's* DOM, back again fell through to search, and the Profile tab
   flashed them. **Two pages sharing one container is one bug, not a routing
   bug with four fixes** - `screen-person` is its own screen now, and
   `viewingProfile` decides only what is drawn there, never which screen is on.
   `/api/person` returns **only what they chose to publish**: public mixes,
   vibes (a vibe *is* the act of showing somebody an episode), and the
   interests they have not hidden. No play count, no completion total, no
   inferred subjects, no history - what somebody has listened to is theirs. The
   boundary is the graph: a handle resolves for anybody, a bare id only for
   somebody already in the asking listener's follows, and the response carries
   no id of its own. The interest choice is stored as the **hidden** set, so an
   existing row means "all of them" - storing the shared set would default
   every profile in the app to an empty pill row that reads as broken.
   **A new follower is announced, once, with a way to answer it.** "___ started
   following you", their picture, Follow back, and an X. `new_followers` is a
   query over the follow graph's own timestamps against one column saying when
   the listener last looked - not a second table with its own read state - and
   it is cleared by the **Friends tab**, never by the popup being drawn: a
   badge that cleared itself the moment something drew it is a count nobody got
   to read. `follows_back` rides along, because offering the button to somebody
   already followed is a control that cannot do anything.
   **Once means once** *(§142)*: which followers the popup or banner has
   already shown is a table of its own (`social.announced`), because the badge
   and the popup answer different questions - "who is new since you looked"
   and "who have you been told about" - and the popup had been remembering
   the second in page memory, so every fresh open showed the latest follower
   again. `/api/friends` carries `announce` beside `new_followers`.
   **And eighty-five per cent through is finished.** Waiting for the last
   sample counted almost nothing: the ending is the one part a listener skips,
   so an episode heard to the ninety-fifth percentile and closed was recorded
   as a *play* - worth 1.0 against a completion's 2.5. The strongest signal the
   taste model has was being thrown away by exactly the behaviour it should
   reward. A share rather than a number of seconds, because "the last thirty
   seconds" is most of a one-minute episode and nothing of a ten-minute one.
<!-- rule:private-mode -->
> **Current (PROBLEMS.md §747):** **friendship is the door**, not following: `app._follows` is `_mutual`, so a profile's vibes and interests, its vibe posts and a private listener's "My topics" mix open to friends only. A friend request sent opens nothing until it is confirmed.
> **Current (PROBLEMS.md §735):** an invite link's door (`/api/invite/<code>`) shows the inviter's name, face and up to six of the subjects they follow to whoever holds the link - an invite is their own act, to the person they sent it to - **only subjects FAM offers (catalogue or follow tree), never anything typed, and none while they are in private mode**. "Popular on FAM" (`/api/follow/popular`) counts the same way: offered subjects only, three accounts or more, private mode left out.
> **Current (PROBLEMS.md §697, the owner 11.26):** one public mix does not "stay": the mix made from a listener's followed topics ("My topics", `mixes.FROM_FOLLOWS`) is shown only to their followers while they are in private mode (`app._mix_shown_to`) - see `follow-topics`.
**Private mode, and a profile for followers** *(PROBLEMS.md §638, the
owner's direction)*. A switch at the **top of Settings** (`private_mode`
on the account's preferences, off by default): while it is on, **nobody
sees what that listener plays or searches** - no face on a friend's card or
the player (`_mark_friends_listened`), no place on the friends rail (the
circle is passed through `_listening_shown` before `rank_friends` reads it),
and never named as a searcher, **whatever `searches_public` says**. What
they **vibe still reaches the people who follow them**: a vibe is the act of
showing somebody an episode. `PreferenceStore.private_among` reads many at
once and **fails closed** - a store that cannot be read counts everybody as
private. Separately, for everybody: **a profile's vibes and interests are
for its followers** - `/api/person` sends a listener who does not follow
the person `vibes: []`, no interests and `locked: true` (name, face, place,
counts and public mixes stay), and `/api/vibe/posts`, a vibe's likes and
replies are 404 to them. Being followed by them is not enough; following is
the door. `private` tells the page to say the account is private.

<!-- rule:op-social-live -->
> **Current (PROBLEMS.md §168):** New mixes are **public** by default since §153 - "Mixes are private by default" below is stale (see [op-dailyfam-mixes]).

8. **The social layer generates nothing, and it updates itself now** *(§107).*
   Messages appeared only when the chat screen was opened, so two people
   talking had to leave the conversation and come back to see each other -
   which is not a slow chat, it is a chat that does not work. `/api/messages/
   thread?since=` tops one up from a cursor and `/api/notifications` answers
   both drop-downs - a message, a new follower - from one poll, because the
   interface asks both questions from the same timer.
   Two rules hold it up. **The cursor is a row id, never a timestamp**: two
   messages can share a `time.time()` and a `> at` cursor silently drops the
   second of any such pair, which on a chat is a lost message. And **the
   cursor is the client's**: whether a message has been *read* is a fact about
   a conversation somebody opened, whether it has been *announced* is a fact
   about a banner this client raised, and deriving the second from the first
   would mean opening one chat silenced every other's notifications. A
   `bootstrap` call establishes where "new" starts and announces nothing,
   without which opening the app raises a banner for every message ever sent
   to you. Sending draws the message before the round trip and swaps the
   written row in for it - it used to wait for the POST and then re-fetch the
   whole conversation, which is where "a few seconds of latency when I send"
   came from.
   > **Current (PROBLEMS.md §644):** a send that fails now **stays in the
   > chat**, faded and marked "Not sent · Tap to retry", and the box stays
   > clear - it used to be taken back off the screen with the words put
   > back in the box. The inbox is read when the app opens, beside the
   > notifications' first call, and each chat opened is kept in memory for
   > the session (never storage; emptied on log-out), so both draw on their
   > first frame and the poll tops a chat up from its cursor. A chat is
   > marked read on the tap. Delete chat and Leave group wait five seconds
   > for an Undo before they are sent.
   None of this generates anything, which is the point of the section:
   `social.py` stores a **vibe** as a row pointing at a query whose script
   already exists. *(The product's word is VIBE!; the codebase's is `echo`,
   and they are the same row. `/api/vibe` and `/api/echo` are one handler over
   one table, because a phone that has not updated is still calling the old
   one - a rename that breaks it turns a copy change into an outage. The
   `data-echo` attribute and the `echoed` class keep their names for the same
   reason: a hook renamed for a copy change is a button that quietly stops
   being found.)* **VIBE! is on every real player and deliberately not on the
   mini bar** *(§97, reversing §95's "every player").* The bar is a strip with
   three things competing for one thumb - open, pause, close - and the only
   irreversible one of them was the one that posts to your friends. The smoke
   check asserts the absence, so it is a decision rather than a regression
   waiting to be helpfully undone. `messages.py` does the same for a
   *directed* share - one person, one
   episode - and `sharing.py` for a link posted outside FAM. All three cost one
   row: sending an episode to ten people costs ten rows and not ten episodes,
   because their taps are what synthesise audio, from one cached script,
   against their own allowances. Mixes are private by default and appear on the
   profile once made public.
<!-- rule:op-profile-hub -->
> **Current (PROBLEMS.md §1055, the owner: "A person should be able to have up to 12 interests and only 5 should show on their profile"):** Edit profile takes twelve (`preferences.INTERESTS_CHOSEN_MAX`), kept in the order chosen, and the first five (`PROFILE_INTERESTS_MAX`) are the ones a profile draws, yours and a friend's view of it; the other seven are sent to nobody else. In the editor the five are solid copper and the rest a tint, and taking one of the five off moves the next one up. `/api/profile` sends `interests_chosen` and `interests_limit`; `interests_max` stays 5, because an installed app reads it as its editor's cap, and its save (`profile_interests`) keeps the ones it was never sent (`with_unseen_interests`). Where the text below says "N of 5", read "N of 12". **Every ticked interest steers Made for you** (the owner, asked: "Steer Made for you"), reversing "showing ≠ liking" for this editor: a ticked heading is kept in `interests` and stops when unticked; a ticked or typed subject is followed (`topics`), and unticking it leaves the follow (`preferences.with_ticked`). Unfollowing a topic anywhere unticks it. Because a tick steers, the editor opens with only what they *chose* ticked (`app._ticked_interests`); what was read off their listening is offered unticked, so `mfy-chosen-only` holds. An older app's save (`profile_interests`) still only shows, as its editor says.
> **Current (PROBLEMS.md §998, the owner):** a **Recently listened** row sits between Interests and Listening | Rankings on your own page and opens the two weeks of history, where an unfinished episode carries on (`rule:pick-up-rail`).
> **Current (PROBLEMS.md §747, the owner: "Topics in settings is still the old version"):** Settings' "Topics you follow" opens the door's own topic picker, the topics step alone (`Onboarding.editTopics`; iOS `TopicsEditorView`): their topics ticked, Save, Back without saving, no bars or Skip, no `intro_done` and no follow mix - an editor, never the first run again. The old `#screen-intro` picker is no longer reached from Settings. The picker is A to Z and a sports world has league chips (All | NFL | NBA | NHL | MLB), from `follow_tree`'s `under`.
> **Current (PROBLEMS.md §735, the owner 12.2: "that step is important to have a full profile for a user"):** "Who are you?" is a step of both doors, straight after the account, with no Skip: the same form as Edit profile (`prepareIdentity`), lent to the door's stage while it is a step and taken back after. A member whose name, handle and place are set is not asked (`identitySetUp`).
> **Current (PROBLEMS.md §727, the owner's picks from the round-five deck, reversing §341's grid on your own page):** under your own page's header - unchanged, hero, three numbers, buttons, interests - the Vibes / Playlists tabs and their grid are replaced by two tabs. **Listening** (L1): the ring of your categories with your #1 subject in the middle, minutes, stories heard and day streak, a bar per category; a colour on the ring or a bar opens that category in place (L2: the ring fades but for it, the middle shows its share, a card lists its subjects). **Rankings** (R2): top N% of everyone on FAM and of the people you follow, a rank in each category you listen to, and your closest taste match among the people you follow. Week / Month (30 days) / All time on both. `GET /api/profile/stats` (`profile_stats.py`) answers for the session's listener only - what somebody listened to is theirs (`op-friend-profile`) - and leaves followed listeners in private mode, blocked or suspended out of every comparison and match. A story is a heard listen (§433); minutes are measured from the player's progress reports into `listen_time` from §727 on, never estimated; a rank needs a field of `MIN_FIELD`. The header's vibes number opens My Vibe and its playlists number myFAM's playlists, since the grid they turned is gone. A friend's page keeps its Vibes / Playlists tiles (§345).
> **Current (PROBLEMS.md §662, the owner's 11.19 note, reversing "a Topic screen behind every interest chip"):** an interest pill on a profile - your own, a friend's, a chat's header - is a label, not a door: tapping it opens nothing (`<span class="yf-chip label">`, no onclick). The Topic screen stays for the places that still open it.
> **Current (PROBLEMS.md §345):** a friend's page (`screen-person`) takes the same layout - hero over the gold wash with how you stand under the handle, three numbers (friends scrolls to their friends list only when you may see it), Message and Follow centred, the interests line, and Vibes / Mixes tabs over the same grid of picture tiles (`showPersonShelf`; `/api/person` gives each vibe and mix a `thumb`); a mix tile carries the (+). Their friends list and the "only what they chose to share" note stay below.
> **Current (PROBLEMS.md §341, the owner's pick from the ten-layout deck):** your own YourFAM page is a hero - your picture large and centred over a gold wash, name, then place · handle - then three numbers (friends, vibes, mixes; friends opens the Friends page, the other two turn the grid), Edit profile and Saved for Later, the interests line, and **Vibes / Mixes** tabs over a three-across grid of picture tiles (`showProfileShelf`; each vibe and mix carries the player's picture as `thumb` from `/api/profile`, a mix's own cover first). The Messages card, the "Your shelf" count tiles, the "View Your FAM" pill and YourFAM's "Find new friends" pill are gone: Messages is a tab, and the friends number opens the Friends page, which carries Invite new users. myFAM's friends rail keeps its Find new friends pill.
> **Current (PROBLEMS.md §214):** the identity step runs for an account let in off the waitlist too, and is skipped only when name, handle and a place are all set (`identitySetUp`).
> **Current (PROBLEMS.md §178, reversing §174's first item):** your own page draws its interests again - as one line under Edit profile and Saved for Later, labelled "Interests", pills in a row that scrolls sideways (`interestLineHTML`); a friend's page draws theirs the same way. They are still changed in Edit profile.

> **Current (PROBLEMS.md §174):** your own YourFAM page no longer draws the interest pills - the owner found them clutter, and Edit profile ("Your interests - N of 5") is where they are seen and changed. `interests_shown` is still what the profile *shares*: a friend's page shows it. "Find new friends" is a gold pill with a plus rather than a text link. Where the text below says the hub shows five pills, read "the profile shares five".

9. **Profile is the personal hub now, and still invents nothing.** *(§95.)*
   **And it is called YourFAM** *(§133, the owner's handoff).* The last tab is
   one social hub - identity, story-style friend avatars, Messages as one
   card, the public shelf - with a Topic screen behind every interest chip.
   The "This month" card, the inline conversation list and the "From your
   FAM" feed are off it on purpose. Everything on it is read from the API:
   the handoff asked for a mock social module because its prototype had no
   backend, and this one has the real graph. The paragraphs below describe
   the page it replaced where they talk about tiles and the profile's own
   interests sheet.
   `/api/profile` returns only what the event log and the follow graph
   actually hold - started, finished, open threads, subjects, vibes, and a
   friend count that is real because the graph is built. The page is a hub
   over four shelves the listener owns (Save for Later, Downloads, My Vibe,
   Friends), a picture they can set **and then crop** - move-and-scale, with
   the preview and the export computed from the same three numbers, because a
   crop the listener cannot see is a guess about where a face is (§96) - and a
   **Settings** screen that gathers
   everything changeable in one place - it was spread across a modal, the
   first-run screens nobody sees twice, and an action sheet inside the player,
   so "where do I change that" had three answers and two of them were wrong.
   **The first run asks who they are, and Edit profile is a screen** *(§104).*
   After credentials and before the interests there is a step for a name, a
   username and a picture - in that order, because a name and a handle are
   about *them* and the interests are the last thing before the app, so asking
   for interests first would put a form between somebody and the episode they
   came for. It is asked **only after signing up**: a handle is for other
   people to find somebody by, which is worth nothing without an account to
   find, and "Skip for now" is one decision about setup rather than two.
   The Edit profile pill opens the same screen as an editor - `identityMode`
   decides whether there is an X, what the docked button says and where
   saving goes, exactly as `introMode` does, which is the trap the intro
   screen fell into three times. It carries the picture, the name, the
   username, Change password, and **which interests are shared**: stored as
   the *hidden* set, and hiding one changes the profile and never the ranker,
   because an interest is a statement about what to play and hiding it is a
   statement about a screen.
   What it replaces: two chained modals asking for a name and then a handle,
   with no way back between them, no picture at all, and placeholders reading
   "e.g. Ian Solomon" and "iansolomon" - a real-looking name and handle
   offered to every listener in the app.
   **A settings row is an editor, never the first run happening again**
   *(§98).* Interests and Language have no editor of their own and reuse the
   intro screen, and reusing the screen meant reusing the flow: Next chained
   on to the other setting and "Start listening" wrote `intro: "done"` and
   dropped the listener on myFAM. `introMode` decides three things and nothing
   else - whether there is an X, whether the docked button says Save, and
   where saving returns to. Everything a settings row opens closes back to
   Settings, by an X drawn the same way on all of them
   (`.sheet-close` on a screen, `.modal-x` on a modal).
   **The interests row is five, ranked by listening** *(§114; five and
   edited in Edit profile since §133).* It was twelve pills - chosen facets, then chosen subjects, then
   whatever the log had inferred - in that fixed order, so six words picked
   in thirty seconds on the first run outranked a month of listening for
   good, and the row grew with every episode until it listed everything
   somebody had been near. `topics.ranked_interests` ranks it by the same
   `taste` profile every myFAM rail uses, so it moves as they listen, and a
   declared interest is not lost by that - `taste` folds it in at
   `INTEREST_WEIGHT` before normalising, which is exactly a starting position
   behaviour outvotes. `topics.profile_interests` cuts it to five and says
   **which** decided it, because a pinned row and an automatic one look
   identical on screen and the copy under them is only true of one.
   The editor moved with it: "Shared on your profile" was inside Edit profile,
   three taps from the row it changed and phrased as hiding rather than
   choosing. §114 moved it onto the profile beside the pills; §133 moved it
   back into Edit profile as **Your interests - N of 5**, because the hub has
   no inline Edit. Toggling a suggestion is still about **showing** and never
   about liking - it writes `profile_interests` and not `interests` - and a
   topic somebody types there is also kept in `topics`, because it is a new
   statement of what they want to hear.
   The boundary that needed deciding: **their own page may be ranked off
   their listening and `/api/person` may not.** §104's rule is that what
   somebody has listened to is theirs, and an inferred pill row on a
   stranger's view of them publishes exactly that, in a form that reads as a
   statement they made. A pin is a statement; a declared interest is a
   statement; a history is not. So the public view is the pinned set, or
   declared-minus-hidden, capped at the same five - and pinning is how
   somebody's own page becomes their public one. `hidden_interests` is still
   honoured when nothing is pinned: somebody who turned an interest off
   before the editor moved did not ask for it back.
   The rule it was built under is unchanged: a profile page is the easiest
   place in an app to invent a number, and every invented one is a promise to
   keep later.
<!-- rule:op-attachments -->
10. **Attachments are built** (`attachments.py`, PROBLEMS.md §47). A search can
   carry documents, photos and links. Extraction happens when the thing is
   attached, never on the generation path, because a round-trip in front of the
   first word is the one cost this product refuses. Every failure is a sentence
   the listener can act on, and an attached episode is **never cached**, so it
   cannot reach another listener or Explore. Only PDF needs a package (pypdf,
   optional); .docx is read with `zipfile`.
<!-- rule:op-identity -->
> **Current (PROBLEMS.md §961, the owner's D12/D13/D14 yes):** an address is a key in one case only: Continue with Apple with an Apple-verified, non-relay address signs in to the account holding it when that account's only way in is the emailed link (`AccountStore.link_only`). An empty account made by Apple or Google may "Find my account": the address's own link is mailed, and opening it on that device moves the provider identity (and its Apple token) onto the older account and deletes the empty one (`app._account_empty_reason` is the one test). Nothing else is ever merged.
> **Current (PROBLEMS.md §950):** let in with the email alone, the let-in link signs a device in - the browser, or the iPhone app through a universal link (`POST /api/auth/link`) - and the first run starts with no password asked; the email alone no longer signs in (a sign-in by email mails the link again). A password is Settings' "Set a password". See `waitlist-gate`.
> **Current (PROBLEMS.md §735, the owner 12.2: "the account setup should be similar to before where they should have to put in their email and account information"):** the two doors' account step is the app's own sign-up - email, a password, a phone if they like, the Terms ticked (`/api/auth/signup`, or Log in). The Round 2 deck's texted code was built and taken out the same day: no sign-in by texted code exists.
> **Current (PROBLEMS.md §620, the security audit):** wrong passwords are counted against the address being tried, not the session (`_auth_attempt`: five free, then a wait doubling to 15 minutes; the admin sign-in shares the count; a request already signed in to the account passes a lock). Both cookies are `Secure` behind Render's router (`_over_https`), the reset email's link comes from settings and never the request, an account's old address is told when its email changes, and every response carries `SECURITY_HEADERS`. Still open, each the owner's decision: an email change asks for no password; an admin is whoever holds an address in `FAM_ADMIN_ACCOUNTS` and no address is verified (an entry with no account is an admin seat for whoever registers it - said at boot and on `/admin`); pacing a client that keeps no cookie needs the proxy's real address.
> **Current (PROBLEMS.md §606, the owner 13/11):** the waitlist join is the email alone again; a let-in account with no password and no Google/Apple is signed in by its let-in link (`/claim/<code>`, only while it has none) and its first screen is "You're in. Set your password" (`password_needed`), web and iOS. The status-page card is gone.
> **Current (PROBLEMS.md §571):** a waitlist join asks for a password again (email, password, Terms, one step), so a member is not locked out when mail is not configured; an account with no password is offered "Set a password" on the waitlist status page and in Settings (web and iOS), and `/admin` says whether "Forgot password?" is on (`mail.status()`).
> **Current (PROBLEMS.md §297):** every log-in offers "Forgot password?" -
> the app's and the waitlist's as before, and the three admin pages now link
> to `/reset`, the reset password page (email, then the emailed code and a
> new password; `?next=` is a path on this server only). The email names
> that page when the server knows its address. Still drawn only when the
> server can send mail.
> **Current (PROBLEMS.md §244):** delivery exists for email, so a forgotten password is no longer a lost account on an email account. "Forgot password?" on the log-in screen sends a 6-digit code to the address already on the account (`mail.py`, plain SMTP so the provider is a setting) - which is the security: changing somebody's password needs their inbox, not their address. The code is kept as a hash, lives 15 minutes, takes 5 wrong tries, at most 5 codes an hour and one a minute; every answer is the same whether or not the address has an account (and mail is sent off the request thread so the timing is too); a reset ends every session and emails the owner that it happened. Without `SMTP_HOST` and `MAIL_FROM` the control is not drawn and `/api/auth/reset` says why; staging never sends. Still true: no address or number is verified, a phone-only account has no reset (no SMS), and a phone number is not a second factor.
> **Current (PROBLEMS.md §190):** an account is its credentials, never the device. A sign-up from a browser whose session already has an account no longer refuses ("this listener already has an account"): it mints a fresh listener id, attaches the credentials there, and moves the browser onto it as a login would - only once the sign-up succeeded, so a refused address logs nobody out (`app._signup_listener`, `_signup_session`). The first account is untouched. A guest's session is still claimed, not replaced.
11. ~~**Personalisation needs state the app does not have**~~ - *identity is
   done; the recommender is still crude.* `accounts.py` gives every listener a
   server-minted session id in an HttpOnly cookie, and an account is *email and
   password attached to the id they already have* - so signing up keeps the
   same identity rather than starting a second listener beside it (and, since
   §127, starts its history: a guest's listening is never recorded), and
   logging in on a phone reaches the same data. **Listening still works with no account at
   all** - search, myFAM, DailyFAM's episodes, Explore and Go Deeper - which is
   the constraint that stopped this becoming a login screen in front of the
   product. What an account now buys is durability: mixes, chosen interests and
   language, and the weekly recap are gated on having one (PROBLEMS.md §70, and
   the constraint above). Sign-up is now **email or phone**, and **Sign in with
   Google or Apple** attach the same way - one account, several routes in,
   keyed on `(provider, subject)` because Apple sends an address on the first
   authorization only. What is genuinely missing is one capability behind three
   gaps: **delivery**. Without it there is no **password reset**, no verified
   address and no verified number - so a phone number is an identifier rather
   than a second factor, and a forgotten password is still a lost account. Say
   so before anyone relies on it; the provider sign-ins have no such gap, which
   is a real argument for making them the prominent buttons in the app.

<!-- rule:mix-dormancy -->
> **Current (PROBLEMS.md §706):** an active mix is still written ahead - the owner, 11.30: "continue to write the scripts for episodes on playlists that have been listened to in the last 48 hours" - except a watched topic with nothing new, which is not written and not played (`rule:watcher`); a topic with an event is written under the event's question.
- **A dormant mix is not written every morning** *(PROBLEMS.md §359, at the
  owner's direction).* A mix nobody has played, made or edited in
  `DAILY_EDITION_ACTIVE_HOURS` (48) is skipped by the edition
  (`daily_edition.subjects`, `Mix.is_active`; plays are stamped in their own
  column, `played_at`, never `updated_at`). Made and edited count so a new
  mix is not dormant before it could be played, and **a mix with a listen
  time is never dormant** - its owner is told every day it is ready. A subject an active mix also
  follows is written all the same - the edition deduplicates by the words -
  but a dormant mix never pulls in the rest of itself. **Opening** a dormant
  mix (`POST /api/mixes/{id}/open`, the client's `noteMixOpen`) writes all of
  it in the background through `schedule_mix`'s path, so the seconds spent
  reading the list are the writer's; a play (`{"played": true}`) makes it
  active again. The edition's ceilings are lifted (0, settable), and its
  report counts `dormant_mixes`. `0` hours writes every mix, as before.
<!-- rule:mix-listen-time -->
> **Current (PROBLEMS.md §735):** the first run's free ears (`push_prefs.moments`: coffee, the drive, a walk, dinner, winding down, each at a time) are "the time they chose": the daily reminder goes at the **first** of them - still one a day, never one per moment.
> **Current (PROBLEMS.md §715):** a fourth thing is told, under the "breaking" switch: a big move in a company somebody follows (`rule:watcher`'s note) - once a day a company, written first, never held past its freshness.
> **Current (PROBLEMS.md §696, the owner 11.26):** the daily reminder's title names the first followed subject an active mix holds ("Boston Celtics: your myFAM is ready"); with none it is "Your myFAM is ready" as before - see `follow-topics`.
> **Current (PROBLEMS.md §562, at the owner's direction, 11.12):** the phone
> is told three things, each once, and each only once what it opens is
> written (`push.py`, `push_stories.py`):
> - **One daily reminder per person, never one per mix** - "Your myFAM is
>   ready" (names swapped, §185), headline first: the title of an episode
>   the edition wrote for their most recently played mix, then "and N more
>   across M mixes". *When*: the time they chose (Settings, or the row under
>   any mix - it is the same one); else an old client's per-mix listen time
>   (the earliest) until they choose here; else **learned** - the median time
>   of their first play of the day over 14 days, once 3 days have one (a
>   first play within an hour of a reminder counts at the reminder's due
>   time, so answering it never drifts the time later); else
>   07:30. Skipped on a day they already listened. **Backs off**: 3 ignored
>   reminders in a row (no play after) and it goes every other day; 8 and it
>   stops until they play. All mixes dormant: "Your myFAM is waiting", never
>   "ready". The §448 spread now keys on the person.
> - **Big stories** - GDELT's export copy (§211) clustered every 15 minutes
>   over 3 hours by Trending's own clustering, no model, no request. **Mixed**:
>   someone who *chose* to follow a subject the story names (a mix subject,
>   `f:nfl~Eagles` is "Eagles", or a chosen interest that names a subject;
>   never inferred taste) is told automatically past
>   `PUSH_BREAKING_FOLLOWED_OUTLETS`; **everyone only after the owner presses
>   Send in `/admin/push`**, offered only for the one story past
>   `PUSH_BREAKING_EVERYONE_OUTLETS` and `PUSH_BREAKING_RATIO` times the next.
> - **Followed finals** - a game the sports sweep saw end, to whoever follows
>   a team in it, "<score> · Final - the recap is ready". Since §709 the sweep
>   watches every game in its leagues while it is on, whoever is looking
>   (rule:sweep-on-demand); nothing in the push path asks BALLDONTLIE itself.
> - **Quiet hours 22:00-08:00** in the listener's zone hold the two story
>   kinds; a breaking story goes at 08:00 only if the detector still saw it in
>   the last 3 hours. The daily reminder is not held: its time is theirs.
> - Every kind has its own switch in Settings. No per-person daily cap on
>   stories (the owner chose quiet hours and back-off, not caps); a story is
>   told to each person once. A story whose episode cannot be written is never
>   sent. The per-mix `listen_at` field stays for installed clients.
>
> **Current (PROBLEMS.md §448, at the owner's direction, 11.04):** each
> mix's "ready" push goes out a fixed 0-15 minutes after its listen time
> (`push.spread_offset`, from the mix and the day), **never more than
> fifteen**, so pushes set for the same minute do not all land together.
>
- **A mix's listen time is when the phone is told, never when episodes are
  written** *(§184, the 10.1 packet's third set, at the owner's direction)*.
  The 05:00 edition writes every mix as before; `push.py` sends "your mix is
  ready" at the listener's own `listen_at` in their own zone, **only once that
  edition is written** (an edition that failed sends nothing), once a day per
  mix, up to `GRACE_SECONDS` late, and while the waitlist runs only to `active`
  accounts. Delivery is Web Push (VAPID keys and a `VAPID_SUBJECT` contact,
  never invented; `requirements-push.txt`); without it every listen time is still kept and the
  mix page shows the server's own reason (`/api/push`). The listen time is the
  owner's alone - `Mix.public_dict` drops it - and an erased account takes its
  subscriptions. The native app adds an APNs `kind` to the same table; it is
  not built. DailyFAM no longer suggests mix names (Morning, At the gym, Wind
  down); the server still sends `starters` for installed clients.

<!-- rule:friends-vibes-first -->
> **Current (PROBLEMS.md §1044, the owner's landing page plan: stories are 52 wide, and "Start Phase 1 with all 3"):** the faces on DailyFAM are **52 across, not 72**, on both clients (the iPhone since §1048). This replaces §297's "big round pictures" below and nothing else in it: the gold ring, the grey one, your own face first and its (+) all stand. The (+) is 18 rather than 24, so it does not cover the picture.
> **Current (PROBLEMS.md §1036, the owner 12.31.26):** **a ring is a story that is up now, and nothing else** - on the faces row and on a profile alike (`fresh`, `/api/person` `story`). An unread message never rings a face; it is the Messages tab's badge. Both apps drop a story past its 24 hours before drawing a kept row.
> **Current (PROBLEMS.md §998, the owner: "Friends stories stay at the top"):** the faces row is still first on DailyFAM, above Your playlists. The friends' rail lower down is gone, and its Find new friends pill with it; the header's Search friends and the row's own Invite stay.
> **Current (PROBLEMS.md §704):** on the Friends page **Invite new users +** sits at the foot, under the listener's own list, the suggestions and the profile link, not under the search.
> **Current (PROBLEMS.md §665):** the DailyFAM faces row ends in **Find** (the Friends page) before **Invite**, and YourFAM's Edit profile / Saved for Later row carries an add-person square to the Friends page - a door to finding friends, not the (+) that duplicated Messages' new chat.
> **Current (PROBLEMS.md §637, the owner's 11.16 sketch):** the Friends page is **two tabs, Friends | Following**, each with its count, in place of stacked groups under a line of three counts. Following lists everyone followed, friends included; somebody who follows the listener and is not followed back sits under Friends in a "Follows you" group, since following back is what makes them one.
- **Friends with a vibe up come first, and their vibes play as stories**
  *(§184)*: the YourFAM row sorts friends whose vibes are up to the front,
  newest first, before it is cut to `CIRCLE_MAX`. In the viewer a tap steps
  through one friend's vibes and a **swipe goes to the next or previous
  friend's**; the picture and name open the profile (no "View profile"
  button). The Friends page carries **Invite new users +** (the share sheet,
  `inviteFriends`; while the waitlist runs it shares the member's referral
  link, fetched before the tap), and YourFAM's header has no (+) - Messages already
  starts a chat.

> **Current (PROBLEMS.md §341):** the View Your FAM pill went with YourFAM's
> hero layout; its friends number opens the Friends page instead.
>
> **Current (PROBLEMS.md §251):** the faces row is drawn only at the top of
> DailyFAM (10.2 #1). YourFAM has, under "Your FAM friends" and its Find new
> friends pill, one large **View Your FAM** pill to the Friends page,
> carrying up to three faces - friends first, a picture before initials.
>
> **Current (PROBLEMS.md §297, the Birthday packet):** the DailyFAM row is
> Instagram's: big round pictures, a gradient ring in FAM's gold (bronze to
> the wordmark's gold, never Instagram's colours) while a story is unwatched
> and a thin grey one once it is, and your own face first ("Your story")
> with a (+) badge that adds a note to your story. The VIBE badge is gone
> from the row - the ring says it. The row is drawn for any account, since
> your own face is a control before you follow anybody.

<!-- rule:find-friends -->
> **Current (PROBLEMS.md §704, two testers' notes the owner passed on, 11.27 - "Remove 'add friends' from the initial set up", "Change the layout of search/add friends, make it more like Instagram. I don't want to see those recommended tiles EVERYWHERE"):** this reverses three things below. **Find your friends is not a sign-up step**: sign-up is three steps (account, who you are, interests), and a profile link opened before the account opens that profile when sign-up ends. **Suggestions are drawn in one place, the Friends page, as rows** - a face, a name, the server's reason, Follow and an X - under the listener's own list; never a carousel of cards, and not on YourFAM, not under Follow on a profile, not in dailyFAM's friends card (which keeps its three-step count and its Find friends button and lists nobody). **The Friends page is Instagram's order**: a search pill, Friends | Following, the people, then Suggested for you, contacts, the profile link and Invite new users; a search shows only its results. `/api/friends/suggested?handle=` stays for installed clients. The `signup_` follow sources stay valid and are no longer written.
> **Current (PROBLEMS.md §1050, the owner: "take away the magnifying glass on the top right"):** the circle the note below put on dailyFAM's header is gone, on the web and the iPhone; the header is the wordmark alone. The Friends page is reached from yourFAM's Find friends, from Messages, and on the web from Find in the faces row.
> **Current (PROBLEMS.md §692, the owner's 11.24 note, "Search friends button added to the top"):** dailyFAM's header has a **Search friends** circle top right (`#dailyFriendSearchBtn`, `openFriendSearch`; on the iPhone the same ring over the wordmark's row in `DailyView`): the magnifier in the header's own ring, opening the Friends screen, whose first field searches by name or @handle - on the web with the caret already in it. It is a way to the page that exists, not a second search; a guest gets the sign-up door `openFriends` already is.
> **Current (PROBLEMS.md §674, the branch review):** a linked handle is checked against the handle alphabet before anything draws it (`linkHandle`); a number saved without its code is read as +1 only when the asker's own number is +1, or they have none and their device's zone dials +1 (`NANP_ZONES`), never by default; `/api/person` `mutuals` is counted over the whole graph (`SocialStore.mutual_followers`), not the 500-row reads; contacts checks are capped per account per day (`CONTACTS_PER_DAY`); a newcomer raises at most `JOINED_NOTICE_MAX` notices, and a shown notice is marked, not deleted, so it is never raised twice; Follow all follows at most `FOLLOW_ALL_PER_HOUR` an hour.
> **Current (PROBLEMS.md §669, the owner's 11.19 picks from the brainstorm: 1, 2, 7, 8, 9; not 3, 5, 6; 4 has nothing to act on):**
> - **Where a follow came from** is stored on it: `follows.via`, one of `social.FOLLOW_VIA` (contacts, contacts_all, suggested, after_follow, search, profile, their_friends, friends_page, listened, group, profile_link, joined, friends_rail), `signup_` before it on the Find your friends step, "" otherwise. The client reads it from the nearest `data-via` around the tapped button (`followViaFrom`). `/admin`'s tracker answers "Where did follows come from this week?" (`follow_sources`).
> - **The friends rail while you follow fewer than three** (`FRIENDS_RAIL_GOAL`) ends in a card - "Find your friends", three steps filled as you follow, up to three Discover people with Follow, and Find friends - in place of the "Find new friends" pill, which returns at three.
> - **"Molly just joined FAM"**: FAM keeps nobody's address book, so the one direction it can know is the newcomer's: when an account under a week old (`JOINED_NOTICE_NEW`) finds you in its contacts, you get one notice (`joined_notices`: the pair and the time, never a number, address or name), shown as the follower popup's card with Follow, deleted when its card goes up (`/api/friends/joined/seen`) or after a fortnight, and only for somebody discovery would show and you do not follow.
> - **Follow all** is one request (`POST /api/friends/follow-all`, at most `FOLLOW_ALL_MAX`): a follow each hit `_rate_limit` at the fourth. Contacts' Follow all uses it, and a group chat's members sheet offers "Follow all N" for the members you do not follow (`members[].following`).
> - **A profile link**, `/@handle` -> `/?person=<handle>`: the app opens on that profile; before an account it waits for sign-up and is first on Find your friends ("Shared their profile with you"). The Friends page shows "Your profile link" with Share, and the step has "Share your profile link". **Its QR code** (§670, the owner's yes to `segno`): "QR" beside Share - a QR square beside YourFAM's add-person square (§671), and one after Follow on anybody's profile for their code (§672, `/api/person/qr`, only for somebody you may open) - opens a card with `/api/me/qr` - your own link only, dark modules on a white frame in both themes, error correction M.
> **Current (PROBLEMS.md §668, the owner's 11.19 answer to the brainstorm):** **no follow-back nudge** - nothing prompts a listener to follow back somebody who followed them, messaged them or opened an episode they sent. Never add one.
> **Current (PROBLEMS.md §666, the owner's ask):** every profile shows its **mutuals** - the people you follow who follow them - whether or not you follow them (`/api/person` `mutuals`: `count` and up to 30 names, handles and faces, your friends first, never an id). The owner's look (§667): up to four overlapped faces drawn as a dailyFAM tile's friends-listened faces (`friendFaceHtml`), then "Followed by Brady, Ian, and 45 others", on the left right under Follow, on every profile including a friend's; a tap opens the whole list. The other two looks are deleted.
**Finding friends is a step, a page and a row** (PROBLEMS.md §665, the
owner's 11.18 ask: "it should be easier to add friends, and the app should
direct people to adding friends").
- **Sign-up's third step is Find your friends** (of four: account, who you
  are, friends, interests), after the handle so people found can find you
  back. Next and Skip go on to the interests by name (`afterFindFriends`);
  the activation sheet stays held behind it.
- **Your contacts on FAM**: `POST /api/friends/contacts` takes the contacts
  the listener picked (the Contact Picker where the browser has one, the
  native app's Contacts permission) and returns who has an account, each
  with the name it has in *their* address book. **Nothing posted is stored
  or logged.** A number saved without a country code is read as +1 when the
  asker's own number is +1 or absent, and skipped otherwise - never guessed.
  No picker, no button: a contacts control with nothing behind it is worse
  than none (`no-dead-controls`).
- **Suggested for you** (`/api/friends/suggested`, `social.suggestions`):
  Instagram's cards - face, name, why (`suggestion_reason`: "Follows you",
  "N mutuals", else "Suggested for you"), Follow, an X kept on the device.
  Without a handle it is Discover people: who follows you unfollowed back,
  then who the people you follow follow, ranked by mutuals. With one it is
  who that person follows, for the row under Follow, and only to somebody
  who follows them. Never strangers by default: a new account with no graph
  gets no cards rather than invented ones.
- **Doors to the Friends page**: the add-person square on YourFAM, the Find
  face on DailyFAM's row, Discover people's See all, the friends count, and
  the follow notification. The page opens on contacts and Discover people
  above Friends | Following; the search finds names as well as handles.
