"""Paths of a bare-py application and its OpenSpec changes."""

import re
from dataclasses import dataclass
from pathlib import Path

from bare.errors import UsageError

# OpenSpec change IDs are kebab-case.
CHANGE_ID = re.compile(r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")


@dataclass(frozen=True)
class Project:
    root: Path

    @property
    def openspec_dir(self) -> Path:
        return self.root / "openspec"

    @property
    def graph_path(self) -> Path:
        return self.openspec_dir / "architecture.json"

    @property
    def specs_dir(self) -> Path:
        return self.openspec_dir / "specs"

    @property
    def state_dir(self) -> Path:
        """Local, git-ignored run state of `bare implement`."""
        return self.root / ".bare"

    def change_dir(self, change_id: str) -> Path:
        return self.openspec_dir / "changes" / change_id

    def change_graph_path(self, change_id: str) -> Path:
        return self.change_dir(change_id) / "architecture.json"

    def require(self) -> "Project":
        if not (self.graph_path.is_file() and (self.root / "app" / "main.py").is_file()):
            raise UsageError(f"{self.root} is not a bare-py application (no openspec/architecture.json, app/main.py)")
        return self

    def require_change(self, change_id: str) -> Path:
        if not CHANGE_ID.match(change_id):
            raise UsageError(f"invalid change id {change_id!r}: use kebab-case, e.g. add-notes")
        directory = self.change_dir(change_id)
        if not directory.is_dir():
            raise UsageError(f"no change {change_id!r} (expected {directory.relative_to(self.root)}/)")
        return directory

    def change_ids(self) -> list[str]:
        changes = self.openspec_dir / "changes"
        if not changes.is_dir():
            return []
        return sorted(path.name for path in changes.iterdir() if path.is_dir() and path.name != "archive")


def find_project(start: Path) -> Project:
    """The application containing `start` (the nearest directory with openspec/architecture.json)."""
    for directory in [start, *start.parents]:
        if (directory / "openspec" / "architecture.json").is_file():
            return Project(directory).require()
    raise UsageError(f"{start} is not inside a bare-py application (no openspec/architecture.json)")
