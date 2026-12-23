"""try-auditors: each auditor checks a tiny example before a sprint relies on it.

The example has a planted fault that only shows in a file of the coder's folder, which lies
beside the project as in a real audit. So one short run per auditor shows that its CLI starts,
that it may open the files, that its verdict can be read, and that it does not just agree.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from brain import harnesses, prompts, runner
from brain.roster import cli_path, wired
from brain.sprint import Sprint, load_tasks, read_json, resolve_model, write_json

LIMIT_MIN = 5
_TASK = {
    "id": "tryout",
    "goal": "`price(n)` in shop.py returns the price of n apples in cents. An apple costs 25.",
    "acceptance": ["`price(2)` is 50"],
}
_CODE = {
    "shop.py": "from rates import APPLE\n\n\ndef price(n):\n    return n * APPLE\n",
    "rates.py": "APPLE = 4729\n",
}
_FAULT = re.compile(r"\b(4729|9458|4,729|9,458)\b")
"""What a reply names only after it opened rates.py: the wrong rate, or the price it gives."""
_DIFF = """diff --git a/shop.py b/shop.py
new file mode 100644
--- /dev/null
+++ b/shop.py
@@ -0,0 +1,5 @@
+from rates import APPLE
+
+
+def price(n):
+    return n * APPLE
"""

Seat = tuple[str, str | None, str | None]


def _seat(data: dict[str, Any], task: dict[str, Any]) -> Seat:
    harness = str(task["auditor"])
    return harness, resolve_model(data, task, "auditor", harness), data["effort"].get(harness)


def _name(seat: Seat) -> str:
    harness, model, effort = seat
    return harness + (f"/{model}" if model else "") + (f" ({effort})" if effort else "")


def _results(sprint: Sprint) -> dict[str, Any]:
    data = read_json(sprint.folder / "tryout" / "results.json")
    return data if isinstance(data, dict) else {}


def not_tried(sprint: Sprint, task: dict[str, Any]) -> str | None:
    """A warning when this task's auditor has not passed the tiny example, else None."""
    name = _name(_seat(load_tasks(sprint), task))
    if (_results(sprint).get(name) or {}).get("ready"):
        return None
    return f"auditor {name} is not known to work; run `./mem brain try-auditors` first"


def _judge(run: dict[str, Any]) -> tuple[bool, str]:
    reply, stop = str(run.get("reply") or ""), run.get("stop")
    if stop == "out-of-usage":
        reset = run.get("reset")
        return False, f"out of usage, resets in {reset}" if reset else "out of usage"
    if stop != "finished":
        return False, " ".join(str(run.get("detail") or stop or "the run was lost").split())[-300:]
    if harnesses.verdict(reply) == "PASS":
        return False, "said PASS to a planted fault"
    if not _FAULT.search(reply):
        return False, "said FAIL but did not name the planted fault; it may not see the code"
    return True, "found the planted fault"


def try_auditors(
    sprint: Sprint,
    *,
    command: Callable[..., list[str]] | None = None,
    installed: Callable[[str], bool] | None = None,
    poll_s: float = 1,
) -> tuple[bool, list[str]]:
    """Run every auditor of tasks.yaml once, at the same time. All ready?, and a line for each."""
    command = command or harnesses.command
    installed = installed or (lambda harness: cli_path(harness) is not None)
    data = load_tasks(sprint)
    folder, code = sprint.folder / "tryout", sprint.brain_root / "tryout"
    for path in (folder, code):
        path.mkdir(parents=True, exist_ok=True)
    for name, text in _CODE.items():
        (code / name).write_text(text, encoding="utf-8")
    diff, gate = folder / "tiny.diff", folder / "tiny-gate.json"
    diff.write_text(_DIFF, encoding="utf-8")
    write_json(gate, {"passed": True, "step": "test", "output_tail": "no tests in this example"})

    judged: dict[Seat, tuple[bool, str]] = {}
    running: dict[Seat, Path] = {}
    seats = list(dict.fromkeys(_seat(data, task) for task in data["tasks"]))
    for n, seat in enumerate(seats, 1):
        harness, model, effort = seat
        if not wired(sprint.workspace, harness) or not installed(harness):
            what = "installed" if wired(sprint.workspace, harness) else "wired in this workspace"
            judged[seat] = (False, f"not {what}")
            continue
        run = f"tryout-auditor-{n}"
        prompt = prompts.auditor(_TASK, sprint, diff, gate, code, harness=harness)
        argv = command(
            harness, "auditor", harnesses.mark(prompt, topic=sprint.topic, run_id=run),
            folder=sprint.workspace, main=sprint.workspace, target=sprint.target,
            model=model, effort=effort, reads=code,
        )
        running[seat] = folder / f"{run}.json"
        runner.spawn(sprint, run, argv, sprint.workspace, time_limit_min=LIMIT_MIN,
                     harness=harness, model=model, effort=effort, reads=code, path=running[seat])
    while any(runner.alive(runner.read_run(path)) for path in running.values()):
        time.sleep(poll_s)
    judged |= {seat: _judge(runner.read_run(path)) for seat, path in running.items()}

    write_json(folder / "results.json", _results(sprint) | {
        _name(seat): {"ready": ready, "why": why, "at": time.time()}
        for seat, (ready, why) in judged.items()})
    lines = [f"{_name(seat)}: {'ready' if judged[seat][0] else 'NOT ready'} ({judged[seat][1]})"
             for seat in seats]
    return all(ready for ready, _why in judged.values()), lines
