"""No brain test may start a real harness: they cost usage and change real accounts."""

from __future__ import annotations

import shutil

import pytest

_SAFE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


@pytest.fixture(autouse=True)
def _no_real_harness(monkeypatch: pytest.MonkeyPatch, tmp_path_factory) -> None:
    for cli in ("claude", "codex", "cursor-agent", "agy"):
        found = shutil.which(cli, path=_SAFE_PATH)
        assert found is None, f"{cli} is on the safe PATH ({found}); a test could start it"
    monkeypatch.setenv("PATH", _SAFE_PATH)
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))  # hides ~/.local/bin
