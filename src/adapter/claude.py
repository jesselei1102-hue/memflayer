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
_FIND_AND_RUN = (
    "import runpy,sys;from pathlib import Path;"
    "here=Path.cwd().resolve();"
    f"hook=next((p/'{_HOOK_SCRIPT}' for p in (here,*here.parents)"
    f" if (p/'{_HOOK_SCRIPT}').is_file()),None);"
    "runpy.run_path(str(hook),run_name='__main__') if hook else"
    f" (print('memflayer: no {_HOOK_SCRIPT} in '+str(here)+' or above it',file=sys.stderr),"
    "print('{}'))"
)
"""Walks up from the session cwd to the nearest workspace and runs its hook.

Replaces `$CLAUDE_PROJECT_DIR`: that var is empty under PowerShell/cmd (and some
Cursor hosts), so the command collapsed to `C:\\.claude\\hooks\\write-trace.py`
on Windows and the harness blocked the session. Walk-up still finds the script
after Bash `cd` into a subfolder. No `$`, backtick, backslash or double quote,
so sh, PowerShell and cmd all pass it through the double quotes unchanged.
"""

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
    ("PostToolUse", "^(Agent|Task)$"),
    ("SubagentStart", None),
    ("SubagentStop", None),
    ("Stop", None),
)


def _hook_command() -> str:
    """Prefer python3 (macOS/Linux). Fall back to python (Windows).

    A relative script path broke after Bash `cd` into a subfolder. Anchoring at
    `$CLAUDE_PROJECT_DIR` fixed that in Claude Code's bash, but PowerShell expands
    `$CLAUDE_PROJECT_DIR` to empty, so Windows hosts ran `C:\\.claude\\hooks\\…`.
    Same walk-up launcher as the Codex adapter.
    """
    return f'{interpreter()} -c "{_FIND_AND_RUN}"'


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
    write_brain_skill(workspace)


BRAIN_DESCRIPTION = (
    "Brain mode. Plan a sprint and send its tasks to background workers on other harnesses"
    " (coders and auditors), then follow, audit and merge."
    " Use when the operator asks for brain mode or /brain."
)

BRAIN_SKILL = f"""---
name: brain
description: {BRAIN_DESCRIPTION}
---

<!-- written by memflayer; it points to the workspace's own procedure -->
Read `skills/builtin/brain.md` in this workspace and follow it.
"""


def write_brain_skill(workspace: Path) -> None:
    """`.claude/skills/brain/SKILL.md`, so Claude Code offers /brain. An operator's own is kept."""
    path = workspace / ".claude" / "skills" / "brain" / "SKILL.md"
    if path.exists() and "written by memflayer" not in path.read_text(encoding="utf-8"):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(BRAIN_SKILL, encoding="utf-8")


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
