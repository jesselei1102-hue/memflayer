"""Claude Code adapter: CLAUDE.md pointer plus Trace hooks merged into settings.

Two differences from the Cursor adapter shape this:

`.claude/settings.json` is the operator's own file — permissions, env, model —
so memflayer merges its hook entries in and leaves everything else untouched, as
the Cursor and Codex adapters do with their hook files.

Claude already reads `AGENTS.md` when no `CLAUDE.md` exists above the working
directory, so `System.md` reaches it by way of the `AGENTS.md` Codex also reads.
That stops silently the moment any `CLAUDE.md` appears, and does not happen at all
before v2.1.277 or on Bedrock — hence a `CLAUDE.md` that imports `AGENTS.md`
rather than relying on the default.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adapter.codex import GENERATED, generated_spellings, write_agents_md
from adapter.hookscript import install_hook_script
from adapter.operator_files import (
    MARKDOWN,
    merge_hook_entries,
    read_config,
    write_block,
    write_config,
)
from memory.host import interpreter, render

_HOOK_SCRIPT = ".claude/hooks/write-trace.py"

CLAUDE_MD = """\
# memflayer System (generated)

Do not edit by hand. Refresh with `memflayer materialize --harness claude`
(in a framework checkout: `PYTHONPATH=src python -m adapter materialize --harness claude`).

The System body lives in `AGENTS.md`, generated from the portable `System.md`.
This file imports it so Claude loads it whether or not a `CLAUDE.md` exists.

@AGENTS.md
"""

# (event, matcher) in the order Claude evaluates them; None means "every occurrence",
# which is all UserPromptSubmit and Stop support.
REGISTRATIONS: tuple[tuple[str, str | None], ...] = (
    ("UserPromptSubmit", None),
    ("PreToolUse", "Read"),
    ("PostToolUse", "Edit|Write"),
    ("PostToolUse", "mcp__.*"),
    ("PostToolUse", "Bash"),
    ("Stop", None),
)


def _hook_command() -> str:
    """Prefer python3 (macOS/Linux). Fall back to python (Windows).

    Anchored at `$CLAUDE_PROJECT_DIR`: a hook runs in the session's current
    directory, and once Bash has `cd`-ed into a subfolder a relative path names
    a script that is not there, so every later tool call loses its Trace event.
    """
    return f'{interpreter()} "{_PROJECT_DIR}/{_HOOK_SCRIPT}"'


_PROJECT_DIR = "$CLAUDE_PROJECT_DIR"


def materialize_claude(workspace: Path) -> None:
    """Write `CLAUDE.md`, merge hooks into `.claude/settings.json`, copy hook assets."""
    write_agents_md(workspace)  # AGENTS.md is the single generated System body
    agents, claude = workspace / "AGENTS.md", workspace / "CLAUDE.md"
    # A CLAUDE.md that is a link to AGENTS.md already holds the System; an import would loop.
    if not (claude.exists() and claude.samefile(agents)):
        write_block(
            claude,
            render(CLAUDE_MD),
            MARKDOWN,
            generated=GENERATED,
            known=generated_spellings(CLAUDE_MD),
        )

    install_hook_script(workspace / ".claude" / "hooks")

    settings_path = workspace / ".claude" / "settings.json"
    write_config(settings_path, merge_hooks(read_config(settings_path)))


def merge_hooks(settings: dict[str, Any]) -> dict[str, Any]:
    """Replace memflayer's hook entries, preserving every other key and entry.

    Identified by the command path, so re-materializing replaces rather than
    duplicating, and an operator's own hooks on the same events survive.
    """
    command = _hook_command()
    ours: list[tuple[str, dict[str, Any]]] = []
    for event, matcher in REGISTRATIONS:
        group: dict[str, Any] = {}
        if matcher is not None:
            group["matcher"] = matcher
        group["hooks"] = [{"type": "command", "command": command, "timeout": 15}]
        ours.append((event, group))
    hooks = merge_hook_entries(settings.get("hooks") or {}, ours, harness="claude")
    return {**settings, "hooks": hooks}
