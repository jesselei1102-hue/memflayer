"""A sprint: its branch, its worktree beside the target, and its folder in the workspace.

The sprint folder `work/<slug>/_sprint/` holds what the brain decides (`plan.md`,
`tasks.yaml`) and what the commands record (`tasks-state.json`, runs, diffs, gate and
audit results). Only `brain` commands in the brain's own process write `tasks-state.json`.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

import yaml

from brain import git
from brain.harnesses import HARNESSES
from memory.storage import file_lock

STATES = (
    "planned", "coding", "gate-failed", "auditing", "audit-failed",
    "passed", "merged", "hard", "conflict",
)
RETRY_LIMIT = 2
"""Failures (gate, audit or merge conflict) after which a task is a hard case for the brain."""

_TASK_ID = re.compile(r"^[A-Za-z0-9-]+$")
_EFFORT = re.compile(r"^[a-z]+$")


class SprintError(Exception):
    """A sprint cannot start or its files are wrong; the message names the field."""


def slug(topic: str) -> str:
    """Lowercase, `[a-z0-9-]` only, at most 40 characters."""
    text = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:40].strip("-")
    if not text:
        raise ValueError(f"topic {topic!r} has no letters or digits")
    return text


@dataclass(frozen=True)
class Sprint:
    workspace: Path
    topic: str
    target: Path

    @property
    def slug(self) -> str:
        return slug(self.topic)

    @property
    def folder(self) -> Path:
        return self.workspace / "work" / self.slug / "_sprint"

    @property
    def branch(self) -> str:
        return f"brain/{self.slug}"

    @property
    def brain_root(self) -> Path:
        return self.target.parent / f"{self.target.name}.brain"

    @property
    def sprint_tree(self) -> Path:
        # Existing 0.7.0 sprints keep their worktree. New topics never displace one.
        legacy = self.brain_root / "sprint"
        if git.is_repo(legacy) and git.current_branch(legacy) == self.branch:
            return legacy
        return self.brain_root / "sprints" / self.slug

    def task_branch(self, task_id: str) -> str:
        """`brain/<slug>--<task>`: git cannot hold `brain/<slug>` and `brain/<slug>/<task>` both."""
        return f"{self.branch}--{task_id}"


_P = ParamSpec("_P")
_T = TypeVar("_T")


def exclusive(
    fn: Callable[_P, _T],
) -> Callable[_P, _T]:
    """Serialize branch changes and state updates, never the workers themselves."""
    @wraps(fn)
    def locked(*args: _P.args, **kwargs: _P.kwargs) -> _T:
        sprint = args[0] if args else kwargs["sprint"]
        assert isinstance(sprint, Sprint)
        with file_lock(sprint.brain_root / ".operations.lock"):
            return fn(*args, **kwargs)

    return locked


def _skeleton(topic: str, target: Path) -> str:
    return yaml.safe_dump(
        {"topic": topic, "target": str(target), "setup": "", "test": "", "models": {},
         "effort": {}, "tasks": []},
        sort_keys=False, allow_unicode=True,
    )


_PLAN = """# {topic}

Write the plan here before any coding: the tasks, their acceptance checks, who codes,
who audits, the backups, and which model each harness uses. No worker starts before
the operator says yes.
"""


def start_sprint(workspace: Path, topic: str, target: Path | None) -> Sprint:
    """Create the sprint branch, the sprint worktree and the sprint folder, once.

    Running it again changes nothing that exists. The target's own checkout keeps its branch.
    """
    workspace = workspace.resolve()
    target = (target or workspace).resolve()
    if not git.is_repo(target):
        raise SprintError(f"{target} is not a git repo (brain mode works on a git repo)")
    sprint = Sprint(workspace, topic, target)
    with file_lock(sprint.brain_root / ".operations.lock"):
        if (sprint.folder / "tasks.yaml").is_file():
            prior = load_sprint(workspace, topic)
            if prior.topic != topic or prior.target != target:
                raise SprintError(f"{sprint.folder} belongs to {prior.topic!r} in {prior.target}")
        git.ensure_worktree(target, sprint.sprint_tree, sprint.branch)
    sprint.folder.mkdir(parents=True, exist_ok=True)
    tasks = sprint.folder / "tasks.yaml"
    if not tasks.exists():
        tasks.write_text(_skeleton(topic, target), encoding="utf-8")
    plan = sprint.folder / "plan.md"
    if not plan.exists():
        plan.write_text(_PLAN.format(topic=topic), encoding="utf-8")
    return sprint


def load_sprint(workspace: Path, topic: str) -> Sprint:
    """The sprint `start_sprint` made for `topic`, from its tasks.yaml."""
    workspace = workspace.resolve()
    path = workspace / "work" / slug(topic) / "_sprint" / "tasks.yaml"
    if not path.is_file():
        raise SprintError(f"no sprint for {topic!r}: run `./mem brain start-sprint` first")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Sprint(workspace, str(data.get("topic") or topic), Path(str(data["target"])))


def current_sprint(workspace: Path, topic: str | None = None) -> Sprint:
    """The named sprint, else the one whose tasks.yaml changed last."""
    if topic:
        return load_sprint(workspace, topic)
    found = sorted((workspace.resolve() / "work").glob("*/_sprint/tasks.yaml"),
                   key=lambda path: path.stat().st_mtime)
    if not found:
        raise SprintError("no sprint here: run `./mem brain start-sprint <topic>` first")
    data = yaml.safe_load(found[-1].read_text(encoding="utf-8")) or {}
    return load_sprint(workspace, str(data.get("topic") or found[-1].parent.parent.name))


def _check_model(value: Any, where: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SprintError(f"{where} must be a model name string")
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.startswith("-"):
        raise SprintError(f"{where} must not start with '-'")
    return cleaned


def _check_effort(raw: Any) -> dict[str, str]:
    """`effort:` as harness to level. The levels differ per harness; its CLI checks them."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SprintError("tasks.yaml: effort must be a mapping of harness to level")
    for key, value in raw.items():
        if key not in HARNESSES:
            raise SprintError(
                f"tasks.yaml: effort: unknown harness {key} (use {', '.join(HARNESSES)})")
        if value is not None and not (isinstance(value, str) and _EFFORT.match(value)):
            raise SprintError(f"tasks.yaml: effort.{key} must be a level such as high")
        if key == "cursor" and value:
            raise SprintError(
                "tasks.yaml: effort.cursor: Cursor takes the effort in its model name; remove this "
                f"and set models.cursor to '<model>[effort={value}]'")
    return {str(key): value for key, value in raw.items() if value}


def load_tasks(sprint: Sprint) -> dict[str, Any]:
    """tasks.yaml, checked. Every error names the task and the field."""
    data = yaml.safe_load((sprint.folder / "tasks.yaml").read_text(encoding="utf-8")) or {}
    for field in ("setup", "test"):
        if not isinstance(data.get(field) or "", str):
            raise SprintError(f"tasks.yaml: {field} must be a command line")
    raw_models = data.get("models")
    models: dict[str, str] = {}
    if raw_models is not None:
        if not isinstance(raw_models, dict):
            raise SprintError("tasks.yaml: models must be a mapping of harness to model name")
        for key, val in raw_models.items():
            if key not in HARNESSES:
                raise SprintError(
                    f"tasks.yaml: models: unknown harness {key} (use {', '.join(HARNESSES)})"
                )
            cleaned = _check_model(val, f"tasks.yaml: models.{key}")
            if cleaned is not None:
                models[str(key)] = cleaned
    data["models"] = models
    data["effort"] = _check_effort(data.get("effort"))
    tasks = data.get("tasks") or []
    if not isinstance(tasks, list):
        raise SprintError("tasks.yaml: tasks must be a list")
    seen: set[str] = set()
    for n, task in enumerate(tasks, 1):
        if not isinstance(task, dict):
            raise SprintError(f"tasks.yaml: task {n} must be a mapping")
        tid = str(task.get("id") or "")
        where = f"tasks.yaml: task {tid or n}"
        if not _TASK_ID.match(tid):
            raise SprintError(f"{where}: id must be letters, digits or '-'")
        if tid in seen:
            raise SprintError(f"{where}: id {tid} is used twice")
        seen.add(tid)
        if not str(task.get("goal") or "").strip():
            raise SprintError(f"{where}: goal is empty")
        acceptance = task.get("acceptance")
        if not isinstance(acceptance, list) or not acceptance:
            raise SprintError(f"{where}: acceptance needs at least one check")
        for role in ("coder", "auditor"):
            if task.get(role) not in HARNESSES:
                raise SprintError(f"{where}: {role} must be one of {', '.join(HARNESSES)}")
            _check_model(task.get(f"{role}_model"), f"{where}: {role}_model")
        if task.get("backup") not in (None, *HARNESSES):
            raise SprintError(f"{where}: backup must be one of {', '.join(HARNESSES)}")
        if task["auditor"] == task["coder"]:
            raise SprintError(f"{where}: auditor must be another harness than the coder")
    data["tasks"] = tasks
    return data


def resolve_model(
    tasks_data: dict[str, Any],
    task: dict[str, Any],
    role: str,
    harness: str,
    override: str | None = None,
) -> str | None:
    """Choose worker model: --model > task role_model (same harness) > sprint models[harness]."""
    if override is not None:
        cleaned = override.strip()
        return cleaned or None
    if task.get(role) == harness:
        raw = task.get(f"{role}_model")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    sprint_models = tasks_data.get("models")
    if isinstance(sprint_models, dict):
        raw = sprint_models.get(harness)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def find_task(sprint: Sprint, task_id: str) -> dict[str, Any]:
    for task in load_tasks(sprint)["tasks"]:
        if str(task["id"]) == task_id:
            return dict(task)
    raise SprintError(f"tasks.yaml has no task {task_id}")


def write_json(path: Path, data: Any) -> None:
    """Write whole: a reader sees the old file or the new one, never half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_state(sprint: Sprint) -> dict[str, dict[str, Any]]:
    data = read_json(sprint.folder / "tasks-state.json")
    return data if isinstance(data, dict) else {}


def write_state(sprint: Sprint, state: dict[str, dict[str, Any]]) -> None:
    write_json(sprint.folder / "tasks-state.json", state)


def task_state(sprint: Sprint, task_id: str) -> dict[str, Any]:
    return read_state(sprint).get(task_id) or {"state": "planned", "failures": 0}


def set_state(sprint: Sprint, task_id: str, value: str, *, force: bool = False) -> None:
    """Set a task's state. A hard case stays hard unless merged or forced back to a worker."""
    state = read_state(sprint)
    entry = state.get(task_id) or {"state": "planned", "failures": 0}
    if entry.get("state") != "hard" or value == "merged" or force:
        entry["state"] = value
    state[task_id] = entry
    write_state(sprint, state)


def add_failure(sprint: Sprint, task_id: str) -> int:
    """Count one failure; at the retry limit the task becomes a hard case."""
    state = read_state(sprint)
    entry = state.get(task_id) or {"state": "planned", "failures": 0}
    entry["failures"] = int(entry.get("failures") or 0) + 1
    if entry["failures"] >= RETRY_LIMIT:
        entry["state"] = "hard"
    state[task_id] = entry
    write_state(sprint, state)
    return int(entry["failures"])
