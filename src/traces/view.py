"""A read-only view of Traces: runs, tokens and quota.

Cost is tokens plus the share of the subscription quota used, never dollars. Nothing
here writes: a Trace is the hooks' record, and this only reads it back.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

import yaml

from traces.normalize import is_automatic

_DASH = "\u2013"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_HARNESS_BY_SOURCE = {
    "codex-rollout": "codex",
    "claude-transcript": "claude",
    "cursor-hook": "cursor",
    "antigravity-transcript": "antigravity",
}
_HARNESS_BY_RUN_ID = {
    "turn_id": "codex",
    "prompt_id": "claude",
    "session_id": "claude",
    "antigravity_turn": "antigravity",
    "conversationId": "antigravity",
}
_COLUMNS = (
    ("time", "time", 11),
    ("tool", "harness", 6),
    ("task", "task", 30),
    ("tokens", "tokens", 18),
    ("quota", "quota", 8),
    ("Memory", "memory", 6),
    ("Skill", "skills", 12),
    ("cmds", "commands", 4),
    ("files", "files", 5),
)


def load_traces(traces_dir: Path) -> tuple[list[dict[str, Any]], int]:
    """Traces newest first, and how many files could not be read as one."""
    traces: list[dict[str, Any]] = []
    skipped = 0
    for path in traces_dir.glob("*.yaml"):
        try:
            trace = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            trace = None
        if isinstance(trace, dict) and trace.get("run_id"):
            traces.append(trace)
        else:
            skipped += 1
    traces.sort(key=lambda trace: _when(trace) or _EPOCH, reverse=True)
    return traces, skipped


def harness_of(trace: Mapping[str, Any]) -> str:
    # The hook stamps the harness whose script ran; run_id_source alone cannot tell
    # Devin from Claude Code, whose payloads share the prompt_id shape.
    if trace.get("harness"):
        return str(trace["harness"])
    usage = trace.get("usage") or {}
    if usage.get("source") in _HARNESS_BY_SOURCE:
        return _HARNESS_BY_SOURCE[usage["source"]]
    return _HARNESS_BY_RUN_ID.get(str(trace.get("run_id_source") or ""), "cursor")


def display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def fit(text: str, width: int) -> str:
    """Truncate with an ellipsis and pad, both by display width."""
    text = " ".join(text.split())
    if display_width(text) > width:
        text = text[:width]  # every character is at least one column wide
        while display_width(text) > width - 1:
            text = text[:-1]
        text += "…"
    return text + " " * (width - display_width(text))


def list_rows(
    traces: Sequence[Mapping[str, Any]],
    *,
    last: int,
    since: date | None,
    harness: str | None,
    tz: tzinfo | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for trace in traces:
        when = _local(trace, tz)
        if since and (when is None or when.date() < since):
            continue
        if harness and harness_of(trace) != harness:
            continue
        usage = _ok_usage(trace)
        rows.append(
            {
                "run_id": str(trace["run_id"]),
                "time": when.strftime("%m-%d %H:%M") if when else "",
                "harness": harness_of(trace),
                "task": _task(trace),
                "tokens": _token_cell(usage) if usage else _DASH,
                "quota": _quota_cell(trace, usage),
                "memory": len(trace.get("loaded_memory_ids") or []),
                "skills": ", ".join(trace.get("loaded_skill_ids") or []) or _DASH,
                "commands": len(trace.get("shell_commands") or []),
                "files": len(trace.get("work_files") or []),
            }
        )
        if len(rows) >= last:
            break
    return rows


def render_list(
    traces: Sequence[Mapping[str, Any]],
    *,
    last: int,
    since: date | None,
    harness: str | None,
    tz: tzinfo | None = None,
    skipped: int = 0,
) -> str:
    rows = list_rows(traces, last=last, since=since, harness=harness, tz=tz)
    lines = [" ".join(fit(title, width) for title, _, width in _COLUMNS)]
    for row in rows:
        lines.append(" ".join(fit(str(row[key]), width) for _, key, width in _COLUMNS))
    return "\n".join([*lines, *_skipped_line(skipped)]) + "\n"


def show_data(trace: Mapping[str, Any]) -> dict[str, Any]:
    memory = Counter(_prefix(str(item)) for item in trace.get("loaded_memory_ids") or [])
    return {
        "run_id": str(trace["run_id"]),
        "timestamp": str(trace.get("timestamp") or ""),
        "harness": harness_of(trace),
        "task": str(trace.get("task_as_asked") or ""),
        "usage": dict(trace.get("usage") or {}) or None,
        "memory": dict(sorted(memory.items())),
        "skills": list(trace.get("loaded_skill_ids") or []),
        "tool_calls": [
            {"name": f"{call.get('server')}/{call.get('name')}", "error": call.get("error")}
            for call in trace.get("tool_calls") or []
        ],
        "commands": list(trace.get("shell_commands") or [])[:10],
        "commands_total": len(trace.get("shell_commands") or []),
        "files": list(trace.get("work_files") or [])[:10],
        "files_total": len(trace.get("work_files") or []),
    }


def render_show(trace: Mapping[str, Any], *, tz: tzinfo | None = None) -> str:
    data = show_data(trace)
    when = _local(trace, tz)
    lines = [
        f"run     {data['run_id']}  ({data['harness']}, {when:%Y-%m-%d %H:%M})"
        if when
        else f"run     {data['run_id']}  ({data['harness']})",
        f"task    {data['task']}",
    ]
    usage = data["usage"]
    if usage and usage.get("status") == "ok":
        lines.append(
            f"tokens  {_token_cell(usage)} · in {usage.get('input_tokens', 0):,}"
            f" · out {usage.get('output_tokens', 0):,} · model {usage.get('model') or _DASH}"
        )
        lines.append(f"quota   {_quota_line(trace, usage)}")
    else:
        reason = usage.get("reason") if usage else "not captured"
        lines.append(f"tokens  {_DASH} ({reason})")
    memory = ", ".join(f"{prefix} {count}" for prefix, count in data["memory"].items())
    loaded = f"Memory  {sum(data['memory'].values())} loaded"
    lines.append(f"{loaded}: {memory}" if memory else loaded)
    lines.append(f"Skill   {', '.join(data['skills']) or _DASH}")
    for call in data["tool_calls"]:
        error = f"  error: {call['error']}" if call["error"] else ""
        lines.append(f"MCP     {call['name']}{error}")
    lines.append(f"cmds    {data['commands_total']}")
    lines.extend(f"        {command}" for command in data["commands"])
    lines.append(f"files   {data['files_total']}")
    lines.extend(f"        {path}" for path in data["files"])
    return "\n".join(lines) + "\n"


def turns_not_counted(
    traces: Sequence[Mapping[str, Any]],
    turns: Iterable[tuple[str, float]],
    *,
    days: int,
    now: datetime,
    tz: tzinfo | None = None,
) -> int:
    """The Journal's turns in the period that were not runs, so no total holds their tokens."""
    start = (now.astimezone(tz) - timedelta(days=days - 1)).date()
    runs = {str(trace.get("run_id")) for trace in traces}
    return sum(
        1
        for turn, at in turns
        if turn not in runs and datetime.fromtimestamp(at, UTC).astimezone(tz).date() >= start
    )


def coverage_note(not_counted: int) -> str:
    """What a total counts. Unsaid, half a workspace's usage read as all of it."""
    note = "counts runs only (turns that called an MCP tool or wrote under work/)"
    if not_counted:
        noun = "turn" if not_counted == 1 else "turns"
        note += f"; {not_counted} other {noun} in the Journal are not in it"
    return f"{note}. This is not the workspace's whole usage."


def summary_data(
    traces: Sequence[Mapping[str, Any]],
    *,
    days: int,
    now: datetime,
    tz: tzinfo | None = None,
    skipped: int = 0,
    not_counted: int = 0,
) -> dict[str, Any]:
    start = (now.astimezone(tz) - timedelta(days=days - 1)).date()
    window = [trace for trace in traces if (when := _local(trace, tz)) and when.date() >= start]
    per_day: dict[str, dict[str, Any]] = {}
    no_usage: Counter[str] = Counter()
    skills: Counter[str] = Counter()
    quotas: list[float] = []
    for trace in sorted(window, key=lambda trace: _when(trace) or now):
        when = _local(trace, tz)
        assert when is not None
        day = per_day.setdefault(when.date().isoformat(), {"runs": 0, "tokens": 0})
        day["runs"] += 1
        usage = _ok_usage(trace)
        if usage:
            day["tokens"] += _total(usage)
            if usage.get("quota_used_percent") is not None:
                quotas.append(float(usage["quota_used_percent"]))
        else:
            reason = (trace.get("usage") or {}).get("reason") or "not captured"
            no_usage[str(reason)] += 1
        skills.update(str(skill) for skill in trace.get("loaded_skill_ids") or [])
    ranked = sorted(
        (trace for trace in window if _ok_usage(trace)),
        key=lambda trace: _total(_ok_usage(trace) or {}),
        reverse=True,
    )
    return {
        "per_day": [{"date": key, **value} for key, value in sorted(per_day.items())],
        "quota": {"latest": quotas[-1], "peak": max(quotas)} if quotas else None,
        "top_runs": [
            {
                "run_id": str(trace["run_id"]),
                "task": _task(trace),
                "tokens": _total(_ok_usage(trace) or {}),
            }
            for trace in ranked[:5]
        ],
        "skills": dict(skills.most_common()),
        "no_usage": dict(no_usage.most_common()),
        "turns_not_counted": not_counted,
        "skipped": skipped,
    }


def render_summary(
    traces: Sequence[Mapping[str, Any]],
    *,
    days: int,
    now: datetime,
    tz: tzinfo | None = None,
    skipped: int = 0,
    not_counted: int = 0,
) -> str:
    data = summary_data(
        traces, days=days, now=now, tz=tz, skipped=skipped, not_counted=not_counted
    )
    lines = [f"last {days} days", f"  {coverage_note(not_counted)}"]
    for day in data["per_day"]:
        lines.append(f"  {day['date']}  {day['runs']:>3} runs  {_short(day['tokens']):>6} tokens")
    quota = data["quota"]
    if quota:
        lines.append(f"quota latest {quota['latest']:.1f}% \u00b7 peak {quota['peak']:.1f}%")
    else:
        lines.append(f"quota {_DASH}")
    if data["top_runs"]:
        lines.append("most tokens")
        for run in data["top_runs"]:
            task = fit(run["task"], 40)
            lines.append(f"  {_short(run['tokens']):>6}  {run['run_id'][:13]}  {task}")
    if data["skills"]:
        used = ", ".join(f"{skill} {count}" for skill, count in data["skills"].items())
        lines.append(f"Skills  {used}")
    if data["no_usage"]:
        reasons = ", ".join(f"{reason} {count}" for reason, count in data["no_usage"].items())
        lines.append(f"no usage: {sum(data['no_usage'].values())} ({reasons})")
    return "\n".join([*lines, *_skipped_line(skipped)]) + "\n"


def _skipped_line(skipped: int) -> list[str]:
    if not skipped:
        return []
    return [f"skipped {skipped} unreadable Trace{'s' if skipped != 1 else ''}"]


def _ok_usage(trace: Mapping[str, Any]) -> dict[str, Any] | None:
    usage = trace.get("usage")
    if isinstance(usage, dict) and usage.get("status") == "ok":
        return usage
    return None


_CACHE_APART = frozenset({"claude-transcript", "antigravity-transcript"})
"""Sources whose `input_tokens` leaves out cache reads. Codex counts them inside it; Claude
Code keeps them apart, so a Claude run showed 31k tokens "1804% cached" in the 2026-10-28
relay test. Cursor counts them inside, as Codex does: read apart, a grok turn on a 1 KB CSV
sent 367k uncached tokens (2026-10-29, inferred from sizes; a Claude model is not checked)."""


def _quota_used(trace: Mapping[str, Any], usage: Mapping[str, Any]) -> float | None:
    """What the run moved the weekly level by; None where that cannot be said.

    Never for a subagent: the level is the account's, and its parent's run spans it, so the
    change would count twice. Not across a weekly reset, when the level falls.
    """
    start, end = usage.get("quota_start_percent"), usage.get("quota_used_percent")
    if start is None or end is None or trace.get("subagent") or end < start:
        return None
    return float(end) - float(start)


def _quota_cell(trace: Mapping[str, Any], usage: Mapping[str, Any] | None) -> str:
    end = usage.get("quota_used_percent") if usage else None
    if usage is None or end is None:
        return _DASH
    used = _quota_used(trace, usage)
    return f"{end:g}%" if used is None else f"+{used:g}%\u2192{end:g}%"


def _quota_line(trace: Mapping[str, Any], usage: Mapping[str, Any]) -> str:
    end = usage.get("quota_used_percent")
    if end is None:
        return _DASH
    used = _quota_used(trace, usage)
    if used is None:
        return f"{end:g}% of the weekly quota, when the run ended"
    return (
        f"+{used:g}% of the weekly quota ({usage['quota_start_percent']:g}% \u2192 {end:g}%), "
        "with its subagents and anything else on the account in that time"
    )


def _inputs(usage: Mapping[str, Any]) -> int:
    """Every input token of the run, cache reads included, whichever way the source counts."""
    inputs = int(usage.get("input_tokens") or 0)
    if usage.get("source") in _CACHE_APART:
        inputs += int(usage.get("cached_input_tokens") or 0)
    return inputs


def _total(usage: Mapping[str, Any]) -> int:
    return _inputs(usage) + int(usage.get("output_tokens") or 0)


def _token_cell(usage: Mapping[str, Any]) -> str:
    total = _total(usage)
    inputs = _inputs(usage)
    if not inputs:
        return _short(total)
    cached = round(100 * int(usage.get("cached_input_tokens") or 0) / inputs)
    return f"{_short(total)} ({cached}% cached)"


def _short(count: int) -> str:
    """414k, 1.2M, 42M: one decimal only below ten of a unit."""
    for size, unit in ((1_000_000, "M"), (1_000, "k")):
        if count >= size:
            value = count / size
            return f"{value:.1f}{unit}" if value < 10 else f"{value:.0f}{unit}"
    return str(count)


def _prefix(memory_id: str) -> str:
    head = memory_id.split("-", 1)[0]
    return f"{head}-*"


def _task(trace: Mapping[str, Any]) -> str:
    asked = str(trace.get("task_as_asked") or "")
    task = " ".join(asked.split())
    if trace.get("subagent"):
        return f"(subagent) {task}"
    return f"(automatic) {task}" if is_automatic(asked) else task


def _when(trace: Mapping[str, Any]) -> datetime | None:
    raw = trace.get("timestamp")
    if isinstance(raw, datetime):
        stamp = raw
    else:
        try:
            stamp = datetime.fromisoformat(str(raw or ""))
        except ValueError:
            return None
    return stamp if stamp.tzinfo else stamp.astimezone()


def _local(trace: Mapping[str, Any], tz: tzinfo | None) -> datetime | None:
    when = _when(trace)
    return when.astimezone(tz) if when else None
