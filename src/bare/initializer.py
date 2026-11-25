"""`bare init`: a new application from the project template, with OpenSpec
initialized and the bare skills installed for the selected coding agents."""

import shutil
from collections.abc import Callable
from pathlib import Path

from bare.errors import UsageError
from bare.git import Git
from bare.openspec import BYPASS_SKILLS, OpenSpec
from bare.project_generator import Error, ProjectGenerator

SKILLS_DIR = Path(__file__).parent / "skills"
# Accepted --tools names -> canonical names (also the [tool.bare] runner presets).
TOOLS = {"claude": "claude", "codex": "codex", "copilot": "copilot", "github-copilot": "copilot"}
TOOL_ORDER = ("claude", "codex", "copilot")


def parse_tools(value: str) -> list[str]:
    names = [name.strip().lower() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in TOOLS]
    if unknown or not names:
        raise UsageError(f"unknown tools {', '.join(unknown) or '(none)'}: choose from claude, codex, copilot")
    selected = {TOOLS[name] for name in names}
    return [tool for tool in TOOL_ORDER if tool in selected]


def initialize(
    destination: Path,
    *,
    tools: list[str],
    name: str | None = None,
    bare_path: str | None = None,
    openspec_factory: Callable[[Path], OpenSpec] = OpenSpec,
    out: Callable[[str], None] = print,
) -> dict[str, object]:
    destination = destination.resolve()
    # Check before generating anything, from a directory that exists already.
    openspec_factory(next(path for path in (destination, *destination.parents) if path.is_dir())).check_version()
    openspec = openspec_factory(destination)
    generator = ProjectGenerator(
        name=name or destination.name,
        destination=destination,
        bare_path=bare_path,
        runner=tools[0],
        # Prefer another agent (model) for the independent audit.
        auditor=tools[1] if len(tools) > 1 else tools[0],
    )
    try:
        generator.generate()
    except Error as error:
        raise UsageError(str(error)) from None
    out(f"Generated {destination}")
    git = Git(destination)
    if not git.is_repository():
        git.run("init", "-q")
    openspec.init(tools)
    removed = _remove_bypass_skills(destination)
    installed = _install_skills(destination, tools)
    if "claude" in tools:
        (destination / "CLAUDE.md").write_text("@AGENTS.md\n")
    return {
        "path": str(destination),
        "tools": tools,
        "skills": installed,
        "removed_openspec_skills": removed,
        "next": [
            "uv sync",
            f"createdb {generator.name.replace('-', '_')}_development && uv run alembic upgrade head",
            "git add -A && git commit -m 'Initial application'",
            "design a change with the bare-design skill",
        ],
    }


def _skill_dirs(root: Path) -> list[Path]:
    return [root / ".agents" / "skills", root / ".claude" / "skills"]


def _remove_bypass_skills(root: Path) -> list[str]:
    removed: list[str] = []
    for directory in _skill_dirs(root):
        for skill in BYPASS_SKILLS:
            path = directory / skill
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)
            else:
                continue
            removed.append(path.relative_to(root).as_posix())
    return removed


def _install_skills(root: Path, tools: list[str]) -> list[str]:
    """Copies the skills to .agents/skills/ (Codex, Copilot) and links them from .claude/skills/ (Claude Code)."""
    installed: list[str] = []
    for source in sorted(SKILLS_DIR.iterdir()):
        if not (source / "SKILL.md").is_file():
            continue
        target = root / ".agents" / "skills" / source.name
        shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
        installed.append(target.relative_to(root).as_posix())
        if "claude" in tools:
            link = root / ".claude" / "skills" / source.name
            link.parent.mkdir(parents=True, exist_ok=True)
            if not link.exists():
                link.symlink_to(Path("..") / ".." / ".agents" / "skills" / source.name, target_is_directory=True)
            installed.append(link.relative_to(root).as_posix())
    return installed
