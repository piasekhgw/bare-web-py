"""Thin wrapper around the git CLI."""

import subprocess
from pathlib import Path

from bare.errors import ToolError

# Commits bare makes itself (task results, merges, finalization).
AUTHOR = ["-c", "user.name=bare-py", "-c", "user.email=bare-py@localhost"]


class Git:
    def __init__(self, root: Path):
        self.root = root

    def run(self, *args: str, check: bool = True) -> str:
        try:
            result = subprocess.run(
                ["git", *args], cwd=self.root, capture_output=True, text=True, stdin=subprocess.DEVNULL
            )
        except FileNotFoundError:
            raise ToolError("git is not installed") from None
        if check and result.returncode != 0:
            raise ToolError(f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout

    def ok(self, *args: str) -> bool:
        return (
            subprocess.run(["git", *args], cwd=self.root, capture_output=True, stdin=subprocess.DEVNULL).returncode == 0
        )

    def is_repository(self) -> bool:
        return self.ok("rev-parse", "--git-dir")

    def head(self) -> str:
        return self.run("rev-parse", "HEAD").strip()

    def has_commits(self) -> bool:
        return self.ok("rev-parse", "--verify", "HEAD")

    def status(self) -> list[str]:
        """Changed and untracked paths of the working tree (ignored files excluded)."""
        output = self.run("status", "--porcelain", "-z", "--untracked-files=all")
        entries = output.split("\0")
        paths: list[str] = []
        index = 0
        while index < len(entries):
            entry = entries[index]
            index += 1
            if not entry:
                continue
            paths.append(entry[3:])
            if entry[0] in "RC":
                index += 1  # the original path of a rename or copy
        return paths

    def is_clean(self) -> bool:
        return not self.status()

    def is_ancestor(self, ancestor: str, descendant: str = "HEAD") -> bool:
        return self.ok("merge-base", "--is-ancestor", ancestor, descendant)

    def changed_paths(self, base: str, head: str = "HEAD") -> list[str]:
        return [path for path in self.run("diff", "--name-only", "-z", f"{base}..{head}").split("\0") if path]

    def commit_all(self, message: str) -> str:
        """Commits every change of the working tree; returns HEAD (unchanged if nothing to commit)."""
        self.run("add", "-A")
        if self.ok("diff", "--cached", "--quiet"):
            return self.head()
        self.run(*AUTHOR, "commit", "-q", "-m", message)
        return self.head()

    def merge(self, branch: str, message: str) -> None:
        self.run(*AUTHOR, "merge", "-q", "--no-ff", "--no-edit", "-m", message, branch)

    def take_paths(self, branch: str, paths: list[str], message: str) -> str:
        """Makes `paths` (only) as they are on `branch`, adding, changing and deleting files; commits."""
        known = [
            path
            for path in paths
            if self.run("ls-tree", "-r", "--name-only", branch, "--", path).strip()
            or self.run("ls-files", "--", path).strip()
        ]
        if known:
            self.run("restore", f"--source={branch}", "--staged", "--worktree", "--", *known)
        return self.commit_all(message)

    def worktree_add(self, path: Path, branch: str, base: str) -> None:
        self.run("worktree", "add", "-q", "-B", branch, str(path), base)

    def worktree_remove(self, path: Path, branch: str | None = None) -> None:
        if path.exists():
            self.run("worktree", "remove", "--force", str(path))
        self.run("worktree", "prune")
        if branch:
            self.run("branch", "-q", "-D", branch, check=False)
