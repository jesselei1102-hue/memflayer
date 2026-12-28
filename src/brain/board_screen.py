"""Fixed-width terminal cells with true-colour ANSI output and row diffs."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, TypedDict

_ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


class Palette(TypedDict):
    light: bool
    bg: str
    right: str
    line: str
    text: str
    dim: str
    faint: str
    card: str
    tile: str
    focus: str
    accent: str
    spark: str
    edge: str
    idle: str
    code: str
    audit: str
    running: str
    merge: str
    wait: str
    done: str
    fail: str
    claude: str
    codex: str
    cursor: str
    antigravity: str
    grid: str
    recent: str
    shadow: str


DARK: Palette = {
    "light": False,
    "bg": "101113",
    "right": "141519",
    "line": "2b2d33",
    "text": "f1f2f5",
    "dim": "a6aab4",
    "faint": "9196a4",
    "card": "1e2026",
    "tile": "1a1b1f",
    "focus": "253455",
    "accent": "74aaff",
    "spark": "558ff1",
    "edge": "535968",
    "idle": "9399a8",
    "code": "669fff",
    "audit": "ffc06b",
    "running": "62d8bf",
    "merge": "f99068",
    "wait": "f3c780",
    "done": "ad9cff",
    "fail": "ff7978",
    "claude": "f39776",
    "codex": "85cbff",
    "cursor": "d2d8e4",
    "antigravity": "b59afd",
    "grid": "4b648c",
    "recent": "28243c",
    "shadow": "303442",
}

LIGHT: Palette = {
    "light": True,
    "bg": "f9fafc",
    "right": "f2f4f9",
    "line": "d7dce6",
    "text": "192234",
    "dim": "44546a",
    "faint": "5f697c",
    "card": "ffffff",
    "tile": "edf1f8",
    "focus": "dceaff",
    "accent": "1855ae",
    "spark": "467ad4",
    "edge": "aeb8cc",
    "idle": "586681",
    "code": "1f5ab4",
    "audit": "915303",
    "running": "026a59",
    "merge": "aa451f",
    "wait": "865005",
    "done": "664ca7",
    "fail": "af2824",
    "claude": "aa4320",
    "codex": "205572",
    "cursor": "35435b",
    "antigravity": "64529a",
    "grid": "95acce",
    "recent": "e9e6fc",
    "shadow": "c8d4e5",
}

Cell = tuple[str, str, str, bool]
HitRect = tuple[int, int, int, int, Any]


def sanitize(text: str) -> str:
    """Strip ANSI escape sequences and replace control chars so external text cannot alter TTY."""
    cleaned = _ANSI_RE.sub("", text)
    out: list[str] = []
    for ch in cleaned:
        code = ord(ch)
        if ch == "\t":
            out.append("  ")
        elif code < 32 or 0x7F <= code <= 0x9F:
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def char_width(ch: str) -> int:
    if not ch or unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def width(text: str) -> int:
    return sum(char_width(c) for c in sanitize(text))


def fit(text: str, size: int) -> str:
    text = sanitize(text)
    if size <= 0:
        return ""
    if width(text) <= size:
        return text
    if size == 1:
        return "…"
    out: list[str] = []
    acc = 0
    for ch in text:
        cw = char_width(ch)
        if acc + cw > size - 1:
            break
        out.append(ch)
        acc += cw
    return "".join(out) + "…"


def wrap(text: str, size: int) -> list[str]:
    """Wrap text into display-width lines; preserves intentional newlines and sanitizes controls."""
    if size <= 1:
        clean = sanitize(text)
        return [clean[:1]] if clean else [""]
    lines: list[str] = []
    for raw in text.splitlines() or [""]:
        clean = sanitize(raw)
        if not clean:
            lines.append("")
            continue
        cur: list[str] = []
        acc = 0
        for ch in clean:
            cw = char_width(ch)
            if acc + cw > size and cur:
                lines.append("".join(cur))
                cur = []
                acc = 0
            cur.append(ch)
            acc += cw
        lines.append("".join(cur))
    return lines


def rgb(hex_color: str) -> tuple[int, int, int]:
    raw = bytes.fromhex(hex_color)
    return (raw[0], raw[1], raw[2])


def palette_color(palette: Palette, key: str) -> str:
    val = palette[key]  # type: ignore[literal-required]
    assert isinstance(val, str)
    return val


class Screen:
    def __init__(self, cols: int, rows: int, light: bool = False) -> None:
        self.cols = cols
        self.rows = rows
        self.p: Palette = LIGHT if light else DARK
        blank: Cell = (" ", self.p["text"], self.p["bg"], False)
        self.c: list[list[Cell]] = [[blank] * cols for _ in range(rows)]
        self.hit: list[HitRect] = []

    def fill(self, x: int, y: int, w: int, color: str) -> None:
        if 0 <= y < self.rows:
            fill_bg = palette_color(self.p, color)
            text_fg = self.p["text"]
            for i in range(max(0, x), min(self.cols, x + w)):
                self.c[y][i] = (" ", text_fg, fill_bg, False)

    def text(
        self,
        x: int,
        y: int,
        text: str,
        color: str = "text",
        bold: bool = False,
        limit: int | None = None,
    ) -> int:
        if not (0 <= y < self.rows):
            return x
        fg = palette_color(self.p, color)
        max_w = min(self.cols - x, limit if limit is not None else self.cols)
        for ch in fit(text, max_w):
            n = char_width(ch)
            if n == 0:
                continue
            if x >= 0 and x + n <= self.cols:
                row = self.c[y]
                # Never leave an orphaned half of a previous wide CJK glyph.
                if row[x][0] == "" and x > 0:
                    prev_bg = row[x - 1][2]
                    row[x - 1] = (" ", fg, prev_bg, False)
                if n == 2 and x + 2 < self.cols and row[x + 2][0] == "":
                    row[x + 2] = (" ", fg, row[x + 2][2], False)
                if n == 1 and x + 1 < self.cols and row[x + 1][0] == "":
                    row[x + 1] = (" ", fg, row[x + 1][2], False)
                bg = row[x][2]
                row[x] = (ch, fg, bg, bold)
                if n == 2:
                    row[x + 1] = ("", fg, bg, bold)
            x += n
        return x

    def center(self, cx: int, y: int, text: str, color: str = "text", bold: bool = False) -> None:
        self.text(cx - width(text) // 2, y, text, color, bold)

    def pixels(self, x: int, y: int, grid: list[list[str | None]]) -> None:
        for j in range(0, len(grid) - 1, 2):
            top_row = grid[j]
            bot_row = grid[j + 1]
            for i, top in enumerate(top_row):
                xx, yy = x + i, y + j // 2
                if not (0 <= xx < self.cols and 0 <= yy < self.rows):
                    continue
                bottom = bot_row[i]
                bg = self.c[yy][xx][2]
                if top or bottom:
                    self.c[yy][xx] = ("▀", top or bg, bottom or bg, False)

    def plain(self) -> str:
        return "\n".join("".join(v[0] for v in row).rstrip() for row in self.c)

    def ansi(self, previous: Screen | None = None) -> str:
        out: list[str] = []
        for y, row in enumerate(self.c):
            if previous and y < previous.rows and row == previous.c[y]:
                continue
            out.append(f"\033[{y + 1};1H")
            last: tuple[str, str, bool] | None = None
            for ch, fg, bg, bold in row:
                if not ch:
                    continue
                if (fg, bg, bold) != last:
                    fmt = "1" if bold else "22"
                    r1, g1, b1 = rgb(fg)
                    r2, g2, b2 = rgb(bg)
                    out.append(f"\033[{fmt};38;2;{r1};{g1};{b1};48;2;{r2};{g2};{b2}m")
                    last = (fg, bg, bold)
                out.append(ch)
        return "".join(out) + "\033[0m"
