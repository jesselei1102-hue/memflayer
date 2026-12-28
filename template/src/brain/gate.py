"""The gate: the sprint's setup and test commands in the coder's folder. No model tokens.

Setup also runs before a coder starts, because its sandbox may have no network. It runs again
only when the target's lock files changed (their hash is kept in the worktree's own git dir).
What the coder left uncommitted is committed first, so the diff, the tests and a later merge all
see one tree. Any failure is a result, never a crash.
"""

from __future__ import annotations

import hashlib
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from brain import folders, git, runner
from brain.activity import activity
from brain.sprint import (
    Sprint,
    SprintError,
    add_failure,
    exclusive,
    find_task,
    load_tasks,
    read_json,
    set_state,
    task_state,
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


def run_setup(folder: Path, setup: str) -> str | None:
    """Run the setup command unless it already ran for these lock files. Its failure, or None."""
    if not setup:
        return None
    marker = Path(git.run_git(folder, "rev-parse", "--path-format=absolute",
                              "--git-path", "brain-setup.sha"))
    wanted = _lock_hash(folder)
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == wanted:
        return None
    code, output = _sh(setup, folder)
    if code != 0:
        return _tail(f"$ {setup}\n{output}\nexit {code}")
    marker.write_text(wanted + "\n", encoding="utf-8")
    return None


@exclusive
def gate(
    sprint: Sprint, task_id: str, *, folder: Path | None = None, run_id: str | None = None
) -> GateResult:
    folder = folder or coder_folder(sprint, task_id)
    data = load_tasks(sprint)
    task = find_task(sprint, task_id)
    setup = str(task.get("setup") or data.get("setup") or "").strip()
    test = str(task.get("test") or data.get("test") or "").strip()

    coders = [r for r in runner.runs(sprint)
              if r.get("task") == task_id and r.get("role") == "coder"]
    latest = coders[-1] if coders else {}
    if (run_id and run_id != latest.get("run")) or (latest and runner.alive(latest)):
        raise SprintError(f"task {task_id} has a newer or unfinished coder run")
    owner_path = sprint.brain_root / f".{folder.name}.json"
    owner = read_json(owner_path)
    if owner is not None and (
        not isinstance(owner, dict)
        or owner.get("path") != str(runner.run_path(sprint, str(latest.get("run"))))
    ):
        raise SprintError(f"{folder} is reserved for a different run")
    if (folder.parent != sprint.brain_root or not git.belongs_to(sprint.target, folder)
            or git.current_branch(folder) != sprint.task_branch(task_id)):
        raise SprintError(f"{folder} is not on {sprint.task_branch(task_id)} in {sprint.target}")

    # A new gate invalidates every outstanding audit, including replies still in flight.
    (sprint.folder / "audits" / f"{task_id}.json").unlink(missing_ok=True)
    if task_state(sprint, task_id)["state"] in ("passed", "auditing"):
        set_state(sprint, task_id, "coding")
    (sprint.folder / "gate" / f"{task_id}.json").unlink(missing_ok=True)
    folders.commit_partial(folder, task_id)
    commit = git.run_git(folder, "rev-parse", "HEAD")
    diff = git.run_git(folder, "diff", f"{sprint.branch}...{commit}")
    (sprint.folder / "diffs").mkdir(parents=True, exist_ok=True)
    (sprint.folder / "diffs" / f"{task_id}.diff").write_text(diff + "\n", encoding="utf-8")

    with activity(sprint, task_id, "gate"):
        failed = run_setup(folder, setup)
        if failed is not None:
            result = GateResult(False, "setup", failed)
        elif not test:
            result = GateResult(False, "test", "no test command in tasks.yaml")
        else:
            code, output = _sh(test, folder)
            result = GateResult(code == 0, "test", _tail(f"$ {test}\n{output}\nexit {code}"))

    if (git.current_branch(folder) != sprint.task_branch(task_id)
            or git.run_git(folder, "rev-parse", "HEAD") != commit):
        raise SprintError(f"task {task_id} changed during its gate; rerun the gate")
    write_json(sprint.folder / "gate" / f"{task_id}.json",
               {**asdict(result), "task": task_id, "folder": str(folder), "at": time.time(),
                "commit": commit, "run": latest.get("run")})
    owner_path.unlink(missing_ok=True)
    if not result.passed:
        set_state(sprint, task_id, "gate-failed")
        add_failure(sprint, task_id)
    return result
