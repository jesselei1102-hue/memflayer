"""Vendored runtime packages: sync into template/, hash them, stamp a workspace.

`template/` is everything the operator takes in order to use the agent, so the
packages a workspace needs to run are committed there and `init` stays a pure
copy. The boundary is host dependence: hook wiring is resolved per machine and
per harness so it is generated; these packages are identical on
every machine so they are copied.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from adapter.operator_files import RefusedError, lacks_lines, merge_gitignore
from memory.host import command

VENDORED_PACKAGES: tuple[str, ...] = (
    "brain",
    "journal",
    "knowledge",
    "memory",
    "skills",
    "score",
    "traces",
)
"""`adapter` is deliberately absent: it creates and refreshes workspaces."""

LAUNCHERS: tuple[str, ...] = ("mem", "mem.cmd")
"""The workspace entry point, kept in template/; installed and refreshed with the runtime.

template/ is the one source of every workspace file. The runtime is the exception: it
is written in src/ and copied to template/src by `sync-template`.
"""

CONVENTION_FILES: tuple[str, ...] = ("System.md", "OPERATOR.md", ".gitignore")
CONVENTION_TREES: tuple[str, ...] = ("skills/builtin",)
"""Framework-owned files `init` copies into a workspace: replaced on upgrade when stale,
refused when the operator edited them, except `.gitignore`, which is only
ever added to. Goal.md, knowledge.yaml, memory/, work/, audit/ and learned Skills
are the operator's and never written; only an old Role.md is moved to Goal.md, once."""

SEEDED_FILES: tuple[str, ...] = ("memory/graph.yaml",)
"""Created when a workspace predates them, never replaced; so is every `.gitkeep`."""

STAMP_NAME = "VERSION.yaml"
SYNC_COMMAND = command("adapter sync-template")

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


def framework_version(framework_root: Path) -> str:
    """Read [project].version from the framework's pyproject.toml."""
    payload = tomllib.loads((framework_root / "pyproject.toml").read_text(encoding="utf-8"))
    return str(payload["project"]["version"])


def tree_hash(src_root: Path, *, packages: Sequence[str] = VENDORED_PACKAGES) -> str:
    """Stable digest over the vendored `.py` contents, keyed by relative path."""
    digest = hashlib.sha256()
    for name in sorted(packages):
        package = src_root / name
        for path in sorted(package.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            digest.update(str(path.relative_to(src_root).as_posix()).encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return f"sha256:{digest.hexdigest()}"


def sync_template(
    framework_root: Path, *, packages: Sequence[str] = VENDORED_PACKAGES
) -> list[str]:
    """Regenerate `template/src` from the runtime packages under `src/`."""
    written: list[str] = []
    source_root = framework_root / "src"
    target_root = framework_root / "template" / "src"
    target_root.mkdir(parents=True, exist_ok=True)
    for name in packages:
        source = source_root / name
        if not source.is_dir():
            raise FileNotFoundError(f"framework package not found: {source}")
        target = target_root / name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(source, target, ignore=_IGNORE)
        written.append(f"src/{name}")
    return written


def template_drift(
    framework_root: Path, *, packages: Sequence[str] = VENDORED_PACKAGES
) -> str | None:
    """None when `template/src` matches `src`; otherwise a message naming the fix."""
    source_root = framework_root / "src"
    target_root = framework_root / "template" / "src"
    if not target_root.is_dir():
        return f"template/src is missing; run `{SYNC_COMMAND}`"
    expected = tree_hash(source_root, packages=packages)
    actual = tree_hash(target_root, packages=packages)
    if expected == actual:
        return None
    return (
        "template/src has drifted from src/ "
        f"(src={expected[:19]}…, template={actual[:19]}…); run `{SYNC_COMMAND}`"
    )


def convention_paths(template_root: Path) -> list[str]:
    """The framework-owned convention files the template carries, as relative paths."""
    paths = [name for name in CONVENTION_FILES if (template_root / name).is_file()]
    for tree in CONVENTION_TREES:
        root = template_root / tree
        if root.is_dir():
            paths.extend(
                path.relative_to(template_root).as_posix()
                for path in sorted(root.rglob("*"))
                if path.is_file() and "__pycache__" not in path.parts and path.name != ".DS_Store"
            )
    return paths


def seeded_paths(template_root: Path) -> list[str]:
    paths = [name for name in SEEDED_FILES if (template_root / name).is_file()]
    paths.extend(
        path.relative_to(template_root).as_posix()
        for path in sorted(template_root.rglob(".gitkeep"))
        if "src" not in path.relative_to(template_root).parts[:1]
    )
    return paths


def file_hash(path: Path) -> str:
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"


def write_stamp(
    workspace: Path,
    *,
    framework_root: Path,
    packages: Sequence[str] = VENDORED_PACKAGES,
    now: datetime | None = None,
    recorded: Mapping[str, str] | None = None,
) -> Path:
    """Record what this workspace carries, so skew and local edits are detectable.

    Each convention file is hashed as it stands, which is as the framework wrote it:
    a later difference from that hash is the operator's edit, not the framework's move.
    With `recorded`, nothing wrote those files since the last stamp: only a file that equals
    the template is hashed anew, and any other keeps its hash from then.
    """
    clock = now or datetime.now().astimezone()
    destination = workspace / "src" / STAMP_NAME
    payload = {
        "memflayer_version": framework_version(framework_root),
        "vendored_at": clock.isoformat(),
        "source": str(framework_root.resolve()),
        "packages": list(packages),
        "tree_hash": tree_hash(workspace / "src", packages=packages),
        "conventions": _convention_hashes(workspace, framework_root / "template", recorded),
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return destination


def _convention_hashes(
    workspace: Path, template: Path, recorded: Mapping[str, str] | None
) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for name in convention_paths(template):
        target = workspace / name
        if not target.is_file():
            continue
        if recorded is None or target.read_bytes() == (template / name).read_bytes():
            hashes[name] = file_hash(target)
        elif name in recorded:
            hashes[name] = recorded[name]
    return hashes


def read_stamp(workspace: Path) -> dict[str, object] | None:
    """Parse `src/VERSION.yaml`; None when a workspace carries no stamp."""
    path = workspace / "src" / STAMP_NAME
    if not path.is_file():
        return None
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        return None
    # Stamped before the rename to memflayer, the version was under this key.
    if "memflayer_version" not in loaded and "agentzero_version" in loaded:
        loaded["memflayer_version"] = loaded["agentzero_version"]
    return loaded


@dataclass(frozen=True)
class UpgradeDecision:
    """What `materialize` should do about the workspace's vendored runtime."""

    action: str  # install | current | upgrade | refuse
    detail: str
    changed_files: tuple[str, ...] = ()

    @property
    def blocks(self) -> bool:
        return self.action == "refuse"


def _changed_against_framework(
    workspace: Path, framework_root: Path, *, packages: Sequence[str]
) -> tuple[str, ...]:
    """Relative paths whose bytes differ from the framework's own `src/`."""
    source_root = framework_root / "src"
    target_root = workspace / "src"
    changed: list[str] = []
    for name in packages:
        source = source_root / name
        if not source.is_dir():
            continue
        for path in sorted(source.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            relative = path.relative_to(source_root)
            mirror = target_root / relative
            if not mirror.is_file() or mirror.read_bytes() != path.read_bytes():
                changed.append(relative.as_posix())
    for launcher in LAUNCHERS:
        source, mirror = framework_root / "template" / launcher, workspace / launcher
        if not source.is_file():
            continue
        if not mirror.is_file() or mirror.read_bytes() != source.read_bytes():
            changed.append(launcher)
    return tuple(changed)


def runtime_conflicts(
    workspace: Path, packages: Sequence[str] = VENDORED_PACKAGES
) -> list[str]:
    """An old stamp authorizes only its listed Python packages, never new project paths."""
    stamp = read_stamp(workspace) or {}
    owned = stamp.get("packages")
    problems = []
    for name in packages:
        folder = workspace / "src" / name
        if not os.path.lexists(folder):
            continue
        if (folder.is_symlink() or not folder.is_dir()
                or not isinstance(owned, list) or name not in owned):
            problems.append(f"src/{name}: not an installed package in the previous stamp")
            continue
        # The stamp covers Python sources only. Never delete a project asset during refresh.
        for path in folder.rglob("*"):
            if path.is_symlink() or (
                not path.is_dir() and path.suffix not in {".py", ".pyc"}
                and path.name != ".DS_Store"
            ):
                problems.append(f"{path.relative_to(workspace)}: outside the runtime manifest")
    for name in LAUNCHERS:
        launcher = workspace / name
        if launcher.is_symlink() or (
            launcher.is_file() and b"Generated by the framework" not in launcher.read_bytes()
        ):
            problems.append(f"{name}: not a generated launcher")
    return problems


def plan_upgrade(
    workspace: Path,
    *,
    framework_root: Path,
    packages: Sequence[str] = VENDORED_PACKAGES,
) -> UpgradeDecision:
    """Decide between installing, upgrading, leaving alone, and refusing."""
    workspace_src = workspace / "src"
    if not workspace_src.is_dir() or not any(
        (workspace_src / name).is_dir() for name in packages
    ):
        return UpgradeDecision("install", "workspace carries no vendored runtime")

    if conflicts := runtime_conflicts(workspace, packages):
        return UpgradeDecision("refuse", "; ".join(conflicts))
    stamp = read_stamp(workspace)
    changed = _changed_against_framework(workspace, framework_root, packages=packages)
    if stamp is None:
        return UpgradeDecision(
            "refuse",
            "src/ is present but unstamped, so its origin is unknown",
            changed,
        )

    actual = tree_hash(workspace_src, packages=packages)
    if actual != stamp.get("tree_hash"):
        return UpgradeDecision(
            "refuse",
            "the vendored runtime was edited in place since it was stamped",
            changed,
        )
    stamped = str(stamp.get("memflayer_version"))
    current = framework_version(framework_root)
    if not changed:
        if stamped != current:
            # Same bytes, newer release. Without a restamp, materialize would call
            # this current while preflight reported it stale — forever, since
            # nothing would ever change the stamp.
            return UpgradeDecision("upgrade", f"restamp {stamped} → {current}; runtime unchanged")
        return UpgradeDecision("current", f"already at {current}")
    if stamped == current:
        # The version was not bumped, so it cannot be what changed; say what did.
        noun = "file" if len(changed) == 1 else "files"
        detail = f"{len(changed)} {noun} changed within {current} (version not bumped)"
    else:
        detail = f"{stamped} → {current}, {len(changed)} files changed"
    return UpgradeDecision("upgrade", detail, changed)


def apply_upgrade(
    workspace: Path,
    *,
    framework_root: Path,
    packages: Sequence[str] = VENDORED_PACKAGES,
) -> list[str]:
    """Copy the framework's packages into the workspace and restamp it."""
    source_root = framework_root / "src"
    if conflicts := runtime_conflicts(workspace, packages):
        raise RefusedError(conflicts)
    target_root = workspace / "src"
    target_root.mkdir(parents=True, exist_ok=True)
    previous = (read_stamp(workspace) or {}).get("conventions")
    recorded = previous if isinstance(previous, dict) else {}
    written: list[str] = []
    for name in packages:
        source = source_root / name
        if not source.is_dir():
            raise FileNotFoundError(f"framework package not found: {source}")
        target = target_root / name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(source, target, ignore=_IGNORE)
        written.append(name)
    # The launcher belongs to the runtime it launches: a workspace upgraded from before
    # `./mem` existed would otherwise print hints naming a command it does not have.
    for launcher in LAUNCHERS:
        source = framework_root / "template" / launcher
        if source.is_file():
            shutil.copy2(source, workspace / launcher)
            written.append(launcher)
    written.extend(_forward_former_launchers(workspace))
    mark_launchers_executable(workspace)
    # Hashed as they stood, an edited System.md became the framework's own here, and the
    # convention step then replaced it as merely stale.
    write_stamp(workspace, framework_root=framework_root, packages=packages, recorded=recorded)
    return written


FORMER_LAUNCHERS: dict[str, str] = {
    "a0": (
        "#!/bin/sh\n"
        "# This workspace moved to memflayer, whose launcher is ./mem. This one passes on to it,\n"
        "# so a session started before the move still runs; delete it when none is left.\n"
        'echo "note: ./a0 is now ./mem" >&2\n'
        'exec "$(dirname -- "$0")/mem" "$@"\n'
    ),
    "a0.cmd": (
        "@echo off\r\n"
        "rem This workspace moved to memflayer, whose launcher is mem.cmd. This one passes on.\r\n"
        "echo note: a0.cmd is now mem.cmd 1>&2\r\n"
        '"%~dp0mem.cmd" %*\r\n'
    ),
}
"""The launchers before the rename, as they are left in a workspace that had them."""


# Exact generated AgentZero launchers, normalized for checkout line endings.
_FORMER_DIGESTS = {
    "a0": {
        "a21a1506373e01374f3ce37f8fd0092afa954d63654dd027a03c1bf265bbee40",  # 9e73a3d
        "74109c953d5ca9c836de5371cf3be98a546001041187552a529bae8fd9aa5b50",  # 17d98cf
        "8c1895ad6a2a332206ff840a5af23b9c21b09d630a40887101017fb4b26a22b5",  # 15b145a
        "35f34200e917afca8926cf76939f4baeacf705a376fd745c3eaa9ff71f2c4cfe",  # d4e173e
    },
    "a0.cmd": {
        "7ffb948db9463ad4fe28ccfdf5ad524d0c108095bb9aa9ca4dc232071d8cdfa7",  # 9e73a3d
        "d8c30937475966e1c53f2a670ae753c491444fcdf4d0835364ab78a0cffcbb03",  # 17d98cf
        "7978b3f81f0814b253331f7501deddb7d48de93f4649be492f2ee1e6598d1337",  # 15b145a
        "1440ff473ef78b1eef35d016294b695b28f4c4f0c193a9547e54549c2c3dccb4",  # d4e173e
    },
}


def _forward_former_launchers(workspace: Path) -> list[str]:
    written: list[str] = []
    for name, text in FORMER_LAUNCHERS.items():
        path = workspace / name
        if path.is_symlink() or not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if digest in _FORMER_DIGESTS[name]:
            path.write_bytes(text.encode("utf-8"))
            written.append(name)
    return written


def mark_launchers_executable(workspace: Path) -> None:
    """`./mem` keeps its mode through a git checkout, not through a wheel.

    An installed package may unpack it without the executable bit, and a copy carries
    that over; preflight then fails the launcher on every POSIX host.
    """
    for name in ("mem", "a0"):
        launcher = workspace / name
        if name == "a0" and (
            launcher.is_symlink() or not launcher.is_file()
            or launcher.read_bytes() != FORMER_LAUNCHERS[name].encode()
        ):
            continue
        if os.name != "nt" and launcher.is_file():
            launcher.chmod(launcher.stat().st_mode | 0o111)


@dataclass(frozen=True)
class ConventionPlan:
    """What bringing a workspace's convention files forward would write."""

    stale: tuple[str, ...] = ()
    """As the framework last wrote them, and the framework has moved: replaced."""
    missing: tuple[str, ...] = ()
    """Framework-owned or seeded, and absent: created."""
    edited: tuple[str, ...] = ()
    """Differ from both the framework and what was stamped: the operator's, refused."""

    @property
    def writes(self) -> tuple[str, ...]:
        return self.stale + self.missing


def plan_conventions(workspace: Path, *, framework_root: Path) -> ConventionPlan:
    """Sort each framework-owned file into current, stale, missing or edited.

    A file with no stamped hash (a workspace stamped before hashes were recorded)
    cannot be told apart from an edit, so it is treated as one.
    """
    template = framework_root / "template"
    stamp = read_stamp(workspace) or {}
    recorded = stamp.get("conventions")
    hashes = recorded if isinstance(recorded, dict) else {}
    stale: list[str] = []
    missing: list[str] = []
    edited: list[str] = []
    for name in convention_paths(template):
        target = workspace / name
        if not target.is_file():
            missing.append(name)
        elif name == ".gitignore":
            if lacks_lines(target, template / name):
                stale.append(name)
        elif target.read_bytes() != (template / name).read_bytes():
            (stale if hashes.get(name) == file_hash(target) else edited).append(name)
    missing.extend(name for name in seeded_paths(template) if not (workspace / name).exists())
    return ConventionPlan(tuple(stale), tuple(missing), tuple(edited))


def apply_conventions(
    workspace: Path, *, framework_root: Path, plan: ConventionPlan, force: bool = False
) -> list[str]:
    """Write the framework's copy of each file the plan names; edited ones only with force.

    Restamps whenever it wrote something or the stamp lacks a file's hash, so the next
    upgrade can tell the framework's moves from the operator's edits.
    """
    template = framework_root / "template"
    names = [*plan.writes, *(plan.edited if force else ())]
    for name in names:
        target = workspace / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name == ".gitignore" and target.is_file():
            merge_gitignore(target, template / name)
        else:
            shutil.copy2(template / name, target)
    stamp = read_stamp(workspace) or {}
    recorded = stamp.get("conventions")
    hashes = recorded if isinstance(recorded, dict) else {}
    unrecorded = any(
        name not in hashes for name in convention_paths(template) if (workspace / name).is_file()
    )
    if names or unrecorded:
        write_stamp(workspace, framework_root=framework_root)
    return names
