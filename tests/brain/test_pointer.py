"""A worker folder records into the main workspace: hooks and ./mem follow its pointer file."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from adapter.init import init_workspace
from traces import hook

ROOT = Path(__file__).resolve().parents[2]
WRITE_TRACE = ROOT / "src" / "adapter" / "assets" / "write-trace.py"


def _workspace(path: Path) -> Path:
    """What the hooks take for a workspace: System.md beside memory/."""
    (path / "memory").mkdir(parents=True)
    (path / "System.md").write_text("# System\n", encoding="utf-8")
    return path


def _point(worker: Path, main: Path) -> None:
    (worker / ".memflayer-main").write_text(f"{main}\n", encoding="utf-8")


def test_pointer_wins_over_a_workspace_copy(tmp_path: Path) -> None:
    main = _workspace(tmp_path / "main")
    worker = _workspace(tmp_path / "worker")  # a worktree of the workspace looks like one
    (worker / "src").mkdir()
    _point(worker, main)

    payload = {"cwd": str(worker / "src"), "hook_event_name": "UserPromptSubmit"}

    assert hook._root_from(payload) == main


def test_pointer_in_a_folder_that_is_no_workspace(tmp_path: Path) -> None:
    main = _workspace(tmp_path / "main")
    worker = tmp_path / "memflayer.brain" / "codex-coder"
    worker.mkdir(parents=True)
    _point(worker, main)

    assert hook._root_from({"cwd": str(worker)}) == main


def test_no_pointer_keeps_todays_behaviour(tmp_path: Path) -> None:
    ws = _workspace(tmp_path / "ws")
    (ws / "work" / "x").mkdir(parents=True)

    assert hook._root_from({"cwd": str(ws / "work" / "x")}) == ws


def test_write_trace_takes_its_root_from_the_pointer(tmp_path: Path) -> None:
    main = _workspace(tmp_path / "main")
    worker = tmp_path / "worker"
    hooks = worker / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy(WRITE_TRACE, hooks / "write-trace.py")
    _point(worker, main)

    # -S: no site-packages, so the runtime import fails and the hook leaves its breadcrumb
    # under ROOT. Where it lands shows which workspace ROOT is.
    done = subprocess.run(
        [sys.executable, "-S", str(hooks / "write-trace.py")],
        input="{}",
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"]},
        cwd=worker,
    )

    assert done.stdout.strip() == "{}"
    assert (main / "memory" / "traces" / ".hook-error.log").is_file()
    assert f"src={main / 'src'}" in (main / "memory" / "traces" / ".hook-error.log").read_text()
    assert not (worker / "memory").exists()


@pytest.mark.skipif(os.name == "nt", reason="the POSIX launcher")
def test_launcher_in_a_worker_folder_runs_the_main_one(tmp_path: Path) -> None:
    main = tmp_path / "main"
    init_workspace(main, harness="claude")
    worker = tmp_path / "worker"
    worker.mkdir()
    shutil.copy(main / "mem", worker / "mem")
    _point(worker, main)

    done = subprocess.run(
        [str(worker / "mem"), "--which"],
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"]},
        cwd=worker,
    )

    assert done.returncode == 0, done.stderr
    assert f"workspace: {main}" in done.stdout


@pytest.mark.skipif(os.name == "nt", reason="the POSIX launcher")
def test_launcher_accepts_brain(tmp_path: Path) -> None:
    main = tmp_path / "main"
    init_workspace(main, harness="claude")

    done = subprocess.run(
        [str(main / "mem"), "brain"],
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"]},
    )

    assert "usage: ./mem memory|knowledge" not in done.stderr
