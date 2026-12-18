"""`tools/cutoff_eval.py` (§903): offered by the writing run, and its report
reads a row without a model call."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _tool():
    spec = importlib.util.spec_from_file_location("cutoff_eval", ROOT / "tools" / "cutoff_eval.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_writing_run_offers_it():
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import writing_run

    assert "tools/cutoff_eval.py" in writing_run.TOOLS
    assert "- tools/cutoff_eval.py" in (ROOT / ".github/workflows/writing.yml").read_text()


def test_the_report_marks_a_continuation_and_a_mend():
    tool = _tool()
    row = {"kind": "myfam", "minutes": 1.5, "question": "q", "refused": "",
           "said": ["The Bills won.", "Allen threw the winner late."],
           "continued": ["Allen threw the winner late."], "words": 7,
           "est_seconds": 3, "floor": 112, "structured": True,
           "close_lost": False, "unknown": ["closing_line"], "record": {},
           "score_drops": ["no scoreboard: a -> b".join(["mended, kept: ", ""])],
           "why_continued": "short", "continued_words": 5, "incomplete": "",
           "errors": [], "dollars": 0.01, "seconds": 1.0, "title": ""}
    text = tool.report([row])
    assert "» Allen threw the winner late." in text
    assert "- continued at the tap: 1 (short)" in text
    assert "1 sentence(s) mended" in text and "closing_line" in text
