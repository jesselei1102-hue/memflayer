"""The Trace hook fails open to the harness, but never silently (ticket 03)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from adapter.cursor import materialize_cursor
from adapter.init import init_workspace

ROOT = Path(__file__).resolve().parents[2]
BREADCRUMB = Path("memory") / "traces" / ".hook-error.log"


def _fire(workspace: Path, payload: dict[str, object]) -> subprocess.CompletedProcess[str]:
    """Run the workspace's own hook with the framework hidden from sys.path."""
    hook = workspace / ".cursor" / "hooks" / "write-trace.py"
    prelude = (
        "import runpy, sys\n"
        f"sys.path = [p for p in sys.path if {str(ROOT / 'src')!r} not in p]\n"
        # An editable install reaches the framework through a meta_path finder
        # as well as sys.path; leaving it would mask a workspace with no runtime.
        "sys.meta_path = [f for f in sys.meta_path "
        "if 'editable' not in getattr(f, '__module__', '').lower()]\n"
        f"sys.argv = [{str(hook)!r}]\n"
        f"runpy.run_path({str(hook)!r}, run_name='__main__')\n"
    )
    return subprocess.run(
        [sys.executable, "-c", prelude],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=workspace,
    )


def _run_sequence(workspace: Path, run_id: str) -> None:
    root = str(workspace)
    _fire(
        workspace,
        {
            "hook_event_name": "afterMCPExecution",
            "generation_id": run_id,
            "workspace_roots": [root],
            "tool_name": "probe",
            "status": "ok",
        },
    )
    _fire(
        workspace,
        {"hook_event_name": "stop", "generation_id": run_id, "workspace_roots": [root]},
    )


def test_vendored_workspace_writes_a_trace_on_its_own(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    _run_sequence(workspace, "run-1")

    assert (workspace / "memory" / "traces" / "run-1.yaml").is_file()
    assert not (workspace / BREADCRUMB).exists()


def test_workspace_without_the_packages_leaves_a_breadcrumb(tmp_path: Path) -> None:
    """The v0.1 shape: no vendored src/, framework not installed — was silent."""
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    for child in (workspace / "src").iterdir():
        if child.is_dir():
            __import__("shutil").rmtree(child)

    result = _fire(
        workspace,
        {
            "hook_event_name": "stop",
            "generation_id": "run-2",
            "workspace_roots": [str(workspace)],
        },
    )

    # Fail open: the harness still sees success.
    assert result.returncode == 0
    assert result.stdout.strip() == "{}"
    # But no longer silent.
    text = (workspace / BREADCRUMB).read_text(encoding="utf-8")
    assert "ModuleNotFoundError" in text or "No module named" in text
    assert sys.executable in text


def test_breadcrumb_stays_bounded(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    for child in (workspace / "src").iterdir():
        if child.is_dir():
            __import__("shutil").rmtree(child)
    log = workspace / BREADCRUMB
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("x" * 100_000, encoding="utf-8")

    _fire(
        workspace,
        {
            "hook_event_name": "stop",
            "generation_id": "run-3",
            "workspace_roots": [str(workspace)],
        },
    )

    assert log.stat().st_size < 100_000
    assert "truncated" in log.read_text(encoding="utf-8")


def test_stop_without_mcp_calls_writes_no_trace_and_no_breadcrumb(tmp_path: Path) -> None:
    """A zero-MCP stop is a designed no-op, not a failure.

    Reading that no-op as a failure is what produced a wrong severity claim
    about this bug; pin the distinction so it cannot recur.
    """
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    _fire(
        workspace,
        {
            "hook_event_name": "stop",
            "generation_id": "run-4",
            "workspace_roots": [str(workspace)],
        },
    )

    assert not (workspace / "memory" / "traces" / "run-4.yaml").exists()
    assert not (workspace / BREADCRUMB).exists()


def test_materialize_refreshes_the_hook_asset(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    hook = workspace / ".cursor" / "hooks" / "write-trace.py"
    hook.write_text("# stale\n", encoding="utf-8")

    materialize_cursor(workspace)

    assert hook.read_text(encoding="utf-8") == (
        ROOT / "src" / "adapter" / "assets" / "write-trace.py"
    ).read_text(encoding="utf-8")
