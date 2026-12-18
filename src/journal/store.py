"""The Journal store: one append-only JSONL file per session under `memory/journal/`.

The Trace is the record of a scored run, selective by design. The Journal
records every turn of every agent, run or not, so a session cut off by an exhausted quota
can be handed to another agent. It holds conversation text, so it stays local, like
`memory/traces/`.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from memory.text import slug
from traces.normalize import is_app_generated, is_automatic, task_as_asked

JOURNAL = Path("memory") / "journal"
BRAIN_MARK = '<agent-message from="brain"'
"""How every instruction a brain-mode brain sends a worker begins."""

MAX_TEXT = 8000
"""Characters kept of the operator's words and of a reply."""
MAX_COMMAND = 500
"""Characters kept of a command, as the Trace keeps."""
RETAIN_SECONDS = 30 * 86400
"""A session file untouched this long is deleted; the harness keeps its own transcript."""

_PROMPT = "beforeSubmitPrompt"
_SHELL = "afterShellExecution"
_EDIT = "afterFileEdit"
_MCP = "afterMCPExecution"
_RESPONSE = "afterAgentResponse"
_STOP = "stop"
_SUBAGENT_STOP = "subagentStop"


def capture(payload: Mapping[str, Any], workspace: Path, *, harness: str | None) -> None:
    """Append the line this event writes, if any. `payload` is already normalized.

    `harness` is where the hook script was installed (`.claude/`, `.codex/`, `.cursor/`).
    Raises on a Journal that cannot be written; the hook catches it.
    """
    session = payload.get("session_id") or payload.get("conversation_id")
    turn = payload.get("generation_id")
    if not session or not turn:
        return
    record = _line(payload, workspace, harness_of(payload, harness))
    if record is None:
        return
    folder = workspace / JOURNAL
    folder.mkdir(parents=True, exist_ok=True)
    _append(folder / f"{slug(str(session))}.jsonl", record)
    if record["type"] == "end":
        sweep(workspace)


def harness_of(payload: Mapping[str, Any], installed: str | None) -> str:
    """Where the hook was installed, except for Cursor running the Claude Code hooks.

    Cursor runs a project's `.claude/` hooks beside its own, and only Cursor sends a
    `conversation_id`; without this a Cursor turn would be written as Claude Code's.
    """
    if payload.get("conversation_id") or payload.get("cursor_version"):
        return "cursor"
    return installed or "unknown"


def _line(payload: Mapping[str, Any], workspace: Path, harness: str) -> dict[str, Any] | None:
    event = payload.get("hook_event_name")
    base: dict[str, Any] = {"at": time.time(), "turn": str(payload["generation_id"])}
    if event == _PROMPT:
        prompt = str(payload.get("prompt") or "")
        if is_app_generated(prompt):
            return None  # its tool and stop lines then belong to no turn and are not shown
        said, cut = _cut(task_as_asked(prompt))
        record = {
            "type": "turn",
            **base,
            "session": str(payload.get("session_id") or payload.get("conversation_id")),
            "harness": harness,
            "said": said,
        }
        if cut:
            record["truncated"] = True
        if payload.get("model"):
            record["model"] = str(payload["model"])
        if payload.get("transcript_path"):
            record["transcript"] = str(payload["transcript_path"])
        return record
    if event == _SHELL:
        target = str(payload.get("command") or "")[:MAX_COMMAND]
        return {"type": "tool", **base, "kind": "shell", "target": target}
    if event == _EDIT:
        return {
            "type": "tool",
            **base,
            "kind": "edit",
            "target": _relative(str(payload.get("file_path") or ""), workspace),
        }
    if event == _MCP:
        server = str(payload.get("mcp_server_name") or "")
        name = str(payload.get("tool_name") or "")
        record = {"type": "tool", **base, "kind": "mcp", "target": f"{server}.{name}"}
        if payload.get("error"):
            record["error"] = str(payload["error"])[:MAX_COMMAND]
        return record
    if event == _RESPONSE:
        return _with_reply({"type": "reply", **base}, payload.get("text"))
    if event in (_STOP, _SUBAGENT_STOP):
        record = _with_reply({"type": "end", **base}, payload.get("last_assistant_message"))
        if payload.get("status"):
            record["status"] = str(payload["status"])
        if event == _SUBAGENT_STOP:
            # Codex may send it with the parent's turn id: it ends nothing.
            record["subagent"] = str(payload.get("agent_type") or "subagent")
        return record
    return None


def _with_reply(record: dict[str, Any], raw: Any) -> dict[str, Any]:
    if isinstance(raw, str) and raw:
        record["reply"], cut = _cut(raw)
        if cut:
            record["truncated"] = True
    return record


def _cut(text: str) -> tuple[str, bool]:
    return (text[:MAX_TEXT], True) if len(text) > MAX_TEXT else (text, False)


def _relative(file_path: str, workspace: Path) -> str:
    path = Path(file_path)
    try:
        return path.resolve().relative_to(workspace.resolve()).as_posix()
    except (OSError, ValueError):
        return file_path


def _append(path: Path, record: Mapping[str, Any]) -> None:
    """One line in one write on an append-mode descriptor, so parallel hooks never interleave."""
    line = (json.dumps(dict(record), ensure_ascii=False) + "\n").encode("utf-8")
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(descriptor, line)
    finally:
        os.close(descriptor)


def sweep(workspace: Path, *, now: float | None = None) -> None:
    """Delete session files untouched for 30 days. Never raises."""
    folder = workspace / JOURNAL
    cutoff = (now or time.time()) - RETAIN_SECONDS
    try:
        paths = list(folder.glob("*.jsonl"))
    except OSError:
        return
    for path in paths:
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            continue


@dataclass
class Tool:
    kind: str
    target: str
    error: str | None = None


@dataclass
class Turn:
    id: str
    at: float
    said: str
    harness: str
    model: str | None = None
    transcript: str | None = None
    tools: list[Tool] = field(default_factory=list)
    reply: str | None = None
    finished: bool = False
    last_at: float = 0.0
    by_operator: bool = True
    """False for a turn of automatic messages alone; `said` is then the first of them."""
    from_brain: bool = False
    """Its instruction came from a brain-mode brain (`<agent-message from="brain"`)."""
    status: str | None = None
    """The `end` line's status, when the harness gave one (`error`, `completed`, …)."""


@dataclass
class Session:
    id: str
    path: Path
    turns: list[Turn]
    last_at: float

    @property
    def harness(self) -> str:
        return self.turns[-1].harness if self.turns else "unknown"

    @property
    def finished(self) -> bool:
        return bool(self.turns) and self.turns[-1].finished

    @property
    def errored(self) -> bool:
        """Its last turn ended with an error, such as a harness out of usage."""
        return bool(self.turns) and self.turns[-1].status == "error"

    @property
    def is_worker(self) -> bool:
        """A brain-mode worker's session: every turn an instruction from the brain."""
        return bool(self.turns) and all(t.from_brain and not t.by_operator for t in self.turns)

    @property
    def files_left(self) -> list[str]:
        seen: list[str] = []
        for turn in self.turns:
            for tool in turn.tools:
                if tool.kind == "edit" and tool.target and tool.target not in seen:
                    seen.append(tool.target)
        return seen

    @property
    def mcp_servers(self) -> list[str]:
        seen: list[str] = []
        for turn in self.turns:
            for tool in turn.tools:
                server = tool.target.split(".", 1)[0]
                if tool.kind == "mcp" and server and server not in seen:
                    seen.append(server)
        return seen


def read_session(path: Path) -> Session:
    """The turns of one session file, in order. Lines it does not know are skipped.

    Two hook processes can write the same event (Cursor runs the Claude Code hooks beside
    its own), so a turn is kept once, and a tool line equal to one already read is skipped.
    A `tool` or `end` line for a turn with no `turn` line is a subagent's and not shown.
    What is sent while the agent works shares the turn's id: the operator's messages are
    joined, and an automatic one never stands in for theirs.
    """
    turns: dict[str, Turn] = {}
    typed: dict[str, list[str]] = {}
    seen_tools: set[tuple[str, str, str]] = set()
    last_at = 0.0
    session_id = path.stem
    for record in _records(path):
        at = float(record.get("at") or 0.0)
        last_at = max(last_at, at)
        kind = record.get("type")
        turn_id = str(record.get("turn") or "")
        if kind == "turn":
            raw = str(record.get("said") or "")
            if is_app_generated(raw):
                continue  # lines written before capture skipped them
            said, own = task_as_asked(raw), not is_automatic(raw)
            messages = typed.setdefault(turn_id, [])
            if own and said not in messages:
                messages.append(said)
            if turn_id in turns:
                if messages:
                    turns[turn_id].said = "\n\n".join(filter(None, messages))
                    turns[turn_id].by_operator = True
                continue
            session_id = str(record.get("session") or session_id)
            turns[turn_id] = Turn(
                id=turn_id,
                at=at,
                said=said,
                by_operator=own,
                from_brain=raw.lstrip().startswith(BRAIN_MARK),
                harness=str(record.get("harness") or "unknown"),
                model=record.get("model"),
                transcript=record.get("transcript"),
                last_at=at,
            )
            continue
        turn = turns.get(turn_id)
        if turn is None:
            continue
        turn.last_at = max(turn.last_at, at)
        if kind == "tool":
            key = (turn_id, str(record.get("kind")), str(record.get("target")))
            if key in seen_tools:
                continue
            seen_tools.add(key)
            turn.tools.append(
                Tool(
                    str(record.get("kind") or ""),
                    str(record.get("target") or ""),
                    record.get("error"),
                )
            )
        elif kind == "reply" and record.get("reply"):
            turn.reply = str(record["reply"])
        elif kind == "end" and not record.get("subagent"):
            turn.finished = True
            if record.get("status"):
                turn.status = str(record["status"])
            if record.get("reply"):
                turn.reply = str(record["reply"])
    return Session(session_id, path, list(turns.values()), last_at)


def prompts(workspace: Path) -> list[tuple[float, str]]:
    """Every prompt line in the Journal, as (when, text), automatic ones included."""
    found: list[tuple[float, str]] = []
    for path in (workspace / JOURNAL).glob("*.jsonl"):
        try:
            for record in _records(path):
                if record.get("type") == "turn":
                    found.append((float(record.get("at") or 0.0), str(record.get("said") or "")))
        except OSError:
            continue
    return found


def sessions(workspace: Path) -> list[Session]:
    """Every session with at least one turn, the most recently active first."""
    folder = workspace / JOURNAL
    try:
        paths = list(folder.glob("*.jsonl"))
    except OSError:
        return []
    found = [read_session(path) for path in paths]
    return sorted((s for s in found if s.turns), key=lambda s: s.last_at, reverse=True)


def _records(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    records: list[dict[str, Any]] = []
    for line in text.splitlines():
        try:
            loaded = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(loaded, dict):
            records.append(loaded)
    return records
