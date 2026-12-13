"""Commands are spelled with the interpreter this host has.

macOS ships no `python`. An instruction file that says `python -m memory
hot-set` makes an agent fail its first command and fall back, silently, to
reading memory/ by hand.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

import memory.host as host
from adapter.init import init_workspace
from memory.host import command, render

ROOT = Path(__file__).resolve().parents[2]


def test_render_spells_commands_with_the_given_interpreter() -> None:
    text = "run `PYTHONPATH=src python -m memory hot-set` then (python -m adapter preflight)"

    out = render(text, exe="python3")

    assert "PYTHONPATH=src python3 -m memory hot-set" in out
    assert "(python3 -m adapter preflight)" in out


def test_render_leaves_other_uses_of_the_word_alone() -> None:
    text = "PYTHONPATH, cpython -m x, /usr/bin/python -m y, a python library"

    assert render(text, exe="python3") == text


def test_interpreter_falls_back_to_python_without_python3(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host.shutil, "which", lambda name: None)

    assert host.interpreter() == "python"
    assert command("knowledge list") == "./mem knowledge list"


def test_framework_commands_name_the_installed_command() -> None:
    """`python -m adapter` ran only inside a checkout; `memflayer` runs from anywhere."""
    assert command("adapter preflight") == "memflayer preflight"
    assert command("adapter materialize --force") == "memflayer materialize --force"


def _fake_stub(tmp_path: Path) -> Path:
    """A `python3` that is on PATH but runs no Python, like the Windows Store alias.

    Windows ships `python3.exe` in WindowsApps on every machine; with no Store Python
    installed it prints "Python was not found" and exits 9009.
    """
    if os.name == "nt":
        stub = tmp_path / "python3.cmd"
        stub.write_text("@exit /b 9009\n", encoding="utf-8")
    else:
        stub = tmp_path / "python3"
        stub.write_text("#!/bin/sh\nexit 49\n", encoding="utf-8")
        stub.chmod(0o755)
    return stub


def test_interpreter_skips_a_python3_that_does_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = _fake_stub(tmp_path)
    monkeypatch.setattr(
        host.shutil, "which", lambda name: str(stub) if name == "python3" else sys.executable
    )

    assert host.interpreter() == "python"


def test_interpreter_keeps_python3_when_it_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host.shutil, "which", lambda name: sys.executable)

    assert host.interpreter() == "python3"


def test_workspace_commands_go_through_the_launcher() -> None:
    assert command("memory lint") == "./mem memory lint"
    assert command("knowledge list") == "./mem knowledge list"
    assert command("skills list") == "./mem skills list"


@pytest.mark.parametrize("harness", ["cursor", "codex", "claude"])
def test_generated_instructions_never_say_python_when_this_host_lacks_it(
    tmp_path: Path, harness: str
) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness=harness)
    expected = host.interpreter()

    for name in ("AGENTS.md", "CLAUDE.md"):
        path = workspace / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        assert "./mem memory hot-set" in text or "@AGENTS.md" in text, name
        # The fallback spelled out for a host where ./mem will not run.
        assert f"PYTHONPATH=src {expected} -m memory" in text or "@AGENTS.md" in text, name
        if expected != "python":
            assert render(text) == text, f"{name} still spells a bare `python -m`"


def test_the_hot_set_command_in_agents_md_actually_runs(tmp_path: Path) -> None:
    """Not that the text looks right — that an agent copying it succeeds."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    agents = (workspace / "AGENTS.md").read_text(encoding="utf-8")
    line = next(
        raw.strip() for raw in agents.splitlines() if raw.strip().startswith("./mem memory hot-set")
    )
    argv = shlex.split(line.replace('"<task keywords>"', "probe"))

    # From another directory, with no PYTHONPATH: ./mem finds the workspace itself.
    result = subprocess.run(
        [str(workspace / argv[0]), *argv[1:]],
        cwd=tmp_path,
        env={"PATH": subprocess.os.environ["PATH"]},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "# Memory hot set" in result.stdout


def test_codex_hook_resolves_the_interpreter_like_the_others(tmp_path: Path) -> None:
    import json

    from adapter.codex import materialize_codex

    workspace = tmp_path / "ws"
    init_workspace(workspace)
    materialize_codex(workspace)

    hooks = json.loads((workspace / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    commands = {
        entry["command"]
        for groups in hooks["hooks"].values()
        for group in groups
        for entry in group.get("hooks", [group])
    }
    assert all(cmd.startswith(host.interpreter() + " ") for cmd in commands), commands
