"""Vendored runtime packages: template sync, stamp, and a workspace that runs alone."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from adapter.init import init_workspace
from adapter.vendor import (
    VENDORED_PACKAGES,
    read_stamp,
    sync_template,
    template_drift,
    tree_hash,
)

ROOT = Path(__file__).resolve().parents[2]


def test_template_carries_the_runtime_packages_but_not_the_adapter() -> None:
    template_src = ROOT / "template" / "src"

    for name in VENDORED_PACKAGES:
        assert (template_src / name / "__init__.py").is_file(), name
    assert not (template_src / "adapter").exists()


def test_template_src_matches_framework_src() -> None:
    """Fails with the command that fixes it, like the System.md sync test."""
    drift = template_drift(ROOT)

    assert drift is None, drift


def test_template_is_the_one_source_of_workspace_files() -> None:
    """Root copies drifted from template/ four times; the root now has none."""
    for name in ("System.md", "OPERATOR.md", "mem", "mem.cmd", "skills"):
        assert (ROOT / "template" / name).exists(), name
        assert not (ROOT / name).exists(), name


def test_tree_hash_is_stable_and_content_sensitive(tmp_path: Path) -> None:
    package = tmp_path / "memory"
    package.mkdir()
    (package / "__init__.py").write_text("x = 1\n", encoding="utf-8")

    first = tree_hash(tmp_path, packages=("memory",))
    assert first == tree_hash(tmp_path, packages=("memory",))

    (package / "__init__.py").write_text("x = 2\n", encoding="utf-8")
    assert tree_hash(tmp_path, packages=("memory",)) != first


def test_sync_template_regenerates_and_prunes(tmp_path: Path) -> None:
    framework = tmp_path / "framework"
    (framework / "src" / "memory").mkdir(parents=True)
    (framework / "src" / "memory" / "__init__.py").write_text("", encoding="utf-8")
    stale = framework / "template" / "src" / "memory"
    stale.mkdir(parents=True)
    (stale / "gone.py").write_text("removed upstream\n", encoding="utf-8")

    sync_template(framework, packages=("memory",))

    assert (stale / "__init__.py").is_file()
    assert not (stale / "gone.py").exists()


def test_init_writes_a_stamp_matching_what_it_copied(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"

    init_workspace(workspace)

    stamp = read_stamp(workspace)
    assert stamp is not None
    assert stamp["packages"] == list(VENDORED_PACKAGES)
    assert stamp["memflayer_version"]
    assert stamp["tree_hash"] == tree_hash(workspace / "src")


def _without_framework_on_path() -> dict[str, str]:
    """A child interpreter that cannot see the framework checkout.

    The maintainer's machine carries an editable install of memflayer, so a
    workspace can import the packages whether or not they were vendored. Any
    test that means "works on its own" has to exclude that path explicitly.
    """
    return {"PYTHONNOUSERSITE": "1"}


def _run_in_clean_interpreter(code: str, *, cwd: Path) -> subprocess.CompletedProcess[str]:
    # An editable install can reach the framework through a .pth entry *or* a
    # meta_path finder. Stripping only sys.path would leave the finder, and the
    # test would pass while proving nothing — the masking that produced a wrong
    # diagnosis of the missing-runtime bug in the first place.
    prelude = (
        "import sys\n"
        f"sys.path = [p for p in sys.path if {str(ROOT / 'src')!r} not in p]\n"
        "sys.meta_path = [f for f in sys.meta_path "
        "if 'editable' not in getattr(f, '__module__', '').lower()]\n"
    )
    return subprocess.run(
        [sys.executable, "-c", prelude + code],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**_without_framework_on_path(), "PATH": "/usr/bin:/bin"},
    )


def test_initialised_workspace_runs_without_the_framework(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    init_workspace(workspace)

    result = _run_in_clean_interpreter(
        "sys.path.insert(0, 'src')\n"
        "from memory.__main__ import main\n"
        "raise SystemExit(main(['hot-set', '--memory-dir', 'memory']))\n",
        cwd=workspace,
    )

    assert result.returncode == 0, result.stderr
    assert "## Facts (0)" in result.stdout


def test_hand_copied_template_runs_without_the_framework(tmp_path: Path) -> None:
    """`cp -r template/ somewhere` must yield a workspace that works."""
    workspace = tmp_path / "copied"
    init_workspace(workspace, harness="codex")

    result = _run_in_clean_interpreter(
        "sys.path.insert(0, 'src')\nimport traces.hook, memory, skills, score\nprint('ok')\n",
        cwd=workspace,
    )

    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout


@pytest.mark.parametrize("package", VENDORED_PACKAGES)
def test_vendored_packages_import_only_stdlib_and_yaml(package: str) -> None:
    """Vendoring copies code, not dependencies; keep the dependency surface at one."""
    # Parse rather than grep: a docstring line beginning "from evidence the
    # harness wrote…" is not an import, and a line-based reader cannot tell.
    imported = set()
    for path in (ROOT / "src" / package).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported.add(node.module.split(".")[0])

    external = imported - {
        "__future__", "collections", "dataclasses", "datetime", "hashlib", "json",
        "math", "pathlib", "re", "sys", "typing", "argparse", "shutil", "tomllib", "filecmp",
        "subprocess", "contextlib", "ast", "csv", "os", "time", "unicodedata", "html", "importlib",
        "io", "shlex", "tempfile", "signal",
        "fcntl", "msvcrt", "functools", "contextvars", "select", "termios", "tty",
        *VENDORED_PACKAGES,
    }
    assert external <= {"yaml"}, f"{package} gained a dependency: {sorted(external)}"
