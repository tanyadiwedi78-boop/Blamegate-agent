import json
import shutil
from pathlib import Path

from blamegate.cli import run_agent
from blamegate.brain import DEFAULT_BASE_URL
from blamegate.gate import gate

REPO_ROOT = Path(__file__).resolve().parent.parent
MINI_REPO = REPO_ROOT / "samples" / "mini_repo"
DIAGNOSIS = REPO_ROOT / "samples" / "diagnosis.json"

PATCH = {"file": "src/shipping.py", "line": 2, "before": "    if weight_kg < 5:", "after": "    if weight_kg <= 5:"}
RESULT = {"passed": True, "stage": "the full suite"}


def say_no(question: str) -> str:
    return "n"


def say_yes(question: str) -> str:
    return "y"


def say_yes_in_caps(question: str) -> str:
    return "Y"


def approve(diagnosis: dict, patch: dict, result: dict) -> bool:
    return True


def reject(diagnosis: dict, patch: dict, result: dict) -> bool:
    return False


def copy_sample(tmp_path: Path) -> Path:
    target = tmp_path / "mini_repo"
    shutil.copytree(MINI_REPO, target)
    return target


def test_the_gate_says_no_by_default() -> None:
    assert gate({}, PATCH, RESULT, say_no) is False


def test_the_gate_accepts_y() -> None:
    assert gate({}, PATCH, RESULT, say_yes) is True


def test_the_gate_accepts_a_capital_y() -> None:
    assert gate({}, PATCH, RESULT, say_yes_in_caps) is True


def test_an_approved_run_fixes_the_copy_and_writes_a_record(tmp_path: Path) -> None:
    repo = copy_sample(tmp_path)
    record = run_agent(repo, "stub", DIAGNOSIS, DEFAULT_BASE_URL, "", 60, True, approve, tmp_path / "runs")
    assert record["approved"] is True
    assert record["outcome"] == "applied and the suite is green"
    assert record["tests_after"]["failed"] == 0
    assert record["sandbox"]["isolation"] == "none"
    assert Path(record["record_path"]).exists()
    assert "if weight_kg <= 5:" in (repo / "src" / "shipping.py").read_text(encoding="utf-8")


def test_a_rejected_run_writes_nothing(tmp_path: Path) -> None:
    repo = copy_sample(tmp_path)
    before = (repo / "src" / "shipping.py").read_text(encoding="utf-8")
    record = run_agent(repo, "stub", DIAGNOSIS, DEFAULT_BASE_URL, "", 60, True, reject, tmp_path / "runs")
    assert record["approved"] is False
    assert record["outcome"] == "rejected by the owner, nothing was written"
    assert (repo / "src" / "shipping.py").read_text(encoding="utf-8") == before


def test_a_bad_answer_stops_before_any_patch(tmp_path: Path) -> None:
    repo = copy_sample(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text('{"cause_category": "bad_luck", "suspect_function": "nope", "evidence_line": "nope", "change_type": "nope", "confidence": 0.5}', encoding="utf-8")
    record = run_agent(repo, "stub", bad, DEFAULT_BASE_URL, "", 60, True, approve, tmp_path / "runs")
    assert record["outcome"] == "stopped: the answer did not pass validation"
    assert record["approved"] is None
    assert record["validation_errors"]


def test_a_brain_that_raises_still_writes_a_record(tmp_path: Path) -> None:
    repo = copy_sample(tmp_path)
    record = run_agent(repo, "http", None, DEFAULT_BASE_URL, "", 60, True, approve, tmp_path / "runs")
    assert record["outcome"].startswith("stopped: ")
    assert record["approved"] is None
    assert Path(record["record_path"]).exists()
    saved = json.loads(Path(record["record_path"]).read_text(encoding="utf-8"))
    assert saved["outcome"] == record["outcome"]
