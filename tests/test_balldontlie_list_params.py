"""Every list parameter sent to BALLDONTLIE is spelled with its brackets.

BALLDONTLIE answers `game_ids=1` with 400 "must be an array (use
game_ids[]=value)". §890 found it for the NFL's `team_ids`; the 12.14
outside-services page showed 72 NHL requests failing the same way
(`/nhl/v1/box_scores`: `game_ids`), and `seasons` and `event_ids` had the
same spelling beside them. This reads every module that calls BALLDONTLIE
for a list key written bare.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: A list parameter as a dict key, written without "[]".
_BARE = re.compile(r'["\'](\w+_ids|seasons|dates|season_types|positions)["\']\s*:')


def _callers():
    for path in sorted(ROOT.glob("*.py")):
        if path.name == "app.py":
            continue     # answers JSON of its own: its `topic_ids` are not these
        text = path.read_text()
        # A module that sends requests through BALLDONTLIE's client.
        if "balldontlie" in text and ("._pages(" in text or "client.get(league" in text
                                      or ".get(league" in text):
            yield path, text


def test_no_list_parameter_is_sent_without_its_brackets():
    bare = [f"{path.name}:{text[:m.start()].count(chr(10)) + 1}: {m.group(1)}"
            for path, text in _callers() for m in _BARE.finditer(text)]
    assert not bare, "send these as name[] (BALLDONTLIE refuses them bare):\n" + "\n".join(bare)


def test_the_scan_reads_the_modules_that_call_it():
    names = {path.name for path, _ in _callers()}
    assert {"matchup.py", "balldontlie_scores.py"} <= names
