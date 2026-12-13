"""Score seam: Answer key + run result YAML → Score; Score vs Score → no lower."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from score import Score, Totals, UnsignedAnswerKeyError, no_lower, score_run, write_score

FIXTURES = Path(__file__).parent / "fixtures"
ANSWER_KEY = FIXTURES / "answer_key.yaml"


def test_matching_run_emits_score_keyed_by_run_id() -> None:
    score = score_run(ANSWER_KEY, FIXTURES / "run_match.yaml")

    assert score.run_id == "run-match"
    assert score.total == Totals(matched=4, items=4)
    assert score.categories == {
        "naming": Totals(matched=2, items=2),
        "size": Totals(matched=1, items=1),
        "parameters": Totals(matched=1, items=1),
    }
    assert score.hold_out == Totals(matched=2, items=2)


def test_mismatch_lowers_only_the_affected_category_and_total() -> None:
    score = score_run(ANSWER_KEY, FIXTURES / "run_mismatch.yaml")

    assert score.run_id == "run-mismatch"
    assert score.total == Totals(matched=3, items=4)
    assert score.categories["naming"] == Totals(matched=1, items=2)
    assert score.categories["size"] == Totals(matched=1, items=1)
    assert score.categories["parameters"] == Totals(matched=1, items=1)
    assert score.hold_out == Totals(matched=2, items=2)


def test_hold_out_matches_do_not_count_toward_categories_or_total() -> None:
    score = score_run(ANSWER_KEY, FIXTURES / "run_holdout_overfit.yaml")

    assert score.total == Totals(matched=0, items=4)
    assert score.categories == {
        "naming": Totals(matched=0, items=2),
        "size": Totals(matched=0, items=1),
        "parameters": Totals(matched=0, items=1),
    }
    assert score.hold_out == Totals(matched=2, items=2)


def test_hold_out_misses_leave_visible_totals_intact() -> None:
    score = score_run(ANSWER_KEY, FIXTURES / "run_holdout_miss.yaml")

    assert score.total == Totals(matched=4, items=4)
    assert score.hold_out == Totals(matched=0, items=2)


def test_no_lower_when_later_matches_or_beats_earlier_on_every_bucket() -> None:
    match = score_run(ANSWER_KEY, FIXTURES / "run_match.yaml")
    mismatch = score_run(ANSWER_KEY, FIXTURES / "run_mismatch.yaml")

    assert no_lower(match, match) is True
    assert no_lower(match, mismatch) is True


def test_no_lower_false_when_later_drops_a_visible_category() -> None:
    match = score_run(ANSWER_KEY, FIXTURES / "run_match.yaml")
    mismatch = score_run(ANSWER_KEY, FIXTURES / "run_mismatch.yaml")

    assert no_lower(mismatch, match) is False


def test_no_lower_false_when_later_drops_only_hold_out() -> None:
    match = score_run(ANSWER_KEY, FIXTURES / "run_match.yaml")
    hold_out_miss = score_run(ANSWER_KEY, FIXTURES / "run_holdout_miss.yaml")

    assert hold_out_miss.total == match.total
    assert no_lower(hold_out_miss, match) is False


def test_no_lower_false_when_one_category_drops_even_if_total_holds() -> None:
    earlier = Score(
        run_id="run-a",
        total=Totals(matched=2, items=4),
        categories={"naming": Totals(matched=2, items=2), "size": Totals(matched=0, items=2)},
        hold_out=Totals(matched=1, items=2),
    )
    later = Score(
        run_id="run-b",
        total=Totals(matched=2, items=4),
        categories={"naming": Totals(matched=1, items=2), "size": Totals(matched=1, items=2)},
        hold_out=Totals(matched=1, items=2),
    )

    assert no_lower(later, earlier) is False


def test_write_score_records_run_id_categories_and_hold_out(tmp_path: Path) -> None:
    score = score_run(ANSWER_KEY, FIXTURES / "run_match.yaml")
    destination = tmp_path / "score.yaml"

    write_score(score, destination)

    written = yaml.safe_load(destination.read_text(encoding="utf-8"))
    assert written["run_id"] == "run-match"
    assert written["total"] == {"matched": 4, "items": 4}
    assert written["categories"]["naming"] == {"matched": 2, "items": 2}
    assert written["hold_out"] == {"matched": 2, "items": 2}
    assert "self_assessment" not in written
    assert "confidence" not in written
    assert "all items look correct" not in destination.read_text(encoding="utf-8")


def test_score_run_rejects_unsigned_answer_key() -> None:
    with pytest.raises(UnsignedAnswerKeyError):
        score_run(FIXTURES / "answer_key_unsigned.yaml", FIXTURES / "run_match.yaml")


def test_score_run_rejects_answer_key_when_sign_off_is_omitted() -> None:
    with pytest.raises(UnsignedAnswerKeyError):
        score_run(FIXTURES / "answer_key_signoff_omitted.yaml", FIXTURES / "run_match.yaml")


def test_score_run_rejects_partially_signed_answer_key() -> None:
    with pytest.raises(UnsignedAnswerKeyError):
        score_run(FIXTURES / "answer_key_partially_signed.yaml", FIXTURES / "run_match.yaml")


def test_score_run_rejects_answer_key_without_model_reference() -> None:
    with pytest.raises(ValueError, match="model"):
        score_run(FIXTURES / "answer_key_missing_model.yaml", FIXTURES / "run_match.yaml")
