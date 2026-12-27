from pathlib import Path

import pytest

from blamegate.change import Change
from blamegate.retrieve import function_entries
from blamegate.review import render_markdown, review_agent

CALC = '''"""Two functions, so a review can attribute one of them."""


def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


def mul(a: int, b: int) -> int:
    """Multiply two numbers."""
    return a * b
'''

TEST = '''from calc import add, mul


def test_add() -> None:
    assert add(2, 3) == 5


def test_mul() -> None:
    assert mul(2, 3) == 6
'''

ADD_ANSWER = {
    "cause_category": "swap_operator",
    "suspect_function": "calc.py::add",
    "evidence_line": "calc.py:6:return a - b",
    "change_type": "change_operator",
    "confidence": 0.9,
}

MUL_ANSWER = {
    "cause_category": "swap_operator",
    "suspect_function": "calc.py::mul",
    "evidence_line": "calc.py:11:return a // b",
    "change_type": "change_operator",
    "confidence": 0.9,
}

SETTINGS = {"brain": "stub", "stub": None, "base_url": "", "model": "a stand-in", "timeout_s": 60}


def make_repo(tmp_path: Path, break_add: bool, break_mul: bool) -> Path:
    """A repo with one or two broken functions and a test for each."""
    root = tmp_path / "repo"
    root.mkdir(parents=True)
    text = CALC
    if break_add:
        text = text.replace("    return a + b", "    return a - b")
    if break_mul:
        text = text.replace("    return a * b", "    return a // b")
    (root / "calc.py").write_text(text, encoding="utf-8")
    (root / "test_calc.py").write_text(TEST, encoding="utf-8")
    return root


def make_change(root: Path) -> Change:
    """The change a review would see: one added line inside mul."""
    functions = function_entries(root, root / "calc.py")
    touched = [entry for entry in functions if entry["name"] == "mul"]
    files = [{"path": "calc.py", "added": [{"line": 11, "text": "    return a // b"}], "removed": [], "hunks": 1}]
    return Change(
        route="git-diff",
        label="a fixture",
        source_repo=root,
        review_tree=root,
        base_ref="HEAD~1",
        head_ref="HEAD",
        head_sha="abcdef1234",
        files=files,
        functions=touched,
        named_tests=[],
        body="",
        url="",
        api_files=0,
    )


def brain_that_answers(answers: dict, prompts: list):
    """A stand-in brain that answers by the test id in the prompt and records every prompt."""

    def answer(prompt: str, mode: str, stub, base_url: str, model: str, timeout_s: int) -> dict:
        prompts.append(prompt)
        for test_id, reply in answers.items():
            if test_id in prompt:
                return dict(reply)
        raise RuntimeError("the stand-in brain had nothing for this prompt")

    return answer


def brain_that_raises_for(test_id: str, answers: dict, prompts: list):
    """A stand-in brain that fails on one test and answers the others."""

    def answer(prompt: str, mode: str, stub, base_url: str, model: str, timeout_s: int) -> dict:
        prompts.append(prompt)
        if test_id in prompt:
            raise RuntimeError("the endpoint answered 500")
        for key, reply in answers.items():
            if key in prompt:
                return dict(reply)
        raise RuntimeError("nothing for this prompt")

    return answer


def never_approved(diagnosis: dict, patch: dict, result: dict) -> bool:
    return False


def test_a_green_suite_gives_no_finding(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, False, False)
    monkeypatch.setattr("blamegate.review.get_diagnosis", brain_that_answers({}, []))
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    assert review["suite"]["green"] is True
    assert review["findings"] == []
    assert "No finding" in render_markdown(review)


def test_a_tool_error_becomes_an_observation_and_the_review_goes_on(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, True, True)
    prompts = []
    monkeypatch.setattr(
        "blamegate.review.get_diagnosis",
        brain_that_raises_for("test_add", {"test_mul": MUL_ANSWER}, prompts),
    )
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    assert len(review["findings"]) == 2
    assert "500" in review["findings"][0]["error"]
    assert review["findings"][0]["quote"] == ""
    assert review["findings"][1]["file"] == "calc.py"
    assert len(prompts) == 2


def test_the_prompt_is_rebuilt_for_each_finding(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, True, True)
    prompts = []
    monkeypatch.setattr(
        "blamegate.review.get_diagnosis",
        brain_that_answers({"test_add": ADD_ANSWER, "test_mul": MUL_ANSWER}, prompts),
    )
    review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    assert len(prompts) == 2
    assert "test_add" in prompts[0]
    assert "test_add" not in prompts[1]
    assert "test_mul" in prompts[1]


def test_a_patch_is_only_called_a_fix_when_the_suite_passes(tmp_path: Path, monkeypatch) -> None:
    green = make_repo(tmp_path / "green", False, True)
    monkeypatch.setattr(
        "blamegate.review.get_diagnosis",
        brain_that_answers({"test_mul": MUL_ANSWER}, []),
    )
    fixed = review_agent(make_change(green), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    assert fixed["findings"][0]["verified"] is True
    assert "the suite is green" in render_markdown(fixed)


def test_a_patch_that_leaves_the_suite_red_is_not_presented_as_a_fix(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, True, True)
    monkeypatch.setattr(
        "blamegate.review.get_diagnosis",
        brain_that_answers({"test_mul": MUL_ANSWER}, []),
    )
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    finding = review["findings"][-1]
    assert finding["verified"] is False
    assert finding["sandbox"]["fixed_test"] is True
    text = render_markdown(review)
    assert "the suite is still red" in text
    assert "not presented as a fix" in text


def test_no_finding_without_a_quote_from_the_code(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, False, True)
    wrong = dict(MUL_ANSWER)
    wrong["evidence_line"] = "calc.py:11:return a * b"
    monkeypatch.setattr("blamegate.review.get_diagnosis", brain_that_answers({"test_mul": wrong}, []))
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    finding = review["findings"][0]
    assert finding["quote"] == ""
    assert finding["patch"] == {}
    assert finding["verified"] is False
    assert "the evidence text does not match line 11" in finding["validation_errors"]


def test_a_repeated_patch_is_recorded_once_and_not_tried_again(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, True, True)
    monkeypatch.setattr(
        "blamegate.review.get_diagnosis",
        brain_that_answers({"test_add": MUL_ANSWER, "test_mul": MUL_ANSWER}, []),
    )
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    assert review["findings"][0]["repeat_of"] == 0
    assert review["findings"][1]["repeat_of"] == 1
    assert review["findings"][1]["candidates_tried"] == 0
    assert review["findings"][1]["verified"] is False


def test_the_review_stops_at_the_finding_cap(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, True, True)
    monkeypatch.setattr(
        "blamegate.review.get_diagnosis",
        brain_that_answers({"test_add": ADD_ANSWER, "test_mul": MUL_ANSWER}, []),
    )
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 1)
    assert len(review["findings"]) == 1
    assert "the cap is 1" in review["stopped_early"]


def test_nothing_is_applied_without_the_gate(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, False, True)
    monkeypatch.setattr("blamegate.review.get_diagnosis", brain_that_answers({"test_mul": MUL_ANSWER}, []))
    before = (root / "calc.py").read_text(encoding="utf-8")
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    assert (root / "calc.py").read_text(encoding="utf-8") == before
    assert review["applied"] == "dry run: nothing was applied"


def test_the_gate_is_asked_before_the_patch_is_written(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, False, True)
    monkeypatch.setattr("blamegate.review.get_diagnosis", brain_that_answers({"test_mul": MUL_ANSWER}, []))
    asked = []

    def approve(diagnosis: dict, patch: dict, result: dict) -> bool:
        asked.append(patch["line"])
        return True

    review = review_agent(make_change(root), SETTINGS, approve, tmp_path / "runs", False, 3)
    assert asked == [11]
    assert review["applied"] == "applied in the review copy and the suite is green"
    assert review["findings"][0]["suite_applied"] == {"passed": 2, "failed": 0}


def test_a_refused_patch_is_not_written(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, False, True)
    monkeypatch.setattr("blamegate.review.get_diagnosis", brain_that_answers({"test_mul": MUL_ANSWER}, []))
    before = (root / "calc.py").read_text(encoding="utf-8")
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", False, 3)
    assert review["applied"] == "rejected by the owner, nothing was written"
    assert (root / "calc.py").read_text(encoding="utf-8") == before


def test_the_record_is_written_even_when_nothing_is_found(tmp_path: Path, monkeypatch) -> None:
    root = make_repo(tmp_path, False, False)
    monkeypatch.setattr("blamegate.review.get_diagnosis", brain_that_answers({}, []))
    review = review_agent(make_change(root), SETTINGS, never_approved, tmp_path / "runs", True, 3)
    assert Path(review["record_path"]).exists()
    assert review["record_path"] in render_markdown(review)
