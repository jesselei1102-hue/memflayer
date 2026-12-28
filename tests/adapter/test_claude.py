"""Claude Code adapter: CLAUDE.md pointer, merged settings, Trace round trip."""

from __future__ import annotations

import json
from pathlib import Path

from adapter.claude import REGISTRATIONS, materialize_claude, merge_hooks
from adapter.init import init_workspace
from adapter.preflight import hook_command, hook_interpreter, run_preflight

ROOT = Path(__file__).resolve().parents[2]
HOOK = ".claude/hooks/write-trace.py"


def _settings(workspace: Path) -> dict:
    return json.loads((workspace / ".claude" / "settings.json").read_text(encoding="utf-8"))


def test_claude_md_imports_agents_md_rather_than_copying_the_system_body(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")

    claude_md = (workspace / "CLAUDE.md").read_text(encoding="utf-8")
    system = (workspace / "System.md").read_text(encoding="utf-8")

    assert "@AGENTS.md" in claude_md
    assert (workspace / "AGENTS.md").is_file()
    # One generated copy of the System body, not two.
    assert system.split("\n")[2] not in claude_md


def test_every_event_is_registered_with_the_documented_matchers(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")

    hooks = _settings(workspace)["hooks"]
    matchers = {
        (event, group.get("matcher"))
        for event, groups in hooks.items()
        for group in groups
    }

    assert matchers == {
        ("UserPromptSubmit", None),
        ("PreToolUse", "Read"),
        ("PostToolUse", "Edit|Write"),
        ("PostToolUse", "mcp__.*"),
        ("PostToolUse", "Bash"),
        ("PostToolUse", "^(Agent|Task)$"),
        ("SubagentStart", None),
        ("SubagentStop", None),
        ("Stop", None),
    }


def test_merge_preserves_everything_memflayer_does_not_own() -> None:
    existing = {
        "permissions": {"allow": ["Bash(git *)"]},
        "env": {"TOKEN": "x"},
        "model": "claude-opus-5",
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "my-own-thing"}]}]},
    }

    merged = merge_hooks(existing)

    assert merged["permissions"] == {"allow": ["Bash(git *)"]}
    assert merged["env"] == {"TOKEN": "x"}
    assert merged["model"] == "claude-opus-5"
    commands = [entry["command"] for group in merged["hooks"]["Stop"] for entry in group["hooks"]]
    assert "my-own-thing" in commands


def test_rematerialising_replaces_rather_than_duplicates(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")

    materialize_claude(workspace)
    materialize_claude(workspace)

    hooks = _settings(workspace)["hooks"]
    ours = [
        entry
        for groups in hooks.values()
        for group in groups
        for entry in group["hooks"]
        if HOOK in entry["command"]
    ]
    assert len(ours) == len(REGISTRATIONS)


def test_settings_local_is_never_touched(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")
    local = workspace / ".claude" / "settings.local.json"
    local.write_text('{"mine": true}', encoding="utf-8")

    materialize_claude(workspace)

    assert local.read_text(encoding="utf-8") == '{"mine": true}'


def test_preflight_reads_the_claude_settings_nesting(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")

    assert HOOK in (hook_command(workspace) or "")
    assert hook_interpreter(workspace) in {"python3", "python"}


def test_claude_workspace_passes_preflight_end_to_end(tmp_path: Path) -> None:
    """The probe sends Claude-shaped events, so this exercises the normalizer too."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")

    report = run_preflight(workspace, framework_root=ROOT)

    assert not report.failed, report.render()
    round_trip = next(c for c in report.checks if c.name == "hook round trip")
    assert round_trip.status == "pass"


def test_materialize_all_includes_claude(tmp_path: Path) -> None:
    from adapter.__main__ import main as adapter_main

    workspace = tmp_path / "ws"
    init_workspace(workspace)

    assert adapter_main(["materialize", str(workspace), "--harness", "all"]) == 0

    assert (workspace / "CLAUDE.md").is_file()
    assert (workspace / ".claude" / "settings.json").is_file()
    assert (workspace / ".cursor" / "hooks.json").is_file()
    assert (workspace / "AGENTS.md").is_file()
    assert not (workspace / "AGENTS.override.md").exists()


def test_the_wired_command_writes_a_trace_from_a_subdirectory(tmp_path: Path) -> None:
    """Claude runs hooks in the session's current directory, which Bash can move.

    With a relative script path, a `cd work/x` made every later hook fail with
    "can't open file 'work/x/.claude/hooks/write-trace.py'" — found in a real run.
    Walk-up must also work with no `CLAUDE_PROJECT_DIR` (PowerShell/cmd leave it empty).
    """
    import os
    import subprocess

    import yaml

    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")
    subdir = workspace / "work" / "deep"
    subdir.mkdir(parents=True)
    command = hook_command(workspace)
    assert command is not None
    assert " -c " in command and "$CLAUDE_PROJECT_DIR" not in command
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    events = (
        {
            "hook_event_name": "PostToolUse",
            "prompt_id": "subdir-run",
            "session_id": "s",
            "cwd": str(subdir),
            "tool_name": "mcp__probe__ping",
            "tool_input": {},
            "tool_response": "ok",
        },
        {
            "hook_event_name": "Stop",
            "prompt_id": "subdir-run",
            "session_id": "s",
            "cwd": str(subdir),
            "stop_hook_active": False,
        },
    )
    for event in events:
        done = subprocess.run(
            command, shell=True, cwd=subdir, env=env, input=json.dumps(event),
            capture_output=True, text=True,
        )
        assert done.returncode == 0, done.stderr

    trace_path = workspace / "memory" / "traces" / "subdir-run.yaml"
    assert trace_path.is_file()
    trace = yaml.safe_load(trace_path.read_text(encoding="utf-8"))
    assert "probe" in (trace.get("connected_mcps") or [])


def test_the_command_survives_sh_powershell_and_cmd_quoting(tmp_path: Path) -> None:
    """Inside double quotes, `$` and a backtick expand and a backslash escapes."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")
    command = hook_command(workspace)
    assert command is not None
    code = command.split(" -c ", 1)[1]

    assert code.startswith('"') and code.endswith('"')
    assert not set(code[1:-1]) & set('$`\\"')
    assert "$CLAUDE_PROJECT_DIR" not in command


def test_empty_claudes_project_dir_collapses_to_a_missing_drive_root_path() -> None:
    """What Windows saw when `$CLAUDE_PROJECT_DIR` expanded to empty.

    PowerShell/bash turn `python \"$CLAUDE_PROJECT_DIR/.claude/hooks/write-trace.py\"`
    into `python /.claude/hooks/write-trace.py`, which opens as `C:\\.claude\\…`
    and the harness blocks the session.
    """
    import os
    import subprocess
    import sys

    collapsed = f"/{HOOK}"
    done = subprocess.run(
        [sys.executable, collapsed],
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0
    assert "can't open file" in done.stderr or "No such file" in done.stderr
    assert "write-trace.py" in done.stderr
    if os.name == "nt":
        # Empty `$CLAUDE_PROJECT_DIR` leaves a root-absolute path; Windows roots it
        # on the current drive (the operator error was `C:\\.claude\\hooks\\…`).
        assert Path(collapsed).anchor in ("\\", "/") or Path(collapsed).as_posix().startswith("/")
        assert ".claude" in done.stderr


def test_rematerializing_replaces_a_relative_hook_command(tmp_path: Path) -> None:
    """Workspaces from 0.3.4 and earlier carry the relative command; a refresh fixes them."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")
    settings = _settings(workspace)
    for groups in settings["hooks"].values():
        for group in groups:
            for entry in group["hooks"]:
                entry["command"] = f"python3 {HOOK}"
    (workspace / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")

    materialize_claude(workspace)

    commands = [
        entry["command"]
        for groups in _settings(workspace)["hooks"].values()
        for group in groups
        for entry in group["hooks"]
    ]
    assert len(commands) == len(REGISTRATIONS)
    assert all(" -c " in command and HOOK in command for command in commands)
    assert all("$CLAUDE_PROJECT_DIR" not in command for command in commands)


def test_rematerializing_replaces_claudes_project_dir_hook_command(tmp_path: Path) -> None:
    """`$CLAUDE_PROJECT_DIR` collapses under PowerShell; a refresh switches to walk-up."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="claude")
    settings = _settings(workspace)
    legacy = f'python "$CLAUDE_PROJECT_DIR/{HOOK}"'
    for groups in settings["hooks"].values():
        for group in groups:
            for entry in group["hooks"]:
                entry["command"] = legacy
    (workspace / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")

    materialize_claude(workspace)

    commands = [
        entry["command"]
        for groups in _settings(workspace)["hooks"].values()
        for group in groups
        for entry in group["hooks"]
    ]
    assert len(commands) == len(REGISTRATIONS)
    assert all(" -c " in command and HOOK in command for command in commands)
    assert all("$CLAUDE_PROJECT_DIR" not in command for command in commands)
