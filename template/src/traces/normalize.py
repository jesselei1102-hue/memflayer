"""Normalize Codex, Claude Code, Antigravity and Devin hook payloads into the Cursor-shaped Trace path."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_PATCH_FILE = re.compile(
    r"\*\*\* (?:Update|Add|Delete) File:\s*(.+)",
    re.MULTILINE,
)
_READ_TOOLS = frozenset(
    {
        "Read",
        "read",
        "read_file",
        "ReadFile",
        "view_file",
        "View",
        "notebook_read",
    }
)
# Claude Code and Codex name their shell tool Bash (Codex's unified exec matches as Bash
# too); Antigravity names its shell tool run_command; Devin names its shell tool exec;
# Cursor sends afterShellExecution itself.
_SHELL_TOOLS = frozenset({"Bash", "exec", "exec_command", "run_command"})
_EDIT_TOOLS = frozenset(
    {
        "apply_patch",
        "Edit",
        "Write",
        "edit",
        "write",
        "edit_file",
        "write_file",
        "replace_file_content",
        "multi_replace_file_content",
        "write_to_file",
        "notebook_edit",
    }
)
_USER_REQUEST = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
_ANTIGRAVITY_STOP_STATUS = {
    "NO_TOOL_CALL": "completed",
    "ERROR": "error",
    "USER_CANCELED": "aborted",
}
# The Codex app wraps what the operator typed: its own UI state in a block it marks
# as not the request, then "## My request:" before the operator's words.
_AMBIENT_BLOCK = re.compile(
    r"<([\w-]+)[^>]*source=\"ambient-ui-state\"[^>]*>.*?</\1>", re.DOTALL
)
_REQUEST_LABEL = re.compile(r"\A\s*## My request:\s*")
# The Codex app also asks its model, through the same hooks, for a suggested next message,
# and says so at the top of the prompt. Seen 2026-10-28 (relay test).
_APP_GENERATED = "The user did not write this message."
# Claude Code fires the prompt hook for messages it delivers itself, and puts notices of its
# own in <system-reminder> before what the operator typed. Each form below was found in the
# operator's logs (2026-11-23), beside the transcript's own record of who sent it. Only the
# opening is looked at: the Journal cuts a long one, and a report can quote a closing tag.
_AUTOMATIC = re.compile(
    r'\A(?:Another Claude session sent a message:\s*)?<agent-message from="'
    r"|\A<task-notification>\s*<task-(?:id|type)>"
    r'|\A<cross-session-message from="'
    r"|\A<side-sessions-event\b"
    r"|\A<ci-monitor-event\b"
)
_NOTICE = ("<system-reminder>", "</system-reminder>")
_SHELL_INPUT = re.compile(r"\A<bash-input>(.*?)</bash-input>", re.DOTALL)


def to_cursor_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Map Codex, Claude Code and Antigravity fields onto the Cursor hook contract."""
    out = dict(payload)
    if "hookEventName" in out and "hook_event_name" not in out:
        _normalize_antigravity(out)
    if not out.get("generation_id"):
        _adopt_run_id(out)
    if not out.get("workspace_roots") and out.get("cwd"):
        out["workspace_roots"] = [str(out["cwd"])]

    event = str(out.get("hook_event_name") or "")
    if event in {"UserPromptSubmit", "PreInvocation"}:
        out["hook_event_name"] = "beforeSubmitPrompt"
        return out
    if event == "Stop":
        out["hook_event_name"] = "stop"
        return out
    if event == "SubagentStop":
        out["hook_event_name"] = "subagentStop"
        return out
    if event in {"PreToolUse", "PostToolUse"}:
        return _normalize_tool_event(out, event)
    return out


def _normalize_antigravity(out: dict[str, Any]) -> None:
    """Translate Antigravity's camelCase protojson hook fields onto the shared shape.

    `conversationId` becomes `session_id` (not `conversation_id`, which `journal.store`
    treats as Cursor). Per-turn run ids come from the latest `USER_INPUT` step in
    `transcriptPath` so turns in one conversation stay separate; without a transcript the
    conversation id stands in and is marked degraded.
    """
    event = str(out.get("hookEventName") or "")
    out["hook_event_name"] = event
    conv = out.get("conversationId")
    if conv and not out.get("session_id"):
        out["session_id"] = str(conv)
    paths = out.get("workspacePaths")
    if isinstance(paths, list) and paths and not out.get("workspace_roots"):
        out["workspace_roots"] = [str(item) for item in paths if item]
    if out.get("transcriptPath") and not out.get("transcript_path"):
        out["transcript_path"] = str(out["transcriptPath"])
    if out.get("modelName") and not out.get("model"):
        out["model"] = str(out["modelName"])
    if event == "PreInvocation" and not out.get("prompt"):
        out["prompt"] = str(out.get("lastUserInput") or "")

    transcript = Path(str(out["transcript_path"])) if out.get("transcript_path") else None
    turn_step = _antigravity_turn_step(transcript) if transcript else None
    if conv and not out.get("generation_id"):
        if turn_step is not None:
            out["generation_id"] = f"{conv}-t{turn_step}"
            out["run_id_source"] = "antigravity_turn"
            out["antigravity_turn_step"] = turn_step
        else:
            out["generation_id"] = str(conv)
            out["run_id_source"] = "conversationId"
            out["run_id_degraded"] = True

    tool_call = out.get("toolCall")
    if isinstance(tool_call, Mapping):
        if tool_call.get("name") and not out.get("tool_name"):
            out["tool_name"] = str(tool_call["name"])
        if "args" in tool_call and "tool_input" not in out:
            out["tool_input"] = tool_call["args"]

    if event == "Stop":
        reason = str(out.get("terminationReason") or "")
        if reason and not out.get("status"):
            out["status"] = _ANTIGRAVITY_STOP_STATUS.get(reason, reason.lower())
        if not out.get("last_assistant_message") and transcript:
            reply = _antigravity_last_reply(transcript, min_step=turn_step)
            if reply:
                out["last_assistant_message"] = reply


def _antigravity_turn_step(transcript: Path) -> int | None:
    """`step_index` of the latest USER_INPUT in an Antigravity JSONL transcript."""
    if not transcript.is_file():
        return None
    try:
        lines = transcript.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("type") == "USER_INPUT":
            step = entry.get("step_index")
            if isinstance(step, int):
                return step
    return None


def _antigravity_last_reply(transcript: Path, *, min_step: int | None) -> str | None:
    """Latest non-empty PLANNER_RESPONSE content in this turn of an Antigravity transcript."""
    if not transcript.is_file():
        return None
    try:
        lines = transcript.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        step = entry.get("step_index")
        if min_step is not None and isinstance(step, int) and step < min_step:
            break
        if entry.get("type") == "PLANNER_RESPONSE":
            content = entry.get("content")
            if isinstance(content, str) and content.strip():
                return content
    return None


# Harness field carrying the run id, best granularity first. We pin
# run_id to the harness's *generation* id: Claude's session_id spans a whole
# session, so preferring it would collapse many turns into one Trace and break
# the "two runs of the same task class" Review trigger.
_RUN_ID_FIELDS = ("turn_id", "prompt_id", "session_id")
_DEGRADED_RUN_ID_FIELDS = frozenset({"session_id"})


def task_as_asked(prompt: str) -> str:
    """What the operator typed, without the UI state an agent app wraps around it."""
    wrapped = _USER_REQUEST.search(prompt)
    if wrapped:
        return wrapped.group(1).strip()
    text = _REQUEST_LABEL.sub("", _AMBIENT_BLOCK.sub("", prompt)).strip()
    # An automatic message stays whole: it is what that turn was asked, by someone else.
    return _without_notices(text) or text


def _without_notices(text: str) -> str:
    """The text after the app's leading notices; "" when there is nothing but them.

    To the last closing tag: a notice quotes other sessions' reports, and what follows a tag
    quoted there must not become the operator's words.
    """
    opening, closing = _NOTICE
    if not text.startswith(opening):
        return text
    end = text.rfind(closing)
    return "" if end < 0 else text[end + len(closing) :].strip()


def is_automatic(prompt: str) -> bool:
    """A message the agent app delivered, not the operator.

    A subagent's report, a finished task, another session's message. It is a turn, since the
    agent works in it, and never the operator's words.
    """
    text = prompt.strip()
    if not text:
        return False
    rest = _without_notices(text)
    return not rest or _AUTOMATIC.match(rest) is not None


_REQUEST_MARK = re.compile(r"^## My request:[ \t]*\n?", re.MULTILINE)
_ANNOTATIONS = re.compile(r"<response-annotations>\s*(.*?)\s*</response-annotations>", re.DOTALL)


def words_typed(prompt: str) -> str:
    """Only what the operator typed: the app's attachment and selection blocks removed.

    Codex puts "# Files mentioned…", "# Selected text:" or "# Response annotations:" before a
    "## My request:" label. The Trace keeps those blocks (they are part of the task); a Fact
    quoting the operator must not. When the request is empty, the words are the comments they
    wrote on the annotations.
    """
    if is_automatic(prompt):
        return ""
    text = task_as_asked(prompt)
    ran = _SHELL_INPUT.match(text)
    if ran:
        return ran.group(1).strip()  # they typed the command, not what it printed
    marks = list(_REQUEST_MARK.finditer(text))
    if not marks:
        return text
    typed = text[marks[-1].end():].strip()
    if typed:
        return typed
    found = _ANNOTATIONS.search(text)
    if not found:
        return ""
    try:
        items = json.loads(found.group(1))
    except ValueError:
        return ""
    comments = [str(i.get("annotation") or "").strip() for i in items if isinstance(i, dict)]
    return "\n".join(c for c in comments if c)


def is_app_generated(prompt: str) -> bool:
    """A prompt the agent app wrote itself, not the operator: not a turn, never their words."""
    return _APP_GENERATED in prompt[:300]


def _adopt_run_id(payload: dict[str, Any]) -> None:
    """Fill generation_id from whichever id this harness supplies, and say which."""
    for field in _RUN_ID_FIELDS:
        value = payload.get(field)
        if not value:
            continue
        payload["generation_id"] = str(value)
        payload["run_id_source"] = field
        if field in _DEGRADED_RUN_ID_FIELDS:
            # A degraded capture is recorded, never silent.
            payload["run_id_degraded"] = True
        return


def _normalize_tool_event(payload: dict[str, Any], event: str) -> dict[str, Any]:
    tool = str(payload.get("tool_name") or "")
    if event == "PostToolUse" and (tool.startswith("mcp__") or _is_antigravity_mcp(tool)):
        server, name = _split_mcp_tool(tool)
        payload["hook_event_name"] = "afterMCPExecution"
        payload["mcp_server_name"] = server
        payload["tool_name"] = name
        if "result_json" not in payload:
            payload["result_json"] = payload.get("tool_response")
        return payload

    if event == "PostToolUse" and tool in _EDIT_TOOLS:
        # Codex sends an apply_patch command string; Claude Code and Antigravity send the path
        # directly, and without this an edit never becomes afterFileEdit, so
        # output_yaml_path stays empty and a scored run loses its output hash.
        paths = _paths_from_apply_patch(payload.get("tool_input"))
        direct = _file_path_from_input(payload.get("tool_input"))
        chosen = paths[-1] if paths else direct
        if chosen:
            payload["hook_event_name"] = "afterFileEdit"
            payload["file_path"] = chosen
            return payload

    if event == "PostToolUse" and tool in _SHELL_TOOLS:
        command = _command_from_input(payload.get("tool_input"))
        if command:
            payload["hook_event_name"] = "afterShellExecution"
            payload["command"] = command
            return payload

    if tool in _READ_TOOLS:
        path = _file_path_from_input(payload.get("tool_input"))
        if path:
            payload["hook_event_name"] = "beforeReadFile"
            payload["file_path"] = path
            return payload
    return payload


def _is_antigravity_mcp(tool: str) -> bool:
    parts = tool.split("_", 2)
    return tool.startswith("mcp_") and len(parts) == 3 and bool(parts[1]) and bool(parts[2])


def _split_mcp_tool(tool: str) -> tuple[str, str]:
    # mcp__server__tool_name (Claude/Codex) or mcp_server_tool_name (Antigravity)
    parts = tool.split("__")
    if len(parts) >= 3 and parts[0] == "mcp":
        return parts[1], "__".join(parts[2:])
    single = tool.split("_", 2)
    if len(single) == 3 and single[0] == "mcp" and single[1] and single[2]:
        return single[1], single[2]
    return "", tool


def _paths_from_apply_patch(tool_input: Any) -> list[str]:
    command = ""
    if isinstance(tool_input, Mapping):
        command = str(tool_input.get("command") or "")
    elif isinstance(tool_input, str):
        command = tool_input
    return [match.strip() for match in _PATCH_FILE.findall(command) if match.strip()]


def _file_path_from_input(tool_input: Any) -> str | None:
    if not isinstance(tool_input, Mapping):
        return None
    for key in (
        "file_path",
        "path",
        "target_file",
        "Path",
        "TargetFile",
        "AbsolutePath",
        "notebook_path",
    ):
        value = tool_input.get(key)
        if value:
            return str(value)
    return None


def _command_from_input(tool_input: Any) -> str | None:
    if not isinstance(tool_input, Mapping):
        return None
    command = tool_input.get("command") or tool_input.get("CommandLine")
    if isinstance(command, list):
        return " ".join(str(part) for part in command) or None
    return str(command) if command else None
