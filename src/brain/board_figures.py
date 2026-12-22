"""Hand-drawn harness sprites. Two square pixels share one terminal cell."""

from __future__ import annotations

from brain.board_screen import Palette

NAMES: tuple[str, ...] = ("Claude", "Codex", "Cursor", "Antigravity")
KEY_TO_NAME: dict[str, str] = {name.lower(): name for name in NAMES}

# Silhouettes, faces, props and animation are separate layers.
ART: dict[str, tuple[str, ...]] = {
    "Claude": (
        "..hhhhhhhh..",
        "..bbbbbbbb..",
        "..bbbbbbbb..",
        "bbbbbbbbbbbb",
        "bdbbbbbbbbdb",
        "..dddddddd..",
        "..b.b..b.b..",
        "..d.d..d.d..",
    ),
    "Codex": (
        "....hhhh....",
        "..hhwwwwhh..",
        ".hwwwwwwwwh.",
        "hwwwwwwwwwwh",
        "wbbbbbbbbbbw",
        ".bddddddddb.",
        "...b....b...",
        "....d..d....",
    ),
    "Cursor": (
        "....hhhh....",
        "..hhwwwwhh..",
        ".hwkkkkkkwh.",
        ".wkkkkkkkkw.",
        ".bkkkkkkkkb.",
        ".dbkkkkkkbd.",
        "..dbbbbbbd..",
        "....dddd....",
    ),
    "Antigravity": (
        "....rrrr....",
        "....rooo....",
        "...oyyyyo...",
        "...gykkyg...",
        "..ggkkkkgg..",
        ".tgkkkkkkgt.",
        ".tb.kkkk.bt.",
        "bb........bb",
    ),
}

INKS: dict[str, dict[str, str]] = {
    "Claude": {"h": "ffbd94", "b": "f88c62", "d": "c55e3c"},
    "Codex": {"h": "ccd5ff", "w": "f0f2ff", "b": "92adff", "d": "627be0"},
    "Cursor": {"h": "f8faf7", "w": "ced2d6", "b": "9099a3", "d": "626972"},
    "Antigravity": {
        "r": "ff665c",
        "o": "ff9e43",
        "y": "ffd551",
        "g": "49ce87",
        "t": "52b5ed",
        "b": "587df0",
    },
}

# Tools travel with the assignment rather than being tied to a harness.
TOOLS: dict[str, tuple[str, ...]] = {
    "code": ("a.....", ".a....", "..a...", ".a....", "a..aaa"),
    "audit": (".aaa..", "a...a.", "a...a.", "a...a.", ".aaaa.", ".....a"),
    "wait": ("aaaaa", ".a.a.", "..a..", ".a.a.", "aaaaa"),
    "fail": (".aa.", ".aa.", ".aa.", "....", ".aa."),
    "done": (".....a", "....a.", "a..a..", ".aa..."),
    "idle": ("aaaaa", "...a.", "..a..", ".a...", "aaaaa"),
}


def portrait(
    name: str,
    job: str,
    frame: int,
    color: str,
    palette: Palette,
) -> list[list[str | None]]:
    grid: list[list[str | None]] = [[None] * 20 for _ in range(10)]
    inks: dict[str, str] = {**INKS[name], "k": "171820"}
    if palette["light"] and name in ("Codex", "Cursor"):
        inks["h"] = "7082c9" if name == "Codex" else "79838a"
    phase = frame + NAMES.index(name) * 5
    lift = (job in ("code", "audit") and phase % 14 in (2, 3, 4)) or (
        job == "done" and phase % 36 in (1, 2, 3)
    )
    x = 1 + ((-1, 1, 0)[phase % 3] if job == "fail" and phase % 36 < 3 else 0)
    y = 1 - int(lift)
    for j, line in enumerate(ART[name]):
        for i, key in enumerate(line):
            if key != ".":
                grid[y + j][x + i] = inks[key]

    eye = "fffdf3" if name in ("Cursor", "Antigravity") else "232235"
    blink = phase % 39 == 1 or job == "idle"
    for i in (4, 7) if name == "Antigravity" else (3, 7):
        base = y + (4 if name == "Antigravity" else 2)
        if blink or job == "fail":
            grid[base + 1][x + i] = grid[base + 1][x + i + 1] = eye
        elif name == "Cursor":
            for j in range(3):
                grid[base + j][x + i + 1 - j // 2] = eye
        else:
            grid[base][x + i] = grid[base + 1][x + i] = eye

    if job == "code":
        grid[8][2:12] = [palette["edge"]] * 10
        grid[9][2:12] = [palette["shadow"]] * 10
        for idx, i in enumerate((4, 8)):
            j = 7 + ((phase // 2 + idx) % 2)
            grid[j][i] = grid[j][i + 1] = inks.get("h", inks["b"])
    elif job == "audit":
        grid[9][3:11] = [palette["shadow"]] * 8
        grid[9][3 + (phase // 2) % 8] = color

    ox, oy = 14, 2
    if job == "audit":
        ox -= (phase // 6) % 2
    elif job == "idle":
        oy -= (phase // 10) % 2
    elif job == "done":
        oy -= int(lift)
    for j, line in enumerate(TOOLS[job]):
        for i, key in enumerate(line):
            if key == "a" and (job != "code" or i < 3 or phase % 8 < 4):
                grid[oy + j][ox + i] = color
    if job == "wait":
        grid[oy + (phase // 4) % 3 + 1][ox + 2] = color
    return grid
