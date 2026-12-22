"""Harness profiles: command lines, the brain marker, replies, out of usage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from brain import harnesses as h
from traces.normalize import is_automatic

FIXTURES = Path(__file__).parent / "fixtures"
WRITERS = ("--force", "acceptEdits", "workspace-write", "--dangerously", "--yolo", "accept-edits")


def test_mark_matches_automatic() -> None:
    marked = h.mark("do task A", topic="export", run_id="A-coder-1")
    assert marked.startswith('<agent-message from="brain" sprint="export" run="A-coder-1">')
    assert marked.endswith("</agent-message>")
    assert is_automatic(marked)


@pytest.mark.parametrize("harness", h.HARNESSES)
def test_auditor_profiles_are_read_only(harness: str, tmp_path: Path) -> None:
    argv = h.command(harness, "auditor", "p", folder=tmp_path, main=tmp_path, target=tmp_path)
    assert not [flag for flag in argv for bad in WRITERS if bad in flag]


@pytest.mark.parametrize("harness", h.HARNESSES)
def test_coder_profile_carries_the_prompt_once(harness: str, tmp_path: Path) -> None:
    argv = h.command(
        harness, "coder", "THE PROMPT", folder=tmp_path, main=tmp_path, target=tmp_path
    )
    assert argv.count("THE PROMPT") == 1
    assert argv[0] == h.CLIS[harness]


def test_claude_prompt_comes_before_list_flags(tmp_path: Path) -> None:
    # --allowedTools takes several values and would swallow a prompt placed after it.
    argv = h.command(
        "claude", "coder", "P", folder=tmp_path, main=tmp_path, target=tmp_path, model="opus"
    )
    assert argv.index("P") < argv.index("--allowedTools")
    assert argv.index("--model") < argv.index("--allowedTools")


@pytest.mark.parametrize("harness", h.HARNESSES)
@pytest.mark.parametrize("role", ("coder", "auditor"))
def test_command_passes_model_flag_when_set(harness: str, role: str, tmp_path: Path) -> None:
    plain = h.command(harness, role, "P", folder=tmp_path, main=tmp_path, target=tmp_path)
    assert "--model" not in plain

    with_model = h.command(
        harness, role, "P", folder=tmp_path, main=tmp_path, target=tmp_path, model="my-model"
    )
    idx = with_model.index("--model")
    assert with_model[idx + 1] == "my-model"
    assert with_model.count("P") == 1


def test_command_rejects_flag_like_model(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="invalid model"):
        h.command(
            "codex", "coder", "P", folder=tmp_path, main=tmp_path, target=tmp_path, model="--bad"
        )


def test_classify_agy_out_of_usage() -> None:
    stderr = (FIXTURES / "agy-out-of-usage.stderr").read_text(encoding="utf-8")
    stop = h.classify("antigravity", 3, stderr)
    assert stop.kind == "out-of-usage"
    assert stop.reset == "38h52m35s"


def test_classify_other_harness_rate_limit() -> None:
    stop = h.classify("codex", 1, "ERROR: You've hit your usage limit.")
    assert (stop.kind, stop.reset) == ("out-of-usage", None)


def test_classify_plain_failure_and_finish() -> None:
    assert h.classify("claude", 2, "Traceback: boom").kind == "failed"
    assert h.classify("claude", 0, "").kind == "finished"


def test_reply_text_claude_json() -> None:
    out = json.dumps({"type": "result", "subtype": "success", "result": "PASS\nall good"})
    assert h.reply_text("claude", out) == "PASS\nall good"
    assert h.reply_text("codex", "  plain words \n") == "plain words"
    assert h.reply_text("cursor", "not json") == "not json"
