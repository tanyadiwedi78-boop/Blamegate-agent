"""One JSON file per run, never overwritten."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


def run_record_path(runs_dir: Path, started_at: datetime, commit: str) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    stamp = started_at.strftime("%Y-%m-%dT%H-%M-%SZ")
    short = commit[:7] if commit != "unknown" else "nogit"
    path = runs_dir / (stamp + "-" + short + ".json")
    counter = 1
    while path.exists():
        path = runs_dir / (stamp + "-" + short + "-" + str(counter) + ".json")
        counter = counter + 1
    return path


def write_record(path: Path, record: dict) -> None:
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
