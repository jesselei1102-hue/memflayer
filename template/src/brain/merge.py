"""merge: a task that passed goes into the sprint branch, in the sprint worktree.

A conflict is aborted at once and sent back as a failure: the coder resolves it in a new
round. Nothing here touches main; after the last task, the operator gets the command.
"""

from __future__ import annotations

from typing import Literal

from brain import git
from brain.activity import activity
from brain.sprint import (
    Sprint,
    add_failure,
    exclusive,
    find_task,
    load_tasks,
    read_json,
    read_state,
    set_state,
    task_state,
)


class MergeRefusedError(Exception):
    """The task cannot be merged now; the message says why."""


@exclusive
def merge(sprint: Sprint, task_id: str) -> tuple[Literal["merged", "conflict"], str]:
    """Merge the task branch into the sprint branch. Returns the outcome and what to say."""
    find_task(sprint, task_id)
    state = task_state(sprint, task_id).get("state")
    if state != "passed":
        raise MergeRefusedError(
            f"task {task_id} is {state}; only a task that passed its audit merges"
        )
    tree, branch = sprint.sprint_tree, sprint.task_branch(task_id)
    checked = read_json(sprint.folder / "gate" / f"{task_id}.json")
    gated = checked.get("commit") if isinstance(checked, dict) and checked.get("passed") else None
    head = git.run_git(sprint.target, "rev-parse", "--verify", "--quiet",
                       f"refs/heads/{branch}", check=False)
    if not gated or gated != head:
        raise MergeRefusedError(f"{branch} is not the commit its gate passed; gate and audit "
                           f"it again before merging")
    audit = read_json(sprint.folder / "audits" / f"{task_id}.json")
    if not (isinstance(audit, dict) and audit.get("passed") and audit.get("commit") == head):
        raise MergeRefusedError(f"{branch} needs an audit of its gated commit")
    if not git.belongs_to(sprint.target, tree) or git.current_branch(tree) != sprint.branch:
        raise MergeRefusedError(f"{tree} must be on {sprint.branch} in {sprint.target}")
    if git.run_git(tree, "status", "--porcelain"):
        raise MergeRefusedError(f"{tree} has uncommitted changes; clean it before merging")
    try:
        with activity(sprint, task_id, "merge"):
            git.run_git(tree, "merge", "--no-ff", "--no-edit", "-m",
                        f"brain: merge task {task_id} ({sprint.topic})", head)
    except git.GitError as error:
        conflicted = git.run_git(tree, "diff", "--name-only", "--diff-filter=U", check=False)
        git.run_git(tree, "merge", "--abort", check=False)
        set_state(sprint, task_id, "conflict")
        count = add_failure(sprint, task_id)
        files = ", ".join(conflicted.split()) or str(error)
        return "conflict", (f"task {task_id} conflicts with the sprint branch in {files}; "
                            f"merge aborted ({count} failures). Send it back to the coder to "
                            f"merge {sprint.branch} into {branch} and resolve.")
    tip = git.run_git(sprint.target, "rev-parse", f"refs/heads/{sprint.branch}")
    if (git.current_branch(tree) != sprint.branch
            or git.run_git(tree, "merge-base", head, tip) != head):
        raise MergeRefusedError(f"could not verify the merge into {sprint.branch}")
    set_state(sprint, task_id, "merged")
    states = read_state(sprint)
    left = [str(t["id"]) for t in load_tasks(sprint)["tasks"]
            if (states.get(str(t["id"])) or {}).get("state") != "merged"]
    note = f"task {task_id} merged into {sprint.branch}"
    if not left:
        note += (f"\nevery task is merged. To take the sprint into your main branch, run:\n"
                 f"  git -C {sprint.target} merge --no-ff {sprint.branch}")
    else:
        note += f"; still to merge: {', '.join(left)}"
    return "merged", note
