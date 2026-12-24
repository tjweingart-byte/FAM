"""A new voice's recorded takes, checked and compared before any is a voice.

Packet 7 of the voice quality plan (PROBLEMS.md §982, `docs/REFERENCE_VOICE.md`).
The recording sets a voice's tone, pace and energy; exaggeration and cfg_weight
only push around it. So a speaker records 8 to 10 takes of `SCRIPT`, and this
says which are worth hearing cloned: `tidy` trims each to its first and last
word, `check` measures it against the plan's brief. It decides nothing. The
clone is what matters, and an ear judges that (/admin's "Try a new recording").

Nothing here stores a recording (the worker that clones one holds a copy, as it
does of a bank voice). `voice_bank.trying` holds the one being heard
for as long as it is being said, and refuses it without the same rights record
a bank voice needs.
"""
from __future__ import annotations

import io
import wave

import numpy as np

import voice_bank
import voice_numbers as N

#: What the speaker reads (the plan's Appendix B). Never spoken in an episode:
#: only its delivery is copied.
SCRIPT = (
    "Hey, good to have you. Here's what's worth knowing today. Three stories "
    "are moving fast this morning, and one of them is going to surprise you. "
    "I'll keep it short, I'll keep it clear, and I'll tell you exactly why it "
    "matters. Ready? Let's get into it.")

#: The brief's length. A take outside it reads the script too fast or too slow,
#: and the clone inherits the speed.
SECONDS = (13.0, 15.0)
#: Chatterbox copies the delivery from this much of the start.
DELIVERY_SECONDS = 6.0
#: Kept after the last word, so its end is not clipped.
KEEP_TAIL = 0.15
#: The checks below are first settings, not measurements: no FAM recording made
#: to this brief exists yet. Each only says "listen for this".
LONGEST_PAUSE = 0.7        # "a beat at each full stop, no more"
NOISE_BELOW_SPEECH = 35.0  # dB: a quiet room is 40 or more
LEVEL_DRIFT = 3.0          # dB between the first six seconds and the rest
FLAT_SEMITONES = 6.0       # the plan's own floor for pitch range is 6.3
CLIPPED_RUN = 3            # samples in a row at the ceiling


def pcm_of(audio: bytes) -> tuple:
    """(samples, rate) of a 16-bit WAV, one channel."""
    with wave.open(io.BytesIO(audio)) as wav:
        rate, channels = wav.getframerate(), wav.getnchannels()
        x = N.from_pcm(wav.readframes(wav.getnframes()))
    return (x[: len(x) // channels * channels].reshape(-1, channels).mean(axis=1)
            if channels > 1 else x), rate


def wav_of(x: np.ndarray, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


def _sixteen_bit(audio: bytes) -> bool:
    try:
        with wave.open(io.BytesIO(audio)) as wav:
            return wav.getsampwidth() == 2
    except (wave.Error, EOFError):
        return False


def tidy(audio: bytes) -> tuple:
    """`(wav, clipped)`: the take from its first word to its last, one channel
    of 16-bit WAV at its own rate, otherwise as recorded: raised only if the
    bank would refuse it as quiet. `clipped` is counted on the original.
    Raises `VoiceBankError` for a file that cannot be a voice."""
    if not _sixteen_bit(audio):
        # A Voice Memo's M4A, or the 24-bit WAV most recorders write.
        audio = voice_bank.to_wav(audio) or audio
    if not _sixteen_bit(audio):
        voice_bank.check_recording(audio)   # says why, in its own words
        raise voice_bank.VoiceBankError("this file could not be read; export "
                                        "it as a WAV or an M4A")
    x, rate = pcm_of(audio)
    full = np.abs(x) >= 0.999
    clipped = sum(b - a >= CLIPPED_RUN for a, b in N.runs(full))
    if not len(x) or not np.any(x):
        raise voice_bank.VoiceBankError("there is nothing in the recording")
    spoken = np.flatnonzero(N.speech(N.level_db(x, rate)))
    if not len(spoken):
        raise voice_bank.VoiceBankError("no speech was found in the recording")
    start = max(0.0, spoken[0] * N.HOP - voice_bank.KEEP_LEAD)
    end = (spoken[-1] + 1) * N.HOP + KEEP_TAIL
    kept, _ = voice_bank.prepare_upload(wav_of(x[int(start * rate): int(end * rate)], rate))
    voice_bank.check_recording(kept)
    return kept, clipped


def check(audio: bytes, clipped: int = 0) -> dict:
    """The numbers of one tidied take and what to listen for, in words."""
    x, rate = pcm_of(audio)
    take = N.take(x, rate, SCRIPT)
    db = N.level_db(x, rate)
    on = N.speech(db)
    cut = int(DELIVERY_SECONDS / N.HOP)

    def level(part: slice):
        loud = db[part][on[part]]
        return float(10 * np.log10(np.mean(10 ** (loud / 10)))) if len(loud) else None

    first, rest = level(slice(0, cut)), level(slice(cut, None))
    drift = round(first - rest, 1) if first is not None and rest is not None else None
    # The room is what is left at the quietest moment: the script has eight
    # full stops. Not "between the words", since a loud room counts as speech.
    hush = np.convolve(10 ** (db / 10), np.ones(15) / 15, "valid")
    noise = round(take["level_db"] - float(10 * np.log10(hush.min())), 1)
    opening = N.take(x[: int(DELIVERY_SECONDS * rate)], rate)
    longest = max(take["pauses"], default=0.0)
    said = []
    if not SECONDS[0] <= take["seconds"] <= SECONDS[1]:
        said.append(f"{take['seconds']:.1f} s long, not 13 to 15: the clone "
                    f"will read {'fast' if take['seconds'] < SECONDS[0] else 'slowly'}")
    if clipped:
        said.append(f"too loud in {clipped} place{'s' if clipped > 1 else ''}: record it again, quieter")
    if longest > LONGEST_PAUSE:
        said.append(f"a pause of {longest:.1f} s")
    if noise < NOISE_BELOW_SPEECH:
        said.append("the room can be heard behind the voice")
    if drift is not None and abs(drift) > LEVEL_DRIFT:
        said.append("starts louder than it ends" if drift > 0 else
                    "starts quieter than it ends: no warm-up")
    moves = opening.get("pitch_range")
    if moves is not None and moves < FLAT_SEMITONES:
        said.append("flat in the first six seconds, the part the clone copies")
    return {"seconds": round(take["seconds"], 1), "sample_rate": rate,
            "level_db": take["level_db"], "noise_below": noise, "drift": drift,
            "longest_pause": longest, "clipped": clipped,
            "pace": take.get("syllables_a_second"),
            "pitch_range": take.get("pitch_range"), "opening_range": moves,
            "listen_for": said}
