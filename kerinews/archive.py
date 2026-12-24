"""Run archive: one JSON snapshot per update run, plus state used to compute the next window."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from . import util
from .config import ROOT

ARCHIVE = ROOT / "archive"
STATE_FILE = ARCHIVE / "state.json"
RUNS_DIR = ARCHIVE / "runs"
SEEN_RETENTION_DAYS = 400


def load_state(path: Path | None = None) -> dict[str, Any]:
    path = path or STATE_FILE
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"last_run_at": None, "last_run_id": None, "runs": 0, "seen": {}, "watermarks": {}}


def save_state(state: dict[str, Any], path: Path | None = None) -> None:
    path = path or STATE_FILE
    cutoff = util.iso(util.now_utc() - timedelta(days=SEEN_RETENTION_DAYS))
    state["seen"] = {k: v for k, v in sorted(state.get("seen", {}).items()) if v >= cutoff}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def strip_private(obj: Any) -> Any:
    """Drop keys starting with '_' (raw page bodies, message texts) before anything is written to disk."""
    if isinstance(obj, dict):
        return {k: strip_private(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, list):
        return [strip_private(v) for v in obj]
    return obj


def run_path(run_id: str, runs_dir: Path | None = None) -> Path:
    return (runs_dir or RUNS_DIR) / run_id[:4] / f"{run_id}.json"


def save_run(run: dict[str, Any], runs_dir: Path | None = None) -> Path:
    path = run_path(run["run_id"], runs_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(strip_private(run), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def list_runs(runs_dir: Path = RUNS_DIR) -> list[Path]:
    return sorted(runs_dir.glob("*/*.json"), key=lambda p: p.stem)


def load_run(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
