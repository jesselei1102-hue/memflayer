"""CLI: python -m traces list | show <run id prefix> | summary | chart.

Run from the workspace root (`./mem traces …`). It reads `memory/traces/` and never
writes a Trace; `chart` writes one HTML page under `work/`. Filling `usage` into old
Traces is the operator's `memflayer backfill-usage`.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from traces.chart import chart_days, render_chart_html
from traces.view import (
    list_rows,
    load_traces,
    render_list,
    render_show,
    render_summary,
    show_data,
    summary_data,
    turns_not_counted,
)


def main(argv: list[str] | None = None, *, workspace: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="a0 traces")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="recent runs, newest first")
    listing.add_argument("--last", type=int, default=20)
    listing.add_argument("--since", type=date.fromisoformat, help="YYYY-MM-DD")
    listing.add_argument(
        "--harness", choices=("codex", "claude", "cursor", "antigravity", "devin")
    )
    show = sub.add_parser("show", help="one run in full")
    show.add_argument("run_id", help="the run id, or the start of it")
    summary = sub.add_parser("summary", help="runs, tokens and quota over a period")
    summary.add_argument("--days", type=int, default=7)
    for command in (listing, show, summary):
        command.add_argument("--format", choices=("text", "yaml"), default="text")
    chart = sub.add_parser("chart", help="daily tokens and runs as one HTML page")
    chart.add_argument("--days", type=int, default=30)
    chart.add_argument("--out", type=Path, default=Path("work") / "traces" / "usage.html")
    args = parser.parse_args(argv)

    root = workspace or Path(".")
    traces, skipped = load_traces(root / "memory" / "traces")

    if args.command == "list":
        if args.format == "yaml":
            rows = list_rows(traces, last=args.last, since=args.since, harness=args.harness)
            return _yaml(rows)
        text = render_list(
            traces, last=args.last, since=args.since, harness=args.harness, skipped=skipped
        )
        sys.stdout.write(text)
        return 0

    if args.command == "show":
        matches = [trace for trace in traces if str(trace["run_id"]).startswith(args.run_id)]
        if not matches:
            sys.stderr.write(f"no Trace whose run id starts with {args.run_id}\n")
            return 1
        if len(matches) > 1:
            ids = "\n".join(f"  {trace['run_id']}" for trace in matches)
            sys.stderr.write(f"{len(matches)} Traces start with {args.run_id}:\n{ids}\n")
            return 2
        if args.format == "yaml":
            return _yaml(show_data(matches[0]))
        sys.stdout.write(render_show(matches[0]))
        return 0

    now = datetime.now(UTC)
    not_counted = turns_not_counted(traces, _journal_turns(root), days=args.days, now=now)
    if args.command == "chart":
        rows = chart_days(traces, days=args.days, now=now)
        out = args.out if args.out.is_absolute() else root / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        page = render_chart_html(rows, title="Daily tokens & runs", not_counted=not_counted)
        out.write_text(page, encoding="utf-8")
        sys.stdout.write(f"→ wrote {args.out.as_posix()}\n")
        return 0
    if args.format == "yaml":
        return _yaml(
            summary_data(
                traces, days=args.days, now=now, skipped=skipped, not_counted=not_counted
            )
        )
    sys.stdout.write(
        render_summary(traces, days=args.days, now=now, skipped=skipped, not_counted=not_counted)
    )
    return 0


def _journal_turns(root: Path) -> list[tuple[str, float]]:
    """(turn id, when) of every turn in the Journal; none when it cannot be read."""
    try:
        from journal.store import sessions

        return [(turn.id, turn.at) for session in sessions(root) for turn in session.turns]
    except (OSError, ValueError):
        return []


def _yaml(data: Any) -> int:
    sys.stdout.write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
