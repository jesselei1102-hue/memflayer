"""The runner: one detached worker run, recorded in its run file, with a time limit."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from brain import runner
from brain.harnesses import mark
from brain.sprint import Sprint
from journal import store
from memory.text import slug

FAKE = """
import json, sys, time
mode = sys.argv[1]
if mode == "sleep":
    time.sleep(30)
elif mode == "fail":
    sys.stderr.write("Resets in 1h2m3s. RESOURCE_EXHAUSTED\\n"); sys.exit(3)
else:
    time.sleep(0.3)
    print(json.dumps({"type": "result", "result": "done: " + sys.argv[-1][:30]}))
"""


@pytest.fixture
def sprint(tmp_path: Path) -> Sprint:
    ws = tmp_path / "ws"
    (ws / "memory").mkdir(parents=True)
    s = Sprint(ws, "T", tmp_path / "proj")
    s.folder.mkdir(parents=True)
    return s


def _fake(tmp_path: Path, mode: str, prompt: str = "hello") -> list[str]:
    script = tmp_path / "fake.py"
    script.write_text(FAKE, encoding="utf-8")
    return [sys.executable, str(script), mode, prompt]


def _wait(path: Path, limit: float = 15) -> dict:
    end = time.time() + limit
    while time.time() < end:
        data = runner.read_run(path)
        if data and data.get("ended"):
            return data
        time.sleep(0.1)
    raise AssertionError(f"run never ended: {runner.read_run(path)}")


def test_run_id() -> None:
    assert runner.run_id("A", "coder", 1) == "A-coder-1"


def test_spawn_returns_before_the_worker_ends(sprint: Sprint, tmp_path: Path) -> None:
    began = time.time()
    pid = runner.spawn(sprint, "A-coder-1", _fake(tmp_path, "sleep"), tmp_path,
                       time_limit_min=5, harness="claude")
    assert time.time() - began < 2 and pid > 0
    path = runner.run_path(sprint, "A-coder-1")
    assert runner.read_run(path)["task"] == "A"
    assert runner.alive(runner.read_run(path))
    began = time.time()
    runner.stop_run(sprint, "A-coder-1")
    data = _wait(path)
    assert data["stop"] == "stopped"
    assert time.time() - began < 5
    assert not runner._pid_alive(data["child"])


def test_run_file_records_exit_and_reply(sprint: Sprint, tmp_path: Path) -> None:
    runner.spawn(sprint, "A-coder-1", _fake(tmp_path, "ok", "the prompt"), tmp_path,
                 time_limit_min=5, harness="claude")
    data = _wait(runner.run_path(sprint, "A-coder-1"))
    assert data["exit"] == 0 and data["stop"] == "finished"
    assert data["reply"] == "done: the prompt"
    assert (sprint.folder / "runs" / "A-coder-1.out").is_file()


def test_out_of_usage_is_recorded(sprint: Sprint, tmp_path: Path) -> None:
    runner.spawn(sprint, "A-coder-1", _fake(tmp_path, "fail"), tmp_path,
                 time_limit_min=5, harness="antigravity")
    data = _wait(runner.run_path(sprint, "A-coder-1"))
    assert (data["exit"], data["stop"], data["reset"]) == (3, "out-of-usage", "1h2m3s")


def test_time_limit_kills_and_marks_timed_out(sprint: Sprint, tmp_path: Path) -> None:
    runner.spawn(sprint, "A-coder-1", _fake(tmp_path, "sleep"), tmp_path,
                 time_limit_min=0.02, harness="codex")
    data = _wait(runner.run_path(sprint, "A-coder-1"))
    assert data["stop"] == "timed-out"


def test_cursor_run_writes_turn_and_end_lines(sprint: Sprint, tmp_path: Path) -> None:
    prompt = mark("do A", topic="T", run_id="A-coder-1")
    runner.spawn(sprint, "A-coder-1", _fake(tmp_path, "ok", prompt), tmp_path,
                 time_limit_min=5, harness="cursor")
    _wait(runner.run_path(sprint, "A-coder-1"))
    journal = sprint.workspace / "memory" / "journal"
    session = store.read_session(journal / f"{slug('brain-A-coder-1')}.jsonl")
    assert len(session.turns) == 1
    assert session.is_worker and session.harness == "cursor"
    assert session.turns[0].status == "completed"


def test_missing_cli_is_a_failed_run_not_a_crash(sprint: Sprint, tmp_path: Path) -> None:
    runner.spawn(sprint, "A-coder-1", ["no-such-harness-cli", "p"], tmp_path,
                 time_limit_min=5, harness="codex")
    data = _wait(runner.run_path(sprint, "A-coder-1"))
    assert (data["stop"], data["exit"]) == ("failed", 127)
    assert "no-such-harness-cli" in (tmp_path / "ws" / "work" / "t" / "_sprint" / "runs" / "A-coder-1.err").read_text()
