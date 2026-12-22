"""The voice's weights, baked into the worker image (§783).

Why
---
A flex worker that RunPod starts for a busy moment boots cold: ~73 s
measured (§329), and a chunk waiting on it waits all of that. Most of a boot
after the image is on the host is the model: `ChatterboxTTS.from_pretrained`
asks Hugging Face about five files (a network round trip each, on every
boot, even when they are cached) and then reads ~3 GB of them from the
network volume, which is a network filesystem, not the card's own disk.

Baked into the image the files are on local disk in a layer RunPod caches on
the host, and with `HF_HUB_OFFLINE=1` nothing asks Hugging Face at all. It
also **pins the weights**: every worker started from one image speaks with
the same files, where the volume held whatever `main` was the day the first
worker downloaded it (§176's "the voice drifts").

What stays on the volume: the reference recordings and their rights
records (`FAM_VOICES_DIR`), which never go into an image - a cloned voice in
a container registry is somebody's voice in a container registry. So does
`TORCHINDUCTOR_CACHE_DIR` if `CHATTERBOX_COMPILE` is ever turned on.

Two halves, both standalone (the Dockerfile runs this before the repository
is copied, so a code change does not re-download 4 GB):

    python voice_worker/weights.py --bake /opt/hf      at image build
    use_baked()                                         at worker start

`VOICE_WEIGHTS=volume` on the endpoint ignores the baked copy and reads
`HF_HOME` exactly as before.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import sys

#: Chatterbox 0.1.7's `from_pretrained` downloads exactly these.
CHATTERBOX_REPO = "ResembleAI/chatterbox"
CHATTERBOX_FILES = ("ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors",
                    "tokenizer.json", "conds.pt")
#: The worker's hearing (§325) loads this with `from_pretrained`; it must be
#: baked too, or `HF_HUB_OFFLINE` would leave the round trip unable to hear.
HEARING_DEFAULT = "facebook/wav2vec2-lv-60-espeak-cv-ft"
#: Where the image keeps them.
BAKED_HOME = "/opt/hf"


def hearing_model() -> str:
    return (os.environ.get("VOICE_HEARING_MODEL") or HEARING_DEFAULT).strip()


def transcriber() -> str:
    """The words recogniser (§978), baked only when the image names one."""
    return (os.environ.get("VOICE_TRANSCRIBER") or "").strip()


def _snapshot(home: pathlib.Path, repo: str) -> list:
    folder = home / "hub" / ("models--" + repo.replace("/", "--"))
    ref = folder / "refs" / "main"
    try:
        commit = ref.read_text(encoding="utf-8").strip()
    except OSError:
        return []
    snap = folder / "snapshots" / commit
    return [p.name for p in snap.iterdir()] if snap.is_dir() else []


def baked(home: str = BAKED_HOME) -> tuple[bool, str]:
    """Whether `home` holds every file the worker loads, and what is missing."""
    root = pathlib.Path(home)
    have = set(_snapshot(root, CHATTERBOX_REPO))
    missing = [f for f in CHATTERBOX_FILES if f not in have]
    if missing:
        return False, f"{CHATTERBOX_REPO} lacks {', '.join(missing)} in {home}"
    if not _snapshot(root, hearing_model()):
        return False, f"{hearing_model()} is not in {home}"
    # A missing transcriber costs the gate its word check, never the voice.
    return True, f"{CHATTERBOX_REPO} and {hearing_model()} in {home}"


def use_baked(environ: dict | None = None) -> tuple[str, str]:
    """At worker start, before anything imports Hugging Face: point `HF_HOME`
    at the baked weights and stop every network check, when the image has
    them. Returns `(where, why)`, where is `image` or `volume`."""
    env = os.environ if environ is None else environ
    if (env.get("VOICE_WEIGHTS") or "").strip().lower() == "volume":
        return "volume", "VOICE_WEIGHTS=volume was set"
    home = (env.get("FAM_BAKED_HF") or BAKED_HOME).strip()
    ok, why = baked(home)
    if not ok:
        return "volume", f"no baked weights ({why}); reading HF_HOME"
    env["HF_HOME"] = home
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    return "image", f"baked into the image: {why}"


def bake(home: str, revision: str = "main") -> None:
    """Download every file the worker loads into `home`. Build time only."""
    os.environ["HF_HOME"] = home
    from huggingface_hub import hf_hub_download, snapshot_download

    for name in CHATTERBOX_FILES:
        hf_hub_download(repo_id=CHATTERBOX_REPO, filename=name, revision=revision)
    snapshot_download(repo_id=hearing_model(),
                      allow_patterns=["*.json", "*.safetensors", "*.bin", "*.txt"])
    if transcriber():
        snapshot_download(repo_id=transcriber(),
                          allow_patterns=["*.json", "*.safetensors", "*.txt"])
    if revision != "main":
        # `weights_revision()` reads refs/main; a pinned bake still says
        # which commit it holds.
        folder = (pathlib.Path(home) / "hub"
                  / ("models--" + CHATTERBOX_REPO.replace("/", "--")))
        (folder / "refs").mkdir(parents=True, exist_ok=True)
        (folder / "refs" / "main").write_text(revision, encoding="utf-8")
    ok, why = baked(home)
    if not ok:
        raise SystemExit(f"the bake is incomplete: {why}")
    print(f"baked: {why}")


def main(argv: list | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--bake", metavar="HOME", required=True,
                        help="download the weights into this HF_HOME")
    parser.add_argument("--revision", default="main",
                        help="the Chatterbox commit to bake (default main)")
    args = parser.parse_args(argv)
    bake(args.bake, args.revision)


if __name__ == "__main__":
    main(sys.argv[1:])
