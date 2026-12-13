"""The whole Memory loop through the commands an agent is told to run.

0.2.2 fixed one arrow — the operator's word had no write command. This walks every
arrow of the Fact path so a command that exists but is never named, or is named
but does not exist, fails here rather than in an operator's workspace.
"""

from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path

import pytest
import yaml

from knowledge.__main__ import main as knowledge_main
from memory.__main__ import _parser
from memory.__main__ import main as memory_main
from skills.__main__ import main as skills_main

ROOT = Path(__file__).resolve().parents[2]

# Commands an operator or CI runs, not steps of the agent's loop.
NOT_TAUGHT = {"export-graph"}


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = memory_main(list(args))
    out = capsys.readouterr()
    return code, out.out, out.err


def _id(output: str) -> str:
    return re.search(r"^(?:remembered|proposed): (\S+) ", output, re.MULTILINE).group(1)  # type: ignore[union-attr]


def _hot(capsys: pytest.CaptureFixture[str], workspace: Path) -> dict:
    _, out, _ = _run(
        capsys, "hot-set", "--memory-dir", str(workspace / "memory"), "--format", "yaml"
    )
    return yaml.safe_load(out)


def _waiting(capsys: pytest.CaptureFixture[str], workspace: Path) -> list[str]:
    _, out, _ = _run(capsys, "review", "--workspace", str(workspace), "--format", "yaml")
    return [item["id"] for item in yaml.safe_load(out)]


def test_a_fact_travels_the_whole_loop(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = tmp_path
    (ws / "memory").mkdir()
    (ws / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    w = ["--workspace", str(ws)]

    # the operator says something: active at once, nothing to confirm
    _, out, _ = _run(
        capsys,
        "remember",
        "Length unit is mm.",
        "--said",
        "Length unit is mm.",
        "--fact-key",
        "unit",
        *w,
    )
    mm = _id(out)
    assert _waiting(capsys, ws) == []
    assert [f["id"] for f in _hot(capsys, ws)["facts"]] == [mm]

    # the agent infers something: waits, and stays out of the hot set
    _, out, _ = _run(capsys, "propose", "fact", "Client prefers PDF.", *w)
    pdf = _id(out)
    assert _waiting(capsys, ws) == [f"fact:{pdf}"]
    assert [f["id"] for f in _hot(capsys, ws)["facts"]] == [mm]

    # the operator says yes: now it is remembered
    _run(capsys, "review", "--confirm", f"fact:{pdf}", *w)
    assert {f["id"] for f in _hot(capsys, ws)["facts"]} == {mm, pdf}
    assert _waiting(capsys, ws) == []

    # the agent proposes a change to state; confirming replaces, without an overlap warning
    _, out, _ = _run(capsys, "propose", "fact", "Length unit is cm.", "--fact-key", "unit", *w)
    cm = _id(out)
    _, out, _ = _run(capsys, "review", "--confirm", f"fact:{cm}", *w)
    assert f"replaced:   fact:{mm}" in out
    hot = _hot(capsys, ws)
    assert {f["id"] for f in hot["facts"]} == {pdf, cm}
    assert not any("overlapping" in warning for warning in hot["warnings"])

    # the operator withdraws one
    code, out, _ = _run(capsys, "forget", f"fact:{pdf}", *w)
    assert code == 0 and "forgot: fact:" in out
    assert [f["id"] for f in _hot(capsys, ws)["facts"]] == [cm]

    # nothing was deleted, and the workspace is still healthy
    assert len(list((ws / "memory").glob("*.yaml"))) == 3
    assert memory_main(["lint", "--strict", *w]) == 0


def _verbs_from_help(main: object) -> set[str]:
    # These CLIs build their parser inside `main`; read the verbs back from --help.
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), pytest.raises(SystemExit):
        main(["--help"])  # type: ignore[operator]
    match = re.search(r"\{([a-z,-]+)\}", buffer.getvalue())
    assert match, "could not read the verbs from --help"
    return set(match.group(1).split(","))


@pytest.mark.parametrize(
    ("module", "verbs", "not_taught"),
    [
        ("memory", lambda: set(_parser()._subparsers._group_actions[0].choices), NOT_TAUGHT),  # type: ignore[union-attr]
        ("skills", lambda: _verbs_from_help(skills_main), set()),
        ("knowledge", lambda: _verbs_from_help(knowledge_main), set()),
    ],
)
def test_every_command_is_named_by_system_md_and_every_one_named_exists(
    module: str, verbs: object, not_taught: set[str]
) -> None:
    """The 0.2.2 bug, as a guard: a step of the loop the agent is never told to run."""
    system = (ROOT / "template" / "System.md").read_text(encoding="utf-8")
    named = set(re.findall(rf"\./mem {module} ([a-z][a-z-]*)", system))
    registered = verbs()  # type: ignore[operator]

    assert named <= registered, f"System.md names commands that do not exist: {named - registered}"
    assert registered - not_taught <= named, (
        f"commands System.md never tells the agent to run: {registered - not_taught - named}"
    )


def test_the_rest_of_the_loop_runs_through_commands_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Graph, Episode and Skill draft: each is written by a command and gated by review."""
    ws = tmp_path
    (ws / "memory").mkdir()
    (ws / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    w = ["--workspace", str(ws)]

    # the operator relates two things: active at once
    _run(capsys, "link", "Acme", "owns", "Riverside model", *w)
    assert _waiting(capsys, ws) == []

    # the agent notes something that happened, then makes a rule of it
    _, out, _ = _run(capsys, "propose", "episode", "Acme moved the deadline to March.", *w)
    episode = re.search(r"episode:(\S+) ", out).group(1)  # type: ignore[union-attr]
    _, out, _ = _run(
        capsys, "promote", episode, "Acme's deadline is in March.", "--fact-key", "deadline", *w
    )
    fact = _id(out)
    assert _waiting(capsys, ws) == [f"fact:{fact}", f"episode:{episode}"]
    _run(capsys, "review", "--confirm", f"fact:{fact}", f"episode:{episode}", *w)
    assert [f["id"] for f in _hot(capsys, ws)["facts"]] == [fact]

    # the agent drafts a procedure from a repeated task class
    procedure = ws / "procedure.md"
    procedure.write_text("# Update the deadline\n\n1. Ask.\n", encoding="utf-8")
    code = skills_main(
        ["draft", "--id", "update-deadline", "--description", "Use when a deadline changes.",
         "--runs", "run-1", "--procedure-file", str(procedure), *w]
    )
    assert code == 0
    assert "drafted: skill:update-deadline" in capsys.readouterr().out
    assert _waiting(capsys, ws) == ["skill:update-deadline"]
    _run(capsys, "review", "--confirm", "skill:update-deadline", *w)
    assert _waiting(capsys, ws) == []

    # the operator withdraws the relationship; nothing is deleted and the workspace stays healthy
    _run(capsys, "forget", "edge:acme--owns--riverside-model", *w)
    assert memory_main(["lint", "--strict", *w]) == 0
