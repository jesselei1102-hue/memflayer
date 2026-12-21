"""`./mem`: the one spelling of a workspace command.

System.md spelled 13 of its 15 commands without `PYTHONPATH=src`; they ran only on a
machine with the framework installed, and then ran that copy instead of the
workspace's. Agent apps also ship Pythons without PyYAML. The launcher settles both.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from adapter.init import init_workspace
from adapter.preflight import run_preflight
from adapter.vendor import LAUNCHERS, apply_upgrade, plan_upgrade

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the POSIX launcher; mem.cmd is Windows")


def _clean_env(**extra: str) -> dict[str, str]:
    return {"PATH": os.environ["PATH"], **extra}


def _ws(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    return workspace


def test_a_new_workspace_has_an_executable_launcher(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    assert all((ws / name).is_file() for name in LAUNCHERS)
    assert os.access(ws / "mem", os.X_OK)


def test_it_runs_the_workspaces_own_runtime_from_anywhere(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    done = subprocess.run(
        [str(ws / "mem"), "memory", "hot-set", "--hints", "probe"],
        cwd=elsewhere, env=_clean_env(), capture_output=True, text=True,
    )

    assert done.returncode == 0, done.stderr
    assert "# Memory hot set" in done.stdout
    assert "not this workspace's own" not in done.stderr  # its src/, not an installed copy
    assert (ws / "memory" / "traces" / "hot-set.last").is_file()


def test_which_names_the_python_it_chose(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    done = subprocess.run(
        [str(ws / "mem"), "--which"], env=_clean_env(), capture_output=True, text=True
    )

    assert done.returncode == 0
    assert f"workspace: {ws}" in done.stdout
    assert "python:" in done.stdout and "PYTHONPATH=src" in done.stdout


def test_a_useless_override_falls_through_to_a_python_that_works(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    done = subprocess.run(
        [str(ws / "mem"), "skills", "list"],
        env=_clean_env(MEMFLAYER_PYTHON="/nonexistent/python"),
        capture_output=True, text=True,
    )

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("args", [[], ["adapter", "init"], ["rm", "-rf"]])
def test_only_the_workspace_packages_run(tmp_path: Path, args: list[str]) -> None:
    ws = _ws(tmp_path)

    done = subprocess.run(
        [str(ws / "mem"), *args], env=_clean_env(), capture_output=True, text=True
    )

    assert done.returncode == 2
    assert "usage: ./mem memory|knowledge|skills" in done.stderr


@pytest.mark.parametrize("word", ["help", "--help", "-h"])
def test_help_lists_every_command(tmp_path: Path, word: str) -> None:
    ws = _ws(tmp_path)

    done = subprocess.run([str(ws / "mem"), word], env=_clean_env(), capture_output=True, text=True)

    assert done.returncode == 0, done.stderr
    for line in ("memory", "  hot-set", "knowledge", "skills", "traces", "  chart"):
        assert any(out.startswith(line) for out in done.stdout.splitlines()), line


def test_the_usage_line_points_to_help(tmp_path: Path) -> None:
    launcher = str(_ws(tmp_path) / "mem")
    done = subprocess.run([launcher], env=_clean_env(), capture_output=True, text=True)

    assert "./mem help" in done.stderr


def test_the_windows_launcher_knows_help() -> None:
    text = (ROOT / "template" / "mem.cmd").read_text(encoding="utf-8")

    assert 'if /i "%~1"=="help" goto help' in text
    assert "-m memory.commands" in text


def test_an_upgrade_installs_a_missing_launcher(tmp_path: Path) -> None:
    """A workspace from before ./mem would print hints naming a command it lacks."""
    ws = _ws(tmp_path)
    for name in LAUNCHERS:
        (ws / name).unlink()

    decision = plan_upgrade(ws, framework_root=ROOT)
    assert decision.action == "upgrade"
    assert set(LAUNCHERS) <= set(decision.changed_files)

    apply_upgrade(ws, framework_root=ROOT)
    assert os.access(ws / "mem", os.X_OK)
    assert plan_upgrade(ws, framework_root=ROOT).action == "current"


def test_preflight_passes_a_working_launcher(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    [check] = [c for c in run_preflight(ws, framework_root=ROOT).checks if c.name == "launcher"]

    assert check.status == "pass", check.detail


def test_preflight_fails_a_launcher_that_lost_its_mode(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    (ws / "mem").chmod(0o644)

    [check] = [c for c in run_preflight(ws, framework_root=ROOT).checks if c.name == "launcher"]

    assert check.status == "fail"
    assert check.fix == "chmod +x a0"


def test_preflight_fails_a_workspace_without_one(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    (ws / "mem").unlink()

    [check] = [c for c in run_preflight(ws, framework_root=ROOT).checks if c.name == "launcher"]

    assert check.status == "fail"


def test_the_launcher_is_plain_sh(tmp_path: Path) -> None:
    """No bashisms: /bin/sh is dash on Debian and Ubuntu."""
    dash = shutil.which("dash")
    if dash is None:
        pytest.skip("no dash on this machine")
    launcher = str(ROOT / "template" / "mem")
    done = subprocess.run([dash, "-n", launcher], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def _wrapper(folder: Path) -> Path:
    """A python3 in `folder` that runs this test's Python, which has PyYAML."""
    folder.mkdir(parents=True)
    python = folder / "python3"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    return python


def test_it_remembers_the_python_it_found(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    python = _wrapper(tmp_path / "py" / "bin")

    done = subprocess.run(
        [str(ws / "mem"), "skills", "list"],
        env={"PATH": f"{python.parent}:{os.environ['PATH']}"}, capture_output=True, text=True,
    )

    assert done.returncode == 0, done.stderr
    assert (ws / "memory" / "traces" / "mem.python").read_text().strip() == str(python)


def test_it_does_not_remember_a_python_from_uvs_temporary_cache(tmp_path: Path) -> None:
    """`uv run --with` and `uvx` put a Python from uv's cache first on PATH.

    `uv cache prune` removes that Python, so the launcher must not remember it.
    """
    ws = _ws(tmp_path)
    python = _wrapper(tmp_path / ".cache" / "uv" / "archive-v0" / "W_NZ3KS5" / "bin")

    done = subprocess.run(
        [str(ws / "mem"), "--which"],
        env={"PATH": f"{python.parent}:{os.environ['PATH']}"}, capture_output=True, text=True,
    )

    assert done.returncode == 0, done.stderr
    assert f"python:    {python}" in done.stdout  # still used for this run
    assert not (ws / "memory" / "traces" / "mem.python").exists()


def test_it_ignores_a_uv_python_an_older_launcher_remembered(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    stale = _wrapper(tmp_path / ".cache" / "uv" / "archive-v0" / "W_NZ3KS5" / "bin")
    python = _wrapper(tmp_path / "py" / "bin")
    cache = ws / "memory" / "traces" / "mem.python"
    cache.write_text(f"{stale}\n", encoding="utf-8")

    done = subprocess.run(
        [str(ws / "mem"), "--which"],
        env={"PATH": f"{python.parent}:{os.environ['PATH']}"}, capture_output=True, text=True,
    )

    assert done.returncode == 0, done.stderr
    assert f"python:    {python}" in done.stdout
    assert cache.read_text().strip() == str(python)
