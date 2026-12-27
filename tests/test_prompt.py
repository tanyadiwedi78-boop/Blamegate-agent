from blamegate.config import MAX_CANDIDATE_SOURCE_LINES
from blamegate.prompt import build_prompt, format_candidates, trim_source, trim_tail


def candidate(name: str, source: str) -> dict:
    """One candidate in the shape the prompt takes."""
    return {"path": "calc.py", "name": name, "lineno": 1, "end_lineno": 99, "source": source}


def test_a_long_function_is_cut_at_the_line_cap() -> None:
    source = "\n".join("    value = " + str(number) for number in range(500))
    trimmed = trim_source(source, MAX_CANDIDATE_SOURCE_LINES)
    assert trimmed.splitlines()[0] == "    value = 0"
    assert "cut at " + str(MAX_CANDIDATE_SOURCE_LINES) + " lines" in trimmed
    assert len(trimmed.splitlines()) == MAX_CANDIDATE_SOURCE_LINES + 1


def test_a_short_function_is_left_alone() -> None:
    source = "def mul(a, b):\n    return a * b"
    assert trim_source(source, 10) == source


def test_the_traceback_keeps_its_innermost_lines() -> None:
    text = "\n".join("frame " + str(number) for number in range(200))
    trimmed = trim_tail(text, 5)
    assert trimmed.splitlines()[-1] == "frame 199"
    assert "cut to the last 5 lines" in trimmed


def test_the_prompt_stays_under_the_character_cap() -> None:
    huge = "    value = 1\n" * 5000
    candidates = [candidate("mul" + str(number), huge) for number in range(5)]
    prompt = build_prompt("tests/test_calc.py::test_mul", "E assert 0 == 6", "frame", candidates, 3000)
    assert len(prompt) <= 3100
    assert "the prompt was cut at 3000 characters" in prompt


def test_a_normal_prompt_is_not_cut() -> None:
    prompt = build_prompt("tests/test_calc.py::test_mul", "E assert 0 == 6", "frame", [candidate("mul", "def mul(a, b):\n    return a // b")])
    assert "the prompt was cut" not in prompt
    assert "tests/test_calc.py::test_mul" in prompt
    assert "def mul(a, b):" in prompt


def test_the_candidates_are_labelled_with_their_lines() -> None:
    text = format_candidates([candidate("mul", "def mul(a, b):\n    return a // b")])
    assert text.startswith("--- calc.py::mul (lines 1 to 99)")
