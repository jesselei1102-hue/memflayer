"""Script-backed Skills: draft, confirm, run, and what lint sees."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from memory.__main__ import main as memory_main
from memory.lint import lint_workspace
from memory.review import collect_pending
from skills import list_skills, parse_skill
from skills.__main__ import main as skills_main
from skills.assets import violations

FIXTURE = Path(__file__).parent / "fixtures" / "script_skill" / "run.py"
PROCEDURE = "# File the reports\n\n1. Read each report.\n2. Fill records.csv.\n"
SKILL_ID = "file-reports"


def _draft(
    ws: Path, *extra: str, runs: tuple[str, ...] = ("run-1",), script: Path = FIXTURE
) -> int:
    procedure = ws / "procedure.md"
    procedure.write_text(PROCEDURE, encoding="utf-8")
    return skills_main(
        [
            "draft",
            "--id",
            SKILL_ID,
            "--description",
            "Use when the operator hands over a batch of reports to file.",
            "--runs",
            *runs,
            "--procedure-file",
            str(procedure),
            "--script",
            str(script),
            *extra,
            "--workspace",
            str(ws),
        ]
    )


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir()
    return tmp_path


def _confirm(ws: Path, skill_id: str = SKILL_ID) -> int:
    return memory_main(["review", "--confirm", f"skill:{skill_id}", "--workspace", str(ws)])


def _records(ws: Path, *, review: str = "") -> Path:
    source = ws / "inbox" / "scan 1.pdf"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"%PDF-1.4 fake")
    records = ws / "records.csv"
    records.write_text(
        f"source_file,new_name,review_reason\n{source},2026-06-04_TRN-002.pdf,{review}\n",
        encoding="utf-8",
    )
    return records


def _run(ws: Path, *args: str) -> int:
    return skills_main(["run", SKILL_ID, *args, "--workspace", str(ws)])


def test_a_draft_with_a_script_is_a_directory_with_hashed_assets(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)

    assert _draft(ws) == 0

    skill_file = ws / "skills" / SKILL_ID / "SKILL.md"
    skill = parse_skill(skill_file)
    assert skill.status == "draft"
    [(name, digest)] = skill.assets
    assert name == "scripts/run.py"
    assert digest.startswith("sha256:")
    assert (ws / "skills" / SKILL_ID / "scripts" / "run.py").read_bytes() == FIXTURE.read_bytes()
    [item] = collect_pending(ws)
    assert (item.kind, item.id) == ("skill", SKILL_ID)


def test_a_script_must_be_named_run_py(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ws = _workspace(tmp_path)
    other = tmp_path / "helper.py"
    other.write_text("print('hi')\n", encoding="utf-8")

    assert _draft(ws, script=other) == 1
    assert "run.py" in capsys.readouterr().err


def test_a_script_that_deletes_or_launches_is_refused_at_draft(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    bad = tmp_path / "bad" / "run.py"
    bad.parent.mkdir()
    bad.write_text("import subprocess\nimport os\nos.remove('x')\n", encoding="utf-8")

    assert _draft(ws, script=bad) == 1
    err = capsys.readouterr().err
    assert "subprocess" in err
    assert "remove" in err
    assert not (ws / "skills" / SKILL_ID).exists()


def test_violations_allow_what_a_processing_step_needs() -> None:
    assert violations(FIXTURE.read_text(encoding="utf-8")) == []
    assert violations("from shutil import rmtree\n") == ["line 1: imports rmtree"]
    assert violations("import urllib.request\n") == [
        "line 1: imports urllib.request, not on the allow-list"
    ]


def test_confirm_refuses_a_script_changed_after_draft(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _draft(ws)
    script = ws / "skills" / SKILL_ID / "scripts" / "run.py"
    script.write_text(script.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")

    assert _confirm(ws) != 0
    assert "changed since it was drafted" in capsys.readouterr().err
    assert parse_skill(ws / "skills" / SKILL_ID / "SKILL.md").status == "draft"


def test_list_says_the_skill_runs_a_script(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    _draft(ws)

    [item] = [entry for entry in list_skills(ws) if entry.layer == "project"]
    assert item.skill.id == SKILL_ID


def test_template_prints_the_hand_off_header(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _draft(ws)

    assert _run(ws, "--template") == 0
    out = capsys.readouterr().out
    assert "source_file,new_name,review_reason" in out
    assert "→" in out


def test_a_skill_from_one_run_needs_a_review_before_it_plans(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _draft(ws)
    records = _records(ws)

    assert _run(ws, "--input", str(records)) == 1
    assert "--reviewed" in capsys.readouterr().err

    assert _run(ws, "--input", str(records), "--reviewed", "Same contract, same layout.") == 0
    out = capsys.readouterr().out
    assert out.index("Same contract, same layout.") < out.index("copy ")
    assert "--apply" in out
    assert not (ws / "work").exists()


def test_two_source_runs_need_no_review(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    _draft(ws, runs=("run-1", "run-2"))

    assert _run(ws, "--input", str(_records(ws))) == 0


def test_apply_waits_for_the_operator_to_confirm(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _draft(ws, runs=("run-1", "run-2"))

    assert _run(ws, "--input", str(_records(ws)), "--apply") == 1
    assert f"review --confirm skill:{SKILL_ID}" in capsys.readouterr().err


def test_apply_copies_into_the_output_and_records_its_use(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    _draft(ws, runs=("run-1", "run-2"))
    assert _confirm(ws) == 0
    records = _records(ws)
    output = ws / "work" / SKILL_ID / "batch-1"

    assert _run(ws, "--input", str(records), "--output", str(output), "--apply") == 0

    assert (output / "2026-06-04_TRN-002.pdf").is_file()
    assert (ws / "inbox" / "scan 1.pdf").is_file(), "the source is copied, never moved"
    [record_path] = (ws / "memory" / "traces").glob("skillrun-*.yaml")
    record = yaml.safe_load(record_path.read_text(encoding="utf-8"))
    assert record["kind"] == "skill-run"
    assert record["loaded_skill_ids"] == [SKILL_ID]
    assert record["skill_run"]["output"] == str(output)
    skill = parse_skill(ws / "skills" / SKILL_ID / "SKILL.md")
    assert record["skill_run"]["assets"] == dict(skill.assets)


def test_one_applied_reuse_lifts_the_review_requirement(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    _draft(ws)
    _confirm(ws)
    records = _records(ws)
    assert _run(ws, "--input", str(records), "--reviewed", "fits", "--apply") == 0

    assert _run(ws, "--input", str(records)) == 0


def test_a_script_error_is_passed_through(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _draft(ws, runs=("run-1", "run-2"))
    records = ws / "records.csv"
    records.write_text("source_file\nx\n", encoding="utf-8")

    assert _run(ws, "--input", str(records)) == 1
    assert "missing columns: new_name, review_reason" in capsys.readouterr().err


def test_run_refuses_a_changed_script_and_lint_reports_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    _draft(ws, runs=("run-1", "run-2"))
    _confirm(ws)
    script = ws / "skills" / SKILL_ID / "scripts" / "run.py"
    script.write_text(script.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")

    assert _run(ws, "--input", str(_records(ws))) == 1
    assert "changed since" in capsys.readouterr().err
    codes = {finding.code for finding in lint_workspace(ws).findings}
    assert "asset-hash-mismatch" in codes


def test_lint_reports_a_script_outside_the_allow_list(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    skill_dir = ws / "skills" / SKILL_ID
    (skill_dir / "scripts").mkdir(parents=True)
    script = skill_dir / "scripts" / "run.py"
    script.write_text("import socket\n", encoding="utf-8")
    from skills.assets import file_hash

    (skill_dir / "SKILL.md").write_text(
        "---\n"
        + yaml.safe_dump(
            {
                "id": SKILL_ID,
                "status": "active",
                "source_runs": ["run-1"],
                "memory_ids": [],
                "description": "Use when filing reports.",
                "assets": {"scripts/run.py": file_hash(script)},
            }
        )
        + "---\n\n"
        + PROCEDURE,
        encoding="utf-8",
    )

    codes = {finding.code for finding in lint_workspace(ws).findings}
    assert "script-import-not-allowed" in codes


def test_a_new_version_replaces_the_old_only_when_confirmed(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    _draft(ws)
    _confirm(ws)
    procedure = ws / "procedure.md"
    code = skills_main(
        [
            "draft",
            "--id",
            f"{SKILL_ID}-v2",
            "--description",
            "Use when the operator hands over a batch of reports to file.",
            "--runs",
            "run-3",
            "--procedure-file",
            str(procedure),
            "--script",
            str(FIXTURE),
            "--supersedes",
            SKILL_ID,
            "--workspace",
            str(ws),
        ]
    )
    assert code == 0
    old = ws / "skills" / SKILL_ID / "SKILL.md"
    assert parse_skill(old).status == "active", "the confirmed version stays in use"

    assert _confirm(ws, f"{SKILL_ID}-v2") == 0
    assert parse_skill(old).status == "retired"


def test_use_records_count_for_skills_not_for_facts(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    memory_main(
        [
            "remember",
            "Reports come in weekly.",
            "--said",
            "reports come in weekly",
            "--workspace",
            str(ws),
        ]
    )
    _draft(ws, runs=("run-1", "run-2"))
    _confirm(ws)
    assert _run(ws, "--input", str(_records(ws)), "--apply") == 0

    codes = {finding.code for finding in lint_workspace(ws).findings}
    assert "skill-not-used-since-intake" not in codes
    assert "fact-not-loaded-recently" not in codes


def test_a_work_deliverable_is_a_source_once_use_records_exist(tmp_path: Path) -> None:
    """A run with no MCP leaves no Trace; its deliverable under work/ is the evidence."""
    ws = _workspace(tmp_path)
    (ws / "work" / "reports" / "batch-1").mkdir(parents=True)
    _draft(ws, runs=("work/reports/batch-1", "work/reports/never-written"))
    _confirm(ws)
    assert _run(ws, "--input", str(_records(ws)), "--reviewed", "fits", "--apply") == 0

    unsourced = [f for f in lint_workspace(ws).findings if f.code == "skill-unsourced"]
    assert [f.subject for f in unsourced] == ["file-reports/SKILL.md → work/reports/never-written"]


def test_a_draft_without_a_script_names_the_scripts_in_work(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """WorkBuddy wrote the scripts and drafted the Skill without them, then rewrote them (kit 2)."""
    ws = _workspace(tmp_path)
    (ws / "work").mkdir()
    (ws / "work" / "rename_batch1.py").write_text("print('x')\n", encoding="utf-8")
    procedure = ws / "procedure.md"
    procedure.write_text(PROCEDURE, encoding="utf-8")

    skills_main(["draft", "--id", "file-reports", "--description", "Use when filing reports.",
                 "--runs", "run-1", "--procedure-file", str(procedure), "--workspace", str(ws)])

    out = capsys.readouterr().out
    assert "work/rename_batch1.py" in out
    assert "--script" in out


def test_a_draft_without_a_script_or_scripts_still_says_how(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Qoder ran its code inline and kept no file, so there was nothing to attach (kit 2)."""
    ws = _workspace(tmp_path)
    procedure = ws / "procedure.md"
    procedure.write_text(PROCEDURE, encoding="utf-8")

    skills_main(["draft", "--id", "file-reports", "--description", "Use when filing reports.",
                 "--runs", "run-1", "--procedure-file", str(procedure), "--workspace", str(ws)])

    assert "save it as a file" in capsys.readouterr().out


def test_a_draft_without_a_script_lists_the_source_runs_scripts_in_the_skill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Codex wrote organize_pdfs.py and build.mjs, drafted prose, and the next run
    rewrote them from scratch (turn-by-turn test, 2026-09-27). The Skill now names them."""
    ws = _workspace(tmp_path)
    batch = ws / "work" / "batch-1"
    (batch / "node_modules" / "pkg").mkdir(parents=True)
    (batch / "node_modules" / "pkg" / "index.js").write_text("x\n", encoding="utf-8")
    (batch / "organize_pdfs.py").write_text("print('x')\n", encoding="utf-8")
    (batch / "build.mjs").write_text("x\n", encoding="utf-8")
    (batch / "qa.txt").write_text("checked\n", encoding="utf-8")
    (ws / "work" / "unrelated.py").write_text("x\n", encoding="utf-8")
    procedure = ws / "procedure.md"
    procedure.write_text(PROCEDURE, encoding="utf-8")

    skills_main(["draft", "--id", "file-reports", "--description", "Use when filing reports.",
                 "--runs", "work/batch-1/qa.txt", "--procedure-file", str(procedure),
                 "--workspace", str(ws)])

    body = parse_skill(ws / "skills" / "file-reports.md").procedure
    section = body[body.index("## Scripts from the source run"):]
    assert "`work/batch-1/organize_pdfs.py`" in section
    assert "`work/batch-1/build.mjs`" in section
    assert "node_modules" not in section and "unrelated.py" not in section
    assert "not run by" in section
    assert "listed in the Skill" in capsys.readouterr().out


def test_a_script_the_procedure_already_names_is_not_listed_twice(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    (ws / "work" / "batch-1").mkdir(parents=True)
    (ws / "work" / "batch-1" / "organize_pdfs.py").write_text("x\n", encoding="utf-8")
    procedure = ws / "procedure.md"
    procedure.write_text(PROCEDURE + "\nAdapt work/batch-1/organize_pdfs.py.\n", encoding="utf-8")

    skills_main(["draft", "--id", "file-reports", "--description", "Use when filing reports.",
                 "--runs", "work/batch-1", "--procedure-file", str(procedure),
                 "--workspace", str(ws)])

    assert "## Scripts from the source run" not in parse_skill(
        ws / "skills" / "file-reports.md"
    ).procedure


def test_runs_that_are_not_paths_list_nothing(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    procedure = ws / "procedure.md"
    procedure.write_text(PROCEDURE, encoding="utf-8")

    skills_main(["draft", "--id", "file-reports", "--description", "Use when filing reports.",
                 "--runs", "run-1", "--procedure-file", str(procedure), "--workspace", str(ws)])

    assert "## Scripts" not in parse_skill(ws / "skills" / "file-reports.md").procedure


def _trace(ws: Path, run_id: str, *work_files: str) -> None:
    traces = ws / "memory" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    (traces / f"{run_id}.yaml").write_text(
        yaml.safe_dump({"run_id": run_id, "work_files": list(work_files)}), encoding="utf-8"
    )


def _prose_draft(ws: Path, *runs: str) -> str:
    procedure = ws / "procedure.md"
    procedure.write_text(PROCEDURE, encoding="utf-8")
    skills_main(["draft", "--id", "file-reports", "--description", "Use when filing reports.",
                 "--runs", *runs, "--procedure-file", str(procedure), "--workspace", str(ws)])
    return parse_skill(ws / "skills" / "file-reports.md").procedure


def _other_tasks_script(ws: Path) -> None:
    (ws / "work" / "summary").mkdir(parents=True)
    (ws / "work" / "summary" / "summarize_sensors.py").write_text("x\n", encoding="utf-8")


def test_a_run_whose_output_sits_in_work_lists_no_other_tasks_scripts(tmp_path: Path) -> None:
    """Lab, 2026-10-05: an xlsx-to-JSON run left work/Form_1.json and wrote its code
    inline; the drafted Skill listed the sensor scripts another task left under work/."""
    ws = _workspace(tmp_path)
    _other_tasks_script(ws)
    (ws / "work" / "Form_1.json").write_text("{}\n", encoding="utf-8")
    _trace(ws, "t1", "work/Form_1.json")

    assert "## Scripts" not in _prose_draft(ws, "work/Form_1.json")


def test_a_run_whose_output_sits_in_work_lists_the_scripts_its_trace_names(
    tmp_path: Path,
) -> None:
    ws = _workspace(tmp_path)
    _other_tasks_script(ws)
    (ws / "work" / "Form_1.json").write_text("{}\n", encoding="utf-8")
    (ws / "work" / "convert_form.py").write_text("x\n", encoding="utf-8")
    _trace(ws, "t1", "work/Form_1.json", "work/convert_form.py")

    section = _prose_draft(ws, "work/Form_1.json").split("## Scripts from the source run")[1]
    assert "`work/convert_form.py`" in section
    assert "summarize_sensors.py" not in section


def test_a_trace_id_lists_the_scripts_its_run_wrote(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    _other_tasks_script(ws)
    (ws / "work" / "convert_form.py").write_text("x\n", encoding="utf-8")
    _trace(ws, "t1", "work/Form_1.json", "work/convert_form.py")

    section = _prose_draft(ws, "t1").split("## Scripts from the source run")[1]
    assert "`work/convert_form.py`" in section
    assert "summarize_sensors.py" not in section


@pytest.mark.parametrize("verb", ["draft", "run"])
def test_help_carries_the_script_contract(
    verb: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """az5 (2026-09-27) read src/skills/runner.py and assets.py to learn how to write the
    script, after reading both --help texts. The contract is in the help now."""
    with pytest.raises(SystemExit):
        skills_main([verb, "--help"])

    out = capsys.readouterr().out
    for piece in ("run.py template", "run.py plan", "run.py apply", "--in-place",
                  "openpyxl", "not constants"):
        assert piece in out, piece
