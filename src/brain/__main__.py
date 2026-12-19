"""CLI: python -m brain <command>. Run from the workspace root (`./mem brain …`).

The brain (one agent, guided by skills/builtin/brain.md) runs these commands; workers never do.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from brain.git import GitError
from brain.roster import format_roster, roster
from brain.gate import gate
from brain.sprint import SprintError, current_sprint, start_sprint


def main(argv: list[str] | None = None, *, workspace: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mem brain")
    sub = parser.add_subparsers(dest="command", required=True)
    begin = sub.add_parser("start-sprint", help="sprint branch, sprint worktree, sprint folder")
    begin.add_argument("topic")
    begin.add_argument("--target", type=Path, help="the git repo to change (default: here)")
    sub.add_parser("roster", help="which harnesses can take workers: wired, installed, logged in")
    check = sub.add_parser("gate", help="run setup and tests in the task's coder folder")
    check.add_argument("task")
    for command in (check,):
        command.add_argument("--sprint", help="the sprint's topic (default: the newest sprint)")
    args = parser.parse_args(argv)
    here = (workspace or Path(".")).resolve()

    try:
        if args.command == "start-sprint":
            sprint = start_sprint(here, args.topic, args.target)
            sys.stdout.write(
                f"sprint folder: {sprint.folder}\n"
                f"sprint branch: {sprint.branch} (worktree {sprint.sprint_tree})\n"
                f"roster:\n{format_roster(roster(here))}"
                f"next: write plan.md and tasks.yaml there, then ask the operator for a yes\n"
            )
            return 0
        if args.command == "gate":
            sprint = current_sprint(here, args.sprint)
            result = gate(sprint, args.task)
            verdict = "passed" if result.passed else f"FAILED at {result.step}"
            sys.stdout.write(f"gate {args.task}: {verdict}\n{result.output_tail}\n")
            return 0 if result.passed else 1
        if args.command == "roster":
            sys.stdout.write(format_roster(roster(here)))
            return 0
    except (SprintError, GitError, ValueError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
