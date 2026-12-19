"""Task class derived from evidence, not declared by the agent (ticket 03)."""

from __future__ import annotations

from pathlib import Path

import yaml

from memory.lint import lint_workspace
from memory.taskclass import derive, detect, scored_runs_by_class
from skills import confirm_skill, draft_skill, retire_skill


def _trace(
    run_id: str,
    names: list[str],
    *,
    mcps: list[str] | None = None,
    stamp: str = "2026-09-20T00:00:00+00:00",
) -> dict:
    return {
        "run_id": run_id,
        "timestamp": stamp,
        "connected_mcps": mcps if mcps is not None else ["revit"],
        "tool_calls": [{"name": name} for name in names],
        "loaded_memory_ids": [],
        "loaded_skill_ids": [],
    }


def test_consecutive_repeats_collapse_into_the_same_class() -> None:
    """Calling a tool three times instead of five is the same way of working."""
    a = derive(_trace("r1", ["query", "query", "export", "validate"]))
    b = derive(_trace("r2", ["query", "export", "export", "export", "validate"]))

    assert a is not None and b is not None
    assert a[0] == b[0]
    assert a[2] == ("query", "export", "validate")


def test_order_matters() -> None:
    a = derive(_trace("r1", ["query", "export"]))
    b = derive(_trace("r2", ["export", "query"]))

    assert a is not None and b is not None
    assert a[0] != b[0]


def test_the_connected_tool_surface_is_part_of_the_class() -> None:
    """Skills re-bind Tools each run, so the surface is part of what worked."""
    a = derive(_trace("r1", ["query"], mcps=["revit"]))
    b = derive(_trace("r2", ["query"], mcps=["excel"]))

    assert a is not None and b is not None
    assert a[0] != b[0]


def test_a_run_with_no_tool_calls_has_no_class() -> None:
    """The thin end gets silence, which #53 says is the correct answer."""
    assert derive(_trace("r1", [], mcps=[])) is None


def test_the_agent_apps_own_controls_are_not_work() -> None:
    """Naming a chapter or renaming the chat drives the app, not the task."""
    # Older Traces carry no server per call; when every server was the app's, so was every call.
    assert derive(_trace("r1", ["mark_chapter"], mcps=["ccd_session"])) is None
    assert derive(_trace("r2", ["rename_chat"], mcps=["cursor-app-control"])) is None
    assert derive(_trace("r5", ["open_in_codex"], mcps=["codex_app"])) is None

    mixed = _trace("r3", [], mcps=["ccd_session", "revit"])
    mixed["tool_calls"] = [
        {"server": "ccd_session", "name": "mark_chapter"},
        {"server": "revit", "name": "query"},
    ]
    derived = derive(mixed)
    plain = derive(_trace("r4", ["query"], mcps=["revit"]))

    assert derived is not None and plain is not None
    assert derived[0] == plain[0]


def test_detect_groups_and_orders_by_how_often_a_class_recurred() -> None:
    classes = detect(
        [
            _trace("a1", ["query", "export"]),
            _trace("a2", ["query", "export"]),
            _trace("a3", ["query", "export"]),
            _trace("b1", ["search", "summarize"]),
        ]
    )

    assert [len(item.run_ids) for item in classes] == [3, 1]
    assert classes[0].run_ids == ("a1", "a2", "a3")
    assert classes[0].recurred
    assert not classes[1].recurred


def test_scored_runs_pair_without_a_human_matching_them() -> None:
    """"A third run of the same task class" had no mechanism."""
    traces = [
        _trace("win-02", ["query", "export"], stamp="2026-09-15T02:00:00+00:00"),
        _trace("win-01", ["query", "query", "export"], stamp="2026-09-15T01:00:00+00:00"),
        _trace("other", ["search"], stamp="2026-09-15T03:00:00+00:00"),
    ]
    scores = {"win-01": "s1.yaml", "win-02": "s2.yaml"}

    grouped = scored_runs_by_class(traces, scores)

    pairs = [[run.run_id for run in runs] for runs in grouped.values()]
    assert ["win-01", "win-02"] in pairs
    # An unscored run cannot be paired, so it is absent.
    assert not any("other" in pair for pair in pairs)


# --- through the lint -----------------------------------------------------


def _workspace(tmp_path: Path, traces: list[dict]) -> Path:
    workspace = tmp_path / "ws"
    (workspace / "memory" / "episodes").mkdir(parents=True)
    (workspace / "memory" / "traces").mkdir()
    (workspace / "skills").mkdir()
    (workspace / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    (workspace / "memory" / "graph.yaml").write_text("entities: []\nedges: []\n", encoding="utf-8")
    for trace in traces:
        (workspace / "memory" / "traces" / f"{trace['run_id']}.yaml").write_text(
            yaml.safe_dump(trace), encoding="utf-8"
        )
    return workspace


def test_lint_reports_a_class_that_came_back(tmp_path: Path) -> None:
    workspace = _workspace(
        tmp_path, [_trace("r1", ["query", "export"]), _trace("r2", ["query", "export"])]
    )

    findings = [f for f in lint_workspace(workspace).findings if f.group == "detection"]

    assert len(findings) == 1
    assert "r1, r2" in findings[0].detail
    assert "task_class:" in findings[0].fix


def test_lint_does_not_report_a_class_seen_once(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, [_trace("r1", ["query", "export"])])

    assert [f for f in lint_workspace(workspace).findings if f.group == "detection"] == []


def test_any_skill_naming_the_class_stops_the_report(tmp_path: Path) -> None:
    """A draft is the offer already made; a retired one is the operator saying no."""
    workspace = _workspace(
        tmp_path, [_trace("r1", ["query", "export"]), _trace("r2", ["query", "export"])]
    )
    key = lint_workspace(workspace).task_classes[0].key
    skill = workspace / "skills" / "audit.md"

    for mutate in (lambda p: None, confirm_skill, retire_skill):
        draft_skill(
            skill,
            id="audit",
            source_runs=["r1", "r2"],
            memory_ids=[],
            procedure="# Audit\n\n1. Query.\n",
            task_class=key,
        description="When this kind of work comes back.",
    )
        mutate(skill)
        detections = [f for f in lint_workspace(workspace).findings if f.group == "detection"]
        assert detections == [], f"still reported after {mutate}"


def test_a_workspace_of_chat_only_runs_says_why_it_is_silent(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, [_trace("c1", [], mcps=[]), _trace("c2", [], mcps=[])])

    report = lint_workspace(workspace)

    assert report.task_classes == ()
    assert any("correctly stays at T2" in note for note in report.notes)


def test_runs_of_only_app_controls_are_not_a_class_that_came_back(tmp_path: Path) -> None:
    runs = [_trace(f"c{index}", ["mark_chapter"], mcps=["ccd_session"]) for index in range(3)]
    workspace = _workspace(tmp_path, runs)

    report = lint_workspace(workspace)

    assert report.task_classes == ()
    assert any("agent app's own controls" in note for note in report.notes)



def test_the_codex_apps_computer_control_is_not_work() -> None:
    """24 unrelated runs became one "task class" by their `cua_repl: js` calls (2026-12-19)."""
    assert derive(_trace("r6", ["js"], mcps=["cua_repl"])) is None
    excalidraw = _trace("r7", [], mcps=["cua_repl"])
    excalidraw["tool_calls"] = [{"server": "cua_repl", "name": "js"}]
    assert derive(excalidraw) is None
