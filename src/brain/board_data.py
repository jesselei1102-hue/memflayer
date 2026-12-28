"""Read-only sprint snapshot loader for `mem brain board`.

Reads existing files under `work/<slug>/_sprint/` and `memory/traces/*.yaml` without ever
writing a file, touching git refs, or running `wait`/`gate`. Missing or corrupt files degrade
cleanly to empty/unrecorded values rather than crashing the terminal view.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from brain import runner
from brain.activity import current_activity
from brain.board_children import ChildView, read_children
from brain.board_figures import KEY_TO_NAME
from brain.sprint import Sprint, SprintError, read_json, read_state, slug
from brain.status import describe_stop

_CACHE_APART = frozenset({"claude-transcript", "antigravity-transcript"})

# Strict task-ID allowlist matching brain.sprint._TASK_ID to prevent path traversal.
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9-]+$")


def display_harness(key: str | None) -> str:
    if not key:
        return "not recorded"
    return KEY_TO_NAME.get(key.lower(), key)


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return float(value)
    except (ValueError, TypeError, OverflowError):
        return default


def _run_alive(run: dict[str, Any]) -> bool:
    """Windows-safe read-only liveness check: never invokes POSIX os.kill/ps on Windows."""
    if run.get("ended"):
        return False
    if sys.platform == "win32":
        return False
    try:
        return runner.alive(run)
    except (OSError, OverflowError, TypeError, ValueError, KeyError, IndexError):
        return False


def _safe_describe_stop(run: dict[str, Any]) -> str:
    stop = run.get("stop")
    if stop:
        return describe_stop(run)
    if sys.platform == "win32":
        return "unfinished (live check unavailable on Windows)" if not run.get("ended") else "ended"
    return "working" if run.get("_live") else "lost (no end recorded)"


def resolve_board_sprint(workspace: Path, topic: str | None = None) -> Sprint:
    """Resolve the sprint for `mem brain board`, tolerating malformed or partial `tasks.yaml`."""
    ws = workspace.resolve()
    if topic:
        folder = ws / "work" / slug(topic) / "_sprint"
        if not folder.is_dir():
            raise SprintError(f"no sprint for {topic!r}: run `./mem brain start-sprint` first")
        tasks_path = folder / "tasks.yaml"
        fallback_topic = topic
    else:
        candidates = sorted(
            (ws / "work").glob("*/_sprint/tasks.yaml"),
            key=lambda p: p.stat().st_mtime,
        )
        if not candidates:
            dirs = sorted(
                (p for p in (ws / "work").glob("*/_sprint") if p.is_dir()),
                key=lambda p: p.stat().st_mtime,
            )
            if not dirs:
                raise SprintError("no sprint here: run `./mem brain start-sprint <topic>` first")
            folder = dirs[-1]
            tasks_path = folder / "tasks.yaml"
        else:
            tasks_path = candidates[-1]
            folder = tasks_path.parent
        fallback_topic = folder.parent.name

    parsed_topic = fallback_topic
    parsed_target = ws
    if tasks_path.is_file():
        try:
            data = yaml.safe_load(tasks_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            data = None
        if isinstance(data, dict):
            raw_topic = data.get("topic")
            if isinstance(raw_topic, str) and raw_topic.strip():
                try:
                    slug(raw_topic)
                    parsed_topic = raw_topic.strip()
                except ValueError:
                    pass
            raw_target = data.get("target")
            if isinstance(raw_target, str) and raw_target.strip():
                parsed_target = Path(raw_target)
    return Sprint(ws, parsed_topic, parsed_target)


@dataclass(frozen=True)
class TaskStatus:
    label: str
    step: int  # 0=coding, 1=gate, 2=auditing, 3=merging, 4=merged
    job: str  # code | audit | running | wait | fail | idle | done
    action: str


@dataclass(frozen=True)
class TaskView:
    id: str
    goal: str
    coder: str  # actual executed coder harness (falls back to planned)
    auditor: str  # actual executed auditor harness (falls back to planned)
    planned_coder: str
    planned_auditor: str
    backup: str | None
    raw_state: str
    failures: int
    status: TaskStatus
    owner: str  # display harness name for active/assigned owner
    branch: str
    acceptance: tuple[str, ...]
    note: str
    runs: tuple[str, ...]
    coder_reply: str | None
    gate_summary: str | None
    gate_commit: str | None
    gate_tail: tuple[str, ...]
    audit_summary: str | None
    audit_commit: str | None
    audit_lines: tuple[str, ...]
    prior_audit_lines: tuple[str, ...]
    coder_model: str | None = None
    auditor_model: str | None = None

    @property
    def lane(self) -> int:
        return 0 if self.raw_state == "planned" else self.status.step + 1

    @property
    def column(self) -> int:
        """Group detailed pipeline stages into Todo, In progress and Done."""
        return 0 if self.lane == 0 else 2 if self.lane == 5 else 1

    @property
    def group(self) -> int:
        return {
            "code": 1,
            "audit": 1,
            "running": 1,
            "wait": 2,
            "fail": 5,
            "idle": 3,
            "done": 4,
        }[self.status.job]


@dataclass(frozen=True)
class WorkerView:
    """One assignment or one attempt, even if several workers share the same CLI."""

    task: TaskView
    role: str
    name: str
    model: str | None
    run: str | None
    job: str
    label: str
    tokens: str
    children: tuple[ChildView, ...] = ()


@dataclass(frozen=True)
class BoardSnapshot:
    topic: str
    branch: str
    folder: Path
    tasks: tuple[TaskView, ...]
    workers: tuple[WorkerView, ...]
    hard_ids: tuple[str, ...]
    merged_count: int
    tokens_summary: str
    plan_approved: str  # "not recorded" until sprint-level approval is stored
    warning: str | None = None


class UsageCache:
    """Caches parsed `memory/traces/*.yaml` by (mtime_ns, size) so refreshes stay cheap."""

    def __init__(self) -> None:
        self._entries: dict[Path, tuple[int, int, str | None, dict[str, int] | None]] = {}

    def usage_for(self, sprint: Sprint) -> dict[str, dict[str, int]]:
        traces_dir = sprint.workspace / "memory" / "traces"
        if not traces_dir.is_dir():
            return {}
        marker = re.compile(
            rf'<agent-message from="brain" sprint="{re.escape(sprint.topic)}" run="([^"]+)">'
        )
        totals: dict[str, dict[str, int]] = {}
        seen_paths: set[Path] = set()
        for path in traces_dir.glob("*.yaml"):
            seen_paths.add(path)
            try:
                st = path.stat()
            except OSError:
                continue
            cached = self._entries.get(path)
            if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                run_id, counts = cached[2], cached[3]
            else:
                run_id, counts = self._parse_trace(path, marker)
                self._entries[path] = (st.st_mtime_ns, st.st_size, run_id, counts)
            if run_id and counts is not None:
                entry = totals.setdefault(run_id, {"in": 0, "cached": 0, "out": 0})
                entry["in"] += counts["in"]
                entry["cached"] += counts["cached"]
                entry["out"] += counts["out"]
        for gone in set(self._entries) - seen_paths:
            del self._entries[gone]
        return totals

    @staticmethod
    def _parse_trace(
        path: Path, marker: re.Pattern[str]
    ) -> tuple[str | None, dict[str, int] | None]:
        try:
            trace = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            return None, None
        if not isinstance(trace, dict):
            return None, None
        asked = str(trace.get("task_as_asked") or "")
        usage = trace.get("usage")
        found = marker.search(asked)
        if not found or not isinstance(usage, dict):
            return None, None
        if usage.get("status") == "unavailable":
            return None, None
        token_keys = ("input_tokens", "cached_input_tokens", "output_tokens")
        if not any(usage.get(k) is not None for k in token_keys):
            return None, None
        parsed: dict[str, int] = {}
        for dst, src in (
            ("in", "input_tokens"),
            ("cached", "cached_input_tokens"),
            ("out", "output_tokens"),
        ):
            raw_val = usage.get(src)
            if raw_val is None:
                parsed[dst] = 0
                continue
            if isinstance(raw_val, bool):
                return None, None
            try:
                parsed[dst] = int(raw_val)
            except (ValueError, TypeError, OverflowError):
                return None, None
        # Normalize cache-apart sources (Claude/Antigravity) like traces.view._inputs().
        if usage.get("source") in _CACHE_APART:
            parsed["in"] += parsed["cached"]
        return found.group(1), parsed


def _safe_tasks_yaml(sprint: Sprint) -> tuple[list[dict[str, Any]], dict[str, str], str | None]:
    path = sprint.folder / "tasks.yaml"
    if not path.is_file():
        return [], {}, "Missing tasks.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as err:
        return [], {}, f"Cannot parse tasks.yaml: {err}"
    if not isinstance(data, dict):
        return [], {}, "Invalid tasks.yaml format"
    raw_models = data.get("models")
    sprint_models: dict[str, str] = {}
    if isinstance(raw_models, dict):
        for k, v in raw_models.items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                sprint_models[k.lower()] = v.strip()
    raw_tasks = data.get("tasks") or []
    if not isinstance(raw_tasks, list):
        return [], sprint_models, "tasks.yaml: tasks must be a list"

    valid: list[dict[str, Any]] = []
    skipped: list[str] = []
    seen: set[str] = set()
    for item in raw_tasks:
        if not isinstance(item, dict):
            skipped.append("(non-mapping)")
            continue
        raw_id = item.get("id")
        tid = str(raw_id) if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) else ""
        if not _TASK_ID_RE.match(tid) or tid in seen:
            skipped.append(repr(raw_id))
            continue
        seen.add(tid)
        valid.append({**item, "id": tid})
    warning = f"Skipped invalid or duplicate task id: {', '.join(skipped[:3])}" if skipped else None
    return valid, sprint_models, warning


def _safe_text(path: Path) -> str | None:
    try:
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            return text or None
    except OSError:
        return None
    return None


def _first_meaningful_line(text: str | None, *, skip_verdict: bool = False) -> str:
    if not text:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if skip_verdict and lines and lines[0].upper().strip("*#`_.: ") in ("PASS", "FAIL"):
        lines = lines[1:]
    if not lines:
        return ""
    return lines[0].lstrip("-•* ").strip()


def _last_error_line(tail: str | None) -> str:
    if not tail:
        return ""
    lines = [line.strip() for line in tail.splitlines() if line.strip()]
    for line in reversed(lines):
        if any(k in line for k in ("FAILED", "Error", "AssertionError", "failed", "Exception")):
            return line
    return lines[-1] if lines else ""


def _format_run_line(run: dict[str, Any]) -> str:
    rid = str(run.get("run") or "?")
    harness = display_harness(str(run.get("harness") or ""))
    model = str(run.get("model") or "").strip()
    who = f"{harness}/{model}" if model else harness
    return f"{rid} ({who}) · {_safe_describe_stop(run)}"


def _safe_runs(sprint: Sprint) -> list[dict[str, Any]]:
    """Read `runs/*.json` tolerating corrupt files or non-numeric `started` timestamps."""
    runs_dir = sprint.folder / "runs"
    if not runs_dir.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for path in runs_dir.glob("*.json"):
        data = read_json(path)
        if isinstance(data, dict) and data.get("run"):
            found.append({**data, "_live": _run_alive(data)})
    return sorted(found, key=lambda r: _safe_float(r.get("started"), default=0.0))


def _safe_wait_seen(sprint: Sprint) -> set[str]:
    raw = read_json(sprint.folder / "wait.seen")
    if not isinstance(raw, list):
        return set()
    return {str(item) for item in raw if isinstance(item, str)}


def _task_role_model(
    last_run: dict[str, Any] | None,
    raw_task: dict[str, Any],
    role: str,
    harness: str,
    planned_harness: str,
    sprint_models: dict[str, str],
) -> str | None:
    if last_run is not None:
        recorded = last_run.get("model")
        if isinstance(recorded, str) and recorded.strip():
            return recorded.strip()
    if harness == planned_harness:
        raw = raw_task.get(f"{role}_model")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return sprint_models.get(harness)


def _derive_task(
    sprint: Sprint,
    raw_task: dict[str, Any],
    state_map: dict[str, Any],
    mine: list[dict[str, Any]],
    activity: str | None,
    wait_seen: set[str],
    sprint_models: dict[str, str],
) -> TaskView:
    tid = str(raw_task["id"])
    goal = str(raw_task.get("goal") or "").strip() or "(no goal)"
    planned_coder_key = str(raw_task.get("coder") or "").lower()
    planned_auditor_key = str(raw_task.get("auditor") or "").lower()
    backup_raw = raw_task.get("backup")
    backup_key = str(backup_raw).lower() if backup_raw else None

    raw_acc = raw_task.get("acceptance")
    if isinstance(raw_acc, list):
        acceptance = tuple(str(x).strip() for x in raw_acc if str(x).strip())
    elif raw_acc:
        acceptance = (str(raw_acc).strip(),)
    else:
        acceptance = ()

    raw_entry = state_map.get(tid)
    st_entry: dict[str, Any] = raw_entry if isinstance(raw_entry, dict) else {}
    raw_state_val = st_entry.get("state")
    raw_state = raw_state_val if isinstance(raw_state_val, str) and raw_state_val else "planned"
    failures = _safe_int(st_entry.get("failures"), default=0)

    coders = [r for r in mine if r.get("role") == "coder"]
    auditors = [r for r in mine if r.get("role") == "auditor"]
    last_coder = coders[-1] if coders else None
    # An audit of an earlier attempt cannot own a new handoff to review.
    reviewing = raw_state not in ("planned", "coding", "gate-failed") and activity != "gate"
    last_auditor = auditors[-1] if reviewing and auditors else None
    last_any = mine[-1] if mine else None

    gate_raw = read_json(sprint.folder / "gate" / f"{tid}.json")
    gate_data = gate_raw if isinstance(gate_raw, dict) else None
    audit_raw = read_json(sprint.folder / "audits" / f"{tid}.json")
    audit_data = audit_raw if isinstance(audit_raw, dict) else None
    audit_md_text = _safe_text(sprint.folder / "audits" / f"{tid}.md")

    coder_harness = (
        str(last_coder.get("harness") or planned_coder_key).lower()
        if last_coder
        else planned_coder_key
    )
    auditor_harness = (
        str(last_auditor.get("harness") or planned_auditor_key).lower()
        if last_auditor
        else planned_auditor_key
    )
    any_harness = (
        str(last_any.get("harness") or planned_coder_key).lower() if last_any else planned_coder_key
    )

    gate_matches_latest_pass = (
        last_coder is not None
        and gate_data is not None
        and gate_data.get("passed") is True
        and gate_data.get("run") == last_coder.get("run")
    )

    note = ""
    owner_key = coder_harness

    if activity == "gate":
        status = TaskStatus("testing", 1, "running", "Wait for the local gate")
        owner_key = "Local gate"
    elif activity == "merge":
        status = TaskStatus("merging", 3, "running", "Wait for the sprint merge")
        owner_key = "Brain"
    elif raw_state == "planned":
        status = TaskStatus("planned", 0, "idle", "Brain starts coder (after plan approval)")
        owner_key = planned_coder_key
    elif raw_state == "coding":
        if last_coder is not None and last_coder["_live"]:
            status = TaskStatus("coding", 0, "code", "Wait for coder")
            owner_key = coder_harness
        elif last_coder is not None and last_coder.get("ended") is None and sys.platform == "win32":
            status = TaskStatus("coding", 0, "wait", "Cannot probe PID on Windows; check status")
            owner_key = coder_harness
        elif gate_matches_latest_pass:
            status = TaskStatus("wait audit", 2, "wait", "Brain starts auditor")
            owner_key = auditor_harness
        elif last_coder is not None and last_coder.get("stop") != "finished":
            desc = _safe_describe_stop(last_coder)
            owner_key = coder_harness
            if last_coder.get("stop") == "out-of-usage":
                act = (
                    f"Brain starts backup ({display_harness(backup_key)})"
                    if backup_key
                    else "Wait for reset or assign another harness"
                )
                status = TaskStatus("no usage", 0, "fail", act)
            else:
                status = TaskStatus("coder err", 0, "fail", "Check coder output, restart or backup")
            note = desc
        elif last_coder is not None and last_coder.get("stop") == "finished":
            status = TaskStatus("wait gate", 1, "wait", "Brain runs wait or gate")
            owner_key = "Local gate"
        else:
            status = TaskStatus("coding", 0, "wait", "Check coder run status")
            owner_key = planned_coder_key
    elif raw_state == "gate-failed":
        if gate_matches_latest_pass:
            # gate.gate() records a passing rerun without resetting an existing gate-failed state.
            status = TaskStatus("wait audit", 2, "wait", "Brain starts auditor")
            owner_key = auditor_harness
            note = "Gate rerun passed (tasks-state still gate-failed)"
        else:
            status = TaskStatus(
                "gate fail", 1, "fail", "Brain reads result, sends coder back with --note"
            )
            gate_run_id = str(gate_data.get("run") or "") if gate_data else ""
            matched_coder = next(
                (r for r in coders if str(r.get("run")) == gate_run_id), last_coder
            )
            owner_key = (
                str(matched_coder.get("harness") or planned_coder_key).lower()
                if matched_coder
                else planned_coder_key
            )
            tail = str(gate_data.get("output_tail") or "") if gate_data else ""
            step = str(gate_data.get("step") or "test") if gate_data else "gate"
            note = _last_error_line(tail) or f"Local gate failed ({step})"
    elif raw_state == "auditing":
        if last_auditor is not None and last_auditor["_live"]:
            status = TaskStatus("auditing", 2, "audit", "Wait for audit verdict")
            owner_key = auditor_harness
        elif (
            last_auditor is not None
            and last_auditor.get("ended") is None
            and sys.platform == "win32"
        ):
            status = TaskStatus("auditing", 2, "wait", "Cannot probe PID on Windows; check status")
            owner_key = auditor_harness
        elif last_auditor is not None and last_auditor.get("stop") != "finished":
            status = TaskStatus("audit err", 2, "fail", "Check auditor output or reassign harness")
            owner_key = auditor_harness
            note = _safe_describe_stop(last_auditor)
        elif (
            last_auditor is not None
            and last_auditor.get("ended") is not None
            and str(last_auditor.get("run") or "") in wait_seen
        ):
            status = TaskStatus("stale audit", 2, "fail", "Re-run gate, then start auditor again")
            owner_key = auditor_harness
            note = "Audit result ignored by wait (branch moved)"
        else:
            status = TaskStatus("wait read", 2, "wait", "Brain runs wait to record verdict")
            owner_key = auditor_harness
    elif raw_state == "audit-failed":
        status = TaskStatus(
            "audit fail", 2, "fail", "Brain reads result, sends coder back with --note"
        )
        owner_key = auditor_harness
        note = (
            _first_meaningful_line(audit_md_text, skip_verdict=True)
            or "Audit failed (see audit record)"
        )
    elif raw_state == "passed":
        status = TaskStatus("to merge", 3, "wait", "Brain runs merge")
        owner_key = "Brain"
    elif raw_state == "conflict":
        status = TaskStatus(
            "conflict", 3, "fail", "Brain reads result, sends coder back with --note"
        )
        owner_key = coder_harness
        note = "Merge conflict (conflict files not recorded)"
    elif raw_state == "hard":
        if audit_data is not None and audit_data.get("passed") is True:
            hard_step = 3
        elif last_any and last_any.get("role") == "auditor":
            hard_step = 2
        else:
            hard_step = 1
        status = TaskStatus(
            "hard case", hard_step, "fail", "Brain handles directly or asks operator"
        )
        owner_key = "Brain"
        if failures >= 2:
            note = f"{failures} failures (hard reason not recorded)"
        else:
            note = f"{failures} failures (audit reply may lack PASS/FAIL)"
    elif raw_state == "merged":
        status = TaskStatus("merged", 4, "done", "Merged into sprint branch")
        owner_key = coder_harness
    else:
        status = TaskStatus(raw_state[:11], 0, "wait", "Check task state")
        owner_key = any_harness

    # Evidence fields for detail view (never fabricated; associate audit md with the right run)
    coder_reply: str | None = None
    if last_coder is not None:
        raw_reply = str(last_coder.get("reply") or "").strip()
        coder_reply = raw_reply or None

    gate_summary: str | None = None
    gate_commit: str | None = None
    gate_tail: tuple[str, ...] = ()
    if gate_data is not None:
        passed_flag = gate_data.get("passed")
        step_name = str(gate_data.get("step") or "not recorded")
        if passed_flag is True:
            verdict_txt = "passed"
        elif passed_flag is False:
            verdict_txt = "failed"
        else:
            verdict_txt = "not recorded"
        gate_summary = f"{verdict_txt} · step={step_name}"
        if gate_data.get("run"):
            gate_summary += f" · run={gate_data['run']}"
        gate_commit = str(gate_data.get("commit")) if gate_data.get("commit") else None
        raw_tail = str(gate_data.get("output_tail") or "").strip()
        if raw_tail:
            gate_tail = tuple(raw_tail.splitlines()[-25:])

    audit_summary: str | None = None
    audit_commit: str | None = None
    audit_lines: tuple[str, ...] = ()
    prior_audit_lines: tuple[str, ...] = ()

    receipt_run_id = str(audit_data.get("run") or "") if audit_data else ""
    if audit_data is not None:
        audit_commit = str(audit_data.get("commit")) if audit_data.get("commit") else None
        a_passed = audit_data.get("passed")
        if a_passed is True:
            a_state = "PASS"
        elif raw_state == "audit-failed":
            a_state = "FAIL"
        elif raw_state == "hard":
            a_state = "ended (hard)"
        elif receipt_run_id and receipt_run_id in wait_seen:
            a_state = "ignored (stale)"
        else:
            a_state = "pending / wait"
        audit_summary = f"{a_state}" + (f" · run={receipt_run_id}" if receipt_run_id else "")

    # Never present invalidated or stale audits/<task>.md as the current audit record.
    if audit_data is None:
        if audit_md_text:
            prior_audit_lines = tuple(audit_md_text.splitlines())
    elif raw_state == "auditing" and audit_data.get("passed") is not True:
        matched_auditor = next(
            (r for r in auditors if str(r.get("run")) == receipt_run_id),
            last_auditor,
        )
        if matched_auditor is not None and matched_auditor.get("ended"):
            new_reply = str(matched_auditor.get("reply") or "").strip()
            if new_reply:
                audit_lines = tuple(new_reply.splitlines())
        if audit_md_text:
            prior_audit_lines = tuple(audit_md_text.splitlines())
    elif audit_md_text:
        audit_lines = tuple(audit_md_text.splitlines())

    return TaskView(
        id=tid,
        goal=goal,
        coder=display_harness(coder_harness),
        auditor=display_harness(auditor_harness),
        planned_coder=display_harness(planned_coder_key),
        planned_auditor=display_harness(planned_auditor_key),
        backup=display_harness(backup_key) if backup_key else None,
        raw_state=raw_state,
        failures=failures,
        status=status,
        owner=display_harness(owner_key),
        branch=sprint.task_branch(tid),
        acceptance=acceptance,
        note=note,
        runs=tuple(_format_run_line(r) for r in mine),
        coder_reply=coder_reply,
        gate_summary=gate_summary,
        gate_commit=gate_commit,
        gate_tail=gate_tail,
        audit_summary=audit_summary,
        audit_commit=audit_commit,
        audit_lines=audit_lines,
        prior_audit_lines=prior_audit_lines,
        coder_model=_task_role_model(
            last_coder, raw_task, "coder", coder_harness, planned_coder_key, sprint_models
        ),
        auditor_model=_task_role_model(
            last_auditor, raw_task, "auditor", auditor_harness, planned_auditor_key, sprint_models
        ),
    )


def _workers(
    sprint: Sprint,
    task: TaskView,
    runs: list[dict[str, Any]],
    usage: dict[str, dict[str, int]],
) -> list[WorkerView]:
    workers = []
    for run in runs:
        rid = str(run["run"])
        role = str(run.get("role") or "worker")
        if run["_live"]:
            job = "audit" if role == "auditor" else "code"
        elif sys.platform == "win32" and not run.get("ended"):
            job = "wait"
        else:
            job = "done" if run.get("stop") == "finished" else "fail"
        label = {"code": "coding", "audit": "reviewing"}.get(job) or _safe_describe_stop(run)
        workers.append(
            WorkerView(
                task,
                role,
                display_harness(str(run.get("harness") or "")),
                str(run.get("model") or "") or None,
                rid,
                job,
                label,
                _summarize_tokens([run], usage),
                read_children(sprint, rid),
            )
        )

    # Distinguish assignments that have not started from previously completed attempts.
    if not runs and task.lane <= 1 and task.coder != "not recorded":
        workers.append(
            WorkerView(
                task,
                "coder",
                task.coder,
                task.coder_model,
                None,
                "idle",
                "assigned",
                "",
            )
        )
    if task.auditor != "not recorded" and (
        task.lane < 3
        or task.status.label == "wait audit"
        or (task.raw_state == "auditing" and not any(w.role == "auditor" for w in workers))
    ):
        label = "next" if task.status.label == "wait audit" else "assigned"
        workers.append(
            WorkerView(
                task,
                "auditor",
                task.auditor,
                task.auditor_model,
                None,
                "idle",
                label,
                "",
            )
        )
    return workers


def _summarize_tokens(
    all_runs: list[dict[str, Any]],
    usage: dict[str, dict[str, int]],
) -> str:
    counted = [usage[str(r["run"])] for r in all_runs if str(r.get("run")) in usage]
    if not counted:
        return "tokens unavailable"
    in_tok = sum(c["in"] for c in counted)
    out_tok = sum(c["out"] for c in counted)
    return f"{in_tok} in / {out_tok} out"


def _worker_order(worker: WorkerView) -> int:
    """Keep live runs and their children ahead of queued work and history."""
    if worker.job in ("code", "audit"):
        return 0
    if worker.label == "next":
        return 1
    if worker.job == "fail":
        return 2
    if not worker.run and worker.role == "coder":
        return 3
    if worker.children:
        return 4
    return 5 if worker.run else 6


def load_board(sprint: Sprint, *, cache: UsageCache | None = None) -> BoardSnapshot:
    """Build a complete read-only board snapshot for `sprint`."""
    raw_tasks, sprint_models, warning = _safe_tasks_yaml(sprint)
    state_map = read_state(sprint)
    all_runs = _safe_runs(sprint)
    wait_seen = _safe_wait_seen(sprint)
    usage = (cache or UsageCache()).usage_for(sprint)

    activity = current_activity(sprint)
    runs_by_task: dict[str, list[dict[str, Any]]] = {}
    for run in all_runs:
        runs_by_task.setdefault(str(run.get("task")), []).append(run)
    tasks = tuple(
        _derive_task(
            sprint,
            item,
            state_map,
            runs_by_task.get(item["id"], []),
            activity[1] if activity and activity[0] == item["id"] else None,
            wait_seen,
            sprint_models,
        )
        for item in raw_tasks
    )
    workers = [
        worker
        for task in tasks
        for worker in _workers(sprint, task, runs_by_task.get(task.id, []), usage)
    ]
    workers.sort(key=_worker_order)
    hard_ids = tuple(t.id for t in tasks if t.raw_state == "hard")
    merged_count = sum(1 for t in tasks if t.raw_state == "merged")

    return BoardSnapshot(
        topic=sprint.topic,
        branch=sprint.branch,
        folder=sprint.folder,
        tasks=tasks,
        workers=tuple(workers),
        hard_ids=hard_ids,
        merged_count=merged_count,
        tokens_summary=_summarize_tokens(all_runs, usage),
        plan_approved="not recorded",
        warning=warning,
    )
