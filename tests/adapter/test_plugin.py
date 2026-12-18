"""The plugin: its manifests, its one skill, and the setup command that skill runs."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from adapter.__main__ import main

ROOT = Path(__file__).resolve().parents[2]
MANIFESTS = (
    "plugin.json",
    ".claude-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".codex-plugin/plugin.json",
)
SKILL = ROOT / "plugin" / "skills" / "setup-memflayer"


def _version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


@pytest.mark.parametrize("name", MANIFESTS)
def test_every_manifest_names_memflayer_at_the_package_version(name: str) -> None:
    manifest = json.loads((ROOT / name).read_text(encoding="utf-8"))
    assert manifest["name"] == "memflayer"
    assert manifest["version"] == _version()
    skills = ROOT / manifest["skills"]
    assert (skills / "setup-memflayer" / "SKILL.md").is_file()


def test_both_marketplaces_offer_the_plugin_at_the_repo_root() -> None:
    claude = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text("utf-8"))
    codex = json.loads((ROOT / ".agents" / "plugins" / "marketplace.json").read_text("utf-8"))
    assert [p["source"] for p in claude["plugins"] if p["name"] == "memflayer"] == ["./"]
    assert [p["source"]["path"] for p in codex["plugins"] if p["name"] == "memflayer"] == ["./"]


def test_the_skill_is_named_as_its_folder_and_names_each_harness() -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    front = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert front is not None
    assert "name: setup-memflayer" in front.group(1).splitlines()
    for harness in ("claude", "codex", "cursor", "antigravity", "devin", "other"):
        assert f"`{harness}`" in text


def test_setup_makes_a_new_folder_a_workspace_with_the_goal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "notes.md").write_text("mine\n", encoding="utf-8")
    assert main(["setup", str(folder), "--harness", "claude", "--goal", "Learn GDA"]) == 0
    assert "Learn GDA" in (folder / "Goal.md").read_text(encoding="utf-8")
    assert (folder / "mem").is_file()
    assert (folder / "notes.md").read_text(encoding="utf-8") == "mine\n"
    assert "fail" not in capsys.readouterr().out


def test_setup_on_a_workspace_upgrades_it_and_writes_a_goal_only_where_unset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "project"
    assert main(["init", str(folder), "--harness", "codex", "--goal", ""]) == 0
    assert main(["setup", str(folder), "--harness", "codex", "--goal", "Ship the app"]) == 0
    assert "Ship the app" in (folder / "Goal.md").read_text(encoding="utf-8")
    assert "goal: written to Goal.md" in capsys.readouterr().out
    assert main(["setup", str(folder), "--harness", "claude", "--goal", "Something else"]) == 0
    goal = (folder / "Goal.md").read_text(encoding="utf-8")
    assert "Ship the app" in goal and "Something else" not in goal
    assert (folder / ".claude" / "settings.json").is_file()


def test_setup_for_another_agent_writes_the_rules_and_no_hooks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "project"
    assert main(["setup", str(folder), "--harness", "other", "--goal", "Learn GDA"]) == 0
    out = capsys.readouterr().out
    assert "rules only" in out and "fail" not in out
    assert "# System" in (folder / "AGENTS.md").read_text(encoding="utf-8")
    hooked = (".claude", ".codex", ".cursor", ".agents/hooks.json", "CLAUDE.md")
    assert not [name for name in hooked if (folder / name).exists()]
    assert main(["preflight", str(folder), "--strict"]) == 0


def test_setup_refuses_the_home_folder_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "notes.md").write_text("mine\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert main(["setup", str(home), "--harness", "claude", "--goal", "x"]) == 1
    assert "is your home folder" in capsys.readouterr().err
    assert sorted(p.name for p in home.iterdir()) == ["notes.md"]


def test_another_agent_added_to_a_hooked_workspace_keeps_its_hooks(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    assert main(["init", str(folder), "--harness", "codex", "--goal", ""]) == 0
    hooks = (folder / ".codex" / "hooks.json").read_bytes()
    assert main(["setup", str(folder), "--harness", "other"]) == 0
    assert (folder / ".codex" / "hooks.json").read_bytes() == hooks


def test_the_skill_script_runs_setup_from_the_plugin_copy(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    done = subprocess.run(
        [sys.executable, str(SKILL / "scripts" / "setup.py"), str(folder), "--harness", "cursor"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert (folder / ".cursor" / "hooks.json").is_file()
    assert "goal: not set" in done.stdout


def test_the_npm_package_and_the_skill_fallback_name_the_package_version() -> None:
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert package["name"] == "memflayer"
    assert package["version"] == _version()
    script = (SKILL / "scripts" / "setup.py").read_text(encoding="utf-8")
    assert f'VERSION = "{_version()}"' in script


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX stand-in for npx")
def test_the_skill_installed_alone_runs_the_npm_package(tmp_path: Path) -> None:
    """`npx skills add` copies the skill folder only; setup then comes from npm."""
    alone = tmp_path / "skills" / "setup-memflayer"
    shutil.copytree(SKILL, alone)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    record = tmp_path / "npx-args"
    npx = bin_dir / "npx"
    npx.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{record}"\n', encoding="utf-8")
    npx.chmod(0o755)
    done = subprocess.run(
        [sys.executable, str(alone / "scripts" / "setup.py"), ".", "--harness", "codex"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    assert done.returncode == 0, done.stderr
    expected = ["-y", f"memflayer@{_version()}", "setup", ".", "--harness", "codex"]
    assert record.read_text(encoding="utf-8").splitlines() == expected


@pytest.mark.skipif(shutil.which("node") is None, reason="no Node.js here")
def test_the_npm_launcher_runs_setup_with_the_python_runtime(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    done = subprocess.run(
        ["node", str(ROOT / "bin" / "memflayer.js"), "setup", str(folder), "--harness", "cursor",
         "--goal", "From npm"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "From npm" in (folder / "Goal.md").read_text(encoding="utf-8")
    assert (folder / ".cursor" / "hooks.json").is_file()


@pytest.mark.skipif(shutil.which("node") is None, reason="no Node.js here")
def test_the_npm_launcher_without_a_terminal_prints_usage_and_writes_nothing(
    tmp_path: Path,
) -> None:
    done = subprocess.run(
        ["node", str(ROOT / "bin" / "memflayer.js")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 2
    assert "usage: memflayer" in done.stdout
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(shutil.which("npm") is None, reason="no npm here")
def test_the_npm_package_carries_the_runtime_and_template_only() -> None:
    done = subprocess.run(
        ["npm", "pack", "--dry-run", "--json"], cwd=ROOT, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    files = {entry["path"] for entry in json.loads(done.stdout)[0]["files"]}
    # npm drops every .gitignore; prepack saves the template's where the launcher finds it.
    for needed in ("bin/memflayer.js", "bin/template.gitignore", "src/adapter/__main__.py",
                   "template/System.md", "template/mem", "pyproject.toml", "package.json"):
        assert needed in files, needed
    assert not [f for f in files if "__pycache__" in f or f.startswith(("tests/", "plugin/"))]
