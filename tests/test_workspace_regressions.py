"""Regression cases for shared workspace writes, imports and hook configuration."""

from __future__ import annotations

import csv
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
import yaml

from adapter.__main__ import main as adapter_cli
from adapter.antigravity import HOOK_NAME, merge_hooks
from adapter.init import init_workspace
from adapter.operator_files import RefusedError
from knowledge.sources import add_source, is_plain_text
from memory import graph, lifecycle
from memory.__main__ import main as memory_cli
from skills.__main__ import main as skill_cli
from tests.skills.test_in_place import _run, _skill


@pytest.mark.parametrize("kind", ["episode", "entity", "fact"])
def test_parallel_proposals_survive(tmp_path, kind):
    memory = tmp_path / "memory"
    memory.mkdir()
    instant = datetime(2026, 12, 19, tzinfo=UTC)

    def propose(label):
        if kind == "entity":
            return graph.write_entity(memory / "graph.yaml", label, author="agent", now=instant)
        if kind == "fact":
            return lifecycle.propose_fact(memory, rule=label, fact_key="units", now=instant)
        return lifecycle.propose_episode(memory, rule=label, now=instant)

    labels = {f"Proposal number {n}" for n in range(8)}
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(propose, labels))
    if kind == "entity":
        saved = {x.label for x in graph.parse_graph(memory / "graph.yaml").entities}
    else:
        saved = {yaml.safe_load(p.read_text())["rule"] for p in memory.rglob("*.yaml")}
    assert saved == labels


def test_chinese_markdown(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text("课" * 1500, encoding="utf-8")
    assert is_plain_text(path)


def test_corrected_import_can_retry(tmp_path):
    source = tmp_path / "reference.txt"
    source.write_text("example")
    ws = tmp_path / "project"
    ws.mkdir()
    data = {"path": str(source), "type": "index", "name": "reference"}
    with pytest.raises(ValueError, match="query"):
        add_source(ws, **data)
    add_source(ws, **data, query="lookup")


def test_custom_hook_survives():
    custom = {"type": "command", "command": "python3 hooks/write-trace-mine.py"}
    result = merge_hooks({HOOK_NAME: {"Stop": [custom]}})
    assert custom in result[HOOK_NAME]["Stop"]


def test_disabled_hook_does_not_pass_strict(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(ws, harness="antigravity")
    config = ws / ".agents/hooks.json"
    data = json.loads(config.read_text())
    data[HOOK_NAME]["enabled"] = False
    config.write_text(json.dumps(data))
    assert adapter_cli(["preflight", str(ws), "--strict"]) != 0


def test_install_conflict_leaves_workspace_untouched(tmp_path):
    ws = tmp_path / "ws"
    (ws / ".claude").mkdir(parents=True)
    (ws / ".claude/skills").write_text("operator file")
    with pytest.raises(RefusedError, match="skills"):
        init_workspace(ws, harness="claude")
    assert list(ws.iterdir()) == [ws / ".claude"]
    assert list((ws / ".claude").iterdir()) == [ws / ".claude/skills"]


def test_failure_keeps_skill_inactive(tmp_path):
    (tmp_path / "memory").mkdir()
    procedure = tmp_path / "procedure.md"
    procedure.write_text("# Document\n\n1. File each item.")
    ws = ["--workspace", str(tmp_path)]
    result = skill_cli(
        [
            "draft",
            "--id",
            "demo-v2",
            "--description",
            "File documents.",
            "--runs",
            "run-1",
            "run-2",
            "--procedure-file",
            str(procedure),
            "--supersedes",
            "demo-v1",
            *ws,
        ]
    )
    if result == 0:
        assert memory_cli(["review", "--confirm", "skill:demo-v2", *ws]) != 0
        files = list((tmp_path / "skills").rglob("*.md"))
        assert files
        assert all("status: active" not in p.read_text() for p in files)


@pytest.mark.parametrize("partial", [False, True])
def test_rename_can_be_undone(tmp_path, partial):
    # Use the repository's own sample skill and only synthetic files.
    _skill(tmp_path)
    for i in range(1 if partial else 2):
        batch = tmp_path / f"batch-{i}"
        batch.mkdir()
        original = batch / f"scan-{i}.pdf"
        original.write_text(f"synthetic {i}")
        records = tmp_path / f"records-{i}.csv"
        with records.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["source_file", "new_name"])
            writer.writerow([original, f"new-{i}.pdf"])
            if partial:
                writer.writerow([batch / "missing.pdf", "other.pdf"])
        rc = _run(tmp_path, "--input", str(records), "--in-place", str(batch), "--apply")
        assert (rc != 0) == partial
        if partial and original.exists():
            return  # a rollback also makes the batch recoverable
    maps = list((tmp_path / "work").rglob("*.csv"))
    assert any("scan-0.pdf" in p.read_text() and "new-0.pdf" in p.read_text() for p in maps), maps


def test_unknown_package_is_not_owned_even_on_force(tmp_path):
    ws = tmp_path / "project"
    init_workspace(ws, harness="cursor")
    stamp = ws / "src/VERSION.yaml"
    data = yaml.safe_load(stamp.read_text())
    data["packages"].remove("memory")
    stamp.write_text(yaml.safe_dump(data))
    project_file = ws / "src/memory/index.ts"
    project_file.write_text("project")
    before = stamp.read_bytes()
    assert adapter_cli(["materialize", str(ws), "--force"]) != 0
    assert project_file.read_text() == "project"
    assert stamp.read_bytes() == before
