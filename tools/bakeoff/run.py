#!/usr/bin/env python3
"""The bake-off, a step at a time. `docs/audio/BAKEOFF.md` says why.

    run.py freeze                       real episodes, on production's shell
    run.py voices A4                    the voices a provider offers
    run.py audition A4 --ellie ID ID --sinco ID ID    a passage in each, on a page
    run.py choose A4 ID ID              the two it will use: Ellie's part, Sinco's
    run.py make                         what it would cost; nothing is sent
    run.py make --spend 5               make the takes, stopping at $5
    run.py measure                      the numbers
    run.py stage1                       a page with every voice named
    run.py blind A0 A3 A4 A5            the blind page: four voices, six episodes
    run.py report --votes codes.txt     the scorecard and the rule applied
    run.py ship                         FAM's own takes out of production (R2, a day)

Everything lands in `~/.fam/bakeoff` (`--dir`), never in the repository. A take
already made is not made or paid for again. Hosted voices are refused on a
deployed service; FAM's own two only speak on one.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.bakeoff import corpus, fam_voice  # noqa: E402
from tools.bakeoff.voices import HOSTED, VoiceError, read_wav, wav_bytes  # noqa: E402

DEFAULT = Path.home() / ".fam" / "bakeoff"
ALL = (*fam_voice.ARMS, *HOSTED)
#: The most `ship` holds at once.
PIECE = 40_000_000


def deployed() -> bool:
    return bool(os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"))


def load_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def items(folder: Path) -> list:
    frozen = folder / "corpus.json"
    return corpus.load(frozen if frozen.exists() else None)


def voice(arm: str, folder: Path, model: str = ""):
    if arm in fam_voice.ARMS:
        return fam_voice.Fam(arm)
    if deployed():
        raise SystemExit("A hosted voice is never asked from a deployed service. This is a "
                         "listening test, not something a listener hears.")
    return HOSTED[arm](load_json(folder / "voices.json", {}).get(arm), model)


def plan(folder: Path, arms: list, episodes: int, runs: int, hard: bool) -> list:
    """[(arm, item, run)] still to make."""
    every = items(folder)
    whole = [i for i in every if not i.get("torture")][:episodes or None]
    wanted = whole + ([i for i in every if i.get("torture")] if hard else [])
    out = []
    for arm in arms:
        for run in range(1, runs + 1):
            for item in wanted:
                # A sentence is said once: its three runs would cost as much as
                # they tell, and the episodes measure the variance.
                if item.get("torture") and run > 1:
                    continue
                kept = load_json(folder / "takes" / arm / f"{item['id']}-r{run}.json", {})
                if not kept or kept.get("error"):
                    out.append((arm, item, run))
    return out


def save(folder: Path, arm: str, item: dict, run: int, text: str, take) -> None:
    where = folder / "takes" / arm
    where.mkdir(parents=True, exist_ok=True)
    name = f"{item['id']}-r{run}"
    if take.pcm and not take.error:
        (where / f"{name}.wav").write_bytes(wav_bytes(take.pcm, take.rate))
    # Last, so a take half written is made again.
    (where / f"{name}.json").write_text(json.dumps({
        "arm": arm, "item": item["id"], "run": run, "text": text, "at": time.time(),
        **{k: v for k, v in vars(take).items() if k != "pcm"}}))


def make(args) -> int:
    folder, models = args.dir, dict(m.split("=", 1) for m in args.model or [])
    speakers = {a: voice(a, folder, models.get(a, "")) for a in args.arms}
    todo = plan(folder, args.arms, args.episodes, args.runs, not args.no_hard)
    texts = {i["id"]: corpus.spoken(i) for _, i, _ in todo}
    guess = {a: sum(speakers[a].estimate(texts[i["id"]]) for b, i, _ in todo if a == b) for a in args.arms}
    for a in args.arms:
        count = sum(b == a for b, _, _ in todo)
        print(f"{a}  {speakers[a].name:<28} {count:>4} takes  about ${guess[a]:.2f}")
    total = sum(guess.values())
    print(f"In all about ${total:.2f}, at list price and nothing made twice.")
    if args.spend is None:
        print("Nothing was sent. Add --spend DOLLARS to make them; it stops there.")
        return 0
    if total > args.spend:
        print(f"That is over ${args.spend:.2f}. Nothing was sent.")
        return 1
    spent, failed = 0.0, {}
    for arm in args.arms:
        # One at a time by default: a first-audio time taken beside three other
        # requests is not what a listener would wait.
        mine, wide = [t for t in todo if t[0] == arm], 1 if arm in fam_voice.ARMS else args.at_once
        for n in range(0, len(mine), wide):
            batch = mine[n:n + wide]
            if spent + sum(speakers[arm].estimate(texts[i["id"]]) for _, i, _ in batch) > args.spend:
                print(f"Stopped at ${spent:.2f}: the next would pass ${args.spend:.2f}.")
                return 1
            if failed.get(arm, 0) >= 3 and failed[arm] == n:
                print(f"{arm}: the first {n} all failed, so the rest were not tried.")
                break

            def say(job):
                _, item, run = job
                if arm in fam_voice.ARMS:
                    return speakers[arm].speak(item, run)
                return speakers[arm].say(texts[item["id"]], item["voice"], run)
            with ThreadPoolExecutor(wide) as pool:
                takes = list(pool.map(say, batch))
            for (_, item, run), take in zip(batch, takes):
                spent += take.cost_usd
                save(folder, arm, item, run, texts[item["id"]], take)
                failed[arm] = failed.get(arm, 0) + bool(take.error)
                print(f"{arm} {item['id']} r{run}: " + (take.error or
                      f"{take.seconds:.1f}s, first audio {take.first_ms:.0f} ms, ${take.cost_usd:.4f}"),
                      flush=True)
    print(f"Spent ${spent:.4f}" + (f"; failed: {failed}" if any(failed.values()) else ""))
    return 0


def records(folder: Path) -> list:
    return [(p, json.loads(p.read_text())) for p in sorted((folder / "takes").glob("*/*.json"))]


def measure_all(args) -> int:
    from tools.bakeoff import measure

    known = {i["id"]: i for i in items(args.dir)}
    try:
        recognise = None if args.no_words else measure.Recogniser()
    except ImportError:
        print("No recogniser here (pip install faster-whisper): the words are not judged.")
        recognise = None
    old, out = load_json(args.dir / "found.json", {}), {}
    for path, take in records(args.dir):
        name, item = f"{take['arm']}/{path.stem}", known.get(take["item"])
        if item is None or take["error"]:
            continue
        had = old.get(name)
        if had and had["at"] == take["at"] and ("wer" in had["found"] or recognise is None):
            out[name] = had
            continue
        pcm, rate = read_wav(path.with_suffix(".wav").read_bytes())
        out[name] = {"at": take["at"], "found": measure.one(item, take["text"], take, pcm, rate, recognise)}
        print(name, flush=True)
        (args.dir / "found.json").write_text(json.dumps({**old, **out}))
    (args.dir / "found.json").write_text(json.dumps(out))
    return 0


def cards(folder: Path) -> dict:
    from tools.bakeoff import measure

    known, found, rows = {i["id"]: i for i in items(folder)}, load_json(folder / "found.json", {}), {}
    for path, take in records(folder):
        if take["item"] in known:
            rows.setdefault(take["arm"], []).append({
                "item": known[take["item"]], "take": take,
                "found": None if take["error"] else (found.get(f"{take['arm']}/{path.stem}") or {}).get("found")})
    return {a: measure.summary(rows[a]) for a in ALL if a in rows}


def _clip(folder: Path, arms: list, episodes: list):
    """`put(arm, episode, path)`, each take levelled once however many pages it
    is on, a few at a time."""
    from tools.bakeoff import level

    def kept(arm, episode):
        return folder / "levelled" / arm / f"{episode}.mp3"

    def ready(job):
        wav, out = folder / "takes" / job[0] / f"{job[1]}-r1.wav", kept(*job)
        if not out.exists() or out.stat().st_mtime < wav.stat().st_mtime:
            level.clip(wav, out)
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        list(pool.map(ready, [(a, e) for a in arms for e in episodes]))

    def put(arm, episode, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(kept(arm, episode), path)
    return put


def _name(arm: str) -> str:
    return fam_voice.Fam(arm).name if arm in fam_voice.ARMS else HOSTED[arm].name


def _whole(folder: Path, arms: list, want: int, hard: str = "") -> list:
    """Episodes every one of `arms` has read, a kind turn about, `want` at
    most; or the hard sentences of one kind."""
    ready: dict = {}
    for i in items(folder):
        if (i["kind"] == hard if hard else not i.get("torture")) and all((folder / "takes" / a / f"{i['id']}-r1.wav").exists() for a in arms):
            ready.setdefault(i["kind"], []).append(i)
    out: list = []
    while len(out) < want and any(ready.values()):
        out += [rows.pop(0) for rows in ready.values() if rows]
    return out[:want]


def stage1(args) -> int:
    from tools.bakeoff import measure, panel

    arms = args.arms or [a for a in ALL if (args.dir / "takes" / a).exists()]
    chosen, out = _whole(args.dir, arms, 6), args.dir / "stage1"
    if not chosen:
        raise SystemExit(f"No episode has been read by all of {', '.join(arms)}.")
    chosen += _whole(args.dir, arms, 10, measure.EAR)
    clip = _clip(args.dir, arms, [i["id"] for i in chosen])
    groups = []
    for item in chosen:
        row = []
        for arm in arms:
            src = f"clips/{arm}-{item['id']}.mp3"
            clip(arm, item["id"], out / src)
            row.append({"label": f"{arm}: {_name(arm)}", "src": src})
        groups.append({"title": item.get("title") or corpus.spoken(item), "clips": row})
    print(panel.named(out, "Stage 1: every voice", "The same scripts in each voice, equally loud. Not "
                      "blind: this is for cutting to three finalists. The short ones at the end are for "
                      "your ear alone: is each word that is spelled twice said both ways?", groups, args.one_file))
    return 0


def blind(args) -> int:
    from tools.bakeoff import panel

    chosen = [i["id"] for i in _whole(args.dir, args.arms, panel.PAIRS)]
    if len(args.arms) != 4 or len(chosen) != panel.PAIRS:
        raise SystemExit("A blind test is four voices and six episodes all four have read; "
                         f"this is {len(args.arms)} and {len(chosen)}.")
    if list(args.dir.glob("blind-key.json")) and not args.again:
        raise SystemExit("There is a blind test here already, and making another would orphan its "
                         "votes. --again if none are out.")
    print(panel.blind(args.dir / "blind", args.arms, chosen,
                      _clip(args.dir, args.arms, chosen), one_file=args.one_file))
    print(f"Send out the folder, never {args.dir / 'blind-key.json'}, which says which voice is which.")
    return 0


def report(args) -> int:
    from tools import cost_model
    from tools.bakeoff import panel
    from tools.bakeoff import report as R

    key, listeners, problems = load_json(args.dir / "blind-key.json", None), [], []
    if args.votes:
        if not key:
            raise SystemExit("No blind test was made here, so the codes cannot be read.")
        listeners, problems = panel.read_codes(args.votes.read_text(encoding="utf-8"), key)
    scored = cards(args.dir)
    if not scored:
        raise SystemExit("Nothing has been made yet.")
    monthly = {a: cost_model.own_voice_month(args.a_month, cost_model.RETAKES if a == "A1" else 1.0)
               if a in fam_voice.ARMS else cost_model.api_episode(HOSTED[a].per_million) * args.a_month
               for a in scored}
    text = R.write({a: _name(a) for a in ALL}, scored, listeners, problems, monthly)
    text += f"\nMonthly costs are for {args.a_month:,} new episodes, at list price.\n"
    (args.dir / "BAKEOFF_REPORT.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


def freeze(args) -> int:
    import cache

    found = corpus.freeze(cache.build_cache())
    args.dir.mkdir(parents=True, exist_ok=True)
    out = args.dir / "corpus.json"
    if out.exists():
        raise SystemExit(f"{out} is already frozen. Every voice must read the same words, so it "
                         "is not replaced; use another --dir.")
    out.write_text(json.dumps(found, indent=1, ensure_ascii=False), encoding="utf-8")
    for kind, want in corpus.WANTED.items():
        print(f"{kind}: {sum(i['kind'] == kind for i in found)} of {want}")
    print(out)
    return 0


def voices(args) -> int:
    speaker = voice(args.arm, args.dir)
    if hasattr(speaker, "listed"):
        for row in speaker.listed():
            print(f"{row['id']}  {row['name']}  {row['about']}")
    else:
        print(f"{speaker.name} has no list to ask for here; using {speaker.voices}. "
              "Its page is in docs/audio/BAKEOFF.md.")
    return 0


PASSAGE = "house-fed-raises-rates"


def audition(args) -> int:
    """One passage in each voice named, on a page, under the part it is for."""
    from tools.bakeoff import level, panel

    speaker, out, groups = voice(args.arm, args.dir), args.dir / f"audition-{args.arm}", []
    known = {v["id"]: v for v in speaker.listed()} if hasattr(speaker, "listed") else {}
    item = next(i for i in corpus.house() if i["id"] == PASSAGE)
    text = corpus.spoken({**item, "sections": item["sections"][:2]})
    print(f"About ${speaker.estimate(text) * len(args.ellie + args.sinco):.3f}.")
    for part, ids in (("ellie", args.ellie), ("sinco", args.sinco)):
        row = []
        with ThreadPoolExecutor(3) as pool:          # nobody is timing these
            takes = list(pool.map(
                lambda vid: HOSTED[args.arm]({"ellie": vid}).say(text, "ellie"), ids))
        for vid, take in zip(ids, takes):
            who = known.get(vid, {})
            print(f"{part} {who.get('name', '')} {vid}: " + (
                take.error or f"{take.seconds:.1f}s, first audio {take.first_ms:.0f} ms"), flush=True)
            if take.error:
                continue
            pcm, _, _ = level.levelled(take.pcm, take.rate)
            level.mp3(pcm, out / "clips" / f"{part}-{len(row)}.mp3")
            row.append({"label": who.get("name") or vid, "about": who.get("about", ""),
                        "src": f"clips/{part}-{len(row)}.mp3"})
        if row:
            groups.append({"title": f"For {part.capitalize()}'s part", "clips": row})
    if groups:
        print(panel.named(out, f"{speaker.name} voices", "The same passage in each voice, equally loud. "
                          "Choose one for each part.", groups, args.one_file))
    return 0 if groups else 1


def choose(args) -> int:
    path = args.dir / "voices.json"
    if (args.dir / "takes" / args.arm).exists():
        raise SystemExit(f"{args.arm} has already read some of the test. A voice is frozen once it "
                         "starts; use another --dir.")
    args.dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**load_json(path, {}), args.arm: {"ellie": args.ellie, "sinco": args.sinco}}, indent=1))
    print(path)
    return 0


def ship(args) -> int:
    """FAM's takes and the frozen words as zip files in the bucket kept audio
    already uses, each with a link good for a day. Under `recent/`, which the
    bucket empties after eight days, so nobody has to remember to. In pieces
    of `PIECE` bytes: it runs on the machine that serves listeners, and the
    whole set, some 900 MB, was held in its memory three times over (§993)."""
    import audio_store

    store = audio_store.get_store()
    if store is None:
        raise SystemExit("No bucket is configured here, so there is nowhere to put them.")
    import io
    pieces, size = [[]], 0
    for path in [args.dir / "corpus.json", *(p for a in fam_voice.ARMS for p in sorted(
            (args.dir / "takes" / a).glob("*")))]:
        if not path.exists():
            continue
        if pieces[-1] and size + path.stat().st_size > PIECE:
            pieces.append([])
            size = 0
        pieces[-1].append(path)
        size += path.stat().st_size
    if not pieces[-1]:
        raise SystemExit("Nothing has been made here yet.")
    stamp = int(time.time())
    print("Good for a day; anyone with these can download the takes. Unzip all into one folder:")
    for n, paths in enumerate(pieces, 1):
        out = io.BytesIO()
        # Speech packs to about four fifths; the links are fewer for it.
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for path in paths:
                z.write(path, path.relative_to(args.dir))
        name = f"{audio_store.RECENT}_bakeoff-{stamp}-{n}.zip"
        store.put(name, out.getvalue())
        print(f"{n} of {len(pieces)}: {store.link(name, 86400)}", flush=True)
    return 0


def main(argv=None) -> int:
    top = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    top.add_argument("--dir", type=Path, default=DEFAULT)
    sub = top.add_subparsers(dest="what", required=True)

    def add(name, run):
        p = sub.add_parser(name)
        p.set_defaults(run=run)
        return p
    add("freeze", freeze)
    add("ship", ship)
    p = add("voices", voices)
    p.add_argument("arm", choices=HOSTED)
    p = add("audition", audition)
    p.add_argument("arm", choices=HOSTED)
    p.add_argument("--ellie", nargs="*", default=[], metavar="ID")
    p.add_argument("--sinco", nargs="*", default=[], metavar="ID")
    p.add_argument("--one-file", action="store_true")
    p = add("choose", choose)
    p.add_argument("arm", choices=HOSTED)
    p.add_argument("ellie")
    p.add_argument("sinco")
    p = add("make", make)
    p.add_argument("arms", nargs="*", default=[], metavar="ARM")
    p.add_argument("--spend", type=float)
    p.add_argument("--episodes", type=int, default=0, help="the first N; all by default")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--no-hard", action="store_true", help="leave out the forty hard sentences")
    p.add_argument("--at-once", type=int, default=1)
    p.add_argument("--model", action="append", metavar="ARM=MODEL")
    p = add("measure", measure_all)
    p.add_argument("--no-words", action="store_true")
    p = add("stage1", stage1)
    p.add_argument("arms", nargs="*")
    p.add_argument("--one-file", action="store_true")
    p = add("blind", blind)
    p.add_argument("arms", nargs="+")
    p.add_argument("--one-file", action="store_true")
    p.add_argument("--again", action="store_true")
    p = add("report", report)
    p.add_argument("--votes", type=Path)
    p.add_argument("--a-month", type=int, default=3300, help="new episodes a month (docs/FINANCIAL.md 0.6)")
    args = top.parse_args(argv)
    if args.what == "make":
        args.arms = args.arms or list(fam_voice.ARMS if deployed() else HOSTED)
    for arm in getattr(args, "arms", None) or []:
        if arm not in ALL:
            top.error(f"{arm} is not one of {', '.join(ALL)}")
    try:
        return args.run(args)
    except VoiceError as exc:
        print(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
