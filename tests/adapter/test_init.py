"""Init copies the portable template then materializes the Cursor adapter."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from adapter.init import init_workspace
from memory.host import render

REPO = Path(__file__).resolve().parents[2]


def test_init_workspace_stands_portable_layout(tmp_path: Path) -> None:
    dest = tmp_path / "new-audit"
    init_workspace(dest)
    assert (dest / "System.md").is_file()
    assert (dest / "Goal.md").is_file()
    assert not (dest / "Role.md").exists()
    assert (dest / "knowledge.yaml").is_file()
    assert (dest / "OPERATOR.md").is_file()
    assert (dest / "skills").is_dir()
    assert (dest / "memory" / "traces").is_dir()
    assert (dest / "memory" / "scores").is_dir()
    assert (dest / "audit").is_dir()
    assert (dest / "work").is_dir()
    assert (dest / ".cursor" / "hooks.json").is_file()
    system = (dest / "System.md").read_text(encoding="utf-8").strip()
    agents = (dest / "AGENTS.md").read_text(encoding="utf-8")
    assert render(system) in agents
    operator = (dest / "OPERATOR.md").read_text(encoding="utf-8")
    assert "Domain-agnostic" in operator or "domain-agnostic" in operator.lower()
    assert "Revit MCP" not in operator
    assert "BIM Audit" not in operator


def test_init_workspace_omits_first_loop_project_facts(tmp_path: Path) -> None:
    dest = tmp_path / "fresh"
    init_workspace(dest)
    skill_files = list((dest / "skills").glob("*.md"))
    assert skill_files == []
    fact_yaml = [
        path for path in (dest / "memory").glob("*.yaml") if path.name != "graph.yaml"
    ]
    assert fact_yaml == []
    graph = dest / "memory" / "graph.yaml"
    assert graph.is_file()
    loaded_graph = yaml.safe_load(graph.read_text(encoding="utf-8"))
    assert loaded_graph.get("entities") == []
    assert loaded_graph.get("edges") == []
    loaded = yaml.safe_load((dest / "knowledge.yaml").read_text(encoding="utf-8"))
    sources = loaded.get("sources") or []
    # A fresh workspace carries none of a Role instance's data. Asserted
    # generically: naming the instance's own strings here would publish them.
    for source in sources:
        path = str(source.get("path") or "")
        assert not path.startswith(("/Users/", "/home/", "C:\\Users\\")), path
    goal = (dest / "Goal.md").read_text(encoding="utf-8")
    assert "(not set)" in goal
    assert "BIM manager" not in goal
    answer = dest / "audit" / "answer_key.yaml"
    if answer.is_file():
        assert ".rvt" not in answer.read_text(encoding="utf-8")


@pytest.mark.parametrize("marker", ["Goal.md", "Role.md"])
def test_init_workspace_refuses_a_workspace(tmp_path: Path, marker: str) -> None:
    """Role.md marks a workspace from before #106 as much as Goal.md marks one after."""
    dest = tmp_path / "taken"
    dest.mkdir()
    (dest / marker).write_text("# Mine\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        init_workspace(dest)
    assert (dest / marker).read_text(encoding="utf-8") == "# Mine\n"


def test_init_workspace_materializes_codex_not_cursor(tmp_path: Path) -> None:
    """`--harness codex` was accepted by the CLI, then silently stood a Cursor workspace."""
    dest = tmp_path / "codex-ws"
    init_workspace(dest, harness="codex")
    assert (dest / "AGENTS.md").is_file()
    assert (dest / ".codex" / "hooks.json").is_file()
    assert (dest / ".codex" / "hooks" / "write-trace.py").is_file()
    assert not (dest / ".cursor").exists()


def test_init_workspace_refuses_an_unknown_harness(tmp_path: Path) -> None:
    try:
        init_workspace(tmp_path / "ws", harness="windsurf")
    except ValueError:
        return
    raise AssertionError("an unknown harness must fail, not fall back to Cursor")


def test_init_workspace_ignores_bytecode(tmp_path: Path) -> None:
    """Every command writes `src/**/__pycache__`; tracked, it buried a real diff in noise."""
    dest = tmp_path / "ws"
    init_workspace(dest)
    assert "__pycache__/" in (dest / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_run_state_in_the_template_is_not_copied(tmp_path: Path) -> None:
    """A hook whose cwd was inside template/ staged a run there; init copied it along."""
    root = Path(__file__).resolve().parents[2]
    template = tmp_path / "framework" / "template"
    shutil.copytree(root / "template", template, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(root / "pyproject.toml", tmp_path / "framework" / "pyproject.toml")
    staging = template / "memory" / "traces" / ".staging"
    staging.mkdir(parents=True)
    (staging / "run-1.meta.json").write_text("{}", encoding="utf-8")
    (template / "memory" / "traces" / "hot-set.last").write_text("at: x\n", encoding="utf-8")
    journal = template / "memory" / "journal"
    journal.mkdir()
    (journal / "sess-1.jsonl").write_text('{"type": "turn"}\n', encoding="utf-8")

    workspace = tmp_path / "ws"
    init_workspace(workspace, template=template)

    traces = workspace / "memory" / "traces"
    assert sorted(path.name for path in traces.iterdir()) == [".gitkeep"]
    assert not (workspace / "memory" / "journal").exists()



def test_finder_metadata_at_the_template_root_is_not_copied(tmp_path: Path) -> None:
    """Folders were copied without `.DS_Store`; a file at the top was copied as it was."""
    template = tmp_path / "framework" / "template"
    shutil.copytree(REPO / "template", template, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(REPO / "pyproject.toml", tmp_path / "framework" / "pyproject.toml")
    (template / ".DS_Store").write_bytes(b"\x00")

    workspace = tmp_path / "ws"
    init_workspace(workspace, template=template)

    assert not (workspace / ".DS_Store").exists()
