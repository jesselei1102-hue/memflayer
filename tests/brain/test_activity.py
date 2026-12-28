"""Gate and merge signals last only as long as the work and are observational."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from tests.brain.test_merge import _task_commit

from brain import folders, gate, git, merge
from brain.activity import activity, current_activity
from brain.sprint import Sprint, set_state, write_json

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX live board")


def test_gate_marker_only_during_checks(sprint: Sprint, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = folders.prepare_folder(sprint, "claude")
    folders.switch_task(folder, sprint.task_branch("A"), sprint.branch)
    seen = []

    def check(command: str, cwd: Path) -> tuple[int, str]:
        seen.append(current_activity(sprint))
        return 1, "failed"

    monkeypatch.setattr(gate, "_sh", check)
    assert not gate.gate(sprint, "A", folder=folder).passed
    assert seen == [("A", "gate")]
    assert current_activity(sprint) is None


def test_merge_marker_only_during_git(sprint: Sprint, monkeypatch: pytest.MonkeyPatch) -> None:
    _task_commit(sprint, "A", "x = 2\n")
    set_state(sprint, "A", "passed")
    original = git.run_git
    seen = []

    def observe(repo: Path, *args: str, check: bool = True) -> str:
        if current_activity(sprint):
            seen.append((args[0], current_activity(sprint)))
        return original(repo, *args, check=check)

    monkeypatch.setattr(git, "run_git", observe)
    assert merge.merge(sprint, "A")[0] == "merged"
    assert seen == [("merge", ("A", "merge"))]
    assert current_activity(sprint) is None


def test_stale_marker_is_ignored_and_exceptions_propagate(sprint: Sprint) -> None:
    path = sprint.folder / "activity.json"
    write_json(path, {"task": "A", "stage": "gate"})
    assert current_activity(sprint) is None
    assert path.exists()
    with pytest.raises(OSError, match="interrupted"), activity(sprint, "A", "merge"):
        assert current_activity(sprint) == ("A", "merge")
        raise OSError("interrupted")
    assert not path.exists()


def test_unwritable_marker_does_not_block_merge(sprint: Sprint) -> None:
    _task_commit(sprint, "A", "x = 2\n")
    set_state(sprint, "A", "passed")
    (sprint.folder / "activity.json").mkdir()
    assert merge.merge(sprint, "A")[0] == "merged"
    assert current_activity(sprint) is None
