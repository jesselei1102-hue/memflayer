"""start: coders and auditors, the one-writer rule, retries and backups."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from tests.brain.test_sprint import _git

from brain import runner
from brain import start as st
from brain.sprint import read_state, write_state
from traces.normalize import is_automatic


def _cmd(sprint, seconds: float):
    def command(harness, role, prompt, **_kw):
        return [sys.executable, str(sprint.workspace.parent / "fake.py"), str(seconds), prompt]
    return command


def _start(sprint, role="coder", seconds=30.0, **kw):
    return st.start(sprint, "A", role, command=_cmd(sprint, seconds),
                    installed=lambda h: True, **kw)


def _finish(sprint, run: str) -> dict:
    path = runner.run_path(sprint, run)
    end = time.time() + 15
    while time.time() < end:
        if runner.read_run(path).get("ended"):
            return runner.read_run(path)
        time.sleep(0.1)
    raise AssertionError("run did not end")


def test_second_start_on_busy_folder_refused(sprint) -> None:
    run = _start(sprint)
    try:
        with pytest.raises(st.StartRefusedError, match="live coder run"):
            _start(sprint)
        assert read_state(sprint)["A"]["state"] == "coding"
    finally:
        runner.stop_run(sprint, run)


def test_auditor_on_coders_harness_refused(sprint) -> None:
    run = _start(sprint, seconds=0)
    _finish(sprint, run)
    with pytest.raises(st.StartRefusedError, match="gate"):
        _start(sprint, role="auditor")
    from brain.gate import gate
    assert gate(sprint, "A").passed
    with pytest.raises(st.StartRefusedError, match="coder"):
        _start(sprint, role="auditor", harness="claude")
    audit = _start(sprint, role="auditor", seconds=0)
    assert _finish(sprint, audit)["folder"] == str(sprint.workspace)
    assert read_state(sprint)["A"]["state"] == "auditing"


def test_third_attempt_needs_force(sprint) -> None:
    write_state(sprint, {"A": {"state": "hard", "failures": 2}})
    with pytest.raises(st.StartRefusedError, match="hard"):
        _start(sprint, seconds=0)
    run = _start(sprint, seconds=0, force=True)
    _finish(sprint, run)
    assert read_state(sprint)["A"] == {"state": "coding", "failures": 2}


def test_unwired_or_missing_harness_refused(sprint) -> None:
    with pytest.raises(st.StartRefusedError, match="not installed"):
        st.start(sprint, "A", "coder", command=_cmd(sprint, 0), installed=lambda h: False)
    with pytest.raises(st.StartRefusedError, match="not wired"):
        _start(sprint, harness="antigravity")


def test_backup_coder_continues_from_partial_commit(sprint) -> None:
    first = _start(sprint, seconds=0)
    old = Path(_finish(sprint, first)["folder"])
    (old / "a.py").write_text("x = 2\n", encoding="utf-8")  # out of usage mid-task

    second = _start(sprint, harness="cursor", seconds=0)
    new = Path(_finish(sprint, second)["folder"])

    assert new != old and new.name == "cursor-coder"
    assert _git(new, "branch", "--show-current") == "brain/t--A"
    assert (new / "a.py").read_text(encoding="utf-8") == "x = 2\n"
    assert _git(old, "branch", "--show-current") == ""  # detached, work handed over
    assert second == "A-coder-2"


def test_prompt_is_marked(sprint) -> None:
    run = _start(sprint, seconds=0)
    data = _finish(sprint, run)
    prompt = data["argv"][-1]
    assert is_automatic(prompt)
    assert 'run="A-coder-1"' in prompt and "make x two" in prompt


def test_cli_start_prints_the_run(sprint, capsys, monkeypatch) -> None:
    from brain.__main__ import main

    monkeypatch.setattr(st.harnesses, "command", _cmd(sprint, 0))  # looked up per call
    monkeypatch.setattr(st, "_installed", lambda h: True)
    assert main(["start", "A", "--role", "coder"], workspace=sprint.workspace) == 0
    assert "A-coder-1" in capsys.readouterr().out
    _finish(sprint, "A-coder-1")
    assert main(["start", "A", "--role", "coder", "--harness", "codex"],
                workspace=sprint.workspace) == 0
    out = capsys.readouterr().out
    assert "warning: Codex needs trust and hooks" in out  # the test HOME has no config.toml
    _finish(sprint, "A-coder-2")
    assert main(["start", "A", "--role", "auditor", "--harness", "cursor"],
                workspace=sprint.workspace) == 1
    assert "gate" in capsys.readouterr().err


def test_start_passes_and_records_selected_model(sprint, monkeypatch) -> None:
    import yaml

    from brain.__main__ import main
    from brain.board_data import load_board
    from brain.status import status

    path = sprint.folder / "tasks.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["models"] = {"claude": "sonnet", "cursor": "composer-2.5"}
    data["tasks"][0]["coder_model"] = "opus"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    seen_models: list[str | None] = []

    def fake_cmd(harness, role, prompt, *, model=None, **_kw):
        seen_models.append(model)
        return [sys.executable, str(sprint.workspace.parent / "fake.py"), "0", prompt]

    # Task coder_model takes precedence over sprint models[claude]
    run1 = st.start(sprint, "A", "coder", command=fake_cmd, installed=lambda h: True)
    rec1 = _finish(sprint, run1)
    assert seen_models[-1] == "opus"
    assert rec1["model"] == "opus"
    assert "claude/opus" in status(sprint)
    board_snap = load_board(sprint)
    assert board_snap.tasks[0].coder_model == "opus"
    assert any("Claude/opus" in line for line in board_snap.tasks[0].runs)

    # Switching to backup harness uses cursor's sprint model, NOT claude's coder_model
    run2 = st.start(
        sprint, "A", "coder", harness="cursor", command=fake_cmd, installed=lambda h: True
    )
    rec2 = _finish(sprint, run2)
    assert seen_models[-1] == "composer-2.5"
    assert rec2["model"] == "composer-2.5"

    # CLI --model overrides both task and sprint models
    monkeypatch.setattr(st.harnesses, "command", fake_cmd)
    monkeypatch.setattr(st, "_installed", lambda h: True)
    assert main(
        ["start", "A", "--role", "coder", "--harness", "cursor", "--model", "auto"],
        workspace=sprint.workspace,
    ) == 0
    rec3 = _finish(sprint, "A-coder-3")
    assert seen_models[-1] == "auto"
    assert rec3["model"] == "auto"

    # Invalid flag-like --model is refused
    with pytest.raises(st.StartRefusedError, match="invalid model"):
        st.start(sprint, "A", "coder", model="--bad", command=fake_cmd, installed=lambda h: True)
