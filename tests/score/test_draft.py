"""Draft helper seam: MCP-shaped YAML / fixtures → unsigned Answer key rows."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from score import Totals, UnsignedAnswerKeyError, draft_answer_key, score_run

FIXTURES = Path(__file__).parent / "fixtures"


def test_draft_helper_writes_unsigned_rows_from_mcp_fixture(tmp_path: Path) -> None:
    destination = tmp_path / "answer_key.yaml"

    draft_answer_key(FIXTURES / "mcp_observations.yaml", destination)

    drafted = yaml.safe_load(destination.read_text(encoding="utf-8"))
    assert drafted["model"] == "/operator/models/vendor-submission.rvt"
    assert drafted["items"] == [
        {
            "id": "NAM-001",
            "category": "naming",
            "hold_out": False,
            "observed": "PROJ-AR-0001",
            "result": "yes",
            "signed_off": False,
        },
        {
            "id": "SIZE-001",
            "category": "size",
            "hold_out": True,
            "observed": "420 MB",
            "result": "yes",
            "signed_off": False,
        },
    ]


def test_drafted_answer_key_is_rejected_for_scored_runs(tmp_path: Path) -> None:
    destination = tmp_path / "answer_key.yaml"
    draft_answer_key(FIXTURES / "mcp_observations.yaml", destination)

    with pytest.raises(UnsignedAnswerKeyError):
        score_run(destination, FIXTURES / "run_match.yaml")


def test_operator_signed_draft_matches_run_pass_fail(tmp_path: Path) -> None:
    destination = tmp_path / "answer_key.yaml"
    draft_answer_key(FIXTURES / "mcp_observations.yaml", destination)
    drafted = yaml.safe_load(destination.read_text(encoding="utf-8"))
    for item in drafted["items"]:
        item["signed_off"] = True
    destination.write_text(yaml.safe_dump(drafted, sort_keys=False), encoding="utf-8")

    score = score_run(destination, FIXTURES / "run_match.yaml")

    assert score.total == Totals(matched=1, items=1)
    assert score.hold_out == Totals(matched=1, items=1)
