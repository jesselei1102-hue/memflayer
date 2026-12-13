"""An existing workspace picks up the framework's current System."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from adapter.__main__ import main as adapter_main
from adapter.init import init_workspace
from adapter.preflight import run_preflight
from adapter.vendor import read_stamp, write_stamp

ROOT = Path(__file__).resolve().parents[2]
OLD_SYSTEM = "# System\n\nAn older operating strategy.\n"


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    return workspace


def _as_if_an_older_framework_wrote(workspace: Path, name: str, text: str) -> None:
    (workspace / name).write_text(text, encoding="utf-8")
    write_stamp(workspace, framework_root=ROOT)


def _check(workspace: Path) -> tuple[str, str]:
    report = run_preflight(workspace, framework_root=ROOT)
    check = next(check for check in report.checks if check.name == "framework files")
    return check.status, check.detail


def test_a_stale_system_is_replaced_and_the_harness_files_follow(tmp_path: Path) -> None:
    """Refreshing memflayer-Dummy re-emitted its old System into fresh harness files."""
    workspace = _workspace(tmp_path)
    _as_if_an_older_framework_wrote(workspace, "System.md", OLD_SYSTEM)
    assert _check(workspace) == ("warn", "older than the framework: System.md")

    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 0

    current = (ROOT / "template" / "System.md").read_text(encoding="utf-8")
    assert (workspace / "System.md").read_text(encoding="utf-8") == current
    assert "older operating strategy" not in (workspace / "AGENTS.md").read_text(encoding="utf-8")
    assert _check(workspace)[0] == "pass"


def test_an_edited_system_refuses_then_yields_to_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = _workspace(tmp_path)
    (workspace / "System.md").write_text(OLD_SYSTEM + "\nMy own rule.\n", encoding="utf-8")
    status, detail = _check(workspace)
    assert status == "warn" and "edited here" in detail and "System.md" in detail

    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 1
    assert "System.md" in capsys.readouterr().err
    assert "My own rule." in (workspace / "System.md").read_text(encoding="utf-8")

    assert adapter_main(["materialize", str(workspace), "--harness", "codex", "--force"]) == 0
    assert "My own rule." not in (workspace / "System.md").read_text(encoding="utf-8")


def test_operator_files_are_byte_identical_after_an_upgrade(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (workspace / "Goal.md").write_text("# Goal\n\nStudy coach.\n", encoding="utf-8")
    (workspace / "knowledge.yaml").write_text("sources: []\n", encoding="utf-8")
    (workspace / "memory" / "fact.yaml").write_text("id: f\n", encoding="utf-8")
    (workspace / "work" / "out.csv").write_text("a\n", encoding="utf-8")
    (workspace / "audit" / "run.yaml").write_text("run: 1\n", encoding="utf-8")
    (workspace / "skills" / "learned.md").write_text(
        "---\nid: learned\nstatus: draft\nsource_runs: [r1]\nmemory_ids: []\n"
        "description: When this comes back.\n---\n\n1. Do it.\n",
        encoding="utf-8",
    )
    (workspace / "memory" / "graph.yaml").write_text("entities: [x]\nedges: []\n", encoding="utf-8")
    owned = [
        "Goal.md", "knowledge.yaml", "memory/fact.yaml", "work/out.csv", "audit/run.yaml",
        "skills/learned.md", "memory/graph.yaml",
    ]
    before = {name: (workspace / name).read_bytes() for name in owned}
    _as_if_an_older_framework_wrote(workspace, "OPERATOR.md", "old guide\n")

    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 0

    assert {name: (workspace / name).read_bytes() for name in owned} == before


def test_a_workspace_that_predates_the_graph_gets_one(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (workspace / "memory" / "graph.yaml").unlink()
    assert "memory/graph.yaml" in _check(workspace)[1]

    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 0

    assert (workspace / "memory" / "graph.yaml").is_file()


def test_the_stamp_records_a_hash_per_framework_file(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    conventions = (read_stamp(workspace) or {})["conventions"]

    assert isinstance(conventions, dict)
    assert {"System.md", "OPERATOR.md", ".gitignore", "skills/builtin/analyze.md"} <= set(
        conventions
    )
    assert all(str(value).startswith("sha256:") for value in conventions.values())


def test_a_stamp_from_before_hashes_is_filled_in_when_nothing_differs(tmp_path: Path) -> None:
    """The operator's own workspace was stamped by 0.4.0, before this existed."""
    workspace = _workspace(tmp_path)
    stamp_path = workspace / "src" / "VERSION.yaml"
    stamp = yaml.safe_load(stamp_path.read_text(encoding="utf-8"))
    del stamp["conventions"]
    stamp_path.write_text(yaml.safe_dump(stamp), encoding="utf-8")

    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 0

    assert "System.md" in (read_stamp(workspace) or {})["conventions"]
