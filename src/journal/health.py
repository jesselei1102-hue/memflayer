"""Whether the calling session's hooks are recording.

A hook fails open, and one the harness does not run says nothing at all. In the operator's
app project that went unseen twice: hooks whose Python had no PyYAML, then 13 Codex turns
after the folder moved and Codex had not trusted the hooks at its new path. `hot-set` is
the one command that reaches the agent either way: it runs through the shell, not a hook.

So each hook event leaves the time under `memory/traces/.alive/<harness>`, and `hot-set`
compares it with the harness that is calling it.
"""

from __future__ import annotations

import shlex
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from journal.relay import CALLER_ENV
from journal.store import harness_of
from memory.host import command
from memory.text import slug

ALIVE = Path("memory") / "traces" / ".alive"
QUIET_SECONDS = 30 * 60
"""A prompt or tool event comes just before an agent runs a command. This long without one
from that harness is no slow tool call."""
_ERROR_SECONDS = 86400
_PROBE = "preflight-"
"""Preflight runs the hook itself, which says nothing of whether the harness does."""
_ERROR_LOG = Path("memory") / "traces" / ".hook-error.log"
_HARNESSES = {
    "claude": ("Claude Code", ".claude/settings.json"),
    "codex": ("Codex", ".codex/hooks.json"),
    "cursor": ("Cursor", ".cursor/hooks.json"),
    "antigravity": ("Antigravity", ".agents/hooks.json"),
    "devin": ("Devin", ".devin/config.json"),
}
_NOT_RUN = {
    "claude": (
        "Claude Code may not trust this folder, or has its hooks turned off. Fix: run `claude` "
        "in this folder, check them with /hooks, then start a new session."
    ),
    "codex": (
        "Codex most likely does not trust this folder's hooks (it asks again after the folder "
        "moves or the hooks change). Fix: run `codex` in this folder, type /hooks, review and "
        "trust them, then start a new session. If they are already trusted, "
        "`memflayer preflight` here says why the hook cannot run."
    ),
    "cursor": (
        "Fix: check Cursor's Hooks settings for this folder, then start a new session."
    ),
    "antigravity": (
        "Antigravity may have this folder's hooks disabled or not yet loaded. Fix: check "
        "`.agents/hooks.json` (ensure `enabled` is not false), run `memflayer preflight`, "
        "then start a new session."
    ),
    "devin": (
        "Devin may not have loaded this folder's hooks yet. Fix: run `/hooks` in Devin "
        "to check them, run `memflayer preflight` here, then start a new session."
    ),
}
_RELAY = "→ tell the operator, in their language, now and again in your final answer, fix included:"
"""A real Codex told only "this session is not recorded" and dropped the fix (2026-11-23), so
the warning carries the sentence to pass on, as a write's last line does (`memory.host.relay`)."""


def beat(payload: Mapping[str, Any], workspace: Path, installed: str | None) -> None:
    """Note that this harness's hook ran and recorded. `payload` is already normalized."""
    if str(payload.get("generation_id") or "").startswith(_PROBE):
        return
    if not (workspace / "memory").is_dir():
        return
    path = workspace / ALIVE / slug(harness_of(payload, installed))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def recording_warnings(
    workspace: Path, *, env: Mapping[str, str], now: float | None = None
) -> list[str]:
    """What the agent must tell the operator about a hook that is not recording, if anything.

    A session is known by the variable its harness sets. An agent started by another
    inherits that one's too, so either one recording is enough. With no variable nothing
    says an agent is calling, and only a failing hook is reported.
    """
    clock = now or time.time()
    last = _last_beats(workspace)
    error = _recent_error(workspace, clock, after=max(last.values(), default=0.0))
    callers = [
        harness
        for variable in CALLER_ENV
        if env.get(variable) and (harness := _harness_for(variable))
    ]
    # CALLER_ENV's order puts Claude Code first; the innermost agent is the likelier caller.
    silent = bool(callers) and all(
        clock - last.get(harness, 0.0) > QUIET_SECONDS for harness in callers
    )
    if not silent:
        if error is None:
            return []
        return [
            f'memflayer\'s hook failed here. {_RELAY} "memflayer may not be recording in this '
            f'folder. {error}"'
        ]
    harness = callers[-1]
    name, config = _HARNESSES[harness]
    why = error or _why_silent(workspace, harness, config)
    return [
        f"memflayer is not recording this {name} session: no {name} hook has run in this "
        f"folder in the last {QUIET_SECONDS // 60} minutes. "
        f'{_RELAY} "This {name} session is not being recorded: no Trace, Journal, relay or '
        f'token usage. {why}" Do not change hook trust or settings for them.'
    ]


def _harness_for(variable: str) -> str | None:
    word = variable.split("_", 1)[0].lower()
    return word if word in _HARNESSES else None


def _last_beats(workspace: Path) -> dict[str, float]:
    try:
        return {path.name: path.stat().st_mtime for path in (workspace / ALIVE).iterdir()}
    except OSError:
        return {}


def _why_silent(workspace: Path, harness: str, config: str) -> str:
    try:
        wired = "write-trace" in (workspace / config).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        wired = False
    if wired:
        return _NOT_RUN[harness]
    folder = shlex.quote(str(workspace.resolve()))
    fix = command(f"adapter materialize {folder} --harness {harness}")
    return f"This folder has no memflayer hook for it. Fix: run `{fix}`, then start a new session."


def _recent_error(workspace: Path, clock: float, *, after: float) -> str | None:
    """The hook's last error, when it is from the last day and no event followed it."""
    log = workspace / _ERROR_LOG
    try:
        written = log.stat().st_mtime
        if written < after or clock - written > _ERROR_SECONDS:
            return None
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    starts = [index for index, line in enumerate(lines) if line[:4].isdigit() and "\t" in line]
    if not starts:
        return None
    last = starts[-1]
    said = lines[last].split("\t", 1)[1]
    if not said.startswith("interpreter="):
        return f"{said}."
    interpreter = said.split("\t", 1)[0].removeprefix("interpreter=")
    reason = lines[last + 1].strip() if last + 1 < len(lines) else "unknown error"
    if "No module named 'yaml'" in reason:
        return (
            f"The hook's Python has no PyYAML ({reason}). Fix: run "
            f"`{shlex.quote(interpreter)} -m pip install pyyaml`."
        )
    return f"The hook failed: {reason}."
