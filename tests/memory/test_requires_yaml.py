"""A Python without PyYAML gets a fix, not a traceback (WorkBuddy and Doubao Work ship one)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

_BLOCK_YAML = """
import sys

class _NoYaml:
    def find_spec(self, name, path=None, target=None):
        if name == "yaml" or name.startswith("yaml."):
            raise ModuleNotFoundError("No module named 'yaml'", name="yaml")
        return None

sys.meta_path.insert(0, _NoYaml())
"""


@pytest.mark.parametrize("package", ["memory", "knowledge", "skills"])
def test_a_command_without_pyyaml_says_how_to_fix_it(tmp_path: Path, package: str) -> None:
    (tmp_path / "sitecustomize.py").write_text(_BLOCK_YAML, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT / "src")])}

    done = subprocess.run(
        [sys.executable, "-m", package, "--help"],
        capture_output=True, text=True, env=env, cwd=tmp_path,
    )

    assert done.returncode == 1
    assert "memflayer needs PyYAML" in done.stderr
    assert 'pip install "pyyaml' in done.stderr
    assert "Traceback" not in done.stderr
