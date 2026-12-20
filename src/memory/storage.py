"""Serialize read-modify-write operations and publish whole files."""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import ParamSpec, TypeVar

_P = ParamSpec("_P")
_T = TypeVar("_T")
_held: ContextVar[frozenset[Path]] = ContextVar("held", default=frozenset())


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Nested commands share the lock. Closing the descriptor releases it even on exit."""
    path = path.resolve()
    if path in _held.get():
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep one inode: unlinking after unlock would split queued writers across locks.
    with path.open("a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
        token = _held.set(_held.get() | {path})
        try:
            yield
        finally:
            _held.reset(token)


def serialized(fn: Callable[_P, _T]) -> Callable[_P, _T]:
    """Lock the workspace before allocating IDs, resolving labels or reading the graph."""

    @wraps(fn)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _T:
        location = args[0] if args else kwargs.get("memory_dir", kwargs.get("graph_path"))
        assert isinstance(location, Path)
        directory = location.parent if location.suffix == ".yaml" else location
        with file_lock(directory / "traces" / ".memory.lock"):
            return fn(*args, **kwargs)

    return wrapped


def write_whole(path: Path, text: str, *, new: bool = False) -> None:
    """A reader sees the old file or the new one, never half of one."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        if new:
            os.link(temporary, path)  # fails if the name is taken, unlike a rename
        else:
            os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
