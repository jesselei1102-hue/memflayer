"""Codex compresses old rollouts to `.jsonl.zst`; their runs said "log not found"."""

from __future__ import annotations

import importlib
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from traces import usage
from traces.backfill import backfill_usage, index_codex_turns
from traces.usage import codex_usage, find_codex_rollout

FIXTURE = Path(__file__).parent / "fixtures" / "codex_rollout.jsonl"


@pytest.fixture
def compressed(tmp_path: Path) -> Path:
    try:
        data = importlib.import_module("compression.zstd").compress(FIXTURE.read_bytes())
    except ImportError:
        if not shutil.which("zstd"):
            pytest.skip("no zstd here: neither Python 3.14 nor the command")
        data = subprocess.run(
            ["zstd", "-qc"], input=FIXTURE.read_bytes(), capture_output=True, check=True
        ).stdout
    path = tmp_path / "sessions" / "2026" / "10" / "rollout-2026-10-14T23-01-08-sess-A.jsonl.zst"
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    return path


def test_a_compressed_rollout_counts_as_the_plain_one(compressed: Path) -> None:
    for turn in ("t1", "t2", "t3", "t4"):
        assert codex_usage(compressed, turn) == codex_usage(FIXTURE, turn)


def test_a_compressed_rollout_is_found_by_session(compressed: Path, tmp_path: Path) -> None:
    assert find_codex_rollout("sess-A", tmp_path / "sessions") == compressed


def test_backfill_fills_what_it_once_could_not_find(compressed: Path, tmp_path: Path) -> None:
    traces = tmp_path / "ws" / "memory" / "traces"
    traces.mkdir(parents=True)
    body = {"run_id": "t1", "run_id_source": "turn_id"}
    missed = {**body, "usage": {"status": "unavailable", "reason": "log not found"}}
    (traces / "t1.yaml").write_text(yaml.safe_dump(missed), encoding="utf-8")
    kept = {"status": "ok", "source": "codex-rollout", "input_tokens": 7}
    (traces / "t4.yaml").write_text(
        yaml.safe_dump({**body, "run_id": "t4", "usage": kept}), encoding="utf-8"
    )

    report = backfill_usage(
        tmp_path / "ws",
        codex_sessions=tmp_path / "sessions",
        claude_projects=tmp_path / "none",
        dry_run=False,
    )

    assert report.filled == 1
    assert yaml.safe_load((traces / "t1.yaml").read_text())["usage"]["input_tokens"] == 3000
    assert yaml.safe_load((traces / "t4.yaml").read_text())["usage"] == kept


def test_without_a_decoder_the_reason_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "rollout-x.jsonl.zst"
    path.write_bytes(b"\x28\xb5\x2f\xfd")
    monkeypatch.setattr(usage, "_decompress", lambda data: None)

    assert "compressed" in codex_usage(path, "t1")["reason"]


def test_a_damaged_compressed_log_says_so_and_never_raises(
    compressed: Path, tmp_path: Path
) -> None:
    compressed.write_bytes(b"not zstd at all")

    assert codex_usage(compressed, "t1")["reason"] == "log is compressed and cannot be read"
    index, unread = index_codex_turns(tmp_path / "sessions")
    assert (index, unread) == ({}, 1)
