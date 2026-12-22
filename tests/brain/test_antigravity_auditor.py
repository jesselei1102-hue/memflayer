"""Antigravity as a checker may read the coder's folder for that run, and nothing more."""

from __future__ import annotations

import json
from pathlib import Path

from brain.harnesses import command

WHERE = {"folder": Path("/p"), "main": Path("/p"), "target": Path("/p")}
CODE = Path("/My App.brain/codex-coder")


def _settings(argv):
    return json.loads(argv[argv.index("--settings") + 1])


def test_a_checker_may_read_the_coder_folder_only():
    argv = command("antigravity", "auditor", "p", reads=CODE, **WHERE)
    assert _settings(argv) == {"permissions": {"allow": [f"read_file({CODE})"]}}
    assert argv[argv.index("--mode") + 1] == "plan"
    assert "--dangerously-skip-permissions" not in argv


def test_nobody_else_gets_that_permission():
    for harness in ("claude", "codex", "cursor"):
        assert "--settings" not in command(harness, "auditor", "p", reads=CODE, **WHERE)
    assert "--settings" not in command("antigravity", "coder", "p", **WHERE)


def test_it_is_told_not_to_run_commands_which_would_end_its_run(bench):
    bench.coded()
    prompt = {h: bench.run_file(bench_audit(bench, h))["argv"][-1]
              for h in ("cursor", "antigravity")}
    assert "Do not run any command" in prompt["antigravity"]
    assert "Do not run any command" not in prompt["cursor"]


def bench_audit(bench, harness):
    run = bench.start("1", "auditor", harness=harness)
    bench.wait()
    return run
