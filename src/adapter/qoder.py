"""Qoder adapter: Trace hooks via Qoder's plugin hook system; System reaches Qoder through AGENTS.md.

Qoder loads AGENTS.md as an always-applied rule when present in the workspace root.
Lifecycle hooks are defined in the plugin's hooks.json and run commands via ${QODER_PLUGIN_ROOT}.

This adapter:
1. Generates AGENTS.md (shared with other harnesses via codex.write_agents_md)
2. Creates a hook script that can be invoked by Qoder's hook system
3. Documents how to wire the hooks into a Qoder plugin or user settings
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adapter.codex import GENERATED, generated_spellings, write_agents_md
from adapter.hookscript import install_hook_script
from adapter.operator_files import MARKDOWN, merge_hook_entries, read_config, write_config, write_block
from memory.host import interpreter, render

# Qoder hook events that can be used to trace sessions
HOOK_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PostToolUse",
    "PreCompact",
    "Stop",
    "SessionEnd",
    "SubagentStart",
    "QueryEnd",
)

_HOOK_SCRIPT = ".qoder/hooks/write-trace.py"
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

Replaces `${QODER_PLUGIN_ROOT}`: Qoder's hook commands run with the plugin root as CWD,
but the workspace may be a subfolder. Walk-up finds the hook script after the user
opens the workspace folder. No `$`, backtick, backslash or double quote, so sh,
PowerShell and cmd all pass it through the double quotes unchanged.
"""

QODER_AGENTS_MD = """\
# memflayer System (generated)

Do not edit by hand. Refresh with `memflayer materialize --harness qoder`
(in a framework checkout: `PYTHONPATH=src python -m adapter materialize --harness qoder`).

The System body lives in `AGENTS.md`, generated from the portable `System.md`.
This file imports it so Qoder loads it whether or not an AGENTS.md exists.

@AGENTS.md
"""

# (event, matcher) in the order Qoder evaluates them; None means "every occurrence"
REGISTRATIONS: tuple[tuple[str, str | None], ...] = (
    ("SessionStart", None),
    ("UserPromptSubmit", None),
    ("PostToolUse", "Edit|Write"),
    ("PostToolUse", "mcp__.*"),
    ("PostToolUse", "Bash"),
    ("PreCompact", None),
    ("Stop", None),
    ("SessionEnd", None),
    ("SubagentStart", None),
    ("QueryEnd", None),
)


def _hook_command() -> str:
    """Prefer python3 (macOS/Linux). Fall back to python (Windows)."""
    return f'{interpreter()} -c "{_FIND_AND_RUN}"'


def materialize_qoder(workspace: Path) -> None:
    """Write AGENTS.md, copy hook assets to .qoder/hooks/, and document hook setup."""
    write_agents_md(workspace)

    # Write AGENTS.md import file for Qoder
    agents = workspace / "AGENTS.md"
    qoder_md = workspace / "QODER.md"
    if not (qoder_md.exists() and qoder_md.samefile(agents)):
        # Note: Qoder reads AGENTS.md directly, but we also write QODER.md
        # as a convenience if the user wants a Qoder-specific rules file
        write_block(
            qoder_md,
            render(QODER_AGENTS_MD),
            MARKDOWN,
            generated=GENERATED,
            known=generated_spellings(QODER_AGENTS_MD),
        )

    # Copy hook script to .qoder/hooks/ for local execution
    install_hook_script(workspace / ".qoder" / "hooks")

    # Merge hooks into a local hooks.json that documents the Qoder hook configuration
    # This is NOT automatically loaded by Qoder (hooks are plugin-based),
    # but serves as documentation and can be copied to the user's plugin config
    path = workspace / ".qoder" / "hooks.json"
    config = read_config(path)
    config.setdefault("version", 1)
    command = _hook_command()
    ours: list[tuple[str, dict[str, Any]]] = []
    for event, matcher in REGISTRATIONS:
        group: dict[str, Any] = {}
        if matcher is not None:
            group["matcher"] = matcher
        group["hooks"] = [{"type": "command", "command": command, "timeout": 15}]
        ours.append((event, group))
    config["hooks"] = merge_hook_entries(config.get("hooks") or {}, ours, harness="qoder")
    write_config(path, config)


def generate_plugin_hooks_json(workspace: Path) -> dict[str, Any]:
    """Generate a hooks.json suitable for a Qoder plugin manifest.

    This can be used as the hooks section of a plugin's hooks.json file.
    The command uses ${QODER_PLUGIN_ROOT} which Qoder expands to the plugin's root.
    """
    command = f"${{QODER_PLUGIN_ROOT}}/{_HOOK_SCRIPT}"
    ours: list[tuple[str, dict[str, Any]]] = []
    for event, matcher in REGISTRATIONS:
        handler: dict[str, Any] = {"type": "command", "command": command, "timeout": 15}
        entry: dict[str, Any] = (
            handler if matcher is None else {"matcher": matcher, "hooks": [handler]}
        )
        ours.append((event, entry))

    # Start with empty config
    config: dict[str, Any] = {}
    return merge_hook_entries(config, ours, harness="qoder")


def print_plugin_setup_instructions(workspace: Path) -> None:
    """Print instructions for setting up memflayer hooks in a Qoder plugin."""
    print("""
=== Qoder Plugin Hook Setup ===

To enable memflayer session recording in Qoder, add the following to your plugin's hooks.json:

1. Copy the hook script to your plugin:
   cp {workspace}/.qoder/hooks/write-trace.py {plugin_root}/hooks/

2. Add these hooks to your plugin's hooks.json (under the "hooks" key):

{hooks_json}

3. Make sure your plugin declares the hooks in its plugin.json:
   "hooks": "./hooks/hooks.json"

4. Install the plugin in Qoder and restart.

Alternatively, for user-level hooks (not via a plugin), add the hooks to:
   ~/.qoder/settings.json under a "hooks" key (if supported)
   Or create a user plugin with the hooks.

Note: Qoder's built-in plugins (qoder-context, qoder-memory) use the plugin hook system.
User-level hooks via settings.json may not be supported yet.
""".format(
        workspace=workspace,
        hooks_json=generate_plugin_hooks_json(workspace)
    ))
