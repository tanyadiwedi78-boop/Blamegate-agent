"""The output side: one review, a markdown file and the same facts on the terminal."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from blamegate.apply import apply_patch, restore_file, try_candidate
from blamegate.brain import get_diagnosis
from blamegate.change import Change
from blamegate.collect import collect_failures, count_results
from blamegate.config import (
    CONTRACT_PATH,
    MAX_CANDIDATES,
    MAX_CANDIDATE_FUNCTIONS,
    MAX_REVIEW_STEPS,
    REVIEWS_DIR,
    SUITE_TIMEOUT_S,
)
from blamegate.gate import gate
from blamegate.patch import build_candidates
from blamegate.prompt import build_prompt
from blamegate.record import run_record_path, write_record
from blamegate.retrieve import retrieve
from blamegate.sandbox import pytest_command, run_in_sandbox
from blamegate.validate import load_contract, parse_evidence, validate_answer


def new_review(change: Change, settings: dict, dry_run: bool, max_findings: int) -> dict:
    """The empty review, with every fact about the change filled in before anything runs."""
    file_facts = []
    for entry in change.files:
        file_facts.append({"path": entry["path"], "added": len(entry["added"]), "removed": len(entry["removed"])})
    function_facts = []
    for entry in change.functions:
        function_facts.append({"path": entry["path"], "name": entry["name"], "lineno": entry["lineno"]})
    if settings["brain"] == "http":
        brain = settings["brain"] + " " + str(settings["model"])
    else:
        brain = "stub"
    return {
        "label": change.label,
        "route": change.route,
        "url": change.url,
        "source_repo": str(change.source_repo),
        "review_tree": str(change.review_tree),
        "base_ref": change.base_ref,
        "head_ref": change.head_ref,
        "head_sha": change.head_sha,
        "files": file_facts,
        "functions": function_facts,
        "api_files": change.api_files,
        "named_tests": list(change.named_tests),
        "brain": brain,
        "dry_run": dry_run,
        "max_findings": max_findings,
        "suite": {},
        "findings": [],
        "steps": 0,
        "stopped_early": "",
        "approved": None,
        "applied": "",
        "applied_tree": "",
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "wall_seconds": None,
        "record_path": "",
    }


def order_candidates(touched: list[dict], retrieved: list[dict]) -> list[dict]:
    """The functions the change touches first, then whatever else the traceback offered."""
    ordered = []
    seen = set()
    for entry in list(touched) + list(retrieved):
        key = entry["path"] + "::" + entry["name"]
        if key in seen:
            continue
        seen.add(key)
        ordered.append(entry)
    return ordered[:MAX_CANDIDATE_FUNCTIONS]


def blank_finding(test_id: str, summary: str) -> dict:
    """One finding before anything is known about it."""
    return {
        "test": test_id,
        "summary": summary,
        "status": "",
        "file": "",
        "line": 0,
        "function": "",
        "quote": "",
        "in_diff": False,
        "cause_category": "",
        "change_type": "",
        "confidence": None,
        "patch": {},
        "diff": "",
        "candidates_tried": 0,
        "sandbox": {},
        "suite_after": {},
        "verified": False,
        "suite_applied": {},
        "error": "",
        "validation_errors": [],
        "repeat_of": 0,
    }


def diff_text_for(patch: dict) -> str:
    """The patch as a one-hunk unified diff, so the report shows the change and not a summary of it."""
    return (
        "--- a/" + patch["file"] + "\n"
        + "+++ b/" + patch["file"] + "\n"
        + "@@ -" + str(patch["line"]) + " +" + str(patch["line"]) + " @@\n"
        + "- " + patch["before"] + "\n"
        + "+ " + patch["after"]
    )


def result_rank(result: dict) -> int:
    """How far one candidate got: the whole suite beats the failing test alone."""
    if result.get("passed"):
        return 3
    if result.get("stage") == "the full suite":
        return 2
    return 1


def verified_by_suite(result: dict) -> bool:
    """The suite decides and nothing else: a patch is a fix only when its own run came back green."""
    if result.get("stage") != "the full suite":
        return False
    counts = count_results(str(result.get("output", "")))
    return bool(result.get("passed")) and counts["failed"] == 0


def quote_from_tree(tree: Path, answer: dict) -> str:
    """The exact source line the answer points at, or an empty string when it does not match."""
    parsed = parse_evidence(answer.get("evidence_line", ""))
    if parsed is None:
        return ""
    path_text, number, text = parsed
    path = tree / path_text
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8").splitlines()
    if number < 1 or number > len(lines):
        return ""
    if lines[number - 1].strip() != text:
        return ""
    return lines[number - 1]


def review_one_test(change: Change, item: dict, settings: dict, touched: list[dict], review: dict) -> dict:
    """One failing test, one finding: ask, validate, try the edits, and say what the suite did."""
    finding = blank_finding(item["test"], item["summary"])
    try:
        retrieved = retrieve(change.review_tree, item["test"], item["traceback"], MAX_CANDIDATE_FUNCTIONS)
        candidates = order_candidates(touched, retrieved)
        if not candidates:
            finding["status"] = "refused: no candidate function for " + item["test"]
            return finding
        prompt_text = build_prompt(item["test"], item["summary"], item["traceback"], candidates)
        answer = get_diagnosis(
            prompt_text,
            settings["brain"],
            settings["stub"],
            settings["base_url"],
            settings["model"],
            settings["timeout_s"],
        )
        review["steps"] = review["steps"] + 1
        finding["cause_category"] = str(answer.get("cause_category", ""))
        finding["change_type"] = str(answer.get("change_type", ""))
        finding["confidence"] = answer.get("confidence")
        errors = validate_answer(answer, change.review_tree, load_contract(CONTRACT_PATH))
        if errors:
            finding["validation_errors"] = errors
            finding["status"] = "refused: the answer did not pass validation"
            return finding
        quote = quote_from_tree(change.review_tree, answer)
        if not quote:
            finding["status"] = "refused: no quote from the code, so there is no finding"
            return finding
        finding["quote"] = quote
        patches = build_candidates(change.review_tree, answer, MAX_CANDIDATES)
        if not patches:
            finding["status"] = "refused: no candidate edit for " + str(answer.get("change_type"))
            return finding
        earlier = is_repeat({"patch": patches[0]}, review["findings"])
        if earlier:
            finding["repeat_of"] = earlier
            finding["file"] = patches[0]["file"]
            finding["line"] = patches[0]["line"]
            finding["function"] = str(answer.get("suspect_function", ""))
            finding["patch"] = patches[0]
            finding["diff"] = diff_text_for(patches[0])
            finding["status"] = "repeat of finding " + str(earlier) + ", not patched again"
            return finding
        chosen = None
        chosen_result = None
        for patch in patches:
            if review["steps"] >= MAX_REVIEW_STEPS:
                finding["status"] = "stopped: the review hit its step cap of " + str(MAX_REVIEW_STEPS)
                return finding
            result = try_candidate(change.review_tree, patch, item["test"], settings["timeout_s"])
            review["steps"] = review["steps"] + 1
            finding["candidates_tried"] = finding["candidates_tried"] + 1
            if chosen_result is None or result_rank(result) > result_rank(chosen_result):
                chosen = patch
                chosen_result = result
            if result["passed"]:
                break
        if chosen is None or chosen_result is None:
            finding["status"] = "found, no patch: no candidate edit was built"
            return finding
        finding["file"] = chosen["file"]
        finding["line"] = chosen["line"]
        finding["function"] = str(answer.get("suspect_function", ""))
        touched_names = []
        for entry in touched:
            touched_names.append(entry["name"])
        function_name = finding["function"].split("::")[-1]
        finding["in_diff"] = function_name in touched_names
        finding["patch"] = chosen
        finding["diff"] = diff_text_for(chosen)
        finding["sandbox"] = {
            "passed": chosen_result["passed"],
            "stage": chosen_result["stage"],
            "fixed_test": chosen_result["stage"] == "the full suite",
            "seconds": chosen_result["seconds"],
            "timed_out": chosen_result["timed_out"],
        }
        if chosen_result["stage"] == "the full suite":
            finding["suite_after"] = count_results(str(chosen_result.get("output", "")))
        finding["verified"] = verified_by_suite(chosen_result)
        finding["status"] = "found" if finding["verified"] else "found, the suite stayed red"
        return finding
    except (RuntimeError, ValueError, OSError) as error:
        # One broken step is an observation on the finding, never the end of the review.
        finding["error"] = str(error)
        finding["status"] = "stopped: " + str(error)
        return finding


def is_repeat(finding: dict, earlier: list[dict]) -> int:
    """The number of the earlier finding this one repeats, or zero when it is new."""
    if not finding["patch"]:
        return 0
    for number, other in enumerate(earlier):
        if not other["patch"]:
            continue
        if other["patch"] == finding["patch"]:
            return number + 1
    return 0


def apply_one_finding(change: Change, review: dict, approve_fn: Callable[[dict, dict, dict], bool]) -> None:
    """Ask about the first verified finding, write it into the review copy, and run the suite there."""
    for finding in review["findings"]:
        if not finding["verified"]:
            continue
        approved = approve_fn(
            {
                "cause_category": finding["cause_category"],
                "suspect_function": finding["function"],
                "evidence_line": finding["file"] + ":" + str(finding["line"]) + ": " + finding["quote"].strip(),
                "change_type": finding["change_type"],
                "confidence": finding["confidence"],
            },
            finding["patch"],
            finding["sandbox"],
        )
        review["approved"] = approved
        if not approved:
            review["applied"] = "rejected by the owner, nothing was written"
            return
        original = apply_patch(change.review_tree, finding["patch"])
        after = run_in_sandbox(change.review_tree, pytest_command(None), SUITE_TIMEOUT_S)
        finding["suite_applied"] = count_results(after.output)
        if after.exit_code != 0:
            restore_file(change.review_tree, finding["patch"]["file"], original)
            review["applied"] = "applied then reverted: the suite went red"
            return
        review["applied"] = "applied in the review copy and the suite is green"
        review["applied_tree"] = str(change.review_tree)
        return
    review["applied"] = "nothing to apply: no finding was verified by the suite"


def review_agent(
    change: Change,
    settings: dict,
    approve_fn: Callable[[dict, dict, dict], bool],
    runs_dir: Path,
    dry_run: bool,
    max_findings: int,
) -> dict:
    """Review one change: run the suite, attribute what fails, then write and record the review."""
    started_clock = time.monotonic()
    review = new_review(change, settings, dry_run, max_findings)
    collected = collect_failures(change.review_tree, settings["timeout_s"], max_findings)
    review["suite"] = {
        "green": collected["green"],
        "passed": collected["counts"]["passed"],
        "failed": collected["counts"]["failed"],
        "timed_out": collected["timed_out"],
        "seconds": collected["seconds"],
        "failing_tests": [item["test"] for item in collected["tests"]],
    }
    if len(review["suite"]["failing_tests"]) < review["suite"]["failed"]:
        review["stopped_early"] = (
            "the suite has " + str(review["suite"]["failed"]) + " failing tests and this review looked at "
            + str(len(review["suite"]["failing_tests"])) + ", the cap is " + str(max_findings)
        )
    for item in collected["tests"]:
        if review["steps"] >= MAX_REVIEW_STEPS:
            review["stopped_early"] = "the review hit its step cap of " + str(MAX_REVIEW_STEPS)
            break
        finding = review_one_test(change, item, settings, change.functions, review)
        review["findings"].append(finding)
    if dry_run:
        review["applied"] = "dry run: nothing was applied"
    else:
        apply_one_finding(change, review, approve_fn)
    review["wall_seconds"] = round(time.monotonic() - started_clock, 2)
    started_at = datetime.fromisoformat(review["started_at"])
    path = run_record_path(runs_dir, started_at, change.head_sha)
    review["record_path"] = str(path)
    write_record(path, review)
    return review


def finding_verdict(finding: dict) -> str:
    """One line saying what the suite did with this patch, in plain words."""
    if finding["repeat_of"]:
        return "the same patch as finding " + str(finding["repeat_of"]) + ", so it was not tried again"
    if finding["error"]:
        return "stopped: " + finding["error"]
    if not finding["patch"]:
        return finding["status"]
    if finding["verified"]:
        counts = finding["suite_after"]
        return "the patch fixes the failing test and the suite is green: " + str(counts["passed"]) + " passed, " + str(counts["failed"]) + " failed"
    if finding["sandbox"]:
        counts = finding["suite_after"]
        if finding["sandbox"].get("fixed_test"):
            return "the failing test passes with this patch, but the suite is still red: " + str(counts["passed"]) + " passed, " + str(counts["failed"]) + " failed. This is not presented as a fix."
        return "the suite stayed red after this patch: the failing test itself still fails. This is not a fix."
    return finding["status"]


def render_markdown(review: dict) -> str:
    """The review as a markdown file a reader can keep."""
    lines = []
    lines.append("# Review: " + review["label"])
    lines.append("")
    lines.append("| | |")
    lines.append("| --- | --- |")
    lines.append("| route | " + review["route"] + " |")
    lines.append("| url | " + (review["url"] or "not a pull request") + " |")
    lines.append("| base | " + review["base_ref"] + " |")
    lines.append("| head | " + review["head_ref"] + " at " + review["head_sha"][:7] + " |")
    lines.append("| files in the diff | " + str(len(review["files"])) + " |")
    lines.append("| functions touched | " + str(len(review["functions"])) + " |")
    lines.append("| suite on the head | " + str(review["suite"].get("passed", 0)) + " passed, " + str(review["suite"].get("failed", 0)) + " failed |")
    lines.append("| brain | " + review["brain"] + " |")
    lines.append("| mode | " + ("dry run, nothing applied" if review["dry_run"] else "applying, behind the gate") + " |")
    lines.append("")
    lines.append("## What the change touches")
    lines.append("")
    if review["files"]:
        for entry in review["files"]:
            lines.append("- `" + entry["path"] + "`: " + str(entry["added"]) + " added, " + str(entry["removed"]) + " removed")
    else:
        lines.append("- nothing: the diff is empty")
    lines.append("")
    if review["functions"]:
        lines.append("Functions touched: " + ", ".join("`" + item["path"] + "::" + item["name"] + "`" for item in review["functions"]))
    else:
        lines.append("Functions touched: none of the changed lines fall inside a function.")
    lines.append("")
    if review["named_tests"]:
        lines.append("Tests the pull request body names: " + ", ".join("`" + test + "`" for test in review["named_tests"]))
        lines.append("")
    lines.append("## Findings")
    lines.append("")
    if not review["findings"]:
        if review["suite"].get("green"):
            lines.append("No finding. The suite is green on this head, so no test names a broken line and this review has nothing to attribute.")
        else:
            lines.append("No finding. The suite is red but pytest named no failing test this review could work from.")
        lines.append("")
    for number, finding in enumerate(review["findings"]):
        lines.append("### " + str(number + 1) + ". " + (finding["function"] or finding["test"]))
        lines.append("")
        lines.append("- failing test: `" + finding["test"] + "`")
        if finding["file"]:
            lines.append("- file and line: `" + finding["file"] + "` line " + str(finding["line"]))
        if finding["quote"]:
            lines.append("- the line, quoted from the source: `" + finding["quote"].strip() + "`")
        if finding["cause_category"]:
            lines.append("- cause category: " + str(finding["cause_category"]))
        if finding["change_type"]:
            lines.append("- change type: " + str(finding["change_type"]))
        if finding["confidence"] is not None:
            lines.append("- confidence: " + str(finding["confidence"]))
        if finding["function"]:
            lines.append("- in the change under review: " + ("yes" if finding["in_diff"] else "no, this line is outside the diff"))
        lines.append("- verdict: " + finding_verdict(finding))
        lines.append("")
        if finding["validation_errors"]:
            for error in finding["validation_errors"]:
                lines.append("  - " + error)
            lines.append("")
        if finding["diff"]:
            lines.append("```diff")
            lines.append(finding["diff"])
            lines.append("```")
            lines.append("")
    lines.append("## What this review did not do")
    lines.append("")
    lines.append("- It read one change and at most " + str(review["max_findings"]) + " failing tests, one line at a time.")
    lines.append("- It ran the suite in a throwaway copy of the change; the repo it was pointed at was never written to.")
    lines.append("- It applied at most one patch, and only after the gate was answered.")
    if review["stopped_early"]:
        lines.append("- " + review["stopped_early"] + ".")
    lines.append("")
    lines.append("Run record: `" + review["record_path"] + "`")
    lines.append("")
    return "\n".join(lines)


def print_review(review: dict) -> None:
    """The same facts on the terminal, short enough to read in one screen."""
    print("")
    print("review: " + review["label"])
    print("  route              " + review["route"])
    print("  base               " + review["base_ref"])
    print("  head               " + review["head_ref"] + " at " + review["head_sha"][:7])
    print("  files in the diff  " + str(len(review["files"])))
    print("  functions touched  " + str(len(review["functions"])))
    print("  suite on the head  " + str(review["suite"].get("passed", 0)) + " passed, " + str(review["suite"].get("failed", 0)) + " failed")
    print("  brain              " + review["brain"])
    print("")
    print("findings: " + str(len(review["findings"])))
    for number, finding in enumerate(review["findings"]):
        print("")
        print("  " + str(number + 1) + ". " + (finding["function"] or finding["test"]))
        if finding["file"]:
            print("     " + finding["file"] + " line " + str(finding["line"]))
        if finding["quote"]:
            print("     quote: " + finding["quote"].strip())
        if finding["cause_category"]:
            print("     cause: " + str(finding["cause_category"]) + ", confidence " + str(finding["confidence"]))
        print("     " + finding_verdict(finding))
        if finding["diff"]:
            for line in finding["diff"].splitlines()[3:]:
                print("     " + line)
    if not review["findings"]:
        print("  the suite is " + ("green on this head, so nothing to attribute" if review["suite"].get("green") else "red but pytest named no failing test"))
    print("")
    print("applied: " + review["applied"])
    print("record: " + review["record_path"])


def write_review(review: dict, out_path: Path) -> Path:
    """Write the markdown review and return where it went."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(review), encoding="utf-8")
    return path


def default_review_path(review: dict, reviews_dir: Path = REVIEWS_DIR) -> Path:
    """A file name built from the change, so two reviews never overwrite each other."""
    stamp = review["started_at"].replace(":", "-")
    label = review["label"].replace("/", "-").replace("#", "-").replace(" ", "-")
    return reviews_dir / (stamp + "-" + label + ".md")
