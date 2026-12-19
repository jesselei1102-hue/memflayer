"""The brain skill ships in every workspace; Claude Code finds it as /brain."""

from __future__ import annotations

from pathlib import Path

from adapter.claude import materialize_claude
from adapter.init import init_workspace

ROOT = Path(__file__).resolve().parents[2]


def test_claude_materialize_writes_brain_skill(tmp_path: Path) -> None:
    init_workspace(tmp_path / "ws", harness="claude")
    skill = tmp_path / "ws" / ".claude" / "skills" / "brain" / "SKILL.md"
    text = skill.read_text(encoding="utf-8")
    assert text.startswith("---\nname: brain\n")
    assert "skills/builtin/brain.md" in text
    materialize_claude(tmp_path / "ws")  # again: same file, no error
    assert skill.read_text(encoding="utf-8") == text


def test_workspace_carries_the_brain_procedure_and_worker_rule(tmp_path: Path) -> None:
    init_workspace(tmp_path / "ws", harness="codex")
    ws = tmp_path / "ws"
    assert "./mem brain start-sprint" in (ws / "skills" / "builtin" / "brain.md").read_text()
    assert "`brain`" in (ws / "skills" / "builtin" / "_routing.md").read_text()
    assert (ws / "src" / "brain" / "__main__.py").is_file()


def test_every_brain_command_in_the_skill_exists() -> None:
    import re

    from brain.__main__ import main

    text = (ROOT / "template" / "skills" / "builtin" / "brain.md").read_text(encoding="utf-8")
    used = set(re.findall(r"\./mem brain ([a-z-]+)", text))
    assert used >= {"start-sprint", "start", "wait", "result", "merge", "status", "stop", "roster"}
    for command in used:
        try:
            main([command, "--help"])
        except SystemExit as done:
            assert done.code == 0, command


def test_worker_rules_travel_in_the_prompts(tmp_path: Path) -> None:
    """System.md has no room (1000 words); each worker's prompt carries its rules instead."""
    import yaml
    from tests.brain.test_sprint import make_repo

    from brain import prompts
    from brain.sprint import start_sprint

    ws = tmp_path / "ws"
    ws.mkdir()
    sprint = start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    task = {"id": "A", "goal": "g", "acceptance": ["c"], "coder": "codex", "auditor": "claude"}
    (sprint.folder / "tasks.yaml").write_text(
        yaml.safe_dump({"topic": "T", "target": str(sprint.target), "tasks": [task]}),
        encoding="utf-8")
    coder = prompts.coder(task, sprint)
    rules = ("Do not ask the operator", "Do not push", "memory propose", "report for the brain")
    for rule in rules:
        assert rule in coder
    auditor = prompts.auditor(task, sprint, Path("d"), Path("g"), Path("f"))
    for rule in ("Do not edit any file", "Do not write Memory", "exactly PASS or FAIL"):
        assert rule in auditor
