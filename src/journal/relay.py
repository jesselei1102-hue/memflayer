"""Relay: what another session was doing, as the hot set's `## Previous work` section.

The hot set already carries Facts, Knowledge and Skills across harnesses; what did not
cross over was the work in progress. This section is it: the most recent other session
active in the last seven days, newest turn first, in at most 4000 characters.
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from journal.store import Session, Turn, sessions
from memory.host import command
from memory.text import slug

BUDGET = 4000
"""Characters for the whole section: a cap, not a target."""
RECENT_SECONDS = 7 * 86400
"""A session quiet longer than this is not shown as previous work."""
MIN_SAID = 80
"""Less than this of the operator's message is not worth showing."""
REPLY_OPENING = 300
"""Characters shown of a reply; the operator's words are shown whole."""
SHOWN_TOOLS = 6
TOOL_CHARS = 120
MAX_FILES = 20

CALLER_ENV = (
    "CLAUDE_CODE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CURSOR_CONVERSATION_ID",
    "ANTIGRAVITY_CONVERSATION_ID",
)
"""What each harness names its session in a shell command's environment. Claude Code's
was seen in a running shell (2026-10-28); Codex's and Cursor's are named in their own code."""


def caller_session(found: Sequence[Session], *, env: Mapping[str, str]) -> str | None:
    """The session running `hot-set`: named by the harness, else the newest prompt's.

    The prompt hook writes the caller's `turn` line before the agent can run `hot-set`, so
    with no variable the newest turn is taken to be the caller's. Two agents prompting in
    the same seconds can make that wrong.
    """
    stems = {session.path.stem: session.id for session in found}
    for name in CALLER_ENV:
        value = env.get(name)
        if value and slug(value) in stems:
            return stems[slug(value)]
    # A brain-mode worker prompts often, but it never runs the operator's hot set.
    candidates = [session for session in found if not session.is_worker]
    if not candidates:
        return None
    return max(candidates, key=lambda session: session.turns[-1].at).id


def previous_work(
    workspace: Path, *, env: Mapping[str, str] | None = None, now: float | None = None
) -> Session | None:
    """The most recent session other than the caller's, if active in the last seven days."""
    found = sessions(workspace)
    caller = caller_session(found, env=os.environ if env is None else env)
    clock = now or time.time()
    for session in found:
        if session.id == caller or session.is_worker:
            continue
        return session if clock - session.last_at <= RECENT_SECONDS else None
    return None


def session_before(session: Session, found: Sequence[Session]) -> Session | None:
    """The session most recently active when `session` began: what its Previous work showed.

    A session that only said "继续" holds no task. In relay test 5 (2026-10-29) the rules
    were two sessions back, and the third and fifth agents found them by guessing which
    `journal show` to run. Worked out from the Journal, so older sessions have it too.
    """
    if not session.turns:
        return None
    start = session.turns[0].at
    earlier = [
        s
        for s in found
        if s.id != session.id and not s.is_worker and s.turns and s.turns[0].at < start
    ]
    if not earlier:
        return None
    chosen = max(earlier, key=lambda s: min(s.last_at, start))
    return chosen if start - min(chosen.last_at, start) <= RECENT_SECONDS else None


def before_line(session: Session, found: Sequence[Session], clock: float) -> str:
    """One line naming the session before `session`, or "" when there is none."""
    before = session_before(session, found)
    if before is None:
        return ""
    return (
        f"Before it: {before.harness} session {before.id}, {ago(clock - before.last_at)}. "
        f"If the task is not here, it may be there: {command(f'journal show {before.id}')}"
    )


def select_turns(turns: Sequence[Turn], hints: Sequence[str] = ()) -> list[Turn]:
    """The turns to show, in the order to fill the budget: the newest first.

    The seam for a classifier: a model that scores a turn's relevance to the task (a local
    one, or one borrowed from a harness) replaces this function and nothing else.
    """
    newest_first = list(reversed(turns))
    theirs = next((turn for turn in newest_first if turn.by_operator), None)
    if theirs is None or theirs is newest_first[0]:
        return newest_first
    # Automatic messages can be many: the operator's last is taken before the rest of them.
    others = (turn for turn in newest_first[1:] if turn is not theirs)
    return [newest_first[0], theirs, *others]


@dataclass(frozen=True)
class _Shown:
    number: int
    turn: Turn
    said: str


def render_previous(
    workspace: Path,
    *,
    env: Mapping[str, str] | None = None,
    hints: Sequence[str] = (),
    now: float | None = None,
) -> str:
    """The section as text, or "" when there is no previous work."""
    session = previous_work(workspace, env=env, now=now)
    if session is None:
        return ""
    clock = now or time.time()
    header = _header(session, clock)
    before = before_line(session, sessions(workspace), clock)
    footer = _footer(session)
    # Five line breaks join the parts, six with `before`; `_pack` counts one more per
    # turn, the last one's standing for the final newline.
    longest = max(len(_summary(session, n)) for n in {1, len(session.turns) - 1} if n > 0)
    fixed = len(header) + longest + len(footer) + 5 + (len(before) + 1 if before else 0)
    shown = _pack(session, hints, BUDGET - fixed)
    blocks = ["\n".join(_block(item)) for item in shown]
    lead = [header, _summary(session, len(shown))] + ([before] if before else [])
    parts = [*lead, "", "\n".join(blocks), "", footer]
    return "\n".join(parts).rstrip() + "\n"


def previous_data(
    workspace: Path,
    *,
    env: Mapping[str, str] | None = None,
    hints: Sequence[str] = (),
    now: float | None = None,
) -> dict[str, Any] | None:
    """The same content for `--format yaml`, under `previous_work`."""
    session = previous_work(workspace, env=env, now=now)
    if session is None:
        return None
    clock = now or time.time()
    fixed = len(_header(session, clock)) + len(_footer(session)) + 120
    shown = _pack(session, hints, BUDGET - fixed)
    before = session_before(session, sessions(workspace))
    return {
        "session": session.id,
        "before": None if before is None else {
            "session": before.id,
            "harness": before.harness,
            "show": command(f"journal show {before.id}"),
        },
        "harness": session.harness,
        "ago": ago(clock - session.last_at),
        "finished": session.finished,
        "turn_count": len(session.turns),
        "turns": [
            {
                "number": item.number,
                "said": item.said,
                "from": "operator" if item.turn.by_operator else "automatic",
                "reply": _opening(item.turn.reply) if item.turn.reply else None,
                "finished": item.turn.finished,
                "tools": [f"{tool.kind}: {tool.target}" for tool in item.turn.tools],
            }
            for item in shown
        ],
        "files_left": session.files_left[:MAX_FILES],
        "mcp_tools": session.mcp_servers,
        "show": command(f"journal show {session.id}"),
        "rule": RULE,
    }


def _pack(session: Session, hints: Sequence[str], room: int) -> list[_Shown]:
    """Fill `room` characters; the first chosen turn is always shown, cut only if alone too long."""
    numbers = {turn.id: index for index, turn in enumerate(session.turns, start=1)}
    shown: list[_Shown] = []
    used = 0
    for turn in select_turns(session.turns, hints):
        said = turn.said if turn.by_operator else _opening(turn.said)
        item = _Shown(numbers[turn.id], turn, said)
        size = len("\n".join(_block(item))) + 1
        if used + size > room:
            # The operator's last message is cut to fit rather than left out.
            spare = room - used - (size - len(said))
            first_of_theirs = turn.by_operator and not any(s.turn.by_operator for s in shown)
            if shown and (not first_of_theirs or spare < MIN_SAID):
                break
            over = used + size - room
            item = _Shown(item.number, turn, _cut_middle(said, len(said) - over))
            size = len("\n".join(_block(item))) + 1
        shown.append(item)
        used += size
    return sorted(shown, key=lambda item: item.number, reverse=True)


def _header(session: Session, clock: float) -> str:
    state = "error" if session.errored else "finished" if session.finished else "unfinished"
    return f"## Previous work — {session.harness}, {ago(clock - session.last_at)}, {state}"


def _summary(session: Session, shown: int) -> str:
    count = len(session.turns)
    which = "it is below" if count == 1 else f"the last {shown} are below"
    if count > 1 and shown == count:
        which = "all are below"
    noun = "turn" if count == 1 else "turns"
    return f"{count} {noun}; {which}. All of it: {command(f'journal show {session.id}')}"


def _footer(session: Session) -> str:
    lines: list[str] = []
    files = session.files_left[:MAX_FILES]
    if files:
        lines.append("Files it left: " + ", ".join(files))
    servers = session.mcp_servers
    if servers:
        lines.append(
            "MCP tools it used: "
            + ", ".join(servers)
            + " — if you lack one, tell the operator before continuing"
        )
    lines.append(RULE)
    return "\n".join(lines)


RULE = (
    "→ another session, maybe another agent, came before yours. When the operator asks to "
    "continue, continue from it, without asking what was being done. Open its raw transcript "
    "only if `journal show` is not enough."
)
"""Said here, not in System.md, which is at its 1000-word cap; agents follow what a command
tells them (memory.host.relay). The last clause guards the one way relay spends tokens
heavily: an agent reading a multi-megabyte session file."""


def _block(item: _Shown) -> list[str]:
    turn = item.turn
    lines = [f"[{item.number}] {sender(turn)}: {item.said}"]
    if turn.finished and turn.reply:
        lines.append(f"     {turn.harness}: {_opening(turn.reply)}")
    elif turn.finished:
        lines.append(f"     {turn.harness} (no reply recorded): {tool_summary(turn)}")
    else:
        lines.append(f"     {turn.harness} (did not finish): {tool_summary(turn)}")
    return lines


def sender(turn: Turn) -> str:
    """Who the turn's words are from, as relay and `journal show` label them."""
    return "operator" if turn.by_operator else "automatic message, not the operator's"


def tool_summary(turn: Turn) -> str:
    verbs = {"shell": "ran", "edit": "edited", "mcp": "called"}
    parts = [
        f"{verbs.get(tool.kind, tool.kind)} {_short(tool.target, TOOL_CHARS)}"
        for tool in turn.tools[:SHOWN_TOOLS]
    ]
    if len(turn.tools) > SHOWN_TOOLS:
        parts.append(f"… and {len(turn.tools) - SHOWN_TOOLS} more")
    return "; ".join(parts) if parts else "no tool calls recorded"


def _opening(reply: str) -> str:
    return _short(" ".join(reply.split()), REPLY_OPENING)


def _cut_middle(text: str, limit: int) -> str:
    """Keeps both ends: a turn's last part may be what the operator sent while it ran."""
    room = max(0, limit - 1)
    if len(text) <= room:
        return text
    tail = room // 4
    return text[: room - tail] + "…" + text[len(text) - tail :]


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def ago(seconds: float) -> str:
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{round(seconds / 60)} min ago"
    if seconds < 86400:
        return f"{round(seconds / 3600)} h ago"
    days = round(seconds / 86400)
    return f"{days} day ago" if days == 1 else f"{days} days ago"
