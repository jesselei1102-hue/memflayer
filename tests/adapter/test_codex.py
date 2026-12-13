"""Codex adapter seam: System.md materializes into native Codex files."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from adapter.codex import materialize_codex
from adapter.init import init_workspace

posix_shell = pytest.mark.skipif(sys.platform == "win32", reason="runs the command through sh")


def test_materialize_codex_writes_agents_md_with_system(tmp_path: Path) -> None:
    (tmp_path / "System.md").write_text("# System\n\nRole-agnostic strategy.\n", encoding="utf-8")
    materialize_codex(tmp_path)
    text = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "generated" in text.lower()
    assert "# System\n\nRole-agnostic strategy." in text
    assert not (tmp_path / "AGENTS.override.md").exists()


def test_materialize_codex_removes_the_override_an_older_version_wrote(tmp_path: Path) -> None:
    """Codex reads AGENTS.override.md instead of AGENTS.md; a stale one would win."""
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    (tmp_path / "AGENTS.override.md").write_text(
        "# AgentZero System (generated)\n\nold rules\n", encoding="utf-8"
    )
    materialize_codex(tmp_path)
    assert not (tmp_path / "AGENTS.override.md").exists()


def test_materialize_codex_leaves_an_override_the_operator_wrote(tmp_path: Path) -> None:
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    (tmp_path / "AGENTS.override.md").write_text("My own notes for Codex.\n", encoding="utf-8")
    materialize_codex(tmp_path)
    kept = (tmp_path / "AGENTS.override.md").read_text(encoding="utf-8")
    assert kept == "My own notes for Codex.\n"


def test_materialize_codex_writes_trace_hooks(tmp_path: Path) -> None:
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    materialize_codex(tmp_path)
    hooks = json.loads((tmp_path / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    assert "PostToolUse" in hooks["hooks"]
    assert "Stop" in hooks["hooks"]
    # Codex runs no Stop for a subagent's turn.
    assert "SubagentStop" in hooks["hooks"]
    assert (tmp_path / ".codex" / "hooks" / "write-trace.py").is_file()


def _wired(workspace: Path) -> str:
    hooks = json.loads((workspace / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    return hooks["hooks"]["PostToolUse"][0]["hooks"][0]["command"]


def _send(command: str, cwd: Path, run_id: str) -> list[subprocess.CompletedProcess[str]]:
    """A tool call then a stop, run through the shell the way Codex runs a hook."""
    base = {"turn_id": run_id, "session_id": f"s-{run_id}", "cwd": str(cwd)}
    events = (
        {**base, "hook_event_name": "PostToolUse", "tool_name": "mcp__probe__ping",
         "tool_input": {}, "tool_response": "ok", "success": True},
        {**base, "hook_event_name": "Stop", "stop_hook_active": False},
    )
    return [
        subprocess.run(
            command, shell=True, cwd=cwd, input=json.dumps(event),
            capture_output=True, text=True, check=False,
        )
        for event in events
    ]


@posix_shell
def test_the_hook_runs_from_a_subfolder_of_a_workspace_that_is_not_a_git_repo(
    tmp_path: Path,
) -> None:
    """The command found its script through `git rev-parse`; with no repo it named `/.codex/…`."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")

    results = _send(_wired(workspace), workspace / "memory", "nogit-1")

    assert [r.returncode for r in results] == [0, 0], [r.stderr for r in results]
    assert (workspace / "memory" / "traces" / "nogit-1.yaml").is_file()


@posix_shell
@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_workspace_inside_another_repo_runs_its_own_hook(tmp_path: Path) -> None:
    """Git's top level is the outer repository, whose `.codex/` is not this workspace's."""
    outer = tmp_path / "project"
    outer.mkdir()
    subprocess.run(["git", "init", "-q", str(outer)], check=True)
    workspace = outer / "notes" / "ws"
    init_workspace(workspace, harness="codex")

    _send(_wired(workspace), workspace / "work", "nested-1")

    assert (workspace / "memory" / "traces" / "nested-1.yaml").is_file()


@posix_shell
def test_outside_any_workspace_the_hook_says_so_and_lets_the_session_go_on(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    results = _send(_wired(workspace), elsewhere, "outside-1")

    assert [r.returncode for r in results] == [0, 0]
    assert "write-trace.py" in results[0].stderr


def test_the_command_survives_sh_powershell_and_cmd_quoting(tmp_path: Path) -> None:
    """Inside double quotes, `$` and a backtick expand and a backslash escapes."""
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    materialize_codex(tmp_path)
    code = _wired(tmp_path).split(" -c ", 1)[1]

    assert code.startswith('"') and code.endswith('"')
    assert not set(code[1:-1]) & set('$`\\"')
