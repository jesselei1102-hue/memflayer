"""Workspace seam: the files a fresh workspace shows the operator, all from template/."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from adapter.init import init_workspace
from memory.host import render

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "template"


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("fresh") / "ws"
    init_workspace(folder, harness="cursor")
    return folder


def test_a_fresh_workspace_shows_goal_knowledge_skills_memory_and_the_adapter(
    workspace: Path,
) -> None:
    for name in ("Goal.md", "System.md", "knowledge.yaml", "AGENTS.md"):
        assert (workspace / name).is_file(), name
    assert (workspace / "skills" / "builtin").is_dir()
    assert (workspace / "memory").is_dir()
    assert (workspace / ".cursor" / "hooks.json").is_file()


def test_the_template_knowledge_yaml_is_an_empty_optional_stub() -> None:
    loaded = yaml.safe_load((TEMPLATE / "knowledge.yaml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    assert loaded.get("sources") == []


def test_operator_checklist_mentions_domain_mcp_install() -> None:
    checklist = (TEMPLATE / "OPERATOR.md").read_text(encoding="utf-8")
    assert "MCP" in checklist
    assert "answer_key" in checklist


def test_system_keeps_memory_to_commands_and_reports_in_work() -> None:
    """Memory is one-sentence YAML, not archives. The commands now enforce the shape,
    so System states only what they cannot: memory/ is never hand-edited, reports go to work/."""
    text = (TEMPLATE / "System.md").read_text(encoding="utf-8")
    assert "Never hand-edit `memory/`" in text
    assert "`work/`, never into Memory" in text


def test_system_stays_short() -> None:
    """System is short. A rule added means a sentence cut; this is the budget."""
    words = len((TEMPLATE / "System.md").read_text(encoding="utf-8").split())
    assert words <= 1000, f"System.md is {words} words; cut something before adding"


def test_agents_md_contains_portable_system_body(workspace: Path) -> None:
    """Codex and Cursor read AGENTS.md; Claude Code reads it through CLAUDE.md."""
    system = (TEMPLATE / "System.md").read_text(encoding="utf-8").strip()
    agents = (workspace / "AGENTS.md").read_text(encoding="utf-8")
    assert render(system) in agents
    assert not (workspace / ".cursor" / "rules" / "system.mdc").exists()
