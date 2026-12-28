"""Sprint-wide measurements for the terminal factory. No polling from the renderer."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from brain.board_floor import draw_assignments, draw_floor
from brain.board_screen import Screen, width

if TYPE_CHECKING:
    from brain.board import BoardApp

_BARS = " ▁▂▃▄▅▆▇█"
_STAGES = (
    ("Coding", "code"),
    ("Gate", "running"),
    ("Review", "audit"),
    ("Merge", "merge"),
    ("Blocked", "fail"),
)


def _metrics(s: Screen, app: BoardApp, y: int, w: int) -> None:
    history = list(app.stats.history)[-min(26, w // 3 - 3) :]
    for i, name in enumerate(("In progress", "Subagents", "Merged")):
        left, edge = 2 + i * (w + 1) // 3, 1 + (i + 1) * (w + 1) // 3
        for j in range(4):
            s.fill(left, y + j, edge - left, "tile")
        s.text(left + 1, y, name, "dim")
        values = [entry[i] for entry in history]
        s.text(left + 1, y + 1, str(values[-1]), "text", True)
        if len(values) > 1:
            low, high = min(values), max(values)
            series = "".join(_BARS[1 + round(6 * (v - low) / max(1, high - low))] for v in values)
            s.text(left + 1, y + 3, series, "spark")


def _map(s: Screen, app: BoardApp, y: int, w: int, h: int) -> None:
    """Stable sprint order. For oversized sprints, page around the selected task."""
    tasks = app.tasks
    count = len(tasks)
    selected = next((i for i, t in enumerate(tasks) if t.id == app.selected_id), 0)
    start = (selected // (w * h)) * w * h
    entries = tasks[start : start + w * h]
    label = (
        f"{count} tasks"
        if count == len(entries)
        else f"{start + 1}-{start + len(entries)} / {count}"
    )
    s.text(2, y, "Task map", "text", True)
    s.text(2 + w - width(label), y, label, "dim")
    across = max(min(len(entries), w // 3), (len(entries) + h - 1) // h)
    for i, t in enumerate(entries):
        row, col = divmod(i, across)
        x = 2 + round(col * (w - 1) / max(1, across - 1))
        color = ("line", "code", "running", "audit", "merge", "grid")[t.lane]
        if t.group == 5:
            color = "fail"
        active = t.id == app.selected_id
        s.text(x, y + 1 + row, "◆" if active else "■", "text" if active else color)
        s.hit.append((x, y + 1 + row, 1, 1, t))
    counts = Counter(4 if t.group == 5 else t.lane - 1 for t in tasks if t.column == 1)
    labels = [f"{name} {counts[i]}" for i, (name, _) in enumerate(_STAGES)]
    needed = sum(map(width, labels)) + len(labels) - 1
    if needed > w:
        labels = [f"{name[:3]} {counts[i]}" for i, (name, _) in enumerate(_STAGES)]
    elif needed + 14 <= w:
        labels = ["■ " + label for label in labels]
    gap = 2 if w >= 63 else 1
    x = 2
    for label, (_, color) in zip(labels, _STAGES, strict=True):
        x = s.text(x, y + h + 1, label, color, limit=2 + w - x) + gap


def _merges(s: Screen, app: BoardApp, y: int, w: int, h: int) -> None:
    values = app.stats.bins(min(w, 60))
    peak = max(values)
    s.text(2, y, "Merge activity", "text", True)
    label = f"{sum(values)} observed · 3 min"
    s.text(2 + w - width(label), y, label, "dim")
    if not peak:
        s.text(2, y + (h + 1) // 2, "Watching for new merges…", "faint")
    else:
        for i, value in enumerate(values):
            x = 2 + round(i * (w - 1) / (len(values) - 1))
            n = round(8 * h * value / peak)
            for j in range(h):
                if n <= 0:
                    break
                s.text(x, y + h - j, _BARS[min(8, n)], "spark" if i < len(values) - 1 else "accent")
                n -= 8
    s.text(2, y + h + 1, "-3m", "faint")
    s.center(2 + w // 2, y + h + 1, "-90s", "faint")
    s.text(2 + w - 3, y + h + 1, "now", "faint")


def draw_monitor(s: Screen, app: BoardApp, panel: int, y: int, end: int, live: bool) -> None:
    """Reserve enough space for the figures and children before sizing the charts."""
    w = panel - 4
    if end - y >= 23:
        _metrics(s, app, y, w)
        y += 5
    if end - y >= 16:
        max_rows = min(7, max(2, (end - y - 12) // 4))
        rows = min(max_rows, (len(app.tasks) + w // 3 - 1) // (w // 3))
        _map(s, app, y, w, rows)
        y += rows + 3
    if live:
        reserve = 19 if w >= 56 and end - y >= 18 else 13
        bars = min(6, end - y - reserve - 3)
        if bars >= 1:
            _merges(s, app, y, w, bars)
            y += bars + 3
        draw_floor(s, app, 2, y, w, end - y)
    elif app.selected:
        draw_assignments(s, app, app.selected, 2, y, w, end - y)
