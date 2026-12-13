"""Backfill usage into old Traces: operator-run, additive, rerun-safe; the one non-hook write."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from adapter.__main__ import main
from traces import backfill
from traces.backfill import backfill_usage

FIXTURES = Path(__file__).parent / "fixtures"


def _trace(traces: Path, run_id: str, source: str | None) -> Path:
    body: dict[str, Any] = {"run_id": run_id, "timestamp": "2026-10-27T06:00:00+00:00"}
    body["task_as_asked"] = "明白了"
    body["output_yaml"] = {"path": "", "hash": ""}
    if source:
        body["run_id_source"] = source
    path = traces / f"{run_id}.yaml"
    path.write_text(yaml.safe_dump(body, sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, Path, Path]:
    workspace = tmp_path / "ws"
    traces = workspace / "memory" / "traces"
    traces.mkdir(parents=True)
    codex = tmp_path / "codex" / "2026" / "10" / "27"
    codex.mkdir(parents=True)
    (codex / "rollout-2026-10-27T06-00-00-sess-A.jsonl").write_bytes(
        (FIXTURES / "codex_rollout.jsonl").read_bytes()
    )
    claude = tmp_path / "claude" / "-Users-x-project"
    claude.mkdir(parents=True)
    (claude / "s1.jsonl").write_bytes((FIXTURES / "claude_transcript.jsonl").read_bytes())
    _trace(traces, "t1", "turn_id")
    _trace(traces, "p1", "prompt_id")
    return workspace, tmp_path / "codex", tmp_path / "claude"


def _run(roots: tuple[Path, Path, Path], *, dry_run: bool = False) -> Any:
    workspace, codex, claude = roots
    return backfill_usage(workspace, codex_sessions=codex, claude_projects=claude, dry_run=dry_run)


def _load(roots: tuple[Path, Path, Path], run_id: str) -> dict[str, Any]:
    text = (roots[0] / "memory" / "traces" / f"{run_id}.yaml").read_text(encoding="utf-8")
    loaded = yaml.safe_load(text)
    assert isinstance(loaded, dict)
    return loaded


def test_fills_codex_and_claude_traces(roots: tuple[Path, Path, Path]) -> None:
    report = _run(roots)

    assert report.filled == 2
    assert _load(roots, "t1")["usage"]["input_tokens"] == 3000
    assert _load(roots, "p1")["usage"]["source"] == "claude-transcript"
    keys = list(_load(roots, "t1"))
    assert keys[keys.index("output_yaml") + 1] == "usage"


def test_existing_usage_is_never_overwritten_and_rerun_is_a_no_op(
    roots: tuple[Path, Path, Path],
) -> None:
    _run(roots)
    before = (roots[0] / "memory" / "traces" / "t1.yaml").read_bytes()

    report = _run(roots)

    assert (report.filled, report.already) == (0, 2)
    assert (roots[0] / "memory" / "traces" / "t1.yaml").read_bytes() == before


def test_dry_run_writes_nothing(roots: tuple[Path, Path, Path]) -> None:
    traces = roots[0] / "memory" / "traces"
    before = {path.name: path.read_bytes() for path in traces.iterdir()}

    report = _run(roots, dry_run=True)

    assert report.filled == 2
    assert {path.name: path.read_bytes() for path in traces.iterdir()} == before


def test_unknown_run_is_unavailable_log_not_found(roots: tuple[Path, Path, Path]) -> None:
    _trace(roots[0] / "memory" / "traces", "gone", "turn_id")

    report = _run(roots)

    assert _load(roots, "gone")["usage"] == {"status": "unavailable", "reason": "log not found"}
    assert report.unavailable["log not found"] == 1


def test_unreadable_trace_is_skipped(roots: tuple[Path, Path, Path]) -> None:
    traces = roots[0] / "memory" / "traces"
    (traces / "list.yaml").write_text("- a list\n", encoding="utf-8")
    (traces / "bad.yaml").write_text(": bad: yaml: [\n", encoding="utf-8")

    report = _run(roots)

    assert report.skipped_unreadable == 2
    assert report.filled == 2


def test_cli_prints_arrow_summary(
    roots: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    workspace, codex, claude = roots
    argv = ["backfill-usage", str(workspace), "--dry-run"]
    argv += ["--codex-sessions", str(codex), "--claude-projects", str(claude)]

    assert main(argv) == 0
    assert "(dry run) → filled 2" in capsys.readouterr().out


def test_claude_backfill_reads_the_main_transcript_not_a_subagent(
    roots: tuple[Path, Path, Path],
) -> None:
    subagents = roots[2] / "-Users-x-project" / "s1" / "subagents"
    subagents.mkdir(parents=True)
    (subagents / "agent-a.jsonl").write_text(
        '{"type":"user","promptId":"p1","message":{"content":"go"}}\n'
        '{"type":"assistant","message":{"id":"ma","model":"claude-haiku","usage":'
        '{"input_tokens":1,"output_tokens":7}}}\n',
        encoding="utf-8",
    )

    _run(roots)

    usage = _load(roots, "p1")["usage"]
    assert usage["model"] == "claude-opus-5-5"
    assert usage["output_tokens"] == 50 + 7


def test_an_interrupted_write_leaves_the_trace_whole(
    roots: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    traces = roots[0] / "memory" / "traces"
    before = {path.name: path.read_bytes() for path in traces.iterdir()}

    def half_then_fail(self: Path, data: str, *args: Any, **kwargs: Any) -> int:
        with open(self, "w", encoding="utf-8") as handle:
            handle.write(data[: len(data) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", half_then_fail)
    with pytest.raises(OSError):
        _run(roots)

    assert {path.name: path.read_bytes() for path in traces.iterdir()} == before


def test_a_folder_with_no_traces_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["backfill-usage", str(tmp_path / "not-a-workspace")]) == 2
    assert "no memory/traces" in capsys.readouterr().err
    assert backfill  # the module stays importable for the CLI
