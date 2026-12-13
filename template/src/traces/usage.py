"""A run's token usage, read from the harness's own log. Read-only; never raises out.

Cost is tokens plus the share of the subscription quota used, never dollars.
A run whose usage cannot be read says why.
"""

from __future__ import annotations

import importlib
import io
import json
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, BinaryIO

CODEX_SESSIONS = Path.home() / ".codex" / "sessions"

_CODEX_SOURCE = "codex-rollout"
_CLAUDE_SOURCE = "claude-transcript"
_CURSOR_SOURCE = "cursor-hook"
_ANTIGRAVITY_SOURCE = "antigravity-transcript"
CURSOR_COUNTS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
"""The counts cursor-agent sends on `afterAgentResponse`."""
COMPRESSED = ".zst"
"""Codex compresses rollouts once they are old: `rollout-….jsonl.zst` (seen 2026-11-22)."""
CANNOT_DECOMPRESS = "log is compressed: needs Python 3.14 or the zstd command"
DAMAGED = "log is compressed and cannot be read"
_RECENT_SECONDS = 3600
_RECENT_ROLLOUTS = 5


def unavailable(reason: str) -> dict[str, Any]:
    return {"status": "unavailable", "reason": reason}


def usage_for(
    payload: Mapping[str, Any], *, codex_sessions: Path | None = None
) -> dict[str, Any]:
    """The usage block for a normalized Stop payload; never raises.

    The harness is told by where the run id came from: Codex sends
    `turn_id`, Claude Code `prompt_id` (or only `session_id`, which spans many runs),
    Cursor its own `generation_id` and no token data.
    """
    try:
        source = payload.get("run_id_source")
        run_id = str(payload.get("generation_id") or "")
        transcript = str(payload.get("transcript_path") or "")
        if source == "turn_id":
            sessions = codex_sessions or CODEX_SESSIONS
            rollout = Path(transcript) if transcript and Path(transcript).is_file() else None
            rollout = rollout or find_codex_rollout(str(payload.get("session_id") or ""), sessions)
            first = codex_usage(rollout, run_id) if rollout else unavailable("log not found")
            if first["status"] == "ok":
                return first
            # A subagent's Stop names its parent's session, but Codex writes the subagent's
            # turn to the subagent's own rollout, which has just been written.
            for recent in _recent_rollouts(sessions, skip=rollout):
                found = codex_usage(recent, run_id)
                if found["status"] == "ok":
                    return found
            return first
        if source == "prompt_id":
            return claude_usage(Path(transcript), run_id)
        if source == "antigravity_turn":
            step = payload.get("antigravity_turn_step")
            return antigravity_usage(Path(transcript), step if isinstance(step, int) else None)
        if source == "conversationId":
            if transcript:
                return antigravity_usage(Path(transcript))
            return unavailable("log not found")
        if source == "session_id":
            return unavailable("no prompt id")
        return unavailable("harness gives no token data")
    except Exception as exc:
        return unavailable(f"error: {type(exc).__name__}: {exc}")


def cursor_usage(responses: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Sum the token counts Cursor sent with each response of the run; never raises.

    cursor-agent 2026.10.14 sends them on `afterAgentResponse`; the Cursor IDE was not
    checked, and a response with no counts leaves the run as before. Cache writes are
    added to input; cache reads are cached input, which Cursor's `input_tokens` already
    holds, as Codex's does (`view._CACHE_APART`). The IDE sends one response per turn.
    """
    try:
        counted = [
            r for r in responses if any(isinstance(r.get(k), int) for k in CURSOR_COUNTS)
        ]
        if not counted:
            return unavailable("harness gives no token data")
        model = next((str(r["model"]) for r in counted if r.get("model")), "")
        return {
            "status": "ok",
            "source": _CURSOR_SOURCE,
            "model": model,
            "input_tokens": sum(
                _count(r, "input_tokens") + _count(r, "cache_write_tokens") for r in counted
            ),
            "cached_input_tokens": sum(_count(r, "cache_read_tokens") for r in counted),
            "output_tokens": sum(_count(r, "output_tokens") for r in counted),
            "quota_used_percent": None,
            "reason": "",
            # As sent, so the open question above can be settled from a Trace.
            "responses": [{k: r[k] for k in CURSOR_COUNTS if k in r} for r in counted],
        }
    except Exception as exc:
        return unavailable(f"error: {type(exc).__name__}: {exc}")



def antigravity_usage(transcript: Path, turn_step: int | None = None) -> dict[str, Any]:
    """Sum token counts over one turn of an Antigravity JSONL transcript.

    Each model call writes a `PLANNER_RESPONSE` line carrying `model`, `input_tokens`,
    `cache_read_tokens` and `output_tokens`, where `cache_read_tokens` is counted apart
    from `input_tokens` (like Claude Code's transcript). A turn spans from its
    `USER_INPUT` `step_index` until the next `USER_INPUT` or end of file.
    """
    if not transcript.is_file():
        return unavailable("log not found")
    input_tokens = 0
    cached = 0
    output = 0
    counted = 0
    model = ""
    with transcript.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            step = entry.get("step_index")
            if turn_step is not None and isinstance(step, int):
                if step < turn_step:
                    continue
                if step > turn_step and entry.get("type") == "USER_INPUT":
                    break
            if entry.get("type") != "PLANNER_RESPONSE":
                continue
            if not any(
                isinstance(entry.get(k), int)
                for k in ("input_tokens", "cache_read_tokens", "output_tokens")
            ):
                continue
            counted += 1
            input_tokens += _count(entry, "input_tokens")
            cached += _count(entry, "cache_read_tokens")
            output += _count(entry, "output_tokens")
            model = model or str(entry.get("model") or "")
    if not counted:
        return unavailable("no token events in turn")
    return {
        "status": "ok",
        "source": _ANTIGRAVITY_SOURCE,
        "model": model,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "output_tokens": output,
        "quota_used_percent": None,
        "reason": "",
    }


def claude_usage(transcript: Path, prompt_id: str) -> dict[str, Any]:
    """Sum one prompt's assistant usage in a Claude Code transcript and its subagents'.

    Assistant lines carry no `promptId`; each belongs to the latest user line's, tool
    results included. Subagents of the prompt write `<transcript>/subagents/*.jsonl`,
    whose user lines carry the parent's prompt id. One message is written as several
    lines with the same id; its usage is counted once, from the line with the most
    output, since a subagent's output count grows from the first line to the last.
    """
    if not transcript.is_file():
        return unavailable("log not found")
    subagents = transcript.with_suffix("") / "subagents"
    files = [transcript, *sorted(subagents.glob("*.jsonl"))] if subagents.is_dir() else [transcript]
    messages: dict[str, dict[str, Any]] = {}
    model = ""
    for path in files:
        for message in _prompt_messages(path, prompt_id):
            message_id = str(message.get("id") or f"{path}:{len(messages)}")
            usage = message["usage"]
            kept = messages.get(message_id)
            if kept is None or _output(usage) > _output(kept):
                messages[message_id] = usage
            model = model or str(message.get("model") or "")
    if not messages:
        return unavailable("no token events in turn")
    input_tokens = sum(
        _count(usage, "input_tokens") + _count(usage, "cache_creation_input_tokens")
        for usage in messages.values()
    )
    cached = sum(_count(usage, "cache_read_input_tokens") for usage in messages.values())
    output = sum(_output(usage) for usage in messages.values())
    return {
        "status": "ok",
        "source": _CLAUDE_SOURCE,
        "model": model,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "output_tokens": output,
        "quota_used_percent": None,
        "reason": "",
    }


def codex_usage(rollout: Path, turn_id: str, *, chunk_size: int = 1 << 16) -> dict[str, Any]:
    """Sum `last_token_usage` over one turn of a Codex rollout.

    The turn runs from its `task_started` to the next `task_started` or the end of the
    file: Stop can fire before Codex writes `task_complete`, and a turn may end in
    `turn_aborted`. Rollouts reach tens of megabytes, so the file is read from the end.

    Codex sometimes writes one `token_count` twice, and may open a turn by echoing the
    last one: an event whose running total did not move since the one before it, in this
    turn or the previous, adds nothing (checked against Codex's own totals: 773 of 777 real turns).
    """
    if not rollout.is_file():
        return unavailable("log not found")
    try:
        log = open_rollout(rollout)
    except ValueError:
        return unavailable(DAMAGED)
    if log is None:
        return unavailable(CANNOT_DECOMPRESS)
    with log:
        span, previous_total = _codex_span(log, turn_id, chunk_size)
    totals = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "reasoning": 0}
    counted = 0
    model = ""
    quota: float | None = None
    quota_start: float | None = None
    for event in span:
        payload = event.get("payload") or {}
        if event.get("type") == "turn_context":
            model = model or str(payload.get("model") or "")
            continue
        if payload.get("type") != "token_count":
            continue
        info = payload.get("info") or {}
        last = info.get("last_token_usage")
        if not isinstance(last, dict):
            continue
        total = info.get("total_token_usage")
        if total and total == previous_total:
            continue
        previous_total = total
        counted += 1
        totals["input_tokens"] += int(last.get("input_tokens") or 0)
        totals["cached_input_tokens"] += int(last.get("cached_input_tokens") or 0)
        totals["output_tokens"] += int(last.get("output_tokens") or 0)
        totals["reasoning"] += int(last.get("reasoning_output_tokens") or 0)
        primary = (payload.get("rate_limits") or {}).get("primary") or {}
        if primary.get("used_percent") is not None:
            quota = float(primary["used_percent"])
            # After the turn's first model call, so that call's share is left out. The level
            # last seen before the turn may be days old, with other sessions' use since.
            quota_start = quota if quota_start is None else quota_start
    if not counted:
        return unavailable("no token events in turn")
    return {
        "status": "ok",
        "source": _CODEX_SOURCE,
        "model": model,
        "input_tokens": totals["input_tokens"],
        "cached_input_tokens": totals["cached_input_tokens"],
        "output_tokens": totals["output_tokens"],
        "reasoning_tokens": totals["reasoning"],
        "quota_used_percent": quota,
        "quota_start_percent": quota_start,
        "reason": "",
    }


def _prompt_messages(path: Path, prompt_id: str) -> Iterator[dict[str, Any]]:
    """The assistant messages with usage that answer this prompt id, in one transcript."""
    current = ""
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            if entry.get("type") == "user" and entry.get("promptId"):
                current = str(entry["promptId"])
                continue
            message = entry.get("message")
            if entry.get("type") != "assistant" or current != prompt_id:
                continue
            if isinstance(message, dict) and isinstance(message.get("usage"), dict):
                yield message


def _count(usage: Mapping[str, Any], key: str) -> int:
    return int(usage.get(key) or 0)


def _output(usage: Mapping[str, Any]) -> int:
    return _count(usage, "output_tokens")


def find_codex_rollout(session_id: str, sessions_root: Path) -> Path | None:
    """The rollout whose file name carries this session id, anywhere in the name.

    Names are not always `rollout-<time>-<session_id>.jsonl`: some carry a second id
    after an underscore. The newest match wins.
    """
    if not session_id or not sessions_root.is_dir():
        return None
    matches = [path for path in rollouts(sessions_root) if session_id in path.name]
    if not matches:
        return None
    return max(matches, key=lambda path: path.stat().st_mtime)


def _recent_rollouts(sessions_root: Path, *, skip: Path | None) -> list[Path]:
    """The rollouts written in the last hour, newest first, at most a few."""
    if not sessions_root.is_dir():
        return []
    since = time.time() - _RECENT_SECONDS
    stamped = [(path.stat().st_mtime, path) for path in sessions_root.rglob("*.jsonl")]
    recent = [path for mtime, path in sorted(stamped, reverse=True) if mtime >= since]
    return [path for path in recent if path != skip][:_RECENT_ROLLOUTS]


def _codex_span(
    rollout: BinaryIO, turn_id: str, chunk_size: int
) -> tuple[list[dict[str, Any]], Any]:
    """One turn's events in file order, and the running total last seen before the turn.

    Empty when the turn is not in the file.
    """
    since_start: list[dict[str, Any]] = []
    events = _reverse_events(rollout, chunk_size)
    for event in events:
        payload = event.get("payload") or {}
        if payload.get("type") == "task_started":
            if payload.get("turn_id") == turn_id:
                since_start.reverse()
                return since_start, _previous_total(events)
            since_start = []
            continue
        since_start.append(event)
    return [], None


def _previous_total(earlier: Iterator[dict[str, Any]]) -> Any:
    for event in earlier:
        payload = event.get("payload") or {}
        if payload.get("type") == "token_count" and payload.get("info"):
            return payload["info"].get("total_token_usage")
    return None


def _reverse_events(log: BinaryIO, chunk_size: int) -> Iterator[dict[str, Any]]:
    """JSON objects from a JSONL file, last line first; lines that do not parse are skipped."""
    for line in _reverse_lines(log, chunk_size):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def _reverse_lines(handle: BinaryIO, chunk_size: int) -> Iterator[bytes]:
    handle.seek(0, 2)
    position = handle.tell()
    tail = b""
    while position > 0:
        step = min(chunk_size, position)
        position -= step
        handle.seek(position)
        block = handle.read(step) + tail
        lines = block.split(b"\n")
        tail = lines[0]
        for line in reversed(lines[1:]):
            if line.strip():
                yield line
    if tail.strip():
        yield tail


def open_rollout(path: Path) -> BinaryIO | None:
    """A rollout to read, compressed or not; None for one this host cannot decompress.

    Raises ValueError for a compressed one that will not decompress.
    """
    if path.suffix != COMPRESSED:
        return path.open("rb")
    data = _decompress(path.read_bytes())
    return None if data is None else io.BytesIO(data)


def _decompress(data: bytes) -> bytes | None:
    """With Python 3.14's own zstd, else the command; None with neither."""
    try:
        zstd = importlib.import_module("compression.zstd")
    except ImportError:
        pass
    else:
        try:
            return bytes(zstd.decompress(data))
        except zstd.ZstdError as exc:
            raise ValueError(DAMAGED) from exc
    # A hook's PATH is often the system's alone, where macOS has no zstd.
    places = (Path(sys.prefix) / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
    found = shutil.which("zstd") or next(
        (str(place / "zstd") for place in places if (place / "zstd").is_file()), None
    )
    if found is None:
        return None
    try:
        done = subprocess.run([found, "-dcq"], input=data, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(DAMAGED) from exc
    if done.returncode != 0:
        raise ValueError(DAMAGED)
    return done.stdout


def rollouts(sessions_root: Path) -> list[Path]:
    """Every rollout under the sessions folder, compressed ones included."""
    return [*sessions_root.rglob("*.jsonl"), *sessions_root.rglob(f"*.jsonl{COMPRESSED}")]
