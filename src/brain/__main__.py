"""CLI: python -m brain <command>. Run from the workspace root (`./mem brain …`).

The brain (one agent, guided by skills/builtin/brain.md) runs these commands; workers never do.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from brain.board import run_board
from brain.board_data import resolve_board_sprint
from brain.folders import NotWiredError, codex_needs
from brain.gate import gate
from brain.git import GitError
from brain.harnesses import HARNESSES
from brain.merge import MergeRefusedError, merge
from brain.roster import format_roster, roster
from brain.runner import DEFAULT_LIMIT_MIN
from brain.sprint import SprintError, current_sprint, find_task, start_sprint
from brain.start import StartRefusedError, start
from brain.status import result, status, stop, wait
from brain.tryout import not_tried, try_auditors


def main(argv: list[str] | None = None, *, workspace: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mem brain")
    sub = parser.add_subparsers(dest="command", required=True)
    begin = sub.add_parser("start-sprint", help="sprint branch, sprint worktree, sprint folder")
    begin.add_argument("topic")
    begin.add_argument("--target", type=Path, help="the git repo to change (default: here)")
    sub.add_parser("roster", help="which harnesses can take workers: wired, installed, logged in")
    tryout = sub.add_parser(
        "try-auditors", help="each auditor checks a tiny example: one short run each")
    check = sub.add_parser("gate", help="run setup and tests in the task's coder folder")
    check.add_argument("task")
    go = sub.add_parser("start", help="send a task to a coder or an auditor, in the background")
    go.add_argument("task")
    go.add_argument("--role", choices=("coder", "auditor"), required=True)
    go.add_argument("--harness", choices=HARNESSES, help="default: the task's coder or auditor")
    go.add_argument("--model", help="model id for this run (default: task/sprint models or CLI)")
    go.add_argument("--force", action="store_true", help="send a hard case to a worker again")
    go.add_argument("--note", help="what the coder must fix this round (gate, audit, conflict)")
    go.add_argument("--time-limit", type=float, default=DEFAULT_LIMIT_MIN, help="minutes")
    follow = sub.add_parser("wait", help="wait for a run to end, then act: gate, verdict")
    follow.add_argument("--timeout", type=float, default=240, help="seconds (default 240)")
    overview = sub.add_parser("status", help="tasks, runs, and tokens per harness")
    board_cmd = sub.add_parser("board", help="read-only software factory board and agent tree")
    board_cmd.add_argument("--agents", action="store_true", help="open the agent tree first")
    board_cmd.add_argument("--light", action="store_true", help="use light theme")
    board_cmd.add_argument("--still", action="store_true", help="disable sprite animation")
    board_cmd.add_argument(
        "--dump", action="store_true", help="print one plain-text frame and exit"
    )
    board_cmd.add_argument("--cols", type=int, default=120, help="columns for --dump")
    board_cmd.add_argument("--rows", type=int, default=36, help="rows for --dump")
    board_cmd.add_argument(
        "--refresh", type=float, default=2.0, help="seconds between disk reloads (default 2.0)"
    )
    show = sub.add_parser("result", help="a task's last coder reply, gate result and audit")
    show.add_argument("task")
    halt = sub.add_parser("stop", help="stop the live runs of a task, or of the sprint")
    halt.add_argument("task", nargs="?")
    join = sub.add_parser("merge", help="merge a task that passed into the sprint branch")
    join.add_argument("task")
    for command in (tryout, check, go, follow, overview, board_cmd, show, halt, join):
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
                f"next: write plan.md and tasks.yaml there (confirm models with the operator), "
                f"then ask for a yes; after it, `./mem brain try-auditors` before the first start\n"
            )
            return 0
        if args.command == "try-auditors":
            ready, lines = try_auditors(current_sprint(here, args.sprint))
            sys.stdout.write("\n".join(lines or ["tasks.yaml has no tasks yet"]) + "\n")
            return 0 if ready else 1
        if args.command == "gate":
            sprint = current_sprint(here, args.sprint)
            checked = gate(sprint, args.task)
            verdict = "passed" if checked.passed else f"FAILED at {checked.step}"
            sys.stdout.write(f"gate {args.task}: {verdict}\n{checked.output_tail}\n")
            return 0 if checked.passed else 1
        if args.command == "start":
            sprint = current_sprint(here, args.sprint)
            if args.role == "coder" and (warning := not_tried(
                    sprint, find_task(sprint, args.task))):
                sys.stdout.write(f"warning: {warning}\n")
            run = start(sprint, args.task, args.role, harness=args.harness, model=args.model,
                        force=args.force, note=args.note, time_limit_min=args.time_limit)
            sys.stdout.write(f"started {run}; follow it with `./mem brain wait`\n")
            for folder, missing in codex_needs(sprint.brain_root).items():
                sys.stdout.write(
                    f"warning: Codex needs {' and '.join(missing)} for {folder}; until the "
                    f"operator runs `codex` there, trusts it and approves /hooks, Codex "
                    f"workers record nothing in the Journal\n")
            return 0
        if args.command == "wait":
            lines = wait(current_sprint(here, args.sprint), timeout_s=args.timeout)
            sys.stdout.write("\n".join(lines) + "\n")
            return 0
        if args.command == "status":
            sys.stdout.write(status(current_sprint(here, args.sprint)))
            return 0
        if args.command == "board":
            return run_board(
                resolve_board_sprint(here, args.sprint),
                light=args.light,
                still=args.still,
                dump=args.dump,
                agents=args.agents,
                cols=args.cols,
                rows=args.rows,
                refresh_s=args.refresh,
            )
        if args.command == "result":
            sys.stdout.write(result(current_sprint(here, args.sprint), args.task))
            return 0
        if args.command == "stop":
            stopped = stop(current_sprint(here, args.sprint), args.task)
            sys.stdout.write(f"stopped: {', '.join(stopped)}\n" if stopped else "nothing to stop\n")
            return 0
        if args.command == "merge":
            outcome, note = merge(current_sprint(here, args.sprint), args.task)
            sys.stdout.write(note + "\n")
            return 0 if outcome == "merged" else 1
        if args.command == "roster":
            sys.stdout.write(format_roster(roster(here)))
            return 0
    except (
        SprintError, GitError, StartRefusedError, NotWiredError, MergeRefusedError, ValueError
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
