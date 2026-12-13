"""Goal.md replaced Role.md: asked at setup, moved over on upgrade."""

from __future__ import annotations

from pathlib import Path

import pytest

from adapter.__main__ import main as adapter_main
from adapter.goal import (
    GOAL,
    NOT_SET,
    OLD_TEMPLATE_ROLE,
    ROLE,
    TEMPLATE,
    is_set,
    migrate_role,
    write_goal,
)
from adapter.init import init_workspace
from memory.lint import lint_workspace as lint

ROOT = Path(__file__).resolve().parents[2]
COACH = "# Role\n\n你是用户学习课程的学习教练。\n\n主要用中文讲解。\n"


def _old_workspace(tmp_path: Path, role: str) -> Path:
    """A workspace as init left it before #106: Role.md, no Goal.md."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    (workspace / GOAL).unlink()
    (workspace / ROLE).write_text(role, encoding="utf-8", newline="")
    return workspace


def test_the_template_carries_an_unset_goal_and_no_role() -> None:
    folder = ROOT / "template"
    assert (folder / GOAL).read_text(encoding="utf-8") == TEMPLATE
    assert not (folder / ROLE).exists()


def test_init_writes_the_goal_it_is_given(tmp_path: Path) -> None:
    init_workspace(tmp_path / "ws", goal="  Help me learn CS229 in Chinese.  ")

    text = (tmp_path / "ws" / GOAL).read_text(encoding="utf-8")
    assert "Help me learn CS229 in Chinese." in text and NOT_SET not in text
    assert text.startswith("# Goal\n")
    assert is_set(tmp_path / "ws")


def test_init_without_a_goal_says_the_agent_will_ask(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Not at a terminal, so nothing is asked: the run says what happens instead."""
    adapter_main(["init", str(tmp_path / "ws"), "--harness", "codex"])

    assert "goal: not set; the agent asks for it" in capsys.readouterr().out
    assert not is_set(tmp_path / "ws")


def test_init_asks_for_the_goal_at_a_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "Ship the app.")

    adapter_main(["init", str(tmp_path / "ws"), "--harness", "codex"])

    assert asked and "What is this workspace for?" in asked[0]
    assert "Ship the app." in (tmp_path / "ws" / GOAL).read_text(encoding="utf-8")


def test_init_does_not_ask_when_its_output_is_captured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent's shell may hand init a terminal for input while it reads the output."""
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked"))

    adapter_main(["init", str(tmp_path / "ws"), "--harness", "codex"])

    assert not is_set(tmp_path / "ws")


def test_init_goal_flag_is_not_asked_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked again"))

    adapter_main(["init", str(tmp_path / "ws"), "--harness", "codex", "--goal", "Write notes."])

    assert "Write notes." in (tmp_path / "ws" / GOAL).read_text(encoding="utf-8")


def test_write_goal_replaces_only_the_not_set_line(tmp_path: Path) -> None:
    (tmp_path / GOAL).write_text("# Goal\n\nMy own intro.\n\n(not set)\n", encoding="utf-8")

    write_goal(tmp_path, "Learn.")

    assert (tmp_path / GOAL).read_text(encoding="utf-8") == "# Goal\n\nMy own intro.\n\nLearn.\n"


def test_an_untouched_role_gives_way_to_an_unset_goal(tmp_path: Path) -> None:
    workspace = _old_workspace(tmp_path, OLD_TEMPLATE_ROLE)

    said = migrate_role(workspace)

    assert said and "untouched default" in said
    assert not (workspace / ROLE).exists()
    assert (workspace / GOAL).read_text(encoding="utf-8") == TEMPLATE


def test_an_untouched_role_written_on_windows_is_recognised(tmp_path: Path) -> None:
    workspace = _old_workspace(tmp_path, OLD_TEMPLATE_ROLE.replace("\n", "\r\n"))

    assert "untouched default" in (migrate_role(workspace) or "")


def test_the_operators_role_moves_whole_under_a_goal_heading(tmp_path: Path) -> None:
    workspace = _old_workspace(tmp_path, COACH)

    said = migrate_role(workspace)

    assert said == "Role.md is now Goal.md, your text kept as it was"
    assert not (workspace / ROLE).exists()
    assert (workspace / GOAL).read_text(encoding="utf-8") == COACH.replace("# Role", "# Goal", 1)
    assert is_set(workspace)


def test_a_role_with_its_own_heading_keeps_it(tmp_path: Path) -> None:
    workspace = _old_workspace(tmp_path, "Study coach.\n")

    migrate_role(workspace)

    assert (workspace / GOAL).read_text(encoding="utf-8") == "Study coach.\n"


def test_with_both_files_neither_is_touched(tmp_path: Path) -> None:
    workspace = _old_workspace(tmp_path, COACH)
    (workspace / GOAL).write_text("# Goal\n\nMine.\n", encoding="utf-8")

    said = migrate_role(workspace)

    assert said and "no longer read" in said
    assert (workspace / ROLE).read_text(encoding="utf-8") == COACH
    assert (workspace / GOAL).read_text(encoding="utf-8") == "# Goal\n\nMine.\n"


def test_materialize_moves_role_to_goal_and_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _old_workspace(tmp_path, COACH)

    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 0

    assert "goal: Role.md is now Goal.md, your text kept as it was" in capsys.readouterr().out
    assert "学习教练" in (workspace / GOAL).read_text(encoding="utf-8")
    assert not (workspace / ROLE).exists()


def test_a_refused_materialize_leaves_role_where_it_is(tmp_path: Path) -> None:
    """Every refusal comes before the first write, the move included."""
    workspace = _old_workspace(tmp_path, COACH)
    (workspace / "System.md").write_text("# System\n\nMy own rule.\n", encoding="utf-8")

    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 1

    assert (workspace / ROLE).read_text(encoding="utf-8") == COACH
    assert not (workspace / GOAL).exists()


def test_lint_names_a_role_left_without_a_goal(tmp_path: Path) -> None:
    workspace = _old_workspace(tmp_path, COACH)

    [found] = [f for f in lint(workspace).findings if f.code == "goal-missing"]

    assert "Role.md is no longer read" in found.detail


def test_lint_notes_an_unset_goal_and_not_a_set_one(tmp_path: Path) -> None:
    init_workspace(tmp_path / "unset")
    init_workspace(tmp_path / "set", goal="Learn.")

    assert any("(not set)" in note for note in lint(tmp_path / "unset").notes)
    assert not any("(not set)" in note for note in lint(tmp_path / "set").notes)
    assert not [f for f in lint(tmp_path / "set").findings if f.code == "goal-missing"]


def test_system_and_the_builtins_speak_of_the_goal_only() -> None:
    for name in ("System.md", "OPERATOR.md"):
        text = (ROOT / "template" / name).read_text(encoding="utf-8")
        assert "Goal.md" in text and "Role" not in text, name
    assert "(not set)" in (ROOT / "template" / "System.md").read_text(encoding="utf-8")
    for path in (ROOT / "template" / "skills" / "builtin").glob("*.md"):
        assert "Role" not in path.read_text(encoding="utf-8"), path.name
