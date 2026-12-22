"""wait, status, result, stop: how the brain follows its workers.

The brain never reads a worker's transcript. It reads run files, gate results and audits,
which are short. `wait` is where things happen: a coder that finished gets its gate, an
auditor's first line becomes the task's verdict.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import yaml

from brain import runner
from brain.gate import gate
from brain.sprint import (
    Sprint,
    SprintError,
    add_failure,
    exclusive,
    find_task,
    load_tasks,
    read_json,
    set_state,
    task_state,
    write_json,
)
from brain.start import task_head


def _seen_path(sprint: Sprint) -> Path:
    return sprint.folder / "wait.seen"


def describe_stop(run: dict[str, Any]) -> str:
    stop = run.get("stop")
    if stop == "out-of-usage":
        reset = run.get("reset")
        return f"out of usage, resets in {reset}" if reset else "out of usage"
    if stop == "failed":
        return f"failed (exit {run.get('exit')})"
    if stop == "timed-out":
        return "timed out"
    return str(stop or ("working" if runner.alive(run) else "lost (no end recorded)"))


_VERDICT = re.compile(r"^[\s*#`_]*(PASS|FAIL)[\s*`_.:]*$")
_GLUED = re.compile(r"[.!?]\**(PASS|FAIL)\**$")


def verdict(reply: str) -> str | None:
    """PASS or FAIL from the reply's first non-empty line; None when it is neither.

    The line is the verdict alone, or ends with it right after a sentence: Cursor's JSON
    result joins the agent's opening remark to the verdict ("…artifacts.PASS").
    """
    first = next((line for line in reply.splitlines() if line.strip()), "")
    found = _VERDICT.match(first) or _GLUED.search(first)
    return found.group(1) if found else None


def _worker_label(run: dict[str, Any]) -> str:
    harness = str(run.get("harness") or "")
    model = str(run.get("model") or "").strip()
    return f"{harness}/{model}" if model else harness


@exclusive
def _act(sprint: Sprint, run: dict[str, Any]) -> list[str]:
    seen = set(read_json(_seen_path(sprint)) or [])
    if run["run"] in seen:
        return []
    # Claim inside the same target lock as the action, including concurrent wait commands.
    write_json(_seen_path(sprint), sorted(seen | {run["run"]}))
    task_id, role = str(run.get("task")), str(run.get("role"))
    lines = [f"{run['run']} ({_worker_label(run)}): {describe_stop(run)}"]
    try:
        task = find_task(sprint, task_id)
    except SprintError:
        return lines
    if run.get("stop") == "out-of-usage" and task.get("backup"):
        backup = f"./mem brain start {task_id} --role {role} --harness {task['backup']}"
        lines.append(f"  backup: `{backup}`")
    if run.get("stop") != "finished":
        return lines
    if role == "coder":
        checked = read_json(sprint.folder / "gate" / f"{task_id}.json")
        if isinstance(checked, dict) and checked.get("run") == run["run"]:
            return [*lines, f"gate {task_id}: already processed"]
        result = gate(sprint, task_id, folder=Path(str(run["folder"])), run_id=run["run"])
        if result.passed:
            lines.append(
                f"gate {task_id}: passed; next: `./mem brain start {task_id} --role auditor`"
            )
        else:
            lines.append(f"gate {task_id}: FAILED at {result.step} "
                         f"({task_state(sprint, task_id).get('failures')} failures)")
            lines.append("  " + "\n  ".join(result.output_tail.splitlines()[-15:]))
    elif role == "auditor":
        path = sprint.folder / "audits" / f"{task_id}.json"
        receipt = read_json(path)
        checked = read_json(sprint.folder / "gate" / f"{task_id}.json")
        if (not isinstance(receipt, dict) or receipt.get("run") != run["run"]
                or not isinstance(checked, dict) or not checked.get("passed")
                or not receipt.get("commit") or receipt["commit"] != checked.get("commit")
                or receipt["commit"] != task_head(sprint, task_id)):
            return [*lines, f"audit {task_id}: stale result ignored; gate and audit again"]
        reply = str(run.get("reply") or "")
        (sprint.folder / "audits").mkdir(parents=True, exist_ok=True)
        (sprint.folder / "audits" / f"{task_id}.md").write_text(reply + "\n", encoding="utf-8")
        found = verdict(reply)
        if found == "PASS":
            write_json(path, {**receipt, "passed": True})
            set_state(sprint, task_id, "passed")
            lines.append(f"audit {task_id}: PASS; next: `./mem brain merge {task_id}`")
        elif found == "FAIL":
            set_state(sprint, task_id, "audit-failed")
            count = add_failure(sprint, task_id)
            lines.append(
                f"audit {task_id}: FAIL ({count} failures); reasons in audits/{task_id}.md"
            )
        else:
            set_state(sprint, task_id, "hard", force=True)
            lines.append(f"audit {task_id}: no PASS or FAIL line; now a hard case for the brain")
    return lines


def wait(sprint: Sprint, *, timeout_s: float = 240, poll_s: float = 5) -> list[str]:
    """Wait until a run ends that no wait reported yet, act on it, and say what happened."""
    end = time.time() + timeout_s
    while True:
        found = runner.runs(sprint)
        seen = set(read_json(_seen_path(sprint)) or [])
        new = [r for r in found if r.get("ended") and r.get("run") not in seen]
        if new:
            lines: list[str] = []
            for run in new:
                try:
                    lines += _act(sprint, run)
                except Exception as error:  # a broken git or gate must not lose the others
                    lines.append(f"{run['run']}: could not act on its end: {error}; "
                                 f"run `./mem brain gate {run.get('task')}` or look yourself")
            return lines
        live = [str(r["run"]) for r in found if runner.alive(r)]
        if not live:
            return ["nothing running"]
        if time.time() >= end:
            return [f"still working: {', '.join(live)}"]
        time.sleep(poll_s)


def _usage(sprint: Sprint) -> dict[str, dict[str, int]]:
    """Tokens per run id, summed from the Traces whose task carries that run's marker."""
    totals: dict[str, dict[str, int]] = {}
    marker = re.compile(
        rf'<agent-message from="brain" sprint="{re.escape(sprint.topic)}" run="([^"]+)">'
    )
    for path in (sprint.workspace / "memory" / "traces").glob("*.yaml"):
        try:
            trace = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        asked, usage = str(trace.get("task_as_asked") or ""), trace.get("usage") or {}
        found = marker.search(asked)
        if not found or not isinstance(usage, dict):
            continue
        entry = totals.setdefault(found.group(1), {"in": 0, "cached": 0, "out": 0})
        entry["in"] += int(usage.get("input_tokens") or 0)
        entry["cached"] += int(usage.get("cached_input_tokens") or 0)
        entry["out"] += int(usage.get("output_tokens") or 0)
    return totals


def status(sprint: Sprint) -> str:
    out = [f"sprint {sprint.topic}: branch {sprint.branch}, folder {sprint.folder}"]
    all_runs = runner.runs(sprint)
    for task in load_tasks(sprint)["tasks"]:
        tid = str(task["id"])
        state = task_state(sprint, tid)
        mine = [r for r in all_runs if r.get("task") == tid]
        line = f"{tid:<10} {state.get('state'):<13} failures {state.get('failures', 0)}"
        if mine:
            last = mine[-1]
            line += f"  last: {last['run']} ({_worker_label(last)}) {describe_stop(last)}"
            if last.get("stop") == "out-of-usage" and task.get("backup"):
                line += f"; backup: {task['backup']}"
        out.append(line)
    usage = _usage(sprint)
    by_harness: dict[str, list[dict[str, Any]]] = {}
    for run in all_runs:
        by_harness.setdefault(str(run.get("harness")), []).append(run)
    if by_harness:
        out.append("")
    for harness, done in sorted(by_harness.items()):
        counted = [usage[str(r["run"])] for r in done if str(r["run"]) in usage]
        if counted:
            tokens = (f"{sum(c['in'] for c in counted)} in (+{sum(c['cached'] for c in counted)} "
                      f"cached), {sum(c['out'] for c in counted)} out")
        else:
            tokens = "tokens unavailable (no Trace carries usage for these runs)"
        out.append(f"{harness:<12} {len(done)} run{'s' if len(done) != 1 else ''}  {tokens}")
    return "\n".join(out) + "\n"


def result(sprint: Sprint, task_id: str) -> str:
    find_task(sprint, task_id)
    out = []
    coders = [
        r for r in runner.runs(sprint) if r.get("task") == task_id and r.get("role") == "coder"
    ]
    if coders:
        last = coders[-1]
        out += [f"## coder {last['run']} ({_worker_label(last)}): {describe_stop(last)}",
                str(last.get("reply") or "(no reply)")]
    checked = read_json(sprint.folder / "gate" / f"{task_id}.json")
    if isinstance(checked, dict):
        verdict = "passed" if checked.get("passed") else f"FAILED at {checked.get('step')}"
        out += [f"## gate: {verdict}",
                "\n".join(str(checked.get("output_tail") or "").splitlines()[-20:])]
    audit = sprint.folder / "audits" / f"{task_id}.md"
    if audit.is_file():
        out += ["## audit", audit.read_text(encoding="utf-8").strip()]
    return "\n".join(out or [f"task {task_id} has no runs yet"]) + "\n"


def stop(sprint: Sprint, task_id: str | None = None) -> list[str]:
    """Stop the live runs of one task, or of the whole sprint. Returns the runs stopped."""
    stopped = []
    for run in runner.runs(sprint):
        if (
            runner.alive(run)
            and (task_id is None or run.get("task") == task_id)
            and runner.stop_run(sprint, str(run["run"]))
        ):
                stopped.append(str(run["run"]))
    return stopped
