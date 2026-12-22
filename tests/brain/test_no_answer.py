"""A checker that gave no verdict is a failed run; it says nothing about the task."""

from __future__ import annotations

import time

import pytest
from tests.brain.bench import cursor_says

from brain.board_data import load_board
from brain.sprint import task_state
from brain.status import status


@pytest.fixture
def unanswered(bench, recorded):
    bench.coded()
    bench.replies["cursor", "auditor"] = {
        "out": cursor_says("I'll read the files."), "err": recorded("antigravity-refused.err")}
    bench.run = bench.start("1", "auditor")
    bench.said = bench.wait()
    return bench


def test_the_task_is_not_a_hard_case_and_has_no_failure(unanswered):
    state = task_state(unanswered.sprint, "1")
    assert state["state"] != "hard"
    assert state["failures"] == 0


def test_the_run_is_reported_as_failed_with_the_reason(unanswered):
    assert unanswered.run_file(unanswered.run)["stop"] == "no-answer"
    assert "no answer" in unanswered.said
    assert 'required the "read_file" permission' in unanswered.said
    assert "hard case" not in unanswered.said
    assert "no answer" in status(unanswered.sprint)


def test_another_checker_can_start_without_force(unanswered):
    unanswered.replies["claude", "auditor"] = {"out": '{"result": "PASS\\nfine"}'}
    unanswered.start("1", "auditor", harness="claude")
    assert "audit 1: PASS" in unanswered.wait()


def test_the_last_real_audit_is_kept(bench):
    bench.coded()
    bench.replies["cursor", "auditor"] = {"out": cursor_says("FAIL\nwrong unit")}
    bench.start("1", "auditor")
    bench.wait()
    bench.coded()
    bench.replies["cursor", "auditor"] = {"out": cursor_says("Reading.")}
    bench.start("1", "auditor")
    bench.wait()
    assert "wrong unit" in (bench.sprint.folder / "audits" / "1.md").read_text()


def test_a_reply_without_a_verdict_says_so(bench):
    bench.coded()
    bench.replies["cursor", "auditor"] = {"out": cursor_says("It looks good to me.")}
    bench.start("1", "auditor")
    assert "no PASS or FAIL line" in bench.wait()


def test_a_coder_needs_no_verdict(bench):
    bench.replies["codex", "coder"] = {"out": "I changed the code."}
    bench.coded()
    assert bench.run_file("1-coder-1")["stop"] == "finished"


def test_the_board_shows_a_failed_audit_run(unanswered):
    task = load_board(unanswered.sprint).tasks[0]
    assert task.status.label == "audit err"
    assert "no answer" in task.note


def test_a_run_recorded_before_this_change_is_read_the_same_way(bench):
    from brain.sprint import write_json

    bench.coded()
    bench.replies["cursor", "auditor"] = {"out": cursor_says("FAIL\nx")}
    run = bench.start("1", "auditor")
    path = bench.sprint.folder / "runs" / f"{run}.json"
    while not bench.run_file(run).get("ended"):
        time.sleep(0.05)
    write_json(path, {**bench.run_file(run), "reply": "I'll read the files.\n\nPASS"})
    assert "no answer" in bench.wait()
    assert task_state(bench.sprint, "1")["failures"] == 0
