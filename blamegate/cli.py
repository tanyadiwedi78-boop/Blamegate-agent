"""Run the agent: collect, retrieve, ask, validate, search, gate, apply, record."""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from blamegate.apply import apply_patch, restore_file, try_candidate
from blamegate.brain import DEFAULT_BASE_URL, DEFAULT_MODEL, DEFAULT_TIMEOUT_S, get_diagnosis
from blamegate.collect import collect_first_failure, count_results
from blamegate.config import (
    CANDIDATE_TIMEOUT_S,
    CONTRACT_PATH,
    DEFAULT_STUB_PATH,
    MAX_CANDIDATES,
    MAX_CANDIDATE_FUNCTIONS,
    MAX_SEARCH_SECONDS,
    RUNS_DIR,
    SUITE_TIMEOUT_S,
)
from blamegate.gate import gate
from blamegate.patch import build_candidates
from blamegate.prompt import build_prompt
from blamegate.record import run_record_path, write_record
from blamegate.retrieve import retrieve
from blamegate.sandbox import git_commit, git_status_clean, pytest_command, run_in_sandbox
from blamegate.validate import load_contract, validate_answer


def new_record(repo_path: Path, timeout_s: int, started_at: datetime) -> dict:
    return {
        "started_at": started_at.isoformat(timespec="seconds"),
        "repo": str(repo_path),
        "commit": "unknown",
        "failing_test": "",
        "candidates_retrieved": 0,
        "sandbox": {
            "mode": "temp-copy",
            "isolation": "none",
            "timeout_seconds": timeout_s,
            "timed_out": None,
        },
        "diagnosis": {},
        "patch": {},
        "candidates_tried": 0,
        "tests_before": {"passed": None, "failed": None},
        "tests_after": {"passed": None, "failed": None},
        "approved": None,
        "wall_seconds": None,
        "outcome": "",
    }


def finish(record: dict, runs_dir: Path, started_clock: float) -> dict:
    record["wall_seconds"] = round(time.monotonic() - started_clock, 2)
    started_at = datetime.fromisoformat(record["started_at"])
    path = run_record_path(runs_dir, started_at, record["commit"])
    write_record(path, record)
    record["record_path"] = str(path)
    return record


def run_steps(
    record: dict,
    repo_path: Path,
    brain_mode: str,
    stub_path: Path | None,
    base_url: str,
    model: str,
    timeout_s: int,
    allow_dirty: bool,
    approve_fn,
) -> dict:
    if not allow_dirty and not git_status_clean(repo_path):
        record["outcome"] = "refused: the working tree is dirty"
        return record
    record["commit"] = git_commit(repo_path)
    collected = collect_first_failure(repo_path, timeout_s)
    record["failing_test"] = collected["test"]
    record["tests_before"] = count_results(collected["suite_output"])
    candidates = retrieve(repo_path, collected["test"], collected["traceback"], MAX_CANDIDATE_FUNCTIONS)
    record["candidates_retrieved"] = len(candidates)
    if not candidates:
        record["outcome"] = "stopped: no candidate function for " + collected["test"]
        return record
    prompt_text = build_prompt(collected["test"], collected["summary"], collected["traceback"], candidates)
    answer = get_diagnosis(prompt_text, brain_mode, stub_path, base_url, model, timeout_s)
    record["diagnosis"] = answer
    errors = validate_answer(answer, repo_path, load_contract(CONTRACT_PATH))
    if errors:
        record["validation_errors"] = errors
        record["outcome"] = "stopped: the answer did not pass validation"
        return record
    patches = build_candidates(repo_path, answer, MAX_CANDIDATES)
    if not patches:
        record["outcome"] = "stopped: no candidate edit for " + str(answer.get("change_type"))
        return record
    chosen = None
    chosen_result = None
    started_search = time.monotonic()
    for patch in patches:
        if time.monotonic() - started_search > MAX_SEARCH_SECONDS:
            record["outcome"] = "stopped: the candidate search ran past its time budget"
            return record
        record["candidates_tried"] = record["candidates_tried"] + 1
        result = try_candidate(repo_path, patch, collected["test"], timeout_s)
        if result["passed"]:
            chosen = patch
            chosen_result = result
            break
    if chosen is None or chosen_result is None:
        record["outcome"] = "stopped: no candidate edit passed the tests"
        return record
    record["patch"] = chosen
    approved = approve_fn(answer, chosen, chosen_result)
    record["approved"] = approved
    if not approved:
        record["outcome"] = "rejected by the owner, nothing was written"
        return record
    original = apply_patch(repo_path, chosen)
    after = run_in_sandbox(repo_path, pytest_command(None), SUITE_TIMEOUT_S)
    record["tests_after"] = count_results(after.output)
    record["sandbox"]["timed_out"] = after.timed_out
    if after.exit_code != 0:
        restore_file(repo_path, chosen["file"], original)
        record["outcome"] = "applied then reverted: the suite went red"
        return record
    record["outcome"] = "applied and the suite is green"
    return record


def run_agent(
    repo_path: Path,
    brain_mode: str,
    stub_path: Path | None,
    base_url: str,
    model: str,
    timeout_s: int,
    allow_dirty: bool,
    approve_fn,
    runs_dir: Path,
) -> dict:
    started_at = datetime.now(timezone.utc)
    started_clock = time.monotonic()
    record = new_record(repo_path, timeout_s, started_at)
    try:
        record = run_steps(
            record,
            repo_path,
            brain_mode,
            stub_path,
            base_url,
            model,
            timeout_s,
            allow_dirty,
            approve_fn,
        )
    except (RuntimeError, ValueError, OSError) as error:
        # A run that dies still leaves a record, so nothing goes unlogged.
        record["outcome"] = "stopped: " + str(error)
    return finish(record, runs_dir, started_clock)


def ask_on_the_console(question: str) -> str:
    return input(question)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="blamegate", description="Name the cause, propose one line, wait for a yes.")
    parser.add_argument("run_command", nargs="?", default="run", help="the only command is run")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent / "samples" / "mini_repo"))
    parser.add_argument("--brain", default="stub", choices=["stub", "http"])
    parser.add_argument("--stub", default=str(DEFAULT_STUB_PATH))
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=CANDIDATE_TIMEOUT_S)
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--yes", action="store_true", help="approve without asking, for a demo run")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_path = Path(args.repo).resolve()
    stub_path = Path(args.stub).resolve() if args.stub else None

    def approve(diagnosis: dict, patch: dict, result: dict) -> bool:
        if args.yes:
            print("approved with --yes, no prompt shown")
            return True
        return gate(diagnosis, patch, result, ask_on_the_console)

    try:
        record = run_agent(
            repo_path,
            args.brain,
            stub_path,
            args.base_url,
            args.model,
            args.timeout,
            args.allow_dirty,
            approve,
            Path(args.runs_dir),
        )
    except (RuntimeError, ValueError) as error:
        print("stopped: " + str(error))
        return 1
    summary = {
        "outcome": record["outcome"],
        "approved": record["approved"],
        "record": record.get("record_path"),
    }
    print(json.dumps(summary, indent=2))
    if record["outcome"] == "applied and the suite is green":
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
