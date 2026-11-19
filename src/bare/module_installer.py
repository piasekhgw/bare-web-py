"""Copies an isolated module template (`bare add`) into a project.

templates/modules/<name>/ is installed by `bare add <name>`. In a template,
project/ mirrors the project tree (project/alembic/versions/ and project/tests/
land in alembic/versions/ and tests/); every other file is the module's code
and lands in app/<name>/.

Migrations get a UTC timestamp: it prefixes the file name and becomes the
Alembic revision, and the migration is chained after the project's latest one
(REVISION_PLACEHOLDER and DOWN_REVISION_PLACEHOLDER). OWNER_PLACEHOLDER is
replaced by the owner table (`bare add <module> --owner <table>`). Never
overwrites anything: on any conflict nothing is written.
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bare.project_generator import template_files

TEMPLATES_DIR = Path(__file__).parent / "templates" / "modules"
MIGRATIONS_DIR = "alembic/versions"
PACKAGE_DIR = "app"
PROJECT_DIR = "project"
OWNER_PLACEHOLDER = "owner_table_placeholder"
OWNER_FORMAT = re.compile(r"\A[a-z][a-z0-9_]*\Z")
REVISION_PLACEHOLDER = 'revision = "revision_placeholder"'
DOWN_REVISION_PLACEHOLDER = 'down_revision = "down_revision_placeholder"'
REVISION_LINE = re.compile(r"^revision\s*(?::[^=]*)?=\s*['\"]([^'\"]+)['\"]", re.MULTILINE)
DOWN_REVISION_LINE = re.compile(r"^down_revision\s*(?::[^=]*)?=(.*)$", re.MULTILINE)
QUOTED = re.compile(r"['\"]([^'\"]+)['\"]")
STAMP_FORMAT = "%Y%m%d%H%M%S"
STAMPED_FILE = re.compile(r"\A(\d{14})_")


class Error(Exception):
    pass


def available(templates_dir: Path = TEMPLATES_DIR) -> list[str]:
    return _subdirectories(templates_dir)


def _subdirectories(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(path.name for path in directory.iterdir() if path.is_dir() and path.name != "__pycache__")


class ModuleInstaller:
    """owner: table that replaces OWNER_PLACEHOLDER; required exactly when the template has it."""

    def __init__(
        self,
        *,
        name: str,
        project_root: Path,
        owner: str | None = None,
        time: datetime | None = None,
        templates_dir: Path = TEMPLATES_DIR,
    ):
        self.name = name
        self.owner = owner
        self.project_root = Path(project_root)
        self.time = (time or datetime.now(UTC)).astimezone(UTC)
        self.templates_dir = Path(templates_dir)

    def installed(self) -> bool:
        return bool(self._conflicts(self._plan()))

    def install(self) -> list[str]:
        self._validate()
        plan = self._plan()
        contents = {source: source.read_text() for source, _ in plan}
        self._validate_owner(contents.values())

        conflicts = self._conflicts(plan)
        if conflicts:
            raise Error(f"Cannot install {self.name}; these already exist:\n  " + "\n  ".join(conflicts))

        revisions = self._revisions(plan)
        for source, target in plan:
            content = contents[source]
            if self.owner:
                content = content.replace(OWNER_PLACEHOLDER, self.owner)
            if target in revisions:
                content = _chain(source, content, *revisions[target])
            contents[source] = content

        for _, target in plan:
            path = self.project_root / target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(contents[next(source for source, candidate in plan if candidate == target)])
        return [target for _, target in plan]

    def _validate(self) -> None:
        names = available(self.templates_dir)
        if self.name not in names:
            raise Error(f"Unknown module {self.name!r} (available: {_list(names)})")
        if not ((self.project_root / PACKAGE_DIR / "main.py").is_file() and (self.project_root / MIGRATIONS_DIR).is_dir()):
            raise Error(
                f"{self.project_root} is not a bare-py project (no {PACKAGE_DIR}/main.py or {MIGRATIONS_DIR}/); "
                "run this inside your project"
            )

    def _validate_owner(self, contents) -> None:
        owned = any(OWNER_PLACEHOLDER in content for content in contents)
        if owned and self.owner is None:
            raise Error(
                f"{self.name} belongs to an owner: pass the table its rows belong to, "
                f"e.g. `bare add {self.name} --owner accounts`"
            )
        if not owned and self.owner is not None:
            raise Error(f"{self.name} has no owner table; drop --owner")
        if self.owner is not None and not OWNER_FORMAT.match(self.owner):
            raise Error(
                f"Invalid owner table {self.owner!r}: use lowercase letters, digits or '_', starting with a letter"
            )

    def _plan(self) -> list[tuple[Path, str]]:
        source_dir = self.templates_dir / self.name
        files = template_files(source_dir)
        host_files = [f for f in files if f.startswith(f"{PROJECT_DIR}/")]
        code_files = [f for f in files if not f.startswith(f"{PROJECT_DIR}/")]
        migrations = [f for f in host_files if str(Path(f).parent) == f"{PROJECT_DIR}/{MIGRATIONS_DIR}"]
        others = [f for f in host_files if f not in migrations]

        plan = [(source_dir / f, f"{PACKAGE_DIR}/{self.name}/{f}") for f in code_files]
        plan += [(source_dir / f, f.removeprefix(f"{PROJECT_DIR}/")) for f in others]
        start = self._start_time()
        for index, relative in enumerate(migrations):
            stamp = (start + timedelta(seconds=index)).strftime(STAMP_FORMAT)
            plan.append((source_dir / relative, f"{MIGRATIONS_DIR}/{stamp}_{Path(relative).name}"))
        return plan

    def _start_time(self) -> datetime:
        stamps = [
            match.group(1)
            for path in (self.project_root / MIGRATIONS_DIR).glob("*.py")
            if (match := STAMPED_FILE.match(path.name))
        ]
        if not stamps:
            return self.time
        latest = datetime.strptime(max(stamps), STAMP_FORMAT).replace(tzinfo=UTC)
        return max(self.time, latest + timedelta(seconds=1))

    def _conflicts(self, plan: list[tuple[Path, str]]) -> list[str]:
        targets = [target for _, target in plan]
        found = {target for target in targets if (self.project_root / target).exists()}
        module_dir = f"{PACKAGE_DIR}/{self.name}"
        if (self.project_root / module_dir).is_dir():
            found.add(f"{module_dir}/")

        for target in targets:
            if target.startswith(f"{MIGRATIONS_DIR}/"):
                description = re.sub(r"\A\d+_", "", Path(target).name)
                found.update(
                    path.relative_to(self.project_root).as_posix()
                    for path in (self.project_root / MIGRATIONS_DIR).glob(f"*_{description}")
                )
        return sorted(found)

    def _revisions(self, plan: list[tuple[Path, str]]) -> dict[str, tuple[str, str | None]]:
        down_revision = self._head()
        revisions = {}
        for _, target in plan:
            if target.startswith(f"{MIGRATIONS_DIR}/"):
                revision = Path(target).name.split("_", 1)[0]
                revisions[target] = (revision, down_revision)
                down_revision = revision
        return revisions

    def _head(self) -> str | None:
        revisions, followed = set(), set()
        for path in (self.project_root / MIGRATIONS_DIR).glob("*.py"):
            content = path.read_text()
            if match := REVISION_LINE.search(content):
                revisions.add(match.group(1))
            if match := DOWN_REVISION_LINE.search(content):
                followed.update(QUOTED.findall(match.group(1)))
        heads = sorted(revisions - followed)
        if len(heads) > 1:
            raise Error(
                f"{MIGRATIONS_DIR}/ has several heads ({', '.join(heads)}); "
                "merge them first: uv run alembic merge heads -m merge_heads"
            )
        return heads[0] if heads else None


def _chain(source: Path, content: str, revision: str, down_revision: str | None) -> str:
    for placeholder in (REVISION_PLACEHOLDER, DOWN_REVISION_PLACEHOLDER):
        if content.count(placeholder) != 1:
            raise Error(f"Template {source} must contain the line `{placeholder}` exactly once")
    content = content.replace(REVISION_PLACEHOLDER, f'revision = "{revision}"')
    return content.replace(
        DOWN_REVISION_PLACEHOLDER,
        f'down_revision = "{down_revision}"' if down_revision else "down_revision = None",
    )


def _list(names: list[str]) -> str:
    return ", ".join(names) if names else "none yet"
