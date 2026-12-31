"""The bank of voices: several cloned voices, one of them chosen per episode.

PROBLEMS.md §147. FAM had one voice - one reference recording that
Chatterbox clones - and the owner asked for a bank of them:

* **On searchFAM the listener chooses.** A voice is a setting of theirs,
  changed on the search page (the button between the length and "attach
  link") or under Listening in Settings. It is kept here per listener, so a
  choice made on one visit is the voice of the next search too.
* **Everywhere else FAM chooses, at random, once per episode.** A myFAM tile,
  a DailyFAM edition, a Trending episode: none of them offer a voice picker,
  and each is spoken in a voice drawn from this bank. Once, and kept beside
  the script (`scripts.voice`), because the audio of a cached episode is kept
  per voice (§132) - a new draw on every play would voice every replay again
  on the GPU, which is exactly the bill §132 exists to stop.

## What a bank voice is

A reference recording and the rights to clone it, stored **in the app's
database** (`VOICE_BANK_DB`) rather than on the GPU. That is the whole point
of keeping it here: the voice runs on a rented pod that is replaced without
notice (§112), and a bank that lived on the pod would be lost with it. The
app is where the recordings are durable; the worker is where they are used.

So the worker is told *which* voice by id and fingerprint, and keeps its own
copy under `~/.fam/voices/bank/`. When it has never heard of one it says so
(`MISSING_MARKER`) and the app sends the recording once, with its rights
record, on the retry - one upload per voice per worker, never per sentence.

The original voice - the reference recording every worker is built with -
is **not part of the bank** (PROBLEMS.md §703, at the owner's direction). It
was once listed first, without being a row, so /admin could not remove it.
Now the bank is its rows and nothing else: a request that names no voice is
spoken in the house voice (`house_slug`, the bank's oldest), and the built-in
recording speaks only while the bank holds no voice at all, because something
has to.

## Rights

A cloned voice is somebody's voice. A recording is refused unless its rights
record clears the same three fields `ChatterboxEngine.rights_cleared` asks of
the default one (consent, commercial use, synthetic voice cleared), and the
record travels with the recording, so the worker's own gate checks it again.
"""
from __future__ import annotations

import base64
import contextlib
import contextvars
import hashlib
import io
import json
import logging
import random
import re
import sqlite3

import db as store_db
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import voice_store
from paths import data_path

log = logging.getLogger(__name__)

#: What a worker says when it is asked for a bank voice it has no copy of. The
#: app looks for exactly this string, attaches the recording and asks again.
MISSING_MARKER = "voice-not-on-worker"

#: The fields a rights record must clear. The same three the default voice's
#: record is checked for (`tts.ChatterboxEngine.rights_cleared`).
RIGHTS_FIELDS = ("consent", "commercial_use", "synthetic_voice_cleared")

#: A voice id is a slug: it is part of an audio cache key and a file name.
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

#: A reference recording is seconds of speech. Anything bigger is a mistake,
#: and it would be sent to a worker whole.
MAX_REFERENCE_BYTES = 8 * 1024 * 1024

#: What a listener sees for a reference recording, by its file's name. The
#: default voice is `reference_3.wav`, and on screen it is a person - "Ian" -
#: rather than the product's own name (the 27/09 packet). A recording not
#: listed here is shown as `DEFAULT_LABEL`.
REFERENCE_LABELS = {"reference_3": "Ian"}

#: The label for a default recording `REFERENCE_LABELS` does not name.
DEFAULT_LABEL = "FAM"


def default_label() -> str:
    """The default voice's name on screen: "Ian" for reference_3."""
    return REFERENCE_LABELS.get(default_slug(), DEFAULT_LABEL)


class VoiceBankError(ValueError):
    """A voice could not be added, phrased for whoever is adding it."""


@dataclass(frozen=True)
class BankVoice:
    slug: str
    label: str
    description: str = ""
    sha256: str = ""
    added: float = 0.0
    default: bool = False

    def as_dict(self) -> dict:
        return {"slug": self.slug, "label": self.label,
                "description": self.description, "default": self.default}


# ---------------------------------------------------------------------------
# Ids
# ---------------------------------------------------------------------------
def slug_of(voice: Optional[str]) -> str:
    """The bank slug in a voice id: "remote:nova" and "nova" are both "nova"."""
    text = (voice or "").strip()
    if ":" in text:
        text = text.split(":", 1)[1]
    return text.lower()


def default_slug() -> str:
    """The default voice's slug: its reference recording's name."""
    try:
        from tts import ChatterboxEngine

        return ChatterboxEngine.reference_path().stem.lower()
    except Exception:  # noqa: BLE001 - a name, never a reason to fail
        return "reference_3"


def is_default(voice: Optional[str]) -> bool:
    """Whether `voice` names no bank voice: nothing, or the built-in
    recording. What that is spoken in is `house_slug`'s to say (§703)."""
    slug = slug_of(voice)
    return not slug or slug == "default" or slug == default_slug()


def _hosted() -> list["BankVoice"]:
    """Mistral's voices while it reads to everybody (§1010), else []: then
    the voices every surface lists and draws from are its, and the recordings
    in the bank wait here for FAM's own voice."""
    import mistral_voice

    if not mistral_voice.for_listeners():
        return []
    return [BankVoice(slug, mistral_voice.VOICES[slug]["name"],
                      mistral_voice.VOICES[slug]["about"]) for slug in mistral_voice.cast()]


def house_slug() -> str:
    """The voice that speaks when none is named, whoever reads to listeners."""
    hosted = _hosted()
    return hosted[0].slug if hosted else own_house_slug()


def own_house_slug() -> str:
    """The bank voice that speaks when none is named (§703): the oldest in
    the bank, so it only moves when that voice is removed. "" while the bank
    is empty - then, and only then, the built-in recording speaks. Never
    raises: a bank that cannot be read is an empty one here, and the caller
    falls back to the recording every worker has."""
    try:
        voices = bank().voices()
    except Exception:  # noqa: BLE001 - the built-in recording still speaks
        log.exception("voice bank: could not read the bank")
        return ""
    return voices[0].slug if voices else ""


def check_rights(record: dict) -> None:
    if not isinstance(record, dict):
        raise VoiceBankError("the rights record must be an object")
    for field in RIGHTS_FIELDS:
        if str(record.get(field)).strip().lower() not in ("yes", "true"):
            raise VoiceBankError(
                f"the rights record does not clear {field!r}; a cloned voice "
                "is somebody's voice, and FAM does not clone it without "
                "consent, commercial use and synthetic voice all cleared")


#: What a reference recording must be to clone well (§176). Chatterbox takes
#: the accent and prosody from the *first six seconds*, so silence at the
#: start is conditioning spent on nothing - the default recording opened with
#: 1.3s of it, a fifth of that window - and a quiet or low-rate file gives it
#: less of the voice to hold on to, leaving more to the model's own prior.
MAX_LEAD_SILENCE = 0.5          # seconds before the first speech
MIN_LOUDNESS_DBFS = -32.0       # RMS of the speech, not of the whole file
MIN_SAMPLE_RATE = 16000
#: A frame is speech when it is this far above digital silence.
SILENCE_DBFS = -45.0
_FRAME_SECONDS = 0.02


def recording_stats(audio: bytes) -> dict:
    """Length, rate, leading silence, loudness and peak of a 16-bit WAV.

    Shared by the upload check below and `tools/master_reference.py`, so what
    the bank refuses and what the mastering tool fixes are the same numbers.
    Loudness and silence are None for anything but 16-bit PCM.
    """
    import numpy as np

    with wave.open(io.BytesIO(audio)) as wav:
        frames, rate = wav.getnframes(), wav.getframerate()
        width, channels = wav.getsampwidth(), wav.getnchannels()
        raw = wav.readframes(frames)
    stats = {"seconds": frames / float(rate or 1), "sample_rate": rate,
             "channels": channels, "lead_silence": None, "loudness_dbfs": None,
             "peak_dbfs": None}
    if width != 2 or not raw:
        return stats
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    hop = max(1, int(rate * _FRAME_SECONDS))
    usable = len(samples) // hop * hop
    if not usable:
        return stats
    frames_rms = np.sqrt(np.mean(samples[:usable].reshape(-1, hop) ** 2, axis=1))
    loud = frames_rms > 10 ** (SILENCE_DBFS / 20)
    first = int(np.argmax(loud)) if loud.any() else len(frames_rms)
    stats["lead_silence"] = first * hop / float(rate)
    speech = frames_rms[loud]
    if speech.size:
        rms = float(np.sqrt(np.mean(speech ** 2)))
        stats["loudness_dbfs"] = float(20 * np.log10(max(rms, 1e-9)))
    peak = float(np.max(np.abs(samples)))
    stats["peak_dbfs"] = float(20 * np.log10(max(peak, 1e-9)))
    return stats


#: What `master_recording` makes of an upload (§328): the first word this
#: long after the start, the speech at this level, the peak never above this.
KEEP_LEAD = 0.1
TARGET_DBFS = -20.0
PEAK_CEILING_DBFS = -1.0


def master_recording(audio: bytes) -> bytes:
    """The recording, trimmed to its first word and levelled. 16-bit PCM WAV
    in and out; anything else is returned unchanged for the check to judge.

    Shared by the admin upload (`prepare_upload`) and
    `tools/master_reference.py`, so the page and the tool make the same file.
    """
    import numpy as np

    stats = recording_stats(audio)
    if stats["lead_silence"] is None:
        return audio
    with wave.open(io.BytesIO(audio)) as wav:
        params = wav.getparams()
        raw = wav.readframes(wav.getnframes())
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    channels = params.nchannels
    rate = params.framerate

    cut = max(0.0, stats["lead_silence"] - KEEP_LEAD)
    samples = samples[int(cut * rate) * channels:]

    gain_db = 0.0
    if stats["loudness_dbfs"] is not None:
        gain_db = TARGET_DBFS - stats["loudness_dbfs"]
        gain_db = min(gain_db, PEAK_CEILING_DBFS - stats["peak_dbfs"])
    samples = np.clip(samples * (10 ** (gain_db / 20)), -1.0, 1.0)

    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes((samples * 32767.0).astype("<i2").tobytes())
    return out.getvalue()


def is_wav(audio: bytes) -> bool:
    """A RIFF/WAVE header - the only container the bank stores."""
    return len(audio) >= 12 and audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"


def to_wav(audio: bytes) -> Optional[bytes]:
    """Another recording (an iPhone or Mac Voice Memo's M4A, chiefly) decoded
    to 16-bit mono PCM WAV at its own sample rate, so the admin page takes
    what a phone records without a conversion step on the admin's machine.

    PyAV is already here for kept audio (`audio_codec.py`) and its wheel
    carries the AAC decoder, so the image needs no ffmpeg. Returns None when
    PyAV is missing or the bytes are not audio it can read; the caller then
    leaves the upload for `check_recording` to refuse in its own words. Stops
    decoding past `MAX_REFERENCE_BYTES` of PCM, which the check then refuses
    as too long, so a large file cannot fill memory.
    """
    if not audio or len(audio) > MAX_REFERENCE_BYTES:
        return None
    try:
        import av  # type: ignore
    except ImportError:
        return None
    pcm = bytearray()
    rate = 0
    try:
        with av.open(io.BytesIO(audio), mode="r") as container:
            if not container.streams.audio:
                return None
            stream = container.streams.audio[0]
            rate = int(stream.rate or stream.codec_context.sample_rate or 0)
            if not rate:
                return None
            resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
            for frame in container.decode(stream):
                for out in resampler.resample(frame):
                    pcm += bytes(out.planes[0])[: out.samples * 2]
                if len(pcm) > MAX_REFERENCE_BYTES:
                    break
            else:
                for out in resampler.resample(None):
                    pcm += bytes(out.planes[0])[: out.samples * 2]
    except Exception:  # noqa: BLE001 - not audio PyAV reads; the check says so
        return None
    if not pcm:
        return None
    wav_out = io.BytesIO()
    with wave.open(wav_out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(pcm))
    return wav_out.getvalue()


def prepare_upload(audio: bytes) -> tuple[bytes, Optional[dict]]:
    """An admin's upload, mastered only if the check would refuse it (§328).

    A recording that already starts on its first word at a usable level is
    kept byte for byte - a changed file is a changed voice. One that opens in
    silence or is quiet is trimmed and levelled, and what was done is
    returned so the page can say so: the admin listens to the voice that was
    kept, not the one they uploaded. A file that cannot be read is returned
    unchanged for `check_recording` to refuse in its own words.

    A recording that is not a WAV (an M4A from Voice Memos) is decoded to one
    first (`to_wav`), and `converted` says so: the kept voice is that WAV.
    """
    converted = None
    if not is_wav(audio):
        decoded = to_wav(audio)
        if decoded is None:
            return audio, None
        audio, converted = decoded, {"converted": True,
                                     "trimmed_seconds": 0.0, "gain_db": 0.0}
    try:
        stats = recording_stats(audio)
    except Exception:  # noqa: BLE001 - not a WAV; the check names why
        return audio, None
    lead, level = stats["lead_silence"], stats["loudness_dbfs"]
    if lead is None:
        return audio, converted
    silent = lead > MAX_LEAD_SILENCE
    quiet = level is not None and level < MIN_LOUDNESS_DBFS
    if not (silent or quiet):
        return audio, converted
    mastered = master_recording(audio)
    after = recording_stats(mastered)
    return mastered, {
        "converted": converted is not None,
        "trimmed_seconds": round(max(0.0, lead - after["lead_silence"]), 2),
        "gain_db": (round(after["loudness_dbfs"] - level, 1)
                    if level is not None and after["loudness_dbfs"] is not None
                    else 0.0),
    }


def check_recording(audio: bytes) -> float:
    """Refuse anything that is not a usable WAV. Returns its length in seconds."""
    if not audio:
        raise VoiceBankError("the recording is empty")
    if len(audio) > MAX_REFERENCE_BYTES:
        raise VoiceBankError(
            f"the recording is {len(audio) // 1024} KB; a reference is a few "
            f"seconds of speech and must be under {MAX_REFERENCE_BYTES // 1024 // 1024} MB")
    try:
        with wave.open(io.BytesIO(audio)) as wav:
            frames, rate = wav.getnframes(), wav.getframerate()
    except (wave.Error, EOFError) as exc:
        raise VoiceBankError(
            "the recording is not a WAV or M4A file this server can read"
            f"{f' ({exc})' if str(exc) else ''}; export it from Voice Memos or as a WAV") from exc
    seconds = frames / float(rate or 1)
    if seconds < 3:
        raise VoiceBankError(
            f"the recording is {seconds:.1f}s; Chatterbox needs at least a few "
            "seconds of clean speech to clone a voice")
    if rate < MIN_SAMPLE_RATE:
        raise VoiceBankError(
            f"the recording is {rate} Hz; record at {MIN_SAMPLE_RATE} Hz or "
            "more (24 or 48 kHz is best) so there is a voice to clone")
    stats = recording_stats(audio)
    lead = stats["lead_silence"]
    if lead is not None and lead > MAX_LEAD_SILENCE:
        raise VoiceBankError(
            f"the recording starts with {lead:.1f}s of silence; Chatterbox "
            "learns the accent from the first six seconds, so trim it to start "
            "on the first word (python tools/master_reference.py does this)")
    level = stats["loudness_dbfs"]
    if level is not None and level < MIN_LOUDNESS_DBFS:
        raise VoiceBankError(
            f"the speech is quiet ({level:.0f} dBFS); level it to around "
            "-20 dBFS (python tools/master_reference.py does this)")
    return seconds


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------
class VoiceBank:
    """The bank's recordings, and each listener's chosen voice for search."""

    def __init__(self, path: str | None = None) -> None:
        self.path = data_path("VOICE_BANK_DB", "voice_bank.db", path)
        self._local = threading.local()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS voices (
                       slug        TEXT PRIMARY KEY,
                       label       TEXT NOT NULL,
                       description TEXT NOT NULL DEFAULT '',
                       sha256      TEXT NOT NULL,
                       audio       BLOB NOT NULL,
                       rights      TEXT NOT NULL,
                       added       REAL NOT NULL
                   )""")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS choices (
                       user_id TEXT PRIMARY KEY,
                       voice   TEXT NOT NULL,
                       updated REAL NOT NULL
                   )""")
            # The hosted voice an admin asked to be read to by (§1009).
            conn.execute(
                """CREATE TABLE IF NOT EXISTS hosted_choices (
                       user_id TEXT PRIMARY KEY,
                       voice   TEXT NOT NULL,
                       updated REAL NOT NULL
                   )""")
            # How the voice says hard names (§165, `pronunciation.py`). Here
            # rather than in a store of its own because it is a fact about the
            # voice, and every worker already opens this database.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS pronunciations (
                       name    TEXT PRIMARY KEY,
                       say     TEXT NOT NULL,
                       source  TEXT NOT NULL,
                       updated REAL NOT NULL
                   )""")
            # What Wikipedia said about each name, and when (10.16 #6,
            # `wiki_pronounce.py`): kept so a name is not asked again for a
            # month, and shown beside the lexicon's own entry on /admin.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS pronunciation_checks (
                       name   TEXT PRIMARY KEY,
                       at     REAL NOT NULL,
                       status TEXT NOT NULL,
                       say    TEXT NOT NULL DEFAULT '',
                       ipa    TEXT NOT NULL DEFAULT '',
                       how    TEXT NOT NULL DEFAULT '',
                       title  TEXT NOT NULL DEFAULT '',
                       url    TEXT NOT NULL DEFAULT ''
                   )""")
            # Words the voice may not know (§325, `hard_words.py`): the last
            # scan of written episodes for words outside the pronouncing
            # dictionary and the lexicon. A scan replaces the whole table.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS hard_words (
                       word     TEXT PRIMARY KEY,
                       count    INTEGER NOT NULL,
                       episodes INTEGER NOT NULL,
                       example  TEXT NOT NULL DEFAULT '',
                       title    TEXT NOT NULL DEFAULT '',
                       at       REAL NOT NULL
                   )""")
            # Words an admin heard and said were fine: never listed again.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS hard_words_ok (
                       word TEXT PRIMARY KEY,
                       at   REAL NOT NULL
                   )""")
            # Which banks unheard episodes have been dealt voices from
            # (§333, `redeal_signature`): one row per set of voices.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS deals (
                       signature TEXT PRIMARY KEY,
                       at        REAL NOT NULL
                   )""")
            # What the voice was heard to say (§325, `voice_check.py`).
            conn.execute(
                """CREATE TABLE IF NOT EXISTS voice_checks (
                       word     TEXT PRIMARY KEY,
                       at       REAL NOT NULL,
                       sent     TEXT NOT NULL DEFAULT '',
                       expected TEXT NOT NULL DEFAULT '',
                       heard    TEXT NOT NULL DEFAULT '',
                       heard_say TEXT NOT NULL DEFAULT '',
                       score    REAL,
                       verdict  TEXT NOT NULL DEFAULT ''
                   )""")
            # Respellings worth a listen (§707, `pronounce_flags.py`): what
            # code, the heard-back check and Hermione each said about one
            # name's respelling. A row counts only while `say` is still the
            # name's respelling; `flag` 0 is "read, and nothing found".
            # Nothing here changes how a name is said.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS pronunciation_flags (
                       name   TEXT NOT NULL,
                       by     TEXT NOT NULL,
                       say    TEXT NOT NULL,
                       flag   INTEGER NOT NULL DEFAULT 0,
                       reason TEXT NOT NULL DEFAULT '',
                       why    TEXT NOT NULL DEFAULT '',
                       at     REAL NOT NULL,
                       PRIMARY KEY (name, by)
                   )""")
            # What an admin's own ear said of one respelling (§707): the only
            # ruling there is, and what the checks are measured against.
            conn.execute(
                """CREATE TABLE IF NOT EXISTS pronunciation_verdicts (
                       name      TEXT NOT NULL,
                       say       TEXT NOT NULL,
                       voiced    TEXT NOT NULL DEFAULT '',
                       verdict   TEXT NOT NULL,
                       heard_say TEXT NOT NULL DEFAULT '',
                       machine   TEXT NOT NULL DEFAULT '',
                       at        REAL NOT NULL,
                       PRIMARY KEY (name, say)
                   )""")

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    # -- recordings --------------------------------------------------------

    def add(self, slug: str, label: str, audio: bytes, rights: dict,
            description: str = "", replace: bool = False) -> BankVoice:
        slug = (slug or "").strip().lower()
        if not SLUG.match(slug):
            raise VoiceBankError(
                "a voice id is lower-case letters, digits, '-' and '_', "
                "up to 40 characters")
        if slug == default_slug() or slug == "default":
            raise VoiceBankError(f"{slug!r} is the default voice's name")
        label = (label or "").strip()[:40]
        if not label:
            raise VoiceBankError("a voice needs a label listeners can read")
        check_rights(rights)
        check_recording(audio)
        if not replace and self.get(slug) is not None:
            raise VoiceBankError(
                f"there is already a voice called {slug!r}. Give the new one "
                "its own id: kept audio is keyed on the id, so a replaced "
                "recording would replay episodes in the old voice")
        sha = hashlib.sha256(audio).hexdigest()
        now = time.time()
        self._conn().execute(
            "INSERT OR REPLACE INTO voices"
            " (slug, label, description, sha256, audio, rights, added)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (slug, label, (description or "").strip()[:160], sha, audio,
             json.dumps(rights), now))
        log.info("voice bank: added %s (%s, %d KB)", slug, label, len(audio) // 1024)
        return BankVoice(slug, label, (description or "").strip()[:160], sha, now)

    def remove(self, slug: str) -> bool:
        cur = self._conn().execute("DELETE FROM voices WHERE slug = ?",
                                   (slug_of(slug),))
        return bool(cur.rowcount)

    def get(self, slug: str) -> Optional[BankVoice]:
        row = self._conn().execute(
            "SELECT slug, label, description, sha256, added FROM voices"
            " WHERE slug = ?", (slug_of(slug),)).fetchone()
        return BankVoice(*row) if row else None

    def voices(self) -> list[BankVoice]:
        rows = self._conn().execute(
            "SELECT slug, label, description, sha256, added FROM voices"
            " ORDER BY added, slug").fetchall()
        return [BankVoice(*row) for row in rows]

    def recording(self, slug: str) -> Optional[tuple[bytes, dict, str]]:
        """(audio, rights record, sha256) for one voice, or None."""
        row = self._conn().execute(
            "SELECT audio, rights, sha256 FROM voices WHERE slug = ?",
            (slug_of(slug),)).fetchone()
        if not row:
            return None
        try:
            rights = json.loads(row[1])
        except json.JSONDecodeError:
            rights = {}
        return bytes(row[0]), rights, row[2]

    # -- which bank the unheard episodes were dealt from (§333) -------------

    def dealt(self, signature: str) -> bool:
        return self._conn().execute(
            "SELECT 1 FROM deals WHERE signature = ?", (signature,)).fetchone() is not None

    def mark_dealt(self, signature: str) -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO deals (signature, at) VALUES (?, ?)",
            (signature, time.time()))

    # -- each listener's search voice --------------------------------------

    def choice(self, user_id: str) -> str:
        if not user_id:
            return ""
        row = self._conn().execute(
            "SELECT voice FROM choices WHERE user_id = ?", (user_id,)).fetchone()
        return row[0] if row else ""

    def has_choice(self, user_id: str) -> bool:
        """Whether this listener ever picked a search voice - the default
        included, which is kept as "" (§294). Never picking is what lets a
        search replay the voice an episode was already kept in."""
        if not user_id:
            return False
        return self._conn().execute(
            "SELECT 1 FROM choices WHERE user_id = ?", (user_id,)).fetchone() is not None

    def choose(self, user_id: str, voice: str) -> None:
        if not user_id:
            return
        self._conn().execute(
            "INSERT OR REPLACE INTO choices (user_id, voice, updated)"
            " VALUES (?, ?, ?)", (user_id, slug_of(voice)[:40], time.time()))

    def hosted_choice(self, user_id: str) -> str:
        """The hosted voice this admin asked for (§1009), or "". Whether they
        may still have it is asked at every play, never here."""
        row = self._conn().execute(
            "SELECT voice FROM hosted_choices WHERE user_id = ?", (user_id,)).fetchone()
        return row[0] if row else ""

    def choose_hosted(self, user_id: str, voice: str) -> None:
        if user_id and voice:
            self._conn().execute(
                "INSERT OR REPLACE INTO hosted_choices (user_id, voice, updated)"
                " VALUES (?, ?, ?)", (user_id, voice[:40], time.time()))
        else:
            self._conn().execute("DELETE FROM hosted_choices WHERE user_id = ?", (user_id,))

    def forget(self, user_id: str) -> int:
        self.choose_hosted(user_id, "")
        cur = self._conn().execute("DELETE FROM choices WHERE user_id = ?",
                                   (user_id,))
        return cur.rowcount or 0

    # -- how hard names are said (§165) -------------------------------------

    def pronunciations(self) -> list[dict]:
        rows = self._conn().execute(
            "SELECT name, say, source, updated FROM pronunciations"
            " ORDER BY name COLLATE NOCASE").fetchall()
        return [{"name": r[0], "say": r[1], "source": r[2], "updated": r[3]}
                for r in rows]

    def learn_pronunciation(self, name: str, say: str, source: str) -> bool:
        """Keep one respelling. A model's never replaces an admin's; returns
        whether anything changed."""
        conn = self._conn()
        row = conn.execute("SELECT say, source FROM pronunciations WHERE name = ?",
                           (name,)).fetchone()
        if row and row[0] == say and row[1] == source:
            return False
        # A lower-precedence source never replaces a higher one: an admin's
        # respelling stands until an admin changes it, and a brief's guess
        # (made before anything was read) never replaces a writer's.
        # Wikipedia (10.16 #6) sits under an admin and over both models; the
        # hand-chosen seed (§663) under an admin and over Wikipedia.
        rank = {"admin": 0, "seed": 1, "wikipedia": 2, "writer": 3, "brief": 4}
        if row and rank.get(source, 5) > rank.get(row[1], 5):
            return False
        conn.execute(
            "INSERT OR REPLACE INTO pronunciations (name, say, source, updated)"
            " VALUES (?, ?, ?, ?)", (name[:60], say[:120], source, time.time()))
        return True

    def keep_pronunciation_check(self, result: dict) -> None:
        """What Wikipedia said about one name (`wiki_pronounce.check`)."""
        self._conn().execute(
            "INSERT OR REPLACE INTO pronunciation_checks (name, at, status, say,"
            " ipa, how, title, url) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (str(result.get("name") or "")[:60], time.time(),
             str(result.get("status") or "")[:40], str(result.get("say") or "")[:160],
             str(result.get("ipa") or "")[:160], str(result.get("how") or "")[:60],
             str(result.get("title") or "")[:200], str(result.get("url") or "")[:400]))

    def pronunciation_checks(self) -> list[dict]:
        rows = self._conn().execute(
            "SELECT name, at, status, say, ipa, how, title, url"
            " FROM pronunciation_checks").fetchall()
        cols = ("name", "at", "status", "say", "ipa", "how", "title", "url")
        return [dict(zip(cols, r)) for r in rows]

    # -- words the voice may not know, and what it was heard to say (§325) --

    def replace_hard_words(self, rows: list) -> None:
        conn = self._conn()
        now = time.time()
        conn.execute("DELETE FROM hard_words")
        for r in rows:
            conn.execute(
                "INSERT OR REPLACE INTO hard_words (word, count, episodes, example,"
                " title, at) VALUES (?, ?, ?, ?, ?, ?)",
                (str(r["word"])[:60], int(r["count"]), int(r["episodes"]),
                 str(r.get("example") or "")[:240], str(r.get("title") or "")[:200], now))

    def hard_words(self) -> list[dict]:
        rows = self._conn().execute(
            "SELECT word, count, episodes, example, title, at FROM hard_words"
            " WHERE word NOT IN (SELECT word FROM hard_words_ok)"
            " ORDER BY count DESC, word").fetchall()
        cols = ("word", "count", "episodes", "example", "title", "at")
        return [dict(zip(cols, r)) for r in rows]

    def hard_word_ok(self, word: str) -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO hard_words_ok (word, at) VALUES (?, ?)",
            (word[:60], time.time()))

    def hard_words_ok(self) -> set:
        return {r[0] for r in self._conn().execute("SELECT word FROM hard_words_ok")}

    def keep_voice_check(self, result: dict) -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO voice_checks (word, at, sent, expected, heard,"
            " heard_say, score, verdict) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (str(result.get("word") or "")[:60], time.time(),
             str(result.get("sent") or "")[:200], str(result.get("expected") or "")[:160],
             str(result.get("heard") or "")[:300], str(result.get("heard_say") or "")[:160],
             result.get("score"), str(result.get("verdict") or "")[:20]))

    def voice_checks(self) -> list[dict]:
        rows = self._conn().execute(
            "SELECT word, at, sent, expected, heard, heard_say, score, verdict"
            " FROM voice_checks").fetchall()
        cols = ("word", "at", "sent", "expected", "heard", "heard_say", "score", "verdict")
        return [dict(zip(cols, r)) for r in rows]

    # -- respellings worth a listen, and what an admin heard (§707) ---------

    def keep_flag(self, name: str, by: str, say: str, flag: bool,
                  reason: str = "", why: str = "") -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO pronunciation_flags (name, by, say, flag,"
            " reason, why, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name[:60], by[:20], say[:120], 1 if flag else 0, reason[:40],
             why[:300], time.time()))

    def pronunciation_flags(self) -> list[dict]:
        rows = self._conn().execute(
            "SELECT name, by, say, flag, reason, why, at"
            " FROM pronunciation_flags").fetchall()
        cols = ("name", "by", "say", "flag", "reason", "why", "at")
        return [dict(zip(cols, r)) for r in rows]

    def keep_verdict(self, name: str, say: str, voiced: str, verdict: str,
                     heard_say: str = "", machine: str = "") -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO pronunciation_verdicts (name, say, voiced,"
            " verdict, heard_say, machine, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name[:60], say[:120], voiced[:160], verdict[:20], heard_say[:160],
             machine[:20], time.time()))

    def forget_verdict(self, name: str, say: str) -> bool:
        cur = self._conn().execute(
            "DELETE FROM pronunciation_verdicts WHERE name = ? AND say = ?",
            (name, say))
        return bool(cur.rowcount)

    def pronunciation_verdicts(self) -> list[dict]:
        rows = self._conn().execute(
            "SELECT name, say, voiced, verdict, heard_say, machine, at"
            " FROM pronunciation_verdicts ORDER BY at DESC").fetchall()
        cols = ("name", "say", "voiced", "verdict", "heard_say", "machine", "at")
        return [dict(zip(cols, r)) for r in rows]

    def forget_pronunciation(self, name: str) -> bool:
        cur = self._conn().execute("DELETE FROM pronunciations WHERE name = ?",
                                   (name,))
        return bool(cur.rowcount)


_BANK: Optional[VoiceBank] = None
_BANK_LOCK = threading.Lock()


def bank() -> VoiceBank:
    """The process's bank, opened on first use."""
    global _BANK
    with _BANK_LOCK:
        if _BANK is None:
            _BANK = VoiceBank()
        return _BANK


def opened() -> Optional[VoiceBank]:
    """The bank if something has opened it, for `storage_doctor`."""
    return _BANK


def reset(store: Optional[VoiceBank] = None) -> None:
    """For tests: use `store`, or reopen from the environment on next use."""
    global _BANK
    with _BANK_LOCK:
        _BANK = store


# ---------------------------------------------------------------------------
# The catalogue every surface reads
# ---------------------------------------------------------------------------
def catalogue() -> list[BankVoice]:
    """Every voice a listener can hear."""
    return _hosted() or own_catalogue()


def own_catalogue() -> list[BankVoice]:
    """Every voice in the bank, oldest first. Never raises.

    The built-in recording is not one of them (§703). It is the whole list
    only while the bank is empty, marked `default`, so that every surface
    still has a voice to name and /admin can say what is speaking.
    """
    voices: list[BankVoice] = []
    try:
        voices = bank().voices()
    except Exception:  # noqa: BLE001 - the built-in recording still speaks
        log.exception("voice bank: could not read the bank")
    if not voices:
        voices = [BankVoice(default_slug(), default_label(),
                            "Built in - speaks until a voice is added",
                            default=True)]
    return voices


def known(voice: Optional[str]) -> bool:
    """Whether `voice` is one a listener can hear: in the catalogue. The
    built-in recording is known only while it is the catalogue (§703), so a
    choice or a kept draw naming it is a voice that has left the bank."""
    slug = slug_of(voice)
    listed = catalogue()
    if any(v.slug == slug for v in listed):
        return True
    return is_default(slug) and all(v.default for v in listed)


def find(name: str) -> str:
    """The slug of the bank voice called `name` - by its slug or its label,
    case aside - or "" (§863). For a house episode spoken in a named voice."""
    want = (name or "").strip().lower()
    if not want:
        return ""
    voices = [v for v in catalogue() if not v.default]
    for v in voices:
        if v.slug.lower() == want or (v.label or "").strip().lower() == want:
            return v.slug
    for v in voices:   # "Filip" for a label like "Filip (warm)"
        if (v.label or "").strip().lower().split(" ")[:1] == [want]:
            return v.slug
    return ""


def random_slug(rng: random.Random | None = None) -> str:
    """A voice for an episode nobody chose one for (myFAM, DailyFAM)."""
    voices = catalogue()
    return (rng or random).choice(voices).slug


def redeal_signature() -> str:
    """The voices a random draw chooses from, as one string (§333). When it
    changes, episodes nobody has heard yet are dealt again from the new bank."""
    return ",".join(sorted(v.slug for v in catalogue()))


# ---------------------------------------------------------------------------
# A recording being tried (§982)
# ---------------------------------------------------------------------------
#: The recording an admin is hearing cloned before it is a voice: `(slug, sha,
#: audio, rights)`, for the call that says it and nothing else. It is in no
#: table, no catalogue and no draw, so a listener can never be given it.
_TRYING: contextvars.ContextVar = contextvars.ContextVar("voice_being_tried", default=None)


@contextlib.contextmanager
def trying(audio: bytes, rights: dict):
    """Let this call, and only it, speak in `audio`; yields the slug to ask
    for. The rights record is asked for as `add` asks for it: trying a voice
    is cloning it."""
    check_rights(rights)
    check_recording(audio)
    sha = hashlib.sha256(audio).hexdigest()
    # Only the three answers travel to the machine that speaks.
    held = {field: "yes" for field in RIGHTS_FIELDS}
    token = _TRYING.set((f"trying-{sha[:12]}", sha, audio, held))
    try:
        yield _TRYING.get()[0]
    finally:
        _TRYING.reset(token)


def _tried(slug: str) -> Optional[tuple[bytes, dict, str]]:
    """`VoiceBank.recording`'s answer for the recording being tried."""
    held = _TRYING.get()
    return (held[2], held[3], held[1]) if held and held[0] == slug_of(slug) else None


# ---------------------------------------------------------------------------
# The recording on the machine that speaks
# ---------------------------------------------------------------------------
def local_dir() -> Path:
    return voice_store.voices_dir() / "bank"


def local_path(slug: str, sha: str) -> Path:
    return local_dir() / f"{slug_of(slug)}-{sha[:12]}.wav"


def local_reference(slug: str, sha: str = "") -> Optional[Path]:
    """This machine's copy of a bank voice, if it has one."""
    slug = slug_of(slug)
    if sha:
        path = local_path(slug, sha)
        return path if path.exists() else None
    folder = local_dir()
    if not folder.is_dir():
        return None
    found = sorted(folder.glob(f"{slug}-*.wav"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    return found[0] if found else None


def materialize(slug: str, sha: str, audio: bytes, rights: dict) -> Path:
    """Write a bank voice (and its rights record) where Chatterbox reads it.

    Checked again here, because this is the machine that clones it: a worker
    must not take a recording on the app's word alone. Written to a temporary
    name first, so a half-written file never looks like a voice.
    """
    check_rights(rights)
    if hashlib.sha256(audio).hexdigest() != sha:
        raise VoiceBankError("the recording does not match its fingerprint")
    path = local_path(slug, sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    for target, data in ((path.with_suffix(".rights.json"),
                          json.dumps(rights).encode("utf-8")), (path, audio)):
        partial = target.with_name(target.name + ".partial")
        partial.write_bytes(data)
        partial.replace(target)
    return path


def reference_from_bank(slug: str) -> Optional[Path]:
    """This machine's copy, written from the app's own bank when it has one.

    The in-process engine's path: the machine that speaks is the machine
    with the database, so there is nothing to send anybody.
    """
    try:
        held = _tried(slug) or bank().recording(slug)
    except Exception:  # noqa: BLE001
        log.exception("voice bank: could not read %s", slug)
        return None
    if held is None:
        return None
    audio, rights, sha = held
    existing = local_reference(slug, sha)
    if existing is not None:
        return existing
    return materialize(slug, sha, audio, rights)


def wire_fields(slug: str, with_recording: bool = False) -> dict:
    """What a request to a worker carries about a bank voice.

    The fingerprint always; the recording only on the retry after a worker
    said it had none (`MISSING_MARKER`). Empty for the built-in recording,
    which every worker already has - the caller resolves "no voice named" to
    `house_slug` first (§703).
    """
    if is_default(slug):
        return {}
    held = _tried(slug)
    if held is not None and not with_recording:
        return {"voice_sha": held[2]}
    if not with_recording:
        # Every sentence carries this, so it reads the fingerprint and never
        # the recording itself.
        voice = bank().get(slug)
        return {"voice_sha": voice.sha256} if voice else {}
    held = held or bank().recording(slug)
    if held is None:
        return {}
    audio, rights, sha = held
    return {"voice_sha": sha,
            "reference": base64.b64encode(audio).decode("ascii"),
            "rights": rights}
