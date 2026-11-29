"""Thin wrapper around the git CLI."""

import subprocess
from pathlib import Path

from bare_web_py.errors import ToolError

# Identity for commits in fixtures and development utilities.
AUTHOR = ["-c", "user.name=bare-web-py", "-c", "user.email=bare-web-py@localhost"]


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

    def commit_all(self, message: str) -> str:
        """Commits every change of the working tree; returns HEAD (unchanged if nothing to commit)."""
        self.run("add", "-A")
        if self.ok("diff", "--cached", "--quiet"):
            return self.head()
        self.run(*AUTHOR, "commit", "-q", "-m", message)
        return self.head()
