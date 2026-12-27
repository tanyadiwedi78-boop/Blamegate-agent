import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from blamegate.change import (
    github_get,
    named_tests_in,
    parse_diff,
    parse_pr_target,
    pull_request_change,
    resolve_change,
    route_for,
    token_from_env,
)

CALC = '''"""Two functions, so a diff can touch one of them."""


def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


def mul(a: int, b: int) -> int:
    """Multiply two numbers."""
    return a * b
'''

TEST = '''from calc import add, mul


def test_add() -> None:
    assert add(2, 3) == 5


def test_mul() -> None:
    assert mul(2, 3) == 6
'''


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError("git " + " ".join(args) + " failed: " + done.stderr)
    return done.stdout


def make_repo(tmp_path: Path) -> Path:
    """A tiny repo with one green commit and one commit that breaks mul."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(CALC, encoding="utf-8")
    (repo / "test_calc.py").write_text(TEST, encoding="utf-8")
    git(repo, "init", "-q", ".")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "green")
    broken = CALC.replace("    return a * b", "    return a // b")
    (repo / "calc.py").write_text(broken, encoding="utf-8")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qam", "break mul")
    return repo


def test_an_unknown_route_is_rejected(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    with pytest.raises(ValueError) as caught:
        resolve_change("svn", repo, "HEAD~1", "HEAD", False, "", "")
    assert "git-diff" in str(caught.value)
    assert "github-pr" in str(caught.value)


def test_a_repo_path_that_is_not_there_fails_loudly(tmp_path: Path) -> None:
    missing = tmp_path / "not-a-repo"
    with pytest.raises(ValueError) as caught:
        resolve_change("git-diff", missing, "HEAD~1", "HEAD", False, "", "")
    assert str(missing) in str(caught.value)


def test_the_flags_say_which_route_to_take() -> None:
    assert route_for("owner/repo#1", False, "", "") == "github-pr"
    assert route_for("", True, "", "") == "git-diff"
    assert route_for("", False, "main", "feature") == "git-diff"
    with pytest.raises(ValueError):
        route_for("", False, "", "")


def test_the_diff_route_names_the_files_and_the_functions_touched(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    change = resolve_change("git-diff", repo, "HEAD~1", "HEAD", False, "", "")
    assert [entry["path"] for entry in change.files] == ["calc.py"]
    assert change.files[0]["added"] == [{"line": 11, "text": "    return a // b"}]
    assert [entry["name"] for entry in change.functions] == ["mul"]
    assert change.head_sha != "unknown"


def test_the_working_tree_route_reads_uncommitted_changes(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    text = (repo / "calc.py").read_text(encoding="utf-8").replace("    return a // b", "    return a + b")
    (repo / "calc.py").write_text(text, encoding="utf-8")
    change = resolve_change("git-diff", repo, "", "", True, "", "")
    assert [entry["path"] for entry in change.files] == ["calc.py"]
    assert change.files[0]["removed"] == [{"line": 11, "text": "    return a // b"}]


def test_the_diff_route_never_writes_to_the_repo_it_was_given(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    before = (repo / "calc.py").read_text(encoding="utf-8")
    status = git(repo, "status", "--porcelain")
    change = resolve_change("git-diff", repo, "HEAD~1", "HEAD", False, "", "")
    assert (repo / "calc.py").read_text(encoding="utf-8") == before
    assert git(repo, "status", "--porcelain") == status
    assert change.review_tree != repo


def test_a_bad_pull_request_target_is_refused() -> None:
    with pytest.raises(ValueError) as caught:
        parse_pr_target("tanyadiwedi78-boop/Blame-bench")
    assert "owner/repo#number" in str(caught.value)
    assert parse_pr_target("tanyadiwedi78-boop/Blame-bench#5") == {
        "owner": "tanyadiwedi78-boop",
        "name": "Blame-bench",
        "number": 5,
    }


def test_the_pull_request_route_needs_a_token(tmp_path: Path) -> None:
    with pytest.raises(ValueError) as caught:
        pull_request_change(tmp_path, tmp_path, "owner/repo#1", "", "http://127.0.0.1:9")
    assert "GITHUB_TOKEN" in str(caught.value)


def test_the_pr_body_names_the_tests_it_mentions() -> None:
    body = "It broke tests/test_local_stream.py::test_a_reply_with_no_text_is_an_error and nothing else."
    assert named_tests_in(body) == ["tests/test_local_stream.py::test_a_reply_with_no_text_is_an_error"]
    assert named_tests_in("no tests here") == []


class Recorder(BaseHTTPRequestHandler):
    """Records every request, so a test can say which methods were sent."""

    seen = []

    def log_message(self, *args) -> None:
        return None

    def do_GET(self) -> None:
        Recorder.seen.append(("GET", self.path, self.headers.get("Authorization", "")))
        body = json.dumps({"number": 5, "base": {"ref": "main", "sha": "abc"}, "head": {"ref": "feature"}}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        Recorder.seen.append(("POST", self.path, ""))
        self.send_response(500)
        self.end_headers()


def test_the_github_route_only_ever_sends_get(tmp_path: Path) -> None:
    Recorder.seen = []
    server = HTTPServer(("127.0.0.1", 0), Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = "http://127.0.0.1:" + str(server.server_port)
        github_get("/repos/owner/repo/pulls/5", "secret-token", url)
        github_get("/repos/owner/repo/pulls/5/files", "secret-token", url)
    finally:
        server.shutdown()
    assert [entry[0] for entry in Recorder.seen] == ["GET", "GET"]
    assert [entry[1] for entry in Recorder.seen] == ["/repos/owner/repo/pulls/5", "/repos/owner/repo/pulls/5/files"]
    assert Recorder.seen[0][2] == "Bearer secret-token"


def test_the_token_is_read_from_the_shell_before_the_file(tmp_path: Path, monkeypatch) -> None:
    env = tmp_path / ".env"
    env.write_text("GITHUB_TOKEN=from-the-file\n", encoding="utf-8")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert token_from_env(env) == "from-the-file"
    monkeypatch.setenv("GITHUB_TOKEN", "from-the-shell")
    assert token_from_env(env) == "from-the-shell"


def test_a_diff_line_number_is_the_new_side() -> None:
    diff = (
        "diff --git a/calc.py b/calc.py\n"
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -8,3 +8,4 @@\n"
        " def mul(a, b):\n"
        "-    return a * b\n"
        "+    value = a * b\n"
        "+    return value\n"
        " \n"
    )
    files = parse_diff(diff)
    assert [item["line"] for item in files[0]["added"]] == [9, 10]
    assert [item["line"] for item in files[0]["removed"]] == [9]
