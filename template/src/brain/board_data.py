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
from brain.board_figures import KEY_TO_NAME, NAMES
from brain.sprint import Sprint, SprintError, read_json, read_state, slug
from brain.status import describe_stop

_CACHE_APART = frozenset({"claude-transcript", "antigravity-transcript"})

# Strict task-ID allowlist matching brain.sprint._TASK_ID to prevent path traversal.
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9-]+$")

# Priority when a harness is referenced by multiple tasks (higher wins the top desk).
_JOB_PRIORITY: dict[str, int] = {
    "code": 50,
    "audit": 50,
    "fail": 40,
    "wait": 30,
    "done": 10,
    "idle": 0,
}


def display_harness(key: str | None) -> str:
    if not key:
        return "未记录"
    return KEY_TO_NAME.get(key.lower(), key)


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def _run_alive(run: dict[str, Any]) -> bool:
    """Windows-safe read-only liveness check: never invokes POSIX os.kill/ps on Windows."""
    if run.get("ended"):
        return False
    if sys.platform == "win32":
        return False
    return runner.alive(run)


def _safe_describe_stop(run: dict[str, Any]) -> str:
    stop = run.get("stop")
    if stop:
        return describe_stop(run)
    if sys.platform == "win32":
        return "unfinished (live check unavailable on Windows)" if not run.get("ended") else "ended"
    return describe_stop(run)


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
    job: str  # code | audit | wait | fail | idle | done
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
    owner_key: str  # lowercase harness key
    branch: str
    acceptance: tuple[str, ...]
    note: str
    last_started: float
    runs: tuple[str, ...]
    coder_reply: str | None
    gate_summary: str | None
    gate_commit: str | None
    gate_tail: tuple[str, ...]
    audit_summary: str | None
    audit_commit: str | None
    audit_lines: tuple[str, ...]
    prior_audit_lines: tuple[str, ...]

    @property
    def group(self) -> int:
        return {
            "code": 1,
            "audit": 1,
            "wait": 2,
            "fail": 2,
            "idle": 3,
            "done": 4,
        }[self.status.job]


@dataclass(frozen=True)
class DeskView:
    name: str  # "Claude", "Codex", "Cursor", "Antigravity"
    key: str  # lowercase
    task: TaskView | None
    job: str
    label: str
    extra: int  # additional active/pending tasks owned by this harness
    run_count: int
    tokens: str


@dataclass(frozen=True)
class BoardSnapshot:
    topic: str
    branch: str
    folder: Path
    tasks: tuple[TaskView, ...]
    desks: tuple[DeskView, ...]
    hard_ids: tuple[str, ...]
    merged_count: int
    tokens_summary: str
    plan_approved: str  # "未记录" until sprint-level approval is stored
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
            except (ValueError, TypeError):
                return None, None
        # Normalize cache-apart sources (Claude/Antigravity) like traces.view._inputs().
        if usage.get("source") in _CACHE_APART:
            parsed["in"] += parsed["cached"]
        return found.group(1), parsed


def _safe_tasks_yaml(sprint: Sprint) -> tuple[list[dict[str, Any]], str | None]:
    path = sprint.folder / "tasks.yaml"
    if not path.is_file():
        return [], "缺少 tasks.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as err:
        return [], f"tasks.yaml 无法解析: {err}"
    if not isinstance(data, dict):
        return [], "tasks.yaml 格式异常"
    raw_tasks = data.get("tasks") or []
    if not isinstance(raw_tasks, list):
        return [], "tasks.yaml 中 tasks 不是列表"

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
    warning = f"已忽略非法或重复任务 id: {', '.join(skipped[:3])}" if skipped else None
    return valid, warning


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
    return f"{rid} ({harness}) · {_safe_describe_stop(run)}"


def _safe_runs(sprint: Sprint) -> list[dict[str, Any]]:
    """Read `runs/*.json` tolerating corrupt files or non-numeric `started` timestamps."""
    runs_dir = sprint.folder / "runs"
    if not runs_dir.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for path in runs_dir.glob("*.json"):
        data = read_json(path)
        if isinstance(data, dict) and data.get("run"):
            found.append(data)
    return sorted(found, key=lambda r: _safe_float(r.get("started"), default=0.0))


def _safe_wait_seen(sprint: Sprint) -> set[str]:
    raw = read_json(sprint.folder / "wait.seen")
    if not isinstance(raw, list):
        return set()
    return {str(item) for item in raw if isinstance(item, str)}


def _derive_task(
    sprint: Sprint,
    raw_task: dict[str, Any],
    state_map: dict[str, Any],
    all_runs: list[dict[str, Any]],
    wait_seen: set[str],
) -> TaskView:
    tid = str(raw_task["id"])
    goal = str(raw_task.get("goal") or "").strip() or "(未填写目标)"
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

    mine = [r for r in all_runs if str(r.get("task") or "") == tid]
    coders = [r for r in mine if r.get("role") == "coder"]
    auditors = [r for r in mine if r.get("role") == "auditor"]
    last_coder = coders[-1] if coders else None
    last_auditor = auditors[-1] if auditors else None
    last_any = mine[-1] if mine else None
    last_started = _safe_float(last_any.get("started")) if last_any else 0.0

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
        str(last_any.get("harness") or planned_coder_key).lower()
        if last_any
        else planned_coder_key
    )

    gate_matches_latest_pass = (
        last_coder is not None
        and gate_data is not None
        and gate_data.get("passed") is True
        and gate_data.get("run") == last_coder.get("run")
    )

    note = ""
    owner_key = coder_harness

    if raw_state == "planned":
        status = TaskStatus("未开始", 0, "idle", "Brain 启动 coder (需计划已同意)")
        owner_key = planned_coder_key
    elif raw_state == "coding":
        if last_coder is not None and _run_alive(last_coder):
            status = TaskStatus("编码中", 0, "code", "等待编码完成")
            owner_key = coder_harness
        elif last_coder is not None and last_coder.get("ended") is None and sys.platform == "win32":
            status = TaskStatus("编码中", 0, "wait", "Windows 下无法探测进程, 请核对运行状态")
            owner_key = coder_harness
        elif last_coder is not None and last_coder.get("stop") != "finished":
            desc = _safe_describe_stop(last_coder)
            owner_key = coder_harness
            if last_coder.get("stop") == "out-of-usage":
                act = (
                    f"Brain 启动 backup ({display_harness(backup_key)})"
                    if backup_key
                    else "等待额度恢复或更换 harness"
                )
                status = TaskStatus("额度用完", 0, "fail", act)
            else:
                status = TaskStatus("编码异常", 0, "fail", "查看 coder 输出后重派或切换 backup")
            note = desc
        elif gate_matches_latest_pass:
            status = TaskStatus("待审计", 2, "wait", "Brain 启动 auditor")
            owner_key = coder_harness
        elif last_coder is not None and last_coder.get("stop") == "finished":
            status = TaskStatus("待检查", 1, "wait", "Brain 执行 wait 或 gate")
            owner_key = coder_harness
        else:
            status = TaskStatus("编码中", 0, "wait", "核对 coder 运行状态")
            owner_key = planned_coder_key
    elif raw_state == "gate-failed":
        if gate_matches_latest_pass:
            # gate.gate() records a passing rerun without resetting an existing gate-failed state.
            status = TaskStatus("待审计", 2, "wait", "Brain 启动 auditor")
            owner_key = coder_harness
            note = "重跑本地检查已通过 (tasks-state 仍为 gate-failed)"
        else:
            status = TaskStatus("检查失败", 1, "fail", "Brain 读 result, 带 --note 退回 coder")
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
            note = _last_error_line(tail) or f"本地检查失败 ({step})"
    elif raw_state == "auditing":
        if last_auditor is not None and _run_alive(last_auditor):
            status = TaskStatus("审计中", 2, "audit", "等待审计结论")
            owner_key = auditor_harness
        elif (
            last_auditor is not None
            and last_auditor.get("ended") is None
            and sys.platform == "win32"
        ):
            status = TaskStatus("审计中", 2, "wait", "Windows 下无法探测进程, 请核对运行状态")
            owner_key = auditor_harness
        elif last_auditor is not None and last_auditor.get("stop") != "finished":
            status = TaskStatus("审计异常", 2, "fail", "检查 auditor 输出或改派 harness")
            owner_key = auditor_harness
            note = _safe_describe_stop(last_auditor)
        elif (
            last_auditor is not None
            and last_auditor.get("ended") is not None
            and str(last_auditor.get("run") or "") in wait_seen
        ):
            status = TaskStatus("审计过期", 2, "fail", "重跑 gate 后重新启动 auditor")
            owner_key = auditor_harness
            note = "审计结果已因分支变化被 wait 忽略"
        else:
            status = TaskStatus("待读结论", 2, "wait", "Brain 执行 wait 读取审计结论")
            owner_key = auditor_harness
    elif raw_state == "audit-failed":
        status = TaskStatus("审计失败", 2, "fail", "Brain 读 result, 带 --note 退回 coder")
        owner_key = auditor_harness
        note = (
            _first_meaningful_line(audit_md_text, skip_verdict=True)
            or "审计未通过 (详见审计记录)"
        )
    elif raw_state == "passed":
        status = TaskStatus("待合并", 3, "wait", "Brain 执行 merge")
        owner_key = auditor_harness
    elif raw_state == "conflict":
        status = TaskStatus("合并冲突", 3, "fail", "Brain 读 result, 带 --note 退回 coder 解决冲突")
        owner_key = coder_harness
        note = "合并冲突 (冲突文件未记录)"
    elif raw_state == "hard":
        if audit_data is not None and audit_data.get("passed") is True:
            hard_step = 3
        elif last_any and last_any.get("role") == "auditor":
            hard_step = 2
        else:
            hard_step = 1
        status = TaskStatus("需介入", hard_step, "fail", "Brain 自己处理, 或交由 operator 决定")
        owner_key = any_harness
        if failures >= 2:
            note = f"已累计失败 {failures} 次 (进入 hard 原因未单独记录)"
        else:
            note = f"失败 {failures} 次 (可能是审计回复无 PASS/FAIL)"
    elif raw_state == "merged":
        status = TaskStatus("已合并", 4, "done", "已合入 sprint 分支")
        owner_key = coder_harness
    else:
        status = TaskStatus(raw_state, 0, "wait", "核对任务状态")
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
        step_name = str(gate_data.get("step") or "未记录")
        verdict_txt = (
            "通过" if passed_flag is True else ("失败" if passed_flag is False else "未记录")
        )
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
            a_state = "已结束 (hard)"
        elif receipt_run_id and receipt_run_id in wait_seen:
            a_state = "已忽略 (过期)"
        else:
            a_state = "进行中 / 待 wait"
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
        owner_key=owner_key,
        branch=sprint.task_branch(tid),
        acceptance=acceptance,
        note=note,
        last_started=last_started,
        runs=tuple(_format_run_line(r) for r in mine),
        coder_reply=coder_reply,
        gate_summary=gate_summary,
        gate_commit=gate_commit,
        gate_tail=gate_tail,
        audit_summary=audit_summary,
        audit_commit=audit_commit,
        audit_lines=audit_lines,
        prior_audit_lines=prior_audit_lines,
    )


def _format_tokens(
    harness_runs: list[dict[str, Any]],
    usage: dict[str, dict[str, int]],
) -> str:
    counted = [usage[str(r["run"])] for r in harness_runs if str(r.get("run")) in usage]
    if not counted:
        return "tokens unavailable"
    in_tok = sum(c["in"] for c in counted)
    cached = sum(c["cached"] for c in counted)
    out_tok = sum(c["out"] for c in counted)
    if cached:
        return f"{in_tok} in (+{cached} cached), {out_tok} out"
    return f"{in_tok} in, {out_tok} out"


def _build_desks(
    tasks: tuple[TaskView, ...],
    all_runs: list[dict[str, Any]],
    usage: dict[str, dict[str, int]],
) -> tuple[DeskView, ...]:
    all_merged = bool(tasks) and all(t.raw_state == "merged" for t in tasks)
    runs_by_harness: dict[str, list[dict[str, Any]]] = {}
    for run in all_runs:
        key = str(run.get("harness") or "").lower()
        runs_by_harness.setdefault(key, []).append(run)

    desks: list[DeskView] = []
    for name in NAMES:
        key = name.lower()
        owned = [t for t in tasks if t.owner_key == key]
        active_owned = [t for t in owned if t.status.job in ("code", "audit", "fail", "wait")]
        done_owned = [t for t in owned if t.status.job == "done"] if all_merged else []
        candidates = active_owned if active_owned else done_owned

        chosen: TaskView | None = None
        if candidates:
            chosen = max(
                candidates,
                key=lambda t: (_JOB_PRIORITY[t.status.job], t.last_started, t.id),
            )
        h_runs = runs_by_harness.get(key, [])
        tok_text = _format_tokens(h_runs, usage) if h_runs else "tokens unavailable"
        extra = max(0, len(active_owned) - 1) if chosen in active_owned else 0
        desks.append(
            DeskView(
                name=name,
                key=key,
                task=chosen,
                job=chosen.status.job if chosen else "idle",
                label=chosen.status.label if chosen else "空闲",
                extra=extra,
                run_count=len(h_runs),
                tokens=tok_text,
            )
        )
    return tuple(desks)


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


def load_board(sprint: Sprint, *, cache: UsageCache | None = None) -> BoardSnapshot:
    """Build a complete read-only board snapshot for `sprint`."""
    raw_tasks, warning = _safe_tasks_yaml(sprint)
    state_map = read_state(sprint)
    all_runs = _safe_runs(sprint)
    wait_seen = _safe_wait_seen(sprint)
    usage = (cache or UsageCache()).usage_for(sprint)

    tasks = tuple(_derive_task(sprint, item, state_map, all_runs, wait_seen) for item in raw_tasks)
    desks = _build_desks(tasks, all_runs, usage)
    hard_ids = tuple(t.id for t in tasks if t.raw_state == "hard")
    merged_count = sum(1 for t in tasks if t.raw_state == "merged")

    return BoardSnapshot(
        topic=sprint.topic,
        branch=sprint.branch,
        folder=sprint.folder,
        tasks=tasks,
        desks=desks,
        hard_ids=hard_ids,
        merged_count=merged_count,
        tokens_summary=_summarize_tokens(all_runs, usage),
        plan_approved="未记录",
        warning=warning,
    )
