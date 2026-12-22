"""start-sprint: a sprint branch, a sprint worktree beside the target, a sprint folder."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from brain import sprint as sp


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "t@example.com")
    _git(path, "config", "user.name", "t")
    (path / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(path, "add", "a.py")
    _git(path, "commit", "-qm", "first")
    return path


def test_slug() -> None:
    assert sp.slug("Export Feature / v2") == "export-feature-v2"
    assert len(sp.slug("a" * 80)) == 40
    with pytest.raises(ValueError):
        sp.slug(" / ")


def test_start_sprint_makes_branch_tree_and_folder(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    target = make_repo(tmp_path / "proj")

    sprint = sp.start_sprint(ws, "Export Feature", target)

    assert sprint.branch == "brain/export-feature"
    assert _git(target, "branch", "--list", sprint.branch)
    assert sprint.sprint_tree == tmp_path / "proj.brain" / "sprints" / "export-feature"
    assert _git(sprint.sprint_tree, "branch", "--show-current") == "brain/export-feature"
    assert _git(target, "branch", "--show-current") == "main"
    assert sprint.folder == ws / "work" / "export-feature" / "_sprint"
    tasks = yaml.safe_load((sprint.folder / "tasks.yaml").read_text(encoding="utf-8"))
    assert tasks["topic"] == "Export Feature"
    assert tasks["target"] == str(target)
    assert tasks["models"] == {}
    assert tasks["tasks"] == []
    assert (sprint.folder / "plan.md").is_file()


def test_refuses_non_git_target(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(sp.SprintError, match="not a git repo"):
        sp.start_sprint(ws, "t", plain)


def test_rerun_is_idempotent(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    target = make_repo(tmp_path / "proj")
    first = sp.start_sprint(ws, "Topic", target)
    (first.folder / "plan.md").write_text("my plan\n", encoding="utf-8")

    again = sp.start_sprint(ws, "Topic", target)

    assert again == first
    assert (again.folder / "plan.md").read_text(encoding="utf-8") == "my plan\n"
    assert sp.load_sprint(ws, "Topic") == first


def _write_tasks(sprint: sp.Sprint, tasks: list[dict]) -> None:
    data = yaml.safe_load((sprint.folder / "tasks.yaml").read_text(encoding="utf-8"))
    data["tasks"] = tasks
    (sprint.folder / "tasks.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def _task(**over: object) -> dict:
    task = {"id": "A", "goal": "g", "acceptance": ["c"], "coder": "codex", "auditor": "cursor"}
    task.update(over)
    return task


def test_load_tasks_rejects_same_coder_and_auditor(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    sprint = sp.start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    _write_tasks(sprint, [_task(auditor="codex")])
    with pytest.raises(sp.SprintError, match="auditor"):
        sp.load_tasks(sprint)


def test_load_tasks_rejects_duplicate_ids_and_unknown_harness(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    sprint = sp.start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    _write_tasks(sprint, [_task(), _task()])
    with pytest.raises(sp.SprintError, match="id"):
        sp.load_tasks(sprint)
    _write_tasks(sprint, [_task(coder="gemini")])
    with pytest.raises(sp.SprintError, match="coder"):
        sp.load_tasks(sprint)
    _write_tasks(sprint, [_task()])
    assert sp.load_tasks(sprint)["tasks"][0]["id"] == "A"


def test_failures_make_a_task_hard_at_two(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    sprint = sp.start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    assert sp.read_state(sprint) == {}
    sp.write_state(sprint, {"A": {"state": "coding", "failures": 0}})

    assert sp.add_failure(sprint, "A") == 1
    assert sp.read_state(sprint)["A"]["state"] == "coding"
    assert sp.add_failure(sprint, "A") == 2
    assert sp.read_state(sprint)["A"] == {"state": "hard", "failures": 2}
    json.loads((sprint.folder / "tasks-state.json").read_text(encoding="utf-8"))


def test_cli_start_sprint_prints_the_folder(tmp_path: Path, capsys) -> None:
    from brain.__main__ import main

    ws = tmp_path / "ws"
    ws.mkdir()
    target = make_repo(tmp_path / "proj")
    assert main(["start-sprint", "T", "--target", str(target)], workspace=ws) == 0
    assert str(ws / "work" / "t" / "_sprint") in capsys.readouterr().out
    assert main(["start-sprint", "T", "--target", str(tmp_path)], workspace=ws) == 1


def test_load_tasks_validates_and_resolves_models(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    sprint = sp.start_sprint(ws, "T", make_repo(tmp_path / "proj"))

    def write_raw(extra: dict, tasks: list[dict]) -> None:
        base = yaml.safe_load((sprint.folder / "tasks.yaml").read_text(encoding="utf-8"))
        base.update(extra)
        base["tasks"] = tasks
        (sprint.folder / "tasks.yaml").write_text(yaml.safe_dump(base), encoding="utf-8")

    write_raw({"models": {"unknown": "m"}}, [_task()])
    with pytest.raises(sp.SprintError, match="unknown harness"):
        sp.load_tasks(sprint)

    write_raw({"models": {"codex": "--bad"}}, [_task()])
    with pytest.raises(sp.SprintError, match="must not start with '-'"):
        sp.load_tasks(sprint)

    write_raw({"models": {"codex": "gpt-5.3-codex", "cursor": "auto", "claude": ""}}, [
        _task(coder="codex", auditor="cursor", backup="claude", coder_model="gpt-5.3-codex-high")
    ])
    loaded = sp.load_tasks(sprint)
    task = loaded["tasks"][0]
    assert loaded["models"] == {"codex": "gpt-5.3-codex", "cursor": "auto"}
    # Precedence: CLI override > task role_model (same harness) > sprint models[harness]
    assert sp.resolve_model(loaded, task, "coder", "codex", override="o3") == "o3"
    assert sp.resolve_model(loaded, task, "coder", "codex") == "gpt-5.3-codex-high"
    # Switching to backup harness must NOT inherit primary coder's coder_model.
    assert sp.resolve_model(loaded, task, "coder", "cursor") == "auto"
    assert sp.resolve_model(loaded, task, "coder", "claude") is None
    assert sp.resolve_model(loaded, task, "auditor", "cursor") == "auto"
