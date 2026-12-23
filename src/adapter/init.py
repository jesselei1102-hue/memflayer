"""Stand a portable workspace from the extracted template."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

from adapter.antigravity import materialize_antigravity
from adapter.claude import materialize_claude
from adapter.codex import materialize_codex, write_agents_md
from adapter.cursor import materialize_cursor
from adapter.qoder import materialize_qoder
from adapter.framework import FRAMEWORK_ROOT
from adapter.goal import GOAL, ROLE, write_goal
from adapter.operator_files import RefusedError, harness_problems, merge_gitignore, path_problem
from adapter.vendor import STAMP_NAME, mark_launchers_executable, write_stamp

_TEMPLATE = FRAMEWORK_ROOT / "template"
_NOT_COPIED = ("__pycache__", ".DS_Store")
HOOKED = ("cursor", "codex", "claude", "antigravity", "qoder")
"""The harnesses memflayer has a hook adapter for: their sessions are recorded."""
RULES_ONLY = "other"
"""Any other agent that reads `AGENTS.md`: it gets the rules and no hooks."""
_MATERIALIZERS = {
    "cursor": materialize_cursor,
    "codex": materialize_codex,
    "claude": materialize_claude,
    "antigravity": materialize_antigravity,
    "qoder": materialize_qoder,
    RULES_ONLY: write_agents_md,
}


def init_workspace(
    dest: Path,
    *,
    template: Path | None = None,
    harness: str = "cursor",
    goal: str | None = None,
) -> None:
    """Copy the portable template into dest and materialize the specified harness adapter.

    `dest` may hold a project. Raises `RefusedError`, having written nothing, when a file of the
    project's would be lost; a file both write in gets a block (`adapter.operator_files`).
    `goal` goes into Goal.md; without it Goal.md says `(not set)` and the agent asks.
    """
    if harness not in _MATERIALIZERS:
        # Falling back to Cursor stood the wrong workspace without a word.
        expected = ", ".join(_MATERIALIZERS)
        raise ValueError(f"unknown harness {harness!r}; expected one of {expected}")
    dest = dest.resolve()
    for marker in (GOAL, ROLE):
        if (dest / marker).is_file():
            raise FileExistsError(dest / marker)
    source = (template or _TEMPLATE).resolve()
    items = list(_template_items(source))
    if problems := _problems(dest, source, items, harness):
        raise RefusedError(problems)
    dest.mkdir(parents=True, exist_ok=True)
    for relative in items:
        original, target = source / relative, dest / relative
        if original.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target)
        elif relative.as_posix() == ".gitignore":
            merge_gitignore(target, original)

    # The template carries the runtime packages verbatim; only the provenance of
    # this particular copy has to be recorded here.
    if (dest / "src").is_dir() and (source / "src").is_dir():
        write_stamp(dest, framework_root=source.parent)
    mark_launchers_executable(dest)
    if goal and goal.strip():
        write_goal(dest, goal)

    _MATERIALIZERS[harness](dest)


def _template_items(source: Path) -> Iterator[Path]:
    """The template's folders and files, parents first, without any run state."""
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if any(part in _NOT_COPIED for part in relative.parts) or path.suffix == ".pyc":
            continue
        # memory/traces/ holds run state. A hook run with its cwd inside template/ took
        # it for a workspace and staged a run there, which init then copied into every
        # new workspace; only the placeholder belongs to the template.
        if relative.parts[:2] == ("memory", "traces") and relative.parts[2:] not in (
            (),
            (".gitkeep",),
        ):
            continue
        # The Journal, written the same way, holds conversation text.
        if relative.parts[:2] == ("memory", "journal"):
            continue
        yield relative


def _problems(dest: Path, source: Path, items: list[Path], harness: str) -> list[str]:
    """Every reason init would lose something, all found before it writes anything."""
    if dest.exists() and not dest.is_dir():
        return [f"{dest.name}: is not a folder"]
    if problem := _shared_folder(dest):
        return [problem]
    problems: list[str] = []
    files = [item for item in items if (source / item).is_file()]
    packages = {item.parts[1] for item in files if item.parts[0] == "src" and len(item.parts) > 2}
    taken: set[str] = set()
    for package in sorted(packages):
        folder = dest / "src" / package
        if not folder.is_dir():
            continue
        # The whole folder becomes the runtime's, and an upgrade replaces it whole.
        wanted = _contents(source / "src" / package)
        if _contents(folder) != wanted:
            taken.add(package)
            problems.append(f"src/{package}: is the project's, and memflayer's runtime needs it")
    for item in files:
        name, target = item.as_posix(), dest / item
        if len(item.parts) > 2 and item.parts[0] == "src" and item.parts[1] in taken:
            continue
        if problem := path_problem(dest, name):
            problems.append(problem)
        elif (
            target.is_file()
            and name != ".gitignore"
            and item.name != ".gitkeep"
            and target.read_bytes() != (source / item).read_bytes()
        ):
            problems.append(f"{name}: is the project's")
    if packages:
        stamp = f"src/{STAMP_NAME}"
        if problem := path_problem(dest, stamp):
            problems.append(problem)
        elif (dest / stamp).is_file():
            problems.append(f"{stamp}: is there already")
    problems.extend(harness_problems(dest, (harness,)))
    return list(dict.fromkeys(problems))


def _shared_folder(dest: Path) -> str | None:
    """The home folder or a drive's root holds everything else too; a workspace needs its own.

    `npx memflayer` sets up the folder the terminal is in, and a new terminal opens at home.
    """
    if dest == Path(dest.anchor):
        return f"{dest}: is the root of the disk; a workspace needs a folder of its own"
    if dest == Path.home().resolve():
        return f"{dest}: is your home folder; a workspace needs a folder of its own"
    return None


def _contents(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
        and path.suffix != ".pyc"
        and not any(part in _NOT_COPIED for part in path.parts)
    }
