"""`python -m skills draft` — the write side of System rule 8."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from memory.__main__ import main as memory_main
from memory.review import collect_pending
from skills import parse_skill
from skills.__main__ import main as skills_main

PROCEDURE = "# Check the wall schedule\n\n1. Open the schedule.\n2. Compare against the model.\n"


def _args(ws: Path, **over: str) -> list[str]:
    base = {
        "--id": "check-wall-schedule",
        "--description": "Use when the operator asks to check a wall schedule.",
    }
    base.update(over)
    flat = [item for pair in base.items() for item in pair]
    return ["draft", *flat, "--runs", "run-1", "run-2", "--workspace", str(ws)]


def _procedure(tmp_path: Path) -> str:
    path = tmp_path / "procedure.md"
    path.write_text(PROCEDURE, encoding="utf-8")
    return str(path)


def test_a_draft_is_written_and_waits(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = skills_main([*_args(tmp_path), "--procedure-file", _procedure(tmp_path)])

    assert code == 0
    skill = parse_skill(tmp_path / "skills" / "check-wall-schedule.md")
    assert skill.status == "draft"
    assert skill.source_runs == ("run-1", "run-2")
    assert "waiting for the operator" in capsys.readouterr().out
    [item] = collect_pending(tmp_path)
    assert (item.kind, item.id) == ("skill", "check-wall-schedule")


def test_the_procedure_can_come_from_stdin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(PROCEDURE))

    assert skills_main([*_args(tmp_path), "--procedure-file", "-"]) == 0
    assert "Compare against the model" in parse_skill(
        tmp_path / "skills" / "check-wall-schedule.md"
    ).procedure


def test_confirming_the_draft_makes_it_routable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    skills_main([*_args(tmp_path), "--procedure-file", _procedure(tmp_path)])
    capsys.readouterr()

    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    memory_main(["review", "--confirm", "skill:check-wall-schedule", "--workspace", str(tmp_path)])
    skills_main(["list", "--workspace", str(tmp_path)])

    assert "check-wall-schedule" in capsys.readouterr().out


def test_an_existing_skill_is_never_overwritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [*_args(tmp_path), "--procedure-file", _procedure(tmp_path)]
    skills_main(argv)
    before = (tmp_path / "skills" / "check-wall-schedule.md").read_text(encoding="utf-8")

    assert skills_main(argv) == 1
    assert "exists" in capsys.readouterr().err
    assert (tmp_path / "skills" / "check-wall-schedule.md").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("bad", ["../escape", "a/b", ".hidden", "with space", ""])
def test_an_id_that_could_leave_the_skills_directory_is_refused(
    tmp_path: Path, bad: str
) -> None:
    argv = [*_args(tmp_path, **{"--id": bad}), "--procedure-file", _procedure(tmp_path)]

    code = skills_main(argv)

    assert code == 1
    assert not (tmp_path / "skills").exists() or not list((tmp_path / "skills").glob("*"))
    assert not (tmp_path.parent / "escape.md").exists()


def test_a_skill_without_a_when_to_use_sentence_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = skills_main(
        [*_args(tmp_path, **{"--description": "  "}), "--procedure-file", _procedure(tmp_path)]
    )

    assert code == 1
    assert "when to use" in capsys.readouterr().err


def test_project_facts_do_not_belong_in_a_skill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "bad.md").write_text("# Procedure\n\n## Facts\n\nUnit is mm.\n", encoding="utf-8")

    code = skills_main([*_args(tmp_path), "--procedure-file", str(tmp_path / "bad.md")])

    assert code == 1
    assert "must not dump project facts" in capsys.readouterr().err


def test_chinese_stays_readable(tmp_path: Path) -> None:
    skills_main(
        [
            *_args(tmp_path, **{"--description": "操作者要求核对墙体明细表时使用。"}),
            "--procedure-file",
            _procedure(tmp_path),
        ]
    )

    text = (tmp_path / "skills" / "check-wall-schedule.md").read_text(encoding="utf-8")
    assert "操作者要求" in text and "\\u" not in text
