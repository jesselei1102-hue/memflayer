"""Every open session works from the same Memory.

F1: a session's hot set load is its own, recorded by the hook from the command it saw.
F2: a session that loaded the hot set is told, on its next prompt, what changed since.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from memory.lifecycle import remember_fact, retire_entry
from memory.runstate import note_hot_set, prompt_reminder
from traces.hook import handle_event, hook_output


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    return tmp_path


def _load(workspace: Path, session: str) -> None:
    """A Claude Code session runs the hot set: the command notes it, the hook sees it."""
    note_hot_set(workspace / "memory", ())
    hook_output(
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": './mem memory hot-set --scope project --hints "demo"'},
            "session_id": session,
        },
        workspace,
    )


def _told(workspace: Path, session: str) -> str:
    """What a Claude Code prompt in this session is told; empty when nothing."""
    answer = hook_output({"hook_event_name": "UserPromptSubmit", "session_id": session}, workspace)
    if not answer:
        return ""
    return str(answer["hookSpecificOutput"]["additionalContext"])


def _remember(workspace: Path, rule: str, *, key: str | None = None) -> str:
    return remember_fact(workspace / "memory", rule=rule, fact_key=key).entry.id


def test_another_sessions_load_does_not_count_for_a_new_session(tmp_path: Path) -> None:
    """Claude Code loaded the hot set; Codex, started after it, was never asked to."""
    workspace = _workspace(tmp_path)
    _load(workspace, "claude")

    assert _told(workspace, "claude") == ""
    assert "memory hot-set" in _told(workspace, "codex")


def test_a_fact_another_session_writes_is_told_once(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _load(workspace, "claude")
    _load(workspace, "codex")

    fact = _remember(workspace, "Always reply in Japanese.")

    told = _told(workspace, "codex")
    assert "Memory changed" in told
    assert f"+ {fact}: Always reply in Japanese." in told
    assert _told(workspace, "codex") == ""
    # Option A: the session that wrote it hears it once too.
    assert f"+ {fact}" in _told(workspace, "claude")


def test_a_replacement_is_told_as_one_in_and_one_out(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    old = _remember(workspace, "Always reply in Japanese.", key="reply-language")
    _load(workspace, "claude")

    new = _remember(workspace, "Always reply in English.", key="reply-language")

    told = _told(workspace, "claude")
    assert f"+ {new}: Always reply in English." in told
    assert f"- {old}: Always reply in Japanese. (replaced)" in told


def test_a_withdrawn_fact_is_told(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    old = _remember(workspace, "Always reply in Japanese.")
    _load(workspace, "cursor")

    retire_entry(workspace / "memory" / f"{old}.yaml")

    assert f"- {old}: Always reply in Japanese. (withdrawn)" in _told(workspace, "cursor")


def test_two_hooks_on_one_prompt_tell_a_change_once(tmp_path: Path) -> None:
    """Cursor runs a project's Claude Code hooks beside its own."""
    workspace = _workspace(tmp_path)
    for attempt in range(10):
        session = f"conversation-{attempt}"
        _load(workspace, session)
        _remember(workspace, f"Fact number {attempt}.")
        with ThreadPoolExecutor(max_workers=2) as pool:
            told = list(pool.map(lambda s: prompt_reminder(workspace, session=s), [session] * 2))
        assert sum(line is not None for line in told) == 1, attempt


def test_a_session_record_is_never_read_half_written(tmp_path: Path) -> None:
    """CI, 2026-10-29: the test above told a change twice on Linux. The second hook reads the
    record outside the lock; caught while it was being rewritten, it was empty, so the
    session looked unloaded and was reminded. In a local run, 720 of 25,688 reads saw none."""
    import threading

    from memory.runstate import _read, _write_session

    path = tmp_path / "session.yaml"
    now = datetime.now().astimezone()
    ids = tuple(f"fact-{index}" for index in range(20))
    _write_session(path, at=now, fact_ids=ids)
    done = threading.Event()
    missing: list[int] = []

    def read() -> None:
        while not done.is_set():
            if _read(path) is None:
                missing.append(1)

    reader = threading.Thread(target=read)
    reader.start()
    for _ in range(3000):
        _write_session(path, at=now, fact_ids=ids)
    done.set()
    reader.join()

    assert not missing
    assert list(tmp_path.iterdir()) == [path]  # no temporary file left behind


def test_a_cursor_shell_event_records_the_load(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    hook_output(
        {
            "hook_event_name": "afterShellExecution",
            "command": "./mem memory hot-set --scope project",
            "conversation_id": "c1",
        },
        workspace,
    )
    fact = _remember(workspace, "Always reply in Japanese.")

    prompt = {"hook_event_name": "beforeSubmitPrompt", "conversation_id": "c1"}
    answer = hook_output(prompt, workspace)
    assert f"+ {fact}" in answer["additional_context"]


def test_other_commands_record_nothing(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    hook_output(
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "./mem memory review"},
            "session_id": "claude",
        },
        workspace,
    )

    assert not (workspace / "memory" / "traces" / ".sessions").exists()


def test_without_a_session_id_nothing_changes(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    note_hot_set(workspace / "memory", ())
    _remember(workspace, "Always reply in Japanese.")

    assert hook_output({"hook_event_name": "UserPromptSubmit"}, workspace) == {}


def test_many_changes_ask_for_a_reload_and_leave_the_record(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _load(workspace, "codex")
    record = workspace / "memory" / "traces" / ".sessions" / "codex.yaml"
    before = record.read_text(encoding="utf-8")
    for number in range(11):
        _remember(workspace, f"Fact number {number}.")

    told = _told(workspace, "codex")

    assert "11 of this project's Facts changed" in told and "memory hot-set" in told
    assert record.read_text(encoding="utf-8") == before


def test_a_trace_counts_the_facts_its_own_session_loaded(tmp_path: Path) -> None:
    """Another session's later load must not decide what this run had in context."""
    workspace = _workspace(tmp_path)
    mine = _remember(workspace, "The project measures in millimetres.")
    _load(workspace, "claude")
    note_hot_set(workspace / "memory", (), fact_ids=("someone-elses-fact",))

    event: dict[str, Any] = {
        "hook_event_name": "afterMCPExecution",
        "generation_id": "run-1",
        "tool_name": "MCP:lookup",
        "mcp_server_name": "lookup",
        "tool_input": "{}",
        "result_json": "{}",
        "duration": 1,
    }
    handle_event(event, workspace)
    handle_event(
        {
            "hook_event_name": "stop",
            "generation_id": "run-1",
            "session_id": "claude",
            "timestamp": datetime.now().astimezone().isoformat(),
        },
        workspace,
    )

    trace = yaml.safe_load((workspace / "memory" / "traces" / "run-1.yaml").read_text())
    assert trace["loaded_memory_ids"] == [mine]
