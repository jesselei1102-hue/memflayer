"""What memflayer may write where the operator has files of their own.

`init` copied the template over whatever was there, and the adapters wrote their files whole.
Installed into an existing project it replaced seven files, `.gitignore` among them, with no
backup and exit 0. Three rules now:

- A text file both write in (AGENTS.md, CLAUDE.md, .gitignore) gets a marked block; what is
  outside the block is the operator's.
- A hook config both write in keeps every entry that does not run memflayer's own script.
- Anything else that is there and is not memflayer's is named, and nothing at all is written.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

MARKDOWN = ("<!-- memflayer:start -->", "<!-- memflayer:end -->")
GITIGNORE = ("# memflayer:start", "# memflayer:end")
BLOCK_FILES = {"AGENTS.md": MARKDOWN, "CLAUDE.md": MARKDOWN, ".gitignore": GITIGNORE}
FORMER_MARKERS = {
    MARKDOWN: ("<!-- agentroot:start -->", "<!-- agentroot:end -->"),
    GITIGNORE: ("# agentroot:start", "# agentroot:end"),
}
"""The block markers before the rename to memflayer: a block between them is taken as ours
and rewritten between the current ones, so a workspace from then upgrades in place."""

HOOK_CONFIGS = {
    "cursor": ".cursor/hooks.json",
    "codex": ".codex/hooks.json",
    "claude": ".claude/settings.json",
    "antigravity": ".agents/hooks.json",
    "qoder": ".qoder/hooks.json",
}
HOOK_DIRS = {
    "cursor": ".cursor",
    "codex": ".codex",
    "claude": ".claude",
    "antigravity": ".agents",
    "qoder": ".qoder",
}
_HOOK_END = r"""\.(?:py|sh|cmd)(?=$|[\s"'])"""
_ANTIGRAVITY_HOOK_RE = re.compile(
    r"""(?:^|[\s"'])(?:\.agents/|\./)?hooks/write-trace""" + _HOOK_END
)
_OURS = "traces.hook"
"""In every hook script a memflayer ever installed, the retired wrappers included."""
_BACKUP = "before-memflayer"


class RefusedError(Exception):
    """Writing would lose something of the operator's, so nothing was written."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = tuple(problems)


def read_exact(path: Path) -> str:
    """The text as it is on disk, line endings included."""
    return path.read_bytes().decode("utf-8")


def is_ours(script: Path) -> bool:
    try:
        return _OURS in read_exact(script)
    except (OSError, UnicodeError):
        return False


# --- blocks ------------------------------------------------------------------


def block_body(text: str, markers: tuple[str, str]) -> str | None:
    """What is between the markers, or None where there is no whole block."""
    found = _block_lines(text, markers)
    if found is None:
        return None
    first, last = found
    return "".join(text.splitlines(keepends=True)[first + 1 : last])


def write_block(
    path: Path,
    body: str,
    markers: tuple[str, str],
    *,
    generated: str | None = None,
    known: Iterable[str] = (),
) -> None:
    """Put `body` in the file's block, leaving the rest of the file as it is.

    A file from before blocks is memflayer's where it holds one of the `known` texts whole.
    One that has the `generated` heading and none of them was edited or is from another
    version: which lines are the operator's cannot be told, so it is copied aside first.
    """
    start, end = markers
    old = read_exact(path) if path.is_file() else ""
    newline = ("\r\n" if "\r\n" in old else "\n") if old else os.linesep
    block = f"{start}\n{body.rstrip()}\n{end}\n".replace("\n", newline)
    found = _block_lines(old, markers)
    if found is not None:
        first, last = found
        lines = old.splitlines(keepends=True)
        new = "".join(lines[:first]) + block + "".join(lines[last + 1 :])
    elif not old.strip():
        new = block
    elif generated is not None and generated in old.splitlines():
        for text in known:
            whole = text.rstrip().replace("\n", newline)
            if whole in old:
                before, _, after = old.partition(whole)
                new = before + block + after.removeprefix(newline)
                break
        else:
            backup = _unused_backup(path)
            backup.write_bytes(path.read_bytes())
            sys.stderr.write(
                f"note: {path.name} was generated and then changed, or is from another "
                f"version; it is saved as {backup.name}. Copy what is yours back into "
                f"{path.name}, outside the memflayer block.\n"
            )
            new = block
    else:
        gap = newline if old.endswith(("\n", "\r")) else newline * 2
        new = old + gap + block
    if new != old:
        path.write_bytes(new.encode("utf-8"))


def lacks_lines(path: Path, source: Path) -> bool:
    """Whether `path` is without any of `source`'s lines."""
    try:
        present = set(read_exact(path).splitlines())
    except (OSError, UnicodeError):
        return True
    return not set(read_exact(source).splitlines()) <= present


def merge_gitignore(path: Path, source: Path) -> None:
    """Add the template's lines as a block; a line of the operator's is never dropped."""
    if lacks_lines(path, source) or _has_former_block(path, GITIGNORE):
        write_block(path, source.read_text(encoding="utf-8"), GITIGNORE)


def _block_lines(text: str, markers: tuple[str, str]) -> tuple[int, int] | None:
    """Where the block is, between the current markers or else the former ones."""
    lines = [line.rstrip() for line in text.splitlines()]
    for start, end in (markers, FORMER_MARKERS.get(markers, markers)):
        if lines.count(start) == 1 and lines.count(end) == 1:
            first, last = lines.index(start), lines.index(end)
            return (first, last) if first < last else None
    return None


def _has_former_block(path: Path, markers: tuple[str, str]) -> bool:
    former = FORMER_MARKERS.get(markers)
    try:
        return former is not None and former[0] in read_exact(path).splitlines()
    except (OSError, UnicodeError):
        return False


def _unused_backup(path: Path) -> Path:
    backup, number = path.with_name(f"{path.name}.{_BACKUP}"), 1
    while backup.exists():
        number += 1
        backup = path.with_name(f"{path.name}.{_BACKUP}-{number}")
    return backup


# --- hook configs ------------------------------------------------------------


def merge_hook_entries(
    existing: Mapping[str, Any],
    ours: Iterable[tuple[str, dict[str, Any]]],
    *,
    harness: str,
) -> dict[str, Any]:
    """The operator's entries, then memflayer's as they are to be wired now."""
    merged = {
        event: [kept for entry in entries or [] if (kept := _without_ours(entry, harness))]
        for event, entries in existing.items()
    }
    for event, entry in ours:
        merged.setdefault(event, []).append(entry)
    return {event: entries for event, entries in merged.items() if entries}


def _without_ours(entry: Any, harness: str) -> Any:
    """The entry less what runs this harness's Trace hook; None when nothing is left."""
    if not isinstance(entry, dict):
        return entry
    if runs_trace_hook(entry.get("command"), harness):
        return None
    nested = entry.get("hooks")
    if not isinstance(nested, list):
        return entry
    kept = [
        hook
        for hook in nested
        if not (isinstance(hook, dict) and runs_trace_hook(hook.get("command"), harness))
    ]
    if len(kept) == len(nested):
        return entry
    return {**entry, "hooks": kept} if kept else None


def runs_trace_hook(command: object, harness: str) -> bool:
    normalized = str(command or "").replace("\\", "/")
    if harness == "antigravity":
        return _ANTIGRAVITY_HOOK_RE.search(normalized) is not None
    folder = HOOK_DIRS.get(harness, f".{harness}")
    script = re.escape(f"{folder}/hooks/write-trace")
    return re.search(r"""(?:^|[\s/"'])""" + script + _HOOK_END, normalized) is not None


def read_config(path: Path) -> dict[str, Any]:
    """An unreadable config is the operator's; never silently replace it."""
    if not path.is_file():
        return {}
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must be a JSON object")
    return loaded


def write_config(path: Path, config: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --- checks made before the first write --------------------------------------


def path_problem(root: Path, name: str) -> str | None:
    """Why the file `name` cannot be written under `root`, whatever it holds."""
    path = root / name
    for part in reversed(path.relative_to(root).parents):
        folder = root / part
        if os.path.lexists(folder) and not folder.is_dir():
            return f"{part.as_posix()}: is not a folder"
    if not path.resolve().is_relative_to(root.resolve()):
        return f"{name}: is a link that leads out of this folder"
    if os.path.lexists(path) and not path.is_file():
        return f"{name}: is not a file"
    return None


def harness_problems(root: Path, harnesses: Iterable[str]) -> list[str]:
    """What stops these harnesses' files being written without losing the operator's."""
    chosen = tuple(harnesses)
    problems: list[str] = []
    for name, markers in BLOCK_FILES.items():
        if name == "CLAUDE.md" and "claude" not in chosen:
            continue
        if problem := path_problem(root, name) or _text_problem(root / name, markers):
            problems.append(problem)
    if "claude" in chosen:
        skill = ".claude/skills/brain/SKILL.md"
        if blocked := path_problem(root, skill):
            problems.append(blocked)
        elif (root / skill).is_file():
            try:
                read_exact(root / skill)
            except UnicodeError:
                problems.append(f"{skill}: not UTF-8")
    for harness, name in HOOK_CONFIGS.items():
        # An unchosen harness's config is only read, by preflight: it must still parse.
        problem = _config_problem(root / name, name, harness=harness)
        if harness in chosen:
            script = f"{HOOK_DIRS[harness]}/hooks/write-trace.py"
            problem = path_problem(root, name) or problem
            if blocked := path_problem(root, script):
                problems.append(blocked)
            elif (root / script).is_file() and not is_ours(root / script):
                problems.append(f"{script}: is not memflayer's")
        if problem:
            problems.append(problem)
    return problems


def _text_problem(path: Path, markers: tuple[str, str]) -> str | None:
    if not path.is_file():
        return None
    try:
        text = read_exact(path)
    except UnicodeError:
        return f"{path.name}: is not UTF-8, so a block cannot be added safely"
    lines = {line.rstrip() for line in text.splitlines()}
    every = {*markers, *FORMER_MARKERS.get(markers, ())}
    if lines & every and _block_lines(text, markers) is None:
        return f"{path.name}: its memflayer:start and memflayer:end lines are not one pair"
    return None


def _config_problem(path: Path, name: str, *, harness: str = "") -> str | None:
    if not path.is_file():
        return None
    try:
        loaded = read_config(path)
    except (OSError, ValueError):
        return f"{name}: is not a JSON object, so hooks cannot be added safely"
    if harness == "antigravity":
        spec = loaded.get("memflayer", loaded.get("agentroot"))
        if spec is None:
            return None
        if not isinstance(spec, dict) or not all(
            entries is None or isinstance(entries, list)
            for key, entries in spec.items()
            if key != "enabled"
        ):
            return (
                f"{name}: its memflayer hook spec is not lists by event, "
                "so none can be added safely"
            )
        return None
    hooks = loaded.get("hooks")
    if hooks is None:
        return None
    if not isinstance(hooks, dict) or not all(
        entries is None or isinstance(entries, list) for entries in hooks.values()
    ):
        return f"{name}: its hooks are not lists by event, so none can be added safely"
    return None
