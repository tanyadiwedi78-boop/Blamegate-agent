"""Pick the functions worth showing the brain: traceback frames first, then the test."""

from __future__ import annotations

import ast
import re
from pathlib import Path

FRAME_PATTERN = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<name>\S+)')
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", "build", "dist"}


def traceback_frames(traceback_text: str) -> list[dict]:
    frames = []
    for match in FRAME_PATTERN.finditer(traceback_text):
        frames.append({"path": match.group("path"), "line": int(match.group("line")), "name": match.group("name")})
    return frames


def repo_files(repo_path: Path) -> list[Path]:
    files = []
    for path in sorted(repo_path.rglob("*.py")):
        parts = path.relative_to(repo_path).parts
        skip = False
        for part in parts:
            if part in SKIP_DIRS:
                skip = True
        if skip:
            continue
        files.append(path)
    return files


def function_entries(repo_path: Path, path: Path) -> list[dict]:
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (SyntaxError, UnicodeDecodeError):
        return []
    relative = str(path.relative_to(repo_path)).replace("\\", "/")
    entries = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        lines = source.splitlines()
        entries.append(
            {
                "path": relative,
                "name": node.name,
                "lineno": node.lineno,
                "end_lineno": node.end_lineno,
                "source": "\n".join(lines[node.lineno - 1:node.end_lineno]),
            }
        )
    return entries


def relative_or_none(repo_path: Path, raw_path: str) -> str | None:
    try:
        resolved = Path(raw_path).resolve()
        return str(resolved.relative_to(repo_path.resolve())).replace("\\", "/")
    except (OSError, ValueError):
        return None


def candidates_from_frames(repo_path: Path, frames: list[dict], limit: int) -> list[dict]:
    """Innermost frame first, because that is usually where the bad line lives."""
    picked = []
    seen = set()
    for frame in reversed(frames):
        relative = relative_or_none(repo_path, frame["path"])
        if relative is None:
            continue
        path = repo_path / relative
        for entry in function_entries(repo_path, path):
            inside = entry["lineno"] <= frame["line"] <= entry["end_lineno"]
            if not inside:
                continue
            key = entry["path"] + "::" + entry["name"]
            if key in seen:
                continue
            seen.add(key)
            picked.append(entry)
            if len(picked) >= limit:
                return picked
    return picked


def names_in_test(repo_path: Path, test_id: str) -> list[str]:
    file_part = test_id.split("::")[0]
    path = repo_path / file_part
    if not path.exists():
        return []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return []
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id not in names:
                names.append(node.id)
    return names


def candidates_from_test(repo_path: Path, test_id: str, limit: int) -> list[dict]:
    wanted = names_in_test(repo_path, test_id)
    picked = []
    for path in repo_files(repo_path):
        if path.name.startswith("test_"):
            continue
        for entry in function_entries(repo_path, path):
            if entry["name"] in wanted:
                picked.append(entry)
                if len(picked) >= limit:
                    return picked
    return picked


def retrieve(repo_path: Path, test_id: str, traceback_text: str, limit: int) -> list[dict]:
    frames = traceback_frames(traceback_text)
    picked = candidates_from_frames(repo_path, frames, limit)
    if picked:
        return picked
    return candidates_from_test(repo_path, test_id, limit)
