"""The Trace hook script every harness adapter copies into its hooks folder."""

from __future__ import annotations

import shutil
from pathlib import Path

from adapter.operator_files import is_ours

_ASSETS = Path(__file__).resolve().parent / "assets"
_RETIRED = ("write-trace.sh", "write-trace.cmd")
"""Shell wrappers no hook config has called since every adapter wired the `.py` script
directly. Removed from workspaces that an older version gave them to."""


def install_hook_script(hooks_dir: Path) -> None:
    """Copy the hook assets into `hooks_dir`, and drop the retired wrappers left there."""
    hooks_dir.mkdir(parents=True, exist_ok=True)
    for asset in _ASSETS.iterdir():
        if asset.is_file():
            shutil.copy2(asset, hooks_dir / asset.name)
    for name in _RETIRED:
        wrapper = hooks_dir / name
        if is_ours(wrapper):  # a project's own script may have the name
            wrapper.unlink()
