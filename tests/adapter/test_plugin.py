"""The plugin: its manifests, its one skill, and the setup command that skill runs."""

from __future__ import annotations

import json
import re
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
    for harness in ("claude", "codex", "cursor", "antigravity"):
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
