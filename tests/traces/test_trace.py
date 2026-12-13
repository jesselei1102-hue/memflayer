"""Trace seam: synthetic hook payloads → Trace artifact; missing Trace is invalid."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from traces import run_is_valid, write_trace

FIXTURES = Path(__file__).parent / "fixtures"


def _event(name: str) -> dict[str, Any]:
    loaded = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise TypeError(f"{name} must be a JSON object")
    return loaded


def _events_with_output(tmp_path: Path, *names: str) -> list[dict[str, Any]]:
    output_yaml = tmp_path / "run-audit-1.yaml"
    output_yaml.write_bytes((FIXTURES / "output.yaml").read_bytes())
    events = [_event(name) for name in names]
    events[-1]["output_yaml_path"] = str(output_yaml)
    return events


def test_after_mcp_and_stop_write_trace_keyed_by_run_id(tmp_path: Path) -> None:
    traces_dir = tmp_path / "traces"
    events = _events_with_output(tmp_path, "after_mcp_ok.json", "stop.json")

    path = write_trace(events, traces_dir)

    written = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert written["run_id"] == "run-audit-1"
    assert path == traces_dir / "run-audit-1.yaml"
    assert run_is_valid("run-audit-1", traces_dir) is True


def test_trace_includes_settled_mandatory_fields(tmp_path: Path) -> None:
    traces_dir = tmp_path / "traces"
    events = _events_with_output(tmp_path, "after_mcp_ok.json", "stop.json")
    output_yaml = Path(str(events[-1]["output_yaml_path"]))

    written = yaml.safe_load(write_trace(events, traces_dir).read_text(encoding="utf-8"))

    assert written["run_id"] == "run-audit-1"
    assert written["timestamp"] == "2026-09-15T09:31:00+00:00"
    assert written["task_as_asked"] == "Run single_model_parameters_only on the sample model."
    assert written["connected_mcps"] == ["revit-public"]
    assert written["tool_calls"] == [
        {
            "server": "revit-public",
            "name": "get_project_info",
            "arguments": {"include_links": False},
            "result_size": 28,
            "error": None,
            "retry": False,
        }
    ]
    assert written["loaded_skill_ids"] == ["skill-params-v1"]
    assert written["loaded_memory_ids"] == ["mem-001"]
    assert written["output_yaml"] == {
        "path": str(output_yaml),
        "hash": "sha256:45cd0ba0c9a0034e9c21ccf5bf9d4e69b9d6e4d647034593a984e00da71771a1",
    }


def test_tool_calls_record_error_and_retry(tmp_path: Path) -> None:
    traces_dir = tmp_path / "traces"
    events = _events_with_output(
        tmp_path,
        "after_mcp_ok.json",
        "after_mcp_error.json",
        "after_mcp_retry.json",
        "stop.json",
    )

    written = yaml.safe_load(write_trace(events, traces_dir).read_text(encoding="utf-8"))

    assert written["tool_calls"][1]["name"] == "list_parameters"
    assert written["tool_calls"][1]["error"] == "timeout"
    assert written["tool_calls"][1]["retry"] is False
    assert written["tool_calls"][1]["result_size"] == 0
    assert written["tool_calls"][2]["name"] == "list_parameters"
    assert written["tool_calls"][2]["error"] is None
    assert written["tool_calls"][2]["retry"] is True
    assert written["tool_calls"][2]["result_size"] == 13
    assert written["tool_calls"][2]["arguments"] == {"category": "Rooms"}


def test_missing_trace_fails_run_validity(tmp_path: Path) -> None:
    traces_dir = tmp_path / "traces"
    traces_dir.mkdir()

    assert run_is_valid("run-audit-1", traces_dir) is False
