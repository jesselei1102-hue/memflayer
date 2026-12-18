"""Brain mode: one agent plans a sprint, workers on other harnesses code and audit.

A worker runs in a folder of its own (a worktree of the target repo). That folder holds a
pointer file naming the main workspace, so its hooks and `./mem` record there: one Journal,
one Memory, whichever folder the worker ran in.
"""

from __future__ import annotations

from pathlib import Path

POINTER = ".memflayer-main"
"""File in a worker folder whose one line is the main workspace's absolute path."""


def main_workspace(folder: Path) -> Path:
    """The workspace `folder` records into: the pointer's target, else `folder` itself.

    The pointer is looked for in `folder` and its parents, because a hook's cwd follows the
    agent's shell into subfolders. It wins over a folder that looks like a workspace: a
    worktree of the workspace has its own System.md and memory/.
    """
    for candidate in (folder, *folder.parents):
        pointer = candidate / POINTER
        if pointer.is_file():
            target = pointer.read_text(encoding="utf-8").strip()
            if target:
                return Path(target)
    return folder
