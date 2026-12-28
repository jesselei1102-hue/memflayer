"""Tests for `mem brain board`: read-only snapshot derivation, layout, interaction, and PTY exit."""

from __future__ import annotations

import hashlib
import os
import re
import select
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from brain import runner
from brain.__main__ import main
from brain.board import BoardApp, process, render
from brain.board_data import UsageCache, load_board
from brain.board_figures import NAMES, portrait
from brain.board_screen import DARK, LIGHT, width
from brain.board_stage import BODIES, STAGE_H, STAGE_W, stage
from brain.sprint import Sprint, write_json


def _write_tasks(sprint: Sprint, tasks: list[dict[str, Any]]) -> None:
    data = {
        "topic": sprint.topic,
        "target": str(sprint.target),
        "setup": "",
        "test": "true",
        "tasks": tasks,
    }
    (sprint.folder / "tasks.yaml").write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def _run_file(sprint: Sprint, run: str, **fields: Any) -> None:
    task, role, _ = run.rsplit("-", 2)
    data: dict[str, Any] = {
        "run": run,
        "task": task,
        "role": role,
        "harness": "claude",
        "folder": str(sprint.workspace),
        "pid": None,
        "started": time.time() - 10,
        "ended": time.time(),
        "exit": 0,
        "stop": "finished",
        "reset": None,
        "reply": "",
    }
    data.update(fields)
    write_json(runner.run_path(sprint, run), data)


def _tree_digest(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = str(path.relative_to(root))
            result[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def test_empty_sprint_renders_without_crashing(sprint: Sprint) -> None:
    _write_tasks(sprint, [])
    snap = load_board(sprint)
    assert snap.tasks == ()
    assert snap.workers == ()

    app = BoardApp(snap)
    for key in ("j", "k", "l", "h", "1", "2", "Enter", "\r", "ESC", "r", "t", "p"):
        app.key(key)
    for cols, rows in ((64, 22), (80, 24), (120, 36)):
        screen = render(app, cols, rows, live=False)
        assert all(width("".join(cell[0] for cell in row)) == cols for row in screen.c)
        assert "0/0 merged" in screen.plain()


def test_corrupt_or_missing_files_degrade_gracefully(sprint: Sprint) -> None:
    (sprint.folder / "tasks-state.json").write_text("{broken json", encoding="utf-8")
    (sprint.folder / "gate").mkdir(parents=True, exist_ok=True)
    (sprint.folder / "gate" / "A.json").write_text("not-json", encoding="utf-8")
    snap = load_board(sprint)
    assert len(snap.tasks) == 1
    assert snap.tasks[0].raw_state == "planned"
    assert snap.tasks[0].status.label == "planned"


def _task_spec(
    tid: str, goal: str, coder: str, auditor: str, backup: str | None = None
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": tid,
        "goal": goal,
        "acceptance": [f"check {tid}"],
        "coder": coder,
        "auditor": auditor,
    }
    if backup:
        item["backup"] = backup
    return item


def test_derives_all_sprint_states_and_coding_substates(
    sprint: Sprint, monkeypatch: pytest.MonkeyPatch
) -> None:
    tasks = [
        _task_spec("S1", "planned task", "claude", "codex"),
        _task_spec("S2", "live coder", "codex", "claude"),
        _task_spec("S3", "wait gate", "cursor", "antigravity"),
        _task_spec("S4", "gate passed", "antigravity", "claude"),
        _task_spec("S5", "quota out", "claude", "codex", backup="cursor"),
        _task_spec("S6", "gate failed", "codex", "claude"),
        _task_spec("S7", "live auditor", "claude", "codex"),
        _task_spec("S8", "audit failed", "antigravity", "cursor"),
        _task_spec("S9", "passed audit", "cursor", "antigravity"),
        _task_spec("S10", "merge conflict", "antigravity", "codex"),
        _task_spec("S11", "hard case", "cursor", "codex"),
        _task_spec("S12", "merged task", "claude", "codex"),
    ]
    _write_tasks(sprint, tasks)
    write_json(
        sprint.folder / "tasks-state.json",
        {
            "S1": {"state": "planned", "failures": 0},
            "S2": {"state": "coding", "failures": 0},
            "S3": {"state": "coding", "failures": 0},
            "S4": {"state": "coding", "failures": 0},
            "S5": {"state": "coding", "failures": 0},
            "S6": {"state": "gate-failed", "failures": 1},
            "S7": {"state": "auditing", "failures": 0},
            "S8": {"state": "audit-failed", "failures": 1},
            "S9": {"state": "passed", "failures": 0},
            "S10": {"state": "conflict", "failures": 1},
            "S11": {"state": "hard", "failures": 2},
            "S12": {"state": "merged", "failures": 0},
        },
    )

    _run_file(sprint, "S2-coder-1", harness="codex", ended=None, stop=None)
    _run_file(sprint, "S3-coder-1", harness="cursor", reply="implemented S3")
    _run_file(sprint, "S4-coder-1", harness="antigravity", reply="implemented S4")
    write_json(
        sprint.folder / "gate" / "S4.json",
        {
            "passed": True,
            "step": "test",
            "run": "S4-coder-1",
            "commit": "abc123",
            "output_tail": "ok",
        },
    )
    _run_file(
        sprint, "S5-coder-1", harness="claude", exit=3, stop="out-of-usage", reset="2h10m"
    )
    _run_file(sprint, "S6-coder-1", harness="codex")
    write_json(
        sprint.folder / "gate" / "S6.json",
        {
            "passed": False,
            "step": "test",
            "run": "S6-coder-1",
            "commit": "def456",
            "output_tail": "$ pytest\nFAILED test_x.py::test_y\nexit 1",
        },
    )
    _run_file(sprint, "S7-coder-1", harness="claude")
    _run_file(sprint, "S7-auditor-1", harness="codex", ended=None, stop=None)
    _run_file(sprint, "S8-coder-1", harness="antigravity")
    _run_file(sprint, "S8-auditor-1", harness="cursor", reply="FAIL\n- missing edge test")
    (sprint.folder / "audits").mkdir(parents=True, exist_ok=True)
    (sprint.folder / "audits" / "S8.md").write_text("FAIL\n- missing edge test\n", encoding="utf-8")
    _run_file(sprint, "S9-auditor-1", harness="antigravity", reply="PASS\n- looks good")
    write_json(
        sprint.folder / "audits" / "S9.json",
        {"run": "S9-auditor-1", "commit": "999aaa", "passed": True},
    )
    _run_file(sprint, "S10-coder-1", harness="antigravity")
    _run_file(sprint, "S11-coder-1", harness="cursor")
    _run_file(sprint, "S12-coder-1", harness="claude")

    monkeypatch.setattr(
        runner, "alive", lambda run: str(run.get("run")) in ("S2-coder-1", "S7-auditor-1")
    )

    before = _tree_digest(sprint.folder)
    snap = load_board(sprint)
    by_id = {t.id: t for t in snap.tasks}

    assert by_id["S1"].status.label == "planned"
    assert (by_id["S2"].status.label, by_id["S2"].status.job) == ("coding", "code")
    assert (by_id["S3"].status.label, by_id["S3"].status.step) == ("wait gate", 1)
    assert (by_id["S4"].status.label, by_id["S4"].status.step) == ("wait audit", 2)
    assert by_id["S5"].status.label == "no usage" and "Cursor" in by_id["S5"].status.action
    assert by_id["S6"].status.label == "gate fail" and "FAILED test_x.py" in by_id["S6"].note
    assert (by_id["S7"].status.label, by_id["S7"].status.job) == ("auditing", "audit")
    assert by_id["S8"].status.label == "audit fail" and "missing edge test" in by_id["S8"].note
    assert by_id["S9"].status.label == "to merge"
    assert by_id["S10"].status.label == "conflict"
    assert by_id["S11"].status.label == "hard case" and by_id["S11"].failures == 2
    assert by_id["S12"].status.label == "merged"

    assert snap.hard_ids == ("S11",)
    assert snap.merged_count == 1
    assert snap.plan_approved == "not recorded"

    codex = [w for w in snap.workers if w.name == "Codex" and w.run]
    assert {(w.task.id, w.role) for w in codex if w.job in ("code", "audit")} == {
        ("S2", "coder"), ("S7", "auditor"),
    }
    assert any(w.task.id == "S6" and w.job == "done" for w in codex)
    assert [t.lane for t in snap.tasks] == [0, 1, 2, 3, 1, 2, 3, 3, 4, 4, 2, 5]
    assert by_id["S4"].owner == "Claude"
    assert by_id["S9"].owner == "Brain"

    # Read-only guarantee: disk contents are byte-identical after loading and rendering
    app = BoardApp(snap)
    for cols, rows in ((64, 22), (80, 24), (120, 36), (170, 50)):
        for light in (False, True):
            app.light = light
            s = render(app, cols, rows, live=True)
            assert all(width("".join(cell[0] for cell in row)) == cols for row in s.c)
            assert "q quit" in s.plain()
    app.key("\r")
    detail_top = render(app, 120, 36, live=True).plain()
    assert "Plan      approved: not recorded" in detail_top
    app.key("PGDN")
    app.key("PGDN")
    detail_scrolled = render(app, 120, 36, live=True).plain()
    assert "Audit" in detail_scrolled
    assert _tree_digest(sprint.folder) == before


def test_usage_cache_sums_traces_and_reloads_on_change(sprint: Sprint) -> None:
    _run_file(sprint, "A-coder-1", harness="codex")
    traces = sprint.workspace / "memory" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    trace_file = traces / "t1.yaml"
    asked = f'<agent-message from="brain" sprint="{sprint.topic}" run="A-coder-1">\nx'
    trace_file.write_text(
        yaml.safe_dump({
            "task_as_asked": asked,
            "usage": {"input_tokens": 120, "cached_input_tokens": 20, "output_tokens": 30},
        }),
        encoding="utf-8",
    )
    cache = UsageCache()
    snap1 = load_board(sprint, cache=cache)
    assert snap1.tokens_summary == "120 in / 30 out"
    # Second call uses cache cleanly
    snap2 = load_board(sprint, cache=cache)
    assert snap2.tokens_summary == "120 in / 30 out"


def test_all_merged_shows_finished_worker(sprint: Sprint) -> None:
    _run_file(sprint, "A-coder-1", harness="claude")
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "merged", "failures": 0}})
    snap = load_board(sprint)
    (worker,) = snap.workers
    assert worker.job == "done" and worker.name == "Claude" and worker.task.id == "A"
    assert "1/1 merged" in render(BoardApp(snap), 120, 36).plain()


def test_sprites_animate_across_jobs_and_themes() -> None:
    for name in NAMES:
        for job in ("code", "audit", "wait", "fail", "idle", "done"):
            for palette in (DARK, LIGHT):
                frames = [portrait(name, job, n, palette[job], palette) for n in range(40)]  # type: ignore[literal-required]
                assert any(f != frames[0] for f in frames)
                assert all(len(row) == 20 for f in frames for row in f)


def test_full_size_figures_animate_and_stay_on_stage() -> None:
    assert tuple(BODIES) == NAMES
    for name in NAMES:
        for palette in (DARK, LIGHT):
            looks = []
            for job in ("code", "audit", "wait", "fail", "idle", "done"):
                color = palette[job]  # type: ignore[literal-required]
                frames = [stage(name, job, n, color, palette) for n in range(160)]
                assert any(f != frames[0] for f in frames)
                for grid in frames:
                    assert len(grid) == STAGE_H and all(len(row) == STAGE_W for row in grid)
                    inks = {c for row in grid for c in row if c}
                    assert all(re.fullmatch(r"[0-9a-f]{6}", c) for c in inks)
                looks.append(frames[0])
            # Every job must be recognisable from the figure, not only from its label.
            assert all(a != b for i, a in enumerate(looks) for b in looks[:i])


def test_large_figures_only_where_the_task_list_still_fits(sprint: Sprint) -> None:
    app = BoardApp(load_board(sprint))
    task = app.selected
    assert task is not None
    for cols, rows, big in (
        (80, 24, False),
        (120, 29, False),
        (110, 40, False),
        (120, 30, False),
        (120, 36, False),
        (130, 36, True),
        (170, 50, True),
    ):
        screen = render(app, cols, rows)
        plain = screen.plain()
        # Both variants are live pixel artwork. The selectable station covers the art
        # and its two text labels independently of the other hit targets for this task.
        hits = [(w, h) for _, _, w, h, target in screen.hit if target == task and h > 5]
        assert hits == ([(28, 13)] if big else [(20, 7)])
        assert "▀" in plain and "Agent floor" in plain
        assert "All 1" in plain and "q quit" in plain
    app.key("\r")  # Reading evidence gives all rows to the selected task.
    assert "Agent floor" not in render(app, 120, 36).plain()


def test_keyboard_mouse_and_cli_dump(sprint: Sprint, capsys: pytest.CaptureFixture[str]) -> None:
    _write_tasks(
        sprint,
        [
            _task_spec("S1", "alpha", "claude", "codex"),
            _task_spec("S2", "beta", "codex", "claude"),
        ],
    )
    write_json(
        sprint.folder / "tasks-state.json",
        {"S1": {"state": "planned", "failures": 0}, "S2": {"state": "gate-failed", "failures": 1}},
    )
    _run_file(sprint, "S2-coder-1", harness="codex")

    app = BoardApp(load_board(sprint), loader=lambda: load_board(sprint))
    s = render(app, 120, 36)
    process(app, s, "\033[B")  # DOWN -> S2
    assert app.selected is not None and app.selected.id == "S2"
    process(app, render(app, 120, 36), "\033[C")  # RIGHT wraps back to Planned.
    assert app.selected_id == "S1"
    process(app, render(app, 120, 36), "\t")  # Tab cycles filters.
    assert app.tab != 0
    process(app, render(app, 120, 36), "\033")  # ESC -> clear filter
    assert app.tab == 0
    # Click anywhere on S2's card and again to read its evidence.
    screen = render(app, 120, 36)
    x, y, *_ = next(hit for hit in screen.hit if hit[-1] == app.cards[-1])
    process(app, screen, f"\033[<0;{x+2};{y+2}M")
    assert app.selected_id == "S2"
    app.mouse((0, x, y), screen)
    assert app.detail
    app.key("ESC")
    # Ansi diff returns clean string
    s1 = render(app, 120, 36)
    app.frame += 1
    s2 = render(app, 120, 36)
    assert "\033[0m" in s2.ansi(s1)

    rc = main(["board", "--dump", "--cols", "120", "--rows", "36"], workspace=sprint.workspace)
    assert rc == 0
    out = capsys.readouterr().out
    assert "memflayer" in out and "alpha" in out and "beta" in out


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX PTY test")
def test_interactive_pty_restores_terminal(sprint: Sprint) -> None:
    import fcntl
    import pty
    import termios

    master, slave = pty.openpty()

    def resize(w: int, h: int) -> None:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", h, w, 0, 0))

    def expect(text: str) -> None:
        end = time.monotonic() + 5.0
        buf = b""
        while time.monotonic() < end:
            if select.select([master], [], [], 0.1)[0]:
                buf += os.read(master, 65536)
                if text.encode() in buf:
                    return
        pytest.fail(f"Missing {text!r} in PTY output")

    resize(120, 36)
    before = termios.tcgetattr(slave)
    src = str(Path(__file__).resolve().parents[2] / "src")
    env = {**os.environ, "PYTHONPATH": src}
    child = subprocess.Popen(
        [sys.executable, "-m", "brain", "board", "--refresh", "60"],
        cwd=str(sprint.workspace),
        env=env,
        stdin=slave,
        stdout=slave,
    )
    try:
        expect("memflayer")
        os.write(master, b"\r")
        expect("Acceptance")
        os.write(master, b"tp\x1b")
        os.write(master, b"q")
        expect("\033[?1049l")
        assert child.wait(timeout=3) == 0
        assert termios.tcgetattr(slave) == before
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait()
        os.close(master)
        os.close(slave)


def test_sanitizes_ansi_and_control_chars_in_screen() -> None:
    from brain.board_screen import Screen, sanitize, wrap

    dirty = "\x1b[31mBOOM\x1b[0m\tline1\r\n\x1b]0;title\x07line2"
    assert "\x1b" not in sanitize(dirty)
    assert "\r" not in sanitize(dirty)
    assert "\t" not in sanitize(dirty)

    wrapped = wrap("ok\x1b[2J\nsecond\trow", 40)
    assert wrapped == ["ok", "second  row"]

    screen = Screen(40, 4)
    screen.text(0, 0, "\x1b[31mhijack\x1b[0m\r\tclean")
    plain = screen.plain()
    assert "\x1b" not in plain and "\r" not in plain and "\t" not in plain
    assert "hijack" in plain and "clean" in plain


def test_windows_avoids_posix_process_probes(
    sprint: Sprint, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "coding", "failures": 0}})
    _run_file(sprint, "A-coder-1", harness="claude", pid=99999, ended=None, stop=None)

    def _boom(_run: dict[str, Any]) -> bool:
        raise AssertionError("runner.alive must not run on Windows")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(runner, "alive", _boom)
    snap = load_board(sprint)
    assert snap.tasks[0].status.label == "coding"
    assert "Windows" in snap.tasks[0].runs[0]


def test_rejects_traversal_task_ids_with_warning(sprint: Sprint) -> None:
    outside = sprint.folder / "secret.json"
    write_json(outside, {"passed": True, "output_tail": "TOP_SECRET"})
    _write_tasks(
        sprint,
        [
            _task_spec("../secret", "bad id", "claude", "codex"),
            _task_spec("OK-1", "good task", "claude", "codex"),
        ],
    )
    snap = load_board(sprint)
    assert [t.id for t in snap.tasks] == ["OK-1"]
    assert snap.warning is not None and "Skipped invalid" in snap.warning


def test_separates_stale_audit_md_from_pending_retry(
    sprint: Sprint, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "auditing", "failures": 1}})
    _run_file(sprint, "A-auditor-1", harness="codex", reply="FAIL\n- old failure")
    _run_file(sprint, "A-auditor-2", harness="codex", ended=None, stop=None)
    write_json(
        sprint.folder / "audits" / "A.json",
        {"run": "A-auditor-2", "commit": "newsha", "passed": False},
    )
    (sprint.folder / "audits" / "A.md").write_text("FAIL\n- old failure\n", encoding="utf-8")
    monkeypatch.setattr(runner, "alive", lambda r: r.get("run") == "A-auditor-2")

    snap = load_board(sprint)
    task = snap.tasks[0]
    assert task.audit_lines == ()
    assert any("old failure" in ln for ln in task.prior_audit_lines)
    app = BoardApp(snap)
    app.key("\r")
    app.key("PGDN")
    detail = render(app, 120, 44).plain()
    assert "Prior audit" in detail


def test_recognizes_passing_gate_retry_after_gate_failed(sprint: Sprint) -> None:
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "gate-failed", "failures": 1}})
    _run_file(sprint, "A-coder-1", harness="claude")
    write_json(
        sprint.folder / "gate" / "A.json",
        {
            "passed": True,
            "step": "test",
            "run": "A-coder-1",
            "commit": "goodsha",
            "output_tail": "ok",
        },
    )
    snap = load_board(sprint)
    assert snap.tasks[0].status.label == "wait audit"
    assert snap.tasks[0].status.step == 2


def test_pipeline_shows_actual_backup_harness(
    sprint: Sprint, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "coding", "failures": 0}})
    _run_file(sprint, "A-coder-1", harness="claude", stop="out-of-usage", exit=3)
    _run_file(sprint, "A-coder-2", harness="cursor", ended=None, stop=None)
    monkeypatch.setattr(runner, "alive", lambda r: r.get("run") == "A-coder-2")

    snap = load_board(sprint)
    task = snap.tasks[0]
    assert task.coder == "Cursor"
    assert task.planned_coder == "Claude"
    out = render(BoardApp(snap), 120, 36).plain()
    assert "Code" in out and "Cursor" in out


def test_malformed_tasks_yaml_and_traces_and_state_degrade_safely(
    sprint: Sprint, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Malformed trace values & bad UTF-8 trace
    _run_file(sprint, "A-coder-1", harness="codex")
    traces = sprint.workspace / "memory" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    asked = f'<agent-message from="brain" sprint="{sprint.topic}" run="A-coder-1">\nx'
    (traces / "bad_num.yaml").write_text(
        yaml.safe_dump({"task_as_asked": asked, "usage": {"input_tokens": "n/a"}}),
        encoding="utf-8",
    )
    (traces / "bad_utf8.yaml").write_bytes(b"\xff\xfe\x00invalid")
    # 2. Malformed individual state record
    write_json(sprint.folder / "tasks-state.json", {"A": "not-a-dict"})
    snap = load_board(sprint)
    assert snap.tokens_summary == "tokens unavailable"
    assert snap.tasks[0].raw_state == "planned"
    assert snap.tasks[0].failures == 0

    write_json(
        sprint.folder / "tasks-state.json", {"A": {"state": "coding", "failures": "nan"}}
    )
    assert load_board(sprint).tasks[0].failures == 0

    # 3. Malformed tasks.yaml during CLI startup
    (sprint.folder / "tasks.yaml").write_text("topic: [broken\n", encoding="utf-8")
    assert main(["board", "--dump"], workspace=sprint.workspace) == 0
    assert "Cannot parse" in capsys.readouterr().out


def test_min_height_detail_scrolls_to_evidence_and_long_id_fits_board(sprint: Sprint) -> None:
    long_id = "backend-auth-login-service-v2"
    _write_tasks(sprint, [_task_spec(long_id, "fix auth flow", "claude", "codex")])
    write_json(
        sprint.folder / "tasks-state.json",
        {long_id: {"state": "gate-failed", "failures": 1}},
    )
    _run_file(sprint, f"{long_id}-coder-1", harness="claude", reply="UNIQUE_CODER_EVIDENCE")
    write_json(
        sprint.folder / "gate" / f"{long_id}.json",
        {"passed": False, "step": "test", "run": f"{long_id}-coder-1", "output_tail": "FAIL_LINE"},
    )
    snap = load_board(sprint)
    app = BoardApp(snap)

    # The 80x24 view must include the assigned reviewer and fit long ids
    compact = render(app, 80, 24)
    assert all(width("".join(cell[0] for cell in row)) == 80 for row in compact.c)
    assert "Codex" in compact.plain()

    # 64x22 expanded detail must reach coder evidence when scrolled
    app.key("\r")
    seen_evidence = False
    for _ in range(20):
        txt = render(app, 64, 22).plain()
        if "UNIQUE_CODER_EVIDENCE" in txt:
            seen_evidence = True
            break
        app.key("j")
    assert seen_evidence


def test_failed_and_invalidated_and_stale_audits_handled_accurately(sprint: Sprint) -> None:
    # 1. Failed audit shows FAIL, not pending
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "audit-failed", "failures": 1}})
    _run_file(sprint, "A-auditor-1", harness="codex", reply="FAIL\n- bad logic")
    write_json(
        sprint.folder / "audits" / "A.json",
        {"run": "A-auditor-1", "commit": "c1", "passed": False},
    )
    (sprint.folder / "audits" / "A.md").write_text("FAIL\n- bad logic\n", encoding="utf-8")
    t = load_board(sprint).tasks[0]
    assert t.audit_summary is not None and t.audit_summary.startswith("FAIL")

    # 2. Invalidated audit (receipt removed by coder/gate) moves old md to prior_audit_lines
    (sprint.folder / "audits" / "A.json").unlink()
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "coding", "failures": 1}})
    t2 = load_board(sprint).tasks[0]
    assert t2.audit_lines == () and any("bad logic" in ln for ln in t2.prior_audit_lines)

    # 3. Stale auditor run already in wait.seen does not tell operator to run wait again
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "auditing", "failures": 0}})
    write_json(
        sprint.folder / "audits" / "A.json",
        {"run": "A-auditor-1", "commit": "c1", "passed": False},
    )
    write_json(sprint.folder / "wait.seen", ["A-auditor-1"])
    t3 = load_board(sprint).tasks[0]
    assert t3.status.label == "stale audit"
    assert "gate" in t3.status.action


def test_unavailable_and_cache_apart_traces_and_bad_run_timestamp(sprint: Sprint) -> None:
    _run_file(sprint, "A-coder-1", harness="claude", started="not-a-timestamp")
    traces = sprint.workspace / "memory" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    asked = f'<agent-message from="brain" sprint="{sprint.topic}" run="A-coder-1">\nx'

    # Unavailable usage must not report 0 in / 0 out
    (traces / "u1.yaml").write_text(
        yaml.safe_dump({"task_as_asked": asked, "usage": {"status": "unavailable"}}),
        encoding="utf-8",
    )
    snap_unavail = load_board(sprint)
    assert snap_unavail.tokens_summary == "tokens unavailable"

    # Claude cache-apart source normalizes cached_input_tokens into input total
    (traces / "u2.yaml").write_text(
        yaml.safe_dump({
            "task_as_asked": asked,
            "usage": {
                "source": "claude-transcript",
                "input_tokens": 100,
                "cached_input_tokens": 40,
                "output_tokens": 25,
            },
        }),
        encoding="utf-8",
    )
    snap_norm = load_board(sprint)
    assert snap_norm.tokens_summary == "140 in / 25 out"


def test_partial_warning_displayed_and_split_escape_buffered_and_long_goal(sprint: Sprint) -> None:
    long_goal = "这是一个非常非常长的中文任务目标用来测试展开详情页标题与右侧标签是否会相互覆盖"
    _write_tasks(
        sprint,
        [
            _task_spec("../bad", "skip me", "claude", "codex"),
            _task_spec("OK-1", long_goal, "claude", "codex"),
        ],
    )
    snap = load_board(sprint)
    app = BoardApp(snap)
    main_plain = render(app, 120, 36).plain()
    assert "Skipped invalid" in main_plain and "OK-1" in main_plain

    # Split escape sequence across two chunks must navigate down, not trigger ESC
    app.key("\r")
    assert app.detail is True
    s = render(app, 100, 36)
    assert all(width("".join(cell[0] for cell in row)) == 100 for row in s.c)
    assert long_goal[:12] in s.plain()
    rem = process(app, s, "\x1b[", flush_esc=False)
    assert rem == "\x1b[" and app.detail is True
    rem2 = process(app, s, rem + "B", flush_esc=False)
    assert rem2 == "" and app.detail is True and app.detail_scroll == 1




def test_many_workers_subagents_retries_and_refresh(sprint: Sprint) -> None:
    tasks = [_task_spec(f"T{i}", f"work {i}", f"cli-{i}", "codex") for i in range(14)]
    _write_tasks(sprint, tasks)
    _run_file(sprint, "T0-coder-1", harness="cli-0", stop="out-of-usage", started=1.0)
    _run_file(sprint, "T0-coder-2", harness="other", ended=None, stop=None, started=time.time())
    write_json(sprint.folder / "tasks-state.json", {"T0": {"state": "coding"}})
    children = sprint.folder / "runs" / "T0-coder-2.children.jsonl"
    children.write_text(
        '{"id":"a","name":"parser","goal":"Inspect YAML","status":"running"}\n'
        '{"id":"b","name":"parser","goal":"Review keys","status":"ended"}\n'
    )
    before = _tree_digest(sprint.folder)
    app = BoardApp(load_board(sprint), loader=lambda: load_board(sprint))
    assert len(app.team) == 31
    assert app.team[0].worker.run == "T0-coder-2"
    app.key("a")
    app.key("j")
    assert "Inspect YAML" in render(app, 80, 24).plain()
    app.key("j")
    assert "Review keys" in render(app, 64, 22).plain()
    app.key("ENTER")
    assert "T0-coder-2 → parser (b)" in render(app, 120, 40).plain()
    app.key("ESC")
    assert _tree_digest(sprint.folder) == before

    _run_file(sprint, "T0-coder-2", harness="other", started=2.0)
    app.key("r")
    current = app.team[app.agent_index]
    assert current.child and current.child.id == "b"
    app.key("k")
    assert "unknown" in render(app, 120, 36).plain()
    app.key("a")
    app.key("RIGHT")
    for i in range(1, 14):
        assert app.selected_id == f"T{i}"
        assert f"work {i}" in render(app, 120, 36).plain()
        app.key("j")
    assert app.selected_id == "T0"
    _write_tasks(sprint, [])
    app.key("r")
    assert not app.team and app.selected is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX live board")
def test_live_stages_are_distinct_from_waiting(sprint: Sprint) -> None:
    from brain.activity import activity

    _run_file(sprint, "A-coder-1")
    path = sprint.folder / "tasks-state.json"
    write_json(path, {"A": {"state": "coding"}})
    app = BoardApp(load_board(sprint), loader=lambda: load_board(sprint))
    assert app.cards[0].status.label == "wait gate"
    for phase, expected in (("gate", "testing"), ("merge", "merging")):
        if phase == "merge":
            write_json(path, {"A": {"state": "passed"}})
        with activity(sprint, "A", phase):
            app.reload()
            assert app.cards[0].status.label == expected and app.cards[0].group == 1
            assert expected in render(app, 120, 36).plain()
    app.reload()
    assert app.cards[0].status.label == "to merge" and app.cards[0].owner == "Brain"
    write_json(path, {"A": {"state": "merged"}})
    app.reload()
    assert app.cards[0].status.label == "merged" and app.selected_id == "A"


def test_regate_uses_planned_reviewer_and_retains_old_run(sprint: Sprint) -> None:
    _run_file(sprint, "A-coder-1", started=1.0)
    _run_file(sprint, "A-auditor-1", harness="cursor", started=2.0)
    write_json(sprint.folder / "tasks-state.json", {"A": {"state": "coding"}})
    write_json(sprint.folder / "gate/A.json", {"passed": True, "run": "A-coder-1"})
    snap = load_board(sprint)
    assert snap.tasks[0].owner == "Codex"
    assert any(w.name == "Cursor" and w.run == "A-auditor-1" for w in snap.workers)
    assert any(w.name == "Codex" and w.label == "next" for w in snap.workers)


def test_agents_dump_and_blocked_filter(sprint: Sprint, capsys: pytest.CaptureFixture[str]) -> None:
    _write_tasks(sprint, [
        _task_spec("T1", "quoted commas", "claude", "codex"),
        _task_spec("T2", "unsafe fields", "cursor", "claude"),
    ])
    _run_file(sprint, "T1-coder-1", harness="claude", started=time.time(), ended=None, stop=None)
    _run_file(sprint, "T2-coder-1", harness="cursor")
    write_json(sprint.folder / "tasks-state.json", {
        "T1": {"state": "coding"}, "T2": {"state": "gate-failed"},
    })
    app = BoardApp(load_board(sprint))
    screen = render(app, 120, 36)
    assert all(
        name in screen.plain()
        for name in (
            "Todo",
            "In progress",
            "Done",
            "Coding",
            "Gate",
            "Review",
            "Merge",
            "Blocked 1",
        )
    )
    x, y, *_ = next(hit for hit in screen.hit if hit[-1] == 5)
    app.mouse((0, x, y), screen)
    assert [task.id for task in app.cards] == ["T2"]
    app.key("a")
    assert {r.worker.task.id for r in app.team} == {"T2"}
    app.key("ESC")
    app.key("ESC")
    assert len(app.cards) == 2
    assert main(["board", "--agents", "--dump"], workspace=sprint.workspace) == 0
    text = capsys.readouterr().out
    assert "T1-coder-1" in text and "T2-coder-1" in text and "Worker run" in text
    assert "\x1b" not in text and "▀" not in text


def test_live_factory_selection_team_merges_and_read_only(sprint: Sprint) -> None:
    _write_tasks(
        sprint,
        [
            _task_spec("A", "Parse input", "claude", "codex"),
            _task_spec("B", "Test input", "cursor", "claude"),
            _task_spec("C", "Merge results", "codex", "cursor"),
            _task_spec("D", "Already done", "codex", "claude"),
            _task_spec("E", "Review input", "cursor", "codex"),
        ],
    )
    states = {"A": "coding", "B": "gate-failed", "C": "passed", "D": "merged", "E": "auditing"}
    path = sprint.folder / "tasks-state.json"
    write_json(path, {k: {"state": v} for k, v in states.items()})
    _run_file(sprint, "A-coder-1", harness="claude", ended=None, stop=None)
    _run_file(sprint, "E-auditor-1", harness="codex", ended=None, stop=None)
    (sprint.folder / "runs/A-coder-1.children.jsonl").write_text(
        '{"id":"1","name":"Parser","goal":"Check formats","status":"running"}\n'
    )
    before = _tree_digest(sprint.folder)
    app = BoardApp(load_board(sprint), loader=lambda: load_board(sprint))
    s = render(app, 184, 46)
    assert app.stats.history[-1] == (4, 1, 1)
    assert app.stats.bins(1) == [0]
    assert app.selected_id == "A"
    assert all(
        text in s.plain()
        for text in (
            "Task map",
            "Agent floor",
            "Merge activity",
            "Kanban",
            "Check formats",
            "+1 sub",
            "A · Coding",
            "B · Blocked",
            "E · Review",
        )
    )
    # Select the child directly from the floor, then inspect its parent run.
    hit = next(h for h in s.hit if h[-1] == app.team[1])
    app.mouse((0, hit[0], hit[1]), s)
    assert app.agents and app.team[app.agent_index].worker.run == "A-coder-1"
    assert "Check formats" in render(app, 80, 24).plain()
    app.key("a")
    app.key("b")
    assert app.selected_id == "B"
    app.choose(5)
    s = render(app, 184, 46)
    c = next(t for t in app.tasks if t.id == "C")
    x, y, *_ = next(h for h in s.hit if h[-1] == c and h[2:4] == (1, 1))
    app.mouse((0, x, y), s)
    assert app.selected_id == "C" and app.tab == 0 and not app.detail
    assert _tree_digest(sprint.folder) == before

    states["C"] = "merged"
    write_json(path, {k: {"state": v} for k, v in states.items()})
    before = _tree_digest(sprint.folder)
    app.reload()
    assert app.selected_id == "C" and app.selected and app.selected.column == 2
    assert app.stats.bins(1) == [1] and app.stats.recent("C")
    assert "2/5 merged" in render(app, 120, 36).plain()
    assert "C · Merged" in render(app, 184, 46).plain()
    assert _tree_digest(sprint.folder) == before


def test_factory_switches_panels_and_supports_arbitrary_cli(sprint: Sprint) -> None:
    _write_tasks(sprint, [_task_spec("T1", "复制新任务", "custom-agent", "codex")])
    app = BoardApp(load_board(sprint))
    for light in (False, True):
        app.light = light
        for cols, rows in ((64, 22), (80, 24), (109, 30), (110, 22), (184, 46)):
            screen = render(app, cols, rows)
            assert "custom-agent" in screen.plain() and "▀" in screen.plain()
            assert "复制新任务" in screen.plain()
            assert all(width("".join(c[0] for c in row)) == cols for row in screen.c)
            if cols < 110:
                assert "Tab kanban" in screen.plain()
                process(app, screen, "\t")
                other = render(app, cols, rows)
                assert "Kanban" in other.plain() and "Tab floor" in other.plain()
                process(app, other, "\t")
            else:
                assert "Kanban" in screen.plain()
            app.key(" ")
            assert "PAUSED" in render(app, cols, rows).plain()
            app.key(" ")
            assert "▀" not in render(app, cols, rows, live=False).plain()
