"""How much feeling should the voice have? Say it several ways and listen.

/admin's "How much feeling" (the owner, 12.6: "a lot of the time it sounds
pretty monotone and there's not enough excitement in the voices"). Two
things decide how flat a reading is, and this lets an admin hear both
without changing anything a listener gets:

* **The voice's settings.** Chatterbox read every sentence of every episode
  at `exaggeration` 0.5 and `cfg_weight` 0.5, its neutral default, until the
  owner heard this card and adopted "Lively", 0.75 / 0.3 (§812), then
  eased it to 0.7 / 0.35 as "a little too excited" (§854,
  `tts.CHATTERBOX_GENERATION`). Its own guidance for expressive speech is a
  higher exaggeration with a lower cfg_weight, because more exaggeration
  speeds the reading up and less cfg slows it back down. `settings()` is
  today's and the `STEPS` that differ from it, the old neutral among them;
  the page also takes any two numbers inside `tts.GENERATION_BOUNDS`.
* **The words.** Chatterbox turns a colon, a semicolon and an ellipsis into
  commas and FAM turns a dash into one (`spoken_text._dashes`), so a long
  sentence built on dashes reaches the voice as one even run of commas. Each
  of `PASSAGES` is a house example **as written** and the same facts
  rewritten **for the voice**: shorter sentences where it turns, a question
  in the middle. An admin's own text can be said too.

A take is made the way an episode is: the same sentence cut
(`script_generator.split_sentences`), the same chunks (`SpeechAssembler`),
the same respelling and `speakable`, the same seed per chunk, the same
pauses and the same pace levelling - so the only differences between two
takes are the ones on their labels. It is **kept nowhere**: not in the cache, the audio store or
the voice checks.

Nothing here changes `CHATTERBOX_GENERATION`. The settings are the voice,
and about 1,800 respellings were tuned by ear on today's; a setting that
sounds better here is adopted by changing those numbers on purpose, with
the worker rebuilt (`docs/voice_expression.md`).
"""
from __future__ import annotations

import asyncio
import base64
import logging
from typing import Optional

log = logging.getLogger(__name__)

#: Steps to hear beside today's, least feeling first, as (id, label,
#: exaggeration, cfg_weight). Today's is read from `tts.CHATTERBOX_GENERATION`
#: by `settings()`, so the row marked "today" is always what episodes get;
#: a step equal to today's is not listed twice. "neutral" is what every
#: episode was read at before §812, kept so the change can be heard again;
#: "lively" is what every episode was read at from §812 to §854.
STEPS = (
    ("neutral", "The old neutral", 0.5, 0.5),
    ("gentle", "Between the two", 0.6, 0.4),
    ("warmer", "A little more", 0.65, 0.4),
    ("lively", "Lively", 0.75, 0.3),
    ("most", "As far as it goes", 0.9, 0.3),
)

#: The longest text an admin may paste: about a minute of speech.
MAX_CHARACTERS = 1200

#: House examples as they stand (`written`, checked against `examples/` by a
#: test) and the same facts rewritten for the voice (`voiced`). One exciting,
#: one grave, one plain: a setting that lifts the race and makes the
#: bankruptcy sound cheerful is the wrong setting.
PASSAGES = (
    {"id": "race", "label": "A race result",
     "example": "2-singapore-sprint",
     "written": (
         "Max Verstappen won the Singapore sprint on Saturday the tenth of "
         "October by two and a half seconds from Lewis Hamilton - from pole, "
         "after being beaten off the line, because the driver who beat him, "
         "George Russell, threw the whole race away inside the first lap.\n\n"
         "Half the track was wet and half was drying, and in those conditions "
         "a clean launch is worth more than raw pace. Russell's was cleaner. "
         "He took the lead into Turn One and looked gone. Then, at the final "
         "corner of the opening lap, he ran too wide over the kerb, lost the "
         "rear, speared into the inside wall and bounced back across the "
         "track. Nobody hit him, which at those closing speeds was its own "
         "small miracle, but his race was over and the safety car came out."),
     "voiced": (
         "Max Verstappen won the Singapore sprint on Saturday the tenth of "
         "October, two and a half seconds clear of Lewis Hamilton. He started "
         "on pole. He was beaten off the line. So how did he win? The driver "
         "who beat him, George Russell, threw the whole race away inside the "
         "first lap.\n\n"
         "Half the track was wet and half was drying, and in those conditions "
         "a clean launch is worth more than raw pace. Russell's was cleaner. "
         "He took the lead into Turn One and looked gone. Then came the final "
         "corner of the opening lap. He ran too wide over the kerb, lost the "
         "rear, and speared into the inside wall. The car bounced back across "
         "the track, and nobody hit him. At those closing speeds, that was "
         "its own small miracle. But his race was over, and the safety car "
         "came out.")},
    {"id": "collapse", "label": "A collapse",
     "example": "5-financial-crisis",
     "written": (
         "On the fifteenth of September 2008, Lehman Brothers - a "
         "hundred-and-fifty-eight-year-old Wall Street bank - filed for "
         "bankruptcy, the largest in American history, and within days the "
         "whole financial system was close to seizing up. What brought it "
         "there was an ordinary thing: American home loans, millions of them, "
         "made to people who were never going to be able to pay them back."),
     "voiced": (
         "On the fifteenth of September 2008, Lehman Brothers filed for "
         "bankruptcy. The Wall Street bank was a hundred and fifty-eight "
         "years old, and its bankruptcy was the largest in American history. "
         "Within days the whole financial system was close to seizing up. "
         "And what brought it there was an ordinary thing. American home "
         "loans. Millions of them, made to people who were never going to be "
         "able to pay them back.")},
    {"id": "rates", "label": "An explanation",
     "example": "2-fed-raises-rates",
     "written": (
         "When the Federal Reserve raises rates, it is raising one number - "
         "the rate banks charge each other to borrow money overnight - and "
         "that number quietly sets the price of almost every loan in the "
         "country.\n\n"
         "The Fed doesn't lend to you. It moves what's called the federal "
         "funds rate, and banks build their own prices on top of it. So when "
         "the Fed lifts it by a quarter of a point, credit card rates follow "
         "within weeks, car loans and business loans get dearer, and mortgage "
         "rates, which track longer-term borrowing costs, tend to climb with "
         "them."),
     "voiced": (
         "When the Federal Reserve raises rates, it is raising one number. "
         "That number is the rate banks charge each other to borrow money "
         "overnight, and it quietly sets the price of almost every loan in "
         "the country.\n\n"
         "The Fed doesn't lend to you. It moves what's called the federal "
         "funds rate, and banks build their own prices on top of it. So what "
         "happens when the Fed lifts it by a quarter of a point? Credit card "
         "rates follow within weeks. Car loans and business loans get dearer. "
         "And mortgage rates, which track longer-term borrowing costs, tend "
         "to climb with them.")},
)

#: The voice plan's third passage (§979): figures and a hard name. Word for
#: word `tools/voice_passages.json`'s C (a test holds them together), so what is
#: heard here is what `tools/voice_takes.py` measured. One wording: it was
#: written for the voice.
CANAL = {"id": "canal", "label": "The Suez Canal", "voiced": (
    "The Suez Canal is a hundred and twenty miles of water across the Egyptian "
    "desert. It saves a ship sailing between Asia and Europe the trip around "
    "Africa.\n\n"
    "That shortcut carries roughly twelve percent of world trade. Because it is "
    "a single channel, it is also a single point of failure.\n\n"
    "Ferdinand de Lesseps opened it in 1869. In March 2021 the Ever Given was "
    "blown sideways in a sandstorm and wedged itself across the canal. For six "
    "days nothing moved, and the delays rippled through supply chains for "
    "months.\n\n"
    "Egypt has run the canal since 1956, and the fees ships pay are one of its "
    "biggest sources of foreign money.\n\n"
    "A ship stuck in that channel is felt in Cairo as much as in the shops of "
    "Europe.")}

#: The plan's A, B and C, in the wording every voice test uses.
TEST_PASSAGES = ("race", "collapse", "canal")

WORDINGS = ("written", "voiced")


class TrialError(ValueError):
    """Something the admin asked for that cannot be said, in their words."""


def settings() -> list[dict]:
    """Today's settings, then `STEPS`."""
    from tts import CHATTERBOX_GENERATION as now

    rows = [{"id": "today", "label": "Today",
             "exaggeration": now["exaggeration"], "cfg_weight": now["cfg_weight"],
             "today": True}]
    rows += [{"id": sid, "label": label, "exaggeration": e, "cfg_weight": c,
              "today": False} for sid, label, e, c in STEPS
             if (e, c) != (now["exaggeration"], now["cfg_weight"])]
    return rows


def generation_for(setting: str = "", exaggeration: Optional[float] = None,
                   cfg_weight: Optional[float] = None) -> dict:
    """The two numbers of one take: a named setting's, or the admin's own.
    Raises `TrialError` for an unknown name or a number out of bounds."""
    from tts import generation_with

    if exaggeration is None and cfg_weight is None:
        # A step equal to today's is not drawn twice, but is still asked by
        # name (`VOICE_REGISTER`, a saved trial).
        rows = settings() + [{"id": sid, "exaggeration": e, "cfg_weight": c}
                             for sid, _, e, c in STEPS]
        row = next((r for r in rows if r["id"] == (setting or "today")), None)
        if row is None:
            raise TrialError(f"{setting!r} is not one of the trial's settings.")
        asked = {"exaggeration": row["exaggeration"], "cfg_weight": row["cfg_weight"]}
    else:
        now = settings()[0]
        asked = {"exaggeration": now["exaggeration"] if exaggeration is None else exaggeration,
                 "cfg_weight": now["cfg_weight"] if cfg_weight is None else cfg_weight}
    try:
        checked = generation_with(asked)
    except ValueError as exc:
        raise TrialError(str(exc)[:1].upper() + str(exc)[1:] + ".") from exc
    return {name: checked[name] for name in asked}


def text_for(passage: str = "", wording: str = "written", text: str = "") -> str:
    """The words of one take: an admin's own, else a passage's wording."""
    own = (text or "").strip()
    if own:
        if len(own) > MAX_CHARACTERS:
            raise TrialError(
                f"That is {len(own)} characters; a trial says at most "
                f"{MAX_CHARACTERS}, about a minute.")
        return own
    found = next((p for p in (*PASSAGES, CANAL) if p["id"] == passage), None)
    if found is None:
        raise TrialError(f"{passage!r} is not one of the trial's passages.")
    if wording not in WORDINGS:
        raise TrialError(f"{wording!r} is not a wording; use written or voiced.")
    if wording not in found:
        raise TrialError(f"The {found['label']} passage has one wording: voiced.")
    return found[wording]


#: How a passage may be cut (§975), `VOICE_CHUNKING`'s three as they sound at
#: their best: one sentence at a time (what most of an episode got until §1002),
#: about 28 words, or a section at a time, as now. A blank line starts a section.
CUTS = ("alone", "joined", "thought")


def chunks(text: str, cut: str = "joined") -> list[str]:
    """The words of `pieces`."""
    return [said for said, _ in pieces(text, cut)]


def pieces(text: str, cut: str = "joined") -> list[tuple]:
    """`(words, whether they open a section)`: `text` as an episode would hand
    it to the voice, chunk by chunk: the stream's sentence cut, the assembler's sizes (its clock stopped, so the
    wait timer never fires), then the respelling and `speakable`."""
    if cut not in CUTS:
        raise TrialError(f"{cut!r} is not a way to cut; use {', '.join(CUTS)}.")
    import pronunciation
    from script_generator import SectionStart, clean_for_speech, split_sentences
    from speech_assembly import SpeechAssembler, by_thought
    from spoken_text import speakable

    assembler, made = SpeechAssembler(clock=lambda: 0.0), []
    for n, section in enumerate(text.split("\n\n")):
        sentences = split_sentences(clean_for_speech(section))
        if cut == "joined":
            for i, sentence in enumerate(sentences):
                made += assembler.offer(SectionStart(sentence) if n and not i else sentence)
        else:
            groups = [[s] for s in sentences] if cut == "alone" else by_thought(sentences)
            made += [(" ".join(g), bool(n) and not i) for i, g in enumerate(groups)]
    if cut == "joined":
        made = [(c.text, c.starts_section) for c in made + assembler.flush()]
    made = [(speakable(pronunciation.respell(c)).strip(), opens) for c, opens in made]
    return [piece for piece in made if piece[0]]


def voice_for(voice: str = "") -> str:
    """The bank voice a take is said in: the one named, else the house
    voice. "" only while the bank is empty (the built-in recording)."""
    import voice_bank

    slug = voice_bank.slug_of(voice) if voice else ""
    if slug and not voice_bank.is_default(slug):
        if voice_bank._tried(slug):     # a recording not in the bank yet (§982)
            return slug
        if slug not in {v.slug for v in voice_bank.own_catalogue()}:
            raise TrialError(f"{slug!r} is not a voice in the bank.")
        return slug
    return voice_bank.own_house_slug()


async def _say(text: str, voice: str, generation: dict, ask: Optional[dict] = None):
    """(pcm, rate) for one chunk from whatever speaks here. `ask` names the
    seed of a second reading and is told whether it was used (§978)."""
    import voice_check
    from tts import ChatterboxEngine, own_engine

    engine = own_engine()
    more = {"ask": ask} if ask else {}
    if hasattr(engine, "trial"):
        pcm = await engine.trial(text, voice or None, generation, **more)
        return pcm, engine.sample_rate
    if isinstance(engine, ChatterboxEngine):
        pcm = await engine.synth(text, wpm=0.0, voice=voice or None,
                                 generation=generation, **more)
        return pcm, engine.sample_rate
    raise voice_check.VoiceCheckUnavailable(
        "No voice speaks on this server (the placeholder tone is playing), so "
        "there is nothing to hear. The trial needs the Chatterbox worker.")


async def _matched(chunk: str, voice: str, generation: dict, gate, first: tuple) -> bytes:
    """`first` or, when it does not match the takes before it, the best of it
    and two more readings: `VOICE_GATE` with two retakes, as an episode has it
    (`pipeline._matched`)."""
    from tts import chunk_seed

    (pcm, rate), tries = first, 0
    best = await asyncio.to_thread(gate.judge, pcm, rate, chunk)
    while best.faults and tries < 2 and not gate.stuck:
        tries += 1
        ask = {"seed": chunk_seed(f"retake {tries}", chunk)}
        try:
            again, rate = await _say(chunk, voice, generation, ask)
        except Exception as exc:  # noqa: BLE001 - there is a take already
            log.warning("trial: could not be read again (%s)", exc)
            break
        if ask.get("seed_used") is None:
            gate.stuck = True
            break
        gate.retakes += 1
        judged = await asyncio.to_thread(gate.judge, again, rate, chunk)
        if judged.cost < best.cost:
            pcm, best = again, judged
    gate.accept(best)
    gate.kept_failing += bool(best.faults)
    return pcm


def numbers(takes: list) -> dict:
    """How steady one reading was, from its first takes `[(pcm, rate, words)]`
    exactly as the voice made them - before any retake, levelling or trimming,
    which would hide what the setting did. `judged` counts the takes with
    enough speech to say; the two `_in` counts are of those. {} when nothing
    could be measured."""
    import statistics

    import take_gate
    import voice_numbers as N

    every = [N.take(N.from_pcm(pcm), rate, words) for pcm, rate, words in takes]
    good = [m for m in every if m.get("speech_seconds", 0) >= take_gate.ENOUGH_SPEECH
            and "pitch" in m and m.get("syllables_a_second")]
    if not good:
        return {}
    middle = lambda name: statistics.median(m[name] for m in good if name in m)  # noqa: E731
    pitch, pace = middle("pitch"), middle("syllables_a_second")
    off = [m["pitch"] - pitch for m in good]
    return {
        "judged": len(good), "pitch_hz": round(2 ** (pitch / 12)), "pace": round(pace, 2),
        "pitch_in": sum(abs(o) <= N.PITCH_GATE for o in off),
        "pace_in": sum(abs(m["syllables_a_second"] / pace - 1) <= N.PACE_GATE for m in good),
        "furthest": round(max(abs(o) for o in off), 1),
        "pitch_range": round(middle("pitch_range"), 1),
        # How far each reading falls from its start to its end (§982): the
        # plan's test of a new recording. None when no take had both ends.
        "arc": round(middle("arc"), 1) if any("arc" in m for m in good) else None,
    }


#: /admin's before and after (§983), each the same reading, packed as an
#: episode is: `(the chain's own numbers or None for no chain, Opus's mode)`.
#: "now" is how every episode sounded before, "clear" what they get.
FINISHES = {"now": (None, "voip"), "finished": ({}, "voip"), "warm": ({"warmth": 2.5}, "lowdelay"),
            "louder": ({"lufs": -14.0}, "lowdelay"), "clear": ({}, "lowdelay")}


def _lufs(audio: bytes, rate: int) -> Optional[float]:
    import finishing
    import voice_numbers as N

    try:
        found = finishing.loudness(finishing.blocks(N.from_pcm(audio), rate))
    except Exception:  # noqa: BLE001 - a take is heard without its numbers
        log.exception("a trial take's loudness could not be measured")
        return None
    return None if found is None else round(found, 1)


async def take(passage: str = "", wording: str = "written", text: str = "",
               voice: str = "", setting: str = "",
               exaggeration: Optional[float] = None,
               cfg_weight: Optional[float] = None,
               speed: float = 1.0, cut: str = "joined",
               temperature: Optional[float] = None,
               finished: bool = False, finish: str = "",
               trimmed: bool = False) -> dict:
    """One take: the words, the voice and the two settings, and its audio.

    `speed` (§925, P2.5) plays the take as a voice listed in `voice_speed`
    would be played: through the pace leveller, one stretch, clamped.
    `temperature` (§978) is how far each draw may stray; None is today's.
    `finished` (§979) joins and checks the takes as `VOICE_SEAMS` and
    `VOICE_GATE` with two retakes would. `finish` (§983) names one of `FINISHES`.
    `trimmed` (§984) is `VOICE_SEAMS` alone, with nothing read again.

    Raises `TrialError` (the request), `voice_check.VoiceCheckUnavailable`
    (nothing speaks) or the voice's own error. Keeps nothing."""
    import audio_codec
    import finishing
    import pace_level
    import seams
    import take_gate
    import voice_check
    from audio_utils import silence
    from config import settings as config
    from pipeline import SENTENCE_GAP

    if finish and finish not in FINISHES:
        raise TrialError(f"{finish!r} is not a finish; use {', '.join(FINISHES)}.")
    words = text_for(passage, wording, text)
    generation = generation_for(setting, exaggeration, cfg_weight)
    if temperature is not None:
        from tts import generation_with

        try:
            generation["temperature"] = generation_with(
                {"temperature": temperature})["temperature"]
        except ValueError as exc:
            raise TrialError(str(exc)[:1].upper() + str(exc)[1:] + ".") from exc
    slug = voice_for(voice)
    cuts = pieces(words, cut)
    said = [c for c, _ in cuts]
    if not said:
        raise TrialError("There are no words there to say.")
    leveller = pace_level.PaceLeveller()
    audio, rate, firsts, played = b"", 24000, [], []
    gate = take_gate.Gate(levelled=config.pace_level_max if config.pace_level else 0.0)
    clips = seams.Seams()
    chain, packing = FINISHES.get(finish, (None, ""))
    last = finishing.Finish(**chain) if chain is not None else None
    inside, between = ((seams.inserted(config.seam_gap), seams.inserted(config.seam_section_gap))
                       if finished or trimmed else
                       (SENTENCE_GAP, max(SENTENCE_GAP, float(config.section_gap))))
    for n, (chunk, opens) in enumerate(cuts):
        pcm, rate = await _say(chunk, slug, generation)
        firsts.append((pcm, rate, chunk))
        if finished:
            pcm = await _matched(chunk, slug, generation, gate, (pcm, rate))
        pcm = leveller.level(pcm, rate, chunk, speed)
        played.append((pcm, rate, chunk))
        if n:
            audio += silence(between if opens else inside, rate)
        if finished or trimmed:
            pcm = clips.tidy(pcm, rate)
        if last:
            pcm = await asyncio.to_thread(last.clip, pcm, rate)
        audio += pcm
    if finish:
        audio = await asyncio.to_thread(audio_codec.as_heard, audio, rate, packing)
    try:
        measured = await asyncio.to_thread(numbers, firsts)
    except Exception:  # noqa: BLE001 - a take is heard without its numbers
        log.exception("a trial take could not be measured")
        measured = {}
    seconds = len(audio) / float(rate * 2) if rate else 0.0
    count = len(words.split())
    today = settings()[0]
    return {
        "voice": slug, "generation": generation, "speed": speed, "cut": cut,
        "today": temperature is None and all(generation[k] == today[k] for k in generation),
        "sent": said, "chunks": len(said), "words": count,
        "finished": finished, "finish": finish,
        "lufs": await asyncio.to_thread(_lufs, audio, rate), "numbers": measured, "retakes": gate.retakes,
        "kept_failing": gate.kept_failing, "retakes_ignored": gate.stuck,
        "seconds": round(seconds, 1), "talking": await asyncio.to_thread(_talking, played),
        # Higher exaggeration reads faster; this is how much.
        "wpm": round(count / seconds * 60) if seconds else None,
        "audio": "data:audio/wav;base64," + base64.b64encode(
            voice_check.wav(audio, rate)).decode("ascii"),
    }


#: The same three sentences for every take of /admin's Voice speed card
#: (§925, P2.5): a figure, a name and a turn, so a stretch that smears
#: consonants or rushes a number is heard.
SPEED_SENTENCES = (
    "The Eagles won 31 to 17 on Sunday, and Jalen Hurts threw for three "
    "hundred yards. Nobody expected the defence to hold in the fourth "
    "quarter. It did, twice, on fourth down."
)


#: Three short sections for /admin's Pauses card (§931, P5.1/P5.4): a lede,
#: a nut graf and a close, so the pause between sections and the silence
#: after the last sentence are heard where an episode has them.
PAUSE_SECTIONS = (
    "The Eagles beat Dallas 31 to 17 on Sunday. Jalen Hurts threw for 300 yards.",
    "It puts them two games clear in the division with four to play.",
    "They host the Giants next Sunday at 1 p.m.",
)


async def take_pauses(section_gap: float, tail: float, voice: str = "",
                      seams: bool = False) -> dict:
    """The three sections said as an episode says them: 0.12 s between
    sentences, `section_gap` between sections, `tail` of silence after the
    close. With `seams` (§976) every clip is trimmed, levelled and faded, and
    the gaps are what is heard: `section_gap` between sections, `SEAM_GAP`
    inside one. Changes nothing a listener hears; keeps nothing."""
    import seams as seams_mod
    import voice_check
    from config import settings as config
    from audio_utils import silence

    slug = voice_for(voice)
    generation = generation_for()
    audio, rate, clips = b"", 24000, seams_mod.Seams()
    between = seams_mod.inserted(config.seam_gap) if seams else 0.12
    section_gap_put = seams_mod.inserted(section_gap) if seams else section_gap
    for index, section in enumerate(PAUSE_SECTIONS):
        if index:
            audio += silence(max(0.0, section_gap_put - between), rate)
        for chunk in chunks(section):
            pcm, rate = await _say(chunk, slug, generation)
            audio += (clips.tidy(pcm, rate) if seams else pcm) + silence(between, rate)
    audio += silence(max(0.0, tail - between - (seams_mod.PAD_SECONDS if seams else 0)), rate)
    return {"voice": slug, "section_gap": section_gap, "tail": tail, "seams": seams,
            "seconds": round(len(audio) / float(rate * 2), 1),
            "audio": "data:audio/wav;base64," + base64.b64encode(
                voice_check.wav(audio, rate)).decode("ascii")}


async def take_recording(audio: bytes, rights: dict, **asked) -> dict:
    """`take`, in a recording that is not in the bank (§982, Packet 7). The
    recording is held for this take and kept nowhere on the app."""
    import voice_bank

    with voice_bank.trying(audio, rights) as slug:
        return await take(**{**asked, "voice": slug})


#: How much quicker the recording a voice copies is played to it on /admin's
#: Pace card. The voice takes on only part of it (§984).
QUICKER_RECORDING = 1.25
#: /admin's Pace card (§984, §993): one reading, five paces. Each is `(its
#: speed as voiced, or None for the voice's own, times that, trimmed pauses or
#: None for the setting, a quicker recording)`. "now" is what listeners hear.
PACES = {
    "was": (1.0, 1.0, False, False),
    "pauses": (1.0, 1.0, True, False),
    "now": (None, 1.0, None, False),
    "recording": (1.0, 1.0, True, True),
    "stretched": (None, 1.12, True, False),
}


def _talking(played: list) -> Optional[float]:
    """Syllables a second while speaking, pauses not counted, as played."""
    import voice_numbers as N

    try:
        takes = [N.take(N.from_pcm(p), rate, words) for p, rate, words in played]
        speaking = sum(t["speech_seconds"] for t in takes)
        said = sum(N.syllables(N.said(words)) for _, _, words in played)
        return round(said / speaking, 1) if speaking else None
    except Exception:  # noqa: BLE001 - heard without its number
        log.warning("a take's pace could not be measured", exc_info=True)
        return None


def _quicker(slug: str) -> tuple:
    """(recording, rights) of a bank voice with its recording played
    `QUICKER_RECORDING` times as fast, the pitch unmoved."""
    import pace_level
    import voice_bank
    from reference_takes import pcm_of, wav_of

    held = voice_bank.bank().recording(slug) if slug else None
    if held is None:
        raise TrialError("This voice's recording is not in the bank, so it "
                         "cannot be tried quicker.")
    x, rate = pcm_of(held[0])
    quick = pace_level.stretch((x.clip(-1, 1) * 32767).astype("<i2").tobytes(), rate,
                               QUICKER_RECORDING)
    import voice_numbers

    return wav_of(voice_numbers.from_pcm(quick), rate), held[1]


async def take_pace(voice: str = "", pace: str = "now", passage: str = "canal") -> dict:
    """One reading at one of `PACES`, finished and packed as an episode is.
    Changes nothing: a recording tried quicker is held for this take only."""
    import episode_length
    import voice_bank
    from config import settings as config

    if pace not in PACES:
        raise TrialError(f"{pace!r} is not a pace; use {', '.join(PACES)}.")
    own, times, trimmed, quicker = PACES[pace]
    slug = voice_for(voice)
    asked = dict(passage=passage, wording="voiced", finish="clear",
                 trimmed=config.voice_seams if trimmed is None else trimmed,
                 speed=times * (own or episode_length.voice_speed(slug)))
    if not quicker:
        return {**await take(voice=slug, **asked), "pace": pace}
    recording, rights = await asyncio.to_thread(_quicker, slug)
    try:
        with voice_bank.trying(recording, rights) as tried:
            return {**await take(voice=tried, **asked), "voice": slug, "pace": pace}
    except voice_bank.VoiceBankError as exc:
        raise TrialError(f"Its recording cannot be tried quicker: {exc}") from exc


def speed_trials() -> list:
    """What /admin's Voice speed card offers: each voice with a proposed
    speed, at 1.0 and at that speed, and whether it is on yet."""
    import episode_length
    import voice_bank

    cfg = episode_length.config()
    proposed = cfg.get("voice_speed_proposed") or {}
    live = cfg.get("voice_speed") or {}
    known = {v.slug: v.label for v in voice_bank.own_catalogue()}
    return [{"voice": slug, "label": known.get(slug, slug),
             "in_bank": slug in known, "proposed": float(speed),
             "live": float(live.get(slug, 1.0))}
            for slug, speed in proposed.items()]


def describe() -> dict:
    """What the page draws before anything is said."""
    import voice_bank
    import voice_register
    from tts import GENERATION_BOUNDS

    return {
        "settings": settings(),
        "bounds": {k: list(v) for k, v in GENERATION_BOUNDS.items()},
        "passages": [{"id": p["id"], "label": p["label"],
                      "written": p["written"], "voiced": p["voiced"]}
                     for p in PASSAGES] + [dict(CANAL)],
        "test_passages": list(TEST_PASSAGES),
        "voices": [{"slug": v.slug, "label": v.label}
                   for v in voice_bank.own_catalogue()],
        "house": voice_bank.own_house_slug(),
        "max_characters": MAX_CHARACTERS,
        "register": voice_register.describe(),
    }
