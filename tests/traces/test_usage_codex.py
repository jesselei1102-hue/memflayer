"""A Codex run's tokens and quota, read from its rollout."""

from __future__ import annotations

import json
from pathlib import Path

from traces.usage import codex_usage, find_codex_rollout, unavailable

FIXTURE = Path(__file__).parent / "fixtures" / "codex_rollout.jsonl"


def test_sums_last_token_usage_over_the_turn() -> None:
    assert codex_usage(FIXTURE, "t1") == {
        "status": "ok",
        "source": "codex-rollout",
        "model": "gpt-6.1-sol",
        "input_tokens": 3000,
        "cached_input_tokens": 2700,
        "output_tokens": 120,
        "reasoning_tokens": 50,
        "quota_used_percent": 11.0,
        "quota_start_percent": 10.0,
        "reason": "",
    }


def test_turn_without_task_complete_runs_to_eof_and_skips_bad_lines() -> None:
    usage = codex_usage(FIXTURE, "t3")

    assert usage["input_tokens"] == 500
    assert usage["quota_used_percent"] is None


def test_turn_with_only_null_info_is_unavailable() -> None:
    assert codex_usage(FIXTURE, "t2") == unavailable("no token events in turn")


def test_unknown_turn_and_missing_file(tmp_path: Path) -> None:
    assert codex_usage(FIXTURE, "nope") == unavailable("no token events in turn")
    assert codex_usage(tmp_path / "x.jsonl", "t1") == unavailable("log not found")


def test_backward_reader_finds_a_turn_far_from_the_end() -> None:
    assert codex_usage(FIXTURE, "t1", chunk_size=7)["input_tokens"] == 3000


def test_find_rollout_matches_session_id_anywhere_in_the_name(tmp_path: Path) -> None:
    rollout = tmp_path / "2026/10/14/rollout-2026-10-14T23-01-08-sess-A_other-id.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text("", encoding="utf-8")

    assert find_codex_rollout("sess-A", tmp_path) == rollout
    assert find_codex_rollout("sess-B", tmp_path) is None


def test_a_repeated_token_event_counts_once() -> None:
    """Codex sometimes writes one token_count twice; its running total does not move."""
    assert codex_usage(FIXTURE, "t1")["input_tokens"] == 3000


def test_an_echo_of_the_previous_turn_is_not_counted() -> None:
    assert codex_usage(FIXTURE, "t4")["input_tokens"] == 700
    assert codex_usage(FIXTURE, "t4", chunk_size=7)["input_tokens"] == 700


def _levels(path: Path, *levels: float) -> Path:
    """A rollout with one turn whose token events report these weekly quota levels."""
    lines: list[dict[str, object]] = [
        {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t"}}
    ]
    for index, level in enumerate(levels, start=1):
        usage = {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 1}
        lines.append({"type": "event_msg", "payload": {
            "type": "token_count",
            "info": {"last_token_usage": usage, "total_token_usage": {"total_tokens": index}},
            "rate_limits": {"primary": {"used_percent": level}},
        }})
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    return path


def test_the_quota_level_is_kept_at_both_ends_of_the_turn(tmp_path: Path) -> None:
    """The notes rewrite of 2026-10-30 ended at 61%, which said nothing of what it used: 53%."""
    usage = codex_usage(_levels(tmp_path / "r.jsonl", 8.0, 29.0, 61.0), "t")

    assert (usage["quota_start_percent"], usage["quota_used_percent"]) == (8.0, 61.0)
