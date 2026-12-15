import json
from pathlib import Path

from blamegate.patch import (
    build_candidates,
    condition_variants,
    constant_variants,
    operator_variants,
    return_variants,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
MINI_REPO = REPO_ROOT / "samples" / "mini_repo"
GOOD = json.loads((REPO_ROOT / "samples" / "diagnosis.json").read_text(encoding="utf-8"))
LINE = "    if weight_kg < 5:"


def test_the_operator_repair_is_the_first_candidate() -> None:
    candidates = build_candidates(MINI_REPO, GOOD, 20)
    assert candidates
    assert candidates[0]["before"] == LINE
    assert candidates[0]["after"] == "    if weight_kg <= 5:"
    assert candidates[0]["line"] == 2
    assert candidates[0]["file"] == "src/shipping.py"


def test_candidates_are_capped() -> None:
    candidates = build_candidates(MINI_REPO, GOOD, 1)
    assert len(candidates) == 1


def test_operator_variants_do_not_split_a_two_character_operator() -> None:
    variants = operator_variants("    if weight_kg <= 5:")
    assert "    if weight_kg < 5:" in variants
    assert "    if weight_kg < 5= 5:" not in variants


def test_constant_variants_move_the_number() -> None:
    variants = constant_variants("    if weight_kg <= 5:")
    assert "    if weight_kg <= 6:" in variants
    assert "    if weight_kg <= 4:" in variants
    assert "    if weight_kg <= 50:" in variants


def test_condition_variants_wrap_the_test() -> None:
    variants = condition_variants(LINE)
    assert "    if not (weight_kg < 5):" in variants


def test_condition_variants_swap_and_for_or() -> None:
    variants = condition_variants("    if a and b:")
    assert "    if a or b:" in variants


def test_return_variants_use_the_other_returns() -> None:
    variants = return_variants("    return None", ["base"])
    assert variants == ["    return base"]


def test_a_change_type_with_no_line_to_edit_gives_nothing() -> None:
    answer = dict(GOOD)
    answer["change_type"] = "restore_return"
    answer["evidence_line"] = "src/shipping.py:3: base = 40"
    candidates = build_candidates(MINI_REPO, answer, 20)
    assert candidates == []
