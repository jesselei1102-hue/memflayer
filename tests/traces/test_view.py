"""./mem traces list | show | summary: a read-only view of runs, tokens and quota."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from traces.__main__ import main
from traces.view import (
    display_width,
    fit,
    list_rows,
    load_traces,
    render_list,
    render_show,
    render_summary,
    show_data,
    summary_data,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _codex_usage(inp: int, cached: int, out: int, quota: float) -> dict[str, Any]:
    return {
        "status": "ok", "source": "codex-rollout", "model": "gpt-6.1-sol",
        "input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out,
        "reasoning_tokens": 0, "quota_used_percent": quota, "reason": "",
    }


def _write(traces: Path, run_id: str, when: str, **fields: Any) -> None:
    body: dict[str, Any] = {
        "run_id": run_id, "timestamp": when, "task_as_asked": fields.pop("task", "a task"),
        "connected_mcps": [], "tool_calls": fields.pop("tool_calls", []),
        "shell_commands": fields.pop("shell_commands", []),
        "work_files": fields.pop("work_files", []),
        "loaded_skill_ids": fields.pop("skills", []),
        "loaded_memory_ids": fields.pop("memory", []),
        "output_yaml": {"path": "", "hash": ""},
    }
    body.update(fields)
    (traces / f"{run_id}.yaml").write_text(yaml.safe_dump(body, sort_keys=False), encoding="utf-8")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    traces = tmp_path / "memory" / "traces"
    traces.mkdir(parents=True)
    _write(
        traces, "01a17c1e-aaaa", "2026-10-27T06:50:00+00:00",
        task="明白了\uff0c我们继续讲课件下一页吧 🎉",
        memory=["course-a-1", "course-b-2", "xcs236-c-3"],
        shell_commands=[f"cmd {i}" for i in range(8)], work_files=["work/a", "work/b"],
        usage=_codex_usage(412300, 398100, 2140, 11.0), run_id_source="turn_id",
    )
    _write(
        traces, "01a17b00-bbbb", "2026-10-26T03:00:00+00:00", skills=["report"],
        usage=_codex_usage(1_000_000, 950_000, 200_000, 14.0), run_id_source="turn_id",
    )
    _write(
        traces, "prompt-cccc", "2026-10-27T01:00:00+00:00", run_id_source="prompt_id",
        usage={
            "status": "ok", "source": "claude-transcript", "model": "claude-opus-5-5",
            "input_tokens": 300_000, "cached_input_tokens": 264_000, "output_tokens": 80_000,
            "quota_used_percent": None, "reason": "",
        },
    )
    _write(traces, "01a16000-dddd", "2026-10-25T03:00:00+00:00", run_id_source="turn_id")
    (traces / "broken.yaml").write_text(": bad: [\n", encoding="utf-8")
    return tmp_path


def _loaded(workspace: Path) -> tuple[list[dict[str, Any]], int]:
    return load_traces(workspace / "memory" / "traces")


def test_list_newest_first_with_token_cell(workspace: Path) -> None:
    traces, skipped = _loaded(workspace)
    rows = list_rows(traces, last=20, since=None, harness=None, tz=UTC)

    assert skipped == 1
    assert [row["run_id"] for row in rows] == [
        "01a17c1e-aaaa", "prompt-cccc", "01a17b00-bbbb", "01a16000-dddd",
    ]
    assert rows[0]["tokens"] == "414k (97% cached)"
    assert rows[2]["tokens"] == "1.2M (95% cached)"
    assert (rows[3]["tokens"], rows[3]["quota"]) == ("\u2013", "\u2013")
    assert rows[0]["harness"] == "codex" and rows[1]["harness"] == "claude"


def test_a_claude_runs_cache_reads_count_once_and_under_100_percent(workspace: Path) -> None:
    """A Claude run showed "31k (1804% cached)": its cache reads sit beside input_tokens."""
    traces, _ = _loaded(workspace)
    rows = list_rows(traces, last=20, since=None, harness=None, tz=UTC)

    assert rows[1]["tokens"] == "644k (47% cached)"


def test_a_cursor_runs_input_already_holds_its_cache_reads(tmp_path: Path) -> None:
    """Cursor IDE, grok-4.7, 2026-10-29: one afterAgentResponse for the whole turn, input
    367,180 with 312,704 cache reads and no cache writes, for a 1 KB CSV and 6 tools. Read
    apart, the turn sent 367k uncached tokens: too many. Read as Codex, 85% cached, as Codex
    read on the same task (84 to 92%)."""
    traces = tmp_path / "memory" / "traces"
    traces.mkdir(parents=True)
    _write(
        traces, "c67f8d8f", "2026-10-29T01:00:00+00:00", run_id_source="generation_id",
        usage={
            "status": "ok", "source": "cursor-hook", "model": "grok-4.7-high-fast",
            "input_tokens": 367_180, "cached_input_tokens": 312_704, "output_tokens": 11_129,
            "quota_used_percent": None, "reason": "",
        },
    )
    loaded, _ = load_traces(traces)
    [row] = list_rows(loaded, last=20, since=None, harness=None, tz=UTC)

    assert (row["harness"], row["tokens"]) == ("cursor", "378k (85% cached)")


def _quota_row(tmp_path: Path, **fields: Any) -> dict[str, Any]:
    traces = tmp_path / "memory" / "traces"
    traces.mkdir(parents=True)
    usage = {**_codex_usage(1000, 900, 10, 61.0), **fields.pop("usage", {})}
    _write(traces, "r", "2026-10-30T02:20:00+00:00", run_id_source="turn_id", usage=usage, **fields)
    loaded, _ = load_traces(traces)
    return list_rows(loaded, last=20, since=None, harness=None, tz=UTC)[0]


def test_a_run_shows_the_quota_it_used_and_the_level_it_left(tmp_path: Path) -> None:
    row = _quota_row(tmp_path, usage={"quota_start_percent": 8.0})

    assert row["quota"] == "+53%\u219261%"


def test_a_run_captured_before_the_start_level_shows_only_the_level(tmp_path: Path) -> None:
    assert _quota_row(tmp_path)["quota"] == "61%"


def test_a_subagent_shows_only_the_level(tmp_path: Path) -> None:
    """The level is the account's, and its parent's run spans it: a change here counts twice."""
    row = _quota_row(tmp_path, usage={"quota_start_percent": 27.0}, subagent="worker")

    assert row["quota"] == "61%"


def test_a_weekly_reset_during_a_run_shows_only_the_level(tmp_path: Path) -> None:
    usage = {"quota_start_percent": 90.0, "quota_used_percent": 4.0}

    assert _quota_row(tmp_path, usage=usage)["quota"] == "4%"


def test_show_says_what_the_change_counts(tmp_path: Path) -> None:
    traces = tmp_path / "memory" / "traces"
    traces.mkdir(parents=True)
    usage = {**_codex_usage(1000, 900, 10, 61.0), "quota_start_percent": 8.0}
    _write(traces, "r", "2026-10-30T02:20:00+00:00", run_id_source="turn_id", usage=usage)
    loaded, _ = load_traces(traces)

    text = render_show(loaded[0], tz=UTC)

    assert "quota   +53% of the weekly quota (8% \u2192 61%)" in text


def test_list_filters(workspace: Path) -> None:
    traces, _ = _loaded(workspace)

    assert len(list_rows(traces, last=1, since=None, harness=None, tz=UTC)) == 1
    since = list_rows(traces, last=20, since=date(2026, 10, 27), harness=None, tz=UTC)
    assert len(since) == 2
    claude = list_rows(traces, last=20, since=None, harness="claude", tz=UTC)
    assert [row["run_id"] for row in claude] == ["prompt-cccc"]


def test_cjk_and_emoji_stay_aligned(workspace: Path) -> None:
    traces, _ = _loaded(workspace)
    lines = render_list(traces, last=20, since=None, harness=None, tz=UTC).splitlines()
    table = [line for line in lines if not line.startswith("skipped")]

    assert len({display_width(line) for line in table}) == 1
    assert display_width("明🎉a") == 5


def test_show_matches_by_prefix_and_groups_memory(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    traces, _ = _loaded(workspace)
    data = show_data(traces[0])

    assert data["memory"] == {"course-*": 2, "xcs236-*": 1}
    assert "course-* 2" in render_show(traces[0], tz=UTC)
    assert main(["show", "01a17c"], workspace=workspace) == 0
    assert main(["show", "01a1"], workspace=workspace) == 2
    err = capsys.readouterr().err
    assert "01a17c1e-aaaa" in err and "01a16000-dddd" in err
    assert main(["show", "zzz"], workspace=workspace) == 1


def test_summary_counts(workspace: Path) -> None:
    traces, skipped = _loaded(workspace)
    data = summary_data(traces, days=7, now=NOW, tz=UTC)
    text = render_summary(traces, days=7, now=NOW, tz=UTC, skipped=skipped)

    assert data["per_day"] == [
        {"date": "2026-10-25", "runs": 1, "tokens": 0},
        {"date": "2026-10-26", "runs": 1, "tokens": 1_200_000},
        # Claude Code keeps cache reads out of input_tokens; the total counts them.
        {"date": "2026-10-27", "runs": 2, "tokens": 414_440 + 300_000 + 264_000 + 80_000},
    ]
    assert data["quota"] == {"latest": 11.0, "peak": 14.0}
    assert [run["run_id"] for run in data["top_runs"]][:2] == ["01a17b00-bbbb", "prompt-cccc"]
    assert data["skills"] == {"report": 1}
    assert data["no_usage"] == {"not captured": 1}
    assert "quota latest 11.0% · peak 14.0%" in text
    assert text.rstrip().splitlines()[-1] == "skipped 1 unreadable Trace"


def test_yaml_format_reads_back(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    traces, _ = _loaded(workspace)

    assert main(["list", "--format", "yaml"], workspace=workspace) == 0
    listed = yaml.safe_load(capsys.readouterr().out)
    assert [row["run_id"] for row in listed] == [row["run_id"] for row in list_rows(
        traces, last=20, since=None, harness=None, tz=None
    )]
    assert main(["show", "prompt-c", "--format", "yaml"], workspace=workspace) == 0
    assert yaml.safe_load(capsys.readouterr().out) == show_data(traces[1])
    assert main(["summary", "--format", "yaml"], workspace=workspace) == 0
    assert set(yaml.safe_load(capsys.readouterr().out)) == {
        "per_day", "quota", "top_runs", "skills", "no_usage", "skipped", "turns_not_counted",
    }


def test_the_launchers_allow_traces() -> None:
    for launcher in ("mem", "mem.cmd"):
        assert "traces" in (ROOT / "template" / launcher).read_text(encoding="utf-8")


def test_fit_is_fast_on_a_pasted_log() -> None:
    import time

    started = time.perf_counter()
    cell = fit("明" * 20_000, 30)

    assert time.perf_counter() - started < 0.5
    assert display_width(cell) == 30 and cell.rstrip().endswith("…")
