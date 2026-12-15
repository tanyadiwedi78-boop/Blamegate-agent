"""The one prompt both repos send: a failing test, a traceback and five candidates."""

from __future__ import annotations

PROMPT_TEMPLATE = """You name the cause of one failing Python test.

A single small edit was made to one function in this repository. Name that function, the exact line that carries the evidence, the kind of cause, and the kind of change that repairs it. You never write the patch.

RULES:
1. Answer with one JSON object and nothing else. No sentence before it, no sentence after it.
2. Use exactly these keys: cause_category, suspect_function, evidence_line, change_type, confidence.
3. cause_category is one of: flip_comparison, swap_operator, wrong_variable, wrong_constant, invert_condition, remove_return.
4. change_type is one of: change_operator, swap_names, change_constant, invert_condition, restore_return.
5. suspect_function is the repo path, two colons, then the function name.
6. evidence_line is the path, a colon, the line number, a colon, then the source text on that line with the leading spaces removed.
7. Choose the function from the candidate list below. Never name a function that is not in it.
8. confidence is a number from 0.0 to 1.0.
9. Never guess a line number you did not read in a candidate.

FAILING TEST:
<FAILING_TEST>

TEST OUTPUT:
<SHORT_SUMMARY>

TRACEBACK:
<TRACEBACK>

CANDIDATE FUNCTIONS:
<CANDIDATES>
"""


def format_candidates(candidates: list[dict]) -> str:
    blocks = []
    for candidate in candidates:
        header = "--- " + candidate["path"] + "::" + candidate["name"]
        header = header + " (lines " + str(candidate["lineno"]) + " to " + str(candidate["end_lineno"]) + ")"
        blocks.append(header + "\n" + candidate["source"])
    return "\n\n".join(blocks)


def build_prompt(failing_test: str, short_summary: str, traceback_text: str, candidates: list[dict]) -> str:
    text = PROMPT_TEMPLATE
    text = text.replace("<FAILING_TEST>", failing_test)
    text = text.replace("<SHORT_SUMMARY>", short_summary.strip())
    text = text.replace("<TRACEBACK>", traceback_text.strip())
    text = text.replace("<CANDIDATES>", format_candidates(candidates))
    return text
