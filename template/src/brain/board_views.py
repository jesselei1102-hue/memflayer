"""Worker assignments and shared controls for the terminal board."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from brain.board_children import ChildView
from brain.board_data import BoardSnapshot, TaskView, WorkerView
from brain.board_screen import Screen, fit, sanitize, width, wrap

if TYPE_CHECKING:
    from brain.board import BoardApp

MARK = {
    "code": "●",
    "audit": "●",
    "running": "●",
    "wait": "◷",
    "fail": "\u00d7",
    "idle": "○",
    "done": "✓",
}
FILTERS = ("All", "Active", "Waiting", "Planned", "Merged", "Blocked")
LANES = ("Planned", "Coding", "Gate", "Review", "Merge", "Merged")


def steps(task: TaskView) -> tuple[tuple[str, str], ...]:
    return (
        ("Code", task.coder),
        ("Gate", "Local gate"),
        ("Review", task.auditor),
        ("Merge", "Brain"),
    )


def child_status(worker: WorkerView, child: ChildView) -> str:
    if child.status == "running" and worker.job not in ("code", "audit"):
        return "unknown"
    return child.status


@dataclass(frozen=True)
class AgentRow:
    worker: WorkerView
    child: ChildView | None = None

    @property
    def key(self) -> tuple[str, str, str | None, str | None]:
        w = self.worker
        return (w.task.id, w.role, w.run, self.child.id if self.child else None)


def agent_rows(snap: BoardSnapshot, tab: int) -> list[AgentRow]:
    rows: list[AgentRow] = []
    for w in snap.workers:
        if tab in (0, w.task.group):
            rows.append(AgentRow(w))
            rows.extend(AgentRow(w, child) for child in w.children)
    return rows


def draw_header(s: Screen, app: BoardApp, pad: int, live: bool) -> int:
    snap = app.snapshot
    roomy = s.rows >= 30
    y = int(roomy)
    x = pad
    if roomy and live:
        logo = (".....", ".###.", "#.#.#", "#####", "#.#.#", ".....")
        s.pixels(x, 0, [[s.p["accent"] if c == "#" else None for c in ln] for ln in logo])
        x += 7
    x = s.text(x, y, "memflayer", "text", True)
    if s.cols >= 80:
        x = s.text(x, y, " / Software factory", "dim")
    tag = "LIVE" if live else "READ-ONLY"
    if app.frozen and live:
        tag = "PAUSED"
    elif app.paused and live:
        tag = "STILL"
    right = s.cols - pad - width(tag)
    s.text(right, y, tag, "accent" if live else "faint", True)
    total = len(snap.tasks)
    progress = f"{snap.merged_count}/{total} merged"
    right -= width(progress) + 3
    s.text(right, y, progress, "text", True)
    if total and s.cols >= 100:
        n = min(total, 12)
        filled = n * snap.merged_count // total
        right -= n + 2
        s.text(right, y, "━" * filled, "accent")
        s.text(right + filled, y, "━" * (n - filled), "edge")
    s.text(x + 3, y, snap.topic, "dim", limit=right - x - 5)
    y += 2 if roomy else 1
    if not app.detail and not app.help:
        view = "Agents" if app.agents else "Kanban"
        filters = [
            (i, f"{name} {n}")
            for i, name in enumerate(FILTERS)
            if (n := sum(i in (0, t.group) for t in app.tasks)) or not i
        ]
        gap = 3 if s.cols >= 90 else 1
        space = s.cols - 2 * pad - sum(width(label) + gap for _, label in filters)
        x = pad
        if space < 0:
            filters = [(i, label if i == app.tab else label.split()[0]) for i, label in filters]
        if space >= width(view) + 2:
            x = s.text(pad, y, view, "text", True) + 3
        for i, label in filters:
            active = app.tab == i
            color = "accent" if active else "dim"
            if i == 5:
                if snap.hard_ids and space >= 24:
                    label += f" · {len(snap.hard_ids)} hard"
                x = max(x, s.cols - pad - width(label))
                color = "accent" if active else "fail"
            s.hit.append((x, y, width(label), 1, i))
            x = s.text(x, y, label, color, active or i == 5) + gap
        y += 1
        if snap.warning:
            s.text(pad, y, f"! {snap.warning}", "fail", limit=s.cols - 2 * pad)
            y += 1
    if roomy:
        y += 1
    return y


def draw_keys(s: Screen, app: BoardApp, pad: int) -> int:
    y = s.rows - (2 if s.rows >= 32 else 1)
    if app.help:
        actions = ["Esc back"]
    elif app.detail:
        actions = ["↑↓ scroll", "Enter back"]
    else:
        actions = ["↑↓ agent", "a board"] if app.agents else ["↑↓ task", "←→ lane", "a agents"]
        actions += ["Enter detail", "Tab filter"]
    if s.cols >= 90:
        actions += ["r reload", "t theme"]
    if s.cols >= 112:
        actions += ["p play" if app.paused else "p pause"]
    if not app.help:
        actions.append("? help")
    actions.append("q quit")
    gap = min(4, max(1, (s.cols - 2 * pad - sum(map(width, actions))) // (len(actions) - 1)))
    x = pad
    for action in actions:
        key, label = action.split()
        x = s.text(x, y, key, "text", True)
        x = s.text(x, y, " " + label, "dim") + gap
    if y >= 26:
        s.text(pad, y - 1, "─" * (s.cols - 2 * pad), "line")
        return y - 1
    return y


def _offset(index: int, length: int, room: int) -> int:
    return max(0, min(index - room // 2, length - room))


def title_lines(text: str, w: int, lines: int) -> list[str]:
    """Keep whole words on a card when possible. CJK and long words break by cell."""
    rest = " ".join(sanitize(text).split())
    result: list[str] = []
    while width(rest) > w and len(result) < lines - 1:
        chunk = wrap(rest, w)[0]
        split = chunk.rfind(" ")
        if split > 0 and rest[len(chunk) : len(chunk) + 1] != " ":
            chunk = chunk[:split]
        result.append(chunk)
        rest = rest[len(chunk) :].lstrip()
    return [*result, fit(rest, w)]


def _tree(s: Screen, app: BoardApp, x: int, y: int, w: int, h: int) -> None:
    team = app.team
    room = h - 2
    start = _offset(app.agent_index, len(team), room)
    children = sum(r.child is not None for r in team)
    end = min(len(team), start + room)
    count = f"{start + 1}-{end}/{len(team)}" if len(team) > room else str(len(team))
    title = f"Brain  ·  {children} subagents"
    if w >= 58:
        title = f"Brain  ·  {len(team) - children} assignments  ·  {children} subagents"
    if w >= 75:
        title = title.replace("Brain", "Brain / coordinator")
    s.text(x, y, title, "dim", limit=w - width(count) - 2)
    s.text(x + w - width(count), y, count, "faint")
    if not team:
        s.text(x, y + 2, "No assignments recorded", "dim", limit=w)
        return
    state_w = 15
    state_x = x + w - state_w
    task_w = 11 if w >= 90 else 6
    role_w = 12 if w >= 80 else 9
    who_w = min(25, w // 4)
    role_x = x + who_w
    task_x = role_x + role_w
    run_w = 21 if w >= 98 else 0
    run_x = task_x + task_w
    goal_x = run_x + run_w
    if run_w:
        s.text(run_x, y + 1, "Worker run", "faint")
    for pos, name in (
        (x + 2, "Agent"),
        (role_x, "Role"),
        (task_x, "Task"),
        (goal_x, "Assignment"),
        (state_x, "Run status"),
    ):
        s.text(pos, y + 1, name, "faint")
    for i in range(start, end):
        item = team[i]
        worker, child = item.worker, item.child
        row = y + 2 + i - start
        active = i == app.agent_index and worker.task.id == app.selected_id
        if active:
            s.fill(x, row, w, "focus")
        if child:
            prefix = "│ └─ " if child is worker.children[-1] else "│ ├─ "
            name = child.name
            role = "subagent"
            goal = child.goal or "No assignment recorded"
            label = child_status(worker, child)
            job = {
                "running": "running",
                "failed": "fail",
                "completed": "done",
                "ended": "idle",
                "unknown": "wait",
            }.get(label, "idle")
        else:
            prefix = "└─ " if i == len(team) - 1 else "├─ "
            name = worker.name
            role = "reviewer" if worker.role == "auditor" else worker.role
            goal = worker.task.goal
            label, job = worker.label, worker.job
        nx = s.text(x, row, prefix, "edge")
        s.text(nx, row, name, "accent" if active else "text", active, limit=role_x - nx - 1)
        s.text(role_x, row, role, "dim", limit=task_x - role_x - 1)
        s.text(task_x, row, worker.task.id, "dim", limit=min(task_w, state_x - task_x) - 1)
        if run_w:
            s.text(run_x, row, worker.run or "—", "dim", limit=run_w - 1)
        if goal_x + 10 < state_x:
            s.text(goal_x, row, goal, "dim", limit=state_x - goal_x - 1)
        s.text(state_x, row, f"{MARK[job]} {label}", job, limit=state_w)
        s.hit.append((x, row, w, 1, item))


def draw_agents(s: Screen, app: BoardApp, pad: int, y: int, end: int) -> None:
    w = s.cols - 2 * pad
    bottom = end - 6
    _tree(s, app, pad, y, w, bottom - y)
    if not app.team:
        return
    selected = app.team[app.agent_index]
    worker, child = selected.worker, selected.child
    s.text(pad, bottom, "─" * w, "line")
    role = f"{worker.role} · {worker.name}"
    if worker.model:
        role += f" / {worker.model}"
    run = worker.run or "no run yet"
    task_status = worker.task.status
    title = f"{worker.task.id}  {worker.task.goal}"
    stage_label = LANES[worker.task.lane]
    if stage_label.lower() != task_status.label:
        stage_label += f" · {task_status.label}"
    s.text(pad, bottom + 1, title, "text", True, limit=w - 2 - width(stage_label))
    s.text(pad + w - width(stage_label), bottom + 1, stage_label, task_status.job, True)
    s.text(pad, bottom + 2, f"{role}  ·  {run}  ·  {worker.label}", "dim", limit=w)
    if child:
        status = child_status(worker, child)
        s.text(pad, bottom + 3, f"↳ {child.name} · {status} · {child.id}", "audit", True, limit=w)
        for i, ln in enumerate(title_lines(child.goal or "No assignment recorded", w - 3, 2)):
            s.text(pad + 3, bottom + 4 + i, ln, "text")
    else:
        if worker.tokens:
            s.text(pad, bottom + 3, worker.tokens, "dim", limit=w)
        total = len(worker.children)
        msg = f"{total} subagents" if total else "No subagents reported"
        s.text(pad, bottom + 4, msg, "faint")
