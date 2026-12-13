"""`./mem journal list | show`: read the Journal; nothing here writes."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from journal.__main__ import main
from traces.hook import handle_event


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MEMFLAYER_HARNESS", "codex")
    (tmp_path / "memory").mkdir()
    base = {"session_id": "019a7c-codex", "cwd": str(tmp_path)}
    handle_event(
        {
            **base,
            "turn_id": "t1",
            "hook_event_name": "UserPromptSubmit",
            "prompt": "导出 A 栋",
            "transcript_path": "/tmp/rollout.jsonl",
        },
        tmp_path,
    )
    handle_event(
        {
            **base,
            "turn_id": "t1",
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "python3 export.py"},
        },
        tmp_path,
    )
    handle_event(
        {
            **base,
            "turn_id": "t1",
            "hook_event_name": "Stop",
            "last_assistant_message": "已导出 work/a.csv",
        },
        tmp_path,
    )
    handle_event(
        {**base, "turn_id": "t2", "hook_event_name": "UserPromptSubmit", "prompt": "再导出 B 栋"},
        tmp_path,
    )
    os.environ["MEMFLAYER_HARNESS"] = "codex"
    return tmp_path


def test_list_shows_each_session(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["list"], workspace=workspace) == 0
    out = capsys.readouterr().out
    assert "019a7c-codex" in out
    assert "codex" in out and "2 turns" in out and "unfinished" in out
    assert "导出 A 栋" in out


def test_list_says_when_there_is_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["list"], workspace=tmp_path) == 0
    assert "no sessions" in capsys.readouterr().out


def test_show_by_prefix(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["show", "019a"], workspace=workspace) == 0
    out = capsys.readouterr().out
    assert "[1] operator: 导出 A 栋" in out
    assert "tools: ran python3 export.py" in out
    assert "codex: 已导出 work/a.csv" in out
    assert "[2] operator: 再导出 B 栋" in out
    assert "(did not finish)" in out
    assert "Raw transcript" not in out  # the last turn named none


def test_show_last_and_yaml(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["show", "019a", "--last", "1", "--format", "yaml"], workspace=workspace) == 0
    data = yaml.safe_load(capsys.readouterr().out)
    assert data["session"] == "019a7c-codex"
    assert [turn["number"] for turn in data["turns"]] == [2]


def test_show_an_unknown_session(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["show", "nope"], workspace=workspace) == 1
    assert "no session" in capsys.readouterr().err
