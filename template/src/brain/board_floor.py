"""Pixel workstations follow actual task ownership, including retries and local operations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from brain.board_data import TaskView
from brain.board_figures import portrait
from brain.board_screen import Screen, fit, palette_color, width
from brain.board_stage import BODIES, STAGE_H, STAGE_W, Grid, stage
from brain.board_views import child_status

if TYPE_CHECKING:
    from brain.board import BoardApp


def phase_label(task: TaskView) -> str:
    """Keep a stage waiting for dispatch distinct from an executing worker."""
    status = task.status
    if status.job == "fail":
        return "Blocked"
    if status.job == "wait":
        return {
            "wait gate": "Wait gate",
            "wait audit": "Wait review",
            "wait read": "Wait verdict",
            "to merge": "Ready",
        }.get(status.label, "Waiting")
    return "Review" if status.job == "audit" else status.label.capitalize()


def phase_color(task: TaskView) -> str:
    return "merge" if task.status.job == "running" and task.status.step == 3 else task.status.job


def agent_color(owner: str) -> str:
    return owner.lower() if owner in BODIES else "dim"


def _stations(cards: list[TaskView], selected: TaskView, count: int) -> list[TaskView]:
    """Choose contrasting assignments when possible. The same CLI can occupy many stations."""
    picks = [selected]
    others = [t for t in cards if t.id != selected.id and t.group in (1, 2, 5)]
    while others and len(picks) < count:
        owners = {p.owner for p in picks}
        jobs = {p.status.job for p in picks}
        task = min(
            others,
            key=lambda t: (
                t.owner in owners,
                t.status.job in jobs,
                t.status.job not in ("code", "audit"),
                t.status.job != "fail",
                t.group,
            ),
        )
        picks.append(task)
        others.remove(task)
    return picks


def _robot(frame: int, color: str, large: bool) -> Grid:
    """Fallback for local gate/merge and harnesses without their own artwork."""
    inks = {"o": color, "w": "d5e2f8", "g": "65748a", "b": "1b2332", "e": "87e0ff"}
    rows = (
        "......o......",
        "......g......",
        "..ggggggggg..",
        ".gwwwwwwwwwg.",
        "ogbbbbbbbbbgo",
        "ogbbeebbeebgo" if frame % 32 else "ogbbbbbbbbbgo",
        ".gbbbbbbbbbg.",
        "..ggggggggg..",
        "...g.ooo.g...",
        ".ogggggggggo.",
    )
    scale = 2 if large else 1
    return [
        [inks.get(ch) for ch in row for _ in range(scale)] for row in rows for _ in range(scale)
    ]


def draw_assignments(
    s: Screen, app: BoardApp, task: TaskView, x: int, y: int, w: int, h: int
) -> None:
    """Show the selected task's actual coder, reviewer and reported child assignments."""
    if h < 1:
        return
    children = [r for r in app.team if r.child and r.worker.task.id == task.id]
    compact = h <= 1 + len(children)
    heading = f"{task.id}  {task.goal}"
    reviewer = "Review " + fit(task.auditor, w // 3)
    limit = w
    if compact:
        limit -= width(reviewer) + 2
        s.text(x + limit + 2, y, reviewer, "dim")
    s.text(x, y, heading, "text", True, limit=limit)
    end = y + h
    y += 1
    if not compact:
        label = phase_label(task).lower() if task.status.job == "wait" else task.status.label
        left = w - width(label) - 2
        coder = "Code " + fit(task.coder, left // 2 - 6)
        pos = s.text(x, y, coder, "dim")
        s.text(pos, y, "  " + reviewer, "dim", limit=x + left - pos)
        s.text(x + left + 2, y, label, phase_color(task))
        y += 1
    for row in children[: end - y]:
        child = row.child
        assert child is not None
        worker = row.worker
        status = fit(child_status(worker, child), min(w // 4, 13))
        prefix = "└─ " if child is worker.children[-1] else "├─ "
        if worker.job not in ("code", "audit") or worker.name != task.owner:
            prefix = fit(worker.name, w // 5) + " / "
        pos = s.text(x, y, prefix, "faint")
        pos = s.text(pos, y, child.name, "accent", True, limit=w // 4)
        right = x + w - width(status)
        s.text(pos + 2, y, child.goal, "dim", limit=right - pos - 3)
        color = {"running": "running", "failed": "fail", "completed": "done"}.get(status, "dim")
        s.text(right, y, status, color)
        s.hit.append((x, y, w, 1, row))
        y += 1
    if y < end:
        msg = task.note or task.status.action
        s.text(x, y, msg, "fail" if task.status.job == "fail" else "faint", limit=w)


def draw_floor(s: Screen, app: BoardApp, x: int, y: int, w: int, h: int) -> None:
    task = app.selected
    if task is None or h < 1:
        return
    if h < 10 or w < 20:
        draw_assignments(s, app, task, x, y, w, h)
        return
    large = h >= 18 and w >= 2 * STAGE_W
    size, height = (STAGE_W, STAGE_H // 2) if large else (20, 5)
    picks = _stations(app.cards, task, w // size)
    s.text(x, y, "Agent floor", "text", True)
    total = sum(t.group in (1, 2, 5) for t in app.cards)
    if task.group in (1, 2, 5):
        label = f"showing {len(picks)} of {total}"
    else:
        label = f"selected + {len(picks) - 1} in progress" if len(picks) > 1 else "selected task"
    s.text(x + w - width(label), y, label, "dim")
    baseline = y + 1 + height
    for i, t in enumerate(picks):
        center = x + (2 * i + 1) * w // (2 * len(picks))
        color = phase_color(t)
        ink = palette_color(s.p, color)
        if t.owner in BODIES and t.status.job != "running":
            draw = stage if large else portrait
            pic = draw(t.owner, t.status.job, app.frame, ink, s.p)
        else:
            pic = _robot(app.frame, ink, large)
        s.pixels(center - len(pic[0]) // 2, baseline - len(pic) // 2, pic)
        title = fit(("> " if not i else "") + t.owner, size - 1)
        s.center(center, baseline, title, agent_color(t.owner), True)
        status = phase_label(t)
        ident = fit(t.id, size - width(status) - 4)
        s.center(center, baseline + 1, f"{ident} · {status}", color)
        s.hit.append((center - size // 2, y + 1, size, height + 2, t))
    s.text(x, baseline + 2, "─" * w, "line")
    draw_assignments(s, app, task, x, baseline + 3, w, h - height - 4)
