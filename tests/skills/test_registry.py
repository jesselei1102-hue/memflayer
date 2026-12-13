"""What exists and when each applies — the lookup System rule 5 needs."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from memory.lint import lint_workspace
from skills import confirm_skill, draft_skill, list_skills, parse_skill, retire_skill
from skills.__main__ import main as skills_main

ROOT = Path(__file__).resolve().parents[2]


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    (workspace / "skills" / "builtin").mkdir(parents=True)
    (workspace / "memory" / "episodes").mkdir(parents=True)
    (workspace / "memory" / "traces").mkdir()
    (workspace / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    (workspace / "memory" / "graph.yaml").write_text("entities: []\nedges: []\n", encoding="utf-8")
    for name in ("research", "report"):
        (workspace / "skills" / "builtin" / f"{name}.md").write_text(
            f"---\nid: {name}\nstatus: active\nsource_runs:\n- product:layer-1\n"
            f"memory_ids: []\ndescription: Built-in {name}.\n---\n\n# {name.title()}\n\n1. Do.\n",
            encoding="utf-8",
        )
    # Reference docs, not Skills — no frontmatter, parse_skill does not apply.
    (workspace / "skills" / "builtin" / "_routing.md").write_text("# Routing\n", encoding="utf-8")
    (workspace / "skills" / "builtin" / "_shared.md").write_text("# Shared\n", encoding="utf-8")
    return workspace


def _draft(workspace: Path, name: str, **kwargs: object) -> Path:
    path = workspace / "skills" / f"{name}.md"
    draft_skill(
        path,
        id=name,
        source_runs=["r1"],
        memory_ids=[],
        procedure=f"# {name}\n\n1. Do.\n",
        **{"description": f"Use for {name}.", **kwargs},  # type: ignore[arg-type]
    )
    return path


def test_a_skill_cannot_be_drafted_without_saying_when_to_use_it(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    with pytest.raises(ValueError, match="when to use it"):
        draft_skill(
            workspace / "skills" / "x.md",
            id="x",
            source_runs=["r1"],
            memory_ids=[],
            procedure="# X\n\n1. Do.\n",
            description="   ",
        )


def test_description_round_trips(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    path = _draft(workspace, "audit", description="Check one model's parameters.")

    assert parse_skill(path).description == "Check one model's parameters."


def test_skills_that_predate_the_field_still_load(tmp_path: Path) -> None:
    """Parsing keeps it optional so nothing already on disk breaks."""
    workspace = _workspace(tmp_path)
    path = workspace / "skills" / "legacy.md"
    path.write_text(
        "---\nid: legacy\nstatus: active\nsource_runs:\n- r1\nmemory_ids: []\n---\n"
        "\n# Legacy\n\n1. Do.\n",
        encoding="utf-8",
    )

    assert parse_skill(path).description is None


def test_project_skills_come_before_builtins(tmp_path: Path) -> None:
    """Rule 5's precedence, in the order the listing presents it."""
    workspace = _workspace(tmp_path)
    _draft(workspace, "audit")

    listed = list_skills(workspace)

    assert [item.layer for item in listed] == ["project", "builtin", "builtin"]
    assert listed[0].skill.id == "audit"


def test_reference_docs_are_not_treated_as_skills(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    ids = {item.skill.id for item in list_skills(workspace)}

    assert "_routing" not in ids and "_shared" not in ids


def test_retired_skills_are_hidden_unless_asked_for(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    path = _draft(workspace, "old")
    retire_skill(path)

    assert "old" not in {item.skill.id for item in list_skills(workspace)}
    assert "old" in {item.skill.id for item in list_skills(workspace, include_retired=True)}


def test_task_class_travels_with_the_listing(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _draft(workspace, "audit", task_class="abc123")

    listed = next(item for item in list_skills(workspace) if item.skill.id == "audit")

    assert listed.skill.task_class == "abc123"


def test_an_empty_workspace_reads_as_normal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = tmp_path / "bare"
    workspace.mkdir()

    assert skills_main(["list", "--workspace", str(workspace)]) == 0
    assert "normal state" in capsys.readouterr().out


def test_yaml_listing_is_machine_readable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)
    _draft(workspace, "audit")
    confirm_skill(workspace / "skills" / "audit.md")

    skills_main(["list", "--workspace", str(workspace), "--format", "yaml"])

    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload[0]["layer"] == "project"
    assert payload[0]["description"] == "Use for audit."


def test_lint_reports_a_skill_that_cannot_be_routed_to(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    path = workspace / "skills" / "legacy.md"
    path.write_text(
        "---\nid: legacy\nstatus: active\nsource_runs:\n- r1\nmemory_ids: []\n---\n"
        "\n# Legacy\n\n1. Do.\n",
        encoding="utf-8",
    )

    codes = {item.code for item in lint_workspace(workspace).findings}

    assert "skill-missing-description" in codes


def test_a_retired_skill_without_a_description_is_not_reported(tmp_path: Path) -> None:
    """It is not routable by design, so the finding would be noise."""
    workspace = _workspace(tmp_path)
    path = workspace / "skills" / "legacy.md"
    path.write_text(
        "---\nid: legacy\nstatus: retired\nsource_runs:\n- r1\nmemory_ids: []\n---\n"
        "\n# Legacy\n\n1. Do.\n",
        encoding="utf-8",
    )

    codes = {item.code for item in lint_workspace(workspace).findings}

    assert "skill-missing-description" not in codes


def test_every_shipped_builtin_is_routable() -> None:
    for item in list_skills(ROOT):
        assert item.skill.description, f"{item.skill.id} has no description"
