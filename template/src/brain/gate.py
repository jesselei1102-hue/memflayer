"""The gate: the sprint's setup and test commands in the coder's folder. No model tokens.

Setup runs again only when the target's lock files changed (their hash is kept in the
worktree's own git dir). What the coder left uncommitted is committed first, so the diff,
the tests and a later merge all see one tree. Any failure is a result, never a crash.
"""

from __future__ import annotations

import hashlib
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from brain import folders, git, runner
from brain.sprint import (
    Sprint,
    SprintError,
    add_failure,
    find_task,
    load_tasks,
    set_state,
    write_json,
)

LOCK_FILES = ("uv.lock", "package-lock.json", "pnpm-lock.yaml", "poetry.lock")
TAIL_LINES = 200
COMMAND_LIMIT_S = 30 * 60


@dataclass(frozen=True)
class GateResult:
    passed: bool
    step: Literal["setup", "test"]
    output_tail: str


def coder_folder(sprint: Sprint, task_id: str) -> Path:
    """The folder of the task's last coder run."""
    coders = [
        r for r in runner.runs(sprint) if r.get("task") == task_id and r.get("role") == "coder"
    ]
    if not coders:
        raise SprintError(f"task {task_id} has no coder run yet")
    return Path(str(coders[-1]["folder"]))


def _lock_hash(folder: Path) -> str:
    digest = hashlib.sha256()
    names = [*LOCK_FILES, *sorted(p.name for p in folder.glob("requirements*.txt"))]
    for name in names:
        path = folder / name
        if path.is_file():
            digest.update(name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def _text(data: str | bytes | None) -> str:
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data or ""


def _sh(command: str, folder: Path) -> tuple[int, str]:
    try:
        done = subprocess.run(
            command, shell=True, cwd=folder, capture_output=True, text=True,
            timeout=COMMAND_LIMIT_S, stdin=subprocess.DEVNULL, check=False,
        )
    except subprocess.TimeoutExpired as error:
        # The captured output can be bytes even with text=True.
        output = _text(error.output) + _text(error.stderr)
        return 124, f"{output}\ntimed out after {COMMAND_LIMIT_S}s"
    except OSError as error:
        return 127, str(error)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def gate(sprint: Sprint, task_id: str, *, folder: Path | None = None) -> GateResult:
    folder = folder or coder_folder(sprint, task_id)
    data = load_tasks(sprint)
    task = find_task(sprint, task_id)
    setup = str(task.get("setup") or data.get("setup") or "").strip()
    test = str(task.get("test") or data.get("test") or "").strip()

    folders.commit_partial(folder, task_id)
    diff = git.run_git(folder, "diff", f"{sprint.branch}...HEAD", check=False)
    (sprint.folder / "diffs").mkdir(parents=True, exist_ok=True)
    (sprint.folder / "diffs" / f"{task_id}.diff").write_text(diff + "\n", encoding="utf-8")

    result = None
    if setup:
        marker = Path(git.run_git(folder, "rev-parse", "--path-format=absolute",
                                  "--git-path", "brain-setup.sha"))
        wanted = _lock_hash(folder)
        if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != wanted:
            code, output = _sh(setup, folder)
            if code != 0:
                result = GateResult(False, "setup", _tail(f"$ {setup}\n{output}\nexit {code}"))
            else:
                marker.write_text(wanted + "\n", encoding="utf-8")
    if result is None:
        if not test:
            result = GateResult(False, "test", "no test command in tasks.yaml")
        else:
            code, output = _sh(test, folder)
            result = GateResult(code == 0, "test", _tail(f"$ {test}\n{output}\nexit {code}"))

    write_json(sprint.folder / "gate" / f"{task_id}.json",
               {**asdict(result), "task": task_id, "folder": str(folder), "at": time.time(),
                "commit": git.run_git(folder, "rev-parse", "HEAD")})
    if not result.passed:
        set_state(sprint, task_id, "gate-failed")
        add_failure(sprint, task_id)
    return result
