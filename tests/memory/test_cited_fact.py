"""Retiring a Fact an active Skill cites says so at once (kit 2, 2026-09-26).

Claude replaced a Fact its new Skill cited; lint then reported the Skill, and the
only way out was a new version. The command that retires the Fact now says so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from memory.__main__ import main as memory_main
from skills.__main__ import main as skills_main


def _workspace(tmp_path: Path) -> tuple[Path, str]:
    (tmp_path / "memory").mkdir()
    memory_main(
        ["remember", "Reports are moved into one folder per contractor.",
         "--said", "reports are moved into one folder per contractor",
         "--fact-key", "filing", "--workspace", str(tmp_path)]
    )
    [fact] = [p.stem for p in (tmp_path / "memory").glob("*.yaml")]
    procedure = tmp_path / "procedure.md"
    procedure.write_text("# File reports\n\n1. File them.\n", encoding="utf-8")
    skills_main(
        ["draft", "--id", "file-reports", "--description", "Use when filing reports.",
         "--runs", "run-1", "--procedure-file", str(procedure), "--memory-id", fact,
         "--workspace", str(tmp_path)]
    )
    memory_main(["review", "--confirm", "skill:file-reports", "--workspace", str(tmp_path)])
    return tmp_path, fact


def test_forgetting_a_cited_fact_names_the_skill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws, fact = _workspace(tmp_path)
    capsys.readouterr()

    assert memory_main(["forget", f"fact:{fact}", "--workspace", str(ws)]) == 0

    out = capsys.readouterr().out
    assert "skill:file-reports cites it" in out
    assert "--supersedes file-reports" in out


def test_replacing_a_cited_fact_names_the_skill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws, _fact = _workspace(tmp_path)
    capsys.readouterr()

    memory_main(
        ["remember", "Reports are copied into one folder per contractor.",
         "--said", "reports are copied into one folder per contractor",
         "--fact-key", "filing", "--workspace", str(ws)]
    )

    assert "skill:file-reports cites it" in capsys.readouterr().out


def test_retiring_an_uncited_fact_says_nothing_about_skills(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "memory").mkdir()
    memory_main(["remember", "The site office is in Block B.", "--said",
                 "the site office is in Block B", "--workspace", str(tmp_path)])
    [fact] = [p.stem for p in (tmp_path / "memory").glob("*.yaml")]
    capsys.readouterr()

    memory_main(["forget", f"fact:{fact}", "--workspace", str(tmp_path)])

    assert "cites it" not in capsys.readouterr().out
