"""`python -m knowledge` — declaring reference material so the next run can use it."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import yaml

from knowledge import add_source, load_sources, reach
from knowledge.__main__ import main as knowledge_main
from memory.lint import lint_workspace
from traces.hook import _is_output_yaml


def _ws(tmp_path: Path) -> Path:
    (tmp_path / "memory").mkdir(parents=True)
    (tmp_path / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    (tmp_path / "knowledge.yaml").write_text(
        "# Knowledge is optional.\n# Keep this comment.\nsources: []\n", encoding="utf-8"
    )
    return tmp_path


def _pdf(ws: Path, name: str = "refs/DG-1.pdf") -> Path:
    path = ws / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4")
    return path


def _run(ws: Path, *args: str) -> int:
    return knowledge_main([*args, "--workspace", str(ws)])


def test_a_declared_source_is_what_the_next_run_reads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    _pdf(ws)

    assert _run(ws, "add", "refs/DG-1.pdf", "--type", "raw", "--name", "Design Guide DG-1") == 0
    assert "declared: design-guide-dg-1 (raw)" in capsys.readouterr().out

    [source] = load_sources(ws)
    assert (source.id, source.type, source.path) == ("design-guide-dg-1", "raw", "refs/DG-1.pdf")
    assert reach(ws, source).ok
    _run(ws, "list")
    assert "[ok  ] design-guide-dg-1" in capsys.readouterr().out


def test_the_file_keeps_its_comments_and_stays_readable_in_chinese(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _pdf(ws, "refs/设计规范甲.pdf")

    add_source(ws, "refs/设计规范甲.pdf", type="raw", name="设计规范甲")

    text = (ws / "knowledge.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Knowledge is optional.\n# Keep this comment.\n")
    assert "设计规范甲" in text and "\\u" not in text
    assert load_sources(ws)[0].id == "设计规范甲"


def test_declaring_the_same_path_twice_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    _pdf(ws)
    _run(ws, "add", "refs/DG-1.pdf", "--type", "raw", "--name", "Design Guide DG-1")
    capsys.readouterr()

    _run(ws, "add", str(ws / "refs" / "DG-1.pdf"), "--type", "raw", "--name", "Again")

    assert "already declared: design-guide-dg-1" in capsys.readouterr().out
    assert len(load_sources(ws)) == 1


def test_a_path_that_does_not_exist_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)

    assert _run(ws, "add", "refs/missing.pdf", "--type", "docs", "--name", "X") == 1
    assert "does not exist" in capsys.readouterr().err
    assert load_sources(ws) == ()


@pytest.mark.parametrize("store", ["memory", "skills"])
def test_facts_and_skills_are_not_knowledge(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], store: str
) -> None:
    ws = _ws(tmp_path)
    (ws / store).mkdir(exist_ok=True)
    (ws / store / "a.yaml").write_text("x: 1\n", encoding="utf-8")

    assert _run(ws, "add", f"{store}/a.yaml", "--type", "docs", "--name", "X") == 1
    assert "not reference material" in capsys.readouterr().err


def test_an_index_needs_the_command_that_searches_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)

    assert _run(ws, "add", "--type", "index", "--name", "Standards RAG") == 1
    assert "needs --query" in capsys.readouterr().err
    assert (
        _run(
            ws, "add", "--type", "index", "--name", "Standards RAG",
            "--query", "python search.py", "--prerequisite", "ollama running",
        )
        == 0
    )
    [source] = load_sources(ws)
    assert source.raw["query"] == {"command": "python search.py"}
    assert source.raw["prerequisites"] == ["ollama running"]
    assert reach(ws, source).ok


def test_a_raw_source_takes_a_named_result_as_the_operators_yes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Codex and Cursor asked how to prepare a lecture the operator had said to make md notes."""
    ws = _ws(tmp_path)
    _pdf(ws)

    _run(ws, "add", "refs/DG-1.pdf", "--type", "raw", "--name", "Design Guide DG-1")

    out = capsys.readouterr().out
    assert "named the result" in out and "that is their yes" in out
    assert "Only when they asked for nothing, propose how and wait" in out
    assert "show the operator a sample first" not in out
    assert "show a sample in your reply" in out


def test_a_declaration_ends_with_what_to_tell_the_operator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    _pdf(ws)

    _run(ws, "add", "refs/DG-1.pdf", "--type", "raw", "--name", "Design Guide DG-1")

    lines = capsys.readouterr().out.splitlines()
    assert any(
        line.startswith("→ tell the operator") and "Design Guide DG-1" in line for line in lines
    )


def test_in_place_warns_that_nothing_was_copied(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path / "ws")
    outside = tmp_path / "Downloads" / "lecture.md"
    outside.parent.mkdir()
    outside.write_text("# Lecture\n", encoding="utf-8")

    _run(ws, "add", str(outside), "--type", "docs", "--name", "Lecture", "--in-place")

    out = capsys.readouterr().out
    assert "in place: nothing was copied" in out
    assert not (ws / "knowledge").exists()


def test_a_copied_source_does_not_warn_about_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path / "ws")
    outside = tmp_path / "Downloads" / "lecture.md"
    outside.parent.mkdir()
    outside.write_text("# Lecture\n", encoding="utf-8")

    _run(ws, "add", str(outside), "--type", "docs", "--name", "Lecture")

    assert "in place" not in capsys.readouterr().out


def test_an_rtf_is_flagged_as_not_plain_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """RTF decodes as ASCII, so the old byte check called it text; a real run met one."""
    ws = _ws(tmp_path)
    (ws / "refs").mkdir(exist_ok=True)
    (ws / "refs" / "Cap.rtf").write_text(r"{\rtf1\ansi Regulation 1.}", encoding="ascii")

    _run(ws, "add", "refs/Cap.rtf", "--type", "raw", "--name", "A regulation")

    assert "not plain text" in capsys.readouterr().out


def test_prepared_material_points_back_at_its_raw_source(tmp_path: Path) -> None:
    """The case this exists for: PDFs in, clause-by-clause YAML out, both declared, linked."""
    ws = _ws(tmp_path)
    _pdf(ws)
    raw = add_source(ws, "refs/DG-1.pdf", type="raw", name="Design Guide DG-1").source
    prepared = ws / "knowledge" / "dg-1"
    prepared.mkdir(parents=True)
    (prepared / "clauses.yaml").write_text("- clause: '3(a)'\n", encoding="utf-8")

    docs = add_source(
        ws, "knowledge/dg-1", type="docs", name="DG-1 clauses", derived_from=raw.id
    ).source

    assert docs.raw["derived_from"] == raw.id
    assert reach(ws, docs).detail == "1 file(s)"
    with pytest.raises(ValueError, match="names no declared source"):
        add_source(ws, "refs", type="docs", name="Other", derived_from="nope")


def test_the_same_name_twice_gets_its_own_id(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _pdf(ws, "a.pdf")
    _pdf(ws, "b.pdf")

    one = add_source(ws, "a.pdf", type="raw", name="Guide").source
    two = add_source(ws, "b.pdf", type="raw", name="Guide").source

    assert (one.id, two.id) == ("guide", "guide-2")
    assert add_source(ws, "a.pdf", type="raw", name="Other").existing  # same path, no new id
    _pdf(ws, "c.pdf")
    with pytest.raises(ValueError, match="already declared"):
        add_source(ws, "c.pdf", type="raw", name="Other", id="guide")


def test_a_missing_knowledge_file_is_created_with_its_header(tmp_path: Path) -> None:
    (tmp_path / "ref.md").write_text("x\n", encoding="utf-8")

    add_source(tmp_path, "ref.md", type="docs", name="Ref")

    text = (tmp_path / "knowledge.yaml").read_text(encoding="utf-8")
    assert "knowledge add" in text
    assert yaml.safe_load(text)["sources"][0]["id"] == "ref"


def test_fields_this_code_does_not_know_survive_a_rewrite(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    (ws / "knowledge.yaml").write_text(
        "sources:\n"
        "- id: rag\n  type: index\n  name: RAG\n  query: {command: s, notes: keep me}\n"
        "  authority: A > B\n",
        encoding="utf-8",
    )
    _pdf(ws)

    add_source(ws, "refs/DG-1.pdf", type="raw", name="DG-1")

    rag = yaml.safe_load((ws / "knowledge.yaml").read_text(encoding="utf-8"))["sources"][0]
    assert rag["authority"] == "A > B" and rag["query"]["notes"] == "keep me"


def test_list_says_when_nothing_is_declared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(_ws(tmp_path), "list") == 0
    assert "No Knowledge declared" in capsys.readouterr().out


# --- lint -------------------------------------------------------------------


def test_lint_reports_a_source_that_went_missing(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    pdf = _pdf(ws)
    add_source(ws, "refs/DG-1.pdf", type="raw", name="DG-1")
    pdf.unlink()

    [finding] = [f for f in lint_workspace(ws).findings if f.code.startswith("knowledge-")]

    assert (finding.code, finding.group) == ("knowledge-source-unreachable", "hygiene")


def test_lint_reports_a_broken_file_instead_of_crashing(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    (ws / "knowledge.yaml").write_text("sources:\n- id: x\n  type: pdf\n  name: X\n", "utf-8")

    [finding] = [f for f in lint_workspace(ws).findings if f.code.startswith("knowledge-")]

    assert finding.code == "knowledge-malformed"


_CHMOD_BLOCKS = sys.platform != "win32" and os.geteuid() != 0


@pytest.mark.skipif(not _CHMOD_BLOCKS, reason="needs a filesystem where chmod 000 blocks a listing")
def test_a_folder_this_process_may_not_list_is_not_called_empty(tmp_path: Path) -> None:
    """macOS privacy rules refuse a listing of a cloud-drive folder; that is not an empty one."""
    ws = _ws(tmp_path)
    locked = ws / "refs" / "course"
    locked.mkdir(parents=True)
    (locked / "syllabus.pdf").write_bytes(b"%PDF-1.4")
    add_source(ws, "refs/course", type="raw", name="Course")
    locked.chmod(0)
    try:
        state = reach(ws, load_sources(ws)[0])
        [finding] = [f for f in lint_workspace(ws).findings if f.code.startswith("knowledge-")]
    finally:
        locked.chmod(0o755)

    assert not state.ok
    assert "permission denied" in state.detail
    assert "empty" not in state.detail
    assert "access" in finding.fix


@pytest.mark.skipif(not _CHMOD_BLOCKS, reason="needs a filesystem where chmod 000 blocks a listing")
def test_a_folder_with_one_locked_subfolder_still_reaches_its_other_files(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    (ws / "refs" / "open").mkdir(parents=True)
    (ws / "refs" / "open" / "a.md").write_text("a", encoding="utf-8")
    locked = ws / "refs" / "locked"
    locked.mkdir()
    add_source(ws, "refs", type="docs", name="Refs")
    locked.chmod(0)
    try:
        state = reach(ws, load_sources(ws)[0])
    finally:
        locked.chmod(0o755)

    assert state.ok
    assert "1 file(s)" in state.detail
    assert "1 folder(s) not readable" in state.detail


def test_an_index_elsewhere_is_not_reported_missing(tmp_path: Path) -> None:
    """The BIM example's index lives on another machine; that is its nature, not a defect."""
    ws = _ws(tmp_path)
    (ws / "knowledge.yaml").write_text(
        "sources:\n- id: rag\n  type: index\n  name: RAG\n  path: 'C:\\\\Projects\\\\x'\n"
        "  query: {command: s}\n",
        encoding="utf-8",
    )

    assert not [f for f in lint_workspace(ws).findings if f.code.startswith("knowledge-")]


# --- Trace ------------------------------------------------------------------


def test_prepared_knowledge_is_never_taken_for_the_runs_output(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    prepared = ws / "knowledge" / "dg-1" / "clauses.yaml"
    prepared.parent.mkdir(parents=True)
    prepared.write_text("x: 1\n", encoding="utf-8")
    output = ws / "work" / "check.yaml"
    output.parent.mkdir()
    output.write_text("x: 1\n", encoding="utf-8")

    assert not _is_output_yaml(str(prepared), ws)
    assert _is_output_yaml(str(output), ws)


# --- material from outside the workspace -----------------------------------


def _upload(tmp_path: Path) -> Path:
    """A chat attachment or a download: outside the workspace, and not guaranteed to stay."""
    upload = tmp_path / "Downloads" / "Industry report.pdf"
    upload.parent.mkdir(parents=True)
    upload.write_bytes(b"%PDF-1.4 \xe2\x28\xa1 binary")
    return upload


def test_a_file_from_outside_is_copied_in_without_being_asked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The dummy was told to add --copy, quoted the rule, and left it out. So it is the default."""
    ws = _ws(tmp_path / "ws")
    upload = _upload(tmp_path)

    code = _run(ws, "add", str(upload), "--type", "raw", "--name", "EA report")

    assert code == 0
    [source] = load_sources(ws)
    assert source.path == "knowledge/ea-report/Industry report.pdf"
    upload.unlink()
    assert reach(ws, source).ok
    assert "declared: ea-report (raw)" in capsys.readouterr().out


def test_in_place_points_at_it_where_it_is(tmp_path: Path) -> None:
    ws = _ws(tmp_path / "ws")
    upload = _upload(tmp_path)

    source = add_source(ws, str(upload), type="raw", name="EA report", in_place=True).source

    assert source.path == str(upload)
    assert not (ws / "knowledge").exists()


def test_the_same_file_twice_is_declared_once(tmp_path: Path) -> None:
    ws = _ws(tmp_path / "ws")
    upload = _upload(tmp_path)
    add_source(ws, str(upload), type="raw", name="EA report")

    again = add_source(ws, str(upload), type="raw", name="Same report again")

    assert again.existing
    assert len(load_sources(ws)) == 1
    assert [p.name for p in (ws / "knowledge").iterdir()] == ["ea-report"]


def test_something_already_in_the_workspace_is_not_copied(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    inside = ws / "knowledge" / "guide" / "g.md"
    inside.parent.mkdir(parents=True)
    inside.write_text("# Guide\n", encoding="utf-8")

    source = add_source(ws, "knowledge/guide/g.md", type="docs", name="Guide").source

    assert source.path == "knowledge/guide/g.md"
    assert len(list((ws / "knowledge").rglob("*.md"))) == 1


def test_a_folder_from_outside_is_copied_in(tmp_path: Path) -> None:
    ws = _ws(tmp_path / "ws")
    folder = tmp_path / "outside" / "regs"
    folder.mkdir(parents=True)
    (folder / "a.pdf").write_bytes(b"%PDF a")

    source = add_source(ws, str(folder), type="raw", name="Regs").source

    assert source.path == "knowledge/regs/regs"
    assert reach(ws, source).detail == "1 file(s)"


def test_a_file_that_is_not_text_says_to_extract_before_proposing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The dummy could not read the PDF, then offered to extract its clauses anyway."""
    ws = _ws(tmp_path / "ws")

    _run(ws, "add", str(_upload(tmp_path)), "--type", "raw", "--name", "EA report")

    out = capsys.readouterr().out
    assert "not plain text" in out and "never write a clause you did not extract" in out


def test_a_text_file_carries_no_such_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    (ws / "procedure.md").write_text("# 程序\n", encoding="utf-8")

    _run(ws, "add", "procedure.md", "--type", "docs", "--name", "Procedure")

    assert "not plain text" not in capsys.readouterr().out


def test_lint_reports_a_knowledge_folder_nobody_declared(tmp_path: Path) -> None:
    """Written with shell tools, never `knowledge add`-ed: no later run can find it."""
    ws = _ws(tmp_path)
    (ws / "knowledge" / "cap123f_raw").mkdir(parents=True)
    (ws / "knowledge" / "cap123f_raw" / "Cap_123F.txt").write_text("text", encoding="utf-8")

    [finding] = [f for f in lint_workspace(ws).findings if f.code.startswith("knowledge-")]

    assert (finding.code, finding.group) == ("knowledge-undeclared", "hygiene")
    assert finding.subject == "knowledge/cap123f_raw"


def test_lint_accepts_a_folder_declared_by_a_file_inside_it(tmp_path: Path) -> None:
    """A raw source is often declared by its file, so its folder counts as declared."""
    ws = _ws(tmp_path)
    folder = ws / "knowledge" / "survey"
    folder.mkdir(parents=True)
    (folder / "survey.pdf").write_bytes(b"%PDF-1.4")
    (ws / "knowledge" / "notes").mkdir()
    (ws / "knowledge" / "notes" / "a.md").write_text("# a\n", encoding="utf-8")
    add_source(ws, "knowledge/survey/survey.pdf", type="raw", name="Survey")
    add_source(ws, "knowledge/notes", type="docs", name="Notes")

    assert not [f for f in lint_workspace(ws).findings if f.code.startswith("knowledge-")]


# --- the docs guard, forget, and where a source came from ---------------------------


def test_a_file_that_is_not_plain_text_cannot_be_declared_as_docs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Three of eight agents declared an .rtf lecture as docs; the command refuses now."""
    ws = _ws(tmp_path)
    (ws / "refs").mkdir()
    (ws / "refs" / "lecture.rtf").write_text(r"{\rtf1\ansi Lesson 2.}", encoding="ascii")

    code = _run(ws, "add", "refs/lecture.rtf", "--type", "docs", "--name", "Lecture 2")

    assert code == 1
    err = capsys.readouterr().err
    assert "not plain text" in err and "--type raw" in err and "--from" in err
    assert load_sources(ws) == ()
    assert not (ws / "knowledge").exists()  # refused before anything was copied


def test_a_raw_source_says_where_its_prepared_text_goes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    _pdf(ws)

    _run(ws, "add", "refs/DG-1.pdf", "--type", "raw", "--name", "Design Guide DG-1")

    out = capsys.readouterr().out
    assert "knowledge/<name>/ (not work/, not /tmp)" in out
    assert "--type docs --from design-guide-dg-1" in out


def test_a_source_records_when_it_was_added_and_where_it_was_copied_from(
    tmp_path: Path,
) -> None:
    ws = _ws(tmp_path)
    outside = tmp_path.parent / f"{tmp_path.name}-download"
    outside.mkdir()
    (outside / "guide.md").write_text("# Guide\n", encoding="utf-8")

    source = add_source(ws, str(outside / "guide.md"), type="docs", name="Guide").source

    assert source.raw["added_at"][:4].isdigit()
    assert source.raw["copied_from"] == str((outside / "guide.md").resolve())


def test_forget_retires_a_source_and_keeps_it_on_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    (ws / "guide.md").write_text("# Guide\n", encoding="utf-8")
    add_source(ws, "guide.md", type="docs", name="Self-check guide")

    assert _run(ws, "forget", "self-check-guide") == 0

    assert "retired: self-check-guide" in capsys.readouterr().out
    assert load_sources(ws) == ()
    [kept] = load_sources(ws, include_retired=True)
    assert kept.raw["status"] == "retired" and kept.raw["retired_at"]
    assert (ws / "guide.md").is_file()
    assert _run(ws, "forget", "self-check-guide") == 1  # already retired


def test_forget_refuses_a_raw_source_its_prepared_docs_still_use(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    _pdf(ws)
    raw = add_source(ws, "refs/DG-1.pdf", type="raw", name="DG-1").source
    (ws / "knowledge" / "dg-1").mkdir(parents=True)
    (ws / "knowledge" / "dg-1" / "c1.md").write_text("clause 1\n", encoding="utf-8")
    add_source(ws, "knowledge/dg-1", type="docs", name="DG-1 clauses", derived_from=raw.id)

    assert _run(ws, "forget", raw.id) == 1
    err = capsys.readouterr().err
    # Devin, refused with "forget that first", retired the good notes instead.
    assert "Keeping both declared is right: there is nothing to forget" in err


def test_adding_after_a_forget_keeps_the_retired_record(tmp_path: Path) -> None:
    """add rewrites the whole file; it must not drop what was retired."""
    ws = _ws(tmp_path)
    (ws / "a.md").write_text("a\n", encoding="utf-8")
    (ws / "b.md").write_text("b\n", encoding="utf-8")
    add_source(ws, "a.md", type="docs", name="A")
    _run(ws, "forget", "a")

    add_source(ws, "b.md", type="docs", name="B")

    assert [s.id for s in load_sources(ws, include_retired=True)] == ["a", "b"]
    assert [s.id for s in load_sources(ws)] == ["b"]


def test_lint_does_not_report_the_folder_of_a_retired_source(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    (ws / "knowledge" / "old").mkdir(parents=True)
    (ws / "knowledge" / "old" / "x.md").write_text("x\n", encoding="utf-8")
    add_source(ws, "knowledge/old", type="docs", name="Old")
    _run(ws, "forget", "old")

    assert not [f for f in lint_workspace(ws).findings if f.code == "knowledge-undeclared"]


def test_a_raw_source_says_files_to_process_are_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Three of four agents declared a batch of reports they were asked to tabulate (kit 2)."""
    ws = _ws(tmp_path)
    _pdf(ws)

    _run(ws, "add", "refs/DG-1.pdf", "--type", "raw", "--name", "Design Guide DG-1")

    out = capsys.readouterr().out
    assert "handed over to be processed" in out
    assert "knowledge forget design-guide-dg-1" in out
