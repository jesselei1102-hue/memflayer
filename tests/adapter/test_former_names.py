"""A workspace set up before the rename to memflayer upgrades in place."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from adapter.antigravity import merge_hooks
from adapter.operator_files import GITIGNORE, MARKDOWN, merge_gitignore, write_block
from adapter.vendor import FORMER_LAUNCHERS, _forward_former_launchers, read_stamp


def test_a_block_between_the_former_markers_is_rewritten_between_the_current_ones(
    tmp_path: Path,
) -> None:
    path = tmp_path / "AGENTS.md"
    path.write_text(
        "My notes.\n\n<!-- agentroot:start -->\nold rules\n<!-- agentroot:end -->\n\nMore notes.\n",
        encoding="utf-8",
    )
    write_block(path, "new rules", MARKDOWN)
    text = path.read_text(encoding="utf-8")
    assert "agentroot" not in text
    assert "<!-- memflayer:start -->\nnew rules\n<!-- memflayer:end -->" in text
    assert text.startswith("My notes.\n") and text.endswith("More notes.\n")
    assert not list(tmp_path.glob("AGENTS.md.before-*"))


def test_a_gitignore_block_under_the_former_markers_is_renamed_even_when_current(
    tmp_path: Path,
) -> None:
    source = tmp_path / "template.gitignore"
    source.write_text("memory/journal/\n", encoding="utf-8")
    path = tmp_path / ".gitignore"
    path.write_text(
        "node_modules/\n# agentroot:start\nmemory/journal/\n# agentroot:end\n", encoding="utf-8"
    )
    merge_gitignore(path, source)
    text = path.read_text(encoding="utf-8")
    assert text == "node_modules/\n# memflayer:start\nmemory/journal/\n# memflayer:end\n"
    assert GITIGNORE[0] in text


def test_a_stamp_written_before_the_rename_still_gives_its_version(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "VERSION.yaml").write_text("agentzero_version: 0.5.0\n", encoding="utf-8")
    stamp = read_stamp(tmp_path)
    assert stamp is not None
    assert stamp["memflayer_version"] == "0.5.0"


def test_the_former_launchers_pass_on_to_mem_and_absent_ones_are_not_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib

    from adapter.vendor import _FORMER_DIGESTS

    (tmp_path / "a0").write_text("#!/bin/sh\nold launcher\n", encoding="utf-8")
    assert _forward_former_launchers(tmp_path) == []
    original = (tmp_path / "a0").read_bytes()
    assert original == b"#!/bin/sh\nold launcher\n"
    monkeypatch.setitem(_FORMER_DIGESTS, "a0", {hashlib.sha256(original).hexdigest()})
    assert _forward_former_launchers(tmp_path) == ["a0"]
    assert (tmp_path / "a0").read_text(encoding="utf-8") == FORMER_LAUNCHERS["a0"]
    assert not (tmp_path / "a0.cmd").exists()
    assert _forward_former_launchers(tmp_path) == []


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script")
def test_the_former_a0_runs_mem_with_its_arguments(tmp_path: Path) -> None:
    (tmp_path / "mem").write_text('#!/bin/sh\necho "mem got: $*"\n', encoding="utf-8")
    (tmp_path / "mem").chmod(0o755)
    (tmp_path / "a0").write_text(FORMER_LAUNCHERS["a0"], encoding="utf-8")
    (tmp_path / "a0").chmod(0o755)
    done = subprocess.run(
        [str(tmp_path / "a0"), "memory", "hot-set", "--hints", "a b"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == "mem got: memory hot-set --hints a b\n"
    assert "./a0 is now ./mem" in done.stderr


def test_an_antigravity_spec_under_the_former_name_is_folded_into_the_current_one() -> None:
    config = {
        "agentroot": {"enabled": False, "Stop": [{"type": "command", "command": "mine"}]},
        "other": {"Stop": []},
    }
    merged = merge_hooks(config)
    assert "agentroot" not in merged
    assert merged["other"] == {"Stop": []}
    spec = merged["memflayer"]
    assert spec["enabled"] is False
    commands = [entry.get("command") for entry in spec["Stop"]]
    assert "mine" in commands
