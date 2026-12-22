"""No brain test may start a real harness: they cost usage and change real accounts."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from tests.brain.bench import Bench
from tests.brain.test_sprint import make_repo

from adapter.codex import materialize_codex
from adapter.cursor import materialize_cursor
from adapter.init import init_workspace
from brain.sprint import start_sprint
from brain.status import stop

_SAFE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


@pytest.fixture(autouse=True)
def _no_real_harness(monkeypatch: pytest.MonkeyPatch, tmp_path_factory) -> None:
    for cli in ("claude", "codex", "cursor-agent", "agy"):
        found = shutil.which(cli, path=_SAFE_PATH)
        assert found is None, f"{cli} is on the safe PATH ({found}); a test could start it"
    monkeypatch.setenv("PATH", _SAFE_PATH)
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))  # hides ~/.local/bin


FAKE = "import sys, time\ntime.sleep(float(sys.argv[1]))\nprint('ok')\n"


@pytest.fixture
def sprint(tmp_path: Path):
    ws = tmp_path / "ws"
    init_workspace(ws, harness="claude")
    materialize_codex(ws)
    materialize_cursor(ws)
    s = start_sprint(ws, "T", make_repo(tmp_path / "proj"))
    data = yaml.safe_load((s.folder / "tasks.yaml").read_text(encoding="utf-8"))
    data["test"] = "true"
    data["tasks"] = [{"id": "A", "goal": "make x two", "acceptance": ["x == 2"],
                      "coder": "claude", "auditor": "codex", "backup": "cursor"}]
    (s.folder / "tasks.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    script = tmp_path / "fake.py"
    script.write_text(FAKE, encoding="utf-8")
    return s


@pytest.fixture
def bench(tmp_path: Path):
    made = Bench(tmp_path)
    yield made
    stop(made.sprint)


@pytest.fixture
def recorded():
    """A real CLI's output for a tiny audit, recorded on 2026-12-23; paths and ids replaced."""
    folder = Path(__file__).parent / "fixtures"
    return lambda name: (folder / f"audit-{name}").read_text(encoding="utf-8")
