"""The runner: one worker run, detached from the brain, with a time limit.

`spawn` writes the run file and starts `python -m brain.runner <run file>` in a session of its
own, then returns at once. The runner starts the harness CLI in its own process group, waits,
and writes how the run ended. Only the runner writes its run file after spawn; every write
is whole. A stop or a time limit ends the harness's whole process group.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from brain import harnesses
from brain.sprint import Sprint, read_json, write_json

DEFAULT_LIMIT_MIN = 45
_GRACE_S = 5
_STARTING_S = 60


def run_id(task: str, role: str, n: int) -> str:
    return f"{task}-{role}-{n}"


def run_path(sprint: Sprint, run: str) -> Path:
    return sprint.folder / "runs" / f"{run}.json"


def read_run(path: Path) -> dict[str, Any]:
    data = read_json(path)
    return data if isinstance(data, dict) else {}


def runs(sprint: Sprint) -> list[dict[str, Any]]:
    """Every run file of the sprint, oldest first."""
    found = [read_run(path) for path in (sprint.folder / "runs").glob("*.json")]
    return sorted((r for r in found if r), key=lambda r: float(r.get("started") or 0))


def _pid_alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _command_of(pid: Any) -> str:
    if not _pid_alive(pid):
        return ""
    # -ww: Linux procps cuts a command line to 80 columns otherwise, losing the run id.
    done = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)],
                          capture_output=True, text=True, check=False)
    return done.stdout.strip()


def _runner_pid(run: dict[str, Any]) -> int | None:
    """The run's runner pid, only while that pid still runs this run's runner (pids get reused)."""
    pid = run.get("pid")
    if pid is None:
        return None
    command = _command_of(pid)
    return int(pid) if "brain.runner" in command and str(run.get("run")) in command else None


def _child_pid(run: dict[str, Any]) -> int | None:
    """The harness's pid, only while that pid still runs the harness's command."""
    child, argv = run.get("child"), run.get("argv") or [""]
    if child is None:
        return None
    command = _command_of(child)
    name = Path(str(argv[0])).name
    return int(child) if name and name in command else None


def alive(run: dict[str, Any]) -> bool:
    """The run has not ended and its runner or harness still exists.

    Just after spawn the runner has not written its pid yet; a run that started under a
    minute ago with no pid counts as alive, so a second start cannot slip in.
    """
    if run.get("ended"):
        return False
    if run.get("pid") is None:
        return time.time() - float(run.get("started") or 0) < _STARTING_S
    return _runner_pid(run) is not None or _child_pid(run) is not None


def spawn(
    sprint: Sprint,
    run: str,
    argv: list[str],
    cwd: Path,
    *,
    time_limit_min: float = DEFAULT_LIMIT_MIN,
    harness: str,
    model: str | None = None,
    effort: str | None = None,
    reads: Path | None = None,
    path: Path | None = None,
) -> int:
    """Start the run in the background and return the runner's pid at once.

    `reads` is the coder folder an auditor reads: no coder may take it meanwhile.
    `path` keeps the run file out of the sprint's runs.
    """
    task, role, _n = run.rsplit("-", 2)
    path = path or run_path(sprint, run)
    write_json(path, {
        "run": run, "task": task, "role": role, "harness": harness, "model": model,
        "effort": effort, "reads": str(reads) if reads else None,
        "folder": str(cwd), "main": str(sprint.workspace), "topic": sprint.topic, "argv": argv,
        "time_limit_s": float(time_limit_min) * 60, "pid": None, "child": None,
        "started": time.time(), "ended": None, "exit": None, "stop": None,
        "reset": None, "detail": None, "reply": None,
    })
    src = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    path_data = read_run(path)
    path_data["pythonpath"] = env.get("PYTHONPATH")
    write_json(path, path_data)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src, env.get("PYTHONPATH", "")) if p)
    process = subprocess.Popen(
        [sys.executable, "-m", "brain.runner", str(path)],
        cwd=str(cwd), env=env, start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return process.pid


def stop_run(sprint: Sprint, run: str) -> bool:
    """Ask a live run to stop. Its runner ends the harness and records `stopped`."""
    path = run_path(sprint, run)
    data = read_run(path)
    if not alive(data):
        return False
    end = time.time() + _GRACE_S
    while time.time() < end and (data.get("pid") is None or data.get("child") is None):
        time.sleep(0.05)  # just spawned: wait until the runner has started the harness
        data = read_run(path)
    for pid in (_runner_pid(data), _child_pid(data)):
        if pid is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGTERM)
    end = time.time() + _GRACE_S * 2
    while time.time() < end and not read_run(path).get("ended"):
        time.sleep(0.1)
    data = read_run(path)
    if not data.get("ended"):  # the runner died without a word: record it here
        data.update(ended=time.time(), stop="stopped")
        write_json(path, data)
    return True


class _StoppedError(Exception):
    pass


def _journal(data: dict[str, Any], record: dict[str, Any]) -> None:
    """A cursor -p run fires no prompt or stop hook: write its turn and end lines here."""
    from journal.store import JOURNAL, _append
    from memory.text import slug

    # The readable slug may be truncated. Put the unique part before it.
    identity = f"{data['topic']}\0{data['run']}"
    key = hashlib.sha256(identity.encode()).hexdigest()[:16]
    session = f"brain-{key}-{data['run']}"
    folder = Path(str(data["main"])) / JOURNAL
    folder.mkdir(parents=True, exist_ok=True)
    _append(folder / f"{slug(session)}.jsonl",
            {"at": time.time(), "turn": session, "session": session, **record})


def _kill_group(child: subprocess.Popen[bytes]) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            child.wait(timeout=_GRACE_S)
            return
        except subprocess.TimeoutExpired:
            continue


def _resolve(argv: list[str]) -> list[str]:
    """A CLI missing from PATH is looked for in ~/.local/bin, where installers put them."""
    if shutil.which(argv[0]) is None:
        local = Path.home() / ".local" / "bin" / argv[0]
        if local.is_file():
            return [str(local), *argv[1:]]
    return argv


def _worker_env(data: dict[str, Any]) -> dict[str, str]:
    """The harness's environment: marked as a worker, without the brain's session id or path.

    `MEMFLAYER_WORKER` limits Memory commands to reads and proposals. The
    brain's own session ids would make a worker's `./mem` calls look like the brain's.
    """
    from journal.relay import CALLER_ENV

    env = {k: v for k, v in os.environ.items() if k not in CALLER_ENV}
    env["MEMFLAYER_WORKER"] = str(data["run"])
    # Run ids are local to a sprint. Bind child hooks to this particular runner too.
    env["MEMFLAYER_SPRINT"] = str(data["topic"])
    env["MEMFLAYER_RUNNER_PID"] = str(data["pid"])
    if data.get("pythonpath"):
        env["PYTHONPATH"] = str(data["pythonpath"])
    else:
        env.pop("PYTHONPATH", None)
    return env


def run(path: Path) -> int:
    data = read_run(path)
    data["pid"] = os.getpid()
    write_json(path, data)
    harness = str(data["harness"])
    argv = [str(a) for a in data["argv"]]
    prompt = next((a for a in argv if a.startswith("<agent-message")), "")
    if harness == "cursor":
        _journal(data, {"type": "turn", "harness": "cursor", "said": prompt})

    def _on_term(_sig: int, _frame: Any) -> None:
        raise _StoppedError

    signal.signal(signal.SIGTERM, _on_term)
    out_path, err_path = path.with_suffix(".out"), path.with_suffix(".err")
    stop = None
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        code = -1
        try:
            child = subprocess.Popen(_resolve(argv), cwd=data["folder"], stdin=subprocess.DEVNULL,
                                     stdout=out, stderr=err, start_new_session=True,
                                     env=_worker_env(data))
        except OSError as error:
            err.write(f"could not start {argv[0]}: {error}\n".encode())
            child, code = None, 127
        if child is not None:
            data["child"] = child.pid
            write_json(path, data)
            try:
                child.wait(timeout=float(data["time_limit_s"]))
            except subprocess.TimeoutExpired:
                stop = "timed-out"
                _kill_group(child)
            except _StoppedError:
                stop = "stopped"
                _kill_group(child)
            code = child.returncode if child.returncode is not None else -1
    stdout = out_path.read_text(encoding="utf-8", errors="replace")
    stderr = err_path.read_text(encoding="utf-8", errors="replace")
    ended = harnesses.classify(harness, code, stderr)
    reply, detail = harnesses.reply_text(harness, stdout), ended.detail
    stop = stop or ended.kind
    if stop == "finished" and data["role"] == "auditor" and harnesses.verdict(reply) is None:
        stop, detail = "no-answer", harnesses.no_answer(reply, stderr)
    data.update(
        ended=time.time(), exit=code, stop=stop, reset=ended.reset, detail=detail or None,
        reply=reply or None,
    )
    if harness == "cursor":
        status = "completed" if data["stop"] == "finished" else "error"
        _journal(data, {"type": "end", "status": status, "reply": data["reply"] or ""})
    write_json(path, data)
    return 0


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1])))
