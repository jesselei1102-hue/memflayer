"""Brain-mode worker sessions stay out of the operator's relay; errored turns say so."""

from __future__ import annotations

import json
from pathlib import Path

from journal.__main__ import main as journal_main
from journal.relay import caller_session, previous_work
from journal.store import read_session, sessions

BRAIN = '<agent-message from="brain" sprint="s" run="A-coder-1">do task A</agent-message>'


def _session(
    workspace: Path, name: str, said: str, at: float, *, end_status: str | None = None
) -> Path:
    folder = workspace / "memory" / "journal"
    folder.mkdir(parents=True, exist_ok=True)
    lines = [{"type": "turn", "at": at, "turn": f"{name}-t", "session": name,
              "harness": "claude", "said": said}]
    end: dict[str, object] = {"type": "end", "at": at + 1, "turn": f"{name}-t"}
    if end_status:
        end["status"] = end_status
    lines.append(end)
    path = folder / f"{name}.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def test_a_brain_session_is_a_worker(tmp_path: Path) -> None:
    worker = read_session(_session(tmp_path, "w1", BRAIN, 100))
    operator = read_session(_session(tmp_path, "op", "fix the parser", 100))

    assert worker.is_worker
    assert not operator.is_worker


def test_worker_session_is_not_previous_work(tmp_path: Path) -> None:
    _session(tmp_path, "op", "fix the parser", 100)
    _session(tmp_path, "w1", BRAIN, 200)
    _session(tmp_path, "me", "continue", 250)

    found = previous_work(tmp_path, env={"CLAUDE_CODE_SESSION_ID": "me"}, now=300)

    assert found is not None and found.id == "op"


def test_caller_fallback_skips_workers(tmp_path: Path) -> None:
    _session(tmp_path, "op", "status?", 300)
    _session(tmp_path, "w1", BRAIN, 400)

    assert caller_session(sessions(tmp_path), env={}) == "op"


def test_list_says_error_for_an_errored_end(tmp_path: Path, capsys) -> None:
    _session(tmp_path, "agy", "pong", 100, end_status="error")

    journal_main(["list"], workspace=tmp_path)
    line = next(row for row in capsys.readouterr().out.splitlines() if row.startswith("agy"))

    assert "error" in line
    assert "finished" not in line
    assert read_session(tmp_path / "memory" / "journal" / "agy.jsonl").errored
