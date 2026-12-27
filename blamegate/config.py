"""Every constant the agent uses, in one place."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRACT_PATH = REPO_ROOT / "contract" / "v1.json"
RUNS_DIR = REPO_ROOT / "runs"
DEFAULT_STUB_PATH = REPO_ROOT / "samples" / "diagnosis.json"

CANDIDATE_TIMEOUT_S = 120
SUITE_TIMEOUT_S = 300
MAX_CANDIDATES = 20
MAX_SEARCH_SECONDS = 600
MAX_OUTPUT_LINES = 200
MAX_CANDIDATE_FUNCTIONS = 5

COPY_EXCLUSIONS = [
    ".git",
    ".env",
    ".env.*",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ssh",
    ".aws",
    ".netrc",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
]

SECRET_NAME_PARTS = ["KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL"]
PROXY_TRAP = "http://127.0.0.1:9"

GIT_TIMEOUT_S = 120
GITHUB_API_URL = "https://api.github.com"
GITHUB_TOKEN_VAR = "GITHUB_TOKEN"
MAX_DIFF_FILES = 60
MAX_TOUCHED_FUNCTIONS = 12
MAX_FINDINGS = 3
MAX_REVIEW_STEPS = 40
MAX_PROMPT_CHARS = 12000
MAX_CANDIDATE_SOURCE_LINES = 60
MAX_TRACEBACK_LINES = 40
REVIEWS_DIR = REPO_ROOT / "docs" / "reviews"

# The copy the review runs in keeps .git, so a ref can be checked out in it and
# the source checkout is never touched. Keys and environments still stay out.
WORKTREE_EXCLUSIONS = [
    ".env",
    ".env.*",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ssh",
    ".aws",
    ".netrc",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
]
