"""Harness profiles: how each CLI runs a worker headless, and how its run ended.

Flags checked with `--help` on macOS, 2026-12-22 (claude, codex exec, cursor-agent, agy).
All four accept `--model <model>` when a sprint or run specifies a model.

Coder profiles may edit the worker folder and run commands; none may push:
- claude: `--permission-mode acceptEdits`, Bash allowed, `Bash(git push:*)` denied. The prompt
  goes right after `-p`: `--allowedTools` takes several values and would swallow it.
- codex: `-s workspace-write`. The sandbox blocks the network, so no push. `--add-dir` opens
  the main workspace's memory/ and work/ (the hooks and `./mem` write there) and the target's
  .git (a worktree commits into it).
- cursor: `--force` runs commands without asking; `.cursor/cli.json` in the worker folder
  denies `Shell(git push)` (written by folders.py). Nothing else stops a push.
- antigravity: `--dangerously-skip-permissions`. Nothing stops a push but the prompt's rule.

Auditor profiles are read-only: claude `--permission-mode plan`, codex `-s read-only`, cursor
`--mode ask`, agy `--mode plan`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

HARNESSES = ("claude", "codex", "cursor", "antigravity")
CLIS = {"claude": "claude", "codex": "codex", "cursor": "cursor-agent", "antigravity": "agy"}


def mark(prompt: str, *, topic: str, run_id: str) -> str:
    """Wrap a prompt in the brain marker: the Journal records it as automatic."""
    opening = f'<agent-message from="brain" sprint="{topic}" run="{run_id}">'
    return f"{opening}\n{prompt}\n</agent-message>"


def command(
    harness: str,
    role: str,
    prompt: str,
    *,
    folder: Path,
    main: Path,
    target: Path,
    model: str | None = None,
) -> list[str]:
    """The argv that runs one worker turn of `harness` in `role` (coder or auditor)."""
    if role not in ("coder", "auditor"):
        raise ValueError(f"role must be coder or auditor, not {role}")
    chosen = model.strip() if isinstance(model, str) else ""
    if chosen.startswith("-"):
        raise ValueError(f"invalid model {chosen!r}")
    model_args = ["--model", chosen] if chosen else []
    coder = role == "coder"
    if harness == "claude":
        if coder:
            return ["claude", "-p", prompt, "--permission-mode", "acceptEdits",
                    "--output-format", "json", *model_args, "--allowedTools", "Bash",
                    "--disallowedTools", "Bash(git push:*)"]
        return [
            "claude", "-p", prompt, "--permission-mode", "plan",
            "--output-format", "json", *model_args,
        ]
    if harness == "codex":
        if coder:
            return ["codex", "exec", *model_args, "-s", "workspace-write",
                    "--add-dir", str(main / "memory"), "--add-dir", str(main / "work"),
                    "--add-dir", str(target / ".git"), prompt]
        return ["codex", "exec", *model_args, "-s", "read-only", "--skip-git-repo-check", prompt]
    if harness == "cursor":
        if coder:
            return [
                "cursor-agent", "-p", "--trust", "--force", "--output-format", "json",
                *model_args, prompt,
            ]
        return [
            "cursor-agent", "-p", "--trust", "--mode", "ask", "--output-format", "json",
            *model_args, prompt,
        ]
    if harness == "antigravity":
        if coder:
            return [
                "agy", "-p", prompt, "--dangerously-skip-permissions",
                "--output-format", "json", *model_args,
            ]
        return ["agy", "-p", prompt, "--mode", "plan", "--output-format", "json", *model_args]
    raise ValueError(f"unknown harness {harness}")


def reply_text(harness: str, stdout: str) -> str:
    """The worker's final words: the JSON result where the format gives one, else stdout."""
    text = stdout.strip()
    if harness in ("claude", "cursor", "antigravity"):
        for line in reversed(text.splitlines()):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict):
                for key in ("result", "response", "text"):
                    if isinstance(data.get(key), str):
                        return str(data[key]).strip()
        try:
            data = json.loads(text)
            if isinstance(data, dict) and isinstance(data.get("result"), str):
                return str(data["result"]).strip()
        except ValueError:
            pass
    return text


@dataclass(frozen=True)
class Stop:
    kind: Literal["finished", "failed", "out-of-usage"]
    reset: str | None
    detail: str


_RESETS = re.compile(r"Resets in ([0-9hms]+)")
_LIMIT = re.compile(r"usage limit|rate limit|quota|\b429\b|RESOURCE_EXHAUSTED", re.IGNORECASE)


def classify(harness: str, exit_code: int, stderr: str) -> Stop:
    """How a run ended, from its exit code and stderr."""
    tail = stderr.strip()[-400:]
    if exit_code == 0:
        return Stop("finished", None, "")
    if _LIMIT.search(stderr):
        found = _RESETS.search(stderr)
        return Stop("out-of-usage", found.group(1) if found else None, tail)
    return Stop("failed", None, tail)
