"""What a checker said last is its answer; its working remarks are not."""

from __future__ import annotations

from pathlib import Path

import pytest

from brain.harnesses import command, reply_text
from brain.status import verdict


@pytest.mark.parametrize(("harness", "name", "expected"), [
    ("cursor", "cursor-pass.out", "PASS"),
    ("antigravity", "antigravity-pass.out", "PASS"),
    ("claude", "claude-pass.out", "PASS"),
    ("codex", "codex-fail.out", "FAIL"),
])
def test_every_harness_gives_a_readable_verdict(recorded, harness, name, expected):
    assert verdict(reply_text(harness, recorded(name))) == expected


@pytest.mark.parametrize(("harness", "name"), [
    ("cursor", "cursor-pass.out"), ("antigravity", "antigravity-pass.out")])
def test_working_remarks_are_left_out_of_the_reply(recorded, harness, name):
    assert reply_text(harness, recorded(name)).startswith("PASS\n")


@pytest.mark.parametrize("harness", ["cursor", "antigravity"])
@pytest.mark.parametrize("role", ["coder", "auditor"])
def test_the_format_that_keeps_messages_apart_is_asked_for(harness, role):
    argv = command(harness, role, "p", folder=Path("f"), main=Path("m"), target=Path("t"))
    assert argv[argv.index("--output-format") + 1] == "stream-json"


def _cursor(*events):
    import json

    return "\n".join(json.dumps(e) for e in events)


def _says(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def test_a_pass_in_an_earlier_message_is_not_the_verdict():
    out = _cursor(_says("PASS"), {"type": "tool_call"}, _says("I still have to read the tests."),
                  {"type": "result", "result": "PASSI still have to read the tests."})
    assert verdict(reply_text("cursor", out)) is None


def test_a_remark_joined_to_a_verdict_is_not_a_verdict():
    assert verdict("I will read the files.PASS\nAll good.") is None


def test_an_antigravity_run_that_was_refused_has_no_reply(recorded):
    assert reply_text("antigravity", recorded("antigravity-refused.json.out")) == ""
