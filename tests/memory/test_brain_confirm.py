"""Brain mode: the brain may confirm a worker's proposal, and the entry says so.

Several workers may propose at once, so writing a Fact must never lose one.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from memory.__main__ import main as memory_main
from memory.lifecycle import propose_fact

SRC = Path(__file__).resolve().parents[2] / "src"


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    return tmp_path


def _proposed(ws: Path, rule: str) -> str:
    return propose_fact(ws / "memory", rule=rule).entry.id


def _load(ws: Path, identifier: str) -> dict:
    return yaml.safe_load((ws / "memory" / f"{identifier}.yaml").read_text(encoding="utf-8"))


def test_brain_confirm_records_confirmed_by(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    identifier = _proposed(ws, "The parser keeps comments.")

    code = memory_main(["review", "--workspace", str(ws), "--confirm", identifier, "--by", "brain"])

    entry = _load(ws, identifier)
    assert code == 0
    assert entry["status"] == "active"
    assert entry["confirmed_by"] == "brain"


def test_operator_confirm_has_no_field(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    identifier = _proposed(ws, "The parser keeps comments.")

    memory_main(["review", "--workspace", str(ws), "--confirm", identifier])

    entry = _load(ws, identifier)
    assert entry["status"] == "active"
    assert "confirmed_by" not in entry


def test_confirmed_by_brain_lists_only_those(tmp_path: Path, capsys) -> None:
    ws = _workspace(tmp_path)
    by_brain = _proposed(ws, "Exports are UTF-8.")
    by_operator = _proposed(ws, "Tabs, not spaces.")
    memory_main(["review", "--workspace", str(ws), "--confirm", by_brain, "--by", "brain"])
    memory_main(["review", "--workspace", str(ws), "--confirm", by_operator])
    capsys.readouterr()

    memory_main(["review", "--workspace", str(ws), "--confirmed-by", "brain"])
    out = capsys.readouterr().out

    assert by_brain in out
    assert by_operator not in out


def test_by_accepts_only_operator_or_brain(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    identifier = _proposed(ws, "The parser keeps comments.")

    with pytest.raises(SystemExit) as exit_info:
        memory_main(["review", "--workspace", str(ws), "--confirm", identifier, "--by", "codex"])

    assert exit_info.value.code == 2


def test_parallel_proposals_keep_every_entry(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC)}
    # The same opening words give every process the same id in the same second.
    workers = [
        subprocess.Popen(
            [sys.executable, "-m", "memory", "propose", "fact",
             f"Every exported file uses UTF-8 encoding, case {n}.",
             "--workspace", str(ws)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        for n in range(8)
    ]
    errors = [worker.communicate()[1] for worker in workers]

    files = sorted((ws / "memory").glob("*.yaml"))
    rules = {yaml.safe_load(path.read_text(encoding="utf-8"))["rule"] for path in files}
    assert all(worker.returncode == 0 for worker in workers), errors
    assert rules == {f"Every exported file uses UTF-8 encoding, case {n}." for n in range(8)}
