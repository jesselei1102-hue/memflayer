"""Antigravity adapter: Trace hooks under `.agents/`; the System reaches it through `AGENTS.md`.

Antigravity discovers root `AGENTS.md` automatically, so the single generated copy Codex,
Cursor and Claude Code read serves Antigravity too.

Lifecycle hooks live in `.agents/hooks.json` as named top-level specs, and run with their
working directory set to `.agents/`, so the command names `hooks/write-trace.py` relative
to that folder. `PreToolUse` is deliberately omitted: Antigravity requires a permission
`decision` from every `PreToolUse` handler, whereas `PostToolUse` captures file reads,
edits, shell commands and MCP calls without touching permissions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adapter.codex import write_agents_md
from adapter.hookscript import install_hook_script
from adapter.operator_files import merge_hook_entries, read_config, write_config
from memory.host import interpreter

HOOK_NAME = "memflayer"
FORMER_HOOK_NAME = "agentroot"
"""The spec's name before the rename; folded into the current one, so hooks run once."""
HOOK_SCRIPT = "hooks/write-trace.py"

# (event, matcher): None uses Antigravity's flat handler list; a string uses the grouped
# {"matcher": ..., "hooks": [...]} structure required for tool events.
REGISTRATIONS: tuple[tuple[str, str | None], ...] = (
    ("PreInvocation", None),
    ("PostToolUse", "*"),
    ("Stop", None),
)


def _hook_command() -> str:
    """Prefer python3 (macOS/Linux). Fall back to python (Windows)."""
    return f"{interpreter()} {HOOK_SCRIPT}"


def materialize_antigravity(workspace: Path) -> None:
    """Write `AGENTS.md`, copy hook assets to `.agents/hooks/`, and merge `.agents/hooks.json`."""
    write_agents_md(workspace)
    install_hook_script(workspace / ".agents" / "hooks")
    path = workspace / ".agents" / "hooks.json"
    write_config(path, merge_hooks(read_config(path)))


def merge_hooks(config: dict[str, Any]) -> dict[str, Any]:
    """Replace memflayer's named hook spec while keeping every other named hook untouched."""
    command = _hook_command()
    ours: list[tuple[str, dict[str, Any]]] = []
    for event, matcher in REGISTRATIONS:
        handler: dict[str, Any] = {"type": "command", "command": command, "timeout": 15}
        entry: dict[str, Any] = (
            handler if matcher is None else {"matcher": matcher, "hooks": [handler]}
        )
        ours.append((event, entry))

    existing = config.get(HOOK_NAME, config.get(FORMER_HOOK_NAME))
    existing_spec = dict(existing) if isinstance(existing, dict) else {}
    config = {key: value for key, value in config.items() if key != FORMER_HOOK_NAME}
    non_events = {key: value for key, value in existing_spec.items() if key == "enabled"}
    events = {key: value for key, value in existing_spec.items() if key != "enabled"}
    merged = merge_hook_entries(events, ours, harness="antigravity")
    return {**config, HOOK_NAME: {**non_events, **merged}}
