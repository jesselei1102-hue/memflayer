"""The git calls brain mode makes. None of them pushes or switches a main checkout's branch."""

from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(Exception):
    """A git command failed; the message carries git's own words."""


def run_git(repo: Path, *args: str, check: bool = True) -> str:
    """Run `git -C repo args…` and preserve the exact fields of NUL-delimited output."""
    done = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    if check and done.returncode != 0:
        detail = (done.stderr or done.stdout).strip()
        raise GitError(f"git {' '.join(args)}: {detail}")
    # Porcelain -z starts with a significant space for an unstaged tracked edit.
    return done.stdout if "-z" in args else done.stdout.strip()


def is_repo(path: Path) -> bool:
    """True when `path` is the top of a git working tree."""
    if not path.is_dir():
        return False
    done = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, check=False,
    )
    return done.returncode == 0 and Path(done.stdout.strip()).resolve() == path.resolve()


def branch_exists(repo: Path, name: str) -> bool:
    done = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"],
        capture_output=True, text=True, check=False,
    )
    return done.returncode == 0


def ensure_branch(repo: Path, name: str, start: str) -> None:
    """Create branch `name` at `start` unless it exists. Never checks it out."""
    if not branch_exists(repo, name):
        run_git(repo, "branch", name, start)


def current_branch(folder: Path) -> str:
    return run_git(folder, "branch", "--show-current")


def add_detached_worktree(repo: Path, path: Path, start: str) -> None:
    """Make `path` a worktree of `repo` at `start`, on no branch, once.

    A branch can be checked out in one worktree only; the sprint worktree holds the sprint
    branch, so a worker folder starts detached and then switches to its own task branch.
    """
    if path.exists():
        if not belongs_to(repo, path):
            raise GitError(f"{path} is not a worktree of {repo}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    run_git(repo, "worktree", "add", "--quiet", "--detach", str(path), start)


def ensure_worktree(repo: Path, path: Path, branch: str) -> None:
    """Make `path` a worktree of `repo` on `branch`, once.

    An existing worktree on another branch is refused, not switched: it may hold work.
    """
    if path.exists():
        if not belongs_to(repo, path):
            raise GitError(f"{path} is not a worktree of {repo}")
        on = current_branch(path)
        if on != branch:
            raise GitError(f"{path} is on {on or 'a detached HEAD'}, not {branch}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if branch_exists(repo, branch):
        run_git(repo, "worktree", "add", "--quiet", str(path), branch)
    else:
        run_git(repo, "worktree", "add", "--quiet", "-b", branch, str(path), "HEAD")


def belongs_to(repo: Path, folder: Path) -> bool:
    """A reused directory must be a linked worktree of this target."""
    def common(path: Path) -> Path:
        return Path(run_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir"))

    return is_repo(folder) and common(repo).resolve() == common(folder).resolve()
