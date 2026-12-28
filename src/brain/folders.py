"""Worker folders: one fixed git worktree per harness and role, beside the target repo.

`<target>.brain/<harness>-coder` is made once, detached at the sprint branch, and wired for
its harness (hook config and scripts, AGENTS.md or CLAUDE.md, the `mem` launcher), copied from
the main workspace. Its pointer file sends every hook and `./mem` call to the main workspace.
The wiring files are hidden from git, so a coder's `git add -A` cannot commit them: untracked
ones through `info/exclude` (shared by every worktree of the repo, so they are hidden in the
target's own checkout too), tracked ones that the wiring changed through `--skip-worktree`.
"""

from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

from brain import POINTER, git
from brain.roster import wired
from brain.sprint import Sprint, read_json, write_json

_EXCLUDE_HEAD = "# memflayer brain mode: worker-folder wiring (safe to remove after a sprint)"
_CURSOR_CLI = {"permissions": {"deny": ["Shell(git push)"]}}


class FolderBusyError(Exception):
    """The folder holds uncommitted work; it cannot switch tasks."""


class NotWiredError(Exception):
    """The main workspace is not wired for the harness, so there is nothing to copy."""


_WIRING = {
    "claude": (".claude", "settings.json", ("AGENTS.md", "CLAUDE.md")),
    "codex": (".codex", "hooks.json", ("AGENTS.md",)),
    "cursor": (".cursor", "hooks.json", ("AGENTS.md",)),
    "antigravity": (".agents", "hooks.json", ("AGENTS.md",)),
}


def _copy_wiring(main: Path, folder: Path, harness: str) -> None:
    """Copy the main workspace's wiring for `harness`: its hook config, hook scripts, rules.

    A workspace carries no adapter, so the folder is wired by copy. The hook commands are
    relative (the folder, its git top, or `$CLAUDE_PROJECT_DIR`), so a copy runs the copied
    script, which follows the pointer to the main workspace.
    """
    home, config, rules = _WIRING[harness]
    if not wired(main, harness):
        raise NotWiredError(f"the workspace is not wired for {harness}: run memflayer setup for it")
    (folder / home).mkdir(parents=True, exist_ok=True)
    shutil.copy2(main / home / config, folder / home / config)
    if (main / home / "hooks").is_dir():
        shutil.copytree(main / home / "hooks", folder / home / "hooks", dirs_exist_ok=True)
    for name in rules:  # a rule file the target repo has is its own: keep it
        if (main / name).is_file() and not (folder / name).exists():
            shutil.copy2(main / name, folder / name)


def _exclude(folder: Path, paths: list[str]) -> None:
    """Add `paths` (relative to the repo top) to the repo's shared info/exclude."""
    exclude = Path(git.run_git(folder, "rev-parse", "--path-format=absolute",
                               "--git-path", "info/exclude"))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    lines = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    new = [f"/{path}" for path in paths if f"/{path}" not in lines]
    if new:
        if _EXCLUDE_HEAD not in lines:
            new.insert(0, _EXCLUDE_HEAD)
        exclude.write_text("\n".join([*lines, *new]) + "\n", encoding="utf-8")


def _place_codex_hooks(sprint: Sprint, folder: Path) -> None:
    """Codex loads a worktree's project hooks from the repo it belongs to, not the worktree.

    So the target repo gets the hook config too, once, and the operator approves it once
    per target repo. Its command looks for the hook script from where Codex runs, so in a
    worker folder it runs that folder's script; in the target itself it finds none and
    returns `{}`. A config the target already has is kept.
    """
    placed = sprint.target / ".codex" / "hooks.json"
    if placed.exists():
        return
    placed.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(folder / ".codex" / "hooks.json", placed)
    _exclude(sprint.target, [".codex/hooks.json"])


def _refresh_claude_children(main: Path, folder: Path) -> None:
    """Add only missing child events for the worker's existing memflayer hook."""
    name = ".claude/settings.json"
    script = ".claude/hooks/write-trace.py"
    source, target = main / name, folder / name
    for path in (source, target, folder / script):
        if not path.is_file() or path.resolve() != path:
            return
    old, new = read_json(target), read_json(source)
    if not isinstance(old, dict) or not isinstance(new, dict):
        return
    local, updated = old.get("hooks"), new.get("hooks")
    if not isinstance(local, dict) or not isinstance(updated, dict):
        return
    if not all(isinstance(groups, list) for hooks in (local, updated) for groups in hooks.values()):
        return

    # Never introduce a new command or copy unrelated settings from the main workspace.
    for stop in local.get("Stop", []):
        if not isinstance(stop, dict) or stop not in updated.get("Stop", []):
            continue
        entries = stop.get("hooks")
        if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
            continue
        command = entries[0].get("command")
        if isinstance(command, str) and script in command and entries[0].get("type") == "command":
            break
    else:
        return

    changed = False
    for event in ("SubagentStart", "SubagentStop", "PostToolUse"):
        group: dict[str, object] = {"hooks": entries}
        if event == "PostToolUse":
            group["matcher"] = "^(Agent|Task)$"
        if group not in updated.get(event, []):
            continue
        # A locally adjusted timeout still runs the same command.
        registered = any(
            isinstance(g, dict) and g.get("matcher") == group.get("matcher")
            and isinstance(g.get("hooks"), list)
            and any(isinstance(h, dict) and h.get("command") == command for h in g["hooks"])
            for g in local.get(event, [])
        )
        if not registered:
            local.setdefault(event, []).append(group)
            changed = True
    if not changed or git.run_git(folder, "status", "--porcelain", "--", name):
        return  # Keep a worker's visible edits, including untracked settings.
    if git.run_git(folder, "ls-files", "--", name):
        git.run_git(folder, "update-index", "--skip-worktree", "--", name)
    write_json(target, old)


def _hide_wiring(folder: Path) -> None:
    """Hide every change the wiring made, so the folder's status is clean."""
    status = git.run_git(folder, "status", "--porcelain", "--untracked-files=all", "-z")
    untracked: list[str] = []
    changed: list[str] = []
    for entry in filter(None, status.split("\0")):
        code, path = entry[:2], entry[3:]
        (untracked if code == "??" else changed).append(path)
    if changed:
        git.run_git(folder, "update-index", "--skip-worktree", "--", *changed)
    if untracked:
        _exclude(folder, untracked)


def prepare_folder(sprint: Sprint, harness: str, role: str = "coder") -> Path:
    """The worker folder for `harness` in `role`, made and wired once.

    Reusing it refreshes the pointer and picks up new Claude child hooks.
    """
    folder = sprint.brain_root / f"{harness}-{role}"
    pointer = folder / POINTER
    if folder.exists():
        if harness == "claude":
            if folder.is_symlink() or pointer.is_symlink():
                raise FolderBusyError(f"cannot refresh linked Claude worker at {folder}")
            if pointer.is_file():
                _refresh_claude_children(sprint.workspace, folder)
        pointer.write_text(f"{sprint.workspace}\n", encoding="utf-8")
        if harness == "codex":
            _place_codex_hooks(sprint, folder)
        return folder
    if not wired(sprint.workspace, harness):
        raise NotWiredError(f"the workspace is not wired for {harness}: run memflayer setup for it")
    git.add_detached_worktree(sprint.target, folder, sprint.branch)
    pointer.write_text(f"{sprint.workspace}\n", encoding="utf-8")
    for name in ("System.md", "mem"):
        source = sprint.workspace / name
        if source.is_file() and not (folder / name).exists():
            shutil.copy2(source, folder / name)
    _copy_wiring(sprint.workspace, folder, harness)
    if harness == "cursor":
        cli = folder / ".cursor" / "cli.json"
        data = json.loads(cli.read_text(encoding="utf-8")) if cli.exists() else {}
        deny = data.setdefault("permissions", {}).setdefault("deny", [])
        deny.extend(rule for rule in _CURSOR_CLI["permissions"]["deny"] if rule not in deny)
        cli.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    _hide_wiring(folder)
    if harness == "codex":
        _place_codex_hooks(sprint, folder)
    return folder


def is_clean(folder: Path) -> bool:
    return git.run_git(folder, "status", "--porcelain") == ""


def switch_task(folder: Path, branch: str, start: str) -> None:
    """Put the folder on the task branch, made from `start` if missing. Never drops work."""
    if not is_clean(folder):
        raise FolderBusyError(f"{folder} has uncommitted changes; commit or hand them over first")
    git.ensure_branch(folder, branch, start)
    if git.current_branch(folder) != branch:
        git.run_git(folder, "switch", "--quiet", branch)


def commit_partial(folder: Path, task_id: str) -> str | None:
    """Commit whatever a stopped worker left, so another can continue. None when clean."""
    if is_clean(folder):
        return None
    git.run_git(folder, "add", "-A")
    git.run_git(folder, "commit", "--quiet", "--no-verify", "-m", f"wip({task_id}): handover")
    return git.run_git(folder, "rev-parse", "HEAD")


def codex_needs(brain_root: Path, *, config: Path | None = None) -> dict[Path, list[str]]:
    """What Codex still needs per Codex worker folder: "trust", "hooks", or both.

    Codex trusts a worktree, and loads its hooks, through the repo it belongs to: trust of
    the target repo counts, and the approval is for `<target>/.codex/hooks.json`. The
    operator runs `codex` once in any worker folder of that target, trusts it, and approves
    the hooks with `/hooks`. Without both, `codex exec` there records nothing.
    """
    config = config or Path.home() / ".codex" / "config.toml"
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        data = {}
    projects = data.get("projects") or {}
    approved = (data.get("hooks") or {}).get("state") or {}
    target = brain_root.parent / brain_root.name.removesuffix(".brain")
    trusted_roots = {str(p) for p in (target, target.resolve())}
    needs: dict[Path, list[str]] = {}
    for folder in sorted(brain_root.glob("codex-*")):
        if not (folder / ".codex" / "hooks.json").is_file():
            continue
        missing = []
        candidates = trusted_roots | {str(folder), str(folder.resolve())}
        if not any((projects.get(c) or {}).get("trust_level") == "trusted" for c in candidates):
            missing.append("trust")
        prefixes = {f"{root}/.codex/hooks.json:" for root in (target, target.resolve())}
        if not any(key.startswith(tuple(prefixes)) for key in approved):
            missing.append("hooks")
        if missing:
            needs[folder] = missing
    return needs


def unapproved_codex_folders(brain_root: Path, *, config: Path | None = None) -> list[Path]:
    """Codex worker folders that still need trust or hook approval."""
    return list(codex_needs(brain_root, config=config))
