"""Trace seam via Cursor hooks: a dry-run writes a Trace without the agent."""

from __future__ import annotations

import functools
import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

from traces import run_is_valid

FIXTURES = Path(__file__).parent / "fixtures"


@functools.cache
def _cursor_workspace() -> Path:
    """A fresh workspace wired for Cursor, whose own hook the tests run."""
    from adapter.init import init_workspace

    folder = Path(tempfile.mkdtemp(prefix="hook-ws-")) / "ws"
    init_workspace(folder, harness="cursor")
    return folder


def _event(name: str) -> dict[str, Any]:
    loaded = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise TypeError(f"{name} must be a JSON object")
    return loaded


def _hook_argv(event_name: str) -> list[str]:
    hooks_json = _cursor_workspace() / ".cursor" / "hooks.json"
    config = json.loads(hooks_json.read_text(encoding="utf-8"))
    command = str(config["hooks"][event_name][0]["command"])
    return shlex.split(command, posix=os.name != "nt")


def _run_hook(event_name: str, payload: dict[str, Any], workspace_root: Path) -> None:
    payload = {**payload, "workspace_roots": [str(workspace_root)]}
    result = subprocess.run(
        _hook_argv(event_name),
        input=json.dumps(payload),
        cwd=str(_cursor_workspace()),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_workspace_root_strips_posix_drive_prefix() -> None:
    from traces.hook import _workspace_root

    assert _workspace_root("/C:/Users/operator/Projects/memflayer") == Path(
        "C:/Users/operator/Projects/memflayer"
    )
    assert _workspace_root("C:\\Users\\operator\\Projects\\memflayer") == Path(
        "C:\\Users\\operator\\Projects\\memflayer"
    )


def test_hook_dry_run_writes_trace_without_the_agent(tmp_path: Path) -> None:
    output_yaml = tmp_path / "audit-result.yaml"
    output_yaml.write_bytes((FIXTURES / "output.yaml").read_bytes())
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "skill-params-v1.md").write_text("# skill\n", encoding="utf-8")
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "mem-001.yaml").write_text("id: mem-001\n", encoding="utf-8")

    _run_hook(
        "beforeSubmitPrompt",
        {
            "hook_event_name": "beforeSubmitPrompt",
            "generation_id": "run-audit-1",
            "conversation_id": "conv-audit-1",
            "prompt": "Run single_model_parameters_only on the sample model.",
        },
        tmp_path,
    )
    _run_hook("afterMCPExecution", _event("after_mcp_ok.json"), tmp_path)
    _run_hook(
        "beforeReadFile",
        {
            "hook_event_name": "beforeReadFile",
            "generation_id": "run-audit-1",
            "file_path": str(tmp_path / "skills" / "skill-params-v1.md"),
        },
        tmp_path,
    )
    _run_hook(
        "beforeReadFile",
        {
            "hook_event_name": "beforeReadFile",
            "generation_id": "run-audit-1",
            "file_path": str(tmp_path / "memory" / "mem-001.yaml"),
        },
        tmp_path,
    )
    _run_hook(
        "afterFileEdit",
        {
            "hook_event_name": "afterFileEdit",
            "generation_id": "run-audit-1",
            "file_path": str(output_yaml),
        },
        tmp_path,
    )
    _run_hook(
        "stop",
        {
            "hook_event_name": "stop",
            "generation_id": "run-audit-1",
            "conversation_id": "conv-audit-1",
            "status": "completed",
            "loop_count": 0,
        },
        tmp_path,
    )

    traces_dir = tmp_path / "memory" / "traces"
    written = yaml.safe_load((traces_dir / "run-audit-1.yaml").read_text(encoding="utf-8"))
    assert run_is_valid("run-audit-1", traces_dir) is True
    assert written["run_id"] == "run-audit-1"
    assert written["timestamp"]
    assert written["task_as_asked"] == "Run single_model_parameters_only on the sample model."
    assert written["connected_mcps"] == ["revit-public"]
    assert written["tool_calls"] == [
        {
            "server": "revit-public",
            "name": "get_project_info",
            "arguments": {"include_links": False},
            "result_size": 28,
            "error": None,
            "retry": False,
        }
    ]
    assert written["loaded_skill_ids"] == ["skill-params-v1"]
    assert written["loaded_memory_ids"] == ["mem-001"]
    assert written["output_yaml"] == {
        "path": str(output_yaml),
        "hash": "sha256:45cd0ba0c9a0034e9c21ccf5bf9d4e69b9d6e4d647034593a984e00da71771a1",
    }


def test_hook_stop_without_mcp_does_not_write_trace(tmp_path: Path) -> None:
    _run_hook(
        "beforeSubmitPrompt",
        {
            "hook_event_name": "beforeSubmitPrompt",
            "generation_id": "run-chat-1",
            "conversation_id": "conv-chat-1",
            "prompt": "What is a git commit?",
        },
        tmp_path,
    )
    _run_hook(
        "stop",
        {
            "hook_event_name": "stop",
            "generation_id": "run-chat-1",
            "conversation_id": "conv-chat-1",
            "status": "completed",
            "loop_count": 0,
        },
        tmp_path,
    )

    traces_dir = tmp_path / "memory" / "traces"
    assert run_is_valid("run-chat-1", traces_dir) is False
    assert not (traces_dir / "run-chat-1.yaml").exists()
    staging = traces_dir / ".staging"
    assert not (staging / "run-chat-1.jsonl").exists()
    assert not (staging / "run-chat-1.meta.json").exists()


def test_a_trace_counts_the_facts_this_sessions_hot_set_loaded(tmp_path: Path) -> None:
    """The hot set arrives as command output, not a file read, so the hook asks runstate."""
    from datetime import UTC, datetime

    from memory.runstate import note_hot_set
    from traces.hook import handle_event

    (tmp_path / "memory").mkdir()

    def run(run_id: str, stop_at: str) -> list[str]:
        handle_event({**_event("after_mcp_ok.json"), "generation_id": run_id}, tmp_path)
        handle_event(
            {"hook_event_name": "stop", "generation_id": run_id, "timestamp": stop_at}, tmp_path
        )
        trace = tmp_path / "memory" / "traces" / f"{run_id}.yaml"
        return list(yaml.safe_load(trace.read_text(encoding="utf-8"))["loaded_memory_ids"])

    note_hot_set(
        tmp_path / "memory",
        ("units",),
        fact_ids=("unit-mm",),
        now=datetime(2026, 9, 27, 9, 0, tzinfo=UTC),
    )

    assert run("same-session", "2026-09-27T10:00:00+00:00") == ["unit-mm"]
    # Past the six hours a session is taken to last, the hot set is another session's.
    assert run("next-day", "2026-09-28T10:00:00+00:00") == []


def test_a_turn_that_only_drove_the_agent_app_writes_no_trace(tmp_path: Path) -> None:
    """Naming a chapter is the app's own control, not work."""
    from traces.hook import handle_event

    handle_event(
        {
            "hook_event_name": "afterMCPExecution",
            "generation_id": "run-chapter",
            "mcp_server_name": "ccd_session",
            "tool_name": "mark_chapter",
        },
        tmp_path,
    )
    written = handle_event({"hook_event_name": "stop", "generation_id": "run-chapter"}, tmp_path)

    assert written is None
    assert not (tmp_path / "memory" / "traces" / "run-chapter.yaml").exists()


def test_cursor_shell_commands_are_recorded(tmp_path: Path) -> None:
    """Cursor sends afterShellExecution itself; the Trace keeps the command."""
    from traces.hook import handle_event

    run = {"generation_id": "run-shell"}
    handle_event({**run, "hook_event_name": "beforeSubmitPrompt", "prompt": "tabulate"}, tmp_path)
    handle_event(
        {**run, "hook_event_name": "afterShellExecution", "command": "python3 t.py"}, tmp_path
    )
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "table.csv").write_text("a\n", encoding="utf-8")
    written = handle_event({**run, "hook_event_name": "stop"}, tmp_path)

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert trace["shell_commands"] == ["python3 t.py"]
    assert trace["work_files"] == ["work/table.csv"]


def test_a_prompt_after_a_stale_hot_set_asks_for_it_once(tmp_path: Path) -> None:
    """Loaded one evening, resumed next day with no write: nothing asked for a reload."""
    from datetime import UTC, datetime, timedelta

    from memory.runstate import note_hot_set, prompt_reminder
    from traces.hook import hook_output

    (tmp_path / "memory").mkdir()
    evening = datetime(2026, 9, 29, 23, 34, tzinfo=UTC)
    note_hot_set(tmp_path / "memory", ("pytorch",), now=evening)

    assert prompt_reminder(tmp_path, now=evening + timedelta(hours=1)) is None
    next_day = evening + timedelta(hours=19)
    line = prompt_reminder(tmp_path, now=next_day)
    assert line is not None and "memory hot-set" in line
    # Told once per stale period, not on every message an agent ignores it.
    assert prompt_reminder(tmp_path, now=next_day + timedelta(minutes=5)) is None
    note_hot_set(tmp_path / "memory", ("pytorch",), now=next_day + timedelta(minutes=6))
    assert prompt_reminder(tmp_path, now=next_day + timedelta(minutes=7)) is None
    assert prompt_reminder(tmp_path, now=next_day + timedelta(hours=7)) is not None

    # The hook answers a Codex or Claude Code prompt with it, and a Cursor one in its shape.
    stale = tmp_path / "other"
    (stale / "memory").mkdir(parents=True)
    asked = hook_output({"hook_event_name": "UserPromptSubmit"}, stale)
    assert asked["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "memory hot-set" in asked["hookSpecificOutput"]["additionalContext"]
    cursor = tmp_path / "cursor"
    (cursor / "memory").mkdir(parents=True)
    told = hook_output({"hook_event_name": "beforeSubmitPrompt", "session_id": "c1"}, cursor)
    assert "memory hot-set" in told["additional_context"]
    assert hook_output({"hook_event_name": "Stop"}, stale) == {}


def test_two_hooks_answering_one_prompt_remind_once(tmp_path: Path) -> None:
    """Cursor runs a project's Claude Code hooks beside its own and joins their answers."""
    from concurrent.futures import ThreadPoolExecutor

    from memory.runstate import prompt_reminder

    (tmp_path / "memory").mkdir()
    for attempt in range(20):
        session = f"conversation-{attempt}"
        with ThreadPoolExecutor(max_workers=2) as pool:
            lines = list(pool.map(lambda s: prompt_reminder(tmp_path, session=s), [session] * 2))
        assert sum(line is not None for line in lines) == 1, attempt
    left = sorted(path.name for path in (tmp_path / "memory" / "traces" / ".reminded").iterdir())
    assert not [name for name in left if name.endswith(".lock")]


def test_a_lock_left_by_a_dead_hook_does_not_silence_the_session(tmp_path: Path) -> None:
    import os
    import time

    from memory.runstate import prompt_reminder

    folder = tmp_path / "memory" / "traces" / ".reminded"
    folder.mkdir(parents=True)
    lock = folder / "c1.lock"
    lock.write_text("", encoding="utf-8")
    old = time.time() - 600
    os.utime(lock, (old, old))

    assert prompt_reminder(tmp_path, session="c1") is not None
    assert not lock.exists()


def test_one_sessions_reminder_does_not_silence_another(tmp_path: Path) -> None:
    """A Codex guardian subagent took the workspace's one reminder; the operator got none."""
    from datetime import UTC, datetime, timedelta

    from memory.runstate import note_hot_set, prompt_reminder

    (tmp_path / "memory").mkdir()
    evening = datetime(2026, 10, 1, 13, 0, tzinfo=UTC)
    note_hot_set(tmp_path / "memory", ("xcs236",), now=evening - timedelta(hours=10))

    assert prompt_reminder(tmp_path, session="guardian-1", now=evening) is not None
    later = evening + timedelta(minutes=45)
    assert prompt_reminder(tmp_path, session="operator-thread", now=later) is not None
    assert prompt_reminder(tmp_path, session="operator-thread", now=later) is None

