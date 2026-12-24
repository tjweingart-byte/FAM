"""One adapter per voice, all with one shape: `say(text, part, run) -> Take`.

The hosted four are written from each provider's current documents and official
client, read on 22 December 2026 (`docs/audio/BAKEOFF.md` has the pages). A
whole episode goes in one request. Each is sent words already spelled out, so
its own number-reading is switched off where it has a switch. No voice is
cloned: that waits for the owner's rights to the recordings (D2).

Keys come from the provider's usual variable. In a cloud session the network
adds the real one, so a placeholder is sent there.
"""
from __future__ import annotations

import base64
import io
import json
import os
import struct
import time
import wave
from dataclasses import dataclass, field
from typing import Iterator, Optional

import httpx

RATE = 24000
PLACEHOLDER = "added-by-the-network"


@dataclass
class Take:
    pcm: bytes = b""
    rate: int = RATE
    first_ms: float = 0.0            # request sent to first audio
    total_ms: float = 0.0
    billed: int = 0                  # characters, as the provider counts them
    billed_from: str = "counted"     # or "reported"
    cost_usd: float = 0.0
    requests: int = 0
    arrivals: list = field(default_factory=list)   # [ms, bytes so far]
    error: str = ""

    @property
    def seconds(self) -> float:
        return len(self.pcm) / (2 * self.rate)


class VoiceError(RuntimeError):
    pass


def read_wav(data: bytes) -> tuple:
    """(16-bit mono pcm, rate). Reads a streamed file whose length was never
    filled in, float samples, and a header repeated on later pieces."""
    import numpy as np

    if data[:4] != b"RIFF":
        raise VoiceError(f"not a WAV: it begins {data[:16]!r}")
    at, form, rate, channels, bits, body = 12, 1, RATE, 1, 16, b""
    while at + 8 <= len(data):
        name, size = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        if name == b"fmt ":
            form, channels, rate = struct.unpack("<HHI", data[at + 8:at + 16])
            bits = struct.unpack("<H", data[at + 22:at + 24])[0]
            if form == 0xFFFE:                        # extensible: the real one is inside
                form = struct.unpack("<H", data[at + 32:at + 34])[0]
        elif name == b"data":
            body = data[at + 8:]
            if 0 < size < len(body):
                body = body[:size]
            break
        at += 8 + size + (size & 1)
    kind = {(1, 16): "<i2", (3, 32): "<f4", (1, 32): "<i4"}.get((form, bits))
    if not kind:
        raise VoiceError(f"a WAV of a kind not read here: format {form}, {bits} bits")
    x = np.frombuffer(body[:len(body) // (bits // 8 * channels) * (bits // 8 * channels)], kind)
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    if kind == "<f4":
        x = np.clip(np.nan_to_num(x), -1, 1) * 32767
    elif kind == "<i4":
        x = x / 65536
    return x.astype("<i2").tobytes(), int(rate)


def wav_bytes(pcm: bytes, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)
    return out.getvalue()


def _sse(lines) -> Iterator[dict]:
    for line in lines:
        if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]"):
            yield json.loads(line[5:])


class Hosted:
    """What the four share: the request, the clock, the bill."""

    arm = name = model = host = key_env = ""
    per_million = 0.0
    limit = 0                        # characters in one request; 0: none stated
    voices: dict = {}
    extra: dict = {}                 # added to the request: how it is to be read
    header = 44                      # bytes before the sound: 0 where it is raw samples

    def __init__(self, voices: Optional[dict] = None, model: str = "",
                 client: Optional[httpx.Client] = None) -> None:
        self.voices = {**self.voices, **(voices or {})}
        self.model = model or self.model
        self.client = client or httpx.Client(timeout=httpx.Timeout(180, connect=20))

    @property
    def key(self) -> str:
        return os.environ.get(self.key_env, "").strip() or PLACEHOLDER

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"}

    def size(self, text: str) -> int:
        return len(text)

    def price(self) -> float:
        return self.per_million

    def estimate(self, text: str) -> float:
        return self.size(text) * self.price() / 1e6

    def request(self, text: str, voice: str, run: int) -> dict:
        raise NotImplementedError

    def pieces(self, response, take: Take) -> Iterator[bytes]:
        """The audio as it arrives. The default: the body is the audio."""
        yield from response.iter_bytes()

    def split(self, text: str) -> list:
        """One request, unless the provider's limit is shorter: then cut
        between sections, or sentences where a section is too long."""
        if not self.limit or len(text) <= self.limit:
            return [text]
        from script_generator import split_sentences

        parts = [p for s in text.split("\n\n")
                 for p in ([s] if len(s) <= self.limit else split_sentences(s))]
        out = [parts[0]]
        for part in parts[1:]:
            if len(out[-1]) + 2 + len(part) <= self.limit:
                out[-1] += "\n\n" + part
            else:
                out.append(part)
        return out

    def say(self, text: str, part: str, run: int = 1) -> Take:
        """Never raises: a failure is a result (`Take.error`), and is counted."""
        take, started = Take(), time.perf_counter()
        try:
            if not self.voices.get(part):
                raise VoiceError(f"no voice chosen for {part}: python tools/bakeoff/run.py "
                                 f"voices {self.arm}")
            for piece in self.split(text):
                pcm, rate = self._one(piece, self.voices[part], run, take, started)
                take.pcm, take.rate = take.pcm + pcm, rate
        except (httpx.HTTPError, VoiceError, ValueError, KeyError) as exc:
            take.error = f"{type(exc).__name__}: {exc}"[:400]
        take.total_ms = (time.perf_counter() - started) * 1000
        take.cost_usd = take.billed * self.price() / 1e6
        return take

    def _one(self, text: str, voice: str, run: int, take: Take, started: float) -> tuple:
        for attempt in range(4):
            take.requests += 1
            data, before = bytearray(), take.billed
            with self.client.stream("POST", **self.request(text, voice, run)) as response:
                if response.status_code == 429 and attempt < 3:   # refused, not billed
                    time.sleep(2 ** (attempt + 1))
                    continue
                if response.status_code >= 400:
                    response.read()
                    raise VoiceError(f"{response.status_code}: {response.text[:300]}")
                # Counted from here: a stream that breaks has still been paid for.
                take.billed += self.size(text)
                for piece in self.pieces(response, take):
                    if not piece:
                        continue
                    if data and piece[:4] == b"RIFF":
                        piece = piece[piece.find(b"data") + 8:]
                    data += piece
                    # A header is not sound.
                    if len(data) > self.header:
                        now = (time.perf_counter() - started) * 1000
                        take.first_ms = take.first_ms or now
                        take.arrivals.append([round(now, 1), len(take.pcm) + len(data) - self.header])
                if take.billed_from == "reported":
                    take.billed = before + self._reported
            if not self.header:
                if not data:
                    raise VoiceError("no audio came back")
                return bytes(data[:len(data) // 2 * 2]), RATE
            return read_wav(bytes(data))
        raise VoiceError("still told to slow down after four tries")

    _reported = 0

    def report(self, take: Take, characters) -> None:
        if characters:
            take.billed_from, self._reported = "reported", int(characters)


class Qwen(Hosted):
    arm, name, model = "A2", "Qwen-Audio-3.1-TTS-Plus", "qwen-audio-3.1-tts-plus"
    host, key_env, per_million = "dashscope-intl.aliyuncs.com", "DASHSCOPE_API_KEY", 30.0
    #: This model has four voices and none is described as native English; the
    #: British and American ones belong to the cheaper Flash model.
    voices = {"ellie": "longanfengyue_v3.1", "sinco": "xunanchuan_v3.1"}

    def request(self, text, voice, run):
        host = os.environ.get("DASHSCOPE_HOST", "").strip() or self.host
        return {"url": f"https://{host}/api/v1/services/audio/tts/SpeechSynthesizer",
                "headers": {**self.headers(), "X-DashScope-SSE": "enable"},
                "json": {"model": self.model, "input": {
                    "text": text, "voice": voice, "format": "wav", "sample_rate": RATE,
                    "language_hints": ["en"], "enable_llm_tn": False, "seed": run}}}

    def pieces(self, response, take):
        for event in _sse(response.iter_lines()):
            if event.get("code"):
                raise VoiceError(f"{event['code']}: {event.get('message', '')}")
            # Cumulative: the last one is the bill.
            self.report(take, (event.get("usage") or {}).get("characters"))
            yield base64.b64decode(((event.get("output") or {}).get("audio") or {}).get("data") or "")


class Voxtral(Hosted):
    arm, name, model = "A3", "Voxtral Mini TTS 3.1", "voxtral-mini-tts-3-1"
    host, key_env, per_million = "api.mistral.ai", "MISTRAL_API_KEY", 13.0
    voices = {"ellie": "voice_1786", "sinco": "voice_3147"}      # Sky, Howard: both UK

    def request(self, text, voice, run):
        return {"url": f"https://{self.host}/v1/audio/speech", "headers": self.headers(),
                "json": {"model": self.model, "input": text, "voice_id": voice,
                         "response_format": "wav", "language": "en", "stream": True, **self.extra}}

    def pieces(self, response, take):
        for event in _sse(response.iter_lines()):
            yield base64.b64decode(event.get("audio_data") or "")

    def listed(self) -> list:
        """Its own English voices; a voice it withdraws has `retention_notice`
        days' warning."""
        r = self.client.get(f"https://{self.host}/v1/audio/voices", headers=self.headers(),
                            params={"limit": 100})
        if r.status_code >= 400:
            raise VoiceError(f"{r.status_code}: {r.text[:300]}")
        where = {"en_us": "American", "en_gb": "British"}
        return [{"id": v["slug"], "name": v["name"], "about": f"{where.get(v['languages'][0].lower(), v['languages'][0])} "
                 f"{'woman' if v.get('gender') == 'female' else 'man'}. "
                 f"Mistral may retire it with {v.get('retention_notice') or 'unknown'} days' notice."}
                for v in r.json().get("items", [])
                if v.get("type") == "preset" and any(x.startswith("en") for x in v.get("languages") or [])]


class Fish(Hosted):
    #: `s3-pro-free` is the same model at no charge "for testing, prototyping,
    #: and development, under fair-use limits". Its latency is not promised, so
    #: the time to first audio is to be taken again on `s3-pro`.
    arm, name, model = "A4", "Fish Audio S3 Pro", "s3-pro-free"
    host, key_env, per_million = "api.fish.audio", "FISH_API_KEY", 15.0
    voices = {"ellie": "", "sinco": ""}

    def size(self, text):
        return len(text.encode("utf-8"))

    def price(self):
        return 0.0 if self.model.endswith("-free") else self.per_million

    def request(self, text, voice, run):
        return {"url": f"https://{self.host}/v1/tts",
                "headers": {**self.headers(), "model": self.model},
                "json": {"text": text, "reference_id": voice, "format": "wav",
                         "sample_rate": RATE, "normalize": False, "latency": "balanced",
                         "language": "en"}}

    #: Fish's own account: voices made from a written description, so nobody's.
    OWN = "d8b0991f96b44e489422ca2ddf0bd31d"

    def listed(self) -> list:
        """Only voices nobody can object to: Fish's own, then people's that
        Fish has licensed. The rest of its library is anybody's upload."""
        out = []
        for which in ({"author_id": self.OWN}, {"licensed": "true"}):
            for page in range(1, 6):
                r = self.client.get(f"https://{self.host}/model", headers=self.headers(), params={
                    "language": "en", "sort_by": "task_count", "page_size": 100,
                    "page_number": page, **which})
                if r.status_code >= 400:
                    raise VoiceError(f"{r.status_code}: {r.text[:300]}")
                found = r.json().get("items", [])
                out += [{"id": v["_id"], "name": v.get("title", ""),
                         "about": v.get("description", "") or ", ".join(v.get("tags") or [])}
                        for v in found]
                if len(found) < 100:
                    break
        return out


class ElevenLabs(Hosted):
    #: Its pages give v4 Turbo's route as a WebSocket and v4's as this one, and
    #: do not say this one refuses Turbo. If it does, `--model A5=eleven_v4`
    #: runs the dearer model here (docs/audio/BAKEOFF.md).
    arm, name, model = "A5", "ElevenLabs v4 Turbo", "eleven_v4_turbo"
    host, key_env, per_million = "api.elevenlabs.io", "ELEVENLABS_API_KEY", 40.0
    limit = 2000                     # "keep the total ... at or below 2,000"
    header = 0                       # only the request that does not stream offers WAV
    voices = {"ellie": "", "sinco": ""}

    def headers(self):
        return {"xi-api-key": self.key}

    def price(self):
        return self.per_million if "turbo" in self.model else 80.0

    def request(self, text, voice, run):
        return {"url": f"https://{self.host}/v1/text-to-dialogue/stream",
                "params": {"output_format": f"pcm_{RATE}"}, "headers": self.headers(),
                "json": {"inputs": [{"text": text, "voice_id": voice}], "model_id": self.model,
                         "language_code": "en", "seed": run, "apply_text_normalization": "off"}}

    def listed(self) -> list:
        r = self.client.get(f"https://{self.host}/v2/voices", headers=self.headers(),
                            params={"page_size": 100, "language": "en"})
        if r.status_code >= 400:
            raise VoiceError(f"{r.status_code}: {r.text[:300]}")
        return [{"id": v["voice_id"], "name": v.get("name", ""), "about": ", ".join(
            str(x) for x in (v.get("labels") or {}).values())} for v in r.json().get("voices", [])]


HOSTED = {c.arm: c for c in (Qwen, Voxtral, Fish, ElevenLabs)}
