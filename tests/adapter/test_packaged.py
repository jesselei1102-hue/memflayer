"""An installed package stands and checks a workspace with no framework checkout."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UV = shutil.which("uv")

pytestmark = pytest.mark.skipif(UV is None, reason="needs uv to build and install the wheel")


def _run(args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env, timeout=300)


def test_the_built_wheel_stands_a_workspace_without_the_checkout(tmp_path: Path) -> None:
    assert UV is not None
    built = _run([UV, "build", "--wheel", "-o", str(tmp_path / "dist")], cwd=ROOT)
    assert built.returncode == 0, built.stderr
    venv = tmp_path / "venv"
    assert _run([UV, "venv", "-q", str(venv)], cwd=tmp_path).returncode == 0
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    wheel = next((tmp_path / "dist").glob("*.whl"))
    installed = _run(
        [UV, "pip", "install", "-q", "--python", str(python), str(wheel)], cwd=tmp_path
    )
    assert installed.returncode == 0, installed.stderr
    memflayer = venv / ("Scripts/memflayer.exe" if os.name == "nt" else "bin/memflayer")

    # Run from outside the checkout, so nothing can be found by walking up to it.
    probe = "from adapter.framework import FRAMEWORK_ROOT as r; print(r)"
    root = _run([str(python), "-c", probe], cwd=tmp_path)
    assert "_framework" in root.stdout and str(ROOT) not in root.stdout

    workspace = tmp_path / "ws"
    init = _run([str(memflayer), "init", str(workspace), "--harness", "cursor"], cwd=tmp_path)
    assert init.returncode == 0, init.stderr
    assert (workspace / "AGENTS.md").is_file()
    if os.name != "nt":
        assert os.access(workspace / "mem", os.X_OK)

    # The workspace's hooks and ./mem use this host's Python, not the tool's environment;
    # skip the strict run where that Python has no PyYAML rather than test this machine.
    report = _run([str(memflayer), "preflight", str(workspace)], cwd=tmp_path)
    assert "[ok  ] version:" in report.stdout, report.stdout
    assert "[ok  ] framework files:" in report.stdout, report.stdout
    assert "[ok  ] instructions:" in report.stdout, report.stdout

    # An upgrade from the package compares against its own copy and finds nothing to move.
    again = _run([str(memflayer), "materialize", str(workspace), "--harness", "codex"],
                 cwd=tmp_path)
    assert (workspace / ".codex" / "hooks.json").is_file()
    assert "vendored runtime:" not in again.stdout, again.stdout
    assert "refusing" not in again.stderr, again.stderr

    # There is no other command: the old names were dropped in the rename.
    assert not (venv / "bin" / "agentroot").exists()
