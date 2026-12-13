"""Skill seam: markdown schema, confirm transition, content rules, reuse demotion."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from score import score_run
from skills import confirm_skill, draft_skill, evaluate_reuse, parse_skill

FIXTURES = Path(__file__).parent / "fixtures"
SCORE_FIXTURES = Path(__file__).parent.parent / "score" / "fixtures"
ANSWER_KEY = SCORE_FIXTURES / "answer_key.yaml"
PROCEDURE = (
    "# Single-model parameters audit\n\n"
    "1. Extract the parameter values the profile needs from the current model.\n"
    "2. Judge each observed value against that check's threshold.\n"
    "3. Deliver YAML with observed, threshold, and evidence_chunks."
)


def test_parse_skill_reads_status_and_source_runs() -> None:
    skill = parse_skill(FIXTURES / "draft.md")

    assert skill.id == "skill-single-model-parameters"
    assert skill.status == "draft"
    assert skill.source_runs == ("run-1", "run-2")
    assert skill.memory_ids == ("mem-001",)


def test_parse_skill_rejects_missing_source_runs() -> None:
    with pytest.raises(ValueError, match="source_runs"):
        parse_skill(FIXTURES / "missing_source_runs.md")


def test_draft_skill_is_not_active_until_confirmed(tmp_path: Path) -> None:
    destination = tmp_path / "skill-single-model-parameters.md"

    drafted = draft_skill(
        destination,
        id="skill-single-model-parameters",
        source_runs=["run-1", "run-2"],
        memory_ids=["mem-001"],
        procedure=PROCEDURE,
        description="When this kind of work comes back.",
    )

    assert drafted.status == "draft"
    assert parse_skill(destination).status == "draft"
    assert parse_skill(destination).source_runs == ("run-1", "run-2")


def _active_skill(destination: Path) -> None:
    draft_skill(
        destination,
        id="skill-single-model-parameters",
        source_runs=["run-1", "run-2"],
        memory_ids=["mem-001"],
        procedure=PROCEDURE,
        description="When this kind of work comes back.",
    )
    confirm_skill(destination)


def test_operator_confirmation_activates_a_draft_via_status_field(tmp_path: Path) -> None:
    destination = tmp_path / "skill-single-model-parameters.md"
    draft_skill(
        destination,
        id="skill-single-model-parameters",
        source_runs=["run-1", "run-2"],
        memory_ids=["mem-001"],
        procedure="1. Extract.\n2. Judge.\n3. Deliver.",
        description="When this kind of work comes back.",
    )

    confirmed = confirm_skill(destination, now=datetime(2026, 9, 27, 10, 0, tzinfo=UTC))

    assert confirmed.status == "active"
    on_disk = parse_skill(destination)
    assert on_disk.status == "active"
    assert on_disk.source_runs == ("run-1", "run-2")
    # lint judges use only by runs after this moment
    assert on_disk.confirmed_at == "2026-09-27T10:00:00+00:00"


def test_operator_confirmation_activates_a_proposed_skill(tmp_path: Path) -> None:
    destination = tmp_path / "skill-proposed.md"
    destination.write_text(
        (FIXTURES / "proposed.md").read_text(encoding="utf-8"), encoding="utf-8"
    )

    confirmed = confirm_skill(destination)

    assert confirmed.status == "active"
    assert parse_skill(destination).status == "active"


def test_operator_confirmation_does_not_reactivate_a_retired_skill(tmp_path: Path) -> None:
    destination = tmp_path / "skill-retired.md"
    destination.write_text(
        (FIXTURES / "retired.md").read_text(encoding="utf-8"), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="retired"):
        confirm_skill(destination)

    assert parse_skill(destination).status == "retired"


def test_skill_rejects_embedded_project_facts() -> None:
    with pytest.raises(ValueError, match="facts"):
        parse_skill(FIXTURES / "with_project_fact.md")


def test_skill_rejects_standards_dumps() -> None:
    with pytest.raises(ValueError, match="standards"):
        parse_skill(FIXTURES / "with_standards_dump.md")


def test_worse_reuse_score_demotes_skill_to_proposed(tmp_path: Path) -> None:
    destination = tmp_path / "skill-single-model-parameters.md"
    _active_skill(destination)
    earlier = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_match.yaml")
    later = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_mismatch.yaml")

    result = evaluate_reuse(destination, later=later, earlier=earlier)

    assert result.status == "proposed"
    assert parse_skill(destination).status == "proposed"


def test_hold_out_drop_on_reuse_demotes_skill_to_proposed(tmp_path: Path) -> None:
    destination = tmp_path / "skill-single-model-parameters.md"
    _active_skill(destination)
    earlier = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_match.yaml")
    later = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_holdout_miss.yaml")

    result = evaluate_reuse(destination, later=later, earlier=earlier)

    assert result.status == "proposed"
    assert parse_skill(destination).status == "proposed"


def test_no_lower_reuse_score_leaves_skill_active(tmp_path: Path) -> None:
    destination = tmp_path / "skill-single-model-parameters.md"
    _active_skill(destination)
    earlier = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_match.yaml")
    later = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_match.yaml")

    result = evaluate_reuse(destination, later=later, earlier=earlier)

    assert result.status == "active"
    assert parse_skill(destination).status == "active"


def test_reuse_score_does_not_activate_an_unconfirmed_skill(tmp_path: Path) -> None:
    destination = tmp_path / "skill-single-model-parameters.md"
    draft_skill(
        destination,
        id="skill-single-model-parameters",
        source_runs=["run-1", "run-2"],
        memory_ids=["mem-001"],
        procedure=PROCEDURE,
        description="When this kind of work comes back.",
    )
    earlier = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_match.yaml")
    later = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_match.yaml")

    result = evaluate_reuse(destination, later=later, earlier=earlier)

    assert result.status == "draft"
    assert parse_skill(destination).status == "draft"


def test_worse_reuse_score_does_not_rewrite_an_unconfirmed_skill(tmp_path: Path) -> None:
    destination = tmp_path / "skill-single-model-parameters.md"
    draft_skill(
        destination,
        id="skill-single-model-parameters",
        source_runs=["run-1", "run-2"],
        memory_ids=["mem-001"],
        procedure=PROCEDURE,
        description="When this kind of work comes back.",
    )
    earlier = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_match.yaml")
    later = score_run(ANSWER_KEY, SCORE_FIXTURES / "run_mismatch.yaml")

    result = evaluate_reuse(destination, later=later, earlier=earlier)

    assert result.status == "draft"
    assert parse_skill(destination).status == "draft"
