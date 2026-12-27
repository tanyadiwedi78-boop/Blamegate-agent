"""Every shell call to git lives here, so the rest of the package stays pure Python."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from blamegate.config import GIT_TIMEOUT_S, WORKTREE_EXCLUSIONS


def run_git(repo_path: Path, args: list[str]) -> tuple[int, str]:
    """Exit code and combined output of one git command, never an exception."""
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return (1, str(error))
    return (done.returncode, (done.stdout + done.stderr).strip())


def git_output(repo_path: Path, args: list[str]) -> str:
    """One git command's output, or a loud error that names the command."""
    code, output = run_git(repo_path, args)
    if code != 0:
        raise RuntimeError("git " + " ".join(args) + " failed: " + output)
    return output


def ref_exists(repo_path: Path, ref: str) -> bool:
    code, output = run_git(repo_path, ["rev-parse", "--verify", "--quiet", ref + "^{commit}"])
    return code == 0 and output != ""


def commit_of(repo_path: Path, ref: str) -> str:
    """The full commit id a ref points at, or "unknown" when it does not point anywhere."""
    code, output = run_git(repo_path, ["rev-parse", ref])
    if code != 0:
        return "unknown"
    return output.strip()


def redact(text: str, secret: str) -> str:
    """The same text with a token taken out, so an error can be printed."""
    if not secret:
        return text
    return text.replace(secret, "***")


def copy_repo(repo_path: Path) -> Path:
    """A throwaway copy of the repo with .git kept, so nothing is ever written back to it."""
    work_dir = Path(tempfile.mkdtemp(prefix="blamegate-review-"))
    shutil.copytree(repo_path, work_dir, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*WORKTREE_EXCLUSIONS))
    return work_dir


def checkout(repo_path: Path, ref: str) -> None:
    """Move the copy to one ref, throwing away whatever the copy had uncommitted."""
    git_output(repo_path, ["checkout", "--quiet", "--force", ref])


def diff_between(repo_path: Path, base: str, head: str, three_dot: bool) -> str:
    """The diff between two refs, three-dot for a pull request and two-dot for two named refs."""
    separator = "..." if three_dot else ".."
    return git_output(repo_path, ["diff", base + separator + head])


def working_tree_diff(repo_path: Path) -> str:
    """Everything uncommitted in the tree, staged and unstaged, against HEAD."""
    return git_output(repo_path, ["diff", "HEAD"])


def fetch_pull_head(repo_path: Path, owner: str, name: str, number: int, token: str) -> str:
    """Fetch one pull request's head commit: anonymously first, with the token only if that fails."""
    plain = "https://github.com/" + owner + "/" + name + ".git"
    pull_ref = "pull/" + str(number) + "/head"
    code, output = run_git(repo_path, ["fetch", "--quiet", plain, pull_ref])
    if code == 0:
        return "anonymous"
    if not token:
        raise RuntimeError("fetching the pull request failed and no token is set: " + redact(output, token))
    with_token = "https://x-access-token:" + token + "@github.com/" + owner + "/" + name + ".git"
    code, output = run_git(repo_path, ["fetch", "--quiet", with_token, pull_ref])
    if code != 0:
        raise RuntimeError("fetching the pull request failed with the token too: " + redact(output, token))
    return "token"


def fetch_ref(repo_path: Path, ref: str) -> bool:
    """Fetch one branch from origin, best effort, and say whether it worked."""
    code, output = run_git(repo_path, ["fetch", "--quiet", "origin", ref])
    return code == 0 and output == ""
