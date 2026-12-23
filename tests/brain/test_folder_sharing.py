"""A coder folder is read by an auditor or written by a coder, never both, and starts set up."""

from __future__ import annotations

import pytest
from tests.brain.bench import cursor_says

from brain import git
from brain.start import StartRefusedError

SLOW = {"out": cursor_says("PASS\nfine"), "sleep": 20}


def folder(bench):
    return bench.sprint.brain_root / "codex-coder"


def test_a_coder_cannot_take_a_folder_an_auditor_is_reading(bench):
    bench.coded("1")
    bench.replies["cursor", "auditor"] = SLOW
    audit = bench.start("1", "auditor")
    with pytest.raises(StartRefusedError, match=audit):
        bench.start("2", "coder")
    assert git.current_branch(folder(bench)) == bench.sprint.task_branch("1")


def test_another_harness_cannot_take_over_a_task_being_audited(bench):
    bench.coded("1")
    bench.replies["cursor", "auditor"] = SLOW
    audit = bench.start("1", "auditor")
    with pytest.raises(StartRefusedError, match=audit):
        bench.start("1", "coder", harness="claude")


def test_the_folder_is_free_again_when_the_audit_ends(bench):
    bench.coded("1")
    bench.replies["cursor", "auditor"] = {"out": cursor_says("PASS\nfine")}
    bench.start("1", "auditor")
    bench.wait()
    bench.start("2", "coder")
    assert git.current_branch(folder(bench)) == bench.sprint.task_branch("2")


def test_an_auditor_waits_while_the_folder_has_another_task(bench):
    bench.coded("1")
    bench.replies["codex", "coder"] = {"sleep": 20}
    busy = bench.start("2", "coder")
    with pytest.raises(StartRefusedError, match=busy):
        bench.start("1", "auditor")


def test_an_auditor_gets_its_own_task_back_in_the_folder(bench):
    bench.coded("1")
    bench.coded("2")
    bench.start("1", "auditor")
    assert git.current_branch(folder(bench)) == bench.sprint.task_branch("1")


def test_setup_is_done_before_the_coder_starts(bench):
    bench.write_tasks(setup="echo x >> installed")
    bench.replies["codex", "coder"] = {"sleep": 20}
    bench.start("1", "coder")
    assert (folder(bench) / "installed").read_text() == "x\n"


def test_setup_is_not_repeated_at_the_gate(bench):
    bench.write_tasks(setup="echo x >> installed")
    bench.coded("1")
    assert (folder(bench) / "installed").read_text() == "x\n"


def test_a_failed_setup_is_told_to_the_coder_and_does_not_stop_it(bench):
    bench.write_tasks(setup="echo no such package; exit 3")
    run = bench.start("1", "coder")
    prompt = bench.run_file(run)["argv"][-1]
    assert "setup failed" in prompt.lower()
    assert "no such package" in prompt
