"""Trace tests never read the operator's own Codex sessions."""

from __future__ import annotations

from pathlib import Path

import pytest

from traces import usage


@pytest.fixture(autouse=True)
def _no_home_codex_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usage, "CODEX_SESSIONS", tmp_path / "no-codex-sessions")
