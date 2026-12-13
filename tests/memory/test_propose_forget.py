"""Agent proposals, the operator's retractions, and the duplicate guard."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from memory import load_hot_set, parse_entry, record_entity, record_entry
from memory.__main__ import main as memory_main
from memory.lifecycle import propose_fact, remember_fact
from memory.lint import lint_workspace
from memory.review import collect_pending

_T1 = datetime(2026, 9, 21, 16, 0, 0, tzinfo=UTC)
_T2 = datetime(2026, 9, 22, 9, 0, 0, tzinfo=UTC)


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    (tmp_path / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    return tmp_path


def _memory(tmp_path: Path) -> Path:
    return _workspace(tmp_path) / "memory"


# --- propose ---------------------------------------------------------------


def test_a_proposal_is_never_active_and_stays_out_of_the_hot_set(tmp_path: Path) -> None:
    memory = _memory(tmp_path)

    result = propose_fact(memory, rule="Client prefers PDF.", now=_T1)

    assert (result.entry.author, result.entry.status) == ("agent", "proposed")
    assert load_hot_set(memory, run_scope="project").facts == ()
    assert [item.id for item in collect_pending(tmp_path)] == [result.entry.id]


def test_the_command_says_the_proposal_is_waiting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    code = memory_main(["propose", "fact", "Client prefers PDF.", "--workspace", str(ws)])

    assert code == 0
    out = capsys.readouterr().out
    assert "proposed:" in out and "not remembered until confirmed" in out


def test_review_does_not_cite_a_run_that_was_never_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    propose_fact(ws / "memory", rule="Client prefers PDF.", now=_T1)

    memory_main(["review", "--workspace", str(ws)])

    out = capsys.readouterr().out
    assert "agent proposed it\n" in out
    assert "during run agent-inferred" not in out


def test_propose_has_no_way_to_write_active() -> None:
    from memory.__main__ import _parser

    propose = _parser()._subparsers._group_actions[0].choices["propose"]  # type: ignore[union-attr]
    fact = propose._subparsers._group_actions[0].choices["fact"]
    flags = {option for action in fact._actions for option in action.option_strings}

    assert not flags & {"--active", "--author", "--status", "--human"}


def test_a_sentence_already_on_record_is_not_proposed_again(tmp_path: Path) -> None:
    memory = _memory(tmp_path)
    remember_fact(memory, rule="Length unit is mm.", now=_T1)

    again = propose_fact(memory, rule="  length UNIT is   mm. ", now=_T2)

    assert again.existing is True
    assert len(list(memory.glob("*.yaml"))) == 1


def test_a_rejected_proposal_is_not_proposed_again(tmp_path: Path) -> None:
    """A rejection that changed nothing would make the confirm gate noise."""
    ws = _workspace(tmp_path)
    first = propose_fact(ws / "memory", rule="Client prefers imperial.", now=_T1)
    memory_main(["review", "--reject", f"fact:{first.entry.id}", "--workspace", str(ws)])

    again = propose_fact(ws / "memory", rule="Client prefers imperial.", now=_T2)

    assert again.existing is True
    assert collect_pending(ws) == ()


def test_confirming_a_keyed_proposal_replaces_the_active_fact(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    old = remember_fact(ws / "memory", rule="On lesson 1.", fact_key="progress", now=_T1)
    new = propose_fact(ws / "memory", rule="On lesson 2.", fact_key="progress", now=_T2)
    assert parse_entry(old.path).status == "active"  # a proposal replaces nothing yet

    memory_main(["review", "--confirm", f"fact:{new.entry.id}", "--workspace", str(ws)])

    assert parse_entry(old.path).status == "retired"
    hot = load_hot_set(ws / "memory", run_scope="project")
    assert [fact.rule for fact in hot.facts] == ["On lesson 2."]
    assert hot.overlap_warnings == ()
    assert f"replaced:   fact:{old.entry.id}" in capsys.readouterr().out


# --- remember: duplicate guard --------------------------------------------


def test_remembering_the_same_sentence_twice_writes_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    memory_main(
        [
            "remember",
            "Length unit is mm.",
            "--said",
            "Length unit is mm.",
            "--workspace",
            str(ws),
        ]
    )
    capsys.readouterr()

    code = memory_main(
        [
            "remember",
            "length unit is mm.",
            "--said",
            "length unit is mm.",
            "--workspace",
            str(ws),
        ]
    )

    assert code == 0
    assert "already remembered:" in capsys.readouterr().out
    assert len(list((ws / "memory").glob("*.yaml"))) == 1


def test_the_same_sentence_with_the_whole_said_updates_the_words(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Found 2026-10-28 (episode-20261028-173213): the cut note says to remember again with
    the whole sentence as --said, but the same sentence answered "already remembered" and
    kept the cut words. Only forget, then remember, put the whole sentence on record."""
    ws = _workspace(tmp_path)
    sentence = "The root agent may use an LLM."
    memory_main(["remember", sentence, "--said", "Root可以使用LLM", "--workspace", str(ws)])
    capsys.readouterr()
    whole = "Root可以使用LLM，或者是本机的，或者借用一个harness的。"  # noqa: RUF001

    code = memory_main(["remember", sentence, "--said", whole, "--workspace", str(ws)])

    out = capsys.readouterr().out
    assert code == 0
    assert "said updated:" in out
    [path] = list((ws / "memory").glob("*.yaml"))
    assert parse_entry(path).said == whole
    assert parse_entry(path).status == "active"


def test_the_same_sentence_with_the_same_said_changes_nothing(tmp_path: Path) -> None:
    memory = _memory(tmp_path)
    first = remember_fact(memory, rule="Use metric.", said="use metric", now=_T1)
    again = remember_fact(memory, rule="Use metric.", said=" use metric ", now=_T2)

    assert again.existing and again.said_before is None
    assert parse_entry(first.path) == first.entry


def test_the_same_sentence_without_said_keeps_the_words_on_record(tmp_path: Path) -> None:
    memory = _memory(tmp_path)
    first = remember_fact(memory, rule="Use metric.", said="use metric", now=_T1)
    again = remember_fact(memory, rule="Use metric.", now=_T2)

    assert again.existing and again.said_before is None
    assert parse_entry(first.path).said == "use metric"


def test_the_same_sentence_at_another_scope_is_a_different_fact(tmp_path: Path) -> None:
    memory = _memory(tmp_path)
    remember_fact(memory, rule="Use metric.", scope="project", now=_T1)

    task = remember_fact(memory, rule="Use metric.", scope="task", now=_T2)

    assert task.existing is False


# --- forget ----------------------------------------------------------------


def test_forgetting_retires_and_keeps_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    fact = remember_fact(ws / "memory", rule="Length unit is mm.", now=_T1)

    code = memory_main(["forget", f"fact:{fact.entry.id}", "--workspace", str(ws)])

    assert code == 0
    assert f"forgot: fact:{fact.entry.id}" in capsys.readouterr().out
    assert parse_entry(fact.path).status == "retired"
    assert load_hot_set(ws / "memory", run_scope="project").facts == ()


def test_a_bare_id_works_when_it_names_one_thing(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    fact = remember_fact(ws / "memory", rule="Length unit is mm.", now=_T1)

    assert memory_main(["forget", fact.entry.id, "--workspace", str(ws)]) == 0
    assert parse_entry(fact.path).status == "retired"


def test_a_bare_id_that_names_two_things_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    remember_fact(ws / "memory", rule="Client X exists.", fact_key="x", now=_T1)
    record_entity(
        ws / "memory" / "graph.yaml",
        id="shared",
        label="Shared",
        author="human",
        created_at="2026-09-21T10:00:00+00:00",
    )
    record_entry(
        ws / "memory" / "shared.yaml",
        id="shared",
        rule="A Fact that shares an id with an entity.",
        scope="project",
        author="human",
        created_at="2026-09-21T10:00:00+00:00",
        source_run="r",
    )

    code = memory_main(["forget", "shared", "--workspace", str(ws)])

    assert code == 1
    assert "ambiguous" in capsys.readouterr().err
    assert parse_entry(ws / "memory" / "shared.yaml").status == "active"


def test_forgetting_something_unknown_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    code = memory_main(["forget", "fact:nope", "--workspace", str(ws)])

    assert code == 1
    assert "nothing on record" in capsys.readouterr().err


def test_forgetting_by_key_retires_the_active_fact_holding_it(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    fact = remember_fact(ws / "memory", rule="On lesson 1.", fact_key="progress", now=_T1)

    assert memory_main(["forget", "--fact-key", "progress", "--workspace", str(ws)]) == 0
    assert parse_entry(fact.path).status == "retired"


def test_forgetting_needs_exactly_one_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)

    assert memory_main(["forget", "--workspace", str(ws)]) == 1
    assert memory_main(["forget", "fact:a", "--fact-key", "k", "--workspace", str(ws)]) == 1
    assert "exactly one" in capsys.readouterr().err


def test_forget_reaches_graph_items_too(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    record_entity(
        ws / "memory" / "graph.yaml",
        id="client-x",
        label="Client X",
        author="human",
        created_at="2026-09-21T10:00:00+00:00",
    )

    assert memory_main(["forget", "entity:client-x", "--workspace", str(ws)]) == 0
    from memory import parse_graph

    assert parse_graph(ws / "memory" / "graph.yaml").entity("client-x").status == "retired"  # type: ignore[union-attr]


# --- lint candidates -------------------------------------------------------


def test_lint_notices_the_same_fact_active_twice(tmp_path: Path) -> None:
    memory = _memory(tmp_path)
    for name, stamp in (("a", "2026-09-20T10:00:00+00:00"), ("b", "2026-09-21T10:00:00+00:00")):
        record_entry(
            memory / f"{name}.yaml",
            id=name,
            rule="Length unit is mm.",
            scope="project",
            author="human",
            created_at=stamp,
            source_run="r",
        )

    report = lint_workspace(tmp_path)

    [finding] = [item for item in report.findings if item.code == "duplicate-active-fact"]
    assert finding.group == "consolidation"
    assert "memory forget fact:b" in finding.fix and "fact:a" not in finding.fix


def test_lint_notices_a_proposal_nobody_answered(tmp_path: Path) -> None:
    memory = _memory(tmp_path)
    propose_fact(memory, rule="Client prefers PDF.", now=_T1)

    fresh = lint_workspace(tmp_path, now=datetime(2026, 9, 30, tzinfo=UTC))
    stale = lint_workspace(tmp_path, now=datetime(2026, 10, 15, tzinfo=UTC))

    assert not [item for item in fresh.findings if item.code == "stale-proposal"]
    [finding] = [item for item in stale.findings if item.code == "stale-proposal"]
    assert finding.group == "consolidation"
    assert not stale.has_hygiene  # a stale proposal is a candidate, not a defect
