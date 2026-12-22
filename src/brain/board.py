"""Interactive read-only terminal board for brain mode (`./mem brain board`).

Preserves the four-desk terminal design: four animated pixel harness desks on top,
a clean filterable task list and vertical four-step pipeline below, and an expandable
scrollable evidence view. Strictly read-only: never writes files or runs brain actions.
"""

from __future__ import annotations

import os
import re
import select
import sys
import time
from collections.abc import Callable

from brain.board_data import BoardSnapshot, TaskView, UsageCache, load_board
from brain.board_figures import portrait
from brain.board_screen import Screen, fit, palette_color, width, wrap
from brain.board_stage import STAGE_H, STAGE_W, landscape, stage
from brain.sprint import Sprint

MARK: dict[str, str] = {
    "code": "●",
    "audit": "●",
    "wait": "◷",
    "fail": "\u00d7",
    "idle": "○",
    "done": "✓",
}
FILTERS: tuple[str, ...] = ("All", "Active", "Pending", "Planned", "Merged")
_ANIM_TICK_S = 0.125


class BoardApp:
    def __init__(
        self,
        snapshot: BoardSnapshot,
        *,
        loader: Callable[[], BoardSnapshot] | None = None,
        light: bool = False,
        paused: bool = False,
        refresh_s: float = 2.0,
    ) -> None:
        self.snapshot = snapshot
        self._loader = loader
        self.light = light
        self.paused = paused
        self.refresh_s = max(0.5, refresh_s)
        self.detail = False
        self.help = False
        self.frame = 0
        self.tab = 0
        self.detail_scroll = 0
        self.selected_id: str | None = snapshot.tasks[0].id if snapshot.tasks else None
        self.running = True
        self.last_refresh = time.monotonic()

    @property
    def tasks(self) -> tuple[TaskView, ...]:
        return self.snapshot.tasks

    def items(self) -> list[TaskView]:
        return [t for t in self.tasks if self.tab in (0, t.group)]

    @property
    def selected(self) -> TaskView | None:
        visible = self.items()
        if not visible:
            return None
        for task in visible:
            if task.id == self.selected_id:
                return task
        self.selected_id = visible[0].id
        return visible[0]

    def reload(self) -> None:
        if self._loader is None:
            return
        self.snapshot = self._loader()
        self.last_refresh = time.monotonic()
        if self.tab != 0 and not self.items():
            self.tab = 0
        if self.selected is None:
            self.selected_id = self.tasks[0].id if self.tasks else None
            self.detail = False
            self.detail_scroll = 0

    def choose(self, tab: int) -> None:
        self.tab = tab
        visible = self.items()
        if not visible:
            self.tab = 0
            visible = self.items()
        if visible and all(t.id != self.selected_id for t in visible):
            self.selected_id = visible[0].id
            self.detail_scroll = 0

    def key(self, key: str) -> None:
        if key in ("q", "Q", "\x03", "\x04"):
            self.running = False
            return
        if self.help or key == "?":
            self.help = not self.help
            return
        if key == "r":
            self.reload()
            return
        if key == "t":
            self.light = not self.light
            return
        if key == "p":
            self.paused = not self.paused
            return
        if key in ("\r", "\n", "ENTER"):
            if self.selected is not None:
                self.detail = not self.detail
                self.detail_scroll = 0
            return
        if key == "ESC":
            if self.detail:
                self.detail = False
                self.detail_scroll = 0
            else:
                self.tab = 0
            return

        if self.detail:
            if key in ("j", "DOWN"):
                self.detail_scroll += 1
            elif key in ("k", "UP"):
                self.detail_scroll = max(0, self.detail_scroll - 1)
            elif key == "PGDN":
                self.detail_scroll += 8
            elif key == "PGUP":
                self.detail_scroll = max(0, self.detail_scroll - 8)
            return

        visible = self.items()
        if key in ("j", "k", "UP", "DOWN") and visible:
            cur = self.selected
            idx = visible.index(cur) if cur in visible else 0
            delta = 1 if key in ("j", "DOWN") else -1
            self.selected_id = visible[(idx + delta) % len(visible)].id
            self.detail_scroll = 0
        elif key in ("h", "l", "LEFT", "RIGHT", "\t") and self.tasks:
            tabs = [0, *sorted({t.group for t in self.tasks})]
            if self.tab not in tabs:
                self.tab = 0
            delta = 1 if key in ("l", "RIGHT", "\t") else -1
            self.choose(tabs[(tabs.index(self.tab) + delta) % len(tabs)])
        elif key in ("1", "2", "3", "4"):
            desk_idx = int(key) - 1
            if 0 <= desk_idx < len(self.snapshot.desks):
                task = self.snapshot.desks[desk_idx].task
                if task is not None:
                    self.tab = 0
                    self.selected_id = task.id
                    self.detail_scroll = 0

    def mouse(self, event: tuple[int, int, int], screen: Screen) -> None:
        if self.help:
            return
        button, x, y = event
        if button in (64, 65):
            self.key("UP" if button == 64 else "DOWN")
            return
        if button != 0:
            return
        for left, top, w, h, target in screen.hit:
            if left <= x < left + w and top <= y < top + h:
                if isinstance(target, int):
                    self.choose(target)
                elif isinstance(target, str):
                    self.key(target)
                elif isinstance(target, TaskView):
                    if self.selected_id == target.id:
                        self.detail = True
                        self.detail_scroll = 0
                    else:
                        self.selected_id = target.id
                        self.detail_scroll = 0
                break


def _masthead(s: Screen, app: BoardApp, pad: int, compact: bool, live: bool) -> None:
    snap = app.snapshot
    y = 0 if compact else 1
    if not compact:
        accent = s.p["accent"]
        logo: list[list[str | None]] = [
            [accent if c == "#" else None for c in line]
            for line in (".....", ".###.", "#.#.#", "#####", "#.#.#", ".....")
        ]
        s.pixels(pad, 0, logo)
    x = s.text(pad + (0 if compact else 7), y, "memflayer", "text", True)
    if s.cols >= 83:
        x = s.text(x, y, "  /  brain", "dim")
    if s.cols >= 80:
        x = s.text(x + 3, y, snap.topic, "dim", limit=max(8, s.cols // 4))
    if s.cols >= 124:
        s.text(x + 3, y, snap.branch, "faint", limit=max(8, s.cols // 5))

    total = len(snap.tasks)
    merged = snap.merged_count
    label = f"{merged}/{total} merged"
    tag = "PAUSED" if app.paused else ("LIVE" if live else "READ-ONLY")
    if snap.hard_ids and s.cols >= 96:
        tag = f"HARD {len(snap.hard_ids)} · {tag}"

    rx = s.cols - pad - width(tag)
    s.text(rx, y, tag, "fail" if snap.hard_ids else "faint", bool(snap.hard_ids))
    rx -= width(label) + 4
    s.text(rx, y, label, "text", True)
    if s.cols >= 104 and total > 0:
        pips = min(total, 10)
        filled = round(pips * merged / total) if total > pips else merged
        pip_start = rx - pips * 2 - 2
        if pip_start > x + 4:
            for i in range(pips):
                s.text(pip_start + i * 2, y, "━", "accent" if i < filled else "edge")


def _roomy(app: BoardApp, cols: int, rows: int, area: int) -> bool:
    """True when four full-size figures fit; an open detail view keeps the room for evidence."""
    return not app.detail and rows >= 30 and area // 4 >= STAGE_W


def _desks(s: Screen, app: BoardApp, pad: int, compact: bool) -> int:
    y = 2 if compact else 4
    area = s.cols - pad * 2
    big = _roomy(app, s.cols, s.rows, area)
    tall = STAGE_H // 2 if big else 6
    if big:
        y = 1 if compact else 3
        for j, line in enumerate(landscape(area, tall, app.frame)):
            for i, ch in enumerate(line):
                if ch != " ":
                    s.text(pad + i, y + j, ch, "scene")
    for i, desk in enumerate(app.snapshot.desks):
        left = pad + area * i // 4
        end = pad + area * (i + 1) // 4
        cx = (left + end) // 2
        job = desk.job
        job_col = palette_color(s.p, job)
        figure = stage if big else portrait
        pixels = figure(desk.name, job, app.frame, job_col, s.p)
        if end - left < 21:
            pixels = [line[1:13] for line in pixels]
            if end - left >= 19:
                icons: dict[str, tuple[str, ...]] = {
                    "code": ("#..", ".#.", "#.."),
                    "audit": ("##.", "##.", "..#"),
                    "wait": ("###", ".#.", "###"),
                    "fail": (".#.", ".#.", "...", ".#."),
                    "idle": ("###", ".#.", "###"),
                    "done": ("..#", "#.#", ".#."),
                }
                for j, row in enumerate(pixels):
                    lines = icons[job]
                    icon = lines[j - 2] if 2 <= j < len(lines) + 2 else "..."
                    row.extend([None, *[job_col if ch == "#" else None for ch in icon]])
        s.pixels(cx - len(pixels[0]) // 2, y, pixels)
        if i and end - left >= 27 and not big:
            for j in range(y + 1, y + 7):
                s.text(left, j, "│", "line")
        desk_w = max(8, end - left - 2)
        s.center(cx, y + tall, fit(desk.name, desk_w), "text", True)
        status_txt = f"{MARK[job]} {desk.label}"
        suffix = ""
        if desk.task is not None:
            raw_suffix = f"  {desk.task.id}" + (f"+{desk.extra}" if desk.extra else "")
            avail_suffix = desk_w - width(status_txt)
            if avail_suffix >= 3:
                suffix = "  " + fit(raw_suffix.lstrip(), avail_suffix - 2)
        combined_w = min(desk_w, width(status_txt) + width(suffix))
        tx = max(left + 1, cx - combined_w // 2)
        tx = s.text(tx, y + tall + 1, status_txt, job, True, limit=desk_w)
        if suffix and tx < end - 1:
            s.text(tx, y + tall + 1, suffix, "dim", limit=max(0, end - 1 - tx))
        s.hit.append((left, y, end - left, tall + 2, str(i + 1)))
    return y + tall + 2


def _tasklist(s: Screen, app: BoardApp, x: int, y: int, w: int, end: int) -> None:
    snap = app.snapshot
    if not snap.tasks:
        msg = snap.warning or "No tasks in tasks.yaml yet"
        s.text(x + 1, y + 1, msg, "dim", True, limit=w - 2)
        s.text(
            x + 1,
            y + 3,
            "Write plan.md and tasks.yaml; board refreshes automatically (press r to reload).",
            "faint",
            limit=w - 2,
        )
        return

    items = app.items()
    groups = [(i, sum(i in (0, t.group) for t in snap.tasks)) for i in range(len(FILTERS))]
    groups = [(i, n) for i, n in groups if n]
    gap = 4 if w >= 61 else 2
    pos = x + 1
    for i, n in groups:
        active = app.tab == i
        label = f"{FILTERS[i]} {n}"
        s.hit.append((pos, y, width(label), 1, i))
        pos = s.text(pos, y, label, "accent" if active else "dim", active) + gap
    if snap.warning and y + 1 < end:
        s.text(x + 1, y + 1, f"! {snap.warning}", "fail", limit=w - 2)
        y += 2
    else:
        y += 2

    if not items or end <= y:
        return
    pitch = 3 if end - y >= 23 and len(items) <= 8 else (2 if end - y >= 15 else 1)
    count = max(1, (end - y + pitch - 1) // pitch)
    cur = app.selected
    idx = items.index(cur) if cur in items else 0
    start = max(0, min(idx - count // 2, len(items) - count))
    visible = items[start : start + count]
    id_w = min(8, max(4, max(width(t.id) for t in visible)))
    for i, task in enumerate(visible):
        row = y + i * pitch
        if row >= end:
            break
        active = cur is not None and task.id == cur.id
        if active:
            s.fill(x, row, w, "focus")
            s.text(x, row, "▎", "accent", True)
        s.text(x + 2, row, task.id, "accent" if active else "dim", active, limit=id_w)
        show_owner = w >= 55
        status_w = 13
        owner_w = 13 if show_owner else 0
        goal_x = x + 2 + id_w + 2
        goal_limit = max(6, w - (2 + id_w + 2) - owner_w - status_w - 2)
        s.text(
            goal_x,
            row,
            task.goal,
            "dim" if task.raw_state == "merged" and not active else "text",
            active,
            limit=goal_limit,
        )
        if show_owner:
            s.text(x + w - owner_w - status_w - 1, row, task.owner, "dim", limit=owner_w)
        job = task.status.job
        status_str = f"{MARK[job]} {task.status.label}"
        s.text(x + w - status_w, row, status_str, job, active, limit=status_w)
        s.hit.append((x, row, w, 1, task))


def _evidence_lines(task: TaskView, snap: BoardSnapshot, w: int) -> list[tuple[str, str, bool]]:
    """Build scrollable evidence lines for the expanded detail view (never fabricates data)."""
    out: list[tuple[str, str, bool]] = []

    def add_section(heading: str, body: list[str] | None, *, color: str = "dim") -> None:
        out.append(("", "dim", False))
        out.append((heading, "accent", True))
        if not body:
            out.append(("  not recorded", "faint", False))
            return
        for raw in body:
            for line in wrap(raw, max(10, w - 2)):
                out.append((f"  {line}", color, False))

    coder_lbl = f"{task.coder} ({task.coder_model})" if task.coder_model else task.coder
    auditor_lbl = f"{task.auditor} ({task.auditor_model})" if task.auditor_model else task.auditor
    role_str = f"Roles     coder {coder_lbl} · auditor {auditor_lbl}"
    if task.coder != task.planned_coder or task.auditor != task.planned_auditor:
        role_str += f" (planned {task.planned_coder}/{task.planned_auditor})"
    if task.backup:
        role_str += f" · backup {task.backup}"
    meta_bits = [
        f"Goal      {task.goal}",
        f"State     {task.raw_state}  ·  failures {task.failures}/2",
        f"Branch    {task.branch}",
        role_str,
        f"Plan      approved: {snap.plan_approved}",
    ]
    if task.raw_state == "merged":
        meta_bits.append(f"Merged to {snap.branch} · merge commit: not recorded")
    elif task.raw_state == "conflict":
        meta_bits.append("Conflicts not recorded")
    elif task.raw_state == "hard":
        meta_bits.append("Hard info reason / failure history: not recorded")
    for line in meta_bits:
        for wrapped in wrap(line, w):
            out.append((wrapped, "dim", False))

    add_section("Acceptance", [f"• {c}" for c in task.acceptance] if task.acceptance else None)
    add_section("Runs", list(task.runs) if task.runs else None)
    add_section("Coder reply", [task.coder_reply] if task.coder_reply else None, color="text")

    gate_lines: list[str] = []
    if task.gate_summary:
        gate_lines.append(task.gate_summary)
    if task.gate_commit:
        gate_lines.append(f"commit  {task.gate_commit}")
    if task.gate_tail:
        gate_lines.extend(task.gate_tail)
    add_section("Local gate", gate_lines or None)

    audit_body: list[str] = []
    if task.audit_summary:
        audit_body.append(task.audit_summary)
    if task.audit_commit:
        audit_body.append(f"commit  {task.audit_commit}")
    if task.audit_lines:
        audit_body.extend(task.audit_lines)
    add_section("Audit", audit_body or None, color="text")
    if task.prior_audit_lines:
        add_section("Prior audit (stale)", list(task.prior_audit_lines), color="dim")

    return out


def _pipeline(
    s: Screen,
    app: BoardApp,
    task: TaskView,
    x: int,
    y: int,
    w: int,
    end: int,
    expanded: bool,
) -> None:
    step, job = task.status.step, task.status.job
    x_goal = s.text(x, y, task.id, "accent", True)
    tag = ("Details (↑↓ scroll)" if expanded else "Pipeline") if w >= 39 else ""
    tag_w = (width(tag) + 2) if tag else 0
    goal_limit = max(4, w - (x_goal - x) - 2 - tag_w)
    s.text(x_goal + 2, y, task.goal, "text", True, limit=goal_limit)
    if tag:
        s.text(x + w - width(tag), y, tag, "faint")

    available = end - y
    steps = (
        ("Code", task.coder),
        ("Gate", "Local gate"),
        ("Audit", task.auditor),
        ("Merge", "Brain"),
    )

    # At tight heights (e.g. 22 rows), fold the summary header into the scrollable evidence body
    # so evidence lines remain reachable instead of getting clipped to zero rows.
    if expanded and available < 14:
        scroll_lines: list[tuple[str, str, bool]] = []
        for i, (step_name, owner) in enumerate(steps):
            done, now = i < step, i == step
            color = "done" if done else job if now else "faint"
            icon = "✓" if done else MARK[job] if now else "○"
            outcome = "done" if done else task.status.label if now else "—"
            scroll_lines.append((f" {icon}  {step_name:<5} {owner}  ·  {outcome}", color, now))
        if task.note:
            for ln in wrap(task.note, w):
                scroll_lines.append((ln, "fail", False))
        for ln in wrap(f"→ {task.status.action}", w):
            scroll_lines.append((ln, "text", True))
        scroll_lines.append(("─" * w, "line", False))
        scroll_lines.extend(_evidence_lines(task, app.snapshot, w))

        body_top = y + 1
        body_h = max(1, end - body_top)
        max_scroll = max(0, len(scroll_lines) - body_h)
        app.detail_scroll = min(app.detail_scroll, max_scroll)
        for idx, (txt, col, bold) in enumerate(
            scroll_lines[app.detail_scroll : app.detail_scroll + body_h]
        ):
            s.text(x, body_top + idx, txt, col, bold, limit=w)
        return

    gap = 1 if expanded else (3 if available >= 26 else 2 if available >= 13 else 1)
    row = y + (2 if expanded else (3 if available >= 16 else 2))
    for i, (step_name, owner) in enumerate(steps):
        if row >= end:
            break
        done, now = i < step, i == step
        color = "done" if done else job if now else "faint"
        icon = "✓" if done else MARK[job] if now else "○"
        s.text(x + 1, row, icon, color, True)
        if i < 3:
            for dy in range(1, gap):
                s.text(x + 1, row + dy, "│", "done" if done else "line")
        s.text(x + 5, row, step_name, "text" if now else "dim", now)
        s.text(x + 13, row, owner, "text" if now else "dim", now, limit=max(6, w - 24))
        outcome = "done" if done else task.status.label if now else "—"
        s.text(x + w - width(outcome), row, outcome, color, now)
        row += gap

    if not expanded and available >= 15:
        row += 1
    if task.note and row < end:
        s.text(x, row, task.note, "fail", limit=w)
        row += 1
    if row < end:
        s.text(x, row, f"→ {task.status.action}", "text", True, limit=w)
        row += 1

    if not expanded:
        if row + 1 < end:
            first_check = task.acceptance[0] if task.acceptance else "not recorded"
            s.text(x, row + 1, f"Check  {first_check}", "dim", limit=w)
        if available >= 20 and row + 3 < end:
            meta = f"Branch {task.branch}"
            if task.failures:
                meta += f"  ·  failures {task.failures}/2"
            s.text(x, row + 3, meta, "dim", limit=w)
        if available >= 23 and row + 5 < end:
            s.text(x, row + 5, "Runs", "accent", True)
            if task.runs:
                for j, msg in enumerate(task.runs[-4:]):
                    if row + 6 + j < end:
                        s.text(x, row + 6 + j, msg, "dim", limit=w)
            elif row + 6 < end:
                s.text(x, row + 6, "No runs yet (Enter for details)", "faint", limit=w)
        return

    # Expanded scrollable evidence view
    row += 1
    if row < end:
        s.text(x, row, "─" * w, "line")
        row += 1
    body_h = max(0, end - row)
    lines = _evidence_lines(task, app.snapshot, w)
    max_scroll = max(0, len(lines) - body_h)
    app.detail_scroll = min(app.detail_scroll, max_scroll)
    for idx, (txt, col, bold) in enumerate(lines[app.detail_scroll : app.detail_scroll + body_h]):
        s.text(x, row + idx, txt, col, bold, limit=w)


def _footer(s: Screen, app: BoardApp, pad: int) -> None:
    y = s.rows - 2 if s.rows >= 32 else s.rows - 1
    if s.rows >= 26:
        s.text(pad, y - 1, "─" * (s.cols - pad * 2), "line")
    actions: list[tuple[str, str]] = [
        ("↑↓", "scroll" if app.detail else "task"),
        ("←→", "filter"),
        ("Enter", "back" if app.detail else "detail"),
        ("r", "reload"),
        ("t", "theme"),
        ("?", "help"),
        ("q", "quit"),
    ]
    if s.cols >= 110:
        actions.insert(2, ("1-4", "desk"))
        actions.insert(-3, ("p", "play" if app.paused else "pause"))
    if s.cols < 76:
        actions = [a for a in actions if a[0] not in ("t", "←→", "r")]
    x = pad
    for key, label in actions:
        x = s.text(x, y, key, "text", True)
        x = s.text(x, y, " " + label, "dim") + (4 if s.cols >= 110 else 2)
    if s.cols >= 116:
        tok = app.snapshot.tokens_summary
        tx = s.cols - pad - width(tok)
        if tx > x + 2:
            s.text(tx, y, tok, "faint")


def render(app: BoardApp, cols: int, rows: int, *, live: bool = True) -> Screen:
    s = Screen(cols, rows, app.light)
    if cols < 64 or rows < 22:
        s.text(0, 0, "memflayer · resize to 64 x 22   q quit", "accent")
        return s
    pad = max(4, (cols - 136) // 2) if cols >= 112 else 2
    compact = rows < 35
    _masthead(s, app, pad, compact, live)
    h = _desks(s, app, pad, compact)
    big = _roomy(app, cols, rows, cols - pad * 2)
    line = h if compact or big else h + 1
    s.text(pad, line, "─" * (cols - pad * 2), "line")
    start = line + (1 if compact or (big and rows < 42) else 2)
    end = rows - (3 if rows >= 32 else 2 if rows >= 26 else 1)
    area = cols - 2 * pad

    if app.help:
        help_lines = (
            "Keys & Mouse (read-only)",
            "↑↓ / j k   Select task (scroll in detail)   ←→ / h l   Filter",
            "1-4        Jump to harness desk task        Enter      Toggle detail",
            "r          Reload sprint files now          p          Pause / resume",
            "t          Toggle dark / light theme        Esc        Back / clear filter",
            f"Plan approved: {app.snapshot.plan_approved}"
            f"  ·  Tokens: {app.snapshot.tokens_summary}",
            "Read-only view: never writes sprint files or runs commands. Press any key.",
        )
        for j, msg in enumerate(help_lines):
            if start + j < end:
                s.text(pad, start + j, msg, "accent" if j == 0 else "text", limit=area)
    elif app.detail and app.selected is not None:
        w = min(area, 82)
        _pipeline(s, app, app.selected, (cols - w) // 2, start, w, end, True)
    elif area >= 96:
        left = max(53, (area - 6) * 56 // 100)
        _tasklist(s, app, pad, start, left, end)
        for y in range(start, end):
            s.text(pad + left + 2, y, "│", "line")
        if app.selected is not None:
            _pipeline(s, app, app.selected, pad + left + 6, start, area - left - 6, end, False)
        else:
            s.text(pad + left + 6, start + 1, "Select a task to view its pipeline", "faint")
    else:
        _tasklist(s, app, pad, start, area, end)

    _footer(s, app, pad)
    return s


KEYS: dict[str, str] = {
    "\033[A": "UP",
    "\033[B": "DOWN",
    "\033[C": "RIGHT",
    "\033[D": "LEFT",
    "\033OA": "UP",
    "\033OB": "DOWN",
    "\033OC": "RIGHT",
    "\033OD": "LEFT",
    "\033[5~": "PGUP",
    "\033[6~": "PGDN",
}
INPUT_RE = re.compile(
    r"\x1b\[<(\d+);(\d+);(\d+)([mM])|\x1b\[[56]~|\x1b(?:\[|O)[A-D]|.",
    re.DOTALL,
)


_INCOMPLETE_ESC_RE = re.compile(r"\x1b(?:\[(?:<[0-9;]*|[56]?)?|O)?$")


def process(app: BoardApp, s: Screen, data: str, *, flush_esc: bool = True) -> str:
    """Parse terminal input; return any trailing incomplete escape prefix unless flushed."""
    pending = ""
    if not flush_esc and data:
        match = _INCOMPLETE_ESC_RE.search(data)
        if match and match.group(0) not in KEYS:
            pending = match.group(0)
            data = data[: match.start()]
    for event in INPUT_RE.finditer(data):
        if event[1]:
            if event[4] == "M":
                app.mouse((int(event[1]), int(event[2]) - 1, int(event[3]) - 1), s)
        else:
            key = event[0]
            app.key("ESC" if key == "\033" else KEYS.get(key, key))
    return pending


def interactive(app: BoardApp) -> None:
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    out = sys.stdout
    previous: Screen | None = None
    pending_esc = ""
    tick = time.monotonic()
    try:
        tty.setraw(fd)
        out.write("\033[?1049h\033[?25l\033[?7l\033[?1000h\033[?1006h")
        while app.running:
            now = time.monotonic()
            if now - app.last_refresh >= app.refresh_s:
                app.reload()
            if now >= tick:
                if not app.paused and not app.help:
                    app.frame += 1
                tick = now + _ANIM_TICK_S
            cols, rows = os.get_terminal_size(out.fileno())
            s = render(app, cols, rows, live=True)
            if previous and (cols, rows) != (previous.cols, previous.rows):
                previous = None
            out.write(s.ansi(previous))
            out.flush()
            previous = s
            wait_s = min(0.05, max(0.0, tick - time.monotonic())) if pending_esc else max(
                0.0, tick - time.monotonic()
            )
            if select.select([fd], [], [], wait_s)[0]:
                data = os.read(fd, 4096)
                if not data:
                    break
                pending_esc = process(
                    app, s, pending_esc + data.decode("ascii", "ignore"), flush_esc=False
                )
            elif pending_esc:
                pending_esc = process(app, s, pending_esc, flush_esc=True)
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, old)
        out.write("\033[?1006l\033[?1000l\033[?7h\033[0m\033[?25h\033[?1049l")
        out.flush()


def _write_text_utf8(text: str) -> None:
    """Write Unicode dump output safely even when Windows stdout uses a legacy code page."""
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        buf = getattr(sys.stdout, "buffer", None)
        if buf is not None:
            buf.write(text.encode("utf-8"))
            buf.flush()
        else:
            sys.stdout.write(text.encode("ascii", "replace").decode("ascii"))


def run_board(
    sprint: Sprint,
    *,
    light: bool = False,
    still: bool = False,
    dump: bool = False,
    cols: int = 120,
    rows: int = 36,
    refresh_s: float = 2.0,
    keys: str = "",
) -> int:
    cache = UsageCache()

    def loader() -> BoardSnapshot:
        return load_board(sprint, cache=cache)

    app = BoardApp(loader(), loader=loader, light=light, paused=still, refresh_s=refresh_s)
    for ch in keys:
        app.key(ch)

    is_tty = sys.stdin.isatty() and sys.stdout.isatty()
    if dump or not is_tty or sys.platform == "win32":
        _write_text_utf8(render(app, cols, rows, live=False).plain() + "\n")
        return 0
    interactive(app)
    return 0
