"""The same words said several ways, kept clip by clip, for voice_measure.py.

PROBLEMS.md §973. One variable at a time: a **cut** (how many sentences one
synthesis call gets), a **setting** (exaggeration/cfg_weight) and a voice,
over the three fixed passages in `voice_passages.json`. Each take is written
as its clips, before anything joins them, with a `manifest.json`, and joined
as `joined.wav` to listen to.

    python tools/voice_takes.py --out DIR                     # the app's voice
    python tools/voice_takes.py --out DIR --voice arthur --voice ellie-scottish
    python tools/voice_takes.py --out DIR --cut alone --cut thought --setting 0.5/0.5
    python tools/voice_takes.py --out DIR --built-in          # this machine

Without `--built-in` it asks whatever voices episodes here, through the same
call as /admin's trial card (`expression_trial._say`): run it on the server,
where it costs seconds of the voice worker and nothing else. `--built-in`
loads Chatterbox on this machine, on a CPU if it must, in the voice the model
ships with: never a cloned recording, so it needs no rights record - and it is
**not one of FAM's voices**, so it answers how the model behaves, not how FAM
sounds.

The cuts:

* `alone`    a sentence at a time: what a listener's episode mostly gets
             today (`tools/chunk_plan.py`);
* `policy`   `speech_assembly.AssemblyPolicy` with time to spare: sections
             kept apart, the first sentence alone;
* `thought`  the plan's Packet 2, as a prototype here and nowhere in the app:
             a section whole, cut at a sentence end near 200-350 characters.

Nothing is kept anywhere but `--out`.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASSAGES = Path(__file__).with_name("voice_passages.json")
CUTS = ("alone", "policy", "thought")
#: Packet 2's sizes, in characters.
LEAST, AIM, MOST = 120, 350, 400


def passages(only=()) -> dict:
    found = json.loads(PASSAGES.read_text(encoding="utf-8"))
    return {k: v for k, v in found.items() if not k.startswith("_")
            and (not only or any(k.startswith(o) for o in only))}


def by_thought(sentences: list) -> list:
    """One section's sentences in takes near `AIM` characters: never past
    `MOST` unless a sentence is, a short last one joined to the one before."""
    out: list = [[]]
    for sentence in sentences:
        if out[-1] and len(" ".join([*out[-1], sentence])) > AIM:
            out.append([])
        out[-1].append(sentence)
    if len(out) > 1 and len(" ".join(out[-1])) < LEAST \
            and len(" ".join(out[-2] + out[-1])) <= MOST:
        out[-2] += out.pop()
    return out


def cut(sections: list, how: str) -> list:
    """[(text, opens a section)] - one synthesis call each."""
    from script_generator import SectionStart, split_sentences
    from speech_assembly import SpeechAssembler

    out = []
    if how == "policy":
        assembler, chunks = SpeechAssembler(clock=lambda: 0.0), []
        for n, section in enumerate(sections):
            for i, s in enumerate(split_sentences(section)):
                chunks += assembler.offer(SectionStart(s) if n and not i else s)
        return [(c.text, c.starts_section) for c in chunks + assembler.flush()]
    for n, section in enumerate(sections):
        sentences = split_sentences(section)
        groups = by_thought(sentences) if how == "thought" else [[s] for s in sentences]
        out += [(" ".join(g), bool(n) and not i) for i, g in enumerate(groups)]
    return out


class BuiltIn:
    """Chatterbox here, in the voice its weights come with."""

    def __init__(self, seed: str = "words") -> None:
        import perth
        from chatterbox.tts import ChatterboxTTS
        import torch

        if getattr(perth, "PerthImplicitWatermarker", None) is None:
            raise SystemExit("perth's watermarker did not load: pip install 'setuptools<82'")
        device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model, self.seed = ChatterboxTTS.from_pretrained(device=device), seed

    async def say(self, text: str, voice: str, generation: dict) -> tuple:
        import torch
        import tts

        settings = tts.generation_with(generation)
        # An episode's seed is the voice and the words (§176); `one` is the
        # plan's Packet 4, the same seed for every take of an episode.
        torch.manual_seed(tts.chunk_seed("built-in", text) if self.seed == "words" else 973)
        with torch.inference_mode():
            wav = self.model.generate(text, **settings)
        return tts.pcm_from_float(wav.squeeze(0).cpu().numpy()), int(self.model.sr)


class Production:
    async def say(self, text: str, voice: str, generation: dict) -> tuple:
        import expression_trial

        return await expression_trial._say(text, voice, generation)


def write(folder: Path, clips: list, about: dict) -> None:
    """`clips` is [(pcm, rate, text, gap after)]."""
    from audio_utils import silence

    def save(name, pcm, rate):
        with wave.open(str(folder / name), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(pcm)

    folder.mkdir(parents=True, exist_ok=True)
    rows, joined = [], b""
    for n, (pcm, rate, text, gap) in enumerate(clips):
        save(f"{n:02}.wav", pcm, rate)
        rows.append({"file": f"{n:02}.wav", "text": text, "gap_after": gap})
        joined += pcm + silence(gap, rate)
    save("joined.wav", joined, clips[0][1])
    (folder / "manifest.json").write_text(json.dumps({"about": about, "clips": rows}, indent=1))


async def make(speaker, out: Path, voices: list, cuts: list, settings: list,
               only: list, tag: str = "") -> None:
    import pronunciation
    from config import settings as config
    from pipeline import SENTENCE_GAP
    from spoken_text import speakable

    section_gap = max(SENTENCE_GAP, float(config.section_gap))
    for voice in voices:
        for name, sections in passages(only).items():
            for exaggeration, cfg in settings:
                for how in cuts:
                    label = "_".join(filter(None, (
                        name, how, f"{exaggeration:g}-{cfg:g}", voice, tag)))
                    if (out / label / "manifest.json").exists():
                        continue
                    started, clips = time.time(), []
                    pieces = cut(sections, how)
                    for n, (text, _) in enumerate(pieces):
                        pcm, rate = await speaker.say(
                            speakable(pronunciation.respell(text)), voice,
                            {"exaggeration": exaggeration, "cfg_weight": cfg})
                        opens = n + 1 < len(pieces) and pieces[n + 1][1]
                        clips.append((pcm, rate, text, section_gap if opens else SENTENCE_GAP))
                    clips[-1] = (*clips[-1][:3], 0.0)
                    write(out / label, clips, {
                        "passage": name, "cut": how, "voice": voice or "built-in",
                        "exaggeration": exaggeration, "cfg_weight": cfg, "tag": tag})
                    print(f"{label}: {len(clips)} takes in {time.time() - started:.0f}s",
                          flush=True)


def _setting(text: str) -> tuple:
    if not re.fullmatch(r"[\d.]+/[\d.]+", text):
        raise argparse.ArgumentTypeError("a setting is exaggeration/cfg_weight, as 0.7/0.35")
    return tuple(float(x) for x in text.split("/"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--voice", action="append", help="a bank voice's id (default: the house voice)")
    parser.add_argument("--cut", action="append", choices=CUTS)
    parser.add_argument("--setting", action="append", type=_setting)
    parser.add_argument("--passage", action="append", help="A, B or C")
    parser.add_argument("--built-in", action="store_true")
    parser.add_argument("--seed", choices=("words", "one"), default="words",
                        help="--built-in only: a seed per text, as an episode, or one for all")
    args = parser.parse_args(argv)
    import tts

    now = (tts.CHATTERBOX_GENERATION["exaggeration"], tts.CHATTERBOX_GENERATION["cfg_weight"])
    if args.built_in:
        speaker, voices = BuiltIn(args.seed), [""]
    else:
        import expression_trial

        speaker, voices = Production(), [expression_trial.voice_for(v) for v in args.voice or [""]]
    asyncio.run(make(speaker, args.out, voices, args.cut or ["alone", "thought"],
                     args.setting or [now], args.passage or [],
                     "" if args.seed == "words" else "one-seed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
