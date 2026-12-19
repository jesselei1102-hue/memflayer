"""start: coders and auditors, the one-writer rule, retries and backups."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
import yaml

from adapter.codex import materialize_codex
from adapter.cursor import materialize_cursor
from adapter.init import init_workspace
from brain import runner
from brain import start as st
from brain.sprint import read_state, start_sprint, write_json, write_state
from tests.brain.test_sprint import _git, make_repo
from traces.normalize import is_automatic

FAKE = "import sys, time\ntime.sleep(float(sys.argv[1]))\nprint('ok')\n"


@pytest.fixture
def sprint(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(ws, harness="claude")
    materialize_codex(ws)
    materialize_cursor(ws)
    s = start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    data = yaml.safe_load((s.folder / "tasks.yaml").read_text(encoding="utf-8"))
    data["test"] = "true"
    data["tasks"] = [{"id": "A", "goal": "make x two", "acceptance": ["x == 2"],
                      "coder": "claude", "auditor": "codex", "backup": "cursor"}]
    (s.folder / "tasks.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    script = tmp_path / "fake.py"
    script.write_text(FAKE, encoding="utf-8")
    return s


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
        with pytest.raises(st.StartRefused, match="live coder run"):
            _start(sprint)
        assert read_state(sprint)["A"]["state"] == "coding"
    finally:
        runner.stop_run(sprint, run)


def test_auditor_on_coders_harness_refused(sprint) -> None:
    run = _start(sprint, seconds=0)
    _finish(sprint, run)
    with pytest.raises(st.StartRefused, match="gate"):
        _start(sprint, role="auditor")
    from brain.gate import gate
    assert gate(sprint, "A").passed
    with pytest.raises(st.StartRefused, match="coder"):
        _start(sprint, role="auditor", harness="claude")
    audit = _start(sprint, role="auditor", seconds=0)
    assert _finish(sprint, audit)["folder"] == str(sprint.workspace)
    assert read_state(sprint)["A"]["state"] == "auditing"


def test_third_attempt_needs_force(sprint) -> None:
    write_state(sprint, {"A": {"state": "hard", "failures": 2}})
    with pytest.raises(st.StartRefused, match="hard"):
        _start(sprint, seconds=0)
    run = _start(sprint, seconds=0, force=True)
    _finish(sprint, run)
    assert read_state(sprint)["A"] == {"state": "coding", "failures": 2}


def test_unwired_or_missing_harness_refused(sprint) -> None:
    with pytest.raises(st.StartRefused, match="not installed"):
        st.start(sprint, "A", "coder", command=_cmd(sprint, 0), installed=lambda h: False)
    with pytest.raises(st.StartRefused, match="not wired"):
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
