"""init and materialize never replace what the operator wrote.

Found 2026-11-22 installing into an existing project: seven of its files were replaced, with
no backup and exit 0. An upgrade did it too: the runtime's restamp recorded an edited
System.md as the framework's own, and the next step replaced it.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from adapter.__main__ import main as adapter_main
from adapter.init import init_workspace
from adapter.preflight import run_preflight, wired_hooks
from adapter.vendor import tree_hash, write_stamp

ROOT = Path(__file__).resolve().parents[2]


def _put(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def _workspace(tmp_path: Path, harness: str = "codex") -> Path:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness=harness)
    return workspace


def _materialize(workspace: Path, *more: str) -> int:
    return adapter_main(["materialize", str(workspace), "--harness", "all", *more])


def _runtime_is_older(workspace: Path) -> None:
    """As an older framework left it: other bytes in src/, and a stamp that matches them."""
    import yaml

    _put(workspace, "src/traces/older.py", "OLD = True\n")
    stamp_path = workspace / "src" / "VERSION.yaml"
    stamp = yaml.safe_load(stamp_path.read_text(encoding="utf-8"))
    stamp["tree_hash"] = tree_hash(workspace / "src")
    stamp_path.write_text(yaml.safe_dump(stamp), encoding="utf-8")
    view = workspace / "src" / "traces" / "view.py"
    view.write_text(view.read_text(encoding="utf-8") + "# older\n", encoding="utf-8")
    stamp["tree_hash"] = tree_hash(workspace / "src")
    stamp_path.write_text(yaml.safe_dump(stamp), encoding="utf-8")


# --- init into a folder that already holds a project -----------------------


@pytest.mark.parametrize(
    "name",
    [
        "System.md",
        "OPERATOR.md",
        "knowledge.yaml",
        "mem",
        "mem.cmd",
        "memory/graph.yaml",
        "skills/builtin/analyze.md",
        "src/memory/__init__.py",
        "src/memory/only_the_projects.py",
        "src/VERSION.yaml",
        ".codex/hooks/write-trace.py",
    ],
)
def test_init_refuses_a_file_of_the_projects_and_writes_nothing(
    tmp_path: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _put(tmp_path, name, "mine\n")
    before = _snapshot(tmp_path)

    assert adapter_main(["init", str(tmp_path), "--harness", "codex"]) == 1

    assert _snapshot(tmp_path) == before
    named = "src/memory" if name.startswith("src/memory/") else name
    assert named in capsys.readouterr().err


def test_init_names_every_conflict_at_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _put(tmp_path, "System.md", "mine\n")
    _put(tmp_path, "knowledge.yaml", "mine\n")

    assert adapter_main(["init", str(tmp_path)]) == 1

    said = capsys.readouterr().err
    assert "System.md" in said and "knowledge.yaml" in said


@pytest.mark.parametrize("marker", ["Goal.md", "Role.md"])
def test_init_says_when_the_folder_is_a_workspace_already(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], marker: str
) -> None:
    _put(tmp_path, marker, "# Mine\n")

    assert adapter_main(["init", str(tmp_path), "--goal", "x"]) == 1

    assert marker in capsys.readouterr().err


@pytest.mark.parametrize("name", ["AGENTS.md", "CLAUDE.md", ".gitignore"])
def test_init_adds_a_block_and_keeps_the_projects_text(tmp_path: Path, name: str) -> None:
    mine = "my first line\nsecrets.env\n"
    _put(tmp_path, name, mine)

    assert adapter_main(["init", str(tmp_path), "--harness", "claude"]) == 0

    text = (tmp_path / name).read_bytes().decode("utf-8")
    assert text.startswith(mine)
    assert "memflayer:start" in text and "memflayer:end" in text
    report = run_preflight(tmp_path, framework_root=ROOT)
    assert all(check.status not in ("warn", "fail") for check in report.checks), report.render()


def test_a_second_materialize_changes_nothing(tmp_path: Path) -> None:
    for name in ("AGENTS.md", "CLAUDE.md", ".gitignore"):
        _put(tmp_path, name, "mine, with no newline at the end")
    init_workspace(tmp_path, harness="claude")
    assert _materialize(tmp_path) == 0
    names = ("AGENTS.md", "CLAUDE.md", ".gitignore", ".codex/hooks.json", ".claude/settings.json")
    before = {name: (tmp_path / name).read_bytes() for name in names}

    assert _materialize(tmp_path) == 0

    assert {name: (tmp_path / name).read_bytes() for name in names} == before


def test_windows_line_endings_are_kept(tmp_path: Path) -> None:
    _put(tmp_path, "AGENTS.md", "one\r\ntwo\r\n")

    init_workspace(tmp_path, harness="codex")

    data = (tmp_path / "AGENTS.md").read_bytes()
    assert data.startswith(b"one\r\ntwo\r\n")
    assert b"\n" not in data.replace(b"\r\n", b"")


def test_a_file_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_bytes("项目说明".encode("gbk"))
    before = _snapshot(tmp_path)

    assert adapter_main(["init", str(tmp_path)]) == 1

    assert _snapshot(tmp_path) == before


def test_half_a_block_is_refused(tmp_path: Path) -> None:
    _put(tmp_path, "AGENTS.md", "mine\n<!-- memflayer:start -->\nmine too\n")
    before = _snapshot(tmp_path)

    assert adapter_main(["init", str(tmp_path)]) == 1

    assert _snapshot(tmp_path) == before


def test_settings_that_do_not_parse_are_refused_before_any_write(tmp_path: Path) -> None:
    _put(tmp_path, ".claude/settings.json", "{ not json")
    before = _snapshot(tmp_path)

    assert adapter_main(["init", str(tmp_path), "--harness", "codex"]) == 1

    assert _snapshot(tmp_path) == before


@pytest.mark.skipif(os.name == "nt", reason="symlinks need rights on Windows")
def test_a_link_out_of_the_folder_is_not_written_through(tmp_path: Path) -> None:
    shared = _put(tmp_path, "shared/AGENTS.md", "everyone's\n")
    project = tmp_path / "project"
    project.mkdir()
    (project / "AGENTS.md").symlink_to(shared)

    assert adapter_main(["init", str(project)]) == 1

    assert shared.read_text(encoding="utf-8") == "everyone's\n"
    assert [path.name for path in project.iterdir()] == ["AGENTS.md"]


@pytest.mark.skipif(os.name == "nt", reason="symlinks need rights on Windows")
def test_claude_md_linked_to_agents_md_keeps_one_system(tmp_path: Path) -> None:
    _put(tmp_path, "AGENTS.md", "mine\n")
    (tmp_path / "CLAUDE.md").symlink_to("AGENTS.md")

    init_workspace(tmp_path, harness="claude")

    text = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert text.startswith("mine\n")
    assert "@AGENTS.md" not in text.splitlines()
    assert "# System" in text.splitlines()


# --- hooks -------------------------------------------------------------------

_MINE = {
    "codex": (".codex/hooks.json", {"hooks": [{"type": "command", "command": "echo mine"}]}),
    "cursor": (".cursor/hooks.json", {"command": "echo mine"}),
    "claude": (".claude/settings.json", {"hooks": [{"type": "command", "command": "echo mine"}]}),
    "devin": (
        ".devin/config.json",
        {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}},
    ),
}
_STOP = {"codex": "Stop", "cursor": "stop", "claude": "Stop", "devin": "Stop"}


@pytest.mark.parametrize("harness", sorted(_MINE))
def test_the_projects_hooks_survive_init_and_materialize(tmp_path: Path, harness: str) -> None:
    config, entry = _MINE[harness]
    _put(tmp_path, config, json.dumps({"note": "项目", "hooks": {_STOP[harness]: [entry]}}))

    init_workspace(tmp_path, harness=harness)
    assert _materialize(tmp_path) == 0

    loaded = json.loads((tmp_path / config).read_text(encoding="utf-8"))
    assert loaded["note"] == "项目"
    assert loaded["hooks"][_STOP[harness]].count(entry) == 1


def test_a_hook_beside_ours_in_one_group_survives(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, "claude")
    path = workspace / ".claude" / "settings.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "echo mine"})
    path.write_text(json.dumps(settings), encoding="utf-8")

    assert _materialize(workspace) == 0

    assert "echo mine" in path.read_text(encoding="utf-8")


def test_preflight_only_runs_memflayers_own_hook(tmp_path: Path) -> None:
    _put(
        tmp_path,
        ".codex/hooks.json",
        json.dumps(
            {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "sh deploy.sh"}]}]}}
        ),
    )
    assert wired_hooks(tmp_path) == []

    init_workspace(tmp_path, harness="codex")

    [(_, command)] = wired_hooks(tmp_path)
    assert "write-trace.py" in command


def test_a_projects_own_wrapper_script_is_not_deleted(tmp_path: Path) -> None:
    mine = _put(tmp_path, ".cursor/hooks/write-trace.sh", "echo the project's own\n")

    init_workspace(tmp_path, harness="cursor")

    assert mine.is_file()


# --- materialize -------------------------------------------------------------


@pytest.mark.parametrize("more", [(), ("--force",)])
def test_materialize_refuses_a_folder_that_is_not_a_workspace(
    tmp_path: Path, more: tuple[str, ...]
) -> None:
    _put(tmp_path, "System.md", "# The payment system\n")
    _put(tmp_path, "src/memory/cache.py", "MINE = 1\n")
    before = _snapshot(tmp_path)

    assert _materialize(tmp_path, *more) == 1

    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("name", ["System.md", "OPERATOR.md", "skills/builtin/analyze.md"])
def test_an_edit_is_refused_when_the_runtime_is_upgraded_too(tmp_path: Path, name: str) -> None:
    """apply_upgrade restamped the edited file as the framework's, so it was then replaced."""
    workspace = _workspace(tmp_path)
    _runtime_is_older(workspace)
    _put(workspace, name, "my own rule\n")
    before = _snapshot(workspace)

    assert _materialize(workspace) == 1

    assert _snapshot(workspace) == before


def test_restamping_the_runtime_does_not_adopt_an_edit(tmp_path: Path) -> None:
    from adapter.vendor import apply_upgrade, plan_conventions

    workspace = _workspace(tmp_path)
    _put(workspace, "System.md", "my own rule\n")

    apply_upgrade(workspace, framework_root=ROOT)

    assert plan_conventions(workspace, framework_root=ROOT).edited == ("System.md",)


def test_a_line_added_to_gitignore_survives_an_upgrade(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    path = workspace / ".gitignore"
    path.write_text(path.read_text(encoding="utf-8") + "secrets.env\n", encoding="utf-8")
    _runtime_is_older(workspace)

    assert _materialize(workspace) == 0

    assert "secrets.env" in path.read_text(encoding="utf-8").splitlines()


def test_notes_around_the_block_survive_a_system_upgrade(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _put(workspace, "System.md", "# System\n\nOld rules.\n")
    write_stamp(workspace, framework_root=ROOT)
    from adapter.codex import write_agents_md

    write_agents_md(workspace)
    agents = workspace / "AGENTS.md"
    agents.write_text("above\n\n" + agents.read_text(encoding="utf-8") + "\nbelow\n", "utf-8")

    assert _materialize(workspace) == 0

    text = agents.read_text(encoding="utf-8")
    assert text.startswith("above\n") and text.endswith("below\n")
    assert "Old rules." not in text


def test_notes_added_to_a_file_from_before_blocks_survive(tmp_path: Path) -> None:
    from adapter.codex import agents_md

    workspace = _workspace(tmp_path)
    old = "# System\n\nOld rules.\n"
    _put(workspace, "System.md", old)
    write_stamp(workspace, framework_root=ROOT)
    _put(workspace, "AGENTS.md", agents_md(old) + "\nmy note\n")

    assert _materialize(workspace) == 0

    text = (workspace / "AGENTS.md").read_text(encoding="utf-8")
    assert "my note" in text and "Old rules." not in text
    assert not list(workspace.glob("AGENTS.md.before-memflayer*"))


def test_an_unrecognised_generated_file_is_backed_up_before_it_is_replaced(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)
    edited = "# memflayer System (generated)\n\nrules I edited by hand\n"
    _put(workspace, "AGENTS.md", edited)

    assert _materialize(workspace) == 0

    [backup] = workspace.glob("AGENTS.md.before-memflayer*")
    assert backup.read_text(encoding="utf-8") == edited
    assert backup.name in capsys.readouterr().err


def test_a_copy_of_a_workspace_still_upgrades(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    copied = tmp_path / "copied"
    shutil.copytree(workspace, copied)
    _runtime_is_older(copied)

    assert _materialize(copied) == 0
