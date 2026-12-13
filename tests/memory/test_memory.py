"""Memory seam: entry schema, status transitions, conflict, and run load-set."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from memory import (
    MemoryEntry,
    archive_move,
    confirm_entry,
    load_hot_set,
    load_set,
    parse_entry,
    parse_episode,
    propose_fact_from_episode,
    query_facts,
    query_timeline,
    record_entry,
    record_episode,
    retire_entry,
    select_facts_as_of,
    winning_entry,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_entry_reads_settled_fields() -> None:
    entry = parse_entry(FIXTURES / "human_active.yaml")

    assert entry.id == "mem-001"
    assert entry.rule == "Linear dimensions in this project are millimetres."
    assert entry.scope == "project"
    assert entry.author == "human"
    assert entry.status == "active"
    assert entry.created_at == "2026-09-15T10:00:00+00:00"
    assert entry.source_run == "run-1"
    assert entry.fact_key is None
    assert entry.effective_fact_key == "mem-001"
    assert entry.effective_from is None
    assert entry.effective_to is None
    assert entry.tags == ()


def test_parse_entry_reads_optional_layer_fields() -> None:
    entry = parse_entry(FIXTURES / "temporal_fact.yaml")

    assert entry.id == "quota-2026-09-18"
    assert entry.fact_key == "daily-quota"
    assert entry.effective_fact_key == "daily-quota"
    assert entry.effective_from == "2026-09-18T00:00:00+00:00"
    assert entry.effective_to is None
    assert entry.tags == ("billing", "quota")


def test_record_entry_persists_optional_layer_fields(tmp_path: Path) -> None:
    destination = tmp_path / "quota.yaml"

    recorded = record_entry(
        destination,
        id="quota-2026-09-18",
        rule="Daily quota for this project is 2000.",
        scope="project",
        author="human",
        created_at="2026-09-17T10:00:00+00:00",
        source_run="run-3",
        fact_key="daily-quota",
        effective_from="2026-09-18T00:00:00+00:00",
        tags=("billing", "quota"),
    )

    assert recorded.fact_key == "daily-quota"
    assert recorded.effective_from == "2026-09-18T00:00:00+00:00"
    assert recorded.tags == ("billing", "quota")
    assert parse_entry(destination) == recorded
    on_disk = yaml.safe_load(destination.read_text(encoding="utf-8"))
    assert "effective_to" not in on_disk
    assert on_disk["tags"] == ["billing", "quota"]


def test_parse_entry_rejects_missing_settled_field() -> None:
    with pytest.raises(ValueError, match="source_run"):
        parse_entry(FIXTURES / "missing_source_run.yaml")


def test_parse_entry_rejects_created_at_that_is_not_a_timestamp() -> None:
    with pytest.raises(ValueError, match="created_at"):
        parse_entry(FIXTURES / "invalid_created_at.yaml")


def test_human_authored_entry_is_active_without_confirmation(tmp_path: Path) -> None:
    destination = tmp_path / "mem-002.yaml"

    recorded = record_entry(
        destination,
        id="mem-002",
        rule="Door families in this task use the project prefix.",
        scope="task",
        author="human",
        created_at="2026-09-15T11:00:00+00:00",
        source_run="run-1",
    )

    assert recorded.status == "active"
    assert recorded.author == "human"
    loaded = parse_entry(destination)
    assert loaded == recorded
    assert loaded.status == "active"


def test_agent_authored_entry_stays_proposed_until_confirmed(tmp_path: Path) -> None:
    destination = tmp_path / "mem-003.yaml"

    recorded = record_entry(
        destination,
        id="mem-003",
        rule="Inferred: sheets in this model are numbered by discipline.",
        scope="project",
        author="agent",
        created_at="2026-09-15T12:00:00+00:00",
        source_run="run-1",
    )

    assert recorded.status == "proposed"
    assert parse_entry(destination).status == "proposed"


def test_operator_confirmation_activates_agent_entry_via_status_field(tmp_path: Path) -> None:
    destination = tmp_path / "mem-003.yaml"
    record_entry(
        destination,
        id="mem-003",
        rule="Inferred: sheets in this model are numbered by discipline.",
        scope="project",
        author="agent",
        created_at="2026-09-15T12:00:00+00:00",
        source_run="run-1",
    )

    confirmed = confirm_entry(destination)

    assert confirmed.status == "active"
    on_disk = parse_entry(destination)
    assert on_disk.status == "active"
    assert on_disk.author == "agent"


def test_operator_confirmation_does_not_reactivate_a_retired_entry(tmp_path: Path) -> None:
    destination = tmp_path / "mem-retired.yaml"
    destination.write_text(
        (FIXTURES / "retired.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="retired"):
        confirm_entry(destination)

    assert parse_entry(destination).status == "retired"


def test_narrower_scope_wins_conflict_over_newer_project_entry() -> None:
    project = MemoryEntry(
        id="mem-old-project",
        rule="Use metres for linear dimensions.",
        scope="project",
        author="human",
        status="active",
        created_at="2026-09-16T10:00:00+00:00",
        source_run="run-2",
    )
    task = MemoryEntry(
        id="mem-task",
        rule="This task uses millimetres for linear dimensions.",
        scope="task",
        author="human",
        status="active",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )

    assert winning_entry([project, task]) == task


def test_newer_entry_wins_conflict_when_scope_matches() -> None:
    older = MemoryEntry(
        id="mem-older",
        rule="Use the A- prefix for architectural sheets.",
        scope="project",
        author="human",
        status="active",
        created_at="2026-09-14T10:00:00+00:00",
        source_run="run-1",
    )
    newer = MemoryEntry(
        id="mem-newer",
        rule="Use the AR- prefix for architectural sheets.",
        scope="project",
        author="human",
        status="active",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-2",
    )

    assert winning_entry([older, newer]) == newer


def test_load_set_for_a_task_run_is_active_in_scope_entries_only(tmp_path: Path) -> None:
    record_entry(
        tmp_path / "mem-project.yaml",
        id="mem-project",
        rule="Linear dimensions in this project are millimetres.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )
    record_entry(
        tmp_path / "mem-task.yaml",
        id="mem-task",
        rule="Door families in this task use the project prefix.",
        scope="task",
        author="human",
        created_at="2026-09-15T11:00:00+00:00",
        source_run="run-1",
    )
    record_entry(
        tmp_path / "mem-proposed.yaml",
        id="mem-proposed",
        rule="Inferred: sheets are numbered by discipline.",
        scope="project",
        author="agent",
        created_at="2026-09-15T12:00:00+00:00",
        source_run="run-1",
    )
    (tmp_path / "mem-retired.yaml").write_text(
        (FIXTURES / "retired.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    loaded = load_set(tmp_path, run_scope="task")

    assert {entry.id for entry in loaded} == {"mem-project", "mem-task"}
    assert all(entry.status == "active" for entry in loaded)


def test_load_set_for_a_project_run_excludes_task_scoped_entries(tmp_path: Path) -> None:
    record_entry(
        tmp_path / "mem-project.yaml",
        id="mem-project",
        rule="Linear dimensions in this project are millimetres.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )
    record_entry(
        tmp_path / "mem-task.yaml",
        id="mem-task",
        rule="Door families in this task use the project prefix.",
        scope="task",
        author="human",
        created_at="2026-09-15T11:00:00+00:00",
        source_run="run-1",
    )

    loaded = load_set(tmp_path, run_scope="project")

    assert [entry.id for entry in loaded] == ["mem-project"]


def test_select_facts_as_of_picks_version_valid_on_that_clock(tmp_path: Path) -> None:
    record_entry(
        tmp_path / "quota-1000.yaml",
        id="quota-1000",
        rule="Daily quota is 1000.",
        scope="project",
        author="human",
        created_at="2026-09-16T10:00:00+00:00",
        source_run="run-1",
        fact_key="daily-quota",
        effective_from="2026-09-16T00:00:00+00:00",
        effective_to="2026-09-17T23:59:59+00:00",
    )
    record_entry(
        tmp_path / "quota-2000.yaml",
        id="quota-2000",
        rule="Daily quota is 2000.",
        scope="project",
        author="human",
        created_at="2026-09-17T10:00:00+00:00",
        source_run="run-2",
        fact_key="daily-quota",
        effective_from="2026-09-18T00:00:00+00:00",
    )

    on_17 = select_facts_as_of(
        tmp_path, run_scope="project", as_of="2026-09-17T12:00:00+00:00"
    )
    on_18 = select_facts_as_of(
        tmp_path, run_scope="project", as_of="2026-09-18T12:00:00+00:00"
    )

    assert [entry.id for entry in on_17.facts] == ["quota-1000"]
    assert on_17.overlap_warnings == ()
    assert [entry.id for entry in on_18.facts] == ["quota-2000"]


def test_select_facts_as_of_warns_on_overlapping_versions(tmp_path: Path) -> None:
    record_entry(
        tmp_path / "quota-a.yaml",
        id="quota-a",
        rule="Daily quota is 1000.",
        scope="project",
        author="human",
        created_at="2026-09-16T10:00:00+00:00",
        source_run="run-1",
        fact_key="daily-quota",
        effective_from="2026-09-16T00:00:00+00:00",
    )
    record_entry(
        tmp_path / "quota-b.yaml",
        id="quota-b",
        rule="Daily quota is 2000.",
        scope="project",
        author="human",
        created_at="2026-09-17T10:00:00+00:00",
        source_run="run-2",
        fact_key="daily-quota",
        effective_from="2026-09-16T00:00:00+00:00",
    )

    selected = select_facts_as_of(
        tmp_path, run_scope="project", as_of="2026-09-17T12:00:00+00:00"
    )

    assert [entry.id for entry in selected.facts] == ["quota-b"]
    assert any("daily-quota" in warning for warning in selected.overlap_warnings)


def test_record_and_parse_episode(tmp_path: Path) -> None:
    path = tmp_path / "episodes" / "ep-001.yaml"
    path.parent.mkdir()

    recorded = record_episode(
        path,
        id="ep-001",
        rule="On this run length parameters were treated as millimetres.",
        observed_at="2026-09-15T15:00:00+00:00",
        source_run="run-1",
        author="agent",
    )

    assert recorded.status == "proposed"
    assert parse_episode(path) == recorded
    assert recorded.promoted_to is None


def test_propose_fact_from_episode_writes_proposed_fact_with_effective_from(
    tmp_path: Path,
) -> None:
    episode_path = tmp_path / "episodes" / "ep-001.yaml"
    episode_path.parent.mkdir()
    record_episode(
        episode_path,
        id="ep-001",
        rule="On this run length parameters were treated as millimetres.",
        observed_at="2026-09-15T15:00:00+00:00",
        source_run="run-1",
        author="agent",
    )
    fact_path = tmp_path / "sample-length-mm.yaml"

    fact = propose_fact_from_episode(
        episode_path,
        fact_destination=fact_path,
        fact_id="sample-length-mm",
        rule="This Sample model length unit is mm.",
        scope="project",
        fact_key="length-unit",
    )

    assert fact.status == "proposed"
    assert fact.author == "agent"
    assert fact.effective_from == "2026-09-15T15:00:00+00:00"
    assert fact.fact_key == "length-unit"
    assert parse_episode(episode_path).promoted_to == "sample-length-mm"
    assert parse_entry(fact_path) == fact


def test_load_hot_set_is_facts_and_graph_only(tmp_path: Path) -> None:
    """The Timeline slot was retracted, not left unimplemented."""
    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    record_entry(
        memory_dir / "unit.yaml",
        id="unit-mm",
        rule="Length is mm.",
        scope="project",
        author="human",
        created_at="2026-09-01T00:00:00+08:00",
        source_run="run-1",
    )

    hot = load_hot_set(memory_dir, run_scope="project")

    assert [entry.id for entry in hot.facts] == ["unit-mm"]
    assert not hasattr(hot, "summaries")


def test_query_facts_filters_by_tag_and_text(tmp_path: Path) -> None:
    record_entry(
        tmp_path / "quota.yaml",
        id="quota",
        rule="Daily quota is 2000.",
        scope="project",
        author="human",
        created_at="2026-09-17T10:00:00+00:00",
        source_run="run-1",
        tags=("billing", "quota"),
    )
    record_entry(
        tmp_path / "unit.yaml",
        id="unit",
        rule="Length unit is mm.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
        tags=("units",),
    )

    by_tag = query_facts(tmp_path, tags=("billing",))
    by_text = query_facts(tmp_path, text="millimetres")
    # rule says "mm" not millimetres — use mm
    by_mm = query_facts(tmp_path, text="mm")

    assert [entry.id for entry in by_tag] == ["quota"]
    assert by_text == ()
    assert [entry.id for entry in by_mm] == ["unit"]


def test_query_timeline_returns_episodes(tmp_path: Path) -> None:
    """Prose summaries are gone; the evidence axis is Episodes plus the raw stores."""
    episodes = tmp_path / "episodes"
    episodes.mkdir()
    record_episode(
        episodes / "ep.yaml",
        id="ep-1",
        rule="On run-1 we treated length as mm.",
        observed_at="2026-09-02T00:00:00+08:00",
        source_run="run-1",
        author="agent",
    )

    timeline = query_timeline(episodes_dir=episodes)

    assert [item.id for item in timeline.episodes] == ["ep-1"]


def test_retire_entry_and_archive_move(tmp_path: Path) -> None:
    path = tmp_path / "memory" / "old.yaml"
    path.parent.mkdir()
    record_entry(
        path,
        id="old",
        rule="Obsolete naming prefix.",
        scope="project",
        author="human",
        created_at="2026-09-10T10:00:00+00:00",
        source_run="run-0",
    )
    archive_dir = tmp_path / "memory" / "archive"

    retired = retire_entry(path)
    moved = archive_move(path, archive_dir=archive_dir)

    assert retired.status == "retired"
    assert moved == archive_dir / "old.yaml"
    assert moved.is_file()
    assert not path.exists()
    assert parse_entry(moved).status == "retired"


def test_hot_set_skips_graph_yaml_and_ignores_json_episode_archives(tmp_path: Path) -> None:
    facts = tmp_path / "memory"
    facts.mkdir()
    (facts / "graph.yaml").write_text("entities: []\nedges: []\n", encoding="utf-8")
    record_entry(
        facts / "pref.yaml",
        id="pref-short",
        rule="Prefer short answers.",
        scope="project",
        author="human",
        created_at="2026-09-18T00:00:00+00:00",
        source_run="run-dummy",
    )
    episodes = facts / "episodes"
    (episodes / "active").mkdir(parents=True)
    (episodes / "active" / "wiki.json").write_text(
        '{"id": "wiki", "status": "active", "project_name": "not a Fact"}\n',
        encoding="utf-8",
    )
    record_episode(
        episodes / "ep-1.yaml",
        id="ep-1",
        rule="Tried a JSON archive; that is not Memory.",
        observed_at="2026-09-18T00:00:00+00:00",
        source_run="run-dummy",
        author="agent",
    )

    hot = load_hot_set(facts, run_scope="project")
    timeline = query_timeline(episodes_dir=episodes)

    assert [entry.id for entry in hot.facts] == ["pref-short"]
    assert [episode.id for episode in timeline.episodes] == ["ep-1"]





