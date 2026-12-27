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


def collect_failures(repo_path: Path, timeout_s: int, limit: int) -> dict:
    """Run the suite once, then re-run the first failing tests for their own traceback."""
    suite = run_in_sandbox(repo_path, pytest_command(None), timeout_s)
    ids = failing_ids(suite.output)
    tests = []
    seconds = suite.seconds
    for test_id in ids[:limit]:
        detail = run_in_sandbox(repo_path, pytest_command(test_id), timeout_s)
        seconds = seconds + detail.seconds
        tests.append(
            {
                "test": test_id,
                "traceback": detail.output,
                "summary": summary_lines(detail.output, test_id),
                "timed_out": detail.timed_out,
            }
        )
    return {
        "tests": tests,
        "green": suite.exit_code == 0,
        "timed_out": suite.timed_out,
        "counts": count_results(suite.output),
        "suite_output": suite.output,
        "seconds": round(seconds, 2),
    }


def collect_first_failure(repo_path: Path, timeout_s: int) -> dict:
    """The one failing test the run command works on, with its traceback."""
    collected = collect_failures(repo_path, timeout_s, 1)
    if collected["timed_out"]:
        raise RuntimeError("the suite hit the sandbox timeout of " + str(timeout_s) + " seconds")
    if collected["green"]:
        raise RuntimeError("the suite is green, there is nothing to attribute")
    if not collected["tests"]:
        raise RuntimeError("pytest did not name a failing test, read the output: " + collected["suite_output"][-400:])
    first = collected["tests"][0]
    return {
        "test": first["test"],
        "traceback": first["traceback"],
        "summary": first["summary"],
        "suite_output": collected["suite_output"],
        "timed_out": first["timed_out"],
        "seconds": collected["seconds"],
    }
