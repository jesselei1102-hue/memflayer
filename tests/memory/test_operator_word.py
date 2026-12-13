"""Batch from the test kit's second round: the command, not the rule, carries the step.

Each case below is a real failure from 2026-09-23/24, where the agent broke a rule
System.md states but followed whatever a command printed.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from memory import parse_entry
from memory.__main__ import main as memory_main
from memory.runstate import hot_set_reminder, note_hot_set
from memory.text import is_request, is_standing, supported_by


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    return tmp_path


def _run(ws: Path, *args: str) -> int:
    return memory_main([*args, "--workspace", str(ws)])


# --- remember records the operator's words, and only theirs -------------------------


def test_remember_keeps_the_operators_words_beside_the_fact(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)

    code = _run(
        ws, "remember", "操作者这周每天只有 30 分钟学习时间",
        "--said", "这周我每天只有 30 分钟学习时间",
    )

    assert code == 0
    [path] = list((ws / "memory").glob("*.yaml"))
    assert parse_entry(path).said == "这周我每天只有 30 分钟学习时间"
    assert "said: 这周我每天只有 30 分钟学习时间" in path.read_text(encoding="utf-8")


def test_remember_needs_the_operators_words(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    with pytest.raises(SystemExit):
        _run(ws, "remember", "The operator has 30 minutes a day.")

    assert "--said" in capsys.readouterr().err
    assert not list((ws / "memory").glob("*.yaml"))


def test_a_request_is_kept_and_the_operator_is_told(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refusing it made a real Codex run cut the operator's words until they passed."""
    ws = _workspace(tmp_path)

    code = _run(
        ws, "remember", "讲解课程时每次只讲少量内容。",
        "--said", "你不要一次过给我太多内容，我看不过来",  # noqa: RUF001
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "for this task only, say so" in out
    [kept] = list((ws / "memory").glob("*.yaml"))
    entry = parse_entry(kept)
    assert entry.status == "active"
    assert entry.said == "你不要一次过给我太多内容，我看不过来"  # noqa: RUF001
    assert f"memory forget fact:{entry.id}" in out


def test_a_request_that_says_it_holds_from_now_on_is_not_questioned(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    code = _run(
        ws, "remember", "讲解晦涩的知识时配合动态图。",
        "--said", "你下次也可以这样，这一些比较晦涩的知识，可以增加动态图或者模型来帮我理解",  # noqa: RUF001
    )

    assert code == 0
    assert "for this task only" not in capsys.readouterr().out


def test_a_sentence_the_words_do_not_say_waits_as_a_proposal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Hermes replaced "finished lesson 1" with "finished lesson 2", which nobody said."""
    ws = _workspace(tmp_path)
    _run(ws, "remember", "操作者学完了第 1 讲", "--said", "我学完了第 1 讲", "--fact-key", "进度")
    capsys.readouterr()

    code = _run(
        ws, "remember", "操作者学完了第 2 讲", "--said", "这是我上周课的讲义",
        "--fact-key", "进度",
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "proposed:" in out and "keep it?" in out
    entries = {entry.rule: entry for entry in map(parse_entry, (ws / "memory").glob("*.yaml"))}
    # The Fact the operator did state is still the one in force.
    assert entries["操作者学完了第 1 讲"].status == "active"
    assert entries["操作者学完了第 2 讲"].status == "proposed"
    assert entries["操作者学完了第 2 讲"].author == "agent"
    assert entries["操作者学完了第 2 讲"].said == "这是我上周课的讲义"


def test_what_the_agent_added_from_context_is_kept_for_the_operator_to_confirm(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refused, a real Codex run rewrote it as "用户本次先暂停", losing where the lesson stopped."""
    ws = _workspace(tmp_path)
    sentence = "Lesson 0 PyTorch 学习暂停在 reshape 开始处，下次从 reshape 开始。"  # noqa: RUF001

    code = _run(
        ws, "remember", sentence, "--said", "先到这里，明天继续。这个我还没看",  # noqa: RUF001
        "--fact-key", "lesson-0-pytorch-progress",
    )

    assert code == 0
    [path] = list((ws / "memory").glob("*.yaml"))
    entry = parse_entry(path)
    assert (entry.rule, entry.status) == (sentence, "proposed")
    assert f"review --confirm fact:{entry.id}" in capsys.readouterr().out


def test_context_carried_into_a_fact_is_still_the_operators_word(tmp_path: Path) -> None:
    """Codex added "学习时间" from the turn before; that is a faithful record."""
    ws = _workspace(tmp_path)

    code = _run(
        ws, "remember", "操作者下周开始每天有一小时学习时间",
        "--said", "下周开始我每天有一小时了",
    )

    assert code == 0


def test_words_in_another_language_are_not_second_guessed(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)

    code = _run(
        ws, "remember", "Starting next week the operator has one hour of study time a day.",
        "--said", "下周开始我每天有一小时了",
    )

    assert code == 0


@pytest.mark.parametrize(
    "said",
    ["根据讲义给我出 3 道练习题，放到 work 里", "你觉得我下一步该学什么？", "Please make notes"],  # noqa: RUF001
)
def test_requests_are_recognised(said: str) -> None:
    assert is_request(said)


@pytest.mark.parametrize(
    "said", ["这周我每天只有 30 分钟学习时间", "下周开始我每天有一小时了", "我把第一课学完了"]
)
def test_statements_are_not_requests(said: str) -> None:
    assert not is_request(said)


def test_support_is_checked_within_one_script_only() -> None:
    assert not supported_by("The operator studied lesson 2", "here is my lecture from last week")
    assert supported_by("The operator studied lesson 2", "这是我上周课的讲义")


# --- every write ends with what to tell or ask the operator ---------------------------


def test_remember_ends_with_what_to_tell_the_operator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    args = ("--fact-key", "study-time")
    _run(ws, "remember", "30 minutes a day this week", "--said", "30 minutes a day this week",
         *args)
    capsys.readouterr()

    _run(ws, "remember", "One hour a day from next week", "--said",
         "one hour a day from next week", *args)

    tell = [line for line in capsys.readouterr().out.splitlines() if line.startswith("→ tell")]
    assert tell == [
        '→ tell the operator, in their language: remembered "One hour a day from next week"; '
        'it replaces "30 minutes a day this week"'
    ]


def test_a_proposal_ends_with_the_question_to_ask(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    _run(ws, "propose", "fact", "The operator should study agent benchmarks next.")

    out = capsys.readouterr().out
    [question] = [line for line in out.splitlines() if line.startswith("→ ask")]
    assert '"The operator should study agent benchmarks next."' in question
    assert "memory review --confirm fact:" in question
    assert "memory review --reject fact:" in question


def test_confirming_says_what_was_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _run(ws, "propose", "fact", "Next: agent benchmarks.")
    [path] = list((ws / "memory").glob("*.yaml"))
    capsys.readouterr()

    _run(ws, "review", "--confirm", f"fact:{parse_entry(path).id}")

    assert '→ tell the operator, in their language: kept "Next: agent benchmarks."' in (
        capsys.readouterr().out
    )


def test_the_hot_set_says_to_ask_about_what_waits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _run(ws, "propose", "fact", "Next: agent benchmarks.")
    capsys.readouterr()

    memory_main(["hot-set", "--memory-dir", str(ws / "memory"), "--hints", "study"])

    assert "→ ask the operator about each, one at a time" in capsys.readouterr().out


# --- a write says when the hot set was loaded for another task ------------------------


def test_the_hot_set_notes_when_and_for_what_it_ran(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)

    memory_main(["hot-set", "--memory-dir", str(ws / "memory"), "--hints", "greeting"])

    assert (ws / "memory" / "traces" / "hot-set.last").is_file()
    assert hot_set_reminder(ws) is None


def test_a_loaded_hot_set_is_not_reloaded_mid_session(tmp_path: Path) -> None:
    """The hot set loads once a session (2026-09-27): reloading it per message duplicated
    Memory in the agent's own context, so a write on another subject says nothing."""
    ws = _workspace(tmp_path)
    note_hot_set(ws / "memory", ("greeting",))

    assert hot_set_reminder(ws) is None


def test_no_hot_set_at_all_is_always_pointed_out(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)

    line = hot_set_reminder(ws)

    assert line is not None and line.startswith("no hot set loaded")
    assert hot_set_reminder(ws) == line


def test_an_old_hot_set_counts_as_none(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    now = datetime.now().astimezone()
    note_hot_set(ws / "memory", ("lecture",), now=now - timedelta(hours=7))

    line = hot_set_reminder(ws, now=now)

    assert line is not None and line.startswith("no hot set loaded")


def test_remember_prints_the_reminder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    _run(ws, "remember", "30 minutes a day", "--said", "I have 30 minutes a day")

    assert "→ no hot set loaded in this session yet" in capsys.readouterr().out


@pytest.mark.parametrize(
    "said",
    ["以后都用中文讲", "你下次也可以这样", "当生成图的时候，你用一个subagent", "Always use metric"],  # noqa: RUF001
)
def test_words_that_hold_from_now_on_are_recognised(said: str) -> None:
    assert is_standing(said)


def test_a_one_off_request_does_not_say_it_holds() -> None:
    assert not is_standing("根据讲义给我出 3 道练习题，放到 work 里")  # noqa: RUF001


def test_words_that_say_work_will_recur_prompt_a_skill_offer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Codex recorded it as a Fact and never offered the Skill rule 8 calls for."""
    ws = _workspace(tmp_path)

    code = _run(
        ws, "remember", "今后每学完一个课程模块，都要整理一份课程笔记。",  # noqa: RUF001
        "--said", "以后每个课程模块都要这样做笔记",
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "skills draft" in out and "whether to keep" in out


def test_a_plain_statement_does_not_prompt_a_skill_offer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    _run(ws, "remember", "操作者这周每天有 30 分钟", "--said", "这周我每天只有 30 分钟")

    assert "skills draft" not in capsys.readouterr().out


def test_a_proposal_overtaken_by_the_operators_bare_words_is_asked_about(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A real Codex run let its proposal wait and recorded "这种颗粒度" verbatim."""
    from memory.lint import lint_workspace
    from memory.review import confirm, resolve

    ws = _workspace(tmp_path)
    said = "好的明白了。以后也可以按照这种颗粒度介绍，我可以明白"  # noqa: RUF001
    _run(
        ws, "remember", "课程数学推导每次讲清一个等号或变换及其依据，再继续下一步。",  # noqa: RUF001
        "--said", said, "--fact-key", "course-derivation-granularity",
    )
    [proposal] = [parse_entry(p) for p in (ws / "memory").glob("*.yaml")]
    assert proposal.status == "proposed"
    capsys.readouterr()

    code = _run(
        ws, "remember", "以后也可以按照这种颗粒度介绍，我可以明白", "--said", said,  # noqa: RUF001
        "--fact-key", "course-derivation-granularity",
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "a proposal under the same key is waiting" in out
    assert f"review --confirm fact:{proposal.id}" in out
    codes = {f.code for f in lint_workspace(ws).findings}
    assert "proposal-overtaken" in codes

    confirm(ws, resolve(ws, f"fact:{proposal.id}"))

    entries = [parse_entry(p) for p in (ws / "memory").glob("*.yaml")]
    active = [e.rule for e in entries if e.status == "active"]
    assert active == ["课程数学推导每次讲清一个等号或变换及其依据，再继续下一步。"]  # noqa: RUF001
    assert "proposal-overtaken" not in {f.code for f in lint_workspace(ws).findings}

