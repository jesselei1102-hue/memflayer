"""Every new Trace carries the run's token usage, and a missing log never loses the Trace."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from traces import hook, write_trace

FIXTURES = Path(__file__).parent / "fixtures"


def _claude_turn(workspace: Path, transcript: Path) -> dict[str, Any]:
    (workspace / "memory" / "traces").mkdir(parents=True)
    (workspace / "work").mkdir()

    def fire(event: str, **fields: object) -> Path | None:
        payload: dict[str, Any] = {
            "hook_event_name": event,
            "session_id": "sess-1",
            "prompt_id": "p1",
            "transcript_path": str(transcript),
            "cwd": str(workspace),
            **fields,
        }
        return hook.handle_event(payload, workspace)

    fire("UserPromptSubmit", prompt="write the memo")
    (workspace / "work" / "memo.md").write_text("memo\n", encoding="utf-8")
    written = fire("Stop", stop_hook_active=False)
    assert written is not None
    loaded = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_claude_stop_writes_usage_from_transcript(tmp_path: Path) -> None:
    trace = _claude_turn(tmp_path / "ws", FIXTURES / "claude_transcript.jsonl")

    assert trace["usage"]["status"] == "ok"
    assert trace["usage"]["output_tokens"] == 50
    assert list(trace)[list(trace).index("output_yaml") + 1] == "usage"


def test_missing_log_still_writes_the_trace(tmp_path: Path) -> None:
    trace = _claude_turn(tmp_path / "ws", tmp_path / "gone.jsonl")

    assert trace["usage"] == {"status": "unavailable", "reason": "log not found"}


def test_writer_omits_usage_when_stop_has_none(tmp_path: Path) -> None:
    stop = {"hook_event_name": "stop", "generation_id": "g1", "prompt": "x"}

    written = write_trace([stop], tmp_path)

    assert "usage" not in yaml.safe_load(written.read_text(encoding="utf-8"))


def test_extraction_error_is_breadcrumbed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        hook, "usage_for", lambda payload: {"status": "unavailable", "reason": "error: OSError: x"}
    )
    workspace = tmp_path / "ws"

    trace = _claude_turn(workspace, FIXTURES / "claude_transcript.jsonl")

    assert trace["usage"]["reason"] == "error: OSError: x"
    log = (workspace / "memory" / "traces" / ".hook-error.log").read_text(encoding="utf-8")
    assert "error: OSError: x" in log


def _cursor_turn(workspace: Path, responses: list[dict[str, Any]]) -> dict[str, Any]:
    (workspace / "memory" / "traces").mkdir(parents=True)
    (workspace / "work").mkdir()

    def fire(event: str, **fields: object) -> Path | None:
        payload: dict[str, Any] = {
            "hook_event_name": event,
            "conversation_id": "conv-1",
            "generation_id": "gen-1",
            "workspace_roots": [str(workspace)],
            **fields,
        }
        return hook.handle_event(payload, workspace)

    fire("beforeSubmitPrompt", prompt="write the memo")
    for response in responses:
        fire("afterAgentResponse", text="ok", **response)
    (workspace / "work" / "memo.md").write_text("memo\n", encoding="utf-8")
    written = fire("stop", status="completed")
    assert written is not None
    loaded = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_cursor_usage_is_summed_from_its_responses(tmp_path: Path) -> None:
    """cursor-agent sends each response's token counts on afterAgentResponse (2026.10.14)."""
    trace = _cursor_turn(
        tmp_path / "ws",
        [
            {"model": "sonnet-4", "input_tokens": 100, "output_tokens": 20,
             "cache_read_tokens": 1000, "cache_write_tokens": 50},
            {"model": "sonnet-4", "input_tokens": 10, "output_tokens": 5,
             "cache_read_tokens": 1100, "cache_write_tokens": 0},
        ],
    )

    usage = trace["usage"]
    assert usage["status"] == "ok"
    assert usage["source"] == "cursor-hook"
    assert usage["model"] == "sonnet-4"
    assert (usage["input_tokens"], usage["cached_input_tokens"], usage["output_tokens"]) == (
        160,
        2100,
        25,
    )
    # Kept as sent: one response whose cache reads exceed its input settles whether
    # Cursor's input_tokens includes them, which the sums cannot (2026-10-28).
    assert usage["responses"] == [
        {"input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 1000,
         "cache_write_tokens": 50},
        {"input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 1100,
         "cache_write_tokens": 0},
    ]


def test_cursor_without_token_counts_says_so(tmp_path: Path) -> None:
    """The Cursor IDE was not checked; a response with no counts keeps the old answer."""
    trace = _cursor_turn(tmp_path / "ws", [{}])

    assert trace["usage"] == {"status": "unavailable", "reason": "harness gives no token data"}
