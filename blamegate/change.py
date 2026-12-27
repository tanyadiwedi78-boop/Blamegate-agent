"""The input side: one change to review, from a local git diff or a GitHub pull request."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from blamegate.brain import DEFAULT_ENV_PATH, read_env_file
from blamegate.config import (
    GITHUB_API_URL,
    GITHUB_TOKEN_VAR,
    MAX_DIFF_FILES,
    MAX_TOUCHED_FUNCTIONS,
)
from blamegate.gitio import (
    checkout,
    commit_of,
    copy_repo,
    diff_between,
    fetch_pull_head,
    fetch_ref,
    redact,
    ref_exists,
    run_git,
    working_tree_diff,
)
from blamegate.retrieve import function_entries

ROUTES = ["git-diff", "github-pr"]
PR_TARGET_PATTERN = re.compile(r"^(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)#(?P<number>\d+)$")
FILE_HEADER_PATTERN = re.compile(r"^diff --git a/(?P<old>.+?) b/(?P<new>.+)$")
HUNK_PATTERN = re.compile(r"^@@ -(?P<old_start>\d+)(?:,\d+)? \+(?P<new_start>\d+)(?:,\d+)? @@")
TEST_ID_PATTERN = re.compile(r"(?P<test>[\w./-]*test_[\w./-]*\.py::[\w\[\].-]+)")


@dataclass
class Change:
    """One change under review: where it came from, and the tree it is read and run in."""

    route: str
    label: str
    source_repo: Path
    review_tree: Path
    base_ref: str
    head_ref: str
    head_sha: str
    files: list[dict]
    functions: list[dict]
    named_tests: list[str]
    body: str
    url: str
    api_files: int


def require_repo(repo_path: Path) -> Path:
    """The repo the review starts from, or a loud error naming the path that is not there."""
    resolved = Path(repo_path).resolve()
    if not resolved.exists():
        raise ValueError("the repo path does not exist: " + str(resolved))
    if not resolved.is_dir():
        raise ValueError("the repo path is not a directory: " + str(resolved))
    return resolved


def parse_pr_target(text: str) -> dict:
    """owner/repo#number, split, or a loud error showing the shape that was expected."""
    match = PR_TARGET_PATTERN.match(text.strip())
    if match is None:
        raise ValueError("--pr wants owner/repo#number, not: " + str(text))
    return {
        "owner": match.group("owner"),
        "name": match.group("repo"),
        "number": int(match.group("number")),
    }


def token_from_env(env_path: Path = DEFAULT_ENV_PATH) -> str:
    """The GitHub token from the shell or from .env, empty when neither has one."""
    from_process = os.environ.get(GITHUB_TOKEN_VAR, "")
    if from_process:
        return from_process
    return read_env_file(env_path).get(GITHUB_TOKEN_VAR, "")


def github_get(path: str, token: str, api_url: str = GITHUB_API_URL, timeout_s: int = 30) -> dict:
    """One read-only GET against the GitHub API. This module sends no other method."""
    request = urllib.request.Request(
        api_url.rstrip("/") + path,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "blamegate",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as error:
        raise RuntimeError("the GitHub call failed: " + redact(str(error), token)) from error


def parse_diff(diff_text: str) -> list[dict]:
    """The files in a diff, with the new-side line number of every added line."""
    files = []
    current = None
    old_line = 0
    new_line = 0
    for line in diff_text.splitlines():
        header = FILE_HEADER_PATTERN.match(line)
        if header is not None:
            current = {"path": header.group("new"), "added": [], "removed": [], "hunks": 0}
            files.append(current)
            continue
        if current is None:
            continue
        if line.startswith("+++ ") or line.startswith("--- "):
            continue
        hunk = HUNK_PATTERN.match(line)
        if hunk is not None:
            old_line = int(hunk.group("old_start"))
            new_line = int(hunk.group("new_start"))
            current["hunks"] = current["hunks"] + 1
            continue
        if line.startswith("+"):
            current["added"].append({"line": new_line, "text": line[1:]})
            new_line = new_line + 1
            continue
        if line.startswith("-"):
            current["removed"].append({"line": old_line, "text": line[1:]})
            old_line = old_line + 1
            continue
        if line.startswith(" "):
            old_line = old_line + 1
            new_line = new_line + 1
    return files


def touched_functions(tree: Path, files: list[dict], limit: int) -> list[dict]:
    """The functions whose body covers a changed line, in the order the diff shows them."""
    picked = []
    seen = set()
    for entry in files:
        path = tree / entry["path"]
        if not path.exists():
            continue
        for function in function_entries(tree, path):
            inside = False
            for added in entry["added"]:
                if function["lineno"] <= added["line"] <= function["end_lineno"]:
                    inside = True
            if not inside:
                continue
            key = function["path"] + "::" + function["name"]
            if key in seen:
                continue
            seen.add(key)
            picked.append(function)
            if len(picked) >= limit:
                return picked
    return picked


def named_tests_in(body: str) -> list[str]:
    """The test ids a pull request body names, in the order it names them."""
    found = []
    for match in TEST_ID_PATTERN.finditer(body or ""):
        test = match.group("test")
        if test not in found:
            found.append(test)
    return found


def git_diff_change(tree: Path, source: Path, base_ref: str, head_ref: str, working_tree: bool) -> Change:
    """The git-diff route: two refs, or the working tree as it stands."""
    if working_tree:
        diff_text = working_tree_diff(tree)
        label = "the working tree of " + str(source)
        base = "HEAD"
        head = "the working tree"
        head_sha = commit_of(tree, "HEAD")
    else:
        if not base_ref or not head_ref:
            raise ValueError("the git-diff route needs --base and --head, or --diff for the working tree")
        for ref in [base_ref, head_ref]:
            if not ref_exists(tree, ref):
                raise ValueError("the ref does not exist in this repo: " + ref)
        checkout(tree, head_ref)
        diff_text = diff_between(tree, base_ref, head_ref, False)
        label = str(source) + ": " + base_ref + ".." + head_ref
        base = base_ref
        head = head_ref
        head_sha = commit_of(tree, "HEAD")
    files = parse_diff(diff_text)[:MAX_DIFF_FILES]
    return Change(
        route="git-diff",
        label=label,
        source_repo=source,
        review_tree=tree,
        base_ref=base,
        head_ref=head,
        head_sha=head_sha,
        files=files,
        functions=touched_functions(tree, files, MAX_TOUCHED_FUNCTIONS),
        named_tests=[],
        body="",
        url="",
        api_files=0,
    )


def pull_request_change(tree: Path, source: Path, pr_target: str, token: str, api_url: str) -> Change:
    """The GitHub route: read the pull request and its file list, then fetch its head commit."""
    target = parse_pr_target(pr_target)
    if not token:
        raise ValueError("set " + GITHUB_TOKEN_VAR + " before using the github-pr route")
    root = "/repos/" + target["owner"] + "/" + target["name"] + "/pulls/" + str(target["number"])
    pull = github_get(root, token, api_url)
    listed = github_get(root + "/files", token, api_url)
    fetch_pull_head(tree, target["owner"], target["name"], target["number"], token)
    checkout(tree, "FETCH_HEAD")
    base_ref = str(pull["base"]["ref"])
    base_sha = str(pull["base"]["sha"])
    fetch_ref(tree, base_ref)
    base_point = base_sha
    if run_git(tree, ["cat-file", "-e", base_sha + "^{commit}"])[0] != 0:
        base_point = "origin/" + base_ref
    diff_text = diff_between(tree, base_point, "HEAD", True)
    files = parse_diff(diff_text)[:MAX_DIFF_FILES]
    body = str(pull.get("body") or "")
    return Change(
        route="github-pr",
        label=target["owner"] + "/" + target["name"] + "#" + str(target["number"]),
        source_repo=source,
        review_tree=tree,
        base_ref=base_ref + " at " + base_sha[:7],
        head_ref=str(pull["head"]["ref"]),
        head_sha=commit_of(tree, "HEAD"),
        files=files,
        functions=touched_functions(tree, files, MAX_TOUCHED_FUNCTIONS),
        named_tests=named_tests_in(body),
        body=body,
        url=str(pull.get("html_url") or ""),
        api_files=len(listed),
    )


def resolve_change(
    route: str,
    repo_path: Path,
    base_ref: str,
    head_ref: str,
    working_tree: bool,
    pr_target: str,
    token: str,
    api_url: str = GITHUB_API_URL,
) -> Change:
    """One change, whichever route it came in on. The repo named here is never written to."""
    if route not in ROUTES:
        raise ValueError("unknown route: " + str(route) + ", the two routes are " + " and ".join(ROUTES))
    source = require_repo(repo_path)
    tree = copy_repo(source)
    if route == "github-pr":
        return pull_request_change(tree, source, pr_target, token, api_url)
    return git_diff_change(tree, source, base_ref, head_ref, working_tree)


def route_for(pr_target: str, working_tree: bool, base_ref: str, head_ref: str) -> str:
    """Which of the two routes the flags describe, or a loud error when they describe neither."""
    if pr_target:
        return "github-pr"
    if working_tree or (base_ref and head_ref):
        return "git-diff"
    raise ValueError("say what to review: --pr owner/repo#number, --base with --head, or --diff")
