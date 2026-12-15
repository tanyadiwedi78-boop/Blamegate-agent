"""Show the run and take the answer. Nothing is written before y."""

from __future__ import annotations


def format_diff(patch: dict) -> str:
    return "- " + patch["before"] + "\n+ " + patch["after"]


def show(diagnosis: dict, patch: dict, test_result: dict) -> None:
    print("")
    print("diagnosis")
    for key in ["cause_category", "suspect_function", "evidence_line", "change_type", "confidence"]:
        print("  " + key.ljust(18) + str(diagnosis.get(key)))
    print("")
    print("patch, " + patch["file"] + " line " + str(patch["line"]))
    print(format_diff(patch))
    print("")
    print("sandbox result: the failing test passed, the full suite passed: " + str(test_result.get("passed")))
    print("")


def ask(input_fn) -> bool:
    answer = input_fn("apply this patch? y or N: ")
    return answer.strip().lower() == "y"


def gate(diagnosis: dict, patch: dict, test_result: dict, input_fn) -> bool:
    show(diagnosis, patch, test_result)
    return ask(input_fn)
