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
the same respelling and `speakable`, the same seed per chunk, and the same
pace levelling - so the only differences between two takes are the ones on
their labels. It is **kept nowhere**: not in the cache, the audio store or
the voice checks.

Nothing here changes `CHATTERBOX_GENERATION`. The settings are the voice,
and about 1,800 respellings were tuned by ear on today's; a setting that
sounds better here is adopted by changing those numbers on purpose, with
the worker rebuilt (`docs/voice_expression.md`).
"""
from __future__ import annotations

import base64
from typing import Optional

#: Steps to hear beside today's, least feeling first, as (id, label,
#: exaggeration, cfg_weight). Today's is read from `tts.CHATTERBOX_GENERATION`
#: by `settings()`, so the row marked "today" is always what episodes get;
#: a step equal to today's is not listed twice. "neutral" is what every
#: episode was read at before §812, kept so the change can be heard again;
#: "lively" is what every episode was read at from §812 to §854.
STEPS = (
    ("neutral", "The old neutral", 0.5, 0.5),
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
    found = next((p for p in PASSAGES if p["id"] == passage), None)
    if found is None:
        raise TrialError(f"{passage!r} is not one of the trial's passages.")
    if wording not in WORDINGS:
        raise TrialError(f"{wording!r} is not a wording; use written or voiced.")
    return found[wording]


#: How a passage may be cut (§975), `VOICE_CHUNKING`'s three as they sound at
#: their best: one sentence at a time (what most of an episode gets today),
#: about 28 words, or a section at a time. A blank line starts a section.
CUTS = ("alone", "joined", "thought")


def chunks(text: str, cut: str = "joined") -> list[str]:
    """`text` as an episode would hand it to the voice, chunk by chunk: the
    stream's sentence cut, the assembler's sizes (its clock stopped, so the
    wait timer never fires), then the respelling and `speakable`."""
    if cut not in CUTS:
        raise TrialError(f"{cut!r} is not a way to cut; use {', '.join(CUTS)}.")
    import pronunciation
    from script_generator import clean_for_speech, split_sentences
    from speech_assembly import SpeechAssembler, by_thought
    from spoken_text import speakable

    if cut == "joined":
        assembler = SpeechAssembler(clock=lambda: 0.0)
        made = []
        for sentence in split_sentences(clean_for_speech(text)):
            made += assembler.offer(sentence)
        made = [c.text for c in made + assembler.flush()]
    else:
        made = []
        for section in text.split("\n\n"):
            sentences = split_sentences(clean_for_speech(section))
            made += (sentences if cut == "alone" else
                     [" ".join(group) for group in by_thought(sentences)])
    return [said for said in
            (speakable(pronunciation.respell(c)).strip() for c in made) if said]


def voice_for(voice: str = "") -> str:
    """The bank voice a take is said in: the one named, else the house
    voice. "" only while the bank is empty (the built-in recording)."""
    import voice_bank

    slug = voice_bank.slug_of(voice) if voice else ""
    if slug and not voice_bank.is_default(slug):
        if slug not in {v.slug for v in voice_bank.catalogue()}:
            raise TrialError(f"{slug!r} is not a voice in the bank.")
        return slug
    return voice_bank.house_slug()


async def _say(text: str, voice: str, generation: dict):
    """(pcm, rate) for one chunk from whatever speaks here."""
    import voice_check
    from tts import ChatterboxEngine, build_engine

    engine = build_engine()
    if hasattr(engine, "trial"):
        pcm = await engine.trial(text, voice or None, generation)
        return pcm, engine.sample_rate
    if isinstance(engine, ChatterboxEngine):
        pcm = await engine.synth(text, wpm=0.0, voice=voice or None,
                                 generation=generation)
        return pcm, engine.sample_rate
    raise voice_check.VoiceCheckUnavailable(
        "No voice speaks on this server (the placeholder tone is playing), so "
        "there is nothing to hear. The trial needs the Chatterbox worker.")


async def take(passage: str = "", wording: str = "written", text: str = "",
               voice: str = "", setting: str = "",
               exaggeration: Optional[float] = None,
               cfg_weight: Optional[float] = None,
               speed: float = 1.0, cut: str = "joined",
               temperature: Optional[float] = None) -> dict:
    """One take: the words, the voice and the two settings, and its audio.

    `speed` (§925, P2.5) plays the take as a voice listed in `voice_speed`
    would be played: through the pace leveller, one stretch, clamped.
    `temperature` (§978) is how far each draw may stray; None is today's.

    Raises `TrialError` (the request), `voice_check.VoiceCheckUnavailable`
    (nothing speaks) or the voice's own error. Keeps nothing."""
    import pace_level
    import voice_check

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
    said = chunks(words, cut)
    if not said:
        raise TrialError("There are no words there to say.")
    leveller = pace_level.PaceLeveller()
    audio, rate = b"", 24000
    for chunk in said:
        pcm, rate = await _say(chunk, slug, generation)
        audio += leveller.level(pcm, rate, chunk, speed)
    seconds = len(audio) / float(rate * 2) if rate else 0.0
    count = len(words.split())
    today = settings()[0]
    return {
        "voice": slug, "generation": generation, "speed": speed, "cut": cut,
        "today": temperature is None and all(generation[k] == today[k] for k in generation),
        "sent": said, "chunks": len(said), "words": count,
        "seconds": round(seconds, 1),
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


def speed_trials() -> list:
    """What /admin's Voice speed card offers: each voice with a proposed
    speed, at 1.0 and at that speed, and whether it is on yet."""
    import episode_length
    import voice_bank

    cfg = episode_length.config()
    proposed = cfg.get("voice_speed_proposed") or {}
    live = cfg.get("voice_speed") or {}
    known = {v.slug: v.label for v in voice_bank.catalogue()}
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
                     for p in PASSAGES],
        "voices": [{"slug": v.slug, "label": v.label}
                   for v in voice_bank.catalogue()],
        "house": voice_bank.house_slug(),
        "max_characters": MAX_CHARACTERS,
        "register": voice_register.describe(),
    }
