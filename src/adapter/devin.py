"""Devin adapter: hooks in `.devin/config.json`; the System reaches Devin through `AGENTS.md`.

Devin reads a project `AGENTS.md` as always-on rules, so the one generated copy Codex,
Cursor, Claude Code and Antigravity read serves Devin too — no pointer file, as there is
for Claude Code.

Hooks live under the `"hooks"` key of `.devin/config.json` — the
`{"Event": [{"matcher", "hooks": [...]}]}` shape Devin adopted from Claude Code — so the
merge keeps every other key of the operator's config, as the Claude adapter does with
`settings.json`. Devin's event names and stdin fields are Claude's too (`hook_event_name`,
`session_id`, a per-turn `prompt_id`, `tool_name`, `tool_input`); what differs is the tool
names, which `traces.normalize` maps (`exec` for the shell, lowercase `read`/`edit`/`write`).
The hook process gets `DEVIN_PROJECT_DIR` as the project root, and a payload without `cwd`
falls back to it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adapter.codex import write_agents_md
from adapter.hookscript import install_hook_script
from adapter.operator_files import merge_hook_entries, read_config, write_config
from memory.host import interpreter

_HOOK_SCRIPT = ".devin/hooks/write-trace.py"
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

Same launcher as the Claude and Codex adapters: no `$`, backtick, backslash or double
quote, so sh, PowerShell and cmd all pass it through the double quotes unchanged, and it
still finds the script after the session's cwd moves into a subfolder.
"""

# (event, matcher) in Devin's regex-on-tool_name form; None means every occurrence,
# which is all UserPromptSubmit and Stop support. Matchers are anchored: an unanchored
# `write` would also catch `write_to_process`.
REGISTRATIONS: tuple[tuple[str, str | None], ...] = (
    ("UserPromptSubmit", None),
    ("PreToolUse", "^(read|notebook_read)$"),
    ("PostToolUse", "^(edit|write|apply_patch|notebook_edit)$"),
    ("PostToolUse", "^mcp__.*"),
    ("PostToolUse", "^exec$"),
    ("Stop", None),
)


def _hook_command() -> str:
    """Prefer python3 (macOS/Linux). Fall back to python (Windows)."""
    return f'{interpreter()} -c "{_FIND_AND_RUN}"'


def materialize_devin(workspace: Path) -> None:
    """Write `AGENTS.md`, merge hooks into `.devin/config.json`, copy hook assets."""
    write_agents_md(workspace)
    install_hook_script(workspace / ".devin" / "hooks")

    config_path = workspace / ".devin" / "config.json"
    write_config(config_path, merge_hooks(read_config(config_path)))


def merge_hooks(config: dict[str, Any]) -> dict[str, Any]:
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
    hooks = merge_hook_entries(config.get("hooks") or {}, ours, harness="devin")
    return {**config, "hooks": hooks}
