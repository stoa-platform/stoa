"""Regression tests for CAB-3229: sqlite3.Row lacks .get() in queue commands."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

HEG_STATE = Path(__file__).resolve().parents[1] / "tools" / "state" / "heg_state.py"


def _run_heg_state(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HEGEMON_STATE_DB"] = str(db_path)
    env.pop("HEGEMON_REMOTE_URL", None)
    env.pop("HEGEMON_REMOTE_PASSWORD", None)
    return subprocess.run(
        [sys.executable, str(HEG_STATE), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _load_heg_state():
    spec = importlib.util.spec_from_file_location("heg_state", HEG_STATE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_regression_cab_3229_queue_next_text(tmp_path: Path) -> None:
    db_path = tmp_path / "state.db"

    add_res = _run_heg_state(db_path, "queue", "add", "CAB-1")
    assert add_res.returncode == 0, add_res.stderr

    next_res = _run_heg_state(db_path, "queue", "next")
    assert next_res.returncode == 0, next_res.stderr
    assert "AttributeError" not in next_res.stderr
    assert "CAB-1" in next_res.stdout


def test_regression_cab_3229_queue_next_json(tmp_path: Path) -> None:
    db_path = tmp_path / "state.db"

    add_res = _run_heg_state(db_path, "queue", "add", "CAB-1")
    assert add_res.returncode == 0, add_res.stderr

    next_json_res = _run_heg_state(db_path, "queue", "next", "--format", "json")
    assert next_json_res.returncode == 0, next_json_res.stderr
    assert "AttributeError" not in next_json_res.stderr
    assert "CAB-1" in next_json_res.stdout

    payload = json.loads(next_json_res.stdout)
    assert payload["ticket_id"] == "CAB-1"
    assert payload["mode"] == "ask"
    assert payload["source"] == "manual"


def test_regression_cab_3229_queue_ls(tmp_path: Path) -> None:
    db_path = tmp_path / "state.db"

    add_res = _run_heg_state(db_path, "queue", "add", "CAB-1")
    assert add_res.returncode == 0, add_res.stderr

    ls_res = _run_heg_state(db_path, "queue", "ls")
    assert ls_res.returncode == 0, ls_res.stderr
    assert "AttributeError" not in ls_res.stderr
    assert "CAB-1" in ls_res.stdout


def test_regression_cab_3229_row_get_missing_key_returns_default() -> None:
    heg_state = _load_heg_state()
    conn = sqlite3.connect(":memory:")
    conn.row_factory = heg_state._Row
    row = conn.execute("SELECT 1 AS id, NULL AS council_score").fetchone()
    conn.close()

    assert row is not None
    assert row.get("id") == 1
    assert row.get("council_score", "fallback") is None
    assert row.get("missing_col") is None
    assert row.get("missing_col", "ask") == "ask"
    assert row.get(99, "oob") == "oob"
