"""Paths of a bare-web-py application and its OpenSpec changes."""

import re
from dataclasses import dataclass
from pathlib import Path

from bare_web_py.errors import UsageError

# OpenSpec change IDs are kebab-case.
CHANGE_ID = re.compile(r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")
GRAPH_PATH = Path("app/dependencies.json")
DRAFT_GRAPH_PATH = Path("app/dependencies.draft.json")


def validate_change_id(change_id: str) -> None:
    if not CHANGE_ID.fullmatch(change_id):
        raise UsageError(f"invalid change id {change_id!r}: use kebab-case, e.g. add-notes")


@dataclass(frozen=True)
class Project:
    root: Path

    @property
    def openspec_dir(self) -> Path:
        return self.root / "openspec"

    @property
    def graph_path(self) -> Path:
        return self._existing_graph(GRAPH_PATH)

    @property
    def draft_graph_path(self) -> Path:
        return self._existing_graph(DRAFT_GRAPH_PATH)

    def _existing_graph(self, relative: Path) -> Path:
        preferred = self.root / relative
        legacy = self.root / relative.name
        if not (legacy.exists() or legacy.is_symlink()):
            return preferred
        if preferred.exists() or preferred.is_symlink():
            raise UsageError(f"both {relative} and {relative.name} exist; keep only {relative}")
        return legacy

    @property
    def specs_dir(self) -> Path:
        return self.openspec_dir / "specs"

    @property
    def state_dir(self) -> Path:
        """Local, git-ignored run state of `bare-web-py implement`."""
        return self.root / ".bare"

    def change_dir(self, change_id: str) -> Path:
        return self.openspec_dir / "changes" / change_id

    def require_change(self, change_id: str) -> Path:
        validate_change_id(change_id)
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
    """Find the nearest application root containing the implemented graph."""
    for directory in [start, *start.parents]:
        project = Project(directory)
        if (directory / "app" / "main.py").is_file() and project.graph_path.is_file():
            return project
    raise UsageError(f"{start} is not inside a bare-web-py application (requires {GRAPH_PATH} and app/main.py)")
