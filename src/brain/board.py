"""Read-only terminal Kanban and worker tree for ./mem brain board."""

from __future__ import annotations

import os
import re
import select
import sys
import time
from collections.abc import Callable

from brain.board_data import BoardSnapshot, TaskView, UsageCache, load_board
from brain.board_factory import SPLIT_COLS, draw_factory
from brain.board_screen import Screen, wrap
from brain.board_stats import BoardStats
from brain.board_views import (
    MARK,
    AgentRow,
    agent_rows,
    child_status,
    draw_agents,
    draw_header,
    draw_keys,
    steps,
)
from brain.sprint import Sprint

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
        self.frozen = self.narrow = self.kanban_only = False
        self.refresh_s = max(0.5, refresh_s)
        self.detail = self.help = self.agents = False
        self.frame = self.tab = self.detail_scroll = 0
        self.running = True
        self.last_refresh = time.monotonic()
        self.stats = BoardStats()
        self.stats.observe(snapshot, self.last_refresh)
        first = next((t for t in snapshot.tasks if t.group == 1), None)
        self.selected_id = first.id if first else (snapshot.tasks[0].id if snapshot.tasks else None)
        self.agent_index = 0
        self.team: list[AgentRow] = []
        self.cards: list[TaskView] = []
        self.choose(0)

    @property
    def tasks(self) -> tuple[TaskView, ...]:
        return self.snapshot.tasks

    @property
    def selected(self) -> TaskView | None:
        return next((t for t in self.cards if t.id == self.selected_id), None)

    def _select(self, task: TaskView | None, agent_index: int | None = None) -> None:
        self.selected_id = task.id if task else None
        if agent_index is None:
            agent_index = next(
                (i for i, row in enumerate(self.team) if row.worker.task.id == self.selected_id), 0
            )
        self.agent_index = agent_index
        self.detail_scroll = 0

    def reload(self) -> None:
        if self._loader is None:
            return
        previous = self.selected_id
        scroll = self.detail_scroll
        self.snapshot = self._loader()
        self.last_refresh = time.monotonic()
        self.stats.observe(self.snapshot, self.last_refresh)
        self.choose(self.tab)
        if self.selected_id and self.selected_id == previous:
            self.detail_scroll = scroll
        else:
            self.detail = False

    def choose(self, tab: int) -> None:
        # A worker may move after a refresh. Match its run and child id, never its row.
        before = self.team[self.agent_index].key if self.agents and self.team else None
        self.tab = tab
        self.cards = [t for t in self.tasks if tab in (0, t.group)]
        if not self.cards:
            self.tab = 0
            self.cards = list(self.tasks)
        # Keep the same ordering for keyboard navigation and the visible columns.
        self.cards.sort(
            key=lambda t: (t.column, -self.stats.merge_time(t.id) if t.column == 2 else 0)
        )
        self.team = agent_rows(self.snapshot, self.tab)
        index = next((i for i, row in enumerate(self.team) if row.key == before), None)
        task = self.selected or (self.cards[0] if self.cards else None)
        self._select(task, index)
        if self.agents and self.team:
            self._select(self.team[self.agent_index].worker.task, self.agent_index)

    def key(self, key: str) -> None:
        if key in ("q", "Q", "\x03", "\x04"):
            self.running = False
        elif self.help or key == "?":
            self.help = not self.help
        elif key == "r":
            self.reload()
        elif key == "t":
            self.light = not self.light
        elif key == " ":
            self.frozen = not self.frozen
        elif key == "p":
            self.paused = not self.paused
        elif key in ("\r", "\n", "ENTER"):
            if self.selected:
                self.detail = not self.detail
                self.detail_scroll = 0
        elif key == "ESC":
            if self.detail:
                self.detail = False
                self.detail_scroll = 0
            elif self.agents:
                self.agents = False
            else:
                self.choose(0)
        elif self.detail:
            delta = {"j": 1, "DOWN": 1, "k": -1, "UP": -1, "PGDN": 8, "PGUP": -8}
            self.detail_scroll = max(0, self.detail_scroll + delta.get(key, 0))
        elif key == "a":
            self.agents = not self.agents
            if self.agents and self.team:
                self._select(self.team[self.agent_index].worker.task, self.agent_index)
        elif key == "\t" and self.narrow and not self.agents:
            self.kanban_only = not self.kanban_only
        elif key == "b" and not self.agents and any(t.group == 5 for t in self.tasks):
            if self.tab not in (0, 5):
                self.choose(0)
            blocked = [t for t in self.cards if t.group == 5]
            if blocked:
                cur = self.selected
                idx = blocked.index(cur) + 1 if cur in blocked else 0
                self._select(blocked[idx % len(blocked)])
        elif key in ("\t", "f"):
            tabs = [0, *sorted({t.group for t in self.tasks})]
            self.choose(tabs[(tabs.index(self.tab) + 1) % len(tabs)])
        elif self.cards:
            self._navigate(key)

    def _navigate(self, key: str) -> None:
        cur = self.selected
        if cur is None:
            return
        delta = {"j": 1, "DOWN": 1, "k": -1, "UP": -1, "PGDN": 8, "PGUP": -8}
        if key in delta:
            if self.agents and self.team:
                pos = (self.agent_index + delta[key]) % len(self.team)
                self._select(self.team[pos].worker.task, pos)
            else:
                self._select(self.cards[(self.cards.index(cur) + delta[key]) % len(self.cards)])
        elif key in ("h", "l", "LEFT", "RIGHT") and not self.agents:
            lanes = sorted({t.column for t in self.cards})
            if len(lanes) == 1:
                return
            offset = 1 if key in ("l", "RIGHT") else -1
            dest = lanes[(lanes.index(cur.column) + offset) % len(lanes)]
            self._select(next(t for t in self.cards if t.column == dest))

    def mouse(self, event: tuple[int, int, int], screen: Screen) -> None:
        if self.help:
            return
        button, x, y = event
        if button in (64, 65):
            self.key("UP" if button == 64 else "DOWN")
            return
        if button != 0 or self.detail:
            return
        for left, top, w, h, target in screen.hit:
            if left <= x < left + w and top <= y < top + h:
                if isinstance(target, int):
                    self.choose(target)
                elif isinstance(target, str):
                    self.key(target)
                elif isinstance(target, AgentRow) and target in self.team:
                    self.agents = True
                    self._select(target.worker.task, self.team.index(target))
                elif isinstance(target, TaskView) and target in self.tasks:
                    if target not in self.cards:
                        self.choose(0)
                        self._select(target)
                        break
                    self.detail = self.selected_id == target.id
                    self._select(target)
                break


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
    add_section("Runs", list(task.runs))
    children = [
        f"{w.run} → {c.name} ({c.id}) · {child_status(w, c)} · {c.goal or 'no assignment recorded'}"
        for w in snap.workers
        if w.task.id == task.id
        for c in w.children
    ]
    if children:
        add_section("Subagents", children)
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


def _detail(s: Screen, app: BoardApp, task: TaskView, y: int, end: int) -> None:
    w = min(s.cols - 4, 90)
    x = (s.cols - w) // 2
    s.text(x, y, f"{task.id}  {task.goal}", "accent", True, limit=w - 20)
    s.text(x + w - 18, y, "Details  ↑↓ scroll", "dim")
    lines: list[tuple[str, str, bool]] = []
    for i, (step, owner) in enumerate(steps(task)):
        done, now = i < task.status.step, i == task.status.step
        job = task.status.job
        mark = "✓" if done else MARK[job] if now else "○"
        color = "done" if done else job if now else "faint"
        label = "done" if done else task.status.label if now else "—"
        lines.append((f" {mark}  {step:<7} {owner}  ·  {label}", color, now))
    if task.note:
        lines.extend((ln, "fail", False) for ln in wrap(task.note, w))
    lines.extend((ln, "text", True) for ln in wrap(f"→ {task.status.action}", w))
    lines.append(("─" * w, "line", False))
    lines.extend(_evidence_lines(task, app.snapshot, w))
    room = end - y - 2
    app.detail_scroll = min(app.detail_scroll, max(0, len(lines) - room))
    for i, (txt, col, bold) in enumerate(lines[app.detail_scroll : app.detail_scroll + room]):
        s.text(x, y + 2 + i, txt, col, bold, limit=w)


def render(app: BoardApp, cols: int, rows: int, *, live: bool = True) -> Screen:
    s = Screen(cols, rows, app.light)
    if cols < 64 or rows < 22:
        s.text(0, 0, "memflayer · resize to 64 x 22   q quit", "accent")
        return s
    pad = max(2, (cols - 184) // 2)
    app.narrow = cols < SPLIT_COLS
    if app.cards and not (app.help or app.detail or app.agents):
        draw_factory(s, app, live)
        return s
    start = draw_header(s, app, pad, live)
    end = draw_keys(s, app, pad)
    if app.help:
        help_lines = (
            "Software factory   /   read-only",
            "↑↓  j/k     Next or previous card, agent or evidence line",
            "←→  h/l     Jump between occupied Kanban lanes",
            "f           Cycle filters    b   Next blocked task",
            "Tab         Narrow: switch floor / board. Wide: filter",
            "a           Switch between Kanban and agent assignments",
            "Enter       Open or close task details",
            "Page ↑↓     Move eight rows at a time",
            "Esc         Back or clear the filter",
            "r           Reload sprint files now",
            "Space       Pause / resume automatic updates",
            "p  t        Pause animation / change theme",
            "q           Exit and restore the terminal",
            "Click a card to select it, click again for details.",
            "Subagents appear when the worker reports them.",
            f"Tokens   {app.snapshot.tokens_summary}",
        )
        for j, msg in enumerate(help_lines[: end - start]):
            s.text(pad, start + j, msg, "accent" if j == 0 else "text", limit=cols - 2 * pad)
    elif app.detail and app.selected is not None:
        _detail(s, app, app.selected, start, end)
    elif app.agents:
        draw_agents(s, app, pad, start, end)
    else:
        s.text(pad, start + 1, "No tasks in tasks.yaml yet", "dim", True)
        s.text(pad, start + 3, "The board refreshes when the sprint plan changes.", "faint")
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
            if not app.frozen and now - app.last_refresh >= app.refresh_s:
                app.reload()
            if now >= tick:
                if not (app.paused or app.frozen or app.help):
                    app.frame += 1
                tick = now + _ANIM_TICK_S
            cols, rows = os.get_terminal_size(out.fileno())
            s = render(app, cols, rows, live=True)
            if previous and (cols, rows) != (previous.cols, previous.rows):
                previous = None
            out.write(s.ansi(previous))
            out.flush()
            previous = s
            wait_s = (
                min(0.05, max(0.0, tick - time.monotonic()))
                if pending_esc
                else max(0.0, tick - time.monotonic())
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
    agents: bool = False,
    cols: int = 120,
    rows: int = 36,
    refresh_s: float = 2.0,
    keys: str = "",
) -> int:
    cache = UsageCache()

    def loader() -> BoardSnapshot:
        return load_board(sprint, cache=cache)

    app = BoardApp(loader(), loader=loader, light=light, paused=still, refresh_s=refresh_s)
    if agents:
        app.key("a")
    for ch in keys:
        app.key(ch)

    is_tty = sys.stdin.isatty() and sys.stdout.isatty()
    if dump or not is_tty or sys.platform == "win32":
        _write_text_utf8(render(app, cols, rows, live=False).plain() + "\n")
        return 0
    interactive(app)
    return 0
