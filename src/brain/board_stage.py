"""Full-size harness figures for roomy terminals: body, gear, light and motion in layers.

One figure fills a 28 x 22 pixel stage (28 columns x 11 rows, two pixels per cell). A body is
drawn once per harness; the job decides what it wears, holds and does, so any harness can code,
audit, wait, fail, rest or celebrate. `board_figures` keeps the small set for tight terminals.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

from brain.board_screen import Palette, rgb

STAGE_W, STAGE_H = 28, 22
BODY_X, BODY_Y = 3, 7
FLOOR = STAGE_H - 1

Grid = list[list[str | None]]
Ink = dict[str, str]


@dataclass(frozen=True)
class Body:
    art: tuple[str, ...]
    ink: Ink
    light: Ink  # Overrides that keep the outline readable on a light terminal.
    eye: str
    eyes: tuple[tuple[int, int], tuple[int, int]]  # Top-left of each eye, in body pixels.
    hat: tuple[int, int, int]  # First column, last column and row where a brim sits.
    arms: tuple[int, int, int]  # Left column, right column and resting row.
    arm: tuple[str, str]
    face: str  # Ink behind the eyes, seen again through the magnifier.
    seam: int  # Row that is dropped or doubled to squash and stretch the body.
    hover: int = 0


BODIES: dict[str, Body] = {
    "Claude": Body(
        art=(
            "...shhhhhhhhhhhhhhh...",
            "...ssbbbbbbbbbbbbbb...",
            "...ssbbbbbbbbbbbbbb...",
            "...ssbbbbbbbbbbbbbb...",
            "...ssbbbbbbbbbbbbbb...",
            "...ssbbbbbbbbbbbbbb...",
            "...ssbbbbbbbbbbbbbb...",
            "...ssbbbbbbbbbbbbbb...",
            "...ssbbbbbbbbbbbbbb...",
            "...dssssssssssssssb...",
            "...ds..sb....sb..sb...",
            "...ds..sb....sb..sb...",
            "...ds..sb....sb..sb...",
            "...dd..ds....ds..ds...",
        ),
        ink={"h": "ee9674", "b": "db7454", "s": "bb5b40", "d": "94442f"},
        light={},
        eye="1d1a1c",
        eyes=((7, 3), (14, 3)),
        hat=(3, 18, 1),
        arms=(0, 19, 5),
        arm=("sbb", "ddd"),
        face="b",
        seam=7,
    ),
    "Codex": Body(
        art=(
            "........1111..........",
            "......1112222.........",
            ".....1122222222.......",
            "...1112222222223222...",
            "..112233333333333333..",
            "..122333333333333334..",
            "..233333333333333344..",
            "...33333333333334444..",
            "..33344444444444444...",
            "..344444444444444455..",
            "...4444455444445555...",
            "....555..5555..555....",
            ".....45.......45......",
            ".....555......555.....",
        ),
        ink={"1": "e2ddff", "2": "aeb1ff", "3": "7d8ff7", "4": "6076ea", "5": "4358c6"},
        light={"1": "b4b0fa", "2": "949bf7"},
        eye="ffffff",
        eyes=((6, 4), (12, 4)),
        hat=(5, 15, 2),
        arms=(-1, 20, 6),
        arm=("234", "455"),
        face="3",
        seam=8,
    ),
    "Cursor": Body(
        art=(
            ".......hhhhhhhh.......",
            ".....hhhwwwwwwwww.....",
            "....hhwkkkkkkkkwwb....",
            "...hhkkkkkkkkgggkbb...",
            "...hwkkkkkkkkkggkkb...",
            "...wkkkkkkkkkkkgkkb...",
            "...wkkkkkkkkkkkkkkb...",
            "...wkkkkkkkkkkkkkkb...",
            "...bwkkkkkkkkkkkkbd...",
            "....bbkkkkkkkkkkbd....",
            ".....bbbbbbbbbbdd.....",
            ".......ddddddddd......",
            "......wb.....wb.......",
            ".....bbbd...bbbd......",
        ),
        ink={
            "h": "f5f6f4", "w": "cfd3d8", "b": "959da8", "d": "5e6672",
            "k": "14161f", "g": "2b3042",
        },
        light={"h": "aab1ba", "w": "8b949f", "b": "656e7a", "d": "454c57"},
        eye="ffffff",
        eyes=((7, 4), (13, 4)),
        hat=(4, 17, 2),
        arms=(-1, 20, 6),
        arm=("wbb", "ddd"),
        face="k",
        seam=8,
    ),
    "Antigravity": Body(
        art=(
            "........qrrrrr........",
            ".......qrrrrrrR.......",
            "......qrrrrrrrRR......",
            "......poooooooOO......",
            ".....poooooooooOO.....",
            ".....yykkkkkkkkYY.....",
            "....yyykkkkkkkkyYY....",
            "....gggkkkkkkkkgGG....",
            "...ggglkkkkkkkklGGG...",
            "...gggkkkkkkkkkkGGG...",
            "..tttlkkkkkkkkkklTTT..",
            "..bbbb.kkkkkkkk.BBBB..",
            ".bbbb............BBBB.",
            ".BBB..............BBB.",
        ),
        ink={
            "q": "ff958c", "r": "f8594e", "R": "c93d3a", "p": "ffc07a", "o": "ff9838",
            "O": "d57322", "y": "ffd84f", "Y": "d9a92a", "g": "46cb80", "G": "2b9a5f",
            "l": "1d3a37", "t": "4db4f2", "T": "3189c4", "b": "5a83f7", "B": "3c5fd0",
            "k": "14161f",
        },
        light={},
        eye="ffffff",
        eyes=((8, 6), (12, 6)),
        hat=(6, 15, 2),
        arms=(-1, 20, 7),
        arm=("tbb", "BBB"),
        face="k",
        seam=9,
        hover=1,
    ),
}

# Three tones plus a brim for each knit or felt hat.
HATS: dict[str, Ink] = {
    "wait": {"a": "f1bd62", "b": "cf9440", "c": "9c6a2b", "e": "fbdc9b"},
    "audit": {"a": "a98f6d", "b": "84694c", "c": "5a4634", "e": "c9b08b"},
    "idle": {"a": "7d8fd4", "b": "5c6cb2", "c": "414d86", "e": "e9e7df"},
}
METAL: Ink = {"a": "c9ced3", "b": "9aa1a9", "c": "6a717a", "d": "42484f"}
CONFETTI = ("ffd84f", "f8594e", "46cb80", "5a83f7", "e58bd0", "fffaf0")
DARK_LINE = "1b1a1f"


def mix(a: str, b: str, t: float) -> str:
    pairs = zip(rgb(a), rgb(b), strict=True)
    return "".join(f"{round(p + (q - p) * t):02x}" for p, q in pairs)


def _put(g: Grid, x: int, y: int, color: str | None) -> None:
    if color and 0 <= x < STAGE_W and 0 <= y < STAGE_H:
        g[y][x] = color


def _art(g: Grid, x: int, y: int, rows: Iterable[str], ink: Ink) -> None:
    for j, row in enumerate(rows):
        for i, key in enumerate(row):
            _put(g, x + i, y + j, ink.get(key))


def _tint(g: Grid, x: int, y: int, color: str, amount: float) -> None:
    if 0 <= x < STAGE_W and 0 <= y < STAGE_H:
        under = g[y][x]
        if under:
            g[y][x] = mix(under, color, amount)


@dataclass
class Pose:
    lift: int = 0  # Pixels off the floor.
    squash: int = 0  # 1 drops the seam row, -1 doubles it.
    lean: int = 0
    left: int = 0  # Arm offsets; negative is up.
    right: int = 0
    look: int = 0
    mood: str = "open"


_JUMP = (0, 0, 1, 3, 4, 4, 3, 1, 0, 0)
_JUMP_SQUASH = (1, 1, -1, -1, 0, 0, 0, -1, 1, 1)


def _pose(job: str, t: int) -> Pose:
    blink = t % 37 in (0, 1)
    if job == "code":
        glance = (0, 0, 0, 1, 1, 0, 0, -1)[(t // 6) % 8]
        beat = t % 12 < 9  # Short bursts of typing with a breath between them.
        return Pose(
            lift=2,
            left=-(t % 2) if beat else 0,
            right=-((t + 1) % 2) if beat else 0,
            look=glance,
            mood="blink" if blink else "down",
        )
    if job == "audit":
        return Pose(look=1 if t % 64 < 32 else -1, right=-1, mood="blink" if blink else "open")
    if job == "wait":
        sip = t % 56 in range(40, 50)
        return Pose(
            lean=-1,
            right=-2 if sip else 0,
            look=(1, 1, 0, -1)[(t // 14) % 4],
            mood="blink" if blink or sip else "open",
        )
    if job == "fail":
        return Pose(lift=2, lean=(-1, 1, -1, 0)[t % 4] if t % 32 < 4 else 0, mood="cross")
    if job == "idle":
        return Pose(squash=int(t % 24 >= 12), left=1, right=1, mood="sleep")
    step = t % 34
    if step < len(_JUMP):
        up = _JUMP[step] > 0
        return Pose(_JUMP[step], _JUMP_SQUASH[step], 0, -3 if up else 1, -3 if up else 1)
    return Pose(left=-(t // 3 % 2), right=-((t // 3 + 1) % 2))


def _body(g: Grid, body: Body, ink: Ink, pose: Pose, arms: bool) -> tuple[int, int]:
    """Draw arms and body; return the stage position of body pixel (0, 0)."""
    rows = list(body.art)
    if pose.squash > 0:
        del rows[body.seam]
    elif pose.squash < 0:
        rows.insert(body.seam, rows[body.seam])
    x = BODY_X + pose.lean
    y = BODY_Y + len(body.art) - len(rows) - pose.lift
    left, right, arm_y = body.arms
    for col, offset in ((left, pose.left), (right, pose.right)) if arms else ():
        _art(g, x + col, y + arm_y + offset, (body.arm[0], body.arm[0], body.arm[1]), ink)
    _art(g, x, y, rows, ink)
    return x, y


def _eyes(g: Grid, name: str, body: Body, x: int, y: int, pose: Pose) -> None:
    for side, (ex, ey) in enumerate(body.eyes):
        px, py = x + ex + pose.look, y + ey
        close = px - 1 + side  # Narrow faces spread closed eyes apart.
        if pose.mood == "cross":
            at = close if name == "Antigravity" else px
            _art(g, at, py, ("e.e", ".e.", "e.e"), {"e": body.eye})
        elif pose.mood == "sleep" and name == "Antigravity":
            _art(g, close, py + 1, ("e.e", ".e."), {"e": body.eye})
        elif pose.mood == "sleep":
            _art(g, px - 1, py + 1, ("e..e", ".ee."), {"e": body.eye})
        elif pose.mood == "blink":
            lid = "ee" if name == "Antigravity" else "eee"
            _art(g, px - int(name in ("Codex", "Cursor")), py + 2, (lid,), {"e": body.eye})
        elif name == "Codex":  # The `>_` prompt is its face.
            shape = (("e..", ".e.", "..e", ".e.", "e.."), ("....", "....", "....", "....", "eeee"))
            _art(g, px - side, py, shape[side], {"e": body.eye})
        elif name == "Cursor":
            _art(g, px, py, (".ee", ".ee", "ee.", "ee."), {"e": body.eye})
        else:
            drop = int(pose.mood == "down" and name == "Claude")
            _art(g, px, py + drop, ("ee", "ee", "ee"), {"e": body.eye})


def _dome(g: Grid, x0: int, x1: int, brim: int, insets: tuple[int, ...], ink: Ink) -> None:
    """Chunky knit crown: offset courses of stitches, with a shaded plane on the left."""
    for k, inset in enumerate(insets, 1):
        course = (k - 1) // 2
        for x in range(x0 + inset, x1 - inset + 1):
            seam = (x - x0 + course * 2) % 4 == 3
            shade = x < x0 + max(inset, 1) + 2
            _put(g, x, brim - k, ink["c" if shade and seam else "b" if shade or seam else "a"])


def _hat(g: Grid, job: str, body: Body, x: int, y: int, t: int) -> None:
    ink = HATS[job]
    x0, x1, row = body.hat
    x0, x1, brim = x + x0, x + x1, y + row
    mid, width = (x0 + x1) // 2, x1 - x0 + 1
    for col in range(x0, x1 + 1):  # Contact shadow on the forehead.
        _tint(g, col, brim + 1, DARK_LINE, 0.42)
    if job == "wait":
        _dome(g, x0, x1, brim - 1, (0, 0, 1, 3), ink)
        for col in range(x0, x1 + 1):
            lit = col >= x0 + 2
            _put(g, col, brim - 1, ink["e" if lit else "b"] if col % 2 else ink["b"])
            _put(g, col, brim, ink["a" if lit else "c"] if col % 2 else ink["c"])
        _art(g, mid - 1, brim - 7, (".ee.", "aeee", "baea", "cbbc"), ink)
    elif job == "audit":
        pinch = range(mid - 1, mid + 3) if width > 12 else range(mid, mid + 2)
        for k, lo in enumerate((1, 1, 1, 2, 2 if width < 13 else 3), 1):
            for col in range(x0 + lo, x1 - lo + 1):
                tone = "b" if col < x0 + lo + 3 else "a"
                if k == 1:
                    tone = "c"
                elif k == 5 and col in pinch:  # The pinch in the crown.
                    continue
                elif k == 4 and col in pinch:
                    tone = "b"
                _put(g, col, brim - k, ink[tone])
        for col in range(x0 - 2, x1 + 3):
            _put(g, col, brim, ink["b" if col < x0 + 2 else "e"])
        for col in range(x0 - 1, x1 + 2):
            _put(g, col, brim + 1, ink["c"])
    else:
        for k, (lo, hi) in enumerate(((1, 0), (2, 0), (width // 4, 0), (width // 2, 0)), 1):
            for col in range(x0 + lo, x1 - hi + 1):
                stripe = (col - k) % 6 < 2
                dark = col < x0 + lo + 2
                _put(g, col, brim - 1 - k, ink["c" if dark else "b" if stripe else "a"])
        sway = (0, 0, 1, 1)[(t // 6) % 4]
        _art(g, x1 - 1, brim - 5, ("aaa.", ".aaa", ".aba", ".aba", ".aba"), ink)
        _art(g, x1 + sway, brim - 1, (".ee.", "eeee", "seee", ".ss."), {**ink, "s": "b9b6ad"})
        for col in range(x0, x1 + 1):
            _put(g, col, brim - 1, "b9b6ad" if col < x0 + 2 else ink["e"])
            _put(g, col, brim, "8f8c86" if col < x0 + 2 else "c9c6bd")


def _headphones(g: Grid, body: Body, x: int, y: int, color: str) -> None:
    x0, x1, _ = body.hat
    ear = y + body.hat[2] + 1
    x0, x1, top = x + x0, x + x1, y - 2
    for col in range(x0 + 2, x1 - 1):
        _put(g, col, top, METAL["b" if col < x0 + 6 else "a"])
        _put(g, col, top + 1, METAL["d"])
    for col, tone in ((x0, "c"), (x0 + 1, "b"), (x1 - 1, "a"), (x1, "b")):
        _put(g, col, top + 1, METAL[tone])
    for row in range(top + 2, ear):
        _put(g, x0 - 1, row, METAL["c"])
        _put(g, x1 + 1, row, METAL["b"])
    ink = {"a": color, "b": mix(color, "ffffff", 0.45), "d": mix(color, "000000", 0.45)}
    _art(g, x0 - 3, ear, (".aa", "dba", "dba", "dba", ".da"), ink)
    _art(g, x1 + 1, ear, ("aa.", "aba", "aba", "aba", "ad."), ink)


def _laptop(g: Grid, t: int, color: str, broken: bool) -> None:
    x0, x1, top = 6, 21, 15
    if not broken:  # Screen light spills up onto whoever is typing.
        for k, amount in enumerate((0.38, 0.18), 1):
            for col in range(x0 + k, x1 - k + 1):
                _tint(g, col, top - k, color, amount + (0.06 if t % 7 == 0 else 0))
    for row in range(top, FLOOR):
        for col in range(x0, x1 + 1):
            tone = "c" if col < x0 + 2 else "b"
            if (col - x0) + (row - top) in (15, 16):  # One soft diagonal sheen across the lid.
                tone = "a"
            _put(g, col, row, METAL[tone])
    for col in range(x0, x1 + 1):
        _put(g, col, top, METAL["d"] if broken else mix(color, "ffffff", 0.4))
        _put(g, col, FLOOR - 1, METAL["d"])
    for col in range(x0 - 3, x1 + 4):
        _put(g, col, FLOOR, METAL["c" if col < x0 + 1 else "a"])
    if broken:
        _art(g, 13, top + 1, ("rr", "rr", "..", "rr"), {"r": color})
        crack = ((7, 0), (8, 1), (8, 2), (9, 3), (19, 0), (18, 1), (19, 2), (18, 3), (17, 4))
        for col, row in crack:
            _put(g, col, top + row, DARK_LINE)
    else:
        logo = ("c.....", ".c....", "c..ccc")
        _art(g, 11, top + 1, logo, {"c": mix(color, "ffffff", 0.25)})


def _rising(g: Grid, t: int, color: str, bg: str) -> None:
    """Lines of code drift off the screen on both sides and fade out."""
    for i, (x, size, lag) in enumerate(((0, 3, 0), (23, 4, 9), (2, 2, 17), (24, 2, 23))):
        age = (t + lag) % 30
        if age < 22:
            y = 12 - age // 2
            fade = 0.12 + 0.72 * (age / 22)
            for k in range(size):
                shade = mix(color, "ffffff", 0.3) if (k + i) % 3 == 0 else color
                _put(g, x + k, y, mix(shade, bg, fade))


def _magnifier(g: Grid, body: Body, ink: Ink, x: int, y: int, t: int, color: str) -> None:
    left, right = body.eyes
    step = t % 64  # Hold on one eye, glide, hold on the other, glide back.
    go = max(0.0, min(1.0, (step - 24) / 8)) if step < 56 else 1 - (step - 56) / 8
    ease = (1 - math.cos(go * math.pi)) / 2
    cx = round(x + right[0] + 1 + (left[0] - right[0]) * ease)
    cy = y + right[1] + 1
    rim, dark = color, mix(color, "000000", 0.45)
    for j in range(-4, 5):
        for i in range(-4, 5):
            dist = i * i + j * j
            if dist <= 12:
                under = g[cy + j][cx + i] if 0 <= cx + i < STAGE_W else None
                _put(g, cx + i, cy + j, mix(under or "26312f", "dffcf5", 0.24))
            elif dist <= 20:
                _put(g, cx + i, cy + j, dark if i + j > 2 else rim)
    if go in (0.0, 1.0):  # Settled on an eye: the glass shows it enlarged.
        glass = mix(ink[body.face], "dffcf5", 0.18)
        for j in range(-3, 4):
            for i in range(-3, 4):
                if i * i + j * j <= 12:
                    _put(g, cx + i, cy + j, glass)
        pupil = "ffffff" if body.eye != "ffffff" else DARK_LINE
        big = (".ee.", "eeee", "epee", "eeee", ".ee.")
        if body.eye == "ffffff":
            big = (".ee.", "eeee", "eppe", "eppe", ".ee.")
        _art(g, cx - 1, cy - 2, big, {"e": body.eye, "p": pupil})
    _put(g, cx - 2, cy - 2, "ffffff")
    _put(g, cx - 1, cy - 3, "ffffff")
    for k in range(4):
        _put(g, cx + 3 + k, cy + 4 + k, "b98a5a")
        _put(g, cx + 4 + k, cy + 4 + k, "7d5836")


def _mug(g: Grid, x: int, y: int, arm: int, t: int, color: str, bg: str) -> None:
    left, top = x + 18, y + 7 + arm
    ink = {"a": color, "b": mix(color, "000000", 0.25), "e": mix(color, "ffffff", 0.5),
           "k": "4a2d1c", "w": "fff6e4"}
    cup = ("ekkkka..", "baaaaaaa", "bawwaa.a", "bawwaaaa", "baaaaa..", ".bbbb...")
    _art(g, left, top, cup, ink)
    for i, col in enumerate((left + 1, left + 4)):
        for k in range(4):
            bend = round(math.sin((t / 3) + k * 1.1 + i * 2))
            _put(g, col + bend, top - 2 - k, mix("f4efe6", bg, 0.35 + k * 0.17))


def _smoke(g: Grid, t: int, color: str, bg: str) -> None:
    puffs = (("ab", "bb"), (".aa.", "aabb", "bbbb", ".bb."), (".aaa.", "aaabb", "abbbb", ".bbb."))
    for i, lag in enumerate((0, 11, 22)):
        age = (t + lag) % 33
        x = 21 + round(math.sin(age / 5 + i) * 1.4)
        fade = 0.1 + 0.8 * age / 33
        ink = {"a": mix("b9bbb9", bg, fade), "b": mix("858886", bg, fade)}
        _art(g, x, 12 - age // 2, puffs[min(2, age // 9)], ink)
    if t % 9 < 4:  # Sparks jump from the crack.
        reach = t % 9
        for dx, dy in ((-1, -1), (1, -1), (0, -2)):
            _put(g, 5 + dx * reach, 13 + dy * reach // 2, "ffe08a" if reach < 2 else color)


def _shades(g: Grid, body: Body, x: int, y: int, t: int) -> None:
    (lx, ly), (rx, _) = body.eyes
    top, x0, x1 = y + ly, x + lx - 2, x + rx + 4
    for col in range(x0 - 1, x1 + 1):
        _put(g, col, top, DARK_LINE)
    lens = ("ff9fc6", "e477c8", "a765d8", "6d5bd0")
    sweep = t % 34 - 12
    for start in (x0, x1 - 6):
        for j in range(4):
            for i in range(6):
                if j == 3 and i in (0, 5):
                    continue
                tone = lens[min(3, (i + j) // 2)]
                if (start - x0) + i + j in (sweep, sweep + 1):
                    tone = "fff4fb"
                _put(g, start + i, top + 1 + j, tone)


def _confetti(g: Grid, t: int) -> None:
    step = t % 34 - 3
    if step < 0:
        return
    for i in range(18):
        angle = (i * 2.39996) % (2 * math.pi)
        speed = 0.55 + (i * 7 % 5) * 0.16
        px = 13.5 + math.cos(angle) * speed * min(step, 14) * 1.35
        py = 9 - abs(math.sin(angle)) * speed * 6 + 0.035 * step * step + (i % 3) - 1
        if step * speed > 2 and py < FLOOR and g[max(0, int(py))][int(px) % STAGE_W] is None:
            _put(g, round(px), round(py), CONFETTI[i % len(CONFETTI)])


def _snooze(g: Grid, t: int, color: str, bg: str) -> None:
    for lag in (0, 16):
        age = (t + lag) % 32
        if age < 16:
            _art(g, 25, 6 - age // 8, ("zzz", ".z.", "zzz"), {"z": mix(color, bg, 0.35)})
        else:
            art = ("zzzz", "..z.", ".z..", "zzzz")
            _art(g, 23, 1 - (age - 16) // 8, art, {"z": mix(color, bg, (age - 16) / 24)})


def stage(name: str, job: str, frame: int, color: str, palette: Palette) -> Grid:
    """Compose one animated figure, back to front, on a transparent 28 x 22 pixel stage."""
    g: Grid = [[None] * STAGE_W for _ in range(STAGE_H)]
    body = BODIES[name]
    ink = {**body.ink, **(body.light if palette["light"] else {})}
    t = frame + list(BODIES).index(name) * 11
    bg = palette["bg"]
    pose = _pose(job, t)
    if body.hover:
        pose.lift += body.hover + int(t % 16 < 8 and job not in ("code", "fail"))

    trim = 4 + pose.lift
    for col in range(trim, STAGE_W - trim):
        _put(g, col, FLOOR, palette["shadow"])
    if job == "done" and t % 34 in (8, 9, 10):  # Dust where it lands.
        spread = t % 34 - 8
        for col in (3 - spread, 5 - spread, 22 + spread, 24 + spread):
            _put(g, col, FLOOR - 1 - (col + spread) % 2, palette["edge"])

    if job == "code":
        _rising(g, t, color, bg)
    x, y = _body(g, body, ink, pose, arms=job not in ("code", "fail"))
    if job != "done":
        _eyes(g, name, body, x, y, pose)

    if job == "code":
        _headphones(g, body, x, y, color)
        _laptop(g, t, color, broken=False)
    elif job == "audit":
        _hat(g, job, body, x, y, t)
        _magnifier(g, body, ink, x, y, t, color)
    elif job == "wait":
        _hat(g, job, body, x, y, t)
        _mug(g, x, y, pose.right, t, color, bg)
    elif job == "fail":
        _laptop(g, t, color, broken=True)
        x0 = x + body.hat[0] + 1  # A plaster on the forehead.
        _art(g, x0, y + 1, ("www.", ".wpw", "..ww"), {"w": "f3e6cf", "p": "c9a887"})
        _smoke(g, t, color, bg)
    elif job == "idle":
        _snooze(g, t, color, bg)
        _hat(g, job, body, x, y, t)
    else:
        _shades(g, body, x, y, t)
        _confetti(g, t)

    if job in ("code", "fail"):  # Hands rest on the keyboard edge, in front of the lid.
        for col, offset in ((4, pose.left), (21, pose.right)):
            hand = body.arm[0]
            _art(g, col, 18 + min(0, offset), (hand, body.arm[1]), ink)
    return g


_DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
_BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


def _tree(x: float, y: float, foot: float, root: int, height: int) -> bool:
    down = y - (foot - height)
    tier = down % 5
    return 0 <= down <= height and abs(x - root) <= 0.6 + tier * 0.75 + down * 0.16


@lru_cache(maxsize=4)
def _hills(cols: int, rows: int) -> tuple[tuple[int, ...], ...]:
    """Dot masks for the still part of the scene, worked out once per terminal size."""
    w, h = cols * 2, rows * 4
    cells = [[0] * cols for _ in range(rows)]
    trees = [(i * 37 + (i * i * 13) % 29, 9 + i * 7 % 6) for i in range(w // 37 + 1)]
    for x in range(w):
        far = h * 0.50 - 4.5 * math.sin(x / 17) - 3.0 * math.sin(x / 7.3 + 1)
        near = h * 0.74 - 3.6 * math.sin(x / 26 + 2) - 1.6 * math.sin(x / 11)
        for y in range(h):
            if y >= near:
                tone = max(0.3, 0.95 - (y - near) * 0.09)
            elif any(_tree(x, y, near + 1, root, tall) for root, tall in trees):
                tone = 0.75
            elif y >= far:
                tone = max(0.1, 0.62 - (y - far) * 0.075)
            else:
                tone = 0.0
            if tone * 16 > _BAYER[y % 4][x % 4] + 0.5:
                cells[y // 4][x // 2] |= _DOTS[y % 4][x % 2]
    return tuple(tuple(line) for line in cells)


def landscape(cols: int, rows: int, frame: int) -> list[str]:
    """Dithered night hills in braille: two by four dots per cell, so it stays behind the cast."""
    w, h = cols * 2, rows * 4
    cells = [list(line) for line in _hills(cols, rows)]
    for i in range(cols // 5):  # A few stars, each blinking on its own clock.
        sx, sy = (i * 61 + 17) % w, (i * i * 7 + i * 3) % max(1, int(h * 0.36))
        if (frame // 6 + i * 5) % 17 > 1:
            cells[sy // 4][sx // 2] |= _DOTS[sy % 4][sx % 2]
    return ["".join(chr(0x2800 + dots) if dots else " " for dots in line) for line in cells]
