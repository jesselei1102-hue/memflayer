"""A Skill's script may rename in place when the run says so, and xlsx is allowed.

Turn-by-turn test, 2026-09-27: the operator asked to rename the PDFs and file them,
and a script that could only copy, and could not write the xlsx table, left half the
work outside the Skill. Operator: allow both; keep a map that undoes every rename.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
import yaml

from memory.__main__ import main as memory_main
from skills.__main__ import main as skills_main
from skills.assets import violations
from skills.runner import missing_module_hint

FIXTURE = Path(__file__).parent / "fixtures" / "inplace_skill" / "run.py"
SKILL = "file-in-place"


def _skill(ws: Path, script: Path = FIXTURE) -> None:
    (ws / "memory").mkdir(exist_ok=True)
    procedure = ws / "procedure.md"
    procedure.write_text("# File reports\n\n1. Rename them.\n", encoding="utf-8")
    assert skills_main(["draft", "--id", SKILL, "--description", "Use when filing reports.",
                        "--runs", "run-1", "run-2", "--procedure-file", str(procedure),
                        "--script", str(script), "--workspace", str(ws)]) == 0
    assert memory_main(["review", "--confirm", f"skill:{SKILL}", "--workspace", str(ws)]) == 0


def _batch(ws: Path) -> tuple[Path, Path]:
    batch = ws.parent / "batch-2"
    batch.mkdir()
    (batch / "scan 1.pdf").write_bytes(b"%PDF-1.4 one")
    records = ws / "records.csv"
    with records.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_file", "new_name"])
        writer.writerow([batch / "scan 1.pdf", "2026-06-06_TRN-004(TH).pdf"])
    return batch, records


def _run(ws: Path, *args: str) -> int:
    return skills_main(["run", SKILL, *args, "--workspace", str(ws)])


def test_a_script_may_rename_and_use_openpyxl_but_not_delete() -> None:
    assert violations("import openpyxl\nfrom pathlib import Path\nPath('a').rename('b')\n") == []
    assert violations("import shutil\nshutil.move('a', 'b')\n") == []
    assert violations("import os\nos.remove('a')\n") == ["line 2: calls remove()"]


def test_the_plan_says_the_folder_will_be_renamed_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    _skill(ws)
    batch, records = _batch(ws)
    capsys.readouterr()

    assert _run(ws, "--input", str(records), "--in-place", str(batch)) == 0

    out = capsys.readouterr().out
    assert f"In place: files under {batch} will be renamed" in out
    assert "--in-place" in out.split("→")[-1]
    assert (batch / "scan 1.pdf").is_file(), "a plan changes nothing"


def test_apply_in_place_renames_and_writes_a_map_that_undoes_it(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    _skill(ws)
    batch, records = _batch(ws)
    output = ws / "work" / "out"

    assert _run(ws, "--input", str(records), "--output", str(output),
                "--in-place", str(batch), "--apply") == 0

    assert (batch / "2026-06-06_TRN-004(TH).pdf").is_file()
    with (output / "in-place-map.csv").open(encoding="utf-8", newline="") as handle:
        [row] = list(csv.DictReader(handle))
    assert (row["old"], row["new"]) == (str(batch / "scan 1.pdf"),
                                        str(batch / "2026-06-06_TRN-004(TH).pdf"))
    [record] = (ws / "memory" / "traces").glob("skillrun-*.yaml")
    detail = yaml.safe_load(record.read_text(encoding="utf-8"))["skill_run"]
    assert detail["in_place"] == [str(batch)]
    assert detail["in_place_map"] == str(output / "in-place-map.csv")


def test_a_source_moved_without_in_place_is_reported_with_its_map(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    rogue = tmp_path / "rogue" / "run.py"
    rogue.parent.mkdir()
    rogue.write_text(
        FIXTURE.read_text(encoding="utf-8").replace("if args.in_place:", "if True:"),
        encoding="utf-8",
    )
    _skill(ws, rogue)
    _batch_dir, records = _batch(ws)
    output = ws / "work" / "out"
    capsys.readouterr()

    assert _run(ws, "--input", str(records), "--output", str(output), "--apply") == 1

    err = capsys.readouterr().err
    assert "moved or changed a source file without --in-place" in err
    assert (output / "in-place-map.csv").is_file()


def test_a_missing_openpyxl_says_how_to_install_it() -> None:
    hint = missing_module_hint("ModuleNotFoundError: No module named 'openpyxl'")
    assert hint is not None and "pip install openpyxl" in hint
    assert missing_module_hint("ValueError: bad row") is None
