"""Relay: `## Previous work` in the hot set."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import pytest

from journal.relay import BUDGET, caller_session, previous_work, render_previous
from journal.store import sessions
from traces.hook import handle_event


@pytest.fixture(autouse=True)
def _no_session_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CURSOR_CONVERSATION_ID"):
        monkeypatch.delenv(name, raising=False)
    # Set here so monkeypatch restores it; each helper names its own harness.
    monkeypatch.setenv("MEMFLAYER_HARNESS", "")


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    return tmp_path


def _codex_turn(
    workspace: Path, turn: str, said: str, *, reply: str | None = None, tools: tuple[Any, ...] = ()
) -> None:
    os.environ["MEMFLAYER_HARNESS"] = "codex"
    base = {"session_id": "codex-1", "turn_id": turn, "cwd": str(workspace)}
    handle_event({**base, "hook_event_name": "UserPromptSubmit", "prompt": said}, workspace)
    for tool in tools:
        handle_event({**base, "hook_event_name": "PostToolUse", **tool}, workspace)
    if reply is not None:
        handle_event(
            {**base, "hook_event_name": "Stop", "last_assistant_message": reply}, workspace
        )


def _claude_prompt(workspace: Path, session: str = "claude-1") -> None:
    os.environ["MEMFLAYER_HARNESS"] = "claude"
    handle_event(
        {
            "hook_event_name": "UserPromptSubmit",
            "session_id": session,
            "prompt_id": "p-1",
            "cwd": str(workspace),
            "prompt": "继续",
        },
        workspace,
    )


def test_a_cut_off_codex_session_is_handed_to_claude(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex_turn(
        workspace,
        "t1",
        "A 栋面积要平方米",
        reply="已换算成 m²，重新导出 work/walls_A.csv。",  # noqa: RUF001
    )
    _codex_turn(
        workspace,
        "t2",
        "把 B 栋也导出",
        tools=(
            {"tool_name": "Bash", "tool_input": {"command": "python3 export.py --building B"}},
            {
                "tool_name": "apply_patch",
                "tool_input": {"command": "*** Update File: work/walls_B.csv\n"},
            },
            {"tool_name": "mcp__revit__query", "tool_input": {}},
        ),
    )
    time.sleep(0.01)
    _claude_prompt(workspace)

    text = render_previous(workspace, env={"CLAUDE_CODE_SESSION_ID": "claude-1"})

    assert text.startswith("## Previous work — codex, ")
    assert "unfinished" in text.splitlines()[0]
    assert "[2] operator: 把 B 栋也导出" in text
    assert "codex (did not finish): ran python3 export.py --building B" in text
    assert "[1] operator: A 栋面积要平方米" in text
    assert "codex: 已换算成 m²" in text
    assert "Files it left: work/walls_B.csv" in text
    assert "MCP tools it used: revit" in text
    assert "./mem journal show codex-1" in text
    assert text.rstrip().endswith("only if `journal show` is not enough.")


def test_the_callers_own_session_is_never_previous(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "hello", reply="hi")
    found = sessions(workspace)

    assert caller_session(found, env={"CODEX_THREAD_ID": "codex-1"}) == "codex-1"
    assert previous_work(workspace, env={"CODEX_THREAD_ID": "codex-1"}) is None


def test_without_a_session_variable_the_newest_turn_is_the_caller(tmp_path: Path) -> None:
    """The prompt hook writes the caller's turn line before it can run hot-set."""
    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "hello", reply="hi")
    time.sleep(0.01)
    _claude_prompt(workspace)

    previous = previous_work(workspace, env={})

    assert previous is not None and previous.id == "codex-1"


def test_a_variable_naming_no_journal_file_falls_back(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "hello", reply="hi")
    time.sleep(0.01)
    _claude_prompt(workspace)

    previous = previous_work(workspace, env={"CURSOR_CONVERSATION_ID": "elsewhere"})

    assert previous is not None and previous.id == "codex-1"


def test_nothing_for_an_empty_or_stale_journal(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    assert render_previous(workspace, env={}) == ""

    _codex_turn(workspace, "t1", "hello", reply="hi")
    _claude_prompt(workspace)
    later = time.time() + 8 * 86400

    assert previous_work(workspace, env={"CLAUDE_CODE_SESSION_ID": "claude-1"}, now=later) is None


def test_the_section_keeps_to_its_budget_and_the_newest_turn(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    for index in range(30):
        _codex_turn(workspace, f"t{index:02d}", f"step {index} " + "字" * 300, reply="好" * 2000)
    _codex_turn(workspace, "t99", "the last one " + "x" * 1500)
    time.sleep(0.01)
    _claude_prompt(workspace)

    text = render_previous(workspace, env={"CLAUDE_CODE_SESSION_ID": "claude-1"})

    assert len(text) <= BUDGET
    assert "[31] operator: the last one" in text
    assert "step 29 " + "字" * 300 in text  # the operator's words are kept whole


def test_a_newest_turn_too_long_for_the_budget_is_cut_to_fit(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "huge " + "x" * 7000)
    time.sleep(0.01)
    _claude_prompt(workspace)

    text = render_previous(workspace, env={"CLAUDE_CODE_SESSION_ID": "claude-1"})

    assert len(text) <= BUDGET
    assert "[1] operator: huge xxx" in text


def test_hot_set_prints_previous_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import yaml

    from memory.__main__ import main

    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "导出墙体", reply="done")
    time.sleep(0.01)
    _claude_prompt(workspace)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "claude-1")

    assert main(["hot-set", "--memory-dir", str(workspace / "memory")]) == 0
    text = capsys.readouterr().out
    assert "## Previous work — codex" in text
    assert "[1] operator: 导出墙体" in text

    assert main(["hot-set", "--memory-dir", str(workspace / "memory"), "--format", "yaml"]) == 0
    data = yaml.safe_load(capsys.readouterr().out)
    assert data["previous_work"]["session"] == "codex-1"
    assert data["previous_work"]["turns"][0]["said"] == "导出墙体"


def test_previous_work_names_the_session_before_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Relay test 5, 2026-10-29: from the third agent on, the previous session held only
    "继续"; the rules and the changed requirements were two sessions back. Cursor and Qoder
    found them by guessing which `journal show` to run."""
    from journal.__main__ import main as journal_main

    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "做三步检查，规则如下……", reply="第 1 步完成")  # noqa: RUF001
    time.sleep(0.01)
    _claude_prompt(workspace, session="claude-1")  # says only 继续
    time.sleep(0.01)
    _claude_prompt(workspace, session="claude-2")

    text = render_previous(workspace, env={"CLAUDE_CODE_SESSION_ID": "claude-2"})

    assert text.startswith("## Previous work — claude, ")
    assert "Before it: codex session codex-1" in text
    assert "./mem journal show codex-1" in text
    assert len(text) <= BUDGET

    assert journal_main(["show", "claude-1"], workspace=workspace) == 0
    assert "Before it: codex session codex-1" in capsys.readouterr().out


def test_the_first_session_has_nothing_before_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from journal.__main__ import main as journal_main

    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "hello", reply="hi")
    time.sleep(0.01)
    _claude_prompt(workspace)

    assert "Before it" not in render_previous(workspace, env={"CLAUDE_CODE_SESSION_ID": "claude-1"})
    assert journal_main(["show", "codex-1"], workspace=workspace) == 0
    assert "Before it" not in capsys.readouterr().out


APP_REQUEST = (
    "This is an app-generated request for a suggested next user message. The user did not "
    "write this message.\n\nYour suggestion will appear in the user's empty message composer."
)


def test_the_codex_apps_own_requests_are_not_previous_work(tmp_path: Path) -> None:
    """Found in the relay test, 2026-10-28: the Codex app asks its model for a suggested next
    message, the hooks fire, and that request, newest, was shown as the previous work."""
    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "把 B 栋也导出")
    os.environ["MEMFLAYER_HARNESS"] = "codex"
    handle_event(
        {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "codex-app",
            "turn_id": "s1",
            "cwd": str(workspace),
            "prompt": APP_REQUEST,
        },
        workspace,
    )
    time.sleep(0.01)
    _claude_prompt(workspace)

    previous = previous_work(workspace, env={"CLAUDE_CODE_SESSION_ID": "claude-1"})

    assert previous is not None and previous.id == "codex-1"
    assert [session.id for session in sessions(workspace)] == ["claude-1", "codex-1"]


def test_the_apps_request_is_not_the_operators_message(tmp_path: Path) -> None:
    from memory.runstate import operator_message

    workspace = _workspace(tmp_path)
    _codex_turn(workspace, "t1", "以后讲方法时给全称")
    handle_event(
        {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "codex-app",
            "turn_id": "s1",
            "cwd": str(workspace),
            "prompt": APP_REQUEST,
        },
        workspace,
    )

    assert operator_message(workspace) == "以后讲方法时给全称"


def test_the_apps_request_is_not_asked_to_load_the_hot_set(tmp_path: Path) -> None:
    from traces.hook import hook_output

    workspace = _workspace(tmp_path)
    answer = hook_output(
        {"hook_event_name": "UserPromptSubmit", "session_id": "codex-app", "prompt": APP_REQUEST},
        workspace,
    )

    assert answer == {}


def test_an_apps_request_written_before_the_fix_is_not_read(tmp_path: Path) -> None:
    import json

    workspace = _workspace(tmp_path)
    folder = workspace / "memory" / "journal"
    folder.mkdir()
    line = {
        "type": "turn",
        "at": time.time(),
        "turn": "s1",
        "session": "codex-app",
        "harness": "codex",
        "said": APP_REQUEST,
    }
    (folder / "codex-app.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")

    assert sessions(workspace) == []
