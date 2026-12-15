"""Check an answer against the contract before anything is patched."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

EVIDENCE_PATTERN = re.compile(r"^(?P<path>.+?):(?P<line>\d+):\s*(?P<text>.*)$")
FUNCTION_PATTERN = re.compile(r"^(?P<path>.+?)::(?P<name>[A-Za-z_][A-Za-z0-9_]*)$")


def load_contract(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_evidence(value: object) -> tuple[str, int, str] | None:
    if not isinstance(value, str):
        return None
    match = EVIDENCE_PATTERN.match(value.strip())
    if match is None:
        return None
    return (match.group("path").strip(), int(match.group("line")), match.group("text").strip())


def file_lines(path: Path) -> list[str] | None:
    if not path.exists():
        return None
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (UnicodeDecodeError, OSError):
        return None


def function_defined(path: Path, name: str) -> bool:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return True
    return False


def validate_answer(answer: dict, repo_path: Path, contract: dict) -> list[str]:
    """Every problem found, not just the first, so one run fixes them all."""
    errors = []
    for key in contract["required_keys"]:
        if key not in answer:
            errors.append("missing key: " + key)
    if errors:
        return errors
    if answer["cause_category"] not in contract["cause_category"]:
        errors.append("cause_category is not one of the six kinds: " + str(answer["cause_category"]))
    if answer["change_type"] not in contract["change_type"]:
        errors.append("change_type is not one of the five repairs: " + str(answer["change_type"]))
    match = FUNCTION_PATTERN.match(str(answer["suspect_function"]).strip())
    if match is None:
        errors.append("suspect_function is not path::name: " + str(answer["suspect_function"]))
    else:
        path = repo_path / match.group("path")
        lines = file_lines(path)
        if lines is None:
            errors.append("the file does not exist: " + match.group("path"))
        elif not function_defined(path, match.group("name")):
            errors.append("the function is not in that file: " + match.group("name"))
    parsed = parse_evidence(answer["evidence_line"])
    if parsed is None:
        errors.append("evidence_line is not path:line: text")
    else:
        path_text, number, text = parsed
        lines = file_lines(repo_path / path_text)
        if lines is None:
            errors.append("the evidence file does not exist: " + path_text)
        elif number < 1 or number > len(lines):
            errors.append("the evidence line is outside the file: " + str(number))
        elif lines[number - 1].strip() != text:
            errors.append("the evidence text does not match line " + str(number))
    confidence = answer["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        errors.append("confidence is not a number: " + str(confidence))
    elif not 0.0 <= float(confidence) <= 1.0:
        errors.append("confidence is outside 0.0 to 1.0: " + str(confidence))
    return errors
