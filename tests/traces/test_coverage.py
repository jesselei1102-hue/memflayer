"""A day's total says that it counts runs only.

In the learning workspace Traces held 111M of the 227M tokens used from 10-28 to 11-22,
and neither the summary nor the chart said so.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from traces.__main__ import main as traces_main
from traces.hook import handle_event


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MEMFLAYER_HARNESS", "codex")
    traces = tmp_path / "memory" / "traces"
    traces.mkdir(parents=True)
    for turn in ("run", "chat-1", "chat-2"):
        payload = {"session_id": "s", "turn_id": turn, "cwd": str(tmp_path), "prompt": turn}
        handle_event({**payload, "hook_event_name": "UserPromptSubmit"}, tmp_path)
    trace = {"run_id": "run", "timestamp": datetime.now(UTC).isoformat()}
    (traces / "run.yaml").write_text(yaml.safe_dump(trace), encoding="utf-8")
    return tmp_path


def test_summary_says_what_it_counts(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert traces_main(["summary"], workspace=workspace) == 0

    out = capsys.readouterr().out
    assert "runs only" in out
    assert "2 other turns" in out
    assert "not the workspace's whole usage" in out


def test_summary_yaml_carries_the_count(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert traces_main(["summary", "--format", "yaml"], workspace=workspace) == 0

    assert yaml.safe_load(capsys.readouterr().out)["turns_not_counted"] == 2


def test_chart_says_what_it_counts(workspace: Path) -> None:
    assert traces_main(["chart"], workspace=workspace) == 0

    page = (workspace / "work" / "traces" / "usage.html").read_text(encoding="utf-8")
    assert "runs only" in page and "2 other turns" in page
