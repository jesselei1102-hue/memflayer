"""CLI: python -m brain <command>. Run from the workspace root (`./mem brain …`).

The brain (one agent, guided by skills/builtin/brain.md) runs these commands; workers never do.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from brain.git import GitError
from brain.sprint import SprintError, start_sprint


def main(argv: list[str] | None = None, *, workspace: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mem brain")
    sub = parser.add_subparsers(dest="command", required=True)
    begin = sub.add_parser("start-sprint", help="sprint branch, sprint worktree, sprint folder")
    begin.add_argument("topic")
    begin.add_argument("--target", type=Path, help="the git repo to change (default: here)")
    args = parser.parse_args(argv)
    here = (workspace or Path(".")).resolve()

    try:
        if args.command == "start-sprint":
            sprint = start_sprint(here, args.topic, args.target)
            sys.stdout.write(
                f"sprint folder: {sprint.folder}\n"
                f"sprint branch: {sprint.branch} (worktree {sprint.sprint_tree})\n"
                f"next: write plan.md and tasks.yaml there, then ask the operator for a yes\n"
            )
            return 0
    except (SprintError, GitError, ValueError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
