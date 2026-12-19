"""roster: which harnesses this workspace can send workers to."""

from __future__ import annotations

import subprocess
from pathlib import Path

from brain.roster import roster


def _wire(ws: Path, rel: str) -> None:
    path = ws / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"hooks": "python3 hooks/write-trace.py"}', encoding="utf-8")


def _which(installed: set[str]):
    return lambda cli: f"/bin/{cli}" if cli in installed else None


def _run(codes: dict[str, int]):
    def run(argv, **_kw):
        return subprocess.CompletedProcess(argv, codes.get(Path(argv[0]).name, 0), "", "")
    return run


def _seat(seats, harness):
    return next(s for s in seats if s.harness == harness)


def test_unwired_harness_shown_as_not_wired(tmp_path: Path) -> None:
    _wire(tmp_path, ".claude/settings.json")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "hooks.json").write_text("{}", encoding="utf-8")

    seats = roster(tmp_path, which=_which({"claude", "codex"}), run=_run({}))

    assert _seat(seats, "claude").wired and _seat(seats, "claude").installed
    assert not _seat(seats, "codex").wired
    assert not _seat(seats, "cursor").installed
    assert [s.harness for s in seats] == ["claude", "codex", "cursor", "antigravity"]


def test_agy_status_exit_1_means_logged_out(tmp_path: Path) -> None:
    _wire(tmp_path, ".agents/hooks.json")
    seats = roster(tmp_path, which=_which({"agy", "cursor-agent"}), run=_run({"agy": 1}))
    agy = _seat(seats, "antigravity")
    assert agy.wired and agy.installed and agy.logged_in is False
    assert _seat(seats, "cursor").logged_in is True
    assert _seat(seats, "claude").logged_in is None


def test_logged_in_unknown_says_so(tmp_path: Path) -> None:
    seats = roster(tmp_path, which=_which({"codex"}), run=_run({}))
    assert _seat(seats, "codex").logged_in is None
    assert "first run" in _seat(seats, "codex").note


def test_cli_roster_prints_every_harness(tmp_path: Path, capsys) -> None:
    from brain.__main__ import main

    assert main(["roster"], workspace=tmp_path) == 0
    out = capsys.readouterr().out
    for name in ("claude", "codex", "cursor", "antigravity"):
        assert name in out
