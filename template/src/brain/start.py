"""start: send a task to a coder or an auditor, in the background.

One writer per folder: a coder folder with a live run takes no second one, and none while an
auditor reads it. A coder that
stopped with work left (out of usage, timed out) hands it over: its folder commits what it
left and lets go of the task branch, and the next coder continues on that branch.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from brain import folders, git, harnesses, prompts, runner
from brain.gate import run_setup
from brain.roster import cli_path, wired
from brain.sprint import (
    Sprint,
    SprintError,
    exclusive,
    load_tasks,
    read_json,
    resolve_model,
    set_state,
    task_state,
    write_json,
)


def task_head(sprint: Sprint, task_id: str) -> str:
    """The commit the task branch points at now ("" when it does not exist)."""
    return git.run_git(sprint.target, "rev-parse", "--verify", "--quiet",
                       f"refs/heads/{sprint.task_branch(task_id)}", check=False)


class StartRefusedError(Exception):
    """The run cannot start; the message says why in one line."""


def _installed(harness: str) -> bool:
    return cli_path(harness) is not None


def _task_runs(sprint: Sprint, task_id: str, role: str) -> list[dict[str, Any]]:
    return [r for r in runner.runs(sprint) if r.get("task") == task_id and r.get("role") == role]


def _hand_over(sprint: Sprint, task_id: str, keep: Path) -> None:
    """Every other coder folder on this task's branch commits its work and lets go of it."""
    branch = sprint.task_branch(task_id)
    for other in sorted(sprint.brain_root.glob("*-coder")):
        if other == keep or not other.is_dir():
            continue
        if git.belongs_to(sprint.target, other) and git.current_branch(other) == branch:
            _check_owner(sprint, other, task_id)
            folders.commit_partial(other, task_id)
            git.run_git(other, "switch", "--quiet", "--detach")
            (sprint.brain_root / f".{other.name}.json").unlink(missing_ok=True)


def _check_owner(sprint: Sprint, folder: Path, task_id: str) -> None:
    owner = read_json(sprint.brain_root / f".{folder.name}.json")
    if not isinstance(owner, dict):
        return
    if not isinstance(owner.get("path"), str):
        raise StartRefusedError(f"{folder.name} has an invalid reservation")
    previous = runner.read_run(Path(owner["path"]))
    same = owner.get("sprint") == str(sprint.folder) and previous.get("task") == task_id
    if runner.alive(previous) or (not same and previous.get("stop") == "finished"):
        raise StartRefusedError(f"{folder.name} is reserved; wait for {owner['path']} first")


def _open_for_audit(sprint: Sprint, folder: Path, task_id: str,
                    live: list[dict[str, Any]]) -> None:
    """Make sure the coder folder holds this task's code: another task may have used it since."""
    if any(str(r.get("folder")) == str(folder) for r in live):
        run = next(r["run"] for r in live if str(r.get("folder")) == str(folder))
        raise StartRefusedError(f"{folder.name} is busy with {run}, so the auditor would read "
                                "another task's code; wait for it first")
    branch = sprint.task_branch(task_id)
    if git.current_branch(folder) == branch:
        return
    _check_owner(sprint, folder, task_id)
    try:
        folders.switch_task(folder, branch, sprint.branch)
    except (folders.FolderBusyError, git.GitError) as error:
        raise StartRefusedError(str(error)) from error


@exclusive
def start(
    sprint: Sprint,
    task_id: str,
    role: str,
    *,
    harness: str | None = None,
    model: str | None = None,
    force: bool = False,
    note: str | None = None,
    time_limit_min: float = runner.DEFAULT_LIMIT_MIN,
    command: Callable[..., list[str]] | None = None,
    installed: Callable[[str], bool] | None = None,
) -> str:
    """Start one worker run and return its run id. Refusals raise StartRefusedError."""
    command = command or harnesses.command
    installed = installed or _installed
    if role not in ("coder", "auditor"):
        raise StartRefusedError(f"role must be coder or auditor, not {role}")
    tasks_data = load_tasks(sprint)
    task = next((dict(t) for t in tasks_data["tasks"] if str(t["id"]) == task_id), None)
    if task is None:
        raise SprintError(f"tasks.yaml has no task {task_id}")
    harness = harness or str(task[role])
    if model is not None:
        cleaned_model = model.strip()
        if not cleaned_model or cleaned_model.startswith("-"):
            raise StartRefusedError(f"invalid model {model!r}")
        model = cleaned_model
    chosen_model = resolve_model(tasks_data, task, role, harness, override=model)
    effort = tasks_data["effort"].get(harness)
    state = task_state(sprint, task_id)
    if state.get("state") == "hard" and not force:
        raise StartRefusedError(
            f"task {task_id} failed {state.get('failures')} times and is now a hard case for "
            "the brain; use --force to send it to a worker again"
        )
    if harness not in harnesses.HARNESSES:
        raise StartRefusedError(f"unknown harness {harness}")
    if not wired(sprint.workspace, harness):
        raise StartRefusedError(
            f"{harness} is not wired in this workspace: run memflayer setup for it"
        )
    if not installed(harness):
        raise StartRefusedError(f"{harness} is not installed ({harnesses.CLIS[harness]} not found)")

    live = [r for r in runner.runs(sprint) if runner.alive(r)]
    n = len(_task_runs(sprint, task_id, role)) + 1
    run = runner.run_id(task_id, role, n)

    reads: Path | None = None
    if role == "coder":
        holding = [r for r in live if r.get("task") == task_id and r.get("role") == "coder"]
        if holding:
            raise StartRefusedError(
                f"task {task_id} has a live coder run {holding[0]['run']}; stop it first with "
                f"`./mem brain stop {task_id}`, then start the next coder")
        folder = sprint.brain_root / f"{harness}-coder"
        if any(Path(str(r.get("folder"))) == folder for r in live):
            raise StartRefusedError(f"{folder.name} is busy with a live run; one writer per folder")
        readers = [r for r in live if r.get("role") == "auditor"
                   and (r.get("task") == task_id or r.get("reads") == str(folder))]
        if readers:
            raise StartRefusedError(
                f"auditor run {readers[0]['run']} is still reading this code; wait for it, or stop "
                f"it with `./mem brain stop {readers[0]['task']}`")
        _check_owner(sprint, folder, task_id)
        if folder.exists() and not git.belongs_to(sprint.target, folder):
            raise StartRefusedError(f"{folder} is not a worktree of {sprint.target}")
        folder = folders.prepare_folder(sprint, harness, "coder")
        _hand_over(sprint, task_id, folder)
        try:
            folders.switch_task(folder, sprint.task_branch(task_id), sprint.branch)
        except (folders.FolderBusyError, git.GitError) as error:
            raise StartRefusedError(str(error)) from error
        # Here, not only at the gate: a coder's sandbox may have no network to install packages.
        setup = str(task.get("setup") or tasks_data.get("setup") or "").strip()
        text = prompts.coder(task, sprint, note=note, round_n=n,
                             setup_failure=run_setup(folder, setup))
        cwd = folder
        new_state = "coding"
    else:
        coders = _task_runs(sprint, task_id, "coder")
        if coders and coders[-1].get("harness") == harness:
            raise StartRefusedError(
                f"{harness} was the coder of task {task_id}; an auditor must be another harness"
            )
        gate_path = sprint.folder / "gate" / f"{task_id}.json"
        diff_path = sprint.folder / "diffs" / f"{task_id}.diff"
        result = read_json(gate_path)
        if not (isinstance(result, dict) and result.get("passed")) or not diff_path.is_file():
            raise StartRefusedError(
                f"task {task_id} has no gate pass yet: run `./mem brain gate {task_id}`"
            )
        if coders and result.get("run") != coders[-1]["run"]:
            raise StartRefusedError(f"task {task_id} needs a gate for its latest coder")
        if not result.get("commit") or result["commit"] != task_head(sprint, task_id):
            raise StartRefusedError(f"task {task_id} changed after its gate passed; run "
                               f"`./mem brain gate {task_id}` again before the audit")
        if any(r.get("task") == task_id and r.get("role") == "auditor" for r in live):
            raise StartRefusedError(f"task {task_id} already has a live auditor")
        reads = Path(str(result["folder"]))
        _open_for_audit(sprint, reads, task_id, live)
        text = prompts.auditor(task, sprint, diff_path, gate_path, reads, harness=harness)
        cwd = sprint.workspace
        new_state = "auditing"

    marked = harnesses.mark(text, topic=sprint.topic, run_id=run)
    argv = command(
        harness, role, marked, folder=cwd, main=sprint.workspace, target=sprint.target,
        model=chosen_model, effort=effort, reads=reads,
    )
    receipt = sprint.folder / "audits" / f"{task_id}.json"
    if role == "auditor":
        # Capture what this auditor actually saw, before spawning it.
        write_json(receipt, {"run": run, "commit": result["commit"], "passed": False})
    else:
        receipt.unlink(missing_ok=True)
        write_json(sprint.brain_root / f".{cwd.name}.json",
                   {"sprint": str(sprint.folder), "path": str(runner.run_path(sprint, run))})
    set_state(sprint, task_id, new_state, force=force)
    runner.spawn(
        sprint, run, argv, cwd, time_limit_min=time_limit_min,
        harness=harness, model=chosen_model, effort=effort, reads=reads,
    )
    return run
