"""Worker folders: fixed worktrees wired to the main workspace, wiring never committed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.brain.test_sprint import _git, make_repo

from adapter.antigravity import materialize_antigravity
from adapter.claude import materialize_claude
from adapter.codex import materialize_codex
from adapter.cursor import materialize_cursor
from adapter.init import init_workspace
from brain import POINTER, folders
from brain.sprint import start_sprint


@pytest.fixture
def sprint(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(ws, harness="claude")
    for wire in (materialize_codex, materialize_cursor, materialize_antigravity):
        wire(ws)
    return start_sprint(ws, "T", make_repo(tmp_path / "proj"))


@pytest.mark.parametrize("harness", ["claude", "codex", "cursor", "antigravity"])
def test_wiring_files_are_excluded(sprint, harness: str) -> None:
    folder = folders.prepare_folder(sprint, harness, "coder")
    assert folder == sprint.brain_root / f"{harness}-coder"
    assert _git(folder, "status", "--porcelain", "--untracked-files=all") == ""
    assert _git(folder, "rev-parse", "HEAD") == _git(sprint.target, "rev-parse", sprint.branch)


def test_pointer_written(sprint) -> None:
    folder = folders.prepare_folder(sprint, "codex", "coder")
    assert (folder / POINTER).read_text(encoding="utf-8").strip() == str(sprint.workspace)
    assert (folder / ".codex" / "hooks.json").is_file()
    assert (folder / "mem").is_file()


def test_cursor_folder_denies_push(sprint) -> None:
    folder = folders.prepare_folder(sprint, "cursor", "coder")
    assert "Shell(git push)" in (folder / ".cursor" / "cli.json").read_text(encoding="utf-8")


def test_reuse_keeps_work(sprint) -> None:
    folder = folders.prepare_folder(sprint, "claude", "coder")
    (folder / "new.py").write_text("y = 2\n", encoding="utf-8")
    assert folders.prepare_folder(sprint, "claude", "coder") == folder
    assert (folder / "new.py").is_file()


def test_switch_refuses_dirty_folder(sprint) -> None:
    folder = folders.prepare_folder(sprint, "claude", "coder")
    (folder / "a.py").write_text("x = 3\n", encoding="utf-8")
    with pytest.raises(folders.FolderBusyError):
        folders.switch_task(folder, sprint.task_branch("A"), sprint.branch)


def test_commit_partial_then_switch(sprint) -> None:
    folder = folders.prepare_folder(sprint, "claude", "coder")
    folders.switch_task(folder, sprint.task_branch("A"), sprint.branch)
    assert _git(folder, "branch", "--show-current") == "brain/t--A"
    assert folders.commit_partial(folder, "A") is None
    (folder / "a.py").write_text("x = 3\n", encoding="utf-8")

    sha = folders.commit_partial(folder, "A")

    assert sha and _git(folder, "log", "-1", "--format=%s") == "wip(A): handover"
    assert _git(folder, "show", "--name-only", "--format=", "HEAD") == "a.py"  # no wiring
    folders.switch_task(folder, sprint.task_branch("B"), sprint.branch)
    assert _git(folder, "branch", "--show-current") == "brain/t--B"


def test_unapproved_codex_folder_listed(sprint, tmp_path: Path) -> None:
    folder = folders.prepare_folder(sprint, "codex", "coder")
    config = tmp_path / "config.toml"
    config.write_text("", encoding="utf-8")
    assert folders.unapproved_codex_folders(sprint.brain_root, config=config) == [folder]

    key = f"{sprint.target}/.codex/hooks.json:stop:0:0"
    config.write_text(
        f'[projects."{folder}"]\ntrust_level = "trusted"\n'
        f'[hooks.state."{key}"]\ntrusted_hash = "x"\n',
        encoding="utf-8",
    )
    assert folders.unapproved_codex_folders(sprint.brain_root, config=config) == []


def test_unwired_harness_refused(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    init_workspace(ws, harness="claude")
    sprint = start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    with pytest.raises(folders.NotWiredError):
        folders.prepare_folder(sprint, "codex", "coder")
    assert not (sprint.brain_root / "codex-coder").exists()


def test_codex_reads_worktree_hooks_from_the_target_repo(sprint) -> None:
    """Codex loads a worktree's hooks from the repo it belongs to (seen live, 2026-12-19)."""
    folders.prepare_folder(sprint, "codex", "coder")
    placed = sprint.target / ".codex" / "hooks.json"
    assert "write-trace" in placed.read_text(encoding="utf-8")
    assert _git(sprint.target, "status", "--porcelain", "--untracked-files=all") == ""


def test_codex_keeps_the_targets_own_hooks(sprint) -> None:
    (sprint.target / ".codex").mkdir()
    (sprint.target / ".codex" / "hooks.json").write_text('{"hooks": {}}', encoding="utf-8")
    folders.prepare_folder(sprint, "codex", "coder")
    assert (sprint.target / ".codex" / "hooks.json").read_text(encoding="utf-8") == '{"hooks": {}}'


def test_trust_of_the_target_repo_counts(sprint, tmp_path: Path) -> None:
    """Codex trusts a worktree, and approves its hooks, through the repo it belongs to."""
    folder = folders.prepare_folder(sprint, "codex", "coder")
    config = tmp_path / "config.toml"
    config.write_text(
        f'[projects."{sprint.target}"]\ntrust_level = "trusted"\n'
        f'[hooks.state."{sprint.target}/.codex/hooks.json:stop:0:0"]\ntrusted_hash = "x"\n',
        encoding="utf-8",
    )
    assert folders.unapproved_codex_folders(sprint.brain_root, config=config) == []
    assert folders.codex_needs(sprint.brain_root, config=config) == {}
    config.write_text(f'[projects."{sprint.target}"]\ntrust_level = "trusted"\n', encoding="utf-8")
    assert folders.codex_needs(sprint.brain_root, config=config) == {folder: ["hooks"]}


def _older_claude_settings(workspace: Path) -> str:
    path = workspace / ".claude/settings.json"
    previous = json.loads(path.read_text())
    hooks = previous["hooks"]
    del hooks["SubagentStart"], hooks["SubagentStop"]
    hooks["PostToolUse"] = [
        g for g in hooks["PostToolUse"] if g.get("matcher") != "^(Agent|Task)$"
    ]
    hooks["SubagentStart"] = [{"hooks": [{"type": "command", "command": "my-hook"}]}]
    previous["permissions"] = {"allow": ["Bash(git *)"]}
    text = json.dumps(previous)
    path.write_text(text)
    return text


@pytest.mark.parametrize("tracked", [False, True])
def test_reused_claude_worker_adds_only_missing_child_hooks(tmp_path: Path, tracked: bool) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")
    previous = _older_claude_settings(workspace)
    target = make_repo(tmp_path / "target")
    if tracked:
        (target / ".claude").mkdir()
        (target / ".claude/settings.json").write_text(previous)
        _git(target, "add", ".claude/settings.json")
        _git(target, "commit", "-qm", "settings already tracked")
    sprint = start_sprint(workspace, "Check", target)
    worker = folders.prepare_folder(sprint, "claude")
    path = worker / ".claude/settings.json"
    assert path.read_text() == previous
    materialize_claude(workspace)
    source = workspace / ".claude/settings.json"
    main = json.loads(source.read_text())
    main["permissions"] = {"allow": ["Read"]}
    main["hooks"]["SubagentStart"].append({"hooks": [{"command": "other"}]})
    source.write_text(json.dumps(main))
    (worker / "a.py").write_text("operator change")
    before = _git(worker, "status", "--porcelain", "--untracked-files=all")

    folders.prepare_folder(sprint, "claude")
    result = json.loads(path.read_text())
    assert result["permissions"] == json.loads(previous)["permissions"]
    assert result["hooks"]["SubagentStart"] == main["hooks"]["SubagentStart"][:-1]
    assert result["hooks"]["SubagentStop"] == main["hooks"]["SubagentStop"]
    assert result["hooks"]["PostToolUse"] == main["hooks"]["PostToolUse"]
    assert _git(worker, "status", "--porcelain", "--untracked-files=all") == before
    assert "a.py" in before and "settings.json" not in before
    result["hooks"]["SubagentStop"][-1]["hooks"][0]["timeout"] = 30
    path.write_text(json.dumps(result))
    mtime = path.stat().st_mtime_ns
    folders.prepare_folder(sprint, "claude")
    assert path.stat().st_mtime_ns == mtime


@pytest.mark.parametrize("kind", ["missing", "corrupt", "unwired", "link", "other-command"])
def test_reused_claude_worker_skips_unrelated_or_unsafe_settings(sprint, kind: str) -> None:
    worker = folders.prepare_folder(sprint, "claude")
    path = worker / ".claude/settings.json"
    previous = _older_claude_settings(worker)
    if kind == "missing":
        path.unlink()
    if kind == "corrupt":
        path.write_text("{")
    if kind == "unwired":
        path.write_text('{"hooks": {"Stop": [{"hooks": [{"command":"custom"}]}]}}')
    if kind == "link":
        elsewhere = worker / "outside.json"
        path.rename(elsewhere)
        path.symlink_to(elsewhere)
    if kind == "other-command":
        source = sprint.workspace / ".claude/settings.json"
        main = json.loads(source.read_text())
        for event in ("SubagentStart", "SubagentStop", "PostToolUse"):
            main["hooks"][event][-1]["hooks"][0]["command"] = "other"
        source.write_text(json.dumps(main))
    before = path.read_bytes() if path.exists() else None
    folders.prepare_folder(sprint, "claude")
    assert (path.read_bytes() if path.exists() else None) == before
    if kind == "link":
        assert path.is_symlink() and path.read_text() == previous
