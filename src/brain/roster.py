"""The roster: which harnesses this workspace can send workers to.

Wired: the workspace's hook config for that harness runs memflayer's hook. Installed: its CLI
is on PATH (or in ~/.local/bin). Logged in: asked where the CLI has a cheap status command;
otherwise unknown until the first run.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brain.harnesses import CLIS

HOOK_FILES = {
    "claude": ".claude/settings.json",
    "codex": ".codex/hooks.json",
    "cursor": ".cursor/hooks.json",
    "antigravity": ".agents/hooks.json",
}
_STATUS = {"antigravity": ["login", "--status"], "cursor": ["status"]}


@dataclass(frozen=True)
class Seat:
    harness: str
    wired: bool
    installed: bool
    logged_in: bool | None
    note: str


def cli_path(harness: str, which: Callable[[str], str | None] = shutil.which) -> str | None:
    """The harness CLI's path: PATH first, then ~/.local/bin."""
    name = CLIS[harness]
    found = which(name)
    if found:
        return found
    local = Path.home() / ".local" / "bin" / name
    return str(local) if which is shutil.which and local.is_file() else None


def wired(workspace: Path, harness: str) -> bool:
    path = workspace / HOOK_FILES[harness]
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
        if harness == "antigravity" and isinstance(config, dict):
            config = {k: v for k, v in config.items()
                      if not isinstance(v, dict) or v.get("enabled") is not False}
        return "write-trace.py" in json.dumps(config)
    except (OSError, ValueError):
        return False


def roster(
    workspace: Path,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., Any] = subprocess.run,
) -> list[Seat]:
    seats = []
    for harness in HOOK_FILES:
        path = cli_path(harness, which)
        logged_in: bool | None = None
        note = ""
        if path is None:
            note = f"{CLIS[harness]} not found"
        elif harness in _STATUS:
            try:
                done = run(
                    [path, *_STATUS[harness]],
                    capture_output=True, text=True, timeout=20, check=False,
                )
                logged_in = done.returncode == 0
                note = "" if logged_in else "not logged in"
            except (OSError, subprocess.SubprocessError):
                note = "login status unknown"
        else:
            note = "login checked on first run"
        if not wired(workspace, harness):
            note = "; ".join(x for x in ("not wired: run memflayer setup for it", note) if x)
        seats.append(Seat(harness, wired(workspace, harness), path is not None, logged_in, note))
    return seats


def format_roster(seats: list[Seat]) -> str:
    lines = []
    for seat in seats:
        login = {True: "logged in", False: "logged out", None: "login ?"}[seat.logged_in]
        lines.append(
            f"{seat.harness:<12} {'wired' if seat.wired else 'not wired':<10} "
            f"{'installed' if seat.installed else 'missing':<10} {login:<11} {seat.note}".rstrip()
        )
    return "\n".join(lines) + "\n"
