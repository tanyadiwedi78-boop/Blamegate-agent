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
