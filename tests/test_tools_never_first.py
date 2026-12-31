"""PROBLEMS.md §1037: `tools/` never goes first on a test's import path.

Eight files there share a name with one of the app's own modules. With the
folder first, whichever test ran next in the same process got the tool
instead: `module 'refile_old' has no attribute 'current_node'`, on GitHub
only, and only when a new test file had changed which ran together.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_no_test_puts_tools_before_the_app():
    wrong = [f"{path.name}:{n}"
             for path in sorted((ROOT / "tests").glob("*.py")) if path.name != Path(__file__).name
             for n, line in enumerate(path.read_text().splitlines(), 1)
             if re.search(r"(sys\.path\.insert\(0,|syspath_prepend\().*tools", line)]
    assert not wrong, f"append it instead: {wrong}"


def test_there_is_still_something_to_shadow():
    both = {p.name for p in (ROOT / "tools").glob("*.py")} & {p.name for p in ROOT.glob("*.py")}
    assert "refile_old.py" in both
