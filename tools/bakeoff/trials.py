#!/usr/bin/env python3
"""Recordings for /admin/voices, where the owner hears hosted voices beside
FAM's own (PROBLEMS.md §996).

    trials.py                    what it would cost; nothing is sent
    trials.py --spend 2          make the takes, stopping at $2
    trials.py --pack FILE.zip    judge them and write the file /admin/voices takes

Stories FAM already publishes as examples, in the writing listeners get now.
Every voice says the one-minute story, so there is a cast to choose from; four
of each service's say the rest; two of those say some again as directed, which
FAM's own voice cannot be. The server reads the same stories in FAM's voice
itself, and never asks a hosted one.

Takes stay in `~/.fam/bakeoff/trials`; one already made is not paid for again.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.bakeoff import corpus  # noqa: E402
from tools.bakeoff.voices import HOSTED, read_wav, wav_bytes  # noqa: E402

FOLDER = Path.home() / ".fam" / "bakeoff" / "trials"
EAR = ROOT / "examples" / "ear"

#: (id, title, file). The first is the short one every voice reads.
SHORT = "blue-sky"
LONG = "noise-cancelling"
STORIES = (
    (SHORT, "Why the sky is blue", "1-blue-sky.txt"),
    ("fed", "The Fed raises rates", "2-fed-raises-rates.txt"),
    ("sprint", "Verstappen's sprint in Singapore", "2-singapore-sprint.txt"),
    ("suez", "Why the Suez Canal matters", "2-suez-canal.txt"),
    ("miracle", "The Miracle on Ice", "2-miracle-on-ice.txt"),
    ("apollo", "How Apollo 13 got home", "structured/1-apollo-13.json"),
    (LONG, "How noise cancelling works", "4-noise-cancelling.txt"),
)
DIRECTED = ("sprint", "suez", "apollo")

SERVICES = {
    "A3": {"id": "mistral", "name": "Mistral", "how": "Mistral's expressiveness at 2.5 of 4",
           "says": {"name": "Mistral", "model": "Voxtral Mini TTS 3.1",
                    "price": "$13 per million characters: about 2 cents an episode.",
                    "note": "Mistral can retire one of its voices with 30 days' notice."}},
    "A4": {"id": "fish", "name": "Fish Audio", "how": "Told: warm and curious, telling a friend a good story",
           "says": {"name": "Fish Audio", "model": "S3 Pro",
                    "price": "$15 per million bytes: about 2 cents an episode.",
                    "note": "Made on the free version, which Fish says is the same model."}},
}
#: (service, voice id, name, what the service says of it, how much it reads).
#: "lead" reads everything and is also directed; "full" all but the long one.
CAST = (
    ("A3", "voice_1786", "Sky", "British woman", "lead"),
    ("A3", "voice_3147", "Howard", "British man", "lead"),
    ("A3", "voice_590", "Harriet", "British woman", "full"),
    ("A3", "gb_oliver_curious", "Oliver, curious", "British man", "full"),
    ("A3", "voice_1787", "Mary", "British woman", "short"),
    ("A3", "voice_1788", "David", "British man", "short"),
    ("A3", "voice_591", "Fred", "British man", "short"),
    ("A3", "voice_3149", "Hugo", "British man", "short"),
    ("A3", "gb_oliver_confident", "Oliver, confident", "British man", "short"),
    ("A3", "gb_jane_curious", "Jane, curious", "woman", "short"),
    ("A3", "gb_jane_confident", "Jane, confident", "woman", "short"),
    ("A3", "voice_478", "Sheila", "American woman", "short"),
    ("A3", "voice_447", "Margaret", "American woman", "short"),
    ("A3", "voice_3150", "James", "American man", "short"),
    ("A3", "voice_485", "Rob", "American man", "short"),
    ("A3", "en_paul_confident", "Paul, confident", "American man", "short"),
    ("A4", "3ddbbc599bc14f25b8e7430679737357", "Rhona", "Scottish woman", "lead"),
    ("A4", "e58a6b7e06f048d0b83836d55d226b90", "Gareth", "Australian man", "lead"),
    ("A4", "8abfa9ebd4c24a3399b68c3cdac8c7b5", "Freya", "British woman", "full"),
    ("A4", "2680da81de8348a68e1f4dbaa79272f1", "Gregory", "American man, an explainer", "full"),
    ("A4", "0efe38923c0b445ab09382e851ae1e30", "Sophia", "British woman", "short"),
    ("A4", "264f4b16b61a4d63b00c5959ed55dbb9", "Callum", "British man, an explainer", "short"),
    ("A4", "9a3a69c63dbc4774ac41b03945229dc8", "Alistair", "British man", "short"),
    ("A4", "fbc1029c018041d4b17f2c1e57222dff", "Richard", "British man, a storyteller", "short"),
    ("A4", "705690224f264386b87fb598083ab022", "Megan", "London woman", "short"),
    ("A4", "97658b3f0c3b48c99384bcd50851db3d", "Imogen", "British woman, an explainer", "short"),
    ("A4", "10b2254869cf4340bdb801928e2fc88e", "Briony", "British woman, for science", "short"),
    ("A4", "cc7f8544c64a439080193e9560100c5a", "Sienna", "Australian woman", "short"),
    ("A4", "08693107bb894885b0db51c242c73664", "Mike", "American man, a radio host", "short"),
    ("A4", "094e73cb70ee47778ed42e3599b519dc", "Simon", "Canadian man, a broadcaster", "short"),
    ("A4", "536d3a5e000945adb7038665781a4aca", "Ethan", "man, a curious explainer", "short"),
    ("A4", "e3cd384158934cc9a01029cd7d278634", "Laura", "woman, a confident narrator", "short"),
    ("A4", "cbc3add1f54546e6a4a1964bacb8b122", "Naomi", "American woman, warm", "short"),
)
#: Each service's own way of being told how to read. Mistral's is a number, 1
#: to 4; Fish's is a direction in brackets, put where each section starts.
EXPRESSIVE = 2.5
DIRECTION = "[warm and curious, telling a friend a good story]"


def sections(name: str) -> list:
    path = EAR / name
    if path.suffix == ".json":
        script = json.loads(path.read_text(encoding="utf-8"))["script"]
        return [script["lede"], script["nut_graf"], *script["body"], script["close"]]
    _, _, text = path.read_text(encoding="utf-8").partition("\n")      # the question
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]


def stories() -> list:
    return [{"id": i, "title": t, "sections": sections(f)} for i, t, f in STORIES]


def slug(service: str, name: str, directed: bool = False) -> str:
    return "-".join([SERVICES[service]["id"], *re.findall(r"[a-z]+", name.lower())]
                    + (["directed"] if directed else []))


def jobs() -> list:
    """[(voice slug, service, voice id, story id, directed)], the widest first."""
    out = []
    for service, voice, name, _, reads in CAST:
        for story, _, _ in STORIES:
            if story == SHORT or reads == "lead" or (reads == "full" and story != LONG):
                out.append((slug(service, name), service, voice, story, False))
            if reads == "lead" and story in DIRECTED:
                out.append((slug(service, name, True), service, voice, story, True))
    return sorted(out, key=lambda j: j[3] != SHORT)


def words_for(service: str, text: str, directed: bool) -> str:
    if directed and service == "A4":
        return "\n\n".join(f"{DIRECTION} {p}" for p in text.split("\n\n"))
    return text


def make(folder: Path, spend) -> int:
    texts = {s["id"]: corpus.spoken(s) for s in stories()}
    todo = [j for j in jobs() if not (folder / f"{j[0]}--{j[3]}.json").exists()]
    guess = {}
    for _, service, _, story, directed in todo:
        guess[service] = guess.get(service, 0) + HOSTED[service]().estimate(
            words_for(service, texts[story], directed))
    for service, cost in guess.items():
        print(f"{SERVICES[service]['name']}: {sum(j[1] == service for j in todo)} takes, about ${cost:.2f}")
    if spend is None or not todo:
        print("Nothing was sent.")
        return 0
    if sum(guess.values()) > spend:
        print(f"That is over ${spend:.2f}. Nothing was sent.")
        return 1
    folder.mkdir(parents=True, exist_ok=True)

    def say(job):
        name, service, voice, story, directed = job
        speaker = HOSTED[service]({"it": voice})
        if directed and service == "A3":
            speaker.extra = {"expressiveness": EXPRESSIVE}
        take = speaker.say(words_for(service, texts[story], directed), "it")
        if take.error:
            print(f"{name} {story}: {take.error}", flush=True)
            return 0.0, 1
        out = folder / f"{name}--{story}"
        out.with_suffix(".wav").write_bytes(wav_bytes(take.pcm, take.rate))
        out.with_suffix(".json").write_text(json.dumps({
            "voice": name, "story": story, "text": texts[story], "directed": directed,
            "cost_usd": take.cost_usd, "billed": take.billed, "first_ms": take.first_ms,
            "seconds": take.seconds}))
        print(f"{name} {story}: {take.seconds:.0f}s ${take.cost_usd:.4f}", flush=True)
        return take.cost_usd, 0

    # Two at once a service: neither says what its limit is.
    with ThreadPoolExecutor(len(guess)) as services:
        def through(service):
            with ThreadPoolExecutor(2) as pool:
                return list(pool.map(say, [j for j in todo if j[1] == service]))
        done = [d for part in services.map(through, guess) for d in part]
    print(f"Spent ${sum(d[0] for d in done):.4f}; failed {sum(d[1] for d in done)}")
    return int(any(d[1] for d in done))


def sentences_of(story: dict) -> list:
    """The story as the page and FAM's voice have it: sections of sentences."""
    from script_generator import split_sentences

    return [split_sentences(part) for part in story["sections"]]


def starts_of(sentences: list, heard: list, seconds: float) -> list:
    """When each sentence begins, from what the recogniser heard and when, so
    the page can change voice at the same sentence. One it did not catch is
    put where its share of the letters falls between those it did."""
    from tools.bakeoff import measure

    asked, first = [], []
    for s in sentences:
        first.append(len(asked))
        asked += measure.words(s)
    got = [(w, at) for word, at, _ in heard for w in measure.words(word)]
    found: dict = {}
    for b in SequenceMatcher(None, asked, [w for w, _ in got], autojunk=False).get_matching_blocks():
        found.update({b.a + n: got[b.b + n][1] for n in range(b.size)})
    # Only a word near the front says where a sentence begins.
    known = {0: 0.0, len(sentences): seconds}
    for n, at in enumerate(first[1:], 1):
        if at in found and found[at] > known[max(k for k in known if k < n)]:
            known[n] = max(0.0, found[at] - 0.05)
    letters = [0]
    for s in sentences:
        letters.append(letters[-1] + len(s))
    out = []
    for n in range(len(sentences)):
        a, b = max(k for k in known if k <= n), min(k for k in known if k > n)
        share = (letters[n] - letters[a]) / max(1, letters[b] - letters[a])
        out.append(round(known[a] + share * (known[b] - known[a]), 2))
    return out


def judged(folder: Path, name: str, story: dict, recognise) -> dict:
    """One take, trimmed, finished and packed as FAM's own is, with its
    sentence starts and any name or figure it got wrong. Kept beside it."""
    import finishing
    import voice_trials
    from tools.bakeoff import level, measure

    base = folder / f"{name}--{story['id']}"
    done, wav = base.with_suffix(".judged"), base.with_suffix(".wav")
    if done.exists() and done.stat().st_mtime > wav.stat().st_mtime:
        return json.loads(done.read_text())
    take = json.loads(base.with_suffix(".json").read_text())
    pcm, rate = read_wav(wav.read_bytes())
    pcm = finishing.Finish().clip(level.trimmed(pcm, rate), rate)
    base.with_suffix(".mp3").write_bytes(voice_trials.mp3(pcm, rate))
    x = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
    heard = measure.ending_again(x, rate, take["text"], recognise(x, rate), recognise)
    right = measure.said_right({"id": story["id"], "sections": story["sections"]}, take["text"], heard)
    lines = [s for part in sentences_of(story) for s in part]
    out = {"seconds": len(x) / rate, "starts": starts_of(lines, heard, len(x) / rate),
           "words": sum(len(s.split()) for s in lines), "right": right,
           "cost_usd": take["cost_usd"], "first_ms": take["first_ms"]}
    done.write_text(json.dumps(out))
    return out


def pack(folder: Path, out: Path) -> int:
    from tools.bakeoff import measure

    known = {s["id"]: s for s in stories()}
    made = [j for j in jobs() if (folder / f"{j[0]}--{j[3]}.json").exists()]
    recognise = measure.Recogniser()
    clips: dict = {}
    for n, (name, _, _, story, _) in enumerate(made, 1):
        found = judged(folder, name, known[story], recognise)
        wrong = found["right"]["wrong"] + (["the ending"] if found["right"]["cut"] else [])
        clips.setdefault(name, {})[story] = {
            "file": f"{name}--{story}.mp3", "missed": ", ".join(wrong),
            **{k: found[k] for k in ("seconds", "starts", "words")}}
        print(f"{n} of {len(made)} {name} {story}" + (f": check {wrong}" if wrong else ""), flush=True)
    voices = []
    for service, _, name, about, _ in CAST:
        for directed in (False, True):
            if (key := slug(service, name, directed)) in clips:
                voices.append({"id": key, "service": SERVICES[service]["name"],
                               "name": name + (", directed" if directed else ""),
                               "about": about + (f". {SERVICES[service]['how']}" if directed else "")})
    page = {"format": 1, "services": [s["says"] for s in SERVICES.values()], "voices": voices, "clips": clips,
            "stories": [{"id": s["id"], "title": s["title"], "sections": sentences_of(s)}
                        for s in known.values()]}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr("trials.json", json.dumps(page))
        for of in clips.values():
            for c in of.values():
                z.write(folder / c["file"], "clips/" + c["file"])
    print(f"{out}: {len(made)} recordings, {out.stat().st_size / 1e6:.0f} MB")
    return 0


def main(argv=None) -> int:
    top = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    top.add_argument("--dir", type=Path, default=FOLDER)
    top.add_argument("--spend", type=float)
    top.add_argument("--pack", type=Path)
    args = top.parse_args(argv)
    from tools.bakeoff.run import deployed

    if deployed():
        raise SystemExit("A hosted voice is never asked from a deployed service.")
    return pack(args.dir, args.pack) if args.pack else make(args.dir, args.spend)


if __name__ == "__main__":
    raise SystemExit(main())
