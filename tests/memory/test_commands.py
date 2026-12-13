"""./mem help: every workspace command, one line each, read from the commands' own parsers."""

from __future__ import annotations

from memory.commands import GROUPS, commands, render


def test_every_group_and_its_commands_are_listed() -> None:
    listed = commands()

    assert {group for group, _, _ in listed} == set(GROUPS)
    assert ("traces", "chart", "daily tokens and runs as one HTML page") in listed
    hot_set = next(text for group, name, text in listed if (group, name) == ("memory", "hot-set"))
    assert hot_set.startswith("print the run-start Memory injection block")
    assert "\n" not in hot_set and "  " not in hot_set


def test_render_groups_commands_under_their_group() -> None:
    page = render(commands())
    lines = page.splitlines()

    assert lines[0].startswith("./mem <group> <command>")
    chart = next(i for i, line in enumerate(lines) if line.split()[:1] == ["chart"])
    assert lines.index("traces") < chart
    assert lines[chart].split(maxsplit=1)[1] == "daily tokens and runs as one HTML page"
    assert "./mem <group> <command> --help" in page
