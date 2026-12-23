"""Harness profiles: how each CLI runs a worker headless, and how its run ended.

Flags checked with `--help` on macOS, 2026-12-22 (claude, codex exec, cursor-agent, agy).
All four accept `--model <model>` when a sprint or run specifies a model. Each but Cursor also
takes an effort; Cursor has no option for it, only its model name: `<model>[effort=high]`.

Coder profiles may edit the worker folder and run commands; none may push:
- claude: `--permission-mode acceptEdits`, Bash allowed, `Bash(git push:*)` denied. The prompt
  goes right after `-p`: `--allowedTools` takes several values and would swallow it.
- codex: `-s workspace-write`. The sandbox blocks the network, so no push. `--add-dir` opens
  the main workspace's memory/ and work/ (the hooks and `./mem` write there) and the target's
  .git (a worktree commits into it).
- cursor: `--force` runs commands without asking; `.cursor/cli.json` in the worker folder
  denies `Shell(git push)` (written by folders.py). Nothing else stops a push.
- antigravity: `--dangerously-skip-permissions`. Nothing stops a push but the prompt's rule.

Cursor and Antigravity run with `stream-json`: their `json` result joins the remarks made while
working to the answer, so a verdict on its own line is lost.

Auditor profiles are read-only: claude `--permission-mode plan`, codex `-s read-only`, cursor
`--mode ask`, agy `--mode plan` with leave to read the coder's folder (`_agy_may_read`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

HARNESSES = ("claude", "codex", "cursor", "antigravity")
CLIS = {"claude": "claude", "codex": "codex", "cursor": "cursor-agent", "antigravity": "agy"}


def mark(prompt: str, *, topic: str, run_id: str) -> str:
    """Wrap a prompt in the brain marker: the Journal records it as automatic."""
    opening = f'<agent-message from="brain" sprint="{topic}" run="{run_id}">'
    return f"{opening}\n{prompt}\n</agent-message>"


def _effort_args(harness: str, effort: str) -> list[str]:
    """Codex has no flag for it: `-c` is the way its own help names (0.179)."""
    if harness == "cursor":
        raise ValueError("cursor-agent has no effort option; it belongs in the model name")
    if harness == "codex":
        return ["-c", f'model_reasoning_effort="{effort}"']
    return ["--effort", effort]


def _agy_may_read(folder: Path) -> list[str]:
    """Let one agy run read `folder`. `--settings` is for that session only, never saved.

    agy reads the project it runs in without asking, but the coder's folder lies beside it. With
    nobody there to ask, agy refuses, and one refusal ends the run with an empty reply.
    """
    return ["--settings", json.dumps({"permissions": {"allow": [f"read_file({folder})"]}})]


def command(
    harness: str,
    role: str,
    prompt: str,
    *,
    folder: Path,
    main: Path,
    target: Path,
    model: str | None = None,
    effort: str | None = None,
    reads: Path | None = None,
) -> list[str]:
    """The argv that runs one worker turn of `harness` in `role` (coder or auditor).

    `reads` is the coder folder an auditor needs to read. It lies outside the project.
    """
    if role not in ("coder", "auditor"):
        raise ValueError(f"role must be coder or auditor, not {role}")
    chosen = model.strip() if isinstance(model, str) else ""
    if chosen.startswith("-"):
        raise ValueError(f"invalid model {chosen!r}")
    model_args = ["--model", chosen] if chosen else []
    if effort:
        model_args += _effort_args(harness, effort)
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
                "cursor-agent", "-p", "--trust", "--force", "--output-format", "stream-json",
                *model_args, prompt,
            ]
        return [
            "cursor-agent", "-p", "--trust", "--mode", "ask", "--output-format", "stream-json",
            *model_args, prompt,
        ]
    if harness == "antigravity":
        if coder:
            return [
                "agy", "-p", prompt, "--dangerously-skip-permissions",
                "--output-format", "stream-json", *model_args,
            ]
        return [
            "agy", "-p", prompt, "--mode", "plan", "--output-format", "stream-json", *model_args,
            *(_agy_may_read(reads) if reads else []),
        ]
    raise ValueError(f"unknown harness {harness}")


def _events(stdout: str) -> list[dict[str, Any]]:
    """The JSON objects of a one-object-per-line stream; other lines are skipped."""
    found = []
    for line in stdout.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            found.append(data)
    return found


def _cursor_message(event: dict[str, Any]) -> str:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    parts = content if isinstance(content, list) else []
    return "".join(str(part.get("text") or "") for part in parts
                   if isinstance(part, dict) and part.get("type") == "text")


def _last_message(harness: str, events: list[dict[str, Any]]) -> str:
    """The last message of a stream. Its closing result joins every message, so it is not used.

    Cursor writes a message as one `assistant` event. Antigravity writes it in pieces, as
    `agent_response` steps that share a step index.
    """
    if harness == "cursor":
        said = [_cursor_message(e) for e in events if e.get("type") == "assistant"]
    else:
        steps: dict[Any, str] = {}
        for event in events:
            step = event.get("step_update")
            if isinstance(step, dict) and step.get("step_type") == "agent_response":
                index = step.get("step_index")
                steps[index] = steps.get(index, "") + str(step.get("text_delta") or "")
        said = list(steps.values())
    return next((text.strip() for text in reversed(said) if text.strip()), "")


def reply_text(harness: str, stdout: str) -> str:
    """The worker's final words, without the remarks it made while working."""
    if harness in ("cursor", "antigravity") and (events := _events(stdout)):
        return _last_message(harness, events)
    if harness == "claude":  # its JSON result is the last message alone
        for event in reversed(_events(stdout)):
            if isinstance(event.get("result"), str):
                return str(event["result"]).strip()
    return stdout.strip()


_VERDICT = re.compile(r"^[\s*#`_]*(PASS|FAIL)[\s*`_.:]*$")


def verdict(reply: str) -> str | None:
    """PASS or FAIL alone on the reply's first non-empty line; None when it is neither."""
    first = next((line for line in reply.splitlines() if line.strip()), "")
    found = _VERDICT.match(first)
    return found.group(1) if found else None


def no_answer(reply: str, stderr: str) -> str:
    """Why an auditor's run that ended well still gave no verdict, in one line."""
    why = "its reply has no PASS or FAIL line" if reply else "its reply is empty"
    last = next((line.strip() for line in reversed(stderr.splitlines()) if line.strip()), "")
    return f"{why}; last error line: {last[:300]}" if last else why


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
