"""The write side of Memory: what the operator says becomes an active Fact."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from memory import load_hot_set, parse_entry
from memory.__main__ import main as memory_main
from memory.lifecycle import remember_fact
from memory.review import collect_pending

_T1 = datetime(2026, 9, 21, 16, 0, 0, tzinfo=UTC)
_T2 = datetime(2026, 9, 22, 9, 0, 0, tzinfo=UTC)


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    return tmp_path


def test_what_the_operator_said_is_active_and_in_the_hot_set(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    code = memory_main(
        [
            "remember",
            "The operator finished CMU Lecture 1.",
            "--said",
            "The operator finished CMU Lecture 1.",
            "--workspace",
            str(workspace),
        ]
    )

    assert code == 0
    [path] = list((workspace / "memory").glob("*.yaml"))
    entry = parse_entry(path)
    assert (entry.author, entry.status, entry.scope) == ("human", "active", "project")
    hot = load_hot_set(workspace / "memory", run_scope="project")
    assert [fact.rule for fact in hot.facts] == ["The operator finished CMU Lecture 1."]


def test_nothing_is_left_waiting_for_review(tmp_path: Path) -> None:
    """Operator-stated is already active; the agent must not ask to confirm it."""
    workspace = _workspace(tmp_path)

    memory_main(
        [
            "remember",
            "Length unit is mm.",
            "--said",
            "Length unit is mm.",
            "--workspace",
            str(workspace),
        ]
    )

    assert collect_pending(workspace) == ()


def test_a_newer_statement_with_the_same_key_replaces_the_older(tmp_path: Path) -> None:
    memory = _workspace(tmp_path) / "memory"
    first = remember_fact(memory, rule="Finished Lecture 1.", fact_key="cmu-progress", now=_T1)
    second = remember_fact(memory, rule="Finished Lecture 2.", fact_key="cmu-progress", now=_T2)

    assert [old.id for old in second.superseded] == [first.entry.id]
    assert parse_entry(first.path).status == "retired"
    hot = load_hot_set(memory, run_scope="project")
    assert [fact.rule for fact in hot.facts] == ["Finished Lecture 2."]
    assert hot.overlap_warnings == ()


def test_without_a_key_nothing_is_replaced(tmp_path: Path) -> None:
    memory = _workspace(tmp_path) / "memory"
    remember_fact(memory, rule="Length unit is mm.", now=_T1)

    second = remember_fact(memory, rule="Client prefers PDF.", now=_T2)

    assert second.superseded == ()
    assert len(load_hot_set(memory, run_scope="project").facts) == 2


def test_two_statements_in_one_second_do_not_collide(tmp_path: Path) -> None:
    memory = _workspace(tmp_path) / "memory"

    one = remember_fact(memory, rule="Length unit is mm.", now=_T1)
    two = remember_fact(memory, rule="Client prefers PDF.", now=_T1)

    assert one.entry.id != two.entry.id
    assert one.path != two.path


def test_without_a_key_the_id_opens_with_the_sentence(tmp_path: Path) -> None:
    """A real workspace held "fact-20260928-002248", which named nothing."""
    memory = _workspace(tmp_path) / "memory"

    chinese = remember_fact(memory, rule="介绍新课程知识时，先指出它在知识地图中的位置。", now=_T1)  # noqa: RUF001
    english = remember_fact(
        memory, rule="The operator mainly uses Claude Code, Codex or Cursor.", now=_T1
    )

    assert chinese.entry.id == "介绍新课程知识时-先指出它在知识地图中的位置-20260921-160000"
    assert english.entry.id == "the-operator-mainly-uses-claude-20260921-160000"
    assert chinese.path.name == f"{chinese.entry.id}.yaml"


def test_a_different_key_is_left_alone(tmp_path: Path) -> None:
    memory = _workspace(tmp_path) / "memory"
    remember_fact(memory, rule="Finished Lecture 1.", fact_key="cmu-progress", now=_T1)

    second = remember_fact(memory, rule="Prefers morning study.", fact_key="study-habit", now=_T2)

    assert second.superseded == ()
    assert len(load_hot_set(memory, run_scope="project").facts) == 2


def test_an_empty_sentence_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)

    code = memory_main(
        ["remember", "   ", "--said", "I finished lesson 1", "--workspace", str(workspace)]
    )

    assert code == 1
    assert "needs a sentence" in capsys.readouterr().err
    assert not list((workspace / "memory").glob("*.yaml"))


def test_a_workspace_without_memory_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = memory_main(
        ["remember", "Anything.", "--said", "Anything.", "--workspace", str(tmp_path)]
    )

    assert code == 1
    assert "no memory/ directory" in capsys.readouterr().err


def test_the_command_says_what_it_recorded_and_what_it_replaced(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)
    args = ["--workspace", str(workspace), "--fact-key", "cmu-progress"]
    memory_main(["remember", "Finished Lecture 1.", "--said", "Finished Lecture 1.", *args])
    capsys.readouterr()

    memory_main(["remember", "Finished Lecture 2.", "--said", "Finished Lecture 2.", *args])

    out = capsys.readouterr().out
    assert "remembered:" in out and "Finished Lecture 2." in out
    assert "replaced:" in out and "Finished Lecture 1." in out


def test_ids_keep_the_words_of_any_script() -> None:
    """A real run declared "第2讲 Agent评测基础讲义" and got the id `2-agent`."""
    from memory.text import slug

    assert slug("第 2 讲 Agent 评测基础 讲义") == "第-2-讲-agent-评测基础-讲义"
    assert slug("Riverside model") == "riverside-model"
    assert slug("../../evil") == "evil"
    assert slug("🙂").startswith("x-")
    assert len(slug("很" * 200)) <= 48


def test_a_similar_active_fact_is_pointed_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Devin run remembered study time twice without a fact-key; both stayed active."""
    workspace = _workspace(tmp_path)
    memory_main(
        [
            "remember",
            "这周操作者每天只有 30 分钟学习时间",
            "--said",
            "这周操作者每天只有 30 分钟学习时间",
            "--workspace",
            str(workspace),
        ]
    )
    capsys.readouterr()

    memory_main(
        [
            "remember",
            "下周开始操作者每天有一小时学习时间",
            "--said",
            "下周开始操作者每天有一小时学习时间",
            "--workspace",
            str(workspace),
        ]
    )

    out = capsys.readouterr().out
    assert "similar:" in out and "30 分钟" in out
    assert "memory forget fact:" in out and "--fact-key" in out


def test_unrelated_facts_are_left_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)
    memory_main(
        [
            "remember",
            "The client is Acme.",
            "--said",
            "The client is Acme.",
            "--workspace",
            str(workspace),
        ]
    )
    capsys.readouterr()

    memory_main(
        [
            "remember",
            "We measure everything in millimetres.",
            "--said",
            "We measure everything in millimetres.",
            "--workspace",
            str(workspace),
        ]
    )

    assert "similar:" not in capsys.readouterr().out


def test_a_fact_key_replacement_is_not_reported_as_similar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)
    args = ["--fact-key", "study-time", "--workspace", str(workspace)]
    memory_main(
        [
            "remember",
            "这周操作者每天只有 30 分钟学习时间",
            "--said",
            "这周操作者每天只有 30 分钟学习时间",
            *args,
        ]
    )
    capsys.readouterr()

    memory_main(
        [
            "remember",
            "下周开始操作者每天有一小时学习时间",
            "--said",
            "下周开始操作者每天有一小时学习时间",
            *args,
        ]
    )

    out = capsys.readouterr().out
    assert "replaced:" in out and "similar:" not in out
