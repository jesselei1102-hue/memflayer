"""The operator's message as the hook staged it, beside the agent's quote."""

from __future__ import annotations

from pathlib import Path

import pytest

from memory import parse_entry
from memory.__main__ import main as memory_main
from memory.lint import lint_workspace
from memory.text import cut_sentence, heard_for
from traces.hook import handle_event

PACING = "你不要一次过给我太多内容，我看不过来"  # noqa: RUF001


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    (workspace / "memory").mkdir(parents=True)
    return workspace


def _operator_says(workspace: Path, message: str) -> None:
    handle_event(
        {"hook_event_name": "UserPromptSubmit", "turn_id": "t-1", "prompt": message}, workspace
    )


def _remember(workspace: Path, *args: str) -> int:
    return memory_main(["remember", *args, "--workspace", str(workspace)])


def test_a_quote_cut_inside_a_sentence_is_found() -> None:
    assert cut_sentence("我看不过来", PACING) == PACING


@pytest.mark.parametrize(
    ("said", "heard"),
    [
        ("以后讲方法时给全称", "好的，继续吧。以后讲方法时给全称。"),  # noqa: RUF001
        ("以后讲方法时给全称", "好的，以后讲方法时给全称"),  # noqa: RUF001
        (PACING, PACING),
        ("我学完了第一讲", PACING),
    ],
)
def test_a_whole_sentence_filler_or_unrelated_quote_is_not_cut(said: str, heard: str) -> None:
    """Picking one sentence of a longer message is right; "好的" is filler."""
    assert cut_sentence(said, heard) is None


def test_the_message_is_kept_only_when_the_quote_came_from_it() -> None:
    assert heard_for("我看不过来", PACING) == PACING
    # A quote from an earlier turn is not stored beside this turn's "好的".
    assert heard_for("以后讲方法时给全称", "好的") is None
    assert heard_for(PACING, PACING) is None
    assert heard_for("我看不过来", "我看不过来" + "。" + "细节" * 400) is not None
    assert len(heard_for("我看不过来", "我看不过来" + "。" + "细节" * 400) or "") == 500


def test_remember_keeps_the_heard_message_and_says_the_quote_was_cut(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The real one: "我看不过来" kept, "不要一次过给我太多内容" lost, nothing could tell."""
    ws = _workspace(tmp_path)
    _operator_says(ws, PACING)

    code = _remember(
        ws, "用户一次接收太多学习内容时看不过来。", "--said", "我看不过来",
        "--fact-key", "learning-content-pacing",
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "keeps only part of the operator's sentence" in out
    assert "the same --fact-key replaces this one" in out
    [path] = list((ws / "memory").glob("*.yaml"))
    entry = parse_entry(path)
    assert entry.status == "active"
    assert entry.heard == PACING
    assert "said-cut" in {finding.code for finding in lint_workspace(ws).findings}


def test_a_whole_quote_or_no_hook_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _remember(ws, "讲课时每次只讲少量内容。", "--said", PACING)  # no hook ran: nothing staged
    _operator_says(ws, PACING)
    _remember(ws, "讲课时一次不要讲太多。", "--said", PACING)

    out = capsys.readouterr().out
    assert "keeps only part" not in out
    assert all(parse_entry(p).heard is None for p in (ws / "memory").glob("*.yaml"))
    assert "said-cut" not in {finding.code for finding in lint_workspace(ws).findings}
