import hashlib
import sys
import time
from pathlib import Path

from blamegate.config import CANDIDATE_TIMEOUT_S
from blamegate.sandbox import pytest_command, run_in_sandbox

REPO_ROOT = Path(__file__).resolve().parent.parent
MINI_REPO = REPO_ROOT / "samples" / "mini_repo"
PACKAGE_DIR = REPO_ROOT / "blamegate"


def tree_hashes(root: Path) -> dict:
    hashes = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        hashes[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def test_a_run_leaves_the_working_tree_untouched() -> None:
    before = tree_hashes(MINI_REPO)
    result = run_in_sandbox(MINI_REPO, pytest_command(None), CANDIDATE_TIMEOUT_S)
    after = tree_hashes(MINI_REPO)
    assert after == before
    assert result.exit_code != 0


def test_the_temp_directory_is_removed_after_a_run() -> None:
    result = run_in_sandbox(MINI_REPO, pytest_command(None), CANDIDATE_TIMEOUT_S)
    assert not Path(result.temp_dir).exists()


def test_the_temp_directory_is_removed_when_the_command_fails() -> None:
    result = run_in_sandbox(MINI_REPO, [sys.executable, "-c", "raise SystemExit(3)"], CANDIDATE_TIMEOUT_S)
    assert result.exit_code == 3
    assert not Path(result.temp_dir).exists()


def test_a_hanging_test_is_killed_at_the_timeout(tmp_path: Path) -> None:
    (tmp_path / "test_slow.py").write_text("import time\n\n\ndef test_slow() -> None:\n    time.sleep(60)\n", encoding="utf-8")
    started = time.monotonic()
    result = run_in_sandbox(tmp_path, pytest_command(None), 2)
    elapsed = time.monotonic() - started
    assert result.timed_out is True
    assert elapsed < 10
    assert not Path(result.temp_dir).exists()


def test_the_socket_blocker_stops_a_test_that_reaches_for_the_network(tmp_path: Path) -> None:
    body = "import socket\n\n\ndef test_net() -> None:\n    socket.create_connection((\"93.184.216.34\", 80))\n"
    (tmp_path / "test_net.py").write_text(body, encoding="utf-8")
    result = run_in_sandbox(tmp_path, pytest_command(None), CANDIDATE_TIMEOUT_S)
    assert result.exit_code != 0
    assert "blocked" in result.output


def test_the_socket_blocker_allows_a_server_on_the_loopback(tmp_path: Path) -> None:
    body = (
        "import socket\n"
        "import threading\n"
        "\n"
        "\n"
        "def test_local_server() -> None:\n"
        "    server = socket.socket()\n"
        "    server.bind((\"127.0.0.1\", 0))\n"
        "    server.listen(1)\n"
        "    port = server.getsockname()[1]\n"
        "\n"
        "    def serve() -> None:\n"
        "        conn, _ = server.accept()\n"
        "        conn.sendall(b\"ok\")\n"
        "        conn.close()\n"
        "\n"
        "    thread = threading.Thread(target=serve, daemon=True)\n"
        "    thread.start()\n"
        "    client = socket.create_connection((\"127.0.0.1\", port), timeout=5)\n"
        "    assert client.recv(2) == b\"ok\"\n"
        "    client.close()\n"
        "    thread.join(timeout=5)\n"
    )
    (tmp_path / "test_local.py").write_text(body, encoding="utf-8")
    result = run_in_sandbox(tmp_path, pytest_command(None), CANDIDATE_TIMEOUT_S)
    assert result.exit_code == 0
    assert "1 passed" in result.output


def test_only_sandbox_and_gitio_call_subprocess() -> None:
    allowed = ["sandbox.py", "gitio.py"]
    offenders = []
    for path in sorted(PACKAGE_DIR.glob("*.py")):
        if path.name in allowed:
            continue
        if "subprocess" in path.read_text(encoding="utf-8"):
            offenders.append(path.name)
    assert offenders == []
