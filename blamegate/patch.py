"""Turn change_type into candidate one-line edits, in a fixed order."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from blamegate.validate import parse_evidence

OPERATOR_VARIANTS = [
    ("<=", ["<"]),
    (">=", [">"]),
    ("==", ["!="]),
    ("!=", ["=="]),
    ("<", ["<=", ">"]),
    (">", [">=", "<"]),
    ("+", ["-"]),
    ("-", ["+"]),
    ("*", ["//"]),
    ("//", ["*"]),
    ("%", ["//"]),
]

NUMBER_PATTERN = re.compile(r"(?<![\w.])\d+(?![\w.])")
NAME_PATTERN = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
KEYWORDS = {
    "if",
    "elif",
    "else",
    "return",
    "not",
    "and",
    "or",
    "in",
    "is",
    "None",
    "True",
    "False",
    "def",
    "for",
    "while",
    "break",
    "continue",
}


def replace_at(text: str, start: int, end: int, replacement: str) -> str:
    return text[:start] + replacement + text[end:]


def operator_variants(line: str) -> list[str]:
    found = []
    used = []
    for token, alternatives in OPERATOR_VARIANTS:
        start = line.find(token)
        while start >= 0:
            clash = False
            for span in used:
                if start < span[1] and span[0] < start + len(token):
                    clash = True
            if not clash:
                used.append((start, start + len(token)))
                for alternative in alternatives:
                    found.append(replace_at(line, start, start + len(token), alternative))
            start = line.find(token, start + 1)
    return found


def constant_variants(line: str) -> list[str]:
    found = []
    for match in NUMBER_PATTERN.finditer(line):
        value = int(match.group(0))
        for replacement in [str(value + 1), str(value - 1), str(value * 10)]:
            found.append(replace_at(line, match.start(), match.end(), replacement))
    return found


def name_variants(line: str, scope: list[str]) -> list[str]:
    found = []
    for match in NAME_PATTERN.finditer(line):
        word = match.group(0)
        if word in KEYWORDS:
            continue
        for name in scope:
            if name == word:
                continue
            found.append(replace_at(line, match.start(), match.end(), name))
    return found


def condition_variants(line: str) -> list[str]:
    found = []
    if " and " in line:
        found.append(line.replace(" and ", " or "))
    if " or " in line:
        found.append(line.replace(" or ", " and "))
    position = line.find("if ")
    if position < 0:
        return found
    head = line[:position + 3]
    body = line[position + 3:].rstrip()
    if not body.endswith(":"):
        return found
    found.append(head + "not (" + body[:-1].strip() + "):")
    return found


def return_variants(line: str, other_expressions: list[str]) -> list[str]:
    found = []
    position = line.find("return")
    if position < 0:
        return found
    head = line[:position]
    for expression in other_expressions:
        found.append(head + "return " + expression)
    return found


def function_node(path: Path, function_name: str) -> ast.FunctionDef | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return node
    return None


def scope_names(path: Path, function_name: str) -> list[str]:
    node = function_node(path, function_name)
    if node is None:
        return []
    names = []
    for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
        names.append(arg.arg)
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            if child.id not in names:
                names.append(child.id)
    return names


def other_return_expressions(path: Path, function_name: str) -> list[str]:
    node = function_node(path, function_name)
    if node is None:
        return []
    expressions = []
    for child in ast.walk(node):
        if not isinstance(child, ast.Return):
            continue
        if child.value is None:
            continue
        try:
            text = ast.unparse(child.value)
        except (AttributeError, ValueError):
            continue
        if text not in expressions:
            expressions.append(text)
    return expressions


def build_candidates(repo_path: Path, answer: dict, max_candidates: int) -> list[dict]:
    parsed = parse_evidence(answer.get("evidence_line", ""))
    if parsed is None:
        return []
    path_text, number, text = parsed
    path = repo_path / path_text
    lines = path.read_text(encoding="utf-8").splitlines()
    line = lines[number - 1]
    change_type = answer.get("change_type")
    function_name = str(answer.get("suspect_function", "")).split("::")[-1]
    after_lines = []
    if change_type == "change_operator":
        after_lines = operator_variants(line)
    elif change_type == "change_constant":
        after_lines = constant_variants(line)
    elif change_type == "swap_names":
        after_lines = name_variants(line, scope_names(path, function_name))
    elif change_type == "invert_condition":
        after_lines = condition_variants(line)
    elif change_type == "restore_return":
        after_lines = return_variants(line, other_return_expressions(path, function_name))
    candidates = []
    seen = []
    for after in after_lines:
        if after == line or after in seen:
            continue
        seen.append(after)
        candidates.append({"file": path_text, "line": number, "before": line, "after": after})
        if len(candidates) >= max_candidates:
            break
    return candidates
