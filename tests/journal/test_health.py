"""The hot set says when the session's hooks are not recording.

Twice in the operator's app project, and nothing said so: from 2026-11-09 the hooks' Python
had no PyYAML, and on 2026-11-22 Codex had not trusted the hooks at the folder's new path:
13 turns left no Trace and no Journal line, though the agent ran `hot-set` 11 times.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
import yaml

from adapter.init import init_workspace
from adapter.preflight import run_preflight
from journal.health import QUIET_SECONDS, recording_warnings
from memory.__main__ import main as memory_main
from traces.hook import handle_event

ROOT = Path(__file__).resolve().parents[2]
CODEX = {"CODEX_THREAD_ID": "codex-1"}
NO_YAML = (
    "2026-11-10T09:56:31+00:00\tinterpreter=/opt/py/python3\tsrc=/ws/src\n"
    "\tModuleNotFoundError: No module named 'yaml'\n"
    "\tTraceback (most recent call last):\n"
    "\tModuleNotFoundError: No module named 'yaml'\n\n"
)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    init_workspace(tmp_path / "ws", harness="codex")
    return tmp_path / "ws"


def _prompt(workspace: Path, monkeypatch: pytest.MonkeyPatch, harness: str = "codex") -> None:
    monkeypatch.setenv("MEMFLAYER_HARNESS", harness)
    payload = {"session_id": f"{harness}-1", "turn_id": "t1", "cwd": str(workspace)}
    handle_event({**payload, "hook_event_name": "UserPromptSubmit", "prompt": "hi"}, workspace)


def _error_log(workspace: Path, text: str = NO_YAML, age: float = 0) -> None:
    log = workspace / "memory" / "traces" / ".hook-error.log"
    log.write_text(text, encoding="utf-8")
    os.utime(log, (time.time() - age, time.time() - age))


def test_hooks_codex_never_ran_are_reported(workspace: Path) -> None:
    [warning] = recording_warnings(workspace, env=CODEX)

    assert "not recording this Codex session" in warning
    assert "/hooks" in warning and "trust" in warning


def test_the_fix_is_inside_the_sentence_the_agent_relays(workspace: Path) -> None:
    """Told only to tell the operator, a real Codex said "not recorded" and dropped the fix."""
    [warning] = recording_warnings(workspace, env=CODEX)

    assert "→ tell the operator, in their language" in warning
    assert "final answer" in warning
    relayed = warning.split('"')[1]
    assert "not being recorded" in relayed and "/hooks" in relayed and "new session" in relayed
    assert "memflayer preflight" in relayed  # trusted already: the hook itself cannot start


def test_a_hook_that_just_ran_is_quiet(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _prompt(workspace, monkeypatch)

    assert recording_warnings(workspace, env=CODEX) == []


def test_hooks_that_stopped_are_reported(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The folder moved: what it recorded at the old path came along, and nothing new."""
    _prompt(workspace, monkeypatch)
    later = time.time() + QUIET_SECONDS + 60

    assert len(recording_warnings(workspace, env=CODEX, now=later)) == 1


def test_another_harness_recording_does_not_hide_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On 2026-11-22 Claude Code recorded in that folder while Codex did not."""
    _prompt(workspace, monkeypatch, "claude")

    [warning] = recording_warnings(workspace, env=CODEX)

    assert "Codex" in warning


def test_an_agent_started_by_another_is_quiet_when_either_records(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prompt(workspace, monkeypatch, "codex")
    env = {**CODEX, "CLAUDE_CODE_SESSION_ID": "inherited"}

    assert recording_warnings(workspace, env=env) == []


def test_a_failing_hook_gives_its_reason_and_the_fix(workspace: Path) -> None:
    _error_log(workspace)

    [warning] = recording_warnings(workspace, env=CODEX)

    assert "No module named 'yaml'" in warning
    assert "/opt/py/python3 -m pip install pyyaml" in warning
    assert "/hooks" not in warning


def test_a_failing_hook_is_reported_to_an_agent_that_names_no_session(workspace: Path) -> None:
    _error_log(workspace)

    [warning] = recording_warnings(workspace, env={})

    assert "No module named 'yaml'" in warning


def test_an_error_after_the_last_event_is_reported_while_hooks_still_run(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prompt(workspace, monkeypatch)
    _error_log(workspace, "2026-11-23T00:00:00+00:00\tjournal: OSError: disk full\n", age=-30)

    [warning] = recording_warnings(workspace, env=CODEX)

    assert "disk full" in warning


def test_an_error_the_hook_recovered_from_is_quiet(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _error_log(workspace, age=120)
    _prompt(workspace, monkeypatch)

    assert recording_warnings(workspace, env=CODEX) == []


def test_an_old_error_is_quiet(workspace: Path) -> None:
    """The app project's log of 2026-11-10 is still there, and is not news."""
    _error_log(workspace, age=3 * 86400)

    assert recording_warnings(workspace, env={}) == []


def test_a_terminal_that_is_no_agent_is_quiet(workspace: Path) -> None:
    assert recording_warnings(workspace, env={}) == []


def test_a_harness_that_is_not_wired_is_told_to_materialize(workspace: Path) -> None:
    [warning] = recording_warnings(workspace, env={"CLAUDE_CODE_SESSION_ID": "c"})

    assert "memflayer materialize" in warning and "--harness claude" in warning


def test_preflights_probe_is_not_taken_for_a_hook_that_ran(workspace: Path) -> None:
    assert not run_preflight(workspace, framework_root=ROOT).failed

    assert len(recording_warnings(workspace, env=CODEX)) == 1


def test_a_trace_that_could_not_be_written_leaves_a_line_in_the_log(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import json

    from traces import hook

    def broken(*_: object, **__: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(hook, "handle_event", broken)
    event = {"hook_event_name": "Stop", "turn_id": "t", "cwd": str(workspace)}
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode("utf-8")))
    monkeypatch.setattr("sys.stdin", stdin)

    hook.main()

    log = workspace / "memory" / "traces" / ".hook-error.log"
    assert "disk full" in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("form", ["text", "yaml"])
def test_the_hot_set_shows_it_under_warnings(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    form: str,
) -> None:
    monkeypatch.setenv("CODEX_THREAD_ID", "codex-1")

    args = ["hot-set", "--memory-dir", str(workspace / "memory"), "--format", form]
    assert memory_main(args) == 0

    out = capsys.readouterr().out
    if form == "yaml":
        assert "not recording this Codex session" in yaml.safe_load(out)["warnings"][0]
    else:
        warnings = out.split("## Warnings (1)")[1]
        assert "not recording this Codex session" in warnings
