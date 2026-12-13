"""A Codex subagent's turn: no prompt, no Stop, only SubagentStop."""

from __future__ import annotations

import os
import time
from pathlib import Path

import yaml

from traces.hook import handle_event


def _codex(event: str, turn_id: str, **fields: object) -> dict[str, object]:
    return {"hook_event_name": event, "session_id": "sess-1", "turn_id": turn_id, **fields}


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    (workspace / "memory").mkdir(parents=True)
    (workspace / "work" / "xcs236").mkdir(parents=True)
    return workspace


def test_a_subagents_turn_becomes_a_trace_when_it_stops(tmp_path: Path) -> None:
    """The first real one drew six files under work/ and left only staging behind."""
    ws = _workspace(tmp_path)
    shell = {"tool_name": "Bash", "tool_input": {"command": "node draw.js"}}

    handle_event(_codex("PostToolUse", "sub-1", **shell), ws)
    (ws / "work" / "xcs236" / "map.html").write_text("<svg/>", encoding="utf-8")
    written = handle_event(
        _codex("SubagentStop", "sub-1", agent_type="redesign_course_visuals"), ws
    )

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert trace["run_id"] == "sub-1"
    assert trace["subagent"] == "redesign_course_visuals"
    assert trace["task_as_asked"] == ""
    assert trace["shell_commands"] == ["node draw.js"]
    assert trace["work_files"] == ["work/xcs236/map.html"]


def test_a_subagent_stop_carrying_the_parents_turn_leaves_that_turn_open(
    tmp_path: Path,
) -> None:
    """The docs do not say whose turn id SubagentStop carries; a prompted turn waits for Stop."""
    ws = _workspace(tmp_path)

    handle_event(_codex("UserPromptSubmit", "parent-1", prompt="重做这些图"), ws)
    assert handle_event(_codex("SubagentStop", "parent-1", agent_type="drawer"), ws) is None
    (ws / "work" / "xcs236" / "map.html").write_text("<svg/>", encoding="utf-8")
    written = handle_event(_codex("Stop", "parent-1"), ws)

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert trace["task_as_asked"] == "重做这些图"
    assert "subagent" not in trace


def test_staged_runs_that_never_stopped_are_swept(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    staging = ws / "memory" / "traces" / ".staging"
    staging.mkdir(parents=True)
    orphan = staging / "sub-lost.meta.json"
    orphan.write_text("{}", encoding="utf-8")
    two_days_ago = time.time() - 2 * 24 * 3600
    os.utime(orphan, (two_days_ago, two_days_ago))

    handle_event(_codex("UserPromptSubmit", "t-1", prompt="hi"), ws)
    handle_event(_codex("Stop", "t-1"), ws)

    assert not orphan.exists()


def test_parallel_tool_calls_all_reach_the_trace(tmp_path: Path) -> None:
    """Codex runs commands in parallel; hooks rewriting one meta file tore it."""
    import subprocess
    import sys

    ws = _workspace(tmp_path)
    handle_event(_codex("UserPromptSubmit", "t-par", prompt="帮我生成一份课程笔记"), ws)
    src = Path(__file__).resolve().parents[2] / "src"
    script = (
        "import sys; from pathlib import Path; from traces.hook import handle_event; "
        "handle_event({'hook_event_name': 'PostToolUse', 'turn_id': 't-par', "
        "'tool_name': 'Bash', 'tool_input': {'command': 'echo ' + sys.argv[1]}}, "
        "Path(sys.argv[2]))"
    )
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(index), str(ws)],
            env={"PYTHONPATH": str(src), "PATH": "/usr/bin:/bin"},
        )
        for index in range(24)
    ]
    assert all(process.wait() == 0 for process in processes)
    (ws / "work" / "xcs236" / "notes.md").write_text("# notes", encoding="utf-8")

    written = handle_event(_codex("Stop", "t-par"), ws)

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert sorted(trace["shell_commands"]) == sorted(f"echo {index}" for index in range(24))
    assert trace["task_as_asked"] == "帮我生成一份课程笔记"


def test_a_torn_meta_file_from_an_older_hook_keeps_what_parses(tmp_path: Path) -> None:
    """The real one: valid JSON for 2788 bytes, then another write's tail."""
    ws = _workspace(tmp_path)
    staging = ws / "memory" / "traces" / ".staging"
    staging.mkdir(parents=True)
    torn = '{"started_epoch": 1.0, "prompt": "生成课程笔记"}' + 'missing:", missing)\''
    (staging / "t-old.meta.json").write_text(torn, encoding="utf-8")
    (ws / "work" / "xcs236" / "notes.md").write_text("# notes", encoding="utf-8")

    written = handle_event(_codex("Stop", "t-old"), ws)

    assert written is not None
    assert yaml.safe_load(written.read_text(encoding="utf-8"))["task_as_asked"] == "生成课程笔记"
    assert not (staging / "t-old.meta.json").exists()


def test_a_skill_read_through_the_shell_counts_as_loaded(tmp_path: Path) -> None:
    """Codex reads files with cat; a Skill it read four times was called unused."""
    ws = _workspace(tmp_path)
    (ws / "skills" / "slides").mkdir(parents=True)
    (ws / "skills" / "course-notes.md").write_text("---\nid: course-notes\n---\n", encoding="utf-8")
    (ws / "skills" / "slides" / "SKILL.md").write_text("---\nid: slides\n---\n", encoding="utf-8")
    harness_skill = tmp_path / "home" / ".codex" / "skills" / "visualize" / "SKILL.md"
    reads = [
        "cat skills/course-notes.md skills/builtin/_shared.md",
        f"sed -n '1,40p' {ws}/skills/slides/SKILL.md",
        f"cat '{harness_skill}' && cat Goal.md",
    ]

    handle_event(_codex("UserPromptSubmit", "t-sk", prompt="整理笔记"), ws)
    for command in reads:
        handle_event(
            _codex("PostToolUse", "t-sk", tool_name="Bash", tool_input={"command": command}), ws
        )
    (ws / "work" / "xcs236" / "notes.md").write_text("# notes", encoding="utf-8")
    written = handle_event(_codex("Stop", "t-sk"), ws)

    assert written is not None
    trace = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert trace["loaded_skill_ids"] == ["course-notes", "slides"]

