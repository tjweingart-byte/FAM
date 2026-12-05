"""§781: the voice worker reads weights baked into its image, offline, when
the image has them; the volume otherwise. No download, no GPU."""
from __future__ import annotations

import os
import pathlib
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from voice_worker import weights  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent


def fake_cache(home: pathlib.Path, repo: str, files, commit="abc123"):
    folder = home / "hub" / ("models--" + repo.replace("/", "--"))
    (folder / "refs").mkdir(parents=True, exist_ok=True)
    (folder / "refs" / "main").write_text(commit)
    snap = folder / "snapshots" / commit
    snap.mkdir(parents=True, exist_ok=True)
    for name in files:
        (snap / name).write_bytes(b"x")


def full_bake(home):
    fake_cache(home, weights.CHATTERBOX_REPO, weights.CHATTERBOX_FILES)
    fake_cache(home, weights.hearing_model(), ["config.json"])


def test_a_full_bake_is_used_offline(tmp_path):
    full_bake(tmp_path)
    env = {"FAM_BAKED_HF": str(tmp_path), "HF_HOME": "/runpod-volume/hf"}
    where, why = weights.use_baked(env)
    assert where == "image", why
    assert env["HF_HOME"] == str(tmp_path)
    assert env["HF_HUB_OFFLINE"] == "1" and env["TRANSFORMERS_OFFLINE"] == "1"


def test_a_missing_file_falls_back_to_the_volume(tmp_path):
    fake_cache(tmp_path, weights.CHATTERBOX_REPO, weights.CHATTERBOX_FILES[:-1])
    fake_cache(tmp_path, weights.hearing_model(), ["config.json"])
    env = {"FAM_BAKED_HF": str(tmp_path), "HF_HOME": "/runpod-volume/hf"}
    where, why = weights.use_baked(env)
    assert where == "volume" and "conds.pt" in why
    assert env["HF_HOME"] == "/runpod-volume/hf" and "HF_HUB_OFFLINE" not in env


def test_without_hearing_it_is_never_offline(tmp_path):
    """Offline with the recogniser missing would leave the round trip deaf."""
    fake_cache(tmp_path, weights.CHATTERBOX_REPO, weights.CHATTERBOX_FILES)
    env = {"FAM_BAKED_HF": str(tmp_path)}
    assert weights.use_baked(env)[0] == "volume"
    assert "HF_HUB_OFFLINE" not in env


def test_the_volume_can_be_chosen(tmp_path):
    full_bake(tmp_path)
    env = {"FAM_BAKED_HF": str(tmp_path), "VOICE_WEIGHTS": "volume"}
    assert weights.use_baked(env)[0] == "volume"
    assert "HF_HOME" not in env


def test_no_image_bake_is_the_old_behaviour(tmp_path):
    env = {"FAM_BAKED_HF": str(tmp_path / "absent"), "HF_HOME": "/state/hf"}
    assert weights.use_baked(env)[0] == "volume"
    assert env["HF_HOME"] == "/state/hf"


def test_the_files_are_chatterbox_0_1_7s():
    """`from_pretrained` in the pinned package downloads exactly these."""
    pins = (ROOT / "requirements-chatterbox.txt").read_text()
    assert "chatterbox-tts==0.1.7" in pins.replace(" ", "")
    assert weights.CHATTERBOX_FILES == ("ve.safetensors", "t3_cfg.safetensors",
                                        "s3gen.safetensors", "tokenizer.json",
                                        "conds.pt")


def test_the_image_bakes_before_the_tree_and_never_the_voices():
    docker = (ROOT / "Dockerfile.voice").read_text()
    bake = docker.index("weights.py --bake /opt/hf")
    assert bake < docker.index("COPY . .")
    assert "ARG BAKE_WEIGHTS=1" in docker
    assert "reference_3" not in docker[bake - 600:bake + 200]


def test_the_worker_decides_before_it_loads_anything():
    start = (ROOT / "voice_worker" / "start.py").read_text()
    main = start[start.index("def main()"):]
    assert main.index("use_baked()") < main.index("decide()")


def test_the_worker_says_where_its_weights_came_from(monkeypatch):
    from voice_worker import register

    monkeypatch.setenv("FAM_WEIGHTS_FROM", "image")
    assert register.identity()["weights_from"] == "image"
