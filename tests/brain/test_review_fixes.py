"""Findings of the final whole-branch review, each pinned by a test."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import yaml
from tests.brain.test_sprint import _git
from tests.brain.test_start import _finish, _start

from brain import gate as bg
from brain import merge as bm
from brain import runner
from brain import start as st
from brain import status as bs
from brain.sprint import write_json, write_state
from memory.__main__ import main as memory_main
from memory.lifecycle import propose_fact


def _prompt(sprint, run: str) -> str:
    return runner.read_run(runner.run_path(sprint, run))["argv"][-1]


# Important 1: a retry tells the coder what failed.
def test_retry_prompt_carries_the_note_and_earlier_results(sprint) -> None:
    first = _start(sprint, seconds=0)
    _finish(sprint, first)
    bg.gate(sprint, "A")
    (sprint.folder / "audits").mkdir()
    (sprint.folder / "audits" / "A.md").write_text("FAIL\nx is 3\n", encoding="utf-8")
    second = _start(sprint, seconds=0, note="x must be 2, not 3")
    _finish(sprint, second)
    prompt = _prompt(sprint, second)
    assert "x must be 2, not 3" in prompt
    assert str(sprint.folder / "audits" / "A.md") in prompt
    assert str(sprint.folder / "gate" / "A.json") in prompt


# Important 2: no hand-over away from a live coder.
def test_backup_refused_while_a_coder_holds_the_task(sprint) -> None:
    run = _start(sprint, seconds=30)
    try:
        with pytest.raises(st.StartRefusedError, match="stop"):
            _start(sprint, harness="cursor")
    finally:
        runner.stop_run(sprint, run)


# Important 3: audit and merge act only on the commit the gate tested.
def test_auditor_refused_when_branch_moved_after_the_gate(sprint) -> None:
    first = _start(sprint, seconds=0)
    folder = Path(_finish(sprint, first)["folder"])
    assert bg.gate(sprint, "A").passed
    (folder / "a.py").write_text("x = 9\n", encoding="utf-8")
    _git(folder, "commit", "-qam", "untested")
    with pytest.raises(st.StartRefusedError, match="gate"):
        _start(sprint, role="auditor", seconds=0)


def test_merge_refused_when_branch_moved_after_the_gate(sprint) -> None:
    first = _start(sprint, seconds=0)
    folder = Path(_finish(sprint, first)["folder"])
    assert bg.gate(sprint, "A").passed
    (folder / "a.py").write_text("x = 9\n", encoding="utf-8")
    _git(folder, "commit", "-qam", "untested")
    write_state(sprint, {"A": {"state": "passed", "failures": 0}})
    with pytest.raises(bm.MergeRefusedError, match="gate"):
        bm.merge(sprint, "A")


# Important 4: an echoed gate result is not a verdict.
def test_echoed_gate_result_is_not_a_verdict() -> None:
    assert bs.verdict("Gate result: PASS\n\nFAIL: x is 3") is None
    assert bs.verdict("The gate says PASS\nFAIL") is None
    assert bs.verdict("…the sprint artifacts.PASS\nreasons") == "PASS"


# Important 5: wait never acts on one run twice.
def test_wait_acts_once_even_when_acting_fails(sprint, monkeypatch) -> None:
    first = _start(sprint, seconds=0)
    _finish(sprint, first)
    calls = []

    def broken(*_a, **_k):
        calls.append(1)
        raise RuntimeError("git identity missing")

    monkeypatch.setattr(bs, "gate", broken)
    lines = bs.wait(sprint, timeout_s=1, poll_s=0.1)
    assert any("git identity missing" in line for line in lines)
    assert bs.wait(sprint, timeout_s=0.3, poll_s=0.1) == ["nothing running"]
    assert calls == [1]


# Important 6: a target's tracked rule files are not overwritten.
def test_tracked_agents_md_is_kept(tmp_path: Path) -> None:
    from tests.brain.test_sprint import make_repo

    from adapter.init import init_workspace
    from brain import folders
    from brain.sprint import start_sprint

    ws = tmp_path / "ws"
    init_workspace(ws, harness="claude")
    target = make_repo(tmp_path / "proj")
    (target / "AGENTS.md").write_text("repo rules\n", encoding="utf-8")
    _git(target, "add", "AGENTS.md")
    _git(target, "commit", "-qm", "rules")
    sprint = start_sprint(ws, "T", target)
    folder = folders.prepare_folder(sprint, "claude", "coder")
    assert (folder / "AGENTS.md").read_text(encoding="utf-8") == "repo rules\n"
    assert "S AGENTS.md" not in _git(folder, "ls-files", "-v")
    assert _git(folder, "status", "--porcelain", "--untracked-files=all") == ""


# Important 7: a reused pid is not taken for a live run, and is never signalled.
def test_reused_pid_is_not_a_live_run(sprint) -> None:
    import time
    data = {"run": "A-coder-1", "task": "A", "role": "coder", "pid": os.getpid(),
            "child": os.getpid(), "started": time.time() - 3600, "ended": None}
    write_json(runner.run_path(sprint, "A-coder-1"), data)
    assert not runner.alive(data)
    assert runner.stop_run(sprint, "A-coder-1") is False  # and pytest is still here


# Important 8: a worker cannot confirm or remember.
@pytest.mark.parametrize("argv", [
    ["review", "--confirm", "ID"], ["review", "--confirm", "ID", "--by", "brain"],
    ["remember", "a rule", "--said", "a rule"],
])
def test_worker_cannot_confirm_or_remember(tmp_path: Path, monkeypatch, argv) -> None:
    (tmp_path / "memory").mkdir()
    entry = propose_fact(tmp_path / "memory", rule="r").entry.id
    argv = [entry if a == "ID" else a for a in argv]
    monkeypatch.setenv("MEMFLAYER_WORKER", "A-coder-1")
    assert memory_main([argv[0], "--workspace", str(tmp_path), *argv[1:]]) == 1
    data = yaml.safe_load((tmp_path / "memory" / f"{entry}.yaml").read_text(encoding="utf-8"))
    assert data["status"] == "proposed"


# Minor: the harness gets a worker marker, not the brain's session id or the runner's path.
def test_worker_env_is_clean(sprint, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "brain-session")
    monkeypatch.delenv("PYTHONPATH", raising=False)
    script = tmp_path / "env.py"
    script.write_text("import os\nprint(os.environ.get('MEMFLAYER_WORKER'), "
                      "os.environ.get('CLAUDE_CODE_SESSION_ID'), os.environ.get('PYTHONPATH'))\n",
                      encoding="utf-8")
    runner.spawn(sprint, "A-coder-1", [sys.executable, str(script)], tmp_path,
                 time_limit_min=1, harness="codex")
    _finish(sprint, "A-coder-1")
    out = (sprint.folder / "runs" / "A-coder-1.out").read_text(encoding="utf-8").split()
    assert out == ["A-coder-1", "None", "None"]


# CI (Linux, 2026-12-19): procps `ps` cuts a command line to 80 columns without -ww, so the
# runner's run id fell off the end, the runner was not recognised, and a stop killed only the
# harness: the run ended "failed", not "stopped".
def test_runner_recognised_when_ps_cuts_long_lines(sprint, monkeypatch) -> None:
    import subprocess

    real = subprocess.run
    long = "/opt/hostedtoolcache/Python/3.13.11/x64/bin/python -m brain.runner " \
           "/tmp/pytest-of-runner/pytest-0/test_x/ws/work/t/_sprint/runs/A-coder-1.json"

    def linux_ps(argv, **kwargs):
        if argv[:1] == ["ps"]:
            out = long if "-ww" in argv else long[:80]
            return subprocess.CompletedProcess(argv, 0, out + "\n", "")
        return real(argv, **kwargs)

    monkeypatch.setattr(runner.subprocess, "run", linux_ps)
    run = {"run": "A-coder-1", "pid": os.getpid()}
    assert runner._runner_pid(run) == os.getpid()
