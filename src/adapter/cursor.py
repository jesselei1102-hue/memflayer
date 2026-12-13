"""Cursor adapter: Trace hooks; the System reaches Cursor through `AGENTS.md`.

Cursor loads a root `AGENTS.md` as an always-applied rule (checked in 3.24.9), so the
`AGENTS.md` Codex and Claude Code read is Cursor's too. The adapter used to write the
System body into `.cursor/rules/system.mdc` as well, and a workspace with both handed
Cursor the System twice on every turn; `write_agents_md` now removes that rule.
"""

from __future__ import annotations

from pathlib import Path

from adapter.codex import write_agents_md
from adapter.hookscript import install_hook_script
from adapter.operator_files import merge_hook_entries, read_config, write_config
from memory.host import interpreter

HOOK_EVENTS = (
    "beforeSubmitPrompt",
    "beforeReadFile",
    "afterFileEdit",
    "afterMCPExecution",
    "afterShellExecution",
    # Cursor's stop carries no reply; this event's `text` is the Journal's (relay needs it).
    "afterAgentResponse",
    "stop",
)


def _hook_command() -> str:
    """Prefer python3 (macOS/Linux). Fall back to python (Windows)."""
    return f"{interpreter()} .cursor/hooks/write-trace.py"


def materialize_cursor(workspace: Path) -> None:
    """Write `AGENTS.md` and `.cursor/` Trace hooks from `System.md`. Fail if it is missing."""
    write_agents_md(workspace)
    ours = [(name, {"command": _hook_command(), "timeout": 15}) for name in HOOK_EVENTS]
    install_hook_script(workspace / ".cursor" / "hooks")
    path = workspace / ".cursor" / "hooks.json"
    config = read_config(path)
    config.setdefault("version", 1)
    config["hooks"] = merge_hook_entries(config.get("hooks") or {}, ours, harness="cursor")
    write_config(path, config)
