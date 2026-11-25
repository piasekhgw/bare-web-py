"""Isolated workspaces of `bare implement`: one git worktree and branch per
task, the diff checked against the task's write scope, central merging."""

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path

from bare.git import Git
from bare.project import Project

# The longest PostgreSQL identifier; tests append suffixes such as "_empty".
MAX_DATABASE_NAME = 63 - len("_empty")


def slug(module_id: str) -> str:
    return module_id.replace("/", "-")


def write_scope(role: str, module_id: str) -> tuple[str, ...]:
    """The path prefixes a task may change: testers its tests, coders its code, auditors nothing."""
    if role == "tester":
        return (f"tests/{module_id}/",)
    if role == "coder":
        return (f"app/{module_id}/",)
    return ()


def outside_scope(paths: list[str], scope: tuple[str, ...]) -> list[str]:
    return sorted(path for path in set(paths) if not path.startswith(scope) or ".." in Path(path).parts)


def task_database_url(base_url: str, name: str) -> str:
    """base_url with the database name suffixed, e.g. .../app_test -> .../app_test_features_notes."""
    url, separator, query = base_url.partition("?")
    prefix, _, database = url.rpartition("/")
    suffix = name.replace("-", "_").replace("/", "_")
    database = f"{database}_{suffix}"
    if len(database) > MAX_DATABASE_NAME:
        database = database[: MAX_DATABASE_NAME - 9] + "_" + hashlib.sha256(database.encode()).hexdigest()[:8]
    return f"{prefix}/{database}{separator}{query}"


@dataclass
class Workspace:
    """The worktree of one module (or of the finalization) of a change."""

    project: Project
    change_id: str
    name: str

    @property
    def path(self) -> Path:
        return self.project.state_dir / "worktrees" / self.change_id / slug(self.name)

    @property
    def branch(self) -> str:
        return f"bare/{self.change_id}/{slug(self.name)}"

    @property
    def git(self) -> Git:
        return Git(self.path)

    def create(self, base: str) -> Path:
        main = Git(self.project.root)
        main.worktree_remove(self.path, self.branch)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        main.worktree_add(self.path, self.branch, base)
        return self.path

    def changes_since(self, commit: str) -> list[str]:
        """Paths changed since `commit`: uncommitted ones and those of commits an agent made itself."""
        return sorted({*self.git.changed_paths(commit), *self.git.status()})

    def commit(self, message: str) -> str:
        return self.git.commit_all(message)

    def reset(self, commit: str) -> None:
        """Discards everything since `commit` in this (bare-owned) worktree."""
        self.git.run("reset", "-q", "--hard", commit)
        self.git.run("clean", "-q", "-fd")

    def remove(self) -> None:
        Git(self.project.root).worktree_remove(self.path, self.branch)
        if self.path.exists():
            shutil.rmtree(self.path)
