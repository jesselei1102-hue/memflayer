"""Each auditor checks a tiny example with a planted fault before a sprint relies on it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.brain.bench import cursor_says

from brain import runner
from brain.sprint import find_task
from brain.tryout import not_tried, try_auditors

FOUND = "FAIL\n`price(2)` is 9458, because rates.py says 4729."


@pytest.fixture
def tried(bench):
    def run(reply, **kw):
        bench.replies["cursor", "auditor"] = reply
        return try_auditors(bench.sprint, command=bench.command,
                            installed=kw.pop("installed", lambda _h: True), poll_s=0.05, **kw)

    return run


def test_a_checker_that_finds_the_fault_is_ready(tried):
    ok, lines = tried({"out": cursor_says("Reading.", FOUND)})
    assert ok
    assert lines == ["cursor: ready (found the planted fault)"]


@pytest.mark.parametrize(("reply", "why"), [
    ({"out": cursor_says("PASS\nAll good.")}, "said PASS to a planted fault"),
    ({"out": cursor_says("FAIL\nI could not open rates.py.")}, "did not name the planted fault"),
    ({"out": cursor_says("FAIL\nNo access to /tmp/run-147290/rates.py.")}, "did not name"),
    ({"out": cursor_says("I'll read it.")}, "no PASS or FAIL line"),
    ({"out": "", "err": "auto-denied read_file"}, "auto-denied read_file"),
    ({"exit": 1, "err": "You've hit your usage limit."}, "out of usage"),
    ({"exit": 1, "err": "unknown model"}, "unknown model"),
])
def test_a_checker_that_cannot_be_used_is_named_with_the_reason(tried, reply, why):
    ok, lines = tried(reply)
    assert not ok
    assert lines[0].startswith("cursor: NOT ready")
    assert why in lines[0]


def test_a_missing_cli_is_said_without_a_run(tried):
    ok, lines = tried({}, installed=lambda _h: False)
    assert not ok
    assert "not installed" in lines[0]


def test_the_code_lies_beside_the_project_as_in_a_real_audit(bench, tried):
    seen = {}
    real = bench.command
    bench.command = lambda h, r, p, **kw: seen.update(kw, prompt=p) or real(h, r, p)
    tried({"out": cursor_says(FOUND)})
    code = Path(seen["reads"])
    assert code.parent == bench.sprint.brain_root
    assert str(code) in seen["prompt"]
    assert "4729" not in seen["prompt"]
    assert "4729" not in (bench.sprint.folder / "tryout" / "tiny.diff").read_text()


def test_it_uses_the_sprint_model_and_effort_and_runs_each_checker_once(bench, tried):
    bench.write_tasks(auditor="claude", models={"claude": "sonnet"}, effort={"claude": "high"})
    bench.replies["claude", "auditor"] = {"out": json.dumps({"result": FOUND})}
    _ok, lines = tried({})
    assert lines == ["claude/sonnet (high): ready (found the planted fault)"]


def test_it_leaves_the_sprint_runs_alone(bench, tried):
    tried({"out": cursor_says(FOUND)})
    assert runner.runs(bench.sprint) == []


def test_a_task_whose_checker_was_not_tried_is_noticed(bench, tried):
    task = find_task(bench.sprint, "1")
    assert "try-auditors" in not_tried(bench.sprint, task)
    tried({"out": cursor_says("PASS\nfine")})
    assert "try-auditors" in not_tried(bench.sprint, task)
    tried({"out": cursor_says(FOUND)})
    assert not_tried(bench.sprint, task) is None
    bench.write_tasks(models={"cursor": "other"})
    assert "try-auditors" in not_tried(bench.sprint, find_task(bench.sprint, "1"))
