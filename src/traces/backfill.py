"""Fill `usage` into Traces written before it was recorded. Operator-run, never on ./mem.

Hooks write Traces, not the agent; this is its one exception, run by the
operator as `memflayer backfill-usage`. It only adds what is missing: usage that was found
is never touched, and a Codex run's "log not found" is tried again, since compressed
rollouts could not be read before.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from traces.usage import claude_usage, codex_usage, open_rollout, rollouts, unavailable


@dataclass
class BackfillReport:
    filled: int = 0
    unavailable: Counter[str] = field(default_factory=Counter)
    skipped_unreadable: int = 0
    already: int = 0
    unreadable_logs: int = 0
    dry_run: bool = False

    def lines(self) -> list[str]:
        prefix = "(dry run) " if self.dry_run else ""
        missing = sum(self.unavailable.values())
        detail = ", ".join(f"{reason} {count}" for reason, count in self.unavailable.most_common())
        first = f"{prefix}→ filled {self.filled}, unavailable {missing}"
        out = [f"{first} ({detail})" if detail else first]
        if self.already:
            out.append(f"{prefix}→ already had usage: {self.already}")
        if self.unreadable_logs:
            out.append(
                f"{prefix}→ compressed logs not read: {self.unreadable_logs} "
                "(damaged, or no Python 3.14 or zstd command to read them)"
            )
        if self.skipped_unreadable:
            out.append(f"{prefix}→ skipped unreadable: {self.skipped_unreadable}")
        return out


def index_codex_turns(sessions_root: Path) -> tuple[dict[str, Path], int]:
    """Every Codex turn id under the sessions folder, mapped to the rollout that holds it,
    and how many compressed rollouts could not be read."""
    index: dict[str, Path] = {}
    unread = 0
    if not sessions_root.is_dir():
        return index, unread
    for rollout in sorted(rollouts(sessions_root)):
        try:
            log = open_rollout(rollout)
        except ValueError:
            log = None
        if log is None:
            unread += 1
            continue
        with log as handle:
            for line in handle:
                if b'"task_started"' not in line:
                    continue
                try:
                    payload = json.loads(line).get("payload") or {}
                except (ValueError, AttributeError):
                    continue
                if payload.get("type") == "task_started" and payload.get("turn_id"):
                    index.setdefault(str(payload["turn_id"]), rollout)
    return index, unread


def find_claude_transcript(prompt_id: str, projects_root: Path) -> Path | None:
    """The Claude Code transcript with a line carrying this prompt id."""
    if not prompt_id or not projects_root.is_dir():
        return None
    needle = re.compile(rb'"promptId":\s*"' + re.escape(prompt_id.encode()) + rb'"')
    for transcript in sorted(projects_root.rglob("*.jsonl")):
        if "subagents" in transcript.relative_to(projects_root).parts:
            continue  # a subagent's lines carry its parent's prompt id
        with transcript.open("rb") as handle:
            if any(needle.search(line) for line in handle):
                return transcript
    return None


def backfill_usage(
    workspace: Path, *, codex_sessions: Path, claude_projects: Path, dry_run: bool
) -> BackfillReport:
    report = BackfillReport(dry_run=dry_run)
    traces_dir = workspace / "memory" / "traces"
    codex_index: dict[str, Path] | None = None
    for path in sorted(traces_dir.glob("*.yaml")):
        try:
            trace = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            trace = None
        if not isinstance(trace, dict):
            report.skipped_unreadable += 1
            continue
        source = trace.get("run_id_source")
        previous = trace.get("usage")
        retry = (
            source == "turn_id"
            and isinstance(previous, dict)
            and previous.get("reason") == "log not found"
        )
        if "usage" in trace and not retry:
            report.already += 1
            continue
        run_id = str(trace.get("run_id") or "")
        try:
            if source == "turn_id":
                if codex_index is None:
                    codex_index, report.unreadable_logs = index_codex_turns(codex_sessions)
                rollout = codex_index.get(run_id)
                usage = codex_usage(rollout, run_id) if rollout else unavailable("log not found")
            elif source == "prompt_id":
                transcript = find_claude_transcript(run_id, claude_projects)
                usage = (
                    claude_usage(transcript, run_id) if transcript else unavailable("log not found")
                )
            elif source == "session_id":
                usage = unavailable("no prompt id")
            else:
                usage = unavailable("harness gives no token data")
        except Exception as exc:
            usage = unavailable(f"error: {type(exc).__name__}: {exc}")
        if retry and usage["status"] != "ok":
            report.already += 1
            continue
        if usage["status"] == "ok":
            report.filled += 1
        else:
            report.unavailable[str(usage["reason"])] += 1
        if not dry_run:
            _replace(path, yaml.safe_dump(_with_usage(trace, usage), sort_keys=False))
    return report


def _replace(path: Path, text: str) -> None:
    """Write beside the Trace, then swap it in: an interrupted run leaves the old one whole."""
    temporary = path.with_name(f"{path.name}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _with_usage(trace: dict[str, Any], usage: dict[str, Any]) -> dict[str, Any]:
    """The Trace with `usage` placed after `output_yaml`, where the hook writes it."""
    out: dict[str, Any] = {}
    for key, value in trace.items():
        if key == "usage":
            continue
        out[key] = value
        if key == "output_yaml":
            out["usage"] = usage
    out.setdefault("usage", usage)
    return out
