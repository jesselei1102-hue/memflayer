"""Claude Code payloads through the normalizer and into a Trace (ticket 01)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import yaml

from traces.hook import handle_event
from traces.normalize import to_cursor_payload


def _claude(event: str, **fields: object) -> dict[str, object]:
    base: dict[str, object] = {
        "hook_event_name": event,
        "session_id": "sess-1",
        "prompt_id": "prompt-1",
        "transcript_path": "/home/u/.claude/projects/x/transcript.jsonl",
        "cwd": "/home/u/project",
        "permission_mode": "default",
    }
    base.update(fields)
    return base


def test_run_id_prefers_prompt_id_over_session_id() -> None:
    out = to_cursor_payload(_claude("Stop", stop_hook_active=False))

    assert out["generation_id"] == "prompt-1"
    assert out["run_id_source"] == "prompt_id"
    assert "run_id_degraded" not in out


def test_session_id_is_a_recorded_degradation_not_a_silent_fallback() -> None:
    payload = _claude("Stop", stop_hook_active=False)
    del payload["prompt_id"]

    out = to_cursor_payload(payload)

    assert out["generation_id"] == "sess-1"
    assert out["run_id_source"] == "session_id"
    assert out["run_id_degraded"] is True


def test_edit_payload_becomes_afterfileedit_with_the_path() -> None:
    out = to_cursor_payload(
        _claude(
            "PostToolUse",
            tool_name="Edit",
            tool_input={"file_path": "audit/runs/r1.yaml", "old_str": "a", "new_str": "b"},
            tool_response="Successfully edited file",
            success=True,
        )
    )

    assert out["hook_event_name"] == "afterFileEdit"
    assert out["file_path"] == "audit/runs/r1.yaml"


def test_write_payload_becomes_afterfileedit() -> None:
    out = to_cursor_payload(
        _claude("PostToolUse", tool_name="Write", tool_input={"file_path": "work/memo.md"})
    )

    assert out["hook_event_name"] == "afterFileEdit"


def test_codex_apply_patch_still_works() -> None:
    out = to_cursor_payload(
        {
            "hook_event_name": "PostToolUse",
            "turn_id": "t1",
            "cwd": "/repo",
            "tool_name": "apply_patch",
            "tool_input": {"command": "*** Update File: audit/runs/r2.yaml\n"},
        }
    )

    assert out["hook_event_name"] == "afterFileEdit"
    assert out["file_path"] == "audit/runs/r2.yaml"
    assert out["run_id_source"] == "turn_id"


def test_mcp_tool_name_is_split_into_server_and_tool() -> None:
    out = to_cursor_payload(
        _claude(
            "PostToolUse",
            tool_name="mcp__revit__get_parameters",
            tool_input={"element": 1},
            tool_response="{}",
        )
    )

    assert out["hook_event_name"] == "afterMCPExecution"
    assert out["mcp_server_name"] == "revit"
    assert out["tool_name"] == "get_parameters"


def test_a_full_claude_turn_produces_one_trace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    (workspace / "memory" / "traces").mkdir(parents=True)
    (workspace / "audit").mkdir()
    output = workspace / "audit" / "run.yaml"
    output.write_text("run_id: r1\n", encoding="utf-8")

    def fire(event: str, **fields: object) -> Path | None:
        payload = _claude(event, **fields)
        payload["cwd"] = str(workspace)
        return handle_event(payload, workspace)

    fire("UserPromptSubmit", prompt="audit the model")
    fire(
        "PreToolUse",
        tool_name="Read",
        tool_input={"file_path": str(workspace / "memory" / "unit.yaml")},
    )
    fire("PostToolUse", tool_name="mcp__revit__query", tool_input={}, tool_response="{}")
    fire("PostToolUse", tool_name="Write", tool_input={"file_path": str(output)})
    written = fire("Stop", stop_hook_active=False)

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert trace["run_id"] == "prompt-1"
    assert trace["run_id_source"] == "prompt_id"
    assert trace["task_as_asked"] == "audit the model"
    assert trace["connected_mcps"] == ["revit"]
    assert [call["name"] for call in trace["tool_calls"]] == ["query"]
    assert trace["output_yaml"]["path"] == str(output)
    assert trace["output_yaml"]["hash"].startswith("sha256:")


def test_codex_and_claude_shell_calls_become_after_shell_execution() -> None:
    claude = to_cursor_payload(
        _claude("PostToolUse", tool_name="Bash", tool_input={"command": "python3 work/t.py"})
    )
    codex = to_cursor_payload(
        {
            "hook_event_name": "PostToolUse",
            "turn_id": "turn-1",
            "tool_name": "Bash",
            "tool_input": {"command": ["python3", "work/t.py"]},
        }
    )

    for out in (claude, codex):
        assert out["hook_event_name"] == "afterShellExecution"
        assert out["command"] == "python3 work/t.py"


def _turn(workspace: Path) -> object:
    def fire(event: str, **fields: object) -> Path | None:
        payload = _claude(event, **fields)
        payload["cwd"] = str(workspace)
        return handle_event(payload, workspace)

    return fire


def test_a_turn_that_left_work_behind_is_a_run_without_mcp(tmp_path: Path) -> None:
    """A script writes its deliverable with no MCP and no edit event."""
    workspace = tmp_path / "ws"
    (workspace / "memory").mkdir(parents=True)
    (workspace / "work" / "batch").mkdir(parents=True)
    old = workspace / "work" / "last-week.csv"
    old.write_text("a\n", encoding="utf-8")
    an_hour_ago = time.time() - 3600
    os.utime(old, (an_hour_ago, an_hour_ago))
    fire = _turn(workspace)

    fire("UserPromptSubmit", prompt="turn this week's reports into a table")
    fire("PostToolUse", tool_name="Bash", tool_input={"command": "python3 organize.py"})
    (workspace / "work" / "batch" / "table.csv").write_text("b\n", encoding="utf-8")
    written = fire("Stop", stop_hook_active=False)

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert trace["tool_calls"] == []
    assert trace["shell_commands"] == ["python3 organize.py"]
    assert trace["work_files"] == ["work/batch/table.csv"]


def test_a_turn_that_only_ran_commands_is_not_a_run(tmp_path: Path) -> None:
    """Development chats run git and tests all day; they leave nothing under work/."""
    workspace = tmp_path / "ws"
    (workspace / "memory").mkdir(parents=True)
    (workspace / "work").mkdir()
    fire = _turn(workspace)

    fire("UserPromptSubmit", prompt="what changed?")
    fire("PostToolUse", tool_name="Bash", tool_input={"command": "git status"})

    assert fire("Stop", stop_hook_active=False) is None
    assert not list((workspace / "memory" / "traces").glob("*.yaml"))

