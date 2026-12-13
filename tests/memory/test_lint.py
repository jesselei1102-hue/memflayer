"""EVAL L2 structure lint (tickets 01, 02)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from memory import (
    record_edge,
    record_entity,
    record_entry,
    record_episode,
    retire_entry,
)
from memory.__main__ import main as memory_main
from memory.lint import lint_workspace
from skills import confirm_skill, draft_skill


def _bare(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    (workspace / "memory" / "episodes").mkdir(parents=True)
    (workspace / "memory" / "traces").mkdir()
    (workspace / "memory" / "scores").mkdir()
    (workspace / "skills").mkdir()
    (workspace / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    (workspace / "memory" / "graph.yaml").write_text("entities: []\nedges: []\n", encoding="utf-8")
    return workspace


def _trace(
    workspace: Path,
    run_id: str,
    *,
    facts: list[str],
    skills: list[str],
    at: str = "2026-09-20T00:00:00+00:00",
) -> None:
    (workspace / "memory" / "traces" / f"{run_id}.yaml").write_text(
        yaml.safe_dump(
            {
                "run_id": run_id,
                "timestamp": at,
                "loaded_memory_ids": facts,
                "loaded_skill_ids": skills,
            }
        ),
        encoding="utf-8",
    )


def _codes(workspace: Path) -> set[str]:
    return {item.code for item in lint_workspace(workspace).findings}


def test_a_clean_workspace_reports_nothing(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    record_entry(
        workspace / "memory" / "unit.yaml",
        id="unit-mm",
        rule="Length is mm.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )
    _trace(workspace, "r1", facts=["unit-mm"], skills=[])

    report = lint_workspace(workspace)

    assert report.findings == ()


def test_active_skill_citing_a_retired_fact_is_the_adr_0004_finding(tmp_path: Path) -> None:
    """Reuse must not degrade; a Skill resting on a retired Fact makes that unknowable."""
    workspace = _bare(tmp_path)
    fact = workspace / "memory" / "old.yaml"
    record_entry(
        fact,
        id="old-unit",
        rule="Length was cm.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )
    skill = workspace / "skills" / "audit.md"
    draft_skill(
        skill,
        id="audit-params",
        source_runs=["r1"],
        memory_ids=["old-unit"],
        procedure="# Audit\n\n1. Look.\n",
        description="When this kind of work comes back.",
    )
    confirm_skill(skill)
    _trace(workspace, "r1", facts=["old-unit"], skills=["audit-params"])
    assert "active-skill-cites-retired-fact" not in _codes(workspace)

    retire_entry(fact)

    assert "active-skill-cites-retired-fact" in _codes(workspace)


def test_dangling_references_across_stores(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    graph = workspace / "memory" / "graph.yaml"
    record_entity(
        graph,
        id="linker",
        label="Links a ghost",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        fact_ids=("no-such-fact",),
    )
    record_edge(
        graph,
        id="e-nowhere",
        from_id="linker",
        to_id="does-not-exist",
        rel="uses",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
    )
    episode = workspace / "memory" / "episodes" / "ep.yaml"
    record_episode(
        episode,
        id="ep-1",
        rule="We did a thing.",
        observed_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
        author="agent",
    )
    payload = yaml.safe_load(episode.read_text(encoding="utf-8"))
    payload["promoted_to"] = "vanished"
    episode.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    codes = _codes(workspace)

    assert "entity-dangling-fact-id" in codes
    assert "edge-dangling-endpoint" in codes
    assert "episode-dangling-promotion" in codes


def test_human_authored_item_left_proposed(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    fact = workspace / "memory" / "client.yaml"
    record_entry(
        fact,
        id="client-x",
        rule="Client is X.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )
    payload = yaml.safe_load(fact.read_text(encoding="utf-8"))
    payload["status"] = "proposed"
    fact.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    findings = [
        f for f in lint_workspace(workspace).findings if f.code == "human-fact-left-proposed"
    ]

    assert len(findings) == 1
    assert "memory review --confirm fact:client-x" in findings[0].fix


def test_overlapping_fact_key_intervals_get_a_consumer(tmp_path: Path) -> None:
    """select_facts_as_of has always computed this warning and thrown it away."""
    workspace = _bare(tmp_path)
    for index, stamp in enumerate(("2026-09-01T00:00:00+08:00", "2026-09-02T00:00:00+08:00")):
        record_entry(
            workspace / "memory" / f"quota{index}.yaml",
            id=f"quota-v{index}",
            rule=f"Quota is {1000 * (index + 1)}.",
            scope="project",
            author="human",
            created_at=stamp,
            source_run="r1",
            fact_key="quota",
        )

    assert "fact-key-overlap" in _codes(workspace)


def test_a_score_without_a_trace_is_not_a_formal_run(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    (workspace / "memory" / "scores" / "r9.yaml").write_text(
        yaml.safe_dump({"run_id": "r9", "total": {"matched": 1, "items": 1}}), encoding="utf-8"
    )

    assert "scored-run-without-trace" in _codes(workspace)


def test_unsourced_skill_is_reported(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    _trace(workspace, "r1", facts=[], skills=[])
    draft_skill(
        workspace / "skills" / "ghost.md",
        id="ghost",
        source_runs=["never-happened"],
        memory_ids=[],
        procedure="# Ghost\n\n1. Nothing.\n",
        description="When this kind of work comes back.",
    )

    assert "skill-unsourced" in _codes(workspace)


# --- ticket 02 ------------------------------------------------------------


def test_a_fact_recent_runs_loaded_is_not_a_candidate(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    for name, fact_id in (("used.yaml", "used"), ("unused.yaml", "unused")):
        record_entry(
            workspace / "memory" / name,
            id=fact_id,
            rule=f"{fact_id} fact.",
            scope="project",
            author="human",
            created_at="2026-09-01T00:00:00+08:00",
            source_run="r1",
        )
    for index in range(5):
        _trace(
            workspace, f"r{index}", facts=["used"], skills=[],
            at=f"2026-09-2{index}T00:00:00+00:00",
        )

    stale = {
        item.subject
        for item in lint_workspace(workspace).findings
        if item.code == "fact-not-loaded-recently"
    }

    assert stale == {"unused"}


def test_without_traces_nothing_is_called_stale(tmp_path: Path) -> None:
    """Absence of evidence is not evidence of staleness."""
    workspace = _bare(tmp_path)
    record_entry(
        workspace / "memory" / "fact.yaml",
        id="lonely",
        rule="Nobody loaded this.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )

    report = lint_workspace(workspace)

    assert report.of("consolidation") == ()
    assert any("absence of evidence" in note for note in report.notes)


def test_unused_skill_and_unpromoted_episode_are_candidates(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    skill = workspace / "skills" / "idle.md"
    draft_skill(
        skill, id="idle", source_runs=["r1"], memory_ids=[], procedure="# Idle\n\n1. Wait.\n",
        description="When this kind of work comes back.",
    )
    confirm_skill(skill, now=datetime(2026, 9, 10, tzinfo=UTC))
    record_episode(
        workspace / "memory" / "episodes" / "ep.yaml",
        id="ep-1",
        rule="Something happened.",
        observed_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
        author="agent",
    )
    for index in range(5):
        _trace(workspace, f"r{index}", facts=[], skills=[], at=f"2026-09-2{index}T00:00:00+00:00")

    codes = _codes(workspace)

    assert "skill-not-used-since-intake" in codes
    assert "episode-neither-promoted-nor-retired" in codes


def test_an_item_is_judged_only_by_runs_after_it_arrived(tmp_path: Path) -> None:
    """Runs from before a Fact was recorded, or a Skill confirmed, could not have loaded it."""
    workspace = _bare(tmp_path)
    record_entry(
        workspace / "memory" / "new.yaml",
        id="new",
        rule="Recorded after the old runs.",
        scope="project",
        author="human",
        created_at="2026-09-25T00:00:00+08:00",
        source_run="r1",
    )
    skill = workspace / "skills" / "fresh.md"
    draft_skill(
        skill, id="fresh", source_runs=["r1"], memory_ids=[], procedure="# Fresh\n\n1. Go.\n",
        description="When this kind of work comes back.",
    )
    confirm_skill(skill, now=datetime(2026, 9, 25, tzinfo=UTC))
    for index in range(5):
        _trace(
            workspace, f"old-{index}", facts=[], skills=[],
            at=f"2026-09-2{index}T00:00:00+00:00",
        )

    codes = _codes(workspace)
    assert "fact-not-loaded-recently" not in codes
    assert "skill-not-used-since-intake" not in codes

    for index in range(5):
        _trace(
            workspace, f"new-{index}", facts=[], skills=[],
            at=f"2026-10-0{index + 1}T00:00:00+00:00",
        )

    codes = _codes(workspace)
    assert "fact-not-loaded-recently" in codes
    assert "skill-not-used-since-intake" in codes


def test_fewer_runs_than_the_window_are_not_a_sample(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    record_entry(
        workspace / "memory" / "fact.yaml",
        id="quiet",
        rule="Nobody has had the chance to load this yet.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )
    for index in range(4):
        _trace(workspace, f"r{index}", facts=[], skills=[], at=f"2026-09-2{index}T00:00:00+00:00")

    assert "fact-not-loaded-recently" not in _codes(workspace)


def test_runs_are_ordered_by_moment_not_by_text(tmp_path: Path) -> None:
    """Hook Traces are UTC and use records local time; the text order of the two differs."""
    workspace = _bare(tmp_path)
    record_entry(
        workspace / "memory" / "fact.yaml",
        id="kept",
        rule="Loaded by the latest run.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )
    for index in range(5):
        _trace(
            workspace, f"old-{index}", facts=[], skills=[],
            at=f"2026-09-24T1{index}:00:00+00:00",
        )
    # 2026-09-24T08:00-08:00 is 16:00Z, newer than every run above, though as text
    # it sorts before all of them.
    _trace(workspace, "latest", facts=["kept"], skills=[], at="2026-09-24T08:00:00-08:00")

    assert "fact-not-loaded-recently" not in _codes(workspace)


# --- CLI ------------------------------------------------------------------


def test_strict_fails_on_defects_but_never_on_staleness(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _bare(tmp_path)
    record_entry(
        workspace / "memory" / "fact.yaml",
        id="lonely",
        rule="Nobody loaded this.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )
    _trace(workspace, "r1", facts=[], skills=[])
    # Staleness only: a judgement, not a defect.
    assert memory_main(["lint", "--workspace", str(workspace), "--strict"]) == 0
    capsys.readouterr()

    record_edge(
        workspace / "memory" / "graph.yaml",
        id="e-bad",
        from_id="ghost",
        to_id="also-ghost",
        rel="uses",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
    )

    assert memory_main(["lint", "--workspace", str(workspace), "--strict"]) == 1


def test_yaml_output_is_machine_readable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _bare(tmp_path)
    record_edge(
        workspace / "memory" / "graph.yaml",
        id="e-bad",
        from_id="ghost",
        to_id="also-ghost",
        rel="uses",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
    )

    memory_main(["lint", "--workspace", str(workspace), "--format", "yaml"])

    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["findings"][0]["code"] == "edge-dangling-endpoint"
    assert "fix" in payload["findings"][0]


def test_missing_memory_directory_is_an_error_not_a_crash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = memory_main(["lint", "--workspace", str(tmp_path / "nope")])

    assert code == 1
    assert "lint failed" in capsys.readouterr().err


def test_the_lint_never_writes(tmp_path: Path) -> None:
    workspace = _bare(tmp_path)
    fact = workspace / "memory" / "fact.yaml"
    record_entry(
        fact,
        id="f1",
        rule="A fact.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="r1",
    )
    before = {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}

    lint_workspace(workspace)

    after = {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    assert before == after


def test_lint_points_out_two_active_facts_that_seem_to_say_the_same_thing(tmp_path: Path) -> None:
    ws = _bare(tmp_path)
    memory_main(
        [
            "remember",
            "这周操作者每天只有 30 分钟学习时间",
            "--said",
            "这周操作者每天只有 30 分钟学习时间",
            "--workspace",
            str(ws),
        ]
    )
    memory_main(
        [
            "remember",
            "下周开始操作者每天有一小时学习时间",
            "--said",
            "下周开始操作者每天有一小时学习时间",
            "--workspace",
            str(ws),
        ]
    )

    [finding] = [f for f in lint_workspace(ws).findings if f.code == "resembling-active-facts"]

    assert finding.group == "consolidation"
    earlier, later = finding.subject.split(", ")
    assert "30 分钟" in finding.detail.split(" / ")[0]  # the older statement comes first
    assert f"forget fact:{earlier}" in finding.fix and later not in finding.fix
