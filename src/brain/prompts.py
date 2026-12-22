"""What the brain tells a worker, before the marker wraps it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from brain.sprint import Sprint, load_tasks


def _checks(task: dict[str, Any]) -> str:
    return "\n".join(f"- {check}" for check in task.get("acceptance") or [])


def _retry(task: dict[str, Any], sprint: Sprint, note: str | None, round_n: int) -> str:
    if round_n <= 1 and not note:
        return ""
    lines = [f"\nThis is round {round_n}. Read why the last round did not pass:"]
    for name, path in (("gate result", sprint.folder / "gate" / f"{task['id']}.json"),
                       ("audit", sprint.folder / "audits" / f"{task['id']}.md")):
        if path.is_file():
            lines.append(f"- {name}: {path}")
    if note:
        lines.append(f"The brain's note: {note.strip()}")
    lines.append(f"If you are told to, merge {sprint.branch} into this branch and resolve the "
                 "conflicts; that is allowed.")
    return "\n".join(lines) + "\n"


def coder(task: dict[str, Any], sprint: Sprint, *, note: str | None = None,
          round_n: int = 1, setup_failure: str | None = None) -> str:
    data = load_tasks(sprint)
    setup = task.get("setup") or data.get("setup") or "(none)"
    test = task.get("test") or data.get("test") or "(none)"
    ran = "already run in this folder"
    if setup_failure:
        ran = "setup failed before you started; its last lines:\n" + "\n".join(
            setup_failure.splitlines()[-15:]) + "\n"
    return f"""You are the coder for task {task['id']} of the brain-mode sprint "{sprint.topic}".

Goal:
{str(task['goal']).strip()}

Acceptance checks (the auditor checks the change against these):
{_checks(task)}

Setup command: {setup}{f" ({ran})" if setup != "(none)" else ""}
Test command: {test}
{_retry(task, sprint, note, round_n)}
Rules:
- Work in this folder only. Write tests first where there is behaviour to test.
- Commit on the current branch when done; if your sandbox blocks git, leave the changes and
  the gate commits them. Do not push. Do not switch branches.
- Do not ask the operator anything; nobody is watching this run.
- `./mem memory propose` what you learn that a later run needs.
- End with a short report for the brain: what changed, what the tests say, what is left.
"""


def auditor(task: dict[str, Any], sprint: Sprint, diff_path: Path, gate_path: Path,
            folder: Path, *, harness: str | None = None) -> str:
    extra = ""
    if harness == "antigravity":  # one refused tool call ends its run with an empty reply
        extra = (f"- Read files with your file-reading tool, only under {sprint.workspace} and "
                 f"{folder}.\n- Do not run any command, not even `ls` or `./mem`: nobody can "
                 "approve it, and a refusal ends\n  your run without an answer.\n")
    return f"""You are the auditor for task {task['id']} of the brain-mode sprint "{sprint.topic}".

Goal:
{str(task['goal']).strip()}

Acceptance checks:
{_checks(task)}

The change: {diff_path}
The gate result (setup and tests, already run): {gate_path}
The coder's folder, to read the code in context: {folder}

Rules:
{extra}- Do not edit any file. Do not write Memory.
- The first line of your reply is exactly PASS or FAIL.
- Then give your reasons, each tied to an acceptance check by its words.
"""
