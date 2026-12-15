"""Write the approved line, and put it back if the suite goes red."""

from __future__ import annotations

from pathlib import Path

from blamegate.sandbox import make_copy, pytest_command, remove_copy, run_command


def apply_patch(repo_path: Path, patch: dict) -> str:
    """Write one line and return the file text, so a bad run can be undone."""
    path = repo_path / patch["file"]
    original = path.read_text(encoding="utf-8")
    lines = original.splitlines()
    index = patch["line"] - 1
    if index < 0 or index >= len(lines):
        raise ValueError("line " + str(patch["line"]) + " is outside " + patch["file"])
    if lines[index] != patch["before"]:
        raise ValueError("line " + str(patch["line"]) + " changed since the patch was built")
    lines[index] = patch["after"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return original


def restore_file(repo_path: Path, file_text: str, original: str) -> None:
    (repo_path / file_text).write_text(original, encoding="utf-8")


def try_candidate(repo_path: Path, patch: dict, test_id: str, timeout_s: int) -> dict:
    """Apply in a copy, run the failing test, then the whole suite. The copy always goes."""
    work_dir = make_copy(repo_path)
    try:
        apply_patch(work_dir, patch)
        failing_run = run_command(work_dir, pytest_command(test_id), timeout_s)
        if failing_run.exit_code != 0:
            return {
                "passed": False,
                "stage": "the failing test",
                "timed_out": failing_run.timed_out,
                "seconds": failing_run.seconds,
                "output": failing_run.output,
            }
        suite_run = run_command(work_dir, pytest_command(None), timeout_s)
        return {
            "passed": suite_run.exit_code == 0,
            "stage": "the full suite",
            "timed_out": suite_run.timed_out,
            "seconds": failing_run.seconds + suite_run.seconds,
            "output": suite_run.output,
        }
    finally:
        remove_copy(work_dir)
