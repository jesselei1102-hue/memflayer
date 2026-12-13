"""Cursor adapter seam: System.md materializes into native Cursor files."""

from __future__ import annotations

import json
from pathlib import Path

from adapter.cursor import materialize_cursor


def test_materialize_cursor_gives_cursor_the_system_through_agents_md(tmp_path: Path) -> None:
    """Cursor loads a root AGENTS.md as an always-applied rule; a .mdc copy loaded it twice."""
    (tmp_path / "System.md").write_text("# System\n\nRole-agnostic strategy.\n", encoding="utf-8")
    materialize_cursor(tmp_path)
    agents = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "# System\n\nRole-agnostic strategy." in agents
    assert not (tmp_path / ".cursor" / "rules").exists()


def test_materialize_cursor_removes_the_rule_an_older_adapter_wrote(tmp_path: Path) -> None:
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    rules = tmp_path / ".cursor" / "rules"
    rules.mkdir(parents=True)
    generated = rules / "system.mdc"
    generated.write_text(
        "---\ndescription: AgentZero System — discover Role\nalwaysApply: true\n---\n\n# System\n",
        encoding="utf-8",
    )
    own = rules / "style.mdc"
    own.write_text("---\nalwaysApply: true\n---\nUse British spelling.\n", encoding="utf-8")

    materialize_cursor(tmp_path)

    assert not generated.exists()
    assert own.is_file()


def test_materialize_cursor_writes_trace_hooks(tmp_path: Path) -> None:
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    materialize_cursor(tmp_path)
    hooks = tmp_path / ".cursor" / "hooks.json"
    payload = hooks.read_text(encoding="utf-8")
    assert "afterMCPExecution" in payload
    assert "stop" in payload
    assert (tmp_path / ".cursor" / "hooks" / "write-trace.py").is_file()
    command = json.loads(payload)["hooks"]["stop"][0]["command"]
    exe, script = command.split(maxsplit=1)
    assert exe in {"python", "python3"}
    assert script == ".cursor/hooks/write-trace.py"


def test_materialize_cursor_drops_the_shell_wrappers_no_hook_calls(tmp_path: Path) -> None:
    (tmp_path / "System.md").write_text("# System\n", encoding="utf-8")
    hooks = tmp_path / ".cursor" / "hooks"
    hooks.mkdir(parents=True)
    for name in ("write-trace.sh", "write-trace.cmd"):
        (hooks / name).write_text("exec python3 -m traces.hook\n", encoding="utf-8")

    materialize_cursor(tmp_path)

    assert sorted(path.name for path in hooks.iterdir()) == ["write-trace.py"]
