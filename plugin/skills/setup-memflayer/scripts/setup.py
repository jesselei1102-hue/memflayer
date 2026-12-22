"""Run `memflayer setup`, with every argument passed through.

Installed as a plugin, the whole framework is above this file: it runs from there, with
a Python that has PyYAML. Installed as a skill alone (`npx skills add`), only this folder
was copied: it runs the npm package of the same version instead, `npx memflayer`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

CANDIDATES = (
    "python3",
    "python",
    "py",
    "/opt/homebrew/bin/python3",
    "/usr/local/bin/python3",
    "/usr/bin/python3",
)
PROBE = "import sys, yaml; sys.exit(sys.version_info < (3, 11))"
VERSION = "0.7.5"
"""The npm package to run when no framework is above this file; kept equal to pyproject's."""


def framework_root() -> Path | None:
    for folder in Path(__file__).resolve().parents:
        if (folder / "src" / "adapter").is_dir() and (folder / "template").is_dir():
            return folder
    return None


def from_npm(args: list[str]) -> int:
    npx = shutil.which("npx")
    if npx is None:
        sys.stderr.write(
            "memflayer: this skill was installed without the framework, and npx is not here.\n"
            "Fix: install Node.js (it brings npx), or run:\n"
            "uv tool install git+https://github.com/jesselei1102-hue/memflayer\n"
        )
        return 2
    return subprocess.run([npx, "-y", f"memflayer@{VERSION}", "setup", *args]).returncode


def interpreter() -> str | None:
    found = [sys.executable, *(shutil.which(name) for name in CANDIDATES)]
    for python in dict.fromkeys(path for path in found if path):
        try:
            if subprocess.run([python, "-c", PROBE], capture_output=True).returncode == 0:
                return python
        except OSError:
            continue
    return None


def main() -> int:
    root = framework_root()
    if root is None:
        return from_npm(sys.argv[1:])
    python = interpreter()
    if python is None:
        sys.stderr.write(
            "memflayer needs Python 3.11 or later with PyYAML, and none was found here.\n"
            "Fix: python3 -m pip install --user pyyaml, then run setup again.\n"
        )
        return 2
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    command = [python, "-m", "adapter", "setup", *sys.argv[1:]]
    return subprocess.run(command, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
