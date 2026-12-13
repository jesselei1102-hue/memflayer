"""Layer 1 builtin Skills: parseable, active, Critical Thinking present, shared docs in sync."""

from __future__ import annotations

from pathlib import Path

import pytest

from skills import parse_skill

ROOT = Path(__file__).resolve().parents[2]
BUILTIN_DIRS = (ROOT / "template" / "skills" / "builtin",)
BUILTIN_IDS = ("research", "analyze", "brainstorm", "report")
SHARED_DOCS = ("_shared.md", "_routing.md")
CLAIM_LABELS = ("[FACT]", "[INFERENCE]", "[OPINION]", "[GAP]")


@pytest.mark.parametrize("skills_dir", BUILTIN_DIRS)
@pytest.mark.parametrize("skill_id", BUILTIN_IDS)
def test_builtin_skill_is_active_and_parses(skills_dir: Path, skill_id: str) -> None:
    skill = parse_skill(skills_dir / f"{skill_id}.md")

    assert skill.id == skill_id
    assert skill.status == "active"
    assert skill.source_runs == ("product:layer-1",)
    assert skill.memory_ids == ()


@pytest.mark.parametrize("skill_id", BUILTIN_IDS)
def test_builtin_skill_has_critical_thinking_and_points_to_shared(skill_id: str) -> None:
    body = parse_skill(BUILTIN_DIRS[0] / f"{skill_id}.md").procedure

    assert "## Critical Thinking" in body
    assert "_shared.md" in body
    assert "_routing.md" in body
    assert "Goal may override" in body
    assert "invent" in body.casefold()


@pytest.mark.parametrize("skill_id", BUILTIN_IDS)
def test_builtin_skill_heading_is_single_h1(skill_id: str) -> None:
    body = parse_skill(BUILTIN_DIRS[0] / f"{skill_id}.md").procedure
    first_line = body.splitlines()[0]

    assert first_line.startswith("# ")
    assert not first_line.startswith("# #")


def test_shared_doc_defines_unified_claim_labels() -> None:
    shared = (BUILTIN_DIRS[0] / "_shared.md").read_text(encoding="utf-8")

    for label in CLAIM_LABELS:
        assert f"`{label}`" in shared
    assert "Goal may override" in shared


def test_routing_doc_names_all_builtins() -> None:
    routing = (BUILTIN_DIRS[0] / "_routing.md").read_text(encoding="utf-8")

    for skill_id in BUILTIN_IDS:
        assert f"`{skill_id}`" in routing


