"""Goal.md: what a workspace is for.

It replaced Role.md and plays the same part: the agent reads it before every task, and a
Skill's defaults yield to it. Role.md defaulted to "general", so a workspace could run for
weeks with no stated purpose; the goal is asked when the workspace is set up instead.
"""

from __future__ import annotations

from pathlib import Path

GOAL = "Goal.md"
ROLE = "Role.md"
NOT_SET = "(not set)"
"""The line `init` leaves when no goal was given; System tells the agent to ask for it."""

TEMPLATE = (
    "# Goal\n"
    "\n"
    "What this workspace is for, and the lens to work through it with: who the work is for,\n"
    "what it should produce, which standard rules when sources disagree. The agent reads it\n"
    "before every task. Keep it short: steps to follow belong in Skills.\n"
    "\n"
    f"{NOT_SET}\n"
)

OLD_TEMPLATE_ROLE = (
    "# Role\n"
    "\n"
    "Who the agent is for this workspace. Identity and lens only — not a step-by-step manual.\n"
    "\n"
    "**Default for new workspaces: general** (no specialty interview required).\n"
    "\n"
    "```text\n"
    "General project assistant for this workspace. No specialty lens.\n"
    "Follow System and Layer 1 builtins. Do not interview to define a specialty Role unless "
    "the operator asks.\n"
    "```\n"
    "\n"
    "Replace the block above only when the operator wants a specialty lens (who they are, what "
    "work, authority order if standards conflict). Keep it identity/lens — not a procedure "
    "manual (procedures → Skills after confirm).\n"
)
"""Role.md exactly as every `init` before #106 wrote it: one left like this held no choice."""


def is_set(workspace: Path) -> bool:
    """True when Goal.md exists and says something other than `(not set)`."""
    try:
        text = (workspace / GOAL).read_text(encoding="utf-8")
    except OSError:
        return False
    return not any(line.strip() == NOT_SET for line in text.splitlines())


def write_goal(workspace: Path, goal: str) -> None:
    """Put the operator's goal in place of `(not set)`, or start Goal.md with it."""
    path = workspace / GOAL
    text = path.read_text(encoding="utf-8") if path.is_file() else TEMPLATE
    lines = text.splitlines()
    if NOT_SET in (line.strip() for line in lines):
        lines = [goal.strip() if line.strip() == NOT_SET else line for line in lines]
    else:
        lines = [*lines, "", goal.strip()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def migrate_role(workspace: Path) -> str | None:
    """Role.md becomes Goal.md on upgrade; the line to tell the operator, or None.

    A Role.md still as `init` wrote it held no choice, so it gives way to an unset Goal.md
    and the agent asks. One the operator wrote is moved whole, its heading renamed: the
    operator said Goal.md is to have the same effect.
    """
    role, goal = workspace / ROLE, workspace / GOAL
    if not role.is_file():
        return None
    if goal.exists():
        return (
            f"{ROLE} is no longer read, {GOAL} is: move what you still want into {GOAL}, "
            f"then delete {ROLE}"
        )
    text = role.read_text(encoding="utf-8")
    if text.replace("\r\n", "\n") == OLD_TEMPLATE_ROLE:
        goal.write_text(TEMPLATE, encoding="utf-8")
        role.unlink()
        return (
            f"{ROLE} was the untouched default, so it is now {GOAL}, not set yet: "
            "the agent asks for the goal before its first task"
        )
    head, newline, rest = text.partition("\n")
    if head.strip() == "# Role":
        text = "# Goal" + newline + rest
    goal.write_text(text, encoding="utf-8")
    role.unlink()
    return f"{ROLE} is now {GOAL}, your text kept as it was"
