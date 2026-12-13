"""Antigravity hook payloads through normalization, Trace usage, Journal and health."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from journal.health import recording_warnings
from journal.relay import caller_session
from journal.store import harness_of, sessions
from traces.hook import handle_event, hook_output
from traces.normalize import to_cursor_payload
from traces.usage import antigravity_usage
from traces.view import harness_of as trace_harness_of
from traces.view import list_rows


def _agy(event: str, **fields: object) -> dict[str, object]:
    base: dict[str, object] = {
        "hookEventName": event,
        "conversationId": "conv-1",
        "workspacePaths": ["/home/u/project"],
        "cwd": "/home/u/project",
        "modelName": "gemini-4-neon-high",
        "lastUserInput": "audit the model",
    }
    base.update(fields)
    return base


def _write_transcript(path: Path, entries: list[dict[str, object]]) -> Path:
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return path


def test_normalizes_camel_case_fields_and_does_not_look_like_cursor() -> None:
    out = to_cursor_payload(_agy("PreInvocation", invocationNum=1))

    assert out["hook_event_name"] == "beforeSubmitPrompt"
    assert out["session_id"] == "conv-1"
    assert "conversation_id" not in out
    assert out["workspace_roots"] == ["/home/u/project"]
    assert out["model"] == "gemini-4-neon-high"
    assert out["prompt"] == "audit the model"
    assert harness_of(out, "antigravity") == "antigravity"


def test_turn_id_from_transcript_keeps_multiple_turns_separate(tmp_path: Path) -> None:
    transcript = _write_transcript(
        tmp_path / "transcript.jsonl",
        [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>\nfirst\n</USER_REQUEST>",
            }
        ],
    )
    first = to_cursor_payload(_agy("Stop", transcriptPath=str(transcript)))
    assert first["generation_id"] == "conv-1-t0"
    assert first["run_id_source"] == "antigravity_turn"
    assert first["antigravity_turn_step"] == 0
    assert "run_id_degraded" not in first

    _write_transcript(
        transcript,
        [
            {"step_index": 0, "type": "USER_INPUT", "content": "first"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "done"},
            {"step_index": 15, "type": "USER_INPUT", "content": "second"},
        ],
    )
    second = to_cursor_payload(_agy("Stop", transcriptPath=str(transcript)))
    assert second["generation_id"] == "conv-1-t15"
    assert second["antigravity_turn_step"] == 15


def test_missing_transcript_falls_back_to_conversation_id_as_degraded() -> None:
    out = to_cursor_payload(_agy("Stop"))

    assert out["generation_id"] == "conv-1"
    assert out["run_id_source"] == "conversationId"
    assert out["run_id_degraded"] is True


def test_antigravity_tools_normalize_read_edit_shell_and_mcp() -> None:
    read = to_cursor_payload(
        _agy(
            "PostToolUse",
            toolCall={"id": "1", "name": "read_file", "args": {"Path": "skills/review.md"}},
        )
    )
    assert read["hook_event_name"] == "beforeReadFile"
    assert read["file_path"] == "skills/review.md"

    edit = to_cursor_payload(
        _agy(
            "PostToolUse",
            toolCall={"id": "2", "name": "edit_file", "args": {"Path": "audit/out.yaml"}},
        )
    )
    assert edit["hook_event_name"] == "afterFileEdit"
    assert edit["file_path"] == "audit/out.yaml"

    replace = to_cursor_payload(
        _agy(
            "PostToolUse",
            toolCall={
                "id": "3",
                "name": "replace_file_content",
                "args": {"TargetFile": "audit/out2.yaml"},
            },
        )
    )
    assert replace["hook_event_name"] == "afterFileEdit"
    assert replace["file_path"] == "audit/out2.yaml"

    shell = to_cursor_payload(
        _agy(
            "PostToolUse",
            toolCall={"id": "4", "name": "run_command", "args": {"CommandLine": "pytest -q"}},
        )
    )
    assert shell["hook_event_name"] == "afterShellExecution"
    assert shell["command"] == "pytest -q"

    mcp_single = to_cursor_payload(
        _agy(
            "PostToolUse",
            toolCall={
                "id": "5",
                "name": "mcp_aecdm-hybrid_get_models",
                "args": {"project": "p1"},
            },
        )
    )
    assert mcp_single["hook_event_name"] == "afterMCPExecution"
    assert mcp_single["mcp_server_name"] == "aecdm-hybrid"
    assert mcp_single["tool_name"] == "get_models"

    mcp_double = to_cursor_payload(
        _agy(
            "PostToolUse",
            toolCall={"id": "6", "name": "mcp__revit__get_parameters", "args": {"id": 1}},
        )
    )
    assert mcp_double["hook_event_name"] == "afterMCPExecution"
    assert mcp_double["mcp_server_name"] == "revit"
    assert mcp_double["tool_name"] == "get_parameters"


def test_full_antigravity_turn_produces_trace_usage_and_journal_reply(
    tmp_path: Path, monkeypatch: object
) -> None:
    workspace = tmp_path / "ws"
    (workspace / "memory" / "traces").mkdir(parents=True)
    (workspace / "skills").mkdir()
    (workspace / "audit").mkdir()
    output = workspace / "audit" / "run.yaml"
    output.write_text("run_id: r1\n", encoding="utf-8")
    transcript = _write_transcript(
        tmp_path / "transcript.jsonl",
        [
            {"step_index": 0, "type": "USER_INPUT", "content": "earlier turn"},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "model": "gemini-4-neon-high",
                "input_tokens": 500,
                "cache_read_tokens": 0,
                "output_tokens": 50,
                "content": "earlier reply",
            },
            {
                "step_index": 5,
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>\naudit the model\n</USER_REQUEST>",
            },
            {
                "step_index": 6,
                "type": "PLANNER_RESPONSE",
                "model": "gemini-4-neon-high",
                "input_tokens": 1000,
                "cache_read_tokens": 3000,
                "output_tokens": 200,
            },
            {
                "step_index": 8,
                "type": "PLANNER_RESPONSE",
                "model": "gemini-4-neon-high",
                "input_tokens": 500,
                "cache_read_tokens": 4500,
                "output_tokens": 300,
                "content": "Audit complete. Everything passed.",
            },
        ],
    )
    monkeypatch.setenv("MEMFLAYER_HARNESS", "antigravity")  # type: ignore[attr-defined]

    def fire(event: str, **fields: object) -> Path | None:
        payload = _agy(
            event,
            workspacePaths=[str(workspace)],
            cwd=str(workspace),
            transcriptPath=str(transcript),
            lastUserInput="<USER_REQUEST>\naudit the model\n</USER_REQUEST>",
            **fields,
        )
        return handle_event(payload, workspace)

    # Repeated PreInvocation in the same turn is deduplicated.
    fire("PreInvocation", invocationNum=1)
    fire(
        "PostToolUse",
        toolCall={
            "id": "c1",
            "name": "read_file",
            "args": {"Path": str(workspace / "skills" / "audit.md")},
        },
    )
    fire("PreInvocation", invocationNum=2)
    fire("PostToolUse", toolCall={"id": "c2", "name": "mcp_revit_query", "args": {}})
    fire("PostToolUse", toolCall={"id": "c3", "name": "write_file", "args": {"Path": str(output)}})
    written = fire("Stop", terminationReason="NO_TOOL_CALL")

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert trace["run_id"] == "conv-1-t5"
    assert trace["run_id_source"] == "antigravity_turn"
    assert trace["task_as_asked"] == "audit the model"
    assert trace["loaded_skill_ids"] == ["audit"]
    assert trace["connected_mcps"] == ["revit"]
    assert trace["output_yaml"]["path"] == str(output)
    assert trace["usage"] == {
        "status": "ok",
        "source": "antigravity-transcript",
        "model": "gemini-4-neon-high",
        "input_tokens": 1500,
        "cached_input_tokens": 7500,
        "output_tokens": 500,
        "quota_used_percent": None,
        "reason": "",
    }
    assert trace_harness_of(trace) == "antigravity"
    rows = list_rows([trace], last=5, since=None, harness="antigravity")
    assert len(rows) == 1
    # Cache reads are apart from input_tokens: 7500 / (1500 + 7500) = 83% cached.
    assert rows[0]["tokens"] == "9.5k (83% cached)"

    found = sessions(workspace)
    assert len(found) == 1
    assert found[0].harness == "antigravity"
    assert len(found[0].turns) == 1
    turn = found[0].turns[0]
    assert turn.said == "audit the model"
    assert turn.finished is True
    assert turn.reply == "Audit complete. Everything passed."
    # Journal file only wrote one "turn" line despite two PreInvocation calls.
    lines = [json.loads(line) for line in found[0].path.read_text(encoding="utf-8").splitlines()]
    assert sum(1 for line in lines if line.get("type") == "turn") == 1


def test_antigravity_usage_stops_at_next_turn_and_handles_missing_log(tmp_path: Path) -> None:
    missing = antigravity_usage(tmp_path / "nope.jsonl", 0)
    assert missing == {"status": "unavailable", "reason": "log not found"}

    transcript = _write_transcript(
        tmp_path / "transcript.jsonl",
        [
            {"step_index": 0, "type": "USER_INPUT", "content": "turn 1"},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "model": "m1",
                "input_tokens": 100,
                "cache_read_tokens": 200,
                "output_tokens": 50,
            },
            {"step_index": 2, "type": "USER_INPUT", "content": "turn 2"},
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "model": "m1",
                "input_tokens": 999,
                "cache_read_tokens": 999,
                "output_tokens": 999,
            },
        ],
    )
    usage = antigravity_usage(transcript, 0)
    assert usage["status"] == "ok"
    assert usage["input_tokens"] == 100
    assert usage["cached_input_tokens"] == 200
    assert usage["output_tokens"] == 50


def test_hook_output_contracts_for_antigravity(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    (workspace / "memory").mkdir(parents=True)

    # First PreInvocation injects a systemMessage reminder to load the hot set.
    first = hook_output(
        _agy("PreInvocation", workspacePaths=[str(workspace)], cwd=str(workspace)),
        workspace,
    )
    assert "injectSteps" in first
    msg = first["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "hot set" in msg

    # Running `./mem memory hot-set` via run_command records the session load and returns {}.
    post = hook_output(
        _agy(
            "PostToolUse",
            workspacePaths=[str(workspace)],
            cwd=str(workspace),
            toolCall={
                "id": "c1",
                "name": "run_command",
                "args": {"CommandLine": "./mem memory hot-set --scope project --hints test"},
            },
        ),
        workspace,
    )
    assert post == {}
    assert (workspace / "memory" / "traces" / ".sessions" / "conv-1.yaml").is_file()

    # Stop always returns {"decision": "stop"} so Antigravity does not block termination.
    stop = hook_output(
        _agy("Stop", workspacePaths=[str(workspace)], cwd=str(workspace)),
        workspace,
    )
    assert stop == {"decision": "stop"}


def test_journal_relay_and_health_recognize_antigravity_env(
    tmp_path: Path, monkeypatch: object
) -> None:
    workspace = tmp_path / "ws"
    (workspace / "memory").mkdir(parents=True)
    monkeypatch.setenv("MEMFLAYER_HARNESS", "antigravity")  # type: ignore[attr-defined]
    for conv_id in ("agy-1", "agy-2"):
        handle_event(
            _agy(
                "PreInvocation",
                conversationId=conv_id,
                workspacePaths=[str(workspace)],
                cwd=str(workspace),
            ),
            workspace,
        )

    found = sessions(workspace)
    assert caller_session(found, env={"ANTIGRAVITY_CONVERSATION_ID": "agy-1"}) == "agy-1"

    # Without an Antigravity hook beat, recording_warnings names Antigravity and the fix.
    empty = tmp_path / "silent"
    (empty / "memory").mkdir(parents=True)
    warnings = recording_warnings(empty, env={"ANTIGRAVITY_CONVERSATION_ID": "agy-9"})
    assert len(warnings) == 1
    assert "Antigravity" in warnings[0]
    assert "--harness antigravity" in warnings[0]
