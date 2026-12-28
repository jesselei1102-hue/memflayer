"""Short-lived gate and merge signals for the read-only board."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import Literal

from brain.sprint import Sprint, write_json

if sys.platform != "win32":
    import fcntl


@contextmanager
def activity(sprint: Sprint, task_id: str, stage: Literal["gate", "merge"]) -> Iterator[None]:
    """The caller holds @exclusive. A failed signal must never change the command."""
    if sys.platform == "win32":
        yield
        return

    path = sprint.folder / "activity.json"
    try:
        write_json(path, {"task": task_id, "stage": stage})
        marker = path.open("rb")
    except OSError:
        yield
        return

    with marker:
        with suppress(OSError):
            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            with suppress(OSError):
                path.unlink()


def current_activity(sprint: Sprint) -> tuple[str, str] | None:
    """Only a locked marker counts. Even a killed command releases its lock."""
    if sys.platform == "win32":
        return None
    path = sprint.folder / "activity.json"
    try:
        if not path.is_file() or path.is_symlink():
            return None
        with path.open("rb") as marker:
            try:
                fcntl.flock(marker, fcntl.LOCK_SH | fcntl.LOCK_NB)
                return None
            except BlockingIOError:
                data = json.load(marker)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        task, stage = data.get("task"), data.get("stage")
        if isinstance(task, str) and task and stage in ("gate", "merge"):
            return task, stage
    return None
