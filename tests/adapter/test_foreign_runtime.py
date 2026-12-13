"""A command that runs another copy of memflayer than the workspace's own says so.

In a real run, Qoder left out PYTHONPATH=src once; `python3 -m knowledge add` then ran the
framework's newer copy, which wrote an id the workspace's version would not have, silently.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from adapter.init import init_workspace

ROOT = Path(__file__).resolve().parents[2]


def _knowledge_list(workspace: Path, pythonpath: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": pythonpath}
    return subprocess.run(
        [sys.executable, "-m", "knowledge", "list"],
        capture_output=True, text=True, env=env, cwd=workspace,
    )


def test_running_another_copy_warns(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    done = _knowledge_list(workspace, str(ROOT / "src"))

    assert done.returncode == 0
    assert "not this workspace's own" in done.stderr and "./mem knowledge" in done.stderr


def test_running_the_workspace_copy_is_quiet(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    done = _knowledge_list(workspace, "src")

    assert done.returncode == 0
    assert "warning" not in done.stderr
