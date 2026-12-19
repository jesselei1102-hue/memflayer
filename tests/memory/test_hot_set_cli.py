"""CLI seam: python -m memory hot-set (run-start selection)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from memory import record_edge, record_entity, record_entry
from memory.__main__ import main as memory_main

ROOT = Path(__file__).resolve().parents[2]


def _workspace(tmp_path: Path) -> Path:
    memory_dir = tmp_path / "memory"
    (memory_dir / "scores").mkdir(parents=True)
    record_entry(
        memory_dir / "length.yaml",
        id="sample-length-mm",
        rule="Length unit on the Sample model is mm.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )
    record_entry(
        memory_dir / "draft.yaml",
        id="unconfirmed",
        rule="Agent guessed the client prefers imperial.",
        scope="project",
        author="agent",
        created_at="2026-09-16T10:00:00+00:00",
        source_run="run-2",
    )
    graph = memory_dir / "graph.yaml"
    graph.write_text("entities: []\nedges: []\n", encoding="utf-8")
    record_entity(
        graph,
        id="sample-model",
        label="sample model",
        author="human",
        created_at="2026-09-16T00:00:00+00:00",
        tags=("revit",),
        fact_ids=("sample-length-mm",),
    )
    record_entity(
        graph,
        id="client-x",
        label="Client X",
        author="human",
        created_at="2026-09-17T00:00:00+00:00",
        tags=("client",),
    )
    record_edge(
        graph,
        id="e-client-owns-model",
        from_id="client-x",
        to_id="sample-model",
        rel="owns",
        author="human",
        created_at="2026-09-17T00:00:00+00:00",
    )
    (memory_dir / "scores" / "run-7.yaml").write_text(
        yaml.safe_dump(
            {
                "run_id": "run-7",
                "created_at": "2026-09-19T10:00:00+00:00",
                "summary": "Audited 30 rows; two unit mismatches.",
            }
        ),
        encoding="utf-8",
    )
    return memory_dir


def test_hot_set_text_reports_facts_and_activation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_dir = _workspace(tmp_path)

    code = memory_main(["hot-set", "--memory-dir", str(memory_dir), "--hints", "revit"])

    assert code == 0
    out = capsys.readouterr().out
    assert "sample-length-mm: Length unit on the Sample model is mm." in out
    # proposed Facts never reach the hot set (the confirm gate): they are listed only
    # as waiting for the operator, under a heading that says they are not Memory.
    facts, _, rest = out.partition("## Graph activation")
    assert "unconfirmed" not in facts
    waiting = rest.split("## Waiting for the operator", 1)[1].split("## Knowledge", 1)[0]
    assert "not Memory" in waiting and "fact:unconfirmed" in waiting
    assert "sample model" in out
    assert "client-x --owns--> sample-model" in out


def test_hot_set_leaves_out_a_graph_that_matches_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_dir = _workspace(tmp_path)

    assert memory_main(["hot-set", "--memory-dir", str(memory_dir), "--hints", "XCS229 GDA"]) == 0

    out = capsys.readouterr().out
    assert "Graph activation" not in out
    assert "no graph entities matched" not in out


def test_hot_set_explain_says_which_hint_matched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_dir = _workspace(tmp_path)

    code = memory_main(
        ["hot-set", "--memory-dir", str(memory_dir), "--hints", "revit other", "--explain"]
    )

    assert code == 0
    line = next(item for item in capsys.readouterr().out.splitlines() if "sample model" in item)
    assert "matched: revit" in line


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (["XCS229 GDA", "课程,笔记"], ("XCS229", "GDA", "课程", "笔记")),
        (["a b", " , "], ()),
        (["revit"], ("revit",)),
        (["课程\uff0c笔记"], ("课程", "笔记")),
    ],
)
def test_split_hints_splits_on_spaces_and_commas(raw: list[str], expected: tuple[str, ...]) -> None:
    from memory.__main__ import _split_hints

    assert _split_hints(raw) == expected


def test_hot_set_yaml_is_machine_readable_and_lists_loaded_ids(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_dir = _workspace(tmp_path)

    code = memory_main(
        ["hot-set", "--memory-dir", str(memory_dir), "--hints", "revit", "--format", "yaml"]
    )

    assert code == 0
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["loaded_memory_ids"] == ["sample-length-mm"]
    assert payload["graph_activation"]["lines"][0]["entity_id"] == "sample-model"
    assert payload["graph_activation"]["truncated"] is False


def test_hot_set_notes_the_facts_it_loaded_for_the_trace(tmp_path: Path) -> None:
    memory_dir = _workspace(tmp_path)

    assert memory_main(["hot-set", "--memory-dir", str(memory_dir), "--hints", "revit"]) == 0

    state = yaml.safe_load((memory_dir / "traces" / "hot-set.last").read_text(encoding="utf-8"))
    assert state["fact_ids"] == ["sample-length-mm"]


@pytest.mark.parametrize("graph", [None, "entities: []\nedges: []\n"])
def test_a_hot_set_with_no_graph_says_nothing_about_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], graph: str | None
) -> None:
    """The graph is built only when the operator asks (2026-09-27). In 20 real agent
    workspaces it was always empty, and every hot set still printed a section and a
    "no graph entities matched" warning, which Codex relayed to the operator."""
    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    record_entry(
        memory_dir / "unit.yaml",
        id="unit-mm",
        rule="Length unit is mm.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )

    if graph is not None:
        (memory_dir / "graph.yaml").write_text(graph, encoding="utf-8")

    code = memory_main(["hot-set", "--memory-dir", str(memory_dir), "--hints", "anything"])

    out = capsys.readouterr().out
    assert code == 0
    assert "Length unit is mm." in out
    assert "Graph" not in out and "graph" not in out


def test_hot_set_on_a_workspace_with_no_yaml_facts_reports_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The Dummy failure mode: learnings written as JSON under episodes/ are not Facts."""
    memory_dir = tmp_path / "memory"
    (memory_dir / "episodes" / "active").mkdir(parents=True)
    (memory_dir / "episodes" / "active" / "note.json").write_text(
        '{"rule": "operator prefers metric"}', encoding="utf-8"
    )

    code = memory_main(["hot-set", "--memory-dir", str(memory_dir)])

    assert code == 0
    out = capsys.readouterr().out
    assert "## Facts (0)" in out
    assert "- (none)" in out


def test_hot_set_missing_memory_dir_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = memory_main(["hot-set", "--memory-dir", str(tmp_path / "nope")])

    assert code == 1
    assert "memory directory not found" in capsys.readouterr().err


def test_the_one_command_a_run_always_makes_says_what_else_it_needs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """In the dummy's Devin sessions the agent ran hot-set every time and never ran review or
    knowledge list. So hot-set carries both, and the one line about handed-over material."""
    memory_dir = _workspace(tmp_path)
    (tmp_path / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (tmp_path / "knowledge.yaml").write_text(
        "sources:\n- id: guide\n  type: docs\n  name: Design guide\n  path: guide.md\n"
        "- id: gone\n  type: docs\n  name: Moved away\n  path: missing.pdf\n",
        encoding="utf-8",
    )

    memory_main(["hot-set", "--memory-dir", str(memory_dir)])

    out = capsys.readouterr().out
    assert "## Knowledge (2 declared)" in out
    assert "- guide (docs): Design guide — file" in out
    assert "gone (docs): Moved away" in out and "[UNREACHABLE]" in out
    assert "`knowledge add <path>" in out and "pypdf" in out


def test_only_three_waiting_items_are_shown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_dir = _workspace(tmp_path)
    for n in range(4):
        record_entry(
            memory_dir / f"p{n}.yaml",
            id=f"p{n}",
            rule=f"Guess {n}.",
            scope="project",
            author="agent",
            created_at=f"2026-09-2{n}T10:00:00+00:00",
            source_run="r",
        )

    memory_main(["hot-set", "--memory-dir", str(memory_dir)])

    out = capsys.readouterr().out
    assert "## Waiting for the operator (5)" in out
    assert "… and 2 more (`memory review`)" in out


def test_a_broken_knowledge_file_is_a_warning_not_a_failed_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_dir = _workspace(tmp_path)
    (tmp_path / "knowledge.yaml").write_text("sources: {not: a list}\n", encoding="utf-8")

    assert memory_main(["hot-set", "--memory-dir", str(memory_dir)]) == 0
    out = capsys.readouterr().out
    assert "## Knowledge (0 declared)" in out
    assert "`sources` must be a list" in out.split("## Warnings", 1)[1]


def test_yaml_carries_the_same(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    memory_dir = _workspace(tmp_path)

    memory_main(["hot-set", "--memory-dir", str(memory_dir), "--format", "yaml"])

    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["waiting"] == [
        {"id": "fact:unconfirmed", "sentence": "Agent guessed the client prefers imperial."}
    ]
    assert payload["knowledge"] == [] and "knowledge add" in payload["hand_over"]


def test_hot_set_lists_the_skills_to_pick_from(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Claude Code run organised a regulation without ever running `skills list`.

    Rule 5 asks for it; hot-set is the command every run makes, so it carries the list.
    """
    import shutil

    memory_dir = _workspace(tmp_path)
    shutil.copytree(ROOT / "template" / "skills" / "builtin", tmp_path / "skills" / "builtin")

    memory_main(["hot-set", "--memory-dir", str(memory_dir)])

    out = capsys.readouterr().out
    assert "## Skills (5) — pick one for this task before starting" in out
    assert "- research (builtin): Look something up" in out
    assert "RTF or Word file is not text" in out

    memory_main(["hot-set", "--memory-dir", str(memory_dir), "--format", "yaml"])
    skills = yaml.safe_load(capsys.readouterr().out)["skills"]
    expected = {"analyze", "brain", "brainstorm", "report", "research"}
    assert {item["id"] for item in skills} == expected


def test_hot_set_without_skills_says_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_dir = _workspace(tmp_path)

    memory_main(["hot-set", "--memory-dir", str(memory_dir)])

    assert "## Skills (0) — pick one for this task before starting\n- (none)" in (
        capsys.readouterr().out
    )
