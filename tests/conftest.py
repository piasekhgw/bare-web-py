"""Shared fixtures: a generated application in a git repository, a fake of
the OpenSpec CLI that reads the Markdown itself, and the add-about change."""

import re
import shutil
from datetime import date
from pathlib import Path

import pytest

from bare.approval import Approvals
from bare.git import Git
from bare.openspec import OpenSpec
from bare.project import Project
from bare.project_generator import ProjectGenerator
from bare.specs import Delta, Requirement, Scenario, Spec, apply

FIXTURES_DIR = Path(__file__).parent / "fixtures"
ABOUT = FIXTURES_DIR / "add-about"
RENAME = re.compile(r"^-\s*(FROM|TO):\s*`?###\s*Requirement:\s*(.+?)`?\s*$")


def parse_markdown(text: str) -> tuple[str, dict[str, list[Requirement]], list[tuple[str, str]]]:
    """(purpose, requirements per `## ` section, renames) of an OpenSpec spec or delta spec."""
    purpose: list[str] = []
    sections: dict[str, list[Requirement]] = {}
    renames: list[tuple[str, str]] = []
    section = ""
    requirement: tuple[str, list[str], list[tuple[str, list[str]]]] | None = None
    pending_from: str | None = None

    def close() -> None:
        nonlocal requirement
        if requirement:
            name, lines, scenarios = requirement
            sections.setdefault(section, []).append(
                Requirement(
                    name,
                    "\n".join(lines).strip(),
                    tuple(Scenario(scenario, "\n".join(body).strip()) for scenario, body in scenarios),
                )
            )
        requirement = None

    for line in text.splitlines():
        if line.startswith("## "):
            close()
            section = line[3:].strip()
        elif line.startswith("### Requirement:"):
            close()
            requirement = (line.split(":", 1)[1].strip(), [], [])
        elif line.startswith("#### Scenario:") and requirement:
            requirement[2].append((line.split(":", 1)[1].strip(), []))
        elif match := RENAME.match(line):
            if match[1] == "FROM":
                pending_from = match[2]
            elif pending_from:
                renames.append((pending_from, match[2]))
                pending_from = None
        elif requirement:
            (requirement[2][-1][1] if requirement[2] else requirement[1]).append(line)
        elif section == "Purpose":
            purpose.append(line)
    close()
    return "\n".join(purpose).strip(), sections, renames


def render_spec(spec: Spec) -> str:
    parts = [f"# {spec.id} Specification\n\n## Purpose\n\n{spec.purpose or 'TBD'}\n\n## Requirements\n"]
    for requirement in spec.requirements:
        parts.append(f"\n### Requirement: {requirement.name}\n{requirement.text}\n")
        for scenario in requirement.scenarios:
            parts.append(f"\n#### Scenario: {scenario.name}\n{scenario.text}\n")
    return "".join(parts)


class FakeOpenSpec(OpenSpec):
    """The OpenSpec CLI subset bare uses, reading and writing the Markdown in the project."""

    def __init__(self, root: Path, issues: list[str] | None = None):
        super().__init__(root)
        self.issues = issues or []
        self.archived: list[str] = []

    def at(self, root: Path) -> "FakeOpenSpec":
        clone = FakeOpenSpec(root, self.issues)
        clone.archived = self.archived
        return clone

    def check_version(self) -> None:
        pass

    def init(self, tools: list[str]) -> None:
        for skill in ("openspec-apply-change", "openspec-archive-change", "openspec-propose", "openspec-sync-specs"):
            path = self.root / ".agents" / "skills" / skill / "SKILL.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"# {skill}\n")
            if "claude" in tools:
                link = self.root / ".claude" / "skills" / skill
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(Path("..") / ".." / ".agents" / "skills" / skill)
        (self.root / "openspec" / "specs").mkdir(parents=True, exist_ok=True)

    def new_change(self, change_id: str) -> None:
        change = self.root / "openspec" / "changes" / change_id
        change.mkdir(parents=True)
        (change / ".openspec.yaml").write_text("schema: spec-driven\n")

    def validate_change(self, change_id: str) -> list[str]:
        return list(self.issues)

    def validate_specs(self) -> list[str]:
        return []

    def change_deltas(self, change_id: str) -> list[Delta]:
        specs_dir = self.root / "openspec" / "changes" / change_id / "specs"
        deltas: list[Delta] = []
        for path in sorted(specs_dir.rglob("spec.md")):
            spec_id = path.parent.relative_to(specs_dir).as_posix()
            _, sections, renames = parse_markdown(path.read_text())
            deltas += [Delta(spec_id, "RENAMED", rename=rename) for rename in renames]
            for operation in ("ADDED", "MODIFIED", "REMOVED"):
                deltas += [
                    Delta(spec_id, operation, requirement)
                    for requirement in sections.get(f"{operation} Requirements", [])
                ]
        return deltas

    def spec_ids(self) -> list[str]:
        specs_dir = self.root / "openspec" / "specs"
        return sorted(path.parent.relative_to(specs_dir).as_posix() for path in specs_dir.rglob("spec.md"))

    def spec(self, spec_id: str) -> Spec:
        purpose, sections, _ = parse_markdown((self.root / "openspec" / "specs" / spec_id / "spec.md").read_text())
        return Spec(spec_id, purpose, tuple(sections.get("Requirements", [])))

    def archive(self, change_id: str) -> None:
        deltas = self.change_deltas(change_id)
        main = self.specs()
        for spec_id in sorted({delta.spec for delta in deltas}):
            spec = apply(main.get(spec_id), spec_id, [delta for delta in deltas if delta.spec == spec_id])
            path = self.root / "openspec" / "specs" / spec_id / "spec.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_spec(spec))
        changes = self.root / "openspec" / "changes"
        shutil.move(changes / change_id, changes / "archive" / f"{date.today().isoformat()}-{change_id}")
        self.archived.append(change_id)


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reads the developer's approval key or git configuration."""
    monkeypatch.setenv("BARE_CONFIG_DIR", str(tmp_path / "bare-config"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (tmp_path / "gitconfig").write_text(
        "[user]\n\tname = Test\n\temail = test@example.com\n[init]\n\tdefaultBranch = main\n"
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A freshly generated application, committed in a new git repository."""
    root = tmp_path / "acme"
    ProjectGenerator(name="acme", destination=root).generate()
    git = Git(root)
    git.run("init", "-q")
    git.commit_all("Initial application")
    return root


def add_change(root: Path, change_id: str = "add-about", *, commit: bool = True) -> Path:
    shutil.copytree(ABOUT / "change", root / "openspec" / "changes" / change_id)
    shutil.copyfile(ABOUT / "dependencies.draft.json", Project(root).draft_graph_path)
    if commit:
        Git(root).commit_all(f"Design {change_id}")
    return root / "openspec" / "changes" / change_id


@pytest.fixture
def about_project(project: Path) -> Path:
    """The application with the committed design of the add-about change."""
    add_change(project)
    return project


@pytest.fixture
def openspec(project: Path) -> FakeOpenSpec:
    return FakeOpenSpec(project)


def approve(root: Path, change_id: str = "add-about") -> None:
    Approvals(Project(root)).approve(
        change_id, is_interactive=lambda: True, prompt=lambda _: change_id, out=lambda _: None
    )
