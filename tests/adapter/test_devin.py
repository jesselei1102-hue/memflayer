"""Devin adapter: `.devin/config.json` hooks, merged config, preflight round trip."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import yaml

from adapter.__main__ import main as adapter_main
from adapter.devin import REGISTRATIONS, materialize_devin, merge_hooks
from adapter.init import init_workspace
from adapter.preflight import hook_command, hook_interpreter, run_preflight
from journal.store import sessions

ROOT = Path(__file__).resolve().parents[2]
HOOK = ".devin/hooks/write-trace.py"


def _config(workspace: Path) -> dict:
    return json.loads((workspace / ".devin" / "config.json").read_text(encoding="utf-8"))


def test_materialize_devin_uses_root_agents_md(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="devin")

    agents = (workspace / "AGENTS.md").read_text(encoding="utf-8")
    system = (workspace / "System.md").read_text(encoding="utf-8")

    from memory.host import render

    assert render(system.strip()) in agents
    assert (workspace / ".devin" / "hooks" / "write-trace.py").is_file()
    # Devin reads AGENTS.md itself; no pointer file like CLAUDE.md is written.
    assert not (workspace / "AGENTS.devin.md").exists()
    assert not (workspace / "CLAUDE.md").exists()


def test_every_event_is_registered_with_the_documented_matchers(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="devin")

    hooks = _config(workspace)["hooks"]
    matchers = {
        (event, group.get("matcher"))
        for event, groups in hooks.items()
        for group in groups
    }

    assert matchers == set(REGISTRATIONS)


def test_merge_preserves_everything_memflayer_does_not_own() -> None:
    existing = {
        "model": "devin-default",
        "permissions": {"allow": ["exec(git *)"]},
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "my-own-thing"}]}]},
    }

    merged = merge_hooks(existing)

    assert merged["model"] == "devin-default"
    assert merged["permissions"] == {"allow": ["exec(git *)"]}
    commands = [entry["command"] for group in merged["hooks"]["Stop"] for entry in group["hooks"]]
    assert "my-own-thing" in commands


def test_rematerialising_replaces_rather_than_duplicates(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="devin")

    materialize_devin(workspace)
    materialize_devin(workspace)

    hooks = _config(workspace)["hooks"]
    ours = [
        entry
        for groups in hooks.values()
        for group in groups
        for entry in group["hooks"]
        if HOOK in entry["command"]
    ]
    assert len(ours) == len(REGISTRATIONS)


def test_malformed_devin_config_is_refused_before_writing(tmp_path: Path) -> None:
    config = tmp_path / ".devin" / "config.json"
    config.parent.mkdir(parents=True)
    config.write_text("{ not json", encoding="utf-8")

    assert adapter_main(["init", str(tmp_path), "--harness", "devin"]) == 1
    assert config.read_text(encoding="utf-8") == "{ not json"
    assert not (tmp_path / "AGENTS.md").exists()


def test_devin_workspace_passes_preflight_end_to_end(tmp_path: Path) -> None:
    """The probe sends Devin-shaped events, so this exercises the normalizer too."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="devin")

    assert HOOK in (hook_command(workspace) or "")
    assert hook_interpreter(workspace) in {"python3", "python"}

    report = run_preflight(workspace, framework_root=ROOT)

    assert not report.failed, report.render()
    round_trip = next(c for c in report.checks if c.name == "hook round trip")
    events = next(c for c in report.checks if c.name == "hook events")
    assert round_trip.status == "pass"
    assert "devin" in round_trip.detail
    assert events.status == "pass"
    assert not list((workspace / "memory" / "journal").glob("preflight-*.jsonl"))


def test_materialize_all_includes_devin(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    assert adapter_main(["materialize", str(workspace), "--harness", "all"]) == 0

    assert (workspace / ".devin" / "config.json").is_file()
    assert (workspace / ".devin" / "hooks" / "write-trace.py").is_file()


def test_the_wired_command_writes_a_trace_and_names_devin(tmp_path: Path) -> None:
    """Devin's payload is Claude's shape; the install dir is what names the harness."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="devin")
    command = hook_command(workspace)
    assert command is not None

    events = (
        {
            "hook_event_name": "UserPromptSubmit",
            "prompt_id": "devin-run",
            "session_id": "devin-session",
            "prompt": "check the model",
        },
        {
            "hook_event_name": "PostToolUse",
            "prompt_id": "devin-run",
            "session_id": "devin-session",
            "tool_name": "mcp__probe__ping",
            "tool_input": {},
            "tool_response": "ok",
        },
        {
            "hook_event_name": "PostToolUse",
            "prompt_id": "devin-run",
            "session_id": "devin-session",
            "tool_name": "exec",
            "tool_input": {"command": "ls"},
            "tool_response": {"success": True, "output": "ok"},
        },
        {
            "hook_event_name": "Stop",
            "prompt_id": "devin-run",
            "session_id": "devin-session",
            "stop_hook_active": False,
            "last_assistant_message": "done",
        },
    )
    env = {**os.environ, "DEVIN_PROJECT_DIR": str(workspace)}
    for event in events:
        done = subprocess.run(
            command,
            shell=True,
            cwd=workspace,
            env=env,
            input=json.dumps(event),
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr

    trace_path = workspace / "memory" / "traces" / "devin-run.yaml"
    assert trace_path.is_file()
    trace = yaml.safe_load(trace_path.read_text(encoding="utf-8"))
    assert trace["harness"] == "devin"
    assert trace["shell_commands"] == ["ls"]

    found = sessions(workspace)
    assert len(found) == 1
    assert found[0].harness == "devin"
    assert found[0].turns[0].said == "check the model"
    assert found[0].turns[0].reply == "done"
