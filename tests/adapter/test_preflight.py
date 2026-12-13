"""Preflight proves a workspace runs; upgrade keeps it current (tickets 02, 04)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from adapter.__main__ import main as adapter_main
from adapter.claude import materialize_claude
from adapter.init import init_workspace
from adapter.preflight import hook_interpreter, run_preflight
from adapter.vendor import VENDORED_PACKAGES, apply_upgrade, plan_upgrade, read_stamp

ROOT = Path(__file__).resolve().parents[2]


def _status(report, name: str) -> str:
    return next(check.status for check in report.checks if check.name == name)


def _detail(report, name: str) -> str:
    return next(check.detail for check in report.checks if check.name == name)


def test_healthy_workspace_passes_every_check(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    report = run_preflight(workspace, framework_root=ROOT)

    assert not report.failed, report.render()
    assert _status(report, "hook round trip") == "pass"
    assert _status(report, "version") == "pass"
    assert _status(report, "hook events") == "pass"


def test_missing_runtime_fails_the_packages_check(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    shutil.rmtree(workspace / "src")

    report = run_preflight(workspace, framework_root=ROOT)

    assert report.failed
    assert _status(report, "packages") == "fail"


def test_round_trip_satisfied_from_outside_the_workspace_is_a_warning(tmp_path: Path) -> None:
    """The masking that hid this bug through v0.1 must show up as a finding.

    On a machine with memflayer installed, the hook imports the runtime even
    when the workspace carries none. The Trace appears, but the workspace is
    not portable — that is a warning, never a pass.
    """
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    shutil.rmtree(workspace / "src")

    report = run_preflight(workspace, framework_root=ROOT)
    round_trip = next(c for c in report.checks if c.name == "hook round trip")

    assert round_trip.status in {"warn", "fail"}
    if round_trip.status == "warn":
        assert "no runtime of its own" in round_trip.detail


def test_preflight_leaves_no_probe_residue(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    run_preflight(workspace, framework_root=ROOT)

    traces = workspace / "memory" / "traces"
    assert [p.name for p in traces.glob("*.yaml")] == []
    staging = traces / ".staging"
    assert not staging.exists() or list(staging.iterdir()) == []
    assert not (traces / ".hook-error.log").exists()
    journal = workspace / "memory" / "journal"
    assert not journal.exists() or list(journal.iterdir()) == []


def test_hook_interpreter_comes_from_the_workspace_not_this_machine(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    config = workspace / ".cursor" / "hooks.json"
    loaded = json.loads(config.read_text(encoding="utf-8"))
    for entries in loaded["hooks"].values():
        for entry in entries:
            entry["command"] = "/opt/some-other-python .cursor/hooks/write-trace.py"
    config.write_text(json.dumps(loaded), encoding="utf-8")

    assert hook_interpreter(workspace) == "/opt/some-other-python"


def _rewire_hooks(workspace: Path, interpreter: str) -> None:
    config = workspace / ".cursor" / "hooks.json"
    loaded = json.loads(config.read_text(encoding="utf-8"))
    for entries in loaded["hooks"].values():
        for entry in entries:
            entry["command"] = f"{interpreter} .cursor/hooks/write-trace.py"
    config.write_text(json.dumps(loaded), encoding="utf-8")


def test_hook_interpreter_without_yaml_fails_with_the_install_command(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    shim = tmp_path / "python-without-yaml"
    shim.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    shim.chmod(0o755)
    _rewire_hooks(workspace, str(shim))

    report = run_preflight(workspace, framework_root=ROOT)
    check = next(c for c in report.checks if c.name == "hook interpreter")

    assert check.status == "fail"
    assert "cannot import yaml" in check.detail
    assert "pyyaml" in (check.fix or "")


def test_hook_interpreter_that_does_not_exist_here_fails(tmp_path: Path) -> None:
    """A workspace materialized on another host can name a missing interpreter."""
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    _rewire_hooks(workspace, "/nonexistent-python")

    report = run_preflight(workspace, framework_root=ROOT)
    check = next(c for c in report.checks if c.name == "hook interpreter")

    assert check.status == "fail"
    assert "cannot be run" in check.detail
    assert "materialize" in (check.fix or "")


def test_codex_workspace_round_trips_its_hook(tmp_path: Path) -> None:
    """Codex finds its hook from where the session started, so preflight runs it from a subfolder.

    Preflight once could not resolve the command, reported "no Trace hook wired"
    while the interpreter check passed, and never exercised the Codex hook at all.
    """
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")

    report = run_preflight(workspace, framework_root=ROOT)

    assert _status(report, "hook interpreter") == "pass", report.render()
    assert _status(report, "hook round trip") == "pass", report.render()
    assert not report.failed


def test_a_codex_hook_found_through_git_fails_outside_a_git_repo(tmp_path: Path) -> None:
    """Preflight stripped the `$(git rev-parse …)` prefix, so it passed where Codex could not."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    config = workspace / ".codex" / "hooks.json"
    loaded = json.loads(config.read_text(encoding="utf-8"))
    legacy = 'python3 "$(git rev-parse --show-toplevel)/.codex/hooks/write-trace.py"'
    for groups in loaded["hooks"].values():
        groups[0]["hooks"][0]["command"] = legacy
    config.write_text(json.dumps(loaded), encoding="utf-8")

    report = run_preflight(workspace, framework_root=ROOT)

    assert _status(report, "hook round trip") == "fail", report.render()
    assert "git" in _detail(report, "hook round trip")


def test_the_round_trip_runs_every_wired_harness(tmp_path: Path) -> None:
    """Only the first wired harness was probed, so a broken second one passed unseen."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    materialize_claude(workspace)
    settings = workspace / ".claude" / "settings.json"
    settings.write_text(
        settings.read_text(encoding="utf-8").replace(".claude/hooks", "gone/.claude/hooks"),
        encoding="utf-8",
    )

    report = run_preflight(workspace, framework_root=ROOT)

    assert _status(report, "hook round trip") == "fail", report.render()
    assert "claude" in _detail(report, "hook round trip")


def test_strict_promotes_version_warnings(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    (workspace / "src" / "memory" / "lifecycle.py").write_text("# edited\n", encoding="utf-8")

    assert _status(run_preflight(workspace, framework_root=ROOT), "version") == "warn"
    assert run_preflight(workspace, framework_root=ROOT, strict=True).failed


def test_unparsable_graph_warns(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    (workspace / "memory" / "graph.yaml").write_text("entities: [oops\n", encoding="utf-8")

    report = run_preflight(workspace, framework_root=ROOT)

    assert _status(report, "memory") == "warn"
    assert "does not parse" in _detail(report, "memory")


# --- ticket 04 ------------------------------------------------------------


def test_plan_upgrade_reports_current_for_a_fresh_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    assert plan_upgrade(workspace, framework_root=ROOT).action == "current"


def test_plan_upgrade_installs_when_the_runtime_is_absent(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    shutil.rmtree(workspace / "src")

    decision = plan_upgrade(workspace, framework_root=ROOT)

    assert decision.action == "install"


def test_plan_upgrade_upgrades_a_stale_copy(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    # Simulate an older vendored copy that was never edited after stamping.
    target = workspace / "src" / "memory" / "lifecycle.py"
    target.write_text("# older release\n", encoding="utf-8")
    apply_upgrade(workspace, framework_root=ROOT, packages=())  # restamp only
    from adapter.vendor import tree_hash, write_stamp

    write_stamp(workspace, framework_root=ROOT)
    assert read_stamp(workspace)["tree_hash"] == tree_hash(workspace / "src")

    decision = plan_upgrade(workspace, framework_root=ROOT)

    assert decision.action == "upgrade"
    assert "memory/lifecycle.py" in decision.changed_files


def test_plan_upgrade_refuses_a_locally_edited_runtime(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    (workspace / "src" / "memory" / "lifecycle.py").write_text("# mine\n", encoding="utf-8")

    decision = plan_upgrade(workspace, framework_root=ROOT)

    assert decision.blocks
    assert "memory/lifecycle.py" in decision.changed_files


def test_plan_upgrade_refuses_an_unstamped_runtime(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    (workspace / "src" / "VERSION.yaml").unlink()

    assert plan_upgrade(workspace, framework_root=ROOT).blocks


def test_materialize_refuses_then_force_restores(tmp_path: Path, capsys) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    edited = workspace / "src" / "memory" / "lifecycle.py"
    edited.write_text("# mine\n", encoding="utf-8")

    assert adapter_main(["materialize", str(workspace)]) == 1
    assert "refusing to overwrite" in capsys.readouterr().err

    assert adapter_main(["materialize", str(workspace), "--force"]) == 0
    assert edited.read_text(encoding="utf-8") != "# mine\n"
    assert read_stamp(workspace)["packages"] == list(VENDORED_PACKAGES)


def test_materialize_installs_the_runtime_into_a_pre_vendor_workspace(tmp_path: Path) -> None:
    """A v0.1 workspace is repaired by running materialize."""
    workspace = tmp_path / "ws"
    init_workspace(workspace)
    shutil.rmtree(workspace / "src")

    assert adapter_main(["materialize", str(workspace)]) == 0

    for name in VENDORED_PACKAGES:
        assert (workspace / "src" / name / "__init__.py").is_file()
    assert read_stamp(workspace) is not None


def test_materialize_refuses_the_framework_checkout_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The checkout is not a workspace: template/ is the source, and nothing is vendored."""
    checkout = (tmp_path / "checkout").resolve()
    (checkout / "template").mkdir(parents=True)
    (checkout / "pyproject.toml").write_text("[project]\nversion = '0'\n", encoding="utf-8")
    monkeypatch.setattr("adapter.__main__.FRAMEWORK_ROOT", checkout)

    assert adapter_main(["materialize", str(checkout)]) == 1
    assert sorted(path.name for path in checkout.iterdir()) == ["pyproject.toml", "template"]


def test_a_version_bump_with_an_unchanged_runtime_restamps(tmp_path: Path) -> None:
    """Otherwise materialize says current while preflight says stale, forever."""
    import yaml as _yaml

    workspace = tmp_path / "ws"
    init_workspace(workspace)
    stamp_path = workspace / "src" / "VERSION.yaml"
    stamp = _yaml.safe_load(stamp_path.read_text(encoding="utf-8"))
    stamp["memflayer_version"] = "0.0.1"
    stamp_path.write_text(_yaml.safe_dump(stamp, sort_keys=False), encoding="utf-8")

    decision = plan_upgrade(workspace, framework_root=ROOT)

    assert decision.action == "upgrade"
    assert "restamp 0.0.1" in decision.detail
    assert "runtime unchanged" in decision.detail


def test_a_content_change_without_a_version_bump_says_so(tmp_path: Path) -> None:
    """Not "0.2.0 → 0.2.0", which reads as though nothing happened."""
    from adapter.vendor import tree_hash, write_stamp

    workspace = tmp_path / "ws"
    init_workspace(workspace)
    (workspace / "src" / "memory" / "lifecycle.py").write_text("# older\n", encoding="utf-8")
    write_stamp(workspace, framework_root=ROOT)
    assert read_stamp(workspace)["tree_hash"] == tree_hash(workspace / "src")

    decision = plan_upgrade(workspace, framework_root=ROOT)

    assert decision.action == "upgrade"
    assert "version not bumped" in decision.detail
    assert "→" not in decision.detail


def test_generated_instructions_match_system_md(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")

    report = run_preflight(workspace, framework_root=ROOT)

    assert _status(report, "instructions") == "pass", report.render()


def test_agents_md_written_from_an_older_system_md_is_stale(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    system = workspace / "System.md"
    system.write_text(system.read_text(encoding="utf-8") + "\nA new rule.\n", encoding="utf-8")

    check = next(c for c in run_preflight(workspace, framework_root=ROOT).checks
                 if c.name == "instructions")

    assert check.status == "warn"
    assert "AGENTS.md (codex)" in check.detail
    assert check.fix is not None and "--harness codex" in check.fix


def test_any_override_is_pointed_out_because_codex_reads_it_instead(tmp_path: Path) -> None:
    """A Devin-era materialize left Codex on an override two releases old."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    (workspace / "AGENTS.override.md").write_text(
        "# AgentZero System (generated)\n\nold rules\n", encoding="utf-8"
    )

    check = next(c for c in run_preflight(workspace, framework_root=ROOT).checks
                 if c.name == "instructions")

    assert check.status == "warn"
    assert "Codex reads it and never AGENTS.md" in check.detail
    assert check.fix is not None and "--harness codex" in check.fix


def test_a_workspace_moved_to_another_host_is_not_stale(tmp_path: Path) -> None:
    """Commands are spelled per host; python vs python3 is not drift."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    agents = workspace / "AGENTS.md"
    text = agents.read_text(encoding="utf-8")
    agents.write_text(text.replace("python3 -m", "python -m"), encoding="utf-8")

    report = run_preflight(workspace, framework_root=ROOT)

    assert _status(report, "instructions") == "pass"


def test_hook_events_an_older_memflayer_did_not_wire_are_pointed_out(tmp_path: Path) -> None:
    """A new event reaches a workspace only through materialize; the round trip still passes."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    materialize_claude(workspace)
    codex = workspace / ".codex" / "hooks.json"
    config = json.loads(codex.read_text(encoding="utf-8"))
    del config["hooks"]["SubagentStop"]
    codex.write_text(json.dumps(config), encoding="utf-8")
    claude = workspace / ".claude" / "settings.json"
    settings = json.loads(claude.read_text(encoding="utf-8"))
    settings["hooks"]["PostToolUse"] = [
        group for group in settings["hooks"]["PostToolUse"] if group.get("matcher") != "Bash"
    ]
    claude.write_text(json.dumps(settings), encoding="utf-8")

    report = run_preflight(workspace, framework_root=ROOT)
    check = next(check for check in report.checks if check.name == "hook events")

    assert check.status == "warn"
    assert "codex: SubagentStop" in check.detail
    assert "claude: PostToolUse Bash" in check.detail
    assert "cursor" not in check.detail
    assert check.fix is not None
    assert "--harness codex" in check.fix and "--harness claude" in check.fix



def test_a_cursor_rule_left_by_an_older_memflayer_is_reported_and_removed(
    tmp_path: Path,
) -> None:
    """Cursor reads AGENTS.md too, so the .mdc an older adapter wrote is the System twice."""
    workspace = tmp_path / "ws"
    init_workspace(workspace, harness="codex")
    rule = workspace / ".cursor" / "rules" / "system.mdc"
    rule.parent.mkdir(parents=True)
    rule.write_text(
        "---\ndescription: AgentZero System — discover Role\nalwaysApply: true\n---\n\nold\n",
        encoding="utf-8",
    )

    report = run_preflight(workspace, framework_root=ROOT)
    check = next(check for check in report.checks if check.name == "instructions")
    assert check.status == "warn"
    assert "twice" in check.detail
    assert check.fix is not None and str(workspace) in check.fix

    # Whichever harness is named, the upgrade removes it.
    assert adapter_main(["materialize", str(workspace), "--harness", "codex"]) == 0
    assert not rule.exists()
    assert _status(run_preflight(workspace, framework_root=ROOT), "instructions") == "pass"
