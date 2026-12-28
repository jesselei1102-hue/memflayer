"""Only explicit child hook events belong under a particular sprint run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from brain import folders, runner
from brain.board_children import ChildView, read_children
from brain.sprint import Sprint, write_json
from traces.hook import handle_event


def _worker(sprint: Sprint, run: str) -> dict[str, str]:
    data = {"main": str(sprint.workspace), "topic": sprint.topic, "run": run,
            "pid": os.getpid(), "ended": None}
    write_json(runner.run_path(sprint, run), data)
    return runner._worker_env(data)


def test_claude_child_via_real_worker_wiring(sprint: Sprint) -> None:
    folder = folders.prepare_folder(sprint, "claude")
    hooks = json.loads((folder / ".claude" / "settings.json").read_text())["hooks"]
    run = "A-coder-1"
    env = _worker(sprint, run)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]

    def hook(event: str, **fields: object) -> None:
        group = next(g for g in hooks[event] if g.get("matcher") in (None, "^(Agent|Task)$"))
        payload = {"hook_event_name": event, "cwd": str(folder), "session_id": "parent", **fields}
        result = subprocess.run(
            group["hooks"][0]["command"], shell=True, cwd=folder, env=env,
            input=json.dumps(payload), capture_output=True, text=True, check=True,
        )
        assert isinstance(json.loads(result.stdout), dict)
        assert not result.stderr

    hook("UserPromptSubmit", prompt_id="p1", prompt="Review CLI")
    hook("SubagentStart", agent_id="c1", agent_type="Explore")
    assert read_children(sprint, run) == (ChildView("c1", "Explore", "", "running"),)
    hook("SubagentStop", agent_id="c1", agent_type="Explore", last_assistant_message="private")
    hook("PostToolUse", tool_name="Agent", tool_input={"description": "Inspect parser"},
         tool_response={"agentId": "c1"})
    assert read_children(sprint, run) == (ChildView("c1", "Explore", "Inspect parser", "ended"),)
    assert not (folder / "work").exists()
    assert not (sprint.workspace / "memory" / "traces" / "parent.yaml").exists()
    assert "private" not in (sprint.folder / "runs" / f"{run}.children.jsonl").read_text()
    hook("Stop", prompt_id="p1", last_assistant_message="Parent reply")
    trace_folder = sprint.workspace / "memory" / "traces"
    (trace,) = trace_folder.glob("*.yaml")
    assert yaml.safe_load(trace.read_text())["task_as_asked"] == "Review CLI"
    assert not list((trace_folder / ".staging").glob("*.jsonl"))
    (session,) = (sprint.workspace / "memory" / "journal").glob("*.jsonl")
    assert "private" not in session.read_text() and "Parent reply" in session.read_text()


def test_codex_shared_turn_never_mistaken_for_child_id(
    sprint: Sprint, monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = "A-auditor-1"
    env = _worker(sprint, run)
    for key in ("MEMFLAYER_WORKER", "MEMFLAYER_RUNNER_PID", "MEMFLAYER_SPRINT"):
        monkeypatch.setenv(key, env[key])
    monkeypatch.setenv("MEMFLAYER_HARNESS", "codex")
    base = {"session_id": "s", "turn_id": "parent"}

    def hook(event: str, **fields: object) -> None:
        handle_event({**base, "hook_event_name": event, **fields}, sprint.workspace)

    hook("UserPromptSubmit", prompt="review")
    for child in ("first", "second"):
        hook("PostToolUse", tool_name="spawn_agent",
             tool_input=json.dumps({"task_name": "reviewer", "message": f"Check {child}\nextra"}),
             tool_response=json.dumps({"agent_id": child}))
    hook("SubagentStop", agent_id="first", agent_type="worker")
    hook("SubagentStop", agent_type="no-id")
    first, second, other = read_children(sprint, run)
    assert first == ChildView("first", "reviewer", "Check first", "ended")
    assert second == ChildView("second", "reviewer", "Check second", "running")
    assert other.name == "no-id" and other.status == "ended" and other.id != "parent"
    assert not read_children(sprint, "A-auditor-2")
    assert not read_children(Sprint(sprint.workspace, "another", sprint.target), run)
    assert not (sprint.workspace / "memory" / "traces" / "parent.yaml").exists()


def test_child_log_is_scoped_and_read_only(sprint: Sprint, monkeypatch: pytest.MonkeyPatch) -> None:
    run = "A-coder-1"
    env = _worker(sprint, run)
    monkeypatch.setenv("MEMFLAYER_WORKER", run)
    monkeypatch.setenv("MEMFLAYER_SPRINT", env["MEMFLAYER_SPRINT"])
    monkeypatch.setenv("MEMFLAYER_RUNNER_PID", "-1")
    event = {"hook_event_name": "SubagentStart", "agent_id": "c"}
    path = sprint.folder / "runs" / f"{run}.children.jsonl"
    handle_event(event, sprint.workspace)
    assert read_children(sprint, run) == ()
    assert not path.exists()
    monkeypatch.setenv("MEMFLAYER_RUNNER_PID", env["MEMFLAYER_RUNNER_PID"])
    path.write_bytes(b"{}\nnull\nnot json\n\xff\n")
    handle_event(event, sprint.workspace)
    before = path.read_bytes()
    assert read_children(sprint, run) == (ChildView("c", "subagent", "", "running"),)
    assert path.read_bytes() == before
    parent = runner.run_path(sprint, run)
    write_json(parent, {**runner.read_run(parent), "ended": 1.0})
    handle_event(event, sprint.workspace)
    assert path.read_bytes() == before
    for bad in ("../runs/A-coder-1", f"/{run}", "A-coder-1\n", "invalid"):
        assert read_children(sprint, bad) == ()
    linked_run = "A-coder-2"
    _worker(sprint, linked_run)
    monkeypatch.setenv("MEMFLAYER_WORKER", linked_run)
    (path.parent / f"{linked_run}.children.jsonl").symlink_to(path)
    handle_event(event, sprint.workspace)
    assert not read_children(sprint, linked_run)
    assert path.read_bytes() == before


def test_child_can_restart_after_stop(sprint: Sprint, monkeypatch: pytest.MonkeyPatch) -> None:
    run = "A-coder-1"
    env = _worker(sprint, run)
    for key in ("MEMFLAYER_WORKER", "MEMFLAYER_RUNNER_PID", "MEMFLAYER_SPRINT"):
        monkeypatch.setenv(key, env[key])
    monkeypatch.setenv("MEMFLAYER_HARNESS", "claude")
    for event in ("SubagentStart", "SubagentStop", "SubagentStart"):
        handle_event({"hook_event_name": event, "agent_id": "a"}, sprint.workspace)
    assert read_children(sprint, run)[0].status == "running"
