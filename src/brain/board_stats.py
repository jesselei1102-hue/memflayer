"""In-memory series sampled from a single sprint by the read-only board."""

from collections import deque

from brain.board_data import BoardSnapshot
from brain.sprint import STATES

_WINDOW = 180.0


class BoardStats:
    """Merge times are observations by this viewer, never inferred from run end times."""

    def __init__(self) -> None:
        self.history: deque[tuple[int, int, int]] = deque(maxlen=26)
        self._now = 0.0
        self._in_progress: set[str] = set()
        self._events: dict[str, float] = {}

    def observe(self, snapshot: BoardSnapshot, now: float) -> None:
        self._now = now
        self._events = {tid: t for tid, t in self._events.items() if now - t < _WINDOW}
        states = {task.id: task.raw_state for task in snapshot.tasks}
        progress = sum(state not in ("planned", "merged") for state in states.values())
        children = sum(len(worker.children) for worker in snapshot.workers)
        merged = sum(state == "merged" for state in states.values())
        self.history.append((progress, children, merged))

        # A partial or ambiguous snapshot cannot establish a transition across a refresh.
        if snapshot.warning or len(states) != len(snapshot.tasks):
            self._in_progress.clear()
            return
        for tid in self._in_progress:
            if states.get(tid) == "merged":
                self._events[tid] = now
        # Planned is also the fallback for missing or corrupt state files. Require
        # an observed in-progress state to avoid inventing a merge on recovery.
        # A task that goes from planned to merged entirely between polls therefore
        # adds to the merged total only, never to the observed activity chart.
        self._in_progress = {
            tid
            for tid, state in states.items()
            if state in STATES and state not in ("planned", "merged")
        }

    def bins(self, n: int) -> list[int]:
        """Oldest first. Age zero belongs to the right edge, age 180 has expired."""
        result = [0] * n
        if n > 0:
            for stamp in self._events.values():
                age = self._now - stamp
                result[n - 1 - int(age * n / _WINDOW)] += 1
        return result

    def merge_time(self, task_id: str) -> float:
        """For ordering completed cards, with unobserved completions last."""
        return self._events.get(task_id, float("-inf"))

    def recent(self, task_id: str) -> bool:
        stamp = self._events.get(task_id)
        return stamp is not None and self._now - stamp < 3
