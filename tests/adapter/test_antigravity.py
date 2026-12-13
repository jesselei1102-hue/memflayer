"""Antigravity adapter: `.agents/hooks.json`, merged named hooks, preflight round trip."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from adapter.__main__ import main as adapter_main
from adapter.antigravity import HOOK_NAME, HOOK_SCRIPT, materialize_antigravity, merge_hooks
from adapter.init import init_workspace
from adapter.preflight import hook_command, hook_interpreter, run_preflight
from journal.store import sessions
from memory.host import render

ROOT = Path(__file__).resolve().parents[2]


def _hooks(workspace: Path) -> dict:
    return json.loads((workspace / ".agents" / "hooks.json").read_text(encoding="utf-8"))


def test_materialize_antigravity_uses_root_agents_md(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="antigravity")

    agents = (workspace / "AGENTS.md").read_text(encoding="utf-8")
    system = (workspace / "System.md").read_text(encoding="utf-8")

    assert render(system.strip()) in agents
    assert (workspace / ".agents" / "hooks" / "write-trace.py").is_file()


def test_every_event_is_registered_with_antigravity_schema(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="antigravity")

    spec = _hooks(workspace)[HOOK_NAME]

    assert set(spec) == {"PreInvocation", "PostToolUse", "Stop"}
    # Flat events hold handler objects directly.
    for flat in ("PreInvocation", "Stop"):
        assert len(spec[flat]) == 1
        assert spec[flat][0]["type"] == "command"
        assert spec[flat][0]["command"].endswith(HOOK_SCRIPT)
        assert "matcher" not in spec[flat][0]
    # Tool events hold matcher + nested hooks list.
    assert len(spec["PostToolUse"]) == 1
    assert spec["PostToolUse"][0]["matcher"] == "*"
    assert spec["PostToolUse"][0]["hooks"][0]["command"].endswith(HOOK_SCRIPT)


def test_merge_preserves_other_named_hooks_and_enabled_flag() -> None:
    existing = {
        "lint-checker": {
            "PostToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [{"type": "command", "command": "./scripts/lint.sh"}],
                }
            ]
        },
        HOOK_NAME: {
            "enabled": False,
            "Stop": [{"type": "command", "command": "echo keep-me"}],
        },
    }

    merged = merge_hooks(existing)

    assert merged["lint-checker"] == existing["lint-checker"]
    assert merged[HOOK_NAME]["enabled"] is False
    stop_commands = [entry["command"] for entry in merged[HOOK_NAME]["Stop"]]
    assert "echo keep-me" in stop_commands
    assert any(HOOK_SCRIPT in cmd for cmd in stop_commands)


def test_rematerializing_replaces_rather_than_duplicates(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="antigravity")

    materialize_antigravity(workspace)
    materialize_antigravity(workspace)

    spec = _hooks(workspace)[HOOK_NAME]
    assert len(spec["PreInvocation"]) == 1
    assert len(spec["PostToolUse"]) == 1
    assert len(spec["Stop"]) == 1


def test_malformed_agents_hooks_json_is_refused_before_writing(tmp_path: Path) -> None:
    hooks = tmp_path / ".agents" / "hooks.json"
    hooks.parent.mkdir(parents=True)
    hooks.write_text("{ not json", encoding="utf-8")

    assert adapter_main(["init", str(tmp_path), "--harness", "antigravity"]) == 1
    assert hooks.read_text(encoding="utf-8") == "{ not json"
    assert not (tmp_path / "AGENTS.md").exists()


def test_invalid_memflayer_spec_in_agents_hooks_json_is_refused(tmp_path: Path) -> None:
    hooks = tmp_path / ".agents" / "hooks.json"
    hooks.parent.mkdir(parents=True)
    hooks.write_text('{"memflayer": {"Stop": "not-a-list"}}', encoding="utf-8")

    assert adapter_main(["init", str(tmp_path), "--harness", "antigravity"]) == 1
    assert not (tmp_path / "AGENTS.md").exists()


def test_preflight_reads_antigravity_hooks_and_passes_end_to_end(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="antigravity")

    assert HOOK_SCRIPT in (hook_command(workspace) or "")
    assert hook_interpreter(workspace) in {"python3", "python"}

    report = run_preflight(workspace, framework_root=ROOT)

    assert not report.failed, report.render()
    round_trip = next(c for c in report.checks if c.name == "hook round trip")
    events = next(c for c in report.checks if c.name == "hook events")
    assert round_trip.status == "pass"
    assert "antigravity" in round_trip.detail
    assert events.status == "pass"
    # Probe leaves no stray journal file behind.
    assert not list((workspace / "memory" / "journal").glob("preflight-*.jsonl"))


def test_preflight_warns_when_an_antigravity_event_is_missing(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="antigravity")
    path = workspace / ".agents" / "hooks.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    del config[HOOK_NAME]["PreInvocation"]
    path.write_text(json.dumps(config), encoding="utf-8")

    report = run_preflight(workspace, framework_root=ROOT)
    check = next(c for c in report.checks if c.name == "hook events")

    assert check.status == "warn"
    assert "antigravity: PreInvocation" in check.detail
    assert check.fix is not None and "--harness antigravity" in check.fix


def test_materialize_all_includes_antigravity(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    assert adapter_main(["materialize", str(workspace), "--harness", "all"]) == 0

    assert (workspace / ".agents" / "hooks.json").is_file()
    assert (workspace / ".agents" / "hooks" / "write-trace.py").is_file()


def test_wired_command_runs_from_dot_agents_cwd_and_records_harness(tmp_path: Path) -> None:
    """Antigravity sets the hook process cwd to `.agents/`; the relative script must run there."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="antigravity")
    command = hook_command(workspace)
    assert command is not None

    events = (
        {
            "hookEventName": "PreInvocation",
            "conversationId": "conv-live",
            "workspacePaths": [str(workspace)],
            "cwd": str(workspace),
            "lastUserInput": "check the model",
            "invocationNum": 1,
        },
        {
            "hookEventName": "PostToolUse",
            "conversationId": "conv-live",
            "workspacePaths": [str(workspace)],
            "cwd": str(workspace),
            "lastUserInput": "check the model",
            "toolCall": {"id": "t1", "name": "mcp_revit_ping", "args": {}},
            "stepIdx": 2,
        },
        {
            "hookEventName": "Stop",
            "conversationId": "conv-live",
            "workspacePaths": [str(workspace)],
            "cwd": str(workspace),
            "lastUserInput": "check the model",
            "terminationReason": "NO_TOOL_CALL",
        },
    )
    outputs = []
    for event in events:
        done = subprocess.run(
            command,
            shell=True,
            cwd=workspace / ".agents",
            input=json.dumps(event),
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr
        outputs.append(json.loads(done.stdout))

    assert outputs[-1] == {"decision": "stop"}
    assert (workspace / "memory" / "traces" / "conv-live.yaml").is_file()
    found = sessions(workspace)
    assert len(found) == 1
    assert found[0].harness == "antigravity"
    assert found[0].turns[0].said == "check the model"
