"""`./mem help`: every workspace command, one line each.

The list is read from each group's own parser, so a command added there shows here
with no second copy to keep in step.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Callable, Sequence
from typing import Any

GROUPS = ("memory", "knowledge", "skills", "traces", "journal")


class _ParserCaughtError(Exception):
    def __init__(self, parser: argparse.ArgumentParser) -> None:
        super().__init__()
        self.parser = parser


def commands() -> list[tuple[str, str, str]]:
    """(group, command, one-line help) for every command, in each parser's order."""
    rows: list[tuple[str, str, str]] = []
    for group in GROUPS:
        parser = _parser_of(importlib.import_module(f"{group}.__main__").main)
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for choice in action._choices_actions:
                    rows.append((group, choice.dest, " ".join(str(choice.help or "").split())))
    return rows


def render(rows: Sequence[tuple[str, str, str]]) -> str:
    width = max((len(name) for _, name, _ in rows), default=0)
    lines = ["./mem <group> <command> [args...]", ""]
    current = ""
    for group, name, text in rows:
        if group != current:
            if current:
                lines.append("")
            lines.append(group)
            current = group
        lines.append(f"  {name.ljust(width)}  {text}".rstrip())
    lines += ["", "Details: ./mem <group> <command> --help    Python and folder: ./mem --which"]
    return "\n".join(lines) + "\n"


def _parser_of(main: Callable[[list[str]], Any]) -> argparse.ArgumentParser:
    """The parser a CLI builds, caught as it is about to parse, before anything runs."""
    original = argparse.ArgumentParser.parse_args

    def capture(self: argparse.ArgumentParser, *args: Any, **kwargs: Any) -> Any:
        raise _ParserCaughtError(self)

    argparse.ArgumentParser.parse_args = capture  # type: ignore[method-assign]
    try:
        main(["--help"])
    except _ParserCaughtError as caught:
        return caught.parser
    finally:
        argparse.ArgumentParser.parse_args = original  # type: ignore[method-assign]
    raise RuntimeError(f"{main.__module__} did not parse its arguments")


if __name__ == "__main__":
    sys.stdout.write(render(commands()))
