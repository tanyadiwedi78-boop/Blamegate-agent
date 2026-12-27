"""A working-tree guard: run one command in a throwaway copy of the repo.

This is not isolation. It keeps the run out of the working tree and out of the
keys in the environment, and it always deletes the copy. Outbound connections
are blocked; the filesystem and the process itself are not restricted.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from blamegate.config import (
    COPY_EXCLUSIONS,
    MAX_OUTPUT_LINES,
    PROXY_TRAP,
    SECRET_NAME_PARTS,
)

BLOCKER_MARKER = "# blamegate sandbox blocker"
LOOPBACK_HOSTS = "localhost,127.0.0.1,::1"

BLOCKER_SOURCE = '''
# blamegate sandbox blocker
import ipaddress
import socket

_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_create_connection = socket.create_connection


def _blamegate_is_local(address) -> bool:
    host = ""
    if isinstance(address, tuple) and address:
        host = str(address[0])
    if host in ("", "localhost", "::1"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _blamegate_blocked(address) -> RuntimeError:
    return RuntimeError("blamegate: a connection to " + str(address) + " is blocked in the sandbox copy")


def _blamegate_connect(self, address):
    if _blamegate_is_local(address):
        return _real_connect(self, address)
    raise _blamegate_blocked(address)


def _blamegate_connect_ex(self, address):
    if _blamegate_is_local(address):
        return _real_connect_ex(self, address)
    raise _blamegate_blocked(address)


def _blamegate_create_connection(address, *args, **kwargs):
    if _blamegate_is_local(address):
        return _real_create_connection(address, *args, **kwargs)
    raise _blamegate_blocked(address)


socket.socket.connect = _blamegate_connect
socket.socket.connect_ex = _blamegate_connect_ex
socket.create_connection = _blamegate_create_connection
'''

PYTEST_ARGS = ["-q", "--tb=short", "-rf", "-p", "no:cacheprovider"]


@dataclass
class SandboxResult:
    exit_code: int
    output: str
    timed_out: bool
    temp_dir: str
    seconds: float


def decode(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def tail(output: str) -> str:
    lines = output.splitlines()
    if len(lines) <= MAX_OUTPUT_LINES:
        return output
    return "\n".join(lines[-MAX_OUTPUT_LINES:])


def looks_secret(name: str) -> bool:
    upper = name.upper()
    for part in SECRET_NAME_PARTS:
        if part in upper:
            return True
    return False


def clean_environment() -> dict:
    """No inherited credentials, and a proxy pointed at a closed port."""
    env = {}
    for name, value in os.environ.items():
        if looks_secret(name):
            continue
        env[name] = value
    env["HTTP_PROXY"] = PROXY_TRAP
    env["HTTPS_PROXY"] = PROXY_TRAP
    env["http_proxy"] = PROXY_TRAP
    env["https_proxy"] = PROXY_TRAP
    # A repo's own test server lives on the loopback, so that one host is exempt
    # from the trap; everything off the machine still goes to the closed port.
    env["NO_PROXY"] = LOOPBACK_HOSTS
    env["no_proxy"] = LOOPBACK_HOSTS
    return env


def write_blocker(work_dir: Path) -> None:
    """Add the socket blocker to the copy, keeping a conftest the repo already has."""
    conftest = work_dir / "conftest.py"
    if conftest.exists():
        existing = conftest.read_text(encoding="utf-8")
        if BLOCKER_MARKER not in existing:
            conftest.write_text(existing + "\n" + BLOCKER_SOURCE, encoding="utf-8")
        return
    conftest.write_text(BLOCKER_SOURCE, encoding="utf-8")


def make_copy(repo_path: Path) -> Path:
    work_dir = Path(tempfile.mkdtemp(prefix="blamegate-"))
    shutil.copytree(repo_path, work_dir, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*COPY_EXCLUSIONS))
    write_blocker(work_dir)
    return work_dir


def remove_copy(work_dir: Path) -> None:
    shutil.rmtree(work_dir, ignore_errors=True)


def pytest_command(target: str | None) -> list[str]:
    command = [sys.executable, "-m", "pytest", *PYTEST_ARGS]
    if target is not None:
        command.append(target)
    return command


def run_command(work_dir: Path, command: list[str], timeout_s: int) -> SandboxResult:
    started = time.monotonic()
    try:
        done = subprocess.run(
            command,
            cwd=str(work_dir),
            env=clean_environment(),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as error:
        elapsed = time.monotonic() - started
        return SandboxResult(
            exit_code=-1,
            output=tail(decode(error.stdout)),
            timed_out=True,
            temp_dir=str(work_dir),
            seconds=round(elapsed, 2),
        )
    elapsed = time.monotonic() - started
    return SandboxResult(
        exit_code=done.returncode,
        output=tail(done.stdout + done.stderr),
        timed_out=False,
        temp_dir=str(work_dir),
        seconds=round(elapsed, 2),
    )


def run_in_sandbox(repo_path: Path, command: list[str], timeout_s: int) -> SandboxResult:
    """Copy, run, delete. The copy is gone whatever happens."""
    work_dir = make_copy(repo_path)
    try:
        return run_command(work_dir, command, timeout_s)
    finally:
        remove_copy(work_dir)


def git_commit(repo_path: Path) -> str:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if done.returncode != 0:
        return "unknown"
    return done.stdout.strip()


def git_status_clean(repo_path: Path) -> bool:
    try:
        done = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if done.returncode != 0:
        return False
    return done.stdout.strip() == ""
