"""CLI: python -m adapter init DEST writes a standable workspace."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from adapter.init import init_workspace

REPO = Path(__file__).resolve().parents[2]


def test_cli_init_writes_workspace(tmp_path: Path) -> None:
    dest = tmp_path / "cli-audit"
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "adapter", "init", str(dest)],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (dest / "System.md").is_file()
    assert (dest / ".cursor" / "hooks.json").is_file()
    # A missing PyYAML on this machine is said at init, not at the first agent run.
    assert "[ok  ] hook interpreter" in result.stdout


def test_cli_materialize_codex(tmp_path: Path) -> None:
    init_workspace(tmp_path, harness="cursor")
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "adapter", "materialize", "--harness", "codex", str(tmp_path)],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "AGENTS.md").is_file()
    assert (tmp_path / ".codex" / "hooks.json").is_file()


def test_cli_accepts_devin_as_a_hooked_harness(tmp_path: Path) -> None:
    """Devin was dropped as rules-only on 2026-09-27; it is a hooked harness again."""
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "adapter", "materialize", "--harness", "devin", str(tmp_path)],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0  # not a workspace: nothing may be written
    assert "not a memflayer workspace" in result.stderr
