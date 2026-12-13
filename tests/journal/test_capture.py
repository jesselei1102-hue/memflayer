"""The Journal: every agent's turns, written by the hooks."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from journal.store import read_session, sessions, sweep
from traces.hook import handle_event


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    (tmp_path / "work").mkdir()
    return tmp_path


def _lines(workspace: Path, session: str) -> list[dict[str, Any]]:
    path = workspace / "memory" / "journal" / f"{session}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _claude(workspace: Path, event: str, **fields: Any) -> None:
    payload = {
        "hook_event_name": event,
        "session_id": "sess-claude",
        "prompt_id": "prompt-1",
        "cwd": str(workspace),
        "transcript_path": "/tmp/t.jsonl",
        **fields,
    }
    handle_event(payload, workspace)


def _codex(workspace: Path, event: str, turn: str = "turn-1", **fields: Any) -> None:
    payload = {
        "hook_event_name": event,
        "session_id": "sess-codex",
        "turn_id": turn,
        "cwd": str(workspace),
        "model": "gpt-5.5",
        **fields,
    }
    handle_event(payload, workspace)


def _cursor(workspace: Path, event: str, **fields: Any) -> None:
    payload = {
        "hook_event_name": event,
        "conversation_id": "conv-1",
        "generation_id": "gen-1",
        "workspace_roots": [str(workspace)],
        **fields,
    }
    handle_event(payload, workspace)


@pytest.fixture(autouse=True)
def _harness(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MEMFLAYER_HARNESS", raising=False)


def test_a_claude_turn_is_a_turn_tool_and_end_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEMFLAYER_HARNESS", "claude")
    workspace = _workspace(tmp_path)
    _claude(workspace, "UserPromptSubmit", prompt="导出 B 栋墙体")
    _claude(workspace, "PostToolUse", tool_name="Bash", tool_input={"command": "python3 x.py"})
    _claude(
        workspace,
        "PostToolUse",
        tool_name="Write",
        tool_input={"file_path": str(workspace / "work" / "walls.csv")},
    )
    _claude(workspace, "Stop", stop_hook_active=False, last_assistant_message="已导出。")

    lines = _lines(workspace, "sess-claude")
    assert [line["type"] for line in lines] == ["turn", "tool", "tool", "end"]
    turn, shell, edit, end = lines
    assert turn["harness"] == "claude"
    assert turn["said"] == "导出 B 栋墙体"
    assert turn["turn"] == "prompt-1"
    assert turn["session"] == "sess-claude"
    assert turn["transcript"] == "/tmp/t.jsonl"
    assert (shell["kind"], shell["target"]) == ("shell", "python3 x.py")
    assert (edit["kind"], edit["target"]) == ("edit", "work/walls.csv")
    assert end["reply"] == "已导出。"


def test_a_codex_turn_records_its_model_and_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEMFLAYER_HARNESS", "codex")
    workspace = _workspace(tmp_path)
    _codex(workspace, "UserPromptSubmit", prompt="继续")
    _codex(workspace, "PostToolUse", tool_name="mcp__revit__query", tool_input={})
    _codex(workspace, "Stop", stop_hook_active=False, last_assistant_message="done")

    turn, mcp, end = _lines(workspace, "sess-codex")
    assert turn["harness"] == "codex"
    assert turn["model"] == "gpt-5.5"
    assert (mcp["kind"], mcp["target"]) == ("mcp", "revit.query")
    assert end["reply"] == "done"


def test_a_cursor_reply_comes_from_after_agent_response(tmp_path: Path) -> None:
    """Cursor's stop carries no reply; afterAgentResponse does, just before it."""
    workspace = _workspace(tmp_path)
    _cursor(workspace, "beforeSubmitPrompt", prompt="hello")
    _cursor(workspace, "afterAgentResponse", text="hi there")
    _cursor(workspace, "stop", status="completed")

    session = read_session(workspace / "memory" / "journal" / "conv-1.jsonl")
    assert session.harness == "cursor"
    (turn,) = session.turns
    assert turn.finished
    assert turn.reply == "hi there"


def test_cursor_running_the_claude_hooks_is_still_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cursor runs a project's Claude Code hooks beside its own; the install place says claude."""
    monkeypatch.setenv("MEMFLAYER_HARNESS", "claude")
    workspace = _workspace(tmp_path)
    _cursor(workspace, "beforeSubmitPrompt", prompt="hello")

    assert _lines(workspace, "conv-1")[0]["harness"] == "cursor"


def test_the_same_event_from_two_hook_processes_reads_once(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    for _ in range(2):
        _cursor(workspace, "beforeSubmitPrompt", prompt="hello")
        _cursor(workspace, "afterShellExecution", command="ls")
    for _ in range(2):
        _cursor(workspace, "stop", status="completed")

    (turn,) = read_session(workspace / "memory" / "journal" / "conv-1.jsonl").turns
    assert [tool.target for tool in turn.tools] == ["ls"]


def test_a_turn_with_no_stop_is_unfinished(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex(workspace, "UserPromptSubmit", prompt="跑训练")
    _codex(workspace, "PostToolUse", tool_name="Bash", tool_input={"command": "python train.py"})

    session = read_session(workspace / "memory" / "journal" / "sess-codex.jsonl")
    assert not session.finished
    assert [tool.target for tool in session.turns[0].tools] == ["python train.py"]


def test_a_subagent_stop_does_not_end_the_parents_turn(tmp_path: Path) -> None:
    """Codex may send SubagentStop with the parent's turn id."""
    workspace = _workspace(tmp_path)
    _codex(workspace, "UserPromptSubmit", prompt="review it")
    _codex(workspace, "SubagentStop", agent_type="reviewer", last_assistant_message="sub")

    session = read_session(workspace / "memory" / "journal" / "sess-codex.jsonl")
    assert not session.finished


def test_long_words_are_cut_and_marked(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex(workspace, "UserPromptSubmit", prompt="x" * 9000)
    _codex(workspace, "Stop", last_assistant_message="y" * 9000)

    turn, end = _lines(workspace, "sess-codex")
    assert len(turn["said"]) == 8000 and turn["truncated"] is True
    assert len(end["reply"]) == 8000 and end["truncated"] is True


def test_a_journal_that_cannot_be_written_leaves_the_trace(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (workspace / "memory" / "journal").write_text("not a folder", encoding="utf-8")
    _codex(workspace, "UserPromptSubmit", prompt="导出")
    (workspace / "work" / "out.csv").write_text("a\n", encoding="utf-8")
    payload = {
        "hook_event_name": "Stop",
        "session_id": "sess-codex",
        "turn_id": "turn-1",
        "cwd": str(workspace),
    }

    written = handle_event(payload, workspace)

    assert written is not None and written.is_file()
    log = (workspace / "memory" / "traces" / ".hook-error.log").read_text(encoding="utf-8")
    assert "journal" in log


def test_sessions_are_listed_newest_first(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex(workspace, "UserPromptSubmit", prompt="first")
    time.sleep(0.01)
    _cursor(workspace, "beforeSubmitPrompt", prompt="second")

    assert [session.id for session in sessions(workspace)] == ["conv-1", "sess-codex"]


def test_retention_drops_a_session_untouched_for_30_days(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex(workspace, "UserPromptSubmit", prompt="old")
    _cursor(workspace, "beforeSubmitPrompt", prompt="new")
    old = workspace / "memory" / "journal" / "sess-codex.jsonl"
    stamp = time.time() - 31 * 86400
    os.utime(old, (stamp, stamp))

    sweep(workspace)

    assert not old.exists()
    assert (workspace / "memory" / "journal" / "conv-1.jsonl").exists()
