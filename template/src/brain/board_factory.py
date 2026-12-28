"""Default split view. The task map, workstations and cards share one selection."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from brain.board_data import TaskView
from brain.board_floor import agent_color, phase_color, phase_label
from brain.board_line import draw_monitor
from brain.board_screen import Screen, fit, width
from brain.board_views import FILTERS, LANES, title_lines

if TYPE_CHECKING:
    from brain.board import BoardApp

SPLIT_COLS = 110
_COLUMNS = (("Todo", "idle"), ("In progress", "audit"), ("Done", "done"))


def _card(
    s: Screen, app: BoardApp, task: TaskView, children: int, x: int, y: int, w: int, h: int
) -> None:
    selected = task.id == app.selected_id
    recent = task.column == 2 and app.stats.recent(task.id)
    bg = "focus" if selected else "recent" if recent else "card"
    for j in range(h):
        s.fill(x, y + j, w, bg)
        if selected:
            s.text(x, y + j, "▎", "accent", True)
    left = x + (2 if w >= 23 else 1)
    edge = x + w - 1
    room = edge - left
    status = fit(phase_label(task), room - 5)
    s.text(
        left, y, task.id, "accent" if selected else "dim", selected, limit=room - width(status) - 1
    )
    s.text(edge - width(status), y, status, phase_color(task))
    for i, line in enumerate(title_lines(task.goal, room, h - 2)):
        s.text(left, y + i + 1, line, "text", True)
    foot = y + h - 1
    s.text(left, foot, "●", agent_color(task.owner))
    extra = f"+{children} sub" if children else ""
    if task.group == 5 or task.status.label == "to merge":
        extra = LANES[task.lane]
    if extra and width(task.owner) + 3 + width(extra) <= room:
        s.text(edge - width(extra), foot, extra, "accent" if task.group != 5 else "fail")
    s.text(left + 2, foot, task.owner, "dim", limit=room - 2)
    s.hit.append((x, y, w, h, task))


def _kanban(s: Screen, app: BoardApp, x: int, y: int, end: int) -> None:
    w = s.cols - x
    gap = 2 if w >= 78 else 1
    pitch = 5 if end - y >= 25 else 4
    capacity = max(1, (end - y - 1) // pitch)
    children = Counter(row.worker.task.id for row in app.team if row.child)
    for i, (name, color) in enumerate(_COLUMNS):
        tasks = [t for t in app.cards if t.column == i]
        a = x + gap + (w - gap) * i // 3
        b = x + (w - gap) * (i + 1) // 3
        count = str(len(tasks))
        s.text(a, y, "●", color)
        s.text(a + 2, y, name, "text", True, limit=b - a - 3 - width(count))
        s.text(b - width(count), y, count, "dim")
        index = next((j for j, t in enumerate(tasks) if t.id == app.selected_id), -1)
        start = max(0, min(index - capacity // 3, len(tasks) - capacity))
        for row, t in enumerate(tasks[start : start + capacity]):
            _card(s, app, t, children[t.id], a, y + 2 + row * pitch, b - a, pitch - 1)


def _keys(s: Screen, app: BoardApp) -> None:
    actions = [
        ("↑↓", "task"),
        ("←→", "lane"),
        ("a", "agents"),
        ("b", "blocked"),
        ("Space", "resume" if app.frozen else "pause"),
        ("Enter", "detail"),
        ("f", "filter"),
        ("t", "theme"),
    ]
    if app.narrow:
        actions.insert(0, ("Tab", "floor" if app.kanban_only else "kanban"))
    y = s.rows - 1
    s.text(0, y - 1, "─" * s.cols, "line")
    x = 2
    for key, label in actions:
        if x + width(key) + width(label) + 2 > s.cols - 17:
            continue
        x = s.text(x, y, key, "accent", True)
        x = s.text(x, y, " " + label, "dim") + 3
    s.text(s.cols - 16, y, "? help  q quit", "dim")


def _heading(s: Screen, app: BoardApp, left: int, row: int, live: bool) -> None:
    snap = app.snapshot
    progress = f"{snap.merged_count}/{len(app.tasks)} merged"
    tag = (
        "READ-ONLY" if not live else "PAUSED" if app.frozen else "STILL" if app.paused else "● LIVE"
    )
    if left:
        right = left - 2 - width(tag)
        s.text(right, row, tag, "wait" if app.frozen else "running", True)
        title = "memflayer  /  Software factory"
        if app.narrow:
            title = "memflayer  /  " + snap.topic
            right -= width(progress) + 2
            s.text(right, row, progress, "dim")
        elif width(title) + 12 <= right:
            title += "  /  " + snap.topic
        s.text(2, row, title, "text", True, limit=right - 4)
        s.text(2, row + 1, "─" * (left - 4), "line")
    if left < s.cols:
        pos = s.text(left + 2, row, "Kanban", "text", True) + 2
        label = f"{FILTERS[app.tab]} {len(app.cards)}"
        s.hit.append((pos, row, width(label), 1, "f"))
        pos = s.text(pos, row, label, "accent" if app.tab else "dim") + 2
        end = s.cols - 2
        if not left:
            s.text(end - width(tag), row, tag, "running")
            end -= width(tag) + 2
        n = sum(t.group == 5 for t in app.tasks)
        blocked = f"Blocked {n}"
        if snap.hard_ids and end - pos > 40:
            blocked += f" · {len(snap.hard_ids)} hard"
        end -= width(blocked)
        if n:
            s.hit.append((end, row, width(blocked), 1, 0 if app.tab == 5 else 5))
        s.text(end, row, blocked, "fail" if n else "dim", True)
        if pos + width(progress) + 2 <= end:
            s.text(end - width(progress) - 2, row, progress, "dim")
        s.text(left + 2, row + 1, "─" * (s.cols - left - 4), "line")
    else:
        label = f"{FILTERS[app.tab]} {len(app.cards)}"
        s.text(2, row + 1, label, "accent" if app.tab else "dim")
        s.hit.append((2, row + 1, width(label), 1, "f"))


def draw_factory(s: Screen, app: BoardApp, live: bool) -> None:
    if app.narrow:
        left = 0 if app.kanban_only or not live else s.cols
    else:
        left = min(s.cols - 60, s.cols * 49 // 100)
    top = int(s.rows >= 30)
    end = s.rows - 2
    y = top + 2
    if left < s.cols:
        for row in range(end):
            s.fill(left, row, s.cols - left, "right")
    _heading(s, app, left, top, live)
    if app.snapshot.warning:
        s.text(2, y, "! " + app.snapshot.warning, "fail", limit=s.cols - 4)
        y += 1
    if left < s.cols:
        _kanban(s, app, left, y, end)
    if left:
        draw_monitor(s, app, left, y, end, live)
    if live:
        _keys(s, app)
    else:
        s.text(2, end, "memflayer / " + app.snapshot.topic, "dim", limit=s.cols - 4)
