"""memflayer init DEST | setup [DIR] | materialize [DIR] | preflight [DIR] | sync-template
| backfill-usage DIR

Installed, the command is `memflayer`; in a checkout, `PYTHONPATH=src python -m adapter`.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import yaml

from adapter.antigravity import materialize_antigravity
from adapter.claude import materialize_claude
from adapter.codex import materialize_codex, write_agents_md
from adapter.cursor import materialize_cursor
from adapter.qoder import materialize_qoder
from adapter.framework import FRAMEWORK_ROOT
from adapter.goal import GOAL, ROLE, migrate_role, write_goal
from adapter.goal import is_set as goal_is_set
from adapter.init import HOOKED, RULES_ONLY, init_workspace
from adapter.operator_files import BLOCK_FILES, RefusedError, harness_problems, path_problem
from adapter.preflight import run_preflight
from adapter.vendor import (
    LAUNCHERS,
    STAMP_NAME,
    ConventionPlan,
    UpgradeDecision,
    apply_conventions,
    apply_upgrade,
    plan_conventions,
    plan_upgrade,
    read_stamp,
    runtime_conflicts,
    sync_template,
)
from traces.backfill import backfill_usage

_RULES_ONLY_HELP = (
    f"{RULES_ONLY}: any other agent that reads AGENTS.md, rules only, sessions not recorded"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="memflayer")
    sub = parser.add_subparsers(dest="command", required=True)

    init_p = sub.add_parser("init", help="copy the portable template and materialize harness files")
    init_p.add_argument("dest", type=Path)
    init_p.add_argument(
        "--harness",
        choices=(*HOOKED, RULES_ONLY),
        default="cursor",
        help=f"which harness adapter to materialize (default: cursor); {_RULES_ONLY_HELP}",
    )
    init_p.add_argument(
        "--goal",
        help="what this workspace is for, written into Goal.md (asked when omitted at a terminal)",
    )

    mat = sub.add_parser(
        "materialize",
        help="write harness artifacts from System.md, keep the runtime current, then preflight",
    )
    mat.add_argument("workspace", nargs="?", type=Path, default=Path("."))
    mat.add_argument(
        "--harness",
        choices=(*HOOKED, RULES_ONLY, "all"),
        default="cursor",
        help=f"which harness adapter to run (default: cursor); {_RULES_ONLY_HELP}",
    )
    mat.add_argument(
        "--force",
        action="store_true",
        help="overwrite a vendored runtime or framework file that was edited in place",
    )
    mat.add_argument("--strict", action="store_true", help="treat preflight warnings as failures")

    setup = sub.add_parser(
        "setup",
        help="make a folder a workspace, or bring one up to date: init or materialize, as fits",
    )
    setup.add_argument("workspace", nargs="?", type=Path, default=Path("."))
    setup.add_argument(
        "--harness", choices=(*HOOKED, RULES_ONLY), required=True, help=_RULES_ONLY_HELP
    )
    setup.add_argument("--goal", help="what this workspace is for, written into Goal.md")

    pre = sub.add_parser("preflight", help="check that a workspace can actually run")
    pre.add_argument("workspace", nargs="?", type=Path, default=Path("."))
    pre.add_argument("--strict", action="store_true", help="treat warnings as failures")

    sync = sub.add_parser(
        "sync-template",
        help="regenerate template/src from the framework's own src/",
    )
    sync.add_argument("framework", nargs="?", type=Path, default=Path("."))

    back = sub.add_parser(
        "backfill-usage",
        help="add token usage to Traces written before it was recorded (operator-run, once)",
    )
    back.add_argument("workspace", type=Path)
    back.add_argument(
        "--dry-run", action="store_true", help="report what would change, write nothing"
    )
    back.add_argument("--codex-sessions", type=Path, default=Path.home() / ".codex" / "sessions")
    back.add_argument("--claude-projects", type=Path, default=Path.home() / ".claude" / "projects")

    args = parser.parse_args(argv)

    if args.command == "backfill-usage":
        if not (args.workspace / "memory" / "traces").is_dir():
            where = args.workspace
            sys.stderr.write(f"memflayer: no memory/traces in {where}; is it a workspace?\n")
            return 2
        backfilled = backfill_usage(
            args.workspace.resolve(),
            codex_sessions=args.codex_sessions,
            claude_projects=args.claude_projects,
            dry_run=args.dry_run,
        )
        sys.stdout.write("".join(f"{line}\n" for line in backfilled.lines()))
        return 0

    if args.command == "sync-template":
        written = sync_template(args.framework.resolve())
        sys.stdout.write(f"synced template/src: {', '.join(written)}\n")
        return 0

    if args.command == "setup":
        # The plugin's one command: the agent need not know which of the two fits.
        folder = str(args.workspace)
        if _is_workspace(args.workspace.resolve()):
            # After the upgrade, so a Role.md becomes Goal.md before the goal is written.
            code = main(["materialize", folder, "--harness", args.harness])
            if code == 0 and args.goal and not goal_is_set(args.workspace):
                write_goal(args.workspace, args.goal)
                sys.stdout.write(f"goal: written to {GOAL}\n")
            return code
        given = ["--goal", args.goal] if args.goal else []
        return main(["init", folder, "--harness", args.harness, *given])

    if args.command == "init":
        # Checked here, not at the first agent run: the workspace's hooks use this
        # machine's Python, which an installed `memflayer` does not bring PyYAML to.
        existing = [name for name in BLOCK_FILES if (args.dest / name).is_file()]
        before = {name: (args.dest / name).read_bytes() for name in existing}
        goal = args.goal if args.goal is not None else _ask_goal()
        try:
            init_workspace(args.dest, harness=args.harness, goal=goal)
        except RefusedError as exc:
            _say_refused(
                f"init into {args.dest}",
                exc.problems,
                "move or rename these, or init into a folder of its own",
            )
            return 1
        except FileExistsError as exc:
            _say_refused(
                f"init into {args.dest}",
                [f"{exc}: this is a workspace already"],
                f"to refresh it: memflayer materialize {args.dest} --harness {args.harness}",
            )
            return 1
        if args.harness == RULES_ONLY:
            _say_rules_only()
        added = [name for name in existing if (args.dest / name).read_bytes() != before[name]]
        if added:
            names = ", ".join(added)
            sys.stdout.write(f"added a memflayer block, kept your text: {names}\n")
        if not goal_is_set(args.dest):
            sys.stdout.write(
                f"goal: not set; the agent asks for it before its first task ({GOAL})\n"
            )
        report = run_preflight(args.dest.resolve(), framework_root=FRAMEWORK_ROOT)
        sys.stdout.write(report.render())
        return 1 if report.failed else 0

    if args.command == "preflight":
        report = run_preflight(
            args.workspace.resolve(), framework_root=FRAMEWORK_ROOT, strict=args.strict
        )
        sys.stdout.write(report.render())
        return 1 if report.failed else 0

    workspace = args.workspace.resolve()
    harnesses = HOOKED if args.harness == "all" else (args.harness,)
    if not _is_workspace(workspace):
        _say_refused(
            f"materialize {workspace}",
            ["it is not a memflayer workspace"],
            f"to make it one: memflayer init {workspace} --harness {harnesses[0]}",
        )
        return 1

    # Every refusal comes before the first write, so a refused upgrade changes nothing.
    problems = harness_problems(workspace, harnesses)
    problems.extend(runtime_conflicts(workspace))
    decision = plan_upgrade(workspace, framework_root=FRAMEWORK_ROOT)
    plan = plan_conventions(workspace, framework_root=FRAMEWORK_ROOT)
    owned = (*plan.writes, *plan.edited, *LAUNCHERS, f"src/{STAMP_NAME}")
    problems.extend(
        problem
        for name in owned
        if not name.endswith(".gitkeep") and (problem := path_problem(workspace, name))
    )
    if problems:
        _say_refused(
            f"materialize {workspace}",
            list(dict.fromkeys(problems)),
            "fix or move these, then run it again",
        )
        return 1
    if not args.force and not _may_upgrade(decision, plan):
        return 1

    # A file from before blocks is recognised by the System it was generated from, so it
    # gets its block before that System is replaced; the operator's lines stay outside.
    _refresh_instructions(workspace)
    _upgrade_runtime(workspace, decision, force=args.force)
    _upgrade_conventions(workspace, plan, force=args.force)
    if moved := migrate_role(workspace):
        sys.stdout.write(f"goal: {moved}\n")
    if "cursor" in harnesses:
        materialize_cursor(workspace)
    if "codex" in harnesses:
        materialize_codex(workspace)
    if "claude" in harnesses:
        materialize_claude(workspace)
    if "antigravity" in harnesses:
        materialize_antigravity(workspace)
    if "qoder" in harnesses:
        materialize_qoder(workspace)
    if RULES_ONLY in harnesses:
        write_agents_md(workspace)
        _say_rules_only()
    _refresh_instructions(workspace)
    report = run_preflight(workspace, framework_root=FRAMEWORK_ROOT, strict=args.strict)
    sys.stdout.write(report.render())
    return 1 if report.failed else 0


def _say_rules_only() -> None:
    sys.stdout.write(
        "rules only: an agent that reads AGENTS.md gets the Goal, Memory and Skills; "
        "its sessions are not recorded, so no Trace, Journal or relay comes from it\n"
    )


def _is_workspace(folder: Path) -> bool:
    """Stamped by init, or from before stamps: a System, a Goal (or Role) and a Memory.

    `materialize` installed into any folder, over the project's own files.
    """
    named = any((folder / name).is_file() for name in (GOAL, ROLE))
    files = named and (folder / "System.md").is_file()
    if files and (folder / "memory").is_dir():
        return True
    try:
        return "tree_hash" in (read_stamp(folder) or {})
    except (OSError, ValueError, yaml.YAMLError):
        return False


def _ask_goal() -> str | None:
    """The workspace's goal, asked when `init` runs at a terminal; None when not.

    Both ends must be a terminal: an agent's shell or a script captures the output, and
    waiting on a prompt nobody sees would hang it.
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        answer = input("What is this workspace for? (Enter to leave it for the agent to ask) ")
    except EOFError:
        return None
    return answer.strip() or None


def _say_refused(what: str, problems: Sequence[str], then: str) -> None:
    sys.stderr.write(f"refusing to {what}; nothing was written:\n")
    for problem in problems:
        sys.stderr.write(f"  {problem}\n")
    sys.stderr.write(f"{then}\n")


def _refresh_instructions(workspace: Path) -> None:
    """Rewrite the rules file already here, not only for the harness named.

    A workspace wired for Codex and Cursor, upgraded with `--harness codex`, kept the old
    rules in Cursor's file until someone ran materialize for Cursor too.
    """
    if (workspace / "System.md").is_file() and (workspace / "AGENTS.md").is_file():
        write_agents_md(workspace)


def _may_upgrade(decision: UpgradeDecision, plan: ConventionPlan) -> bool:
    """False when the operator's edits are in the way; `--force` replaces them."""
    if decision.blocks:
        sys.stderr.write(f"refusing to overwrite the vendored runtime: {decision.detail}\n")
        for name in decision.changed_files[:10]:
            sys.stderr.write(f"  differs from framework: src/{name}\n")
        if len(decision.changed_files) > 10:
            sys.stderr.write(f"  … and {len(decision.changed_files) - 10} more\n")
        sys.stderr.write("re-run with --force to replace it\n")
        return False
    if plan.edited:
        sys.stderr.write("refusing to overwrite framework files edited in this workspace:\n")
        for name in plan.edited:
            sys.stderr.write(f"  {name} (compare with {FRAMEWORK_ROOT / 'template' / name})\n")
        sys.stderr.write(
            "move what you changed into Goal.md or Memory, or re-run with --force to "
            "replace them with the framework's copy\n"
        )
        return False
    return True


def _upgrade_runtime(workspace: Path, decision: UpgradeDecision, *, force: bool) -> None:
    """Keep the workspace's vendored runtime current."""
    if decision.action in {"install", "upgrade"} or (decision.blocks and force):
        apply_upgrade(workspace, framework_root=FRAMEWORK_ROOT)
        sys.stdout.write(f"vendored runtime: {decision.action} ({decision.detail})\n")


def _upgrade_conventions(workspace: Path, plan: ConventionPlan, *, force: bool) -> None:
    """Bring System.md and the other framework-owned files forward.

    Runs before the harness files are written, since they are generated from System.md:
    an upgrade that skipped it re-emitted the old rules into fresh harness files.
    """
    written = apply_conventions(workspace, framework_root=FRAMEWORK_ROOT, plan=plan, force=force)
    if written:
        sys.stdout.write(f"framework files: {', '.join(written)}\n")


if __name__ == "__main__":
    sys.exit(main())
