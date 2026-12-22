"""wait, status, result, stop: following workers without reading their transcripts."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
import yaml
from tests.brain.test_start import _start

from brain import runner
from brain import status as bs
from brain.sprint import read_state, write_json

FIXTURES = Path(__file__).parent / "fixtures"


def _run_file(sprint, run: str, **fields) -> None:
    task, role, _ = run.rsplit("-", 2)
    data = {"run": run, "task": task, "role": role, "harness": "claude",
            "folder": str(sprint.workspace), "pid": None, "started": time.time() - 5,
            "ended": time.time(), "exit": 0, "stop": "finished", "reset": None, "reply": ""}
    if role == "auditor":
        from brain import git

        git.ensure_branch(sprint.target, sprint.task_branch(task), sprint.branch)
        commit = git.run_git(sprint.target, "rev-parse", sprint.task_branch(task))
        write_json(sprint.folder / "gate" / f"{task}.json", {"commit": commit, "passed": True})
        write_json(sprint.folder / "audits" / f"{task}.json", {"commit": commit, "run": run})
    data.update(fields)
    write_json(runner.run_path(sprint, run), data)


def test_wait_returns_on_finish_and_runs_gate(sprint) -> None:
    run = _start(sprint, seconds=0.5)
    lines = bs.wait(sprint, timeout_s=15, poll_s=0.1)
    assert any(run in line and "finished" in line for line in lines)
    assert any("gate A: passed" in line for line in lines)
    assert (sprint.folder / "gate" / "A.json").is_file()
    assert bs.wait(sprint, timeout_s=0.3, poll_s=0.1) == ["nothing running"]


def test_wait_says_still_working_at_timeout(sprint) -> None:
    run = _start(sprint, seconds=30)
    try:
        lines = bs.wait(sprint, timeout_s=0.5, poll_s=0.1)
        assert lines == [f"still working: {run}"]
    finally:
        runner.stop_run(sprint, run)


def test_status_shows_out_of_usage_with_reset(sprint) -> None:
    stderr = (FIXTURES / "agy-out-of-usage.stderr").read_text(encoding="utf-8")
    from brain.harnesses import classify
    stop = classify("antigravity", 3, stderr)
    _run_file(sprint, "A-coder-1", harness="antigravity", exit=3, stop=stop.kind, reset=stop.reset)
    text = bs.status(sprint)
    assert "out of usage, resets in 38h52m35s" in text
    assert "backup: cursor" in text


@pytest.mark.parametrize(("first", "state", "failures"),
                         [("PASS", "passed", 0), ("FAIL", "audit-failed", 1)])
def test_audit_pass_and_fail_lines(sprint, first, state, failures) -> None:
    _run_file(sprint, "A-auditor-1", harness="codex", reply=f"{first}\nx == 2 holds")
    bs.wait(sprint, timeout_s=0.2, poll_s=0.1)
    assert read_state(sprint)["A"] == {"state": state, "failures": failures}
    assert (sprint.folder / "audits" / "A.md").read_text(encoding="utf-8").startswith(first)


def test_an_audit_without_a_verdict_is_a_failed_run_not_a_hard_case(sprint) -> None:
    _run_file(sprint, "A-auditor-1", harness="codex", reply="Looks fine to me")
    lines = bs.wait(sprint, timeout_s=0.2, poll_s=0.1)
    assert "A" not in read_state(sprint)  # neither a state nor a failure
    assert any("no answer" in line for line in lines)
    assert not (sprint.folder / "audits" / "A.md").exists()


def test_stop_kills_and_marks(sprint) -> None:
    run = _start(sprint, seconds=30)
    assert bs.stop(sprint, "A") == [run]
    data = runner.read_run(runner.run_path(sprint, run))
    assert data["stop"] == "stopped"


def test_usage_summed_from_traces(sprint) -> None:
    _run_file(sprint, "A-coder-1", harness="codex")
    traces = sprint.workspace / "memory" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    for n, tokens in enumerate((100, 50)):
        (traces / f"t{n}.yaml").write_text(yaml.safe_dump({
            "task_as_asked": '<agent-message from="brain" sprint="T" run="A-coder-1">\nx',
            "usage": {"input_tokens": tokens, "cached_input_tokens": 10, "output_tokens": 5},
        }), encoding="utf-8")
    (traces / "other.yaml").write_text(yaml.safe_dump(
        {"task_as_asked": "hello", "usage": {"input_tokens": 999}}), encoding="utf-8")
    text = bs.status(sprint)
    assert "codex" in text and "150 in" in text and "10 out" in text


def test_usage_unavailable_without_traces(sprint) -> None:
    _run_file(sprint, "A-coder-1", harness="codex")
    assert "tokens unavailable" in bs.status(sprint)


def test_result_shows_reply_gate_and_audit(sprint) -> None:
    _run_file(sprint, "A-coder-1", reply="changed a.py")
    (sprint.folder / "audits").mkdir()
    (sprint.folder / "audits" / "A.md").write_text("PASS\nok\n", encoding="utf-8")
    text = bs.result(sprint, "A")
    assert "changed a.py" in text and "PASS" in text


def test_cli_status_wait_result_stop(sprint, capsys) -> None:
    from brain.__main__ import main

    _run_file(sprint, "A-auditor-1", harness="codex", reply="PASS\nok")
    assert main(["wait", "--timeout", "1"], workspace=sprint.workspace) == 0
    assert "audit A: PASS" in capsys.readouterr().out
    assert main(["status"], workspace=sprint.workspace) == 0
    assert "passed" in capsys.readouterr().out
    assert main(["result", "A"], workspace=sprint.workspace) == 0
    assert "PASS" in capsys.readouterr().out
    assert main(["stop"], workspace=sprint.workspace) == 0
    assert "nothing to stop" in capsys.readouterr().out


def test_only_a_line_of_its_own_is_a_verdict() -> None:
    """Cursor's `json` result joins its opening remark to the verdict (live, 2026-12-19)."""
    reply = (FIXTURES / "cursor-audit-pass.txt").read_text(encoding="utf-8")
    assert reply.splitlines()[0].endswith("artifacts.PASS")
    assert bs.verdict(reply) is None
    assert bs.verdict("**PASS**\nok") == "PASS"
    assert bs.verdict("The tests PASS but I am unsure") is None
    assert bs.verdict("Looks fine to me") is None
