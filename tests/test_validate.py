import json
from pathlib import Path

from blamegate.validate import load_contract, parse_evidence, validate_answer

REPO_ROOT = Path(__file__).resolve().parent.parent
MINI_REPO = REPO_ROOT / "samples" / "mini_repo"
CONTRACT = load_contract(REPO_ROOT / "contract" / "v1.json")
GOOD = json.loads((REPO_ROOT / "samples" / "diagnosis.json").read_text(encoding="utf-8"))


def test_the_stub_answer_passes() -> None:
    assert validate_answer(GOOD, MINI_REPO, CONTRACT) == []


def test_evidence_line_parses() -> None:
    parsed = parse_evidence("src/shipping.py:2: if weight_kg < 5:")
    assert parsed == ("src/shipping.py", 2, "if weight_kg < 5:")


def test_a_missing_key_is_reported() -> None:
    answer = dict(GOOD)
    del answer["confidence"]
    errors = validate_answer(answer, MINI_REPO, CONTRACT)
    assert errors == ["missing key: confidence"]


def test_an_unknown_kind_is_reported() -> None:
    answer = dict(GOOD)
    answer["cause_category"] = "bad_luck"
    errors = validate_answer(answer, MINI_REPO, CONTRACT)
    assert any("cause_category" in error for error in errors)


def test_a_function_that_is_not_in_the_file_is_reported() -> None:
    answer = dict(GOOD)
    answer["suspect_function"] = "src/shipping.py::delivery_estimate"
    errors = validate_answer(answer, MINI_REPO, CONTRACT)
    assert any("not in that file" in error for error in errors)


def test_evidence_text_that_does_not_match_the_file_is_reported() -> None:
    answer = dict(GOOD)
    answer["evidence_line"] = "src/shipping.py:2: if weight_kg <= 5:"
    errors = validate_answer(answer, MINI_REPO, CONTRACT)
    assert any("does not match line" in error for error in errors)


def test_a_line_outside_the_file_is_reported() -> None:
    answer = dict(GOOD)
    answer["evidence_line"] = "src/shipping.py:900: if weight_kg < 5:"
    errors = validate_answer(answer, MINI_REPO, CONTRACT)
    assert any("outside the file" in error for error in errors)


def test_confidence_outside_the_range_is_reported() -> None:
    answer = dict(GOOD)
    answer["confidence"] = 1.4
    errors = validate_answer(answer, MINI_REPO, CONTRACT)
    assert any("outside 0.0 to 1.0" in error for error in errors)


def test_every_problem_is_reported_at_once() -> None:
    answer = {"cause_category": "bad_luck", "suspect_function": "nope", "evidence_line": "nope", "change_type": "nope", "confidence": "high"}
    errors = validate_answer(answer, MINI_REPO, CONTRACT)
    assert len(errors) >= 4
