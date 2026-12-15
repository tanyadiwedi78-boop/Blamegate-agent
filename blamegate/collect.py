"""Find the first failing test and the two lines a reader needs about it."""

from __future__ import annotations

import re
from pathlib import Path

from blamegate.sandbox import pytest_command, run_in_sandbox

SUMMARY_PATTERN = re.compile(r"(?P<count>\d+) (?P<word>passed|failed|error|errors)")


def count_results(output: str) -> dict:
    """Passed and failed counts from pytest's last summary line."""
    passed = 0
    failed = 0
    for match in SUMMARY_PATTERN.finditer(output):
        if match.group("word") == "passed":
            passed = int(match.group("count"))
        else:
            failed = failed + int(match.group("count"))
    return {"passed": passed, "failed": failed}


def failing_ids(output: str) -> list[str]:
    ids = []
    for line in output.splitlines():
        if not line.startswith("FAILED "):
            continue
        parts = line.split(" ")
        if len(parts) > 1 and parts[1] not in ids:
            ids.append(parts[1])
    return ids


def summary_lines(output: str, test_id: str) -> str:
    picked = []
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("FAILED " + test_id):
            picked.append(stripped)
        if stripped.startswith("E "):
            picked.append(stripped)
    if not picked:
        return "no summary"
    return "\n".join(picked[-3:])[:400]


def collect_first_failure(repo_path: Path, timeout_s: int) -> dict:
    """Run the suite in the sandbox, then re-run the one failing test for its traceback."""
    suite = run_in_sandbox(repo_path, pytest_command(None), timeout_s)
    if suite.timed_out:
        raise RuntimeError("the suite hit the sandbox timeout of " + str(timeout_s) + " seconds")
    if suite.exit_code == 0:
        raise RuntimeError("the suite is green, there is nothing to attribute")
    ids = failing_ids(suite.output)
    if not ids:
        raise RuntimeError("pytest did not name a failing test, read the output: " + suite.output[-400:])
    test_id = ids[0]
    detail = run_in_sandbox(repo_path, pytest_command(test_id), timeout_s)
    return {
        "test": test_id,
        "traceback": detail.output,
        "summary": summary_lines(detail.output, test_id),
        "suite_output": suite.output,
        "timed_out": detail.timed_out,
        "seconds": suite.seconds + detail.seconds,
    }
