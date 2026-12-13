"""Run `memflayer setup` from the plugin's own copy, with a Python that has PyYAML.

The plugin is a whole framework checkout; this finds its root above this file, picks
an interpreter that can import yaml, and passes every argument through.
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


def framework_root() -> Path:
    for folder in Path(__file__).resolve().parents:
        if (folder / "src" / "adapter").is_dir() and (folder / "template").is_dir():
            return folder
    raise SystemExit("memflayer: the plugin has no src/adapter above this script")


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
    python = interpreter()
    if python is None:
        sys.stderr.write(
            "memflayer needs Python 3.11 or later with PyYAML, and none was found here.\n"
            "Fix: python3 -m pip install --user pyyaml, then run setup again.\n"
        )
        return 2
    root = framework_root()
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    command = [python, "-m", "adapter", "setup", *sys.argv[1:]]
    return subprocess.run(command, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
