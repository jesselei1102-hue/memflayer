"""`effort:` in tasks.yaml sets how hard each harness's model thinks."""

from __future__ import annotations

from pathlib import Path

import pytest

from brain.harnesses import command
from brain.sprint import SprintError, load_tasks


@pytest.mark.parametrize("role", ["coder", "auditor"])
@pytest.mark.parametrize(("harness", "flags"), [
    ("claude", ["--effort", "high"]),
    ("codex", ["-c", 'model_reasoning_effort="high"']),
    ("antigravity", ["--effort", "high"]),
])
def test_each_harness_gets_its_own_flag(harness, flags, role):
    where = {"folder": Path("f"), "main": Path("m"), "target": Path("t")}
    argv = command(harness, role, "prompt", effort="high", **where)
    at = argv.index(flags[0])
    assert argv[at:at + 2] == flags
    assert [a for a in argv if a not in flags] == command(harness, role, "prompt", **where)


def test_cursor_has_no_effort_option_so_its_model_name_is_named_instead(bench):
    """`cursor-agent --reasoning-effort` is an unknown option: every run would fail."""
    bench.write_tasks(effort={"cursor": "high"})
    with pytest.raises(SprintError, match=r"models\.cursor to '<model>\[effort=high\]'"):
        load_tasks(bench.sprint)
    bench.write_tasks(effort={"cursor": None}, models={"cursor": "some-model[effort=high]"})
    argv = command("cursor", "auditor", "p", folder=Path("f"), main=Path("m"), target=Path("t"),
                   model=load_tasks(bench.sprint)["models"]["cursor"])
    assert argv[argv.index("--model") + 1] == "some-model[effort=high]"


def test_the_sprint_setting_reaches_the_worker_and_its_record(bench):
    bench.write_tasks(effort={"codex": "high"})
    seen = {}
    real = bench.command
    bench.command = lambda h, r, p, **kw: seen.update(kw) or real(h, r, p)
    run = bench.start("1", "coder")
    assert seen["effort"] == "high"
    assert bench.run_file(run)["effort"] == "high"


def test_a_harness_without_a_setting_keeps_its_default(bench):
    bench.write_tasks(effort={"claude": "high"})
    assert bench.run_file(bench.start("1", "coder"))["effort"] is None


@pytest.mark.parametrize(("value", "named"), [
    ({"gemini": "high"}, "gemini"), ({"codex": "--yolo"}, "effort.codex"), ("high", "effort")])
def test_a_wrong_setting_is_refused_by_name(bench, value, named):
    bench.write_tasks(effort=value)
    with pytest.raises(SprintError, match=named):
        load_tasks(bench.sprint)
