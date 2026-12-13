"""A Claude Code run's tokens from its transcript, and the per-harness dispatch."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from traces import usage
from traces.usage import claude_usage, unavailable, usage_for

FIXTURE = Path(__file__).parent / "fixtures" / "claude_transcript.jsonl"


def test_counts_each_message_once_and_maps_cache_fields() -> None:
    assert claude_usage(FIXTURE, "p1") == {
        "status": "ok",
        "source": "claude-transcript",
        "model": "claude-opus-5-5",
        "input_tokens": 115,
        "cached_input_tokens": 2100,
        "output_tokens": 50,
        "quota_used_percent": None,
        "reason": "",
    }


def test_other_prompt_is_not_counted() -> None:
    assert claude_usage(FIXTURE, "p2")["output_tokens"] == 1


def test_dispatch_by_run_id_source(tmp_path: Path) -> None:
    claude = {"run_id_source": "prompt_id", "generation_id": "p1", "transcript_path": str(FIXTURE)}
    assert usage_for(claude)["source"] == "claude-transcript"
    assert usage_for({**claude, "run_id_source": "session_id"}) == unavailable("no prompt id")
    assert usage_for({"generation_id": "g"}) == unavailable("harness gives no token data")
    codex = {"run_id_source": "turn_id", "generation_id": "t1", "session_id": "sess-A"}
    assert usage_for(codex, codex_sessions=tmp_path) == unavailable("log not found")


def test_codex_dispatch_finds_the_rollout_by_session_id(tmp_path: Path) -> None:
    rollout = tmp_path / "2026/10/27/rollout-2026-10-27T06-00-00-sess-A.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_bytes((FIXTURE.parent / "codex_rollout.jsonl").read_bytes())
    codex = {"run_id_source": "turn_id", "generation_id": "t1", "session_id": "sess-A"}

    assert usage_for(codex, codex_sessions=tmp_path)["input_tokens"] == 3000


def test_dispatch_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(transcript: Path, prompt_id: str) -> dict[str, object]:
        raise ValueError("x")

    monkeypatch.setattr(usage, "claude_usage", boom)
    claude = {"run_id_source": "prompt_id", "generation_id": "p1", "transcript_path": str(FIXTURE)}

    assert usage_for(claude) == unavailable("error: ValueError: x")


def _with_subagent(tmp_path: Path) -> Path:
    transcript = tmp_path / "s1.jsonl"
    transcript.write_bytes(FIXTURE.read_bytes())
    subagents = tmp_path / "s1" / "subagents"
    subagents.mkdir(parents=True)
    lines = [
        {"type": "user", "promptId": "p1", "message": {"role": "user", "content": "go"}},
        {"type": "assistant", "message": {"id": "ma", "model": "claude-haiku", "usage": {
            "input_tokens": 1, "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0, "output_tokens": 3}}},
        {"type": "assistant", "message": {"id": "ma", "model": "claude-haiku", "usage": {
            "input_tokens": 1, "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0, "output_tokens": 7}}},
    ]
    text = "".join(json.dumps(line) + "\n" for line in lines)
    (subagents / "agent-a.jsonl").write_text(text, encoding="utf-8")
    return transcript


def test_subagent_tokens_of_the_same_prompt_are_included(tmp_path: Path) -> None:
    usage = claude_usage(_with_subagent(tmp_path), "p1")

    assert usage["output_tokens"] == 50 + 7
    assert usage["input_tokens"] == 115 + 1
    assert usage["model"] == "claude-opus-5-5"


def _rollout(root: Path, name: str, turn_id: str, input_tokens: int, age: float = 0) -> Path:
    path = root / "2026" / "10" / "27" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    events = [
        {"type": "event_msg", "payload": {"type": "task_started", "turn_id": turn_id}},
        {"type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": input_tokens},
            "last_token_usage": {"input_tokens": input_tokens, "output_tokens": 1}}}},
    ]
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    if age:
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
    return path


def test_a_codex_subagent_turn_is_found_in_its_own_rollout(tmp_path: Path) -> None:
    """A subagent's Stop names its parent's session; the turn is in the subagent's file."""
    parent = _rollout(tmp_path, "rollout-2026-10-27T09-00-00-sess-P.jsonl", "main-1", 900)
    _rollout(tmp_path, "rollout-2026-10-27T09-40-00-thread-S.jsonl", "sub-1", 42)
    payload = {
        "run_id_source": "turn_id",
        "generation_id": "sub-1",
        "session_id": "sess-P",
        "transcript_path": str(parent),
    }

    usage = usage_for(payload, codex_sessions=tmp_path)

    assert usage["status"] == "ok"
    assert usage["input_tokens"] == 42


def test_a_turn_in_no_recent_rollout_keeps_the_first_reason(tmp_path: Path) -> None:
    parent = _rollout(tmp_path, "rollout-2026-10-27T09-00-00-sess-P.jsonl", "main-1", 900)
    _rollout(tmp_path, "rollout-2026-10-20T09-00-00-old.jsonl", "sub-1", 42, age=3 * 86400)
    payload = {
        "run_id_source": "turn_id",
        "generation_id": "sub-1",
        "session_id": "sess-P",
        "transcript_path": str(parent),
    }

    assert usage_for(payload, codex_sessions=tmp_path) == unavailable("no token events in turn")
