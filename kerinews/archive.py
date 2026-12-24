"""Run archive: one JSON snapshot per update run, plus state used to compute the next window."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

from . import util
from .config import ROOT

ARCHIVE = ROOT / "archive"
STATE_FILE = ARCHIVE / "state.json"
RUNS_DIR = ARCHIVE / "runs"
SEEN_RETENTION_DAYS = 400
UNDO_KEEP = 12
RUN_ID = re.compile(r"\d{4}-\d{2}-\d{2}T\d{4}Z")


def new_state() -> dict[str, Any]:
    return {"last_run_at": None, "last_run_id": None, "runs": 0, "seen": {}, "watermarks": {}}


def load_state(path: Path | None = None) -> dict[str, Any]:
    path = path or STATE_FILE
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return new_state()


def save_state(state: dict[str, Any], path: Path | None = None) -> None:
    path = path or STATE_FILE
    cutoff = util.iso(util.now_utc() - timedelta(days=SEEN_RETENTION_DAYS))
    state["seen"] = {k: v for k, v in sorted(state.get("seen", {}).items()) if v >= cutoff}
    state["undo"] = dict(sorted(state.get("undo", {}).items())[-UNDO_KEEP:])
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


def undo_point(state: dict[str, Any]) -> dict[str, Any]:
    """The parts of the state that a run changes (besides `seen`), taken before the run so remove_run() can undo it."""
    return {"last_run_at": state.get("last_run_at"), "last_run_id": state.get("last_run_id"),
            "runs": state.get("runs", 0), "watermarks": dict(state.get("watermarks", {}))}


def _delete(path: Path) -> None:
    path.unlink()
    if not any(path.parent.iterdir()):
        path.parent.rmdir()


def remove_run(run_id: str, runs_dir: Path | None = None, state_path: Path | None = None) -> str:
    """Delete an archived run. Removing the most recent run also undoes it in the state, so the next update collects
    its period again; removing an older run only deletes its snapshot. "all" empties the archive and resets the state."""
    runs_dir = runs_dir or RUNS_DIR
    if run_id == "all":
        paths = list_runs(runs_dir)
        for path in paths:
            _delete(path)
        save_state(new_state(), state_path)
        return f"Removed all {len(paths)} runs and reset the state. The next update starts fresh."
    path = run_path(run_id, runs_dir)
    if not RUN_ID.fullmatch(run_id) or not path.exists():
        recent = ", ".join(p.stem for p in list_runs(runs_dir)[-5:]) or "none"
        raise ValueError(f"No archived run {run_id!r}. Most recent runs: {recent}")
    _delete(path)
    state = load_state(state_path)
    before = state.get("undo", {}).pop(run_id, None)
    if state.get("last_run_id") != run_id:
        note = "It was not the most recent run, so its period is not collected again."
    elif before is None:
        note = "There is no saved state from before it, so the next update still starts where it ended."
    else:
        stamp = state.get("last_run_at")
        state["seen"] = {k: v for k, v in state.get("seen", {}).items() if v != stamp}
        state.update(before)
        note = (f"The next update collects again from {before['last_run_at']}." if before["last_run_at"]
                else "No runs are left before it, so the next update starts fresh.")
    save_state(state, state_path)
    return f"Removed run {run_id}. {note}"
