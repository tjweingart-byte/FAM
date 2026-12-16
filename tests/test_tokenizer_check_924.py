"""§924 (episode quality plan, P2.4): what characters the voice is handed,
and a check the owner runs on the worker for which its tokenizer does not
know. The model is not here, so the check is tested with a fake tokenizer."""
import sys
from collections import Counter
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "tools"))  # never first: tools/ shadows app modules

import script_audit  # noqa: E402
import verify_voice  # noqa: E402


def test_characters_file_round_trips(tmp_path):
    found = Counter("Sélestat won 3. ")
    path = tmp_path / "chars.txt"
    path.write_text(script_audit.characters_text(found), encoding="utf-8")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("U+")
    assert "U+0020\tSPACE\t" in path.read_text(encoding="utf-8")
    assert sorted(verify_voice.read_characters(str(path))) == sorted(found)


def test_unknown_characters_are_named():
    vocab = {c: i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz.,?!'", start=1)}

    def encode(text):
        return [vocab.get(c, 0) for c in text]

    got = verify_voice.unknown_characters(list("aé,ñ?€ "), encode, 0)
    assert got == ["é", "ñ", "€"]


def test_a_character_that_breaks_the_encoder_is_unknown():
    def encode(text):
        raise ValueError(text)

    assert verify_voice.unknown_characters(["é"], encode, 0) == ["é"]


def test_audit_reads_what_the_voice_is_handed(tmp_path, monkeypatch):
    class Store:
        def __init__(self, path):
            pass

        def recent(self, limit):
            return [{"key": "k", "created": 9e12}]

        def get(self, key, current=False):
            return ["Up 3%."]

    import cache
    monkeypatch.setattr(cache, "SqliteScriptCache", Store)
    db = tmp_path / "scripts.db"
    db.write_bytes(b"")
    found = script_audit.voiced_characters(str(db), 14)
    assert "3" not in found and "%" not in found   # said as words first
    assert found["p"] and found["."]


def test_the_cli_writes_the_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(script_audit, "voiced_characters",
                        lambda db, days: Counter("ab"))
    out = tmp_path / "c.txt"
    assert script_audit.main(["--characters", str(out),
                              "--scripts-db", str(tmp_path / "none.db")]) == 0
    assert out.read_text(encoding="utf-8").count("U+") == 2
