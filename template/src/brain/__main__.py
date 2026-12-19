"""CLI: python -m brain <command>. Run from the workspace root (`./mem brain …`).

The brain (one agent, guided by skills/builtin/brain.md) runs these commands; workers never do.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from brain.git import GitError
from brain.roster import format_roster, roster
from brain.folders import NotWired
from brain.gate import gate
from brain.harnesses import HARNESSES
from brain.runner import DEFAULT_LIMIT_MIN
from brain.start import StartRefused, start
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
    go = sub.add_parser("start", help="send a task to a coder or an auditor, in the background")
    go.add_argument("task")
    go.add_argument("--role", choices=("coder", "auditor"), required=True)
    go.add_argument("--harness", choices=HARNESSES, help="default: the task's coder or auditor")
    go.add_argument("--force", action="store_true", help="send a hard case to a worker again")
    go.add_argument("--time-limit", type=float, default=DEFAULT_LIMIT_MIN, help="minutes")
    for command in (check, go):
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
        if args.command == "start":
            sprint = current_sprint(here, args.sprint)
            run = start(sprint, args.task, args.role, harness=args.harness, force=args.force,
                        time_limit_min=args.time_limit)
            sys.stdout.write(f"started {run}; follow it with `./mem brain wait`\n")
            return 0
        if args.command == "roster":
            sys.stdout.write(format_roster(roster(here)))
            return 0
    except (SprintError, GitError, StartRefused, NotWired, ValueError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
