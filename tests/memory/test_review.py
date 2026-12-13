"""The confirmation surface: five stores, one command (tickets 01, 02)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from memory import (
    confirm_episode,
    parse_episode,
    parse_graph,
    record_edge,
    record_entity,
    record_entry,
    record_episode,
    retire_episode,
    retire_graph_item,
)
from memory.__main__ import main as memory_main
from memory.review import collect_pending, resolve
from skills import draft_skill, parse_skill, retire_skill


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    memory = workspace / "memory"
    (memory / "episodes").mkdir(parents=True)
    (workspace / "skills").mkdir()
    record_entry(
        memory / "unit.yaml",
        id="length-unit-mm",
        rule="Length unit on the Sample model is mm.",
        scope="project",
        author="agent",
        created_at="2026-09-20T10:00:00+08:00",
        source_run="win-01",
    )
    record_entry(
        memory / "quota.yaml",
        id="daily-quota",
        rule="Daily export quota is 2000 rows.",
        scope="project",
        author="human",
        created_at="2026-09-21T10:00:00+08:00",
        source_run="win-04",
    )
    record_episode(
        memory / "episodes" / "mm.yaml",
        id="treated-length-as-mm",
        rule="On win-01 we treated length as mm without confirming.",
        observed_at="2026-09-20T11:00:00+08:00",
        source_run="win-01",
        author="agent",
    )
    graph = memory / "graph.yaml"
    graph.write_text("entities: []\nedges: []\n", encoding="utf-8")
    record_entity(
        graph,
        id="sample-model",
        label="sample model",
        author="agent",
        created_at="2026-09-20T12:00:00+08:00",
        fact_ids=("length-unit-mm",),
    )
    record_edge(
        graph,
        id="e-model-uses-mm",
        from_id="sample-model",
        to_id="length-unit",
        rel="uses",
        author="agent",
        created_at="2026-09-20T12:00:00+08:00",
    )
    draft_skill(
        workspace / "skills" / "params.md",
        id="single-model-parameters-only",
        source_runs=["win-02", "win-03"],
        memory_ids=["length-unit-mm"],
        procedure="# Check a single model's parameters only\n\n1. Read the list.\n",
        description="When this kind of work comes back.",
    )
    return workspace


# --- ticket 01: the lifecycle gaps ---------------------------------------


def test_every_store_can_be_confirmed_and_rejected(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    episode = workspace / "memory" / "episodes" / "mm.yaml"
    skill = workspace / "skills" / "params.md"
    graph = workspace / "memory" / "graph.yaml"

    assert confirm_episode(episode).status == "active"
    assert retire_episode(episode).status == "retired"
    assert retire_skill(skill).status == "retired"
    assert retire_graph_item(graph, kind="entity", id="sample-model").status == "retired"
    assert retire_graph_item(graph, kind="edge", id="e-model-uses-mm").status == "retired"


def test_confirming_a_retired_episode_raises(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    episode = workspace / "memory" / "episodes" / "mm.yaml"
    retire_episode(episode)

    with pytest.raises(ValueError, match="retired"):
        confirm_episode(episode)


def test_retiring_twice_is_a_no_op(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    episode = workspace / "memory" / "episodes" / "mm.yaml"

    retire_episode(episode)

    assert retire_episode(episode).status == "retired"
    assert parse_episode(episode).status == "retired"


def test_a_retired_entity_leaves_the_activation_set(tmp_path: Path) -> None:
    from memory import activate_graph

    workspace = _workspace(tmp_path)
    graph = workspace / "memory" / "graph.yaml"
    from memory import confirm_graph_item

    confirm_graph_item(graph, kind="entity", id="sample-model")
    hints = ("sample",)
    assert [line.entity_id for line in activate_graph(graph, task_hints=hints).lines] == [
        "sample-model"
    ]

    retire_graph_item(graph, kind="entity", id="sample-model")

    assert activate_graph(graph, task_hints=hints).lines == ()


# --- ticket 02: the command ----------------------------------------------


def test_pending_covers_five_stores_and_excludes_operator_stated_facts(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)

    pending = collect_pending(workspace)

    assert [item.qualified_id for item in pending] == [
        "fact:length-unit-mm",
        "episode:treated-length-as-mm",
        "entity:sample-model",
        "edge:e-model-uses-mm",
        "skill:single-model-parameters-only",
    ]
    # What the operator stated is already active and must never appear here.
    assert "daily-quota" not in {item.id for item in pending}


def test_bare_id_resolves_when_unambiguous(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    assert resolve(workspace, "length-unit-mm").kind == "fact"


def test_ambiguous_bare_id_is_refused_with_candidates(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    record_entity(
        workspace / "memory" / "graph.yaml",
        id="length-unit-mm",
        label="Collides with the Fact id",
        author="agent",
        created_at="2026-09-20T13:00:00+08:00",
    )

    with pytest.raises(ValueError) as caught:
        resolve(workspace, "length-unit-mm")

    assert "fact:length-unit-mm" in str(caught.value)
    assert "entity:length-unit-mm" in str(caught.value)


def test_confirm_and_reject_change_the_files_on_disk(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)

    code = memory_main(
        [
            "review",
            "--workspace",
            str(workspace),
            "--confirm",
            "fact:length-unit-mm",
            "entity:sample-model",
        ]
    )
    assert code == 0
    assert memory_main(
        ["review", "--workspace", str(workspace), "--reject", "episode:treated-length-as-mm"]
    ) == 0
    capsys.readouterr()

    facts = yaml.safe_load((workspace / "memory" / "unit.yaml").read_text(encoding="utf-8"))
    assert facts["status"] == "active"
    assert parse_episode(workspace / "memory" / "episodes" / "mm.yaml").status == "retired"
    graph = parse_graph(workspace / "memory" / "graph.yaml")
    assert graph.entity("sample-model").status == "active"
    assert [item.qualified_id for item in collect_pending(workspace)] == [
        "edge:e-model-uses-mm",
        "skill:single-model-parameters-only",
    ]


def test_unknown_id_is_an_error_naming_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)

    code = memory_main(["review", "--workspace", str(workspace), "--confirm", "nope"])

    assert code == 1
    assert "nope" in capsys.readouterr().err


def test_an_already_active_item_cannot_be_confirmed_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)
    memory_main(["review", "--workspace", str(workspace), "--confirm", "fact:length-unit-mm"])
    capsys.readouterr()

    code = memory_main(
        ["review", "--workspace", str(workspace), "--confirm", "fact:length-unit-mm"]
    )

    assert code == 1


def test_nothing_pending_reads_as_normal_not_as_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = tmp_path / "ws"
    (workspace / "memory").mkdir(parents=True)

    code = memory_main(["review", "--workspace", str(workspace)])

    assert code == 0
    out = capsys.readouterr().out
    assert "Nothing is waiting" in out
    assert "normal state" in out


def test_yaml_format_is_machine_readable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)

    memory_main(["review", "--workspace", str(workspace), "--format", "yaml"])

    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload[0]["id"] == "fact:length-unit-mm"
    assert payload[0]["kind"] == "fact"
    assert "sentence" in payload[0] and "provenance" in payload[0]


def test_there_is_no_flag_that_confirms_without_naming_items() -> None:
    """A batch yes over unread items is the confirm gate in form only."""
    from memory.__main__ import _parser

    review = _parser()._subparsers._group_actions[0].choices["review"]  # type: ignore[union-attr]
    flags = {option for action in review._actions for option in action.option_strings}

    assert "--all" not in flags
    assert "--yes" not in flags


def test_rejected_items_are_retired_not_deleted(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    memory_main(
        ["review", "--workspace", str(workspace), "--reject", "skill:single-model-parameters-only"]
    )

    path = workspace / "skills" / "params.md"
    assert path.is_file()
    assert parse_skill(path).status == "retired"
