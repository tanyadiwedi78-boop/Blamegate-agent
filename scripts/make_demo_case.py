"""Make one real red repo for the demo: tabulate at a pinned commit with one line broken.

The bug is a blamebench case: the swap_operator mutation of `[""] * len(colwidths)`
inside `_pipe_line_with_colons`, which turns the line into a TypeError for every
pipe table with headers and no alignment. blamebench's own injector produced it;
this script plants the same line in a fresh clone so the run can be repeated.

    python scripts/make_demo_case.py /tmp/blamegate-demo

Prints the path of the red repo and the command that runs the agent on it.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_URL = "https://github.com/astanin/python-tabulate.git"
COMMIT = "268615a5c27dc40e5c22454c07b44d5c50410da0"
MODULE = Path("tabulate") / "__init__.py"
FUNCTION = "_pipe_line_with_colons"
LINE_BEFORE = '        colaligns = [""] * len(colwidths)'
LINE_AFTER = '        colaligns = [""] // len(colwidths)'
AUTHOR = "Tanya Diwedi"
EMAIL = "tanyadiwedi78-boop@users.noreply.github.com"


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError("git " + " ".join(args) + " failed: " + done.stderr.strip())
    return done.stdout


def break_one_line(path: Path) -> int:
    """Replace the one line inside the named function and return its line number."""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = None
    for number, text in enumerate(lines):
        if text.startswith("def " + FUNCTION + "("):
            start = number
            break
    if start is None:
        raise RuntimeError("function not found: " + FUNCTION)
    for number in range(start, len(lines)):
        if lines[number] == LINE_BEFORE:
            lines[number] = LINE_AFTER
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return number + 1
    raise RuntimeError("line not found inside " + FUNCTION + ": " + LINE_BEFORE.strip())


def main(argv: list[str]) -> int:
    out = Path(argv[1] if len(argv) > 1 else "/tmp/blamegate-demo").resolve()
    out.mkdir(parents=True, exist_ok=True)
    red = out / "red-tabulate"
    if red.exists():
        raise SystemExit("already there, remove it first: " + str(red))

    print("cloning tabulate into " + str(red))
    subprocess.run(["git", "clone", "-q", REPO_URL, str(red)], check=True)
    git(red, "checkout", "-q", COMMIT)

    number = break_one_line(red / MODULE)
    print("broke " + str(MODULE) + " line " + str(number) + ": " + LINE_AFTER.strip())
    git(red, "-c", "user.name=" + AUTHOR, "-c", "user.email=" + EMAIL, "commit", "-q", "-am",
        "Demo case: one planted operator bug in " + FUNCTION)

    print("checking the suite is red")
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                          cwd=str(red), capture_output=True, text=True)
    print(done.stdout.strip().splitlines()[-1])
    if done.returncode == 0:
        raise SystemExit("the suite is green, the bug was not planted")

    print("")
    print("now run the agent on it:")
    print("    py -m blamegate.cli run --repo " + str(red) + " --brain http")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
