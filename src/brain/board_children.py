"""Subagents reported by a worker's hooks. One append-only log per sprint run."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brain.sprint import Sprint, read_json


@dataclass(frozen=True)
class ChildView:
    id: str
    name: str
    goal: str
    status: str


def _text(data: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _fields(data: Any) -> dict[str, Any]:
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return {}
    return data if isinstance(data, dict) else {}


def _event(payload: Mapping[str, Any]) -> dict[str, str] | None:
    """Use explicit child identifiers only. A turn id can belong to the parent."""
    event = payload.get("hook_event_name")
    if event in ("subagentStop", "SubagentStart", "subagentStart"):
        child_id = _text(payload, "agent_id", "subagent_id")
        name = _text(payload, "agent_name", "agent_type")
        goal = _text(payload, "description", "task_name")
        status = "running" if event != "subagentStop" else _text(payload, "status") or "ended"
        if not child_id and status == "running":
            return None
    elif event == "PostToolUse" and payload.get("tool_name") in ("Agent", "Task", "spawn_agent"):
        args = _fields(payload.get("tool_input"))
        result = _fields(payload.get("tool_response"))
        child_id = _text(result, "agent_id", "agentId")
        if not child_id:
            return None
        name = _text(args, "name", "task_name", "subagent_type") or _text(result, "nickname")
        goal = _text(args, "description", "message", "prompt")
        status = _text(result, "status") or "running"
        if status == "async_launched":
            status = "running"
    else:
        return None
    # Keep only the first line of the assignment. Never copy replies or tool output.
    return {
        "id": child_id,
        "name": name,
        "goal": goal.partition("\n")[0][:300],
        "status": status,
        "event": str(event),
    }


def _path(sprint: Sprint, run: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9-]+-(coder|auditor)-[0-9]+", run):
        return None
    return sprint.folder / "runs" / f"{run}.children.jsonl"


def capture_child(workspace: Path, payload: Mapping[str, Any]) -> None:
    """Hook writer. A worker folder can serve many runs, even across different sprints."""
    event = _event(payload)
    topic = os.environ.get("MEMFLAYER_SPRINT")
    run = os.environ.get("MEMFLAYER_WORKER")
    runner_pid = os.environ.get("MEMFLAYER_RUNNER_PID")
    if not (event and topic and run and runner_pid):
        return
    root = workspace.resolve()
    path = _path(Sprint(root, topic, root), run)
    if not path or path.resolve() != path or (path.exists() and not path.is_file()):
        return
    parent_path = path.parent / f"{run}.json"
    if parent_path.is_symlink() or not parent_path.is_file():
        return
    parent = read_json(parent_path)
    if not (
        isinstance(parent, dict)
        and parent.get("run") == run
        and parent.get("main") == str(root)
        and parent.get("topic") == topic
        and isinstance(parent.get("pid"), int)
        and str(parent["pid"]) == runner_pid
        and parent.get("ended") is None
    ):
        return
    # A single append keeps concurrent child events independent.
    with path.open("ab", buffering=0) as stream:
        stream.write((json.dumps(event) + "\n").encode("ascii"))


def read_children(sprint: Sprint, run: str) -> tuple[ChildView, ...]:
    """Fold child start, stop and assignment records. A missing hook is not a result."""
    path = _path(sprint, run)
    children: dict[str, ChildView] = {}
    try:
        if not path or not path.is_file() or path.resolve() != path:
            return ()
        with path.open("rb") as stream:
            for i, line in enumerate(stream):
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict) or not (status := _text(item, "status")):
                    continue
                # A stop without an id is an independent observation, never a
                # match by name, order or timestamp to some other child.
                child_id = _text(item, "id") or f"#{i + 1}"
                prior = children.get(child_id)
                if (
                    prior
                    and status == "running"
                    and item.get("event") not in ("SubagentStart", "subagentStart")
                ):
                    status = prior.status  # a late tool response cannot reopen a stopped child
                name, goal = _text(item, "name"), _text(item, "goal")
                if prior:
                    # An assignment can give a specific name where Stop only says "worker".
                    if not name or (not goal and prior.goal and prior.name != "subagent"):
                        name = prior.name
                    goal = goal or prior.goal
                children[child_id] = ChildView(child_id, name or "subagent", goal, status)
    except (OSError, RuntimeError):
        return ()
    return tuple(children.values())
