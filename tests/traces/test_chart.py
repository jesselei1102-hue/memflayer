"""./mem traces chart: daily tokens and runs as one self-contained HTML file."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from traces.__main__ import main
from traces.chart import chart_days, render_chart_html

NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
USAGE = {
    "status": "ok", "source": "codex-rollout", "model": "gpt-6.1-sol",
    "input_tokens": 412300, "cached_input_tokens": 398100, "output_tokens": 2140,
    "reasoning_tokens": 0, "quota_used_percent": 11.0, "reason": "",
}


def _traces() -> list[dict[str, Any]]:
    return [
        {"run_id": "a", "timestamp": "2026-10-27T06:50:00+00:00", "usage": USAGE},
        {"run_id": "b", "timestamp": "2026-10-25T03:00:00+00:00"},
        {"run_id": "c", "timestamp": "2026-10-20T03:00:00+00:00", "usage": USAGE},
    ]


def test_every_day_is_a_row_and_unknown_is_not_zero() -> None:
    rows = chart_days(_traces(), days=4, now=NOW, tz=UTC)

    assert rows == [
        {"date": "2026-10-24", "runs": 0, "tokens": 0, "cached_tokens": 0, "runs_without_usage": 0},
        {"date": "2026-10-25", "runs": 1, "tokens": 0, "cached_tokens": 0, "runs_without_usage": 1},
        {"date": "2026-10-26", "runs": 0, "tokens": 0, "cached_tokens": 0, "runs_without_usage": 0},
        {
            "date": "2026-10-27", "runs": 1, "tokens": 414_440,
            "cached_tokens": 398_100, "runs_without_usage": 0,
        },
    ]


def test_html_is_self_contained_with_two_panels_and_a_table() -> None:
    rows = chart_days(_traces(), days=4, now=NOW, tz=UTC)
    page = render_chart_html(rows, title="Daily tokens & runs <test>")

    assert re.findall(r"https?://[^\s\"']+", page) == ["http://www.w3.org/2000/svg"] * 2
    assert "<script src" not in page and "<link" not in page
    assert page.count("<svg") == 2
    assert page.count("<tr data-day") == len(rows)
    assert "Daily tokens &amp; runs &lt;test&gt;" in page


def test_a_day_with_runs_but_no_usage_is_drawn_as_unknown() -> None:
    rows = chart_days(_traces(), days=4, now=NOW, tz=UTC)
    page = render_chart_html(rows, title="t")

    assert page.count('class="bar nodata"') == 1
    assert page.count('class="bar"') == 1


def test_cli_writes_the_page_under_work(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    traces = tmp_path / "memory" / "traces"
    traces.mkdir(parents=True)
    for trace in _traces():
        (traces / f"{trace['run_id']}.yaml").write_text(yaml.safe_dump(trace), encoding="utf-8")

    assert main(["chart", "--days", "10"], workspace=tmp_path) == 0

    page = tmp_path / "work" / "traces" / "usage.html"
    assert page.is_file() and page.read_text(encoding="utf-8").startswith("<!doctype html>")
    assert capsys.readouterr().out.strip() == "→ wrote work/traces/usage.html"
