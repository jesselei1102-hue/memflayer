"""CLI: python -m journal list | show <session>.

Run from the workspace root (`./mem journal …`). It reads `memory/journal/`; nothing here
writes. The hooks write the Journal.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from journal.relay import ago, before_line, sender, session_before, tool_summary
from journal.store import Session, sessions
from traces.normalize import words_typed


def main(argv: list[str] | None = None, *, workspace: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="a0 journal")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="sessions of every agent, most recent first")
    listing.add_argument("--last", type=int, default=20)
    show = sub.add_parser("show", help="one session's turns, as recorded")
    show.add_argument("session", help="the session id, or the start of it")
    show.add_argument("--last", type=int, help="only the last N turns")
    for command in (listing, show):
        command.add_argument("--format", choices=("text", "yaml"), default="text")
    args = parser.parse_args(argv)

    found = sessions(workspace or Path("."))
    now = time.time()
    if args.command == "list":
        chosen = found[: args.last]
        if args.format == "yaml":
            return _yaml([_row(session, now) for session in chosen])
        if not chosen:
            sys.stdout.write("no sessions in memory/journal/ yet\n")
            return 0
        for session in chosen:
            row = _row(session, now)
            state = (
                "error" if row["errored"] else "finished" if row["finished"] else "unfinished"
            )
            sys.stdout.write(
                f"{row['session']}  {row['harness']:<7} {row['ago']:<12} "
                f"{row['turns']:>3} {'turn ' if row['turns'] == 1 else 'turns'}  "
                f"{state:<10}  {row['first_words']}\n"
            )
        return 0

    matches = [s for s in found if s.id.startswith(args.session)]
    if not matches:
        sys.stderr.write(f"no session whose id starts with {args.session}\n")
        return 1
    if len(matches) > 1:
        ids = "\n".join(f"  {session.id}" for session in matches)
        sys.stderr.write(f"{len(matches)} sessions start with {args.session}:\n{ids}\n")
        return 2
    session = matches[0]
    numbered = list(enumerate(session.turns, start=1))
    if args.last:
        numbered = numbered[-args.last :]
    if args.format == "yaml":
        before = session_before(session, found)
        return _yaml(
            {
                **_row(session, now),
                "before": None if before is None else before.id,
                "turns": [
                    {
                        "number": number,
                        "said": turn.said,
                        "from": "operator" if turn.by_operator else "automatic",
                        "reply": turn.reply,
                        "finished": turn.finished,
                        "model": turn.model,
                        "tools": [
                            {"kind": tool.kind, "target": tool.target, "error": tool.error}
                            for tool in turn.tools
                        ],
                        "transcript": turn.transcript,
                    }
                    for number, turn in numbered
                ],
            }
        )
    sys.stdout.write(_render_show(session, numbered, now, before_line(session, found, now)))
    return 0


def _row(session: Session, now: float) -> dict[str, Any]:
    opened = next((turn for turn in session.turns if turn.by_operator), session.turns[0])
    # What the operator typed: the Codex app wraps it in selection, file and annotation blocks.
    first = " ".join((words_typed(opened.said) or opened.said).split())
    return {
        "session": session.id,
        "harness": session.harness,
        "ago": ago(now - session.last_at),
        "turns": len(session.turns),
        "finished": session.finished,
        "errored": session.errored,
        "first_words": first[:60] + ("…" if len(first) > 60 else ""),
    }


def _render_show(session: Session, numbered: list[Any], now: float, before: str) -> str:
    state = "error" if session.errored else "finished" if session.finished else "unfinished"
    lines = [
        f"# {session.id} — {session.harness}, {ago(now - session.last_at)}, {state}",
        f"{len(session.turns)} {'turn' if len(session.turns) == 1 else 'turns'}",
    ]
    if before:
        lines.append(before)
    for number, turn in numbered:
        lines.extend(["", f"[{number}] {sender(turn)}: {turn.said}"])
        if turn.tools:
            lines.append(f"     tools: {tool_summary(turn)}")
        if turn.reply:
            lines.append(f"     {turn.harness}: {turn.reply}")
        elif not turn.finished:
            lines.append(f"     {turn.harness}: (did not finish)")
    if session.turns and session.turns[-1].transcript:
        lines.extend(
            [
                "",
                f"Raw transcript (large; read only if this is not enough): "
                f"{session.turns[-1].transcript}",
            ]
        )
    return "\n".join(lines) + "\n"


def _yaml(data: Any) -> int:
    sys.stdout.write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
