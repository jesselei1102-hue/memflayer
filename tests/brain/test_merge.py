"""merge: a passed task into the sprint branch; main is never touched."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from tests.brain.test_sprint import _git, make_repo

from brain import merge as bm
from brain.sprint import read_state, start_sprint, write_json, write_state


@pytest.fixture
def sprint(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    s = start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    data = yaml.safe_load((s.folder / "tasks.yaml").read_text(encoding="utf-8"))
    data["tasks"] = [{"id": t, "goal": "g", "acceptance": ["c"], "coder": "claude",
                      "auditor": "codex"} for t in ("A", "B")]
    (s.folder / "tasks.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return s


def _task_commit(sprint, task: str, text: str) -> None:
    """Commit `a.py = text` on the task's branch, from the sprint branch, without a checkout."""
    repo = sprint.target
    branch = sprint.task_branch(task)
    _git(repo, "branch", branch, sprint.branch)
    tree = Path(repo.parent / f"wt-{task}")
    _git(repo, "worktree", "add", "-q", str(tree), branch)
    (tree / "a.py").write_text(text, encoding="utf-8")
    _git(tree, "commit", "-qam", f"task {task}")
    write_json(sprint.folder / "audits" / f"{task}.json",
               {"passed": True, "commit": _git(tree, "rev-parse", "HEAD"),
                "run": f"{task}-auditor-1"})
    write_json(sprint.folder / "gate" / f"{task}.json",
               {"passed": True, "commit": _git(tree, "rev-parse", "HEAD")})  # what the gate tested


def test_merge_requires_passed(sprint) -> None:
    _task_commit(sprint, "A", "x = 2\n")
    with pytest.raises(bm.MergeRefusedError, match="passed"):
        bm.merge(sprint, "A")


def test_merge_then_final_command(sprint) -> None:
    _task_commit(sprint, "A", "x = 2\n")
    write_state(sprint, {"A": {"state": "passed", "failures": 0},
                         "B": {"state": "merged", "failures": 0}})
    outcome, note = bm.merge(sprint, "A")
    assert outcome == "merged"
    assert (sprint.sprint_tree / "a.py").read_text(encoding="utf-8") == "x = 2\n"
    assert read_state(sprint)["A"]["state"] == "merged"
    assert f"git -C {sprint.target} merge --no-ff {sprint.branch}" in note


def test_conflict_aborts_and_counts(sprint) -> None:
    _task_commit(sprint, "A", "x = 2\n")
    _task_commit(sprint, "B", "x = 3\n")
    write_state(sprint, {"A": {"state": "passed", "failures": 0},
                         "B": {"state": "passed", "failures": 0}})
    assert bm.merge(sprint, "A")[0] == "merged"

    outcome, note = bm.merge(sprint, "B")

    assert outcome == "conflict" and "a.py" in note
    assert read_state(sprint)["B"] == {"state": "conflict", "failures": 1}
    assert _git(sprint.sprint_tree, "status", "--porcelain") == ""
    assert (sprint.sprint_tree / "a.py").read_text(encoding="utf-8") == "x = 2\n"


def test_main_untouched(sprint) -> None:
    before = _git(sprint.target, "rev-parse", "main")
    _task_commit(sprint, "A", "x = 2\n")
    write_state(sprint, {"A": {"state": "passed", "failures": 0}})
    bm.merge(sprint, "A")
    assert _git(sprint.target, "rev-parse", "main") == before
    assert _git(sprint.target, "branch", "--show-current") == "main"
    assert (sprint.target / "a.py").read_text(encoding="utf-8") == "x = 1\n"


def test_cli_merge(sprint, capsys) -> None:
    from brain.__main__ import main

    _task_commit(sprint, "A", "x = 2\n")
    assert main(["merge", "A"], workspace=sprint.workspace) == 1
    assert "only a task that passed" in capsys.readouterr().err
    write_state(sprint, {"A": {"state": "passed", "failures": 0}})
    assert main(["merge", "A"], workspace=sprint.workspace) == 0
    assert "still to merge: B" in capsys.readouterr().out
