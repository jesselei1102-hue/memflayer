"""Observed sprint history requires neither git nor running workers."""

from dataclasses import replace
from pathlib import Path

from brain.board_children import ChildView
from brain.board_data import BoardSnapshot, load_board
from brain.board_stats import BoardStats
from brain.sprint import Sprint, write_json


def _snapshot(root: Path, **states: str) -> BoardSnapshot:
    sprint = Sprint(root, "test", root)
    tasks = [{"id": name, "coder": "claude", "auditor": "codex"} for name in states]
    write_json(sprint.folder / "tasks.yaml", {"tasks": tasks})
    write_json(sprint.folder / "tasks-state.json", {k: {"state": v} for k, v in states.items()})
    return load_board(sprint)


def test_history_includes_blocked_waiting_and_children_on_separate_runs(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path, A="planned", B="merged", C="hard", D="passed", E="coding")
    rows = (
        ChildView("s1", "test", "Write checks", "ended"),
        ChildView("s2", "docs", "Update manual", "running"),
    )
    workers = tuple(
        replace(w, children=(child,)) for w, child in zip(snap.workers, rows, strict=False)
    )
    assert len(workers) == 2
    stats = BoardStats()
    stats.observe(replace(snap, workers=workers), 0.0)
    assert list(stats.history) == [(3, 2, 1)]
    assert stats.bins(3) == [0, 0, 0]
    for i in range(1, 30):
        stats.observe(snap, float(i))
    assert list(stats.history) == [(3, 0, 1)] * 26


def test_only_observed_merges_in_elapsed_time_buckets(tmp_path: Path) -> None:
    stats = BoardStats()
    stats.observe(_snapshot(tmp_path, A="passed", B="merged", C="coding"), 5)
    stats.observe(_snapshot(tmp_path, A="merged", B="merged", C="passed", D="merged"), 20)
    assert stats.recent("A")
    assert not stats.recent("B") and not stats.recent("D")
    assert stats.bins(3) == [0, 0, 1]
    merged = _snapshot(tmp_path, A="merged", B="merged", C="merged", D="merged")
    stats.observe(merged, 23)
    assert not stats.recent("A") and stats.recent("C")
    stats.observe(merged, 80)
    assert stats.bins(3) == [0, 1, 1]
    stats.observe(merged, 200)
    assert stats.bins(3) == [1, 0, 0]
    stats.observe(merged, 203)
    assert stats.bins(3) == [0, 0, 0]


def test_missing_partial_duplicate_and_recovered_state_are_not_merges(tmp_path: Path) -> None:
    stats = BoardStats()
    first = _snapshot(tmp_path, A="coding", B="passed")
    merged = _snapshot(tmp_path, A="merged", B="merged")
    stats.observe(first, 0)
    stats.observe(_snapshot(tmp_path, A="coding"), 1)
    stats.observe(_snapshot(tmp_path, A="coding", B="merged"), 2)
    assert stats.bins(1) == [0]
    gaps = (
        _snapshot(tmp_path),
        replace(first, warning="partial"),
        replace(first, tasks=first.tasks + first.tasks),
    )
    for i, gap in enumerate(gaps, 1):
        stats.observe(first, i * 3)
        stats.observe(gap, i * 3 + 1)
        stats.observe(merged, i * 3 + 2)
        assert stats.bins(1) == [0]
    stats.observe(_snapshot(tmp_path, A="planned", B="planned"), 12)
    stats.observe(merged, 13)
    assert stats.bins(1) == [0]


def test_opening_during_bad_state_read_cannot_invent_a_merge(tmp_path: Path) -> None:
    stats = BoardStats()
    valid = _snapshot(tmp_path, A="merged")
    (valid.folder / "tasks-state.json").write_text("{broken", encoding="utf-8")
    stats.observe(load_board(Sprint(tmp_path, "test", tmp_path)), 1)
    stats.observe(valid, 2)
    assert not stats.recent("A")
    assert stats.bins(3) == [0, 0, 0]
