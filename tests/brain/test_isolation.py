"""Task, branch and sprint isolation. Only the worker process is simulated."""

from __future__ import annotations

import pytest
import yaml
from tests.brain.test_sprint import _git as git
from tests.brain.test_sprint import make_repo

from adapter.init import init_workspace
from memory import graph, lifecycle
from memory.__main__ import main as memory_cli


@pytest.mark.parametrize(
    "command",
    [("link", "Alice", "manages", "Project"), ("forget", "--fact-key", "units")],
)
def test_worker_cannot_change_active_memory(tmp_path, monkeypatch, command):
    folder = tmp_path / "memory"
    folder.mkdir()
    fact = lifecycle.remember_fact(folder, rule="Use millimetres", fact_key="units")
    monkeypatch.setenv("MEMFLAYER_WORKER", "A-coder-1")
    code = memory_cli([*command, "--workspace", str(tmp_path)])
    assert lifecycle.parse_entry(fact.path).status == "active"
    if (folder / "graph.yaml").exists():
        assert not any(e.status == "active" for e in graph.parse_graph(folder / "graph.yaml").edges)
    assert code != 0


@pytest.fixture
def simulated(sprint, monkeypatch):
    """Exercise start/wait/gate/merge on real temporary Git worktrees with a fake worker."""
    import time

    from brain import runner, start
    from brain.sprint import write_json

    plan = sprint.folder / "tasks.yaml"
    data = yaml.safe_load(plan.read_text())
    data["tasks"].append({**data["tasks"][0], "id": "B"})
    plan.write_text(yaml.safe_dump(data))

    def fake_worker(s, run, argv, cwd, *, harness, **kwargs):
        task, role, _ = run.rsplit("-", 2)
        done = task != "B"
        write_json(
            runner.run_path(s, run),
            {
                "run": run,
                "task": task,
                "role": role,
                "harness": harness,
                "folder": str(cwd),
                "started": time.time(),
                "ended": time.time() if done else None,
                "stop": "finished" if done else None,
                "reply": "PASS\nMeets checks." if done else None,
            },
        )

    monkeypatch.setattr(runner, "spawn", fake_worker)

    def launch(task="A", role="coder"):
        start.start(
            sprint,
            task,
            role,
            installed=lambda _: True,
            command=lambda *a, **kw: ["fake-worker"],
        )

    launch()
    folder = sprint.brain_root / "claude-coder"
    (folder / "a.py").write_text("x = 2\n")
    git(folder, "commit", "-qam", "A ready")
    return sprint, folder, launch


def approve(simulated):
    from brain import status
    from brain.sprint import task_state

    s, _, launch = simulated
    status.wait(s, timeout_s=0)
    launch(role="auditor")
    status.wait(s, timeout_s=0)
    assert task_state(s, "A")["state"] == "passed"


def test_new_commit_needs_new_audit(simulated):
    from brain import gate, merge

    s, folder, _ = simulated
    approve(simulated)
    (folder / "a.py").write_text("x = 3\n")
    git(folder, "commit", "-qam", "new revision after review")
    assert gate.gate(s, "A").passed
    with pytest.raises(merge.MergeRefusedError):
        merge.merge(s, "A")


def test_wait_cannot_commit_another_tasks_work(simulated):
    from brain import start, status

    s, folder, launch = simulated
    with pytest.raises(start.StartRefusedError, match="reserved"):
        launch("B")
    status.wait(s, timeout_s=0)
    launch("B")
    assert git(folder, "branch", "--show-current") == s.task_branch("B")


def test_merge_checks_target_branch(simulated):
    from brain import merge

    s, _, _ = simulated
    approve(simulated)
    git(s.sprint_tree, "switch", "-qc", "unrelated")
    before = git(s.target, "rev-parse", "unrelated")
    with pytest.raises(merge.MergeRefusedError):
        merge.merge(s, "A")
    assert git(s.target, "rev-parse", "unrelated") == before


def test_next_sprint_after_completion(simulated):
    from brain import merge
    from brain.sprint import start_sprint

    s, _, _ = simulated
    plan = s.folder / "tasks.yaml"
    data = yaml.safe_load(plan.read_text())
    data["tasks"] = data["tasks"][:1]
    plan.write_text(yaml.safe_dump(data))
    approve(simulated)
    assert merge.merge(s, "A")[0] == "merged"
    git(s.target, "merge", "--no-ff", "--no-edit", s.branch)
    new = start_sprint(s.workspace, "second", s.target)
    assert git(new.sprint_tree, "branch", "--show-current") == new.branch


def test_worker_folder_handles_tracked_settings(tmp_path):
    from brain.folders import is_clean, prepare_folder
    from brain.sprint import start_sprint

    target = make_repo(tmp_path / "project")
    (target / ".claude").mkdir()
    (target / ".claude/settings.json").write_text("{}")
    git(target, "add", ".")
    git(target, "commit", "-qm", "tracked settings")
    ws = tmp_path / "ws"
    init_workspace(ws, harness="claude")
    s = start_sprint(ws, "first", target)
    folder = prepare_folder(s, "claude")
    assert is_clean(folder)


@pytest.mark.parametrize("check", ["usage", "journal"])
def test_sprints_keep_separate_records(tmp_path, check):
    from brain import harnesses, runner, status
    from brain.sprint import Sprint, write_json
    from journal.store import sessions

    traces = tmp_path / "memory/traces"
    traces.mkdir(parents=True)
    for topic, tokens in [("first", 10), ("second", 20)]:
        sprint = Sprint(tmp_path, topic, tmp_path)
        run = runner.run_id("A", "coder", 1)
        data = {
            "main": str(tmp_path),
            "topic": topic,
            "run": run,
            "harness": "cursor",
            "task": "A",
            "role": "coder",
            "stop": "finished",
            "ended": 100,
        }
        write_json(runner.run_path(sprint, run), data)
        marker = harnesses.mark("work on " + topic, topic=topic, run_id=run)
        trace = {"task_as_asked": marker, "usage": {"input_tokens": tokens}}
        (traces / f"{topic}.yaml").write_text(yaml.safe_dump(trace))
        runner._journal(data, {"type": "turn", "harness": "cursor", "said": marker})
        runner._journal(data, {"type": "end", "status": "completed", "reply": "review " + topic})
    if check == "usage":
        assert status._usage(sprint)[run]["in"] == 20
    else:
        assert len(sessions(tmp_path)) == 2


def test_pending_audit_cannot_approve_replacement_gate(simulated):
    from brain import gate, status
    from brain.sprint import task_state

    sprint, folder, launch = simulated
    status.wait(sprint, timeout_s=0)
    launch(role="auditor")
    (folder / "a.py").write_text("x = 7\n")
    assert gate.gate(sprint, "A").passed
    status.wait(sprint, timeout_s=0)
    assert task_state(sprint, "A")["state"] != "passed"


def test_wrong_branch_rejected_even_on_manual_gate(simulated):
    from brain import gate
    from brain.sprint import SprintError

    sprint, folder, _ = simulated
    git(folder, "switch", "-qc", "unrelated")
    (folder / "b.py").write_text("unfinished")
    before = git(folder, "rev-parse", "HEAD")
    with pytest.raises(SprintError):
        gate.gate(sprint, "A")
    assert git(folder, "rev-parse", "HEAD") == before
