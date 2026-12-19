"""The gate: setup and tests in the coder's folder, no model tokens. A failure never crashes."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from adapter.init import init_workspace
from brain import folders, gate, runner
from brain.sprint import read_state, start_sprint, write_json
from tests.brain.test_sprint import _git, make_repo


def _set(sprint, **fields) -> None:
    path = sprint.folder / "tasks.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data.update(fields)
    data["tasks"] = [{"id": "A", "goal": "g", "acceptance": ["c"],
                      "coder": "claude", "auditor": "codex"}]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


@pytest.fixture
def setup(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(ws, harness="claude")
    target = make_repo(tmp_path / "proj")
    (target / "uv.lock").write_text("v1\n", encoding="utf-8")
    _git(target, "add", "uv.lock")
    _git(target, "commit", "-qm", "lock")
    sprint = start_sprint(ws, "T", target)
    folder = folders.prepare_folder(sprint, "claude", "coder")
    folders.switch_task(folder, sprint.task_branch("A"), sprint.branch)
    return sprint, folder, tmp_path


def test_setup_runs_once_until_lockfile_changes(setup) -> None:
    sprint, folder, tmp = setup
    log = tmp / "setup.log"
    _set(sprint, setup=f"echo ran >> {log}", test="true")

    assert gate.gate(sprint, "A", folder=folder).passed
    assert gate.gate(sprint, "A", folder=folder).passed
    assert log.read_text().count("ran") == 1
    (folder / "uv.lock").write_text("v2\n", encoding="utf-8")
    assert gate.gate(sprint, "A", folder=folder).passed
    assert log.read_text().count("ran") == 2


def test_failing_setup_is_a_gate_fail_not_a_crash(setup) -> None:
    sprint, folder, _ = setup
    _set(sprint, setup="echo no network >&2; exit 7", test="true")

    result = gate.gate(sprint, "A", folder=folder)

    assert (result.passed, result.step) == (False, "setup")
    assert "no network" in result.output_tail
    assert read_state(sprint)["A"]["failures"] == 1
    assert read_state(sprint)["A"]["state"] == "gate-failed"
    assert (sprint.folder / "gate" / "A.json").is_file()


def test_failing_test_reports_its_output(setup) -> None:
    sprint, folder, _ = setup
    _set(sprint, test="echo 1 failed; exit 1")
    result = gate.gate(sprint, "A", folder=folder)
    assert (result.passed, result.step) == (False, "test")
    assert "1 failed" in result.output_tail


def test_diff_written_with_new_files(setup) -> None:
    sprint, folder, _ = setup
    _set(sprint, test="true")
    (folder / "a.py").write_text("x = 2\n", encoding="utf-8")
    _git(folder, "commit", "-qam", "change a")
    (folder / "b.py").write_text("y = 1\n", encoding="utf-8")  # left uncommitted

    assert gate.gate(sprint, "A", folder=folder).passed

    diff = (sprint.folder / "diffs" / "A.diff").read_text(encoding="utf-8")
    assert "+x = 2" in diff and "+y = 1" in diff
    assert ".memflayer-main" not in diff and "CLAUDE.md" not in diff


def test_missing_test_command_fails(setup) -> None:
    sprint, folder, _ = setup
    _set(sprint, test="")
    result = gate.gate(sprint, "A", folder=folder)
    assert not result.passed
    assert "no test command in tasks.yaml" in result.output_tail


def test_gate_finds_the_last_coder_folder(setup) -> None:
    sprint, folder, _ = setup
    _set(sprint, test="true")
    write_json(runner.run_path(sprint, "A-coder-1"),
               {"run": "A-coder-1", "task": "A", "role": "coder", "folder": str(folder),
                "started": 1, "ended": 2})
    assert gate.gate(sprint, "A").passed


def test_cli_gate_uses_the_newest_sprint(setup, capsys) -> None:
    from brain.__main__ import main

    sprint, folder, _ = setup
    _set(sprint, test="echo all good")
    write_json(runner.run_path(sprint, "A-coder-1"),
               {"run": "A-coder-1", "task": "A", "role": "coder", "folder": str(folder),
                "started": 1, "ended": 2})
    assert main(["gate", "A"], workspace=sprint.workspace) == 0
    assert "gate A: passed" in capsys.readouterr().out
