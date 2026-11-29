"""`bare-web-py init`: a new application from the project template, with OpenSpec
initialized and the project skills installed for the selected coding agents."""

import json
import re
import shutil
import tomllib
from collections.abc import Callable
from pathlib import Path
from stat import S_IMODE
from tempfile import NamedTemporaryFile

from bare_web_py.errors import ToolError, UsageError
from bare_web_py.git import Git
from bare_web_py.openspec import BYPASS_SKILLS, OpenSpec
from bare_web_py.project_generator import Error, ProjectGenerator
from bare_web_py.runner import installed_tools

SKILLS_DIR = Path(__file__).parent / "skills"
# Accepted --tools names -> canonical names (also the [tool.bare-web-py] runner presets).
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
    models: dict[str, str] | None = None,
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
        tools=tools,
        models=models,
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
        _write_claude_instructions(destination)
    return {
        "path": str(destination),
        "tools": tools,
        "skills": installed,
        "removed_openspec_skills": removed,
        "next": [
            "uv sync",
            f"createdb {generator.name.replace('-', '_')}_development && uv run alembic upgrade head",
            "design a change with the bare-web-py-design skill",
        ],
    }


def add_tool(root: Path, tool: str, *, openspec_factory: Callable[[Path], OpenSpec] = OpenSpec) -> dict[str, object]:
    lock = root / ".bare" / "tools-add.lock"
    try:
        lock.mkdir(parents=True)
    except FileExistsError:
        raise ToolError(f"tool setup is locked at {lock}; remove the lock only if no setup is running") from None
    except OSError as error:
        raise ToolError(f"cannot lock tool setup: {error}") from None
    try:
        return _add_tool(root, tool, openspec_factory)
    finally:
        lock.rmdir()


def _add_tool(root: Path, tool: str, openspec_factory: Callable[[Path], OpenSpec]) -> dict[str, object]:
    path = root / "pyproject.toml"
    if path.is_symlink():
        raise UsageError("cannot safely update a symlinked pyproject.toml")
    try:
        source = path.read_bytes().decode("utf-8")
        project_config = tomllib.loads(source)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise UsageError(f"cannot read {path}: {error}") from None

    bare_config = project_config.get("tool", {}).get("bare-web-py", {})
    installed = installed_tools(root, bare_config)
    if installed is None:
        raise UsageError("cannot determine enabled tools from [tool.bare-web-py].tools or the OpenSpec tool selection")
    if tool in installed:
        return {"tool": tool, "added": False, "tools": sorted(installed)}

    current_tools = bare_config.get("tools")
    updated_source = _add_to_toml(source, current_tools, tool, installed)
    expected_config = project_config.setdefault("tool", {}).setdefault("bare-web-py", {})
    expected_config["tools"] = [tool, *current_tools] if current_tools is not None else sorted(installed | {tool})
    try:
        matches = tomllib.loads(updated_source) == project_config
    except tomllib.TOMLDecodeError:
        matches = False
    if not matches:
        raise UsageError("cannot safely update [tool.bare-web-py].tools in pyproject.toml")

    try:
        skills = _install_skills(root, [tool], preserve_existing=True)
        if tool == "claude":
            _write_claude_instructions(root)
        openspec_factory(root).init([tool])
        removed = _remove_bypass_skills(root)
        _publish_config(path, source, updated_source)
    except OSError as error:
        raise ToolError(f"cannot set up {tool}: {error}") from None
    return {
        "tool": tool,
        "added": True,
        "tools": sorted(installed | {tool}),
        "skills": skills,
        "removed_openspec_skills": removed,
    }


def _add_to_toml(source: str, existing: list[str] | None, tool: str, installed: set[str]) -> str:
    header = re.search(r"(?m)^[ \t]*\[tool\.bare-web-py\][ \t]*(?:#[^\r\n]*)?", source)
    newline = "\r\n" if "\r\n" in source else "\n"
    if existing is None:
        settings = "tools = " + json.dumps(sorted(installed | {tool}))
        if header is None:
            return source + newline + "[tool.bare-web-py]" + newline + settings + newline
        end = header.end()
        tail = source[end:] or newline
        return source[:end] + newline + settings + tail
    if header:
        tail = source[header.end() :]
        next_table = re.search(r"(?m)^[ \t]*\[", tail)
        scope = tail[: next_table.start()] if next_table else tail
        assignment = re.search(r"""(?m)^[ \t]*(?:tools|"tools"|'tools')[ \t]*=[ \t]*\[""", scope)
        if assignment:
            offset = header.end() + assignment.end()
            return source[:offset] + f'"{tool}", ' + source[offset:]
    raise UsageError("cannot locate [tool.bare-web-py].tools in pyproject.toml")


def _publish_config(path: Path, original: str, updated: str) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            temporary.write(updated.encode("utf-8"))
            temporary.close()
            staged.chmod(S_IMODE(path.stat().st_mode))
            if path.is_symlink() or path.read_bytes() != original.encode("utf-8"):
                raise ToolError("pyproject.toml changed while enabling the tool; retry with the updated file")
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def _write_claude_instructions(root: Path) -> None:
    path = root / "CLAUDE.md"
    try:
        with path.open("x", encoding="utf-8") as instructions:
            instructions.write("@AGENTS.md\n")
    except FileExistsError:
        pass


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


def _install_skills(root: Path, tools: list[str], *, preserve_existing: bool = False) -> list[str]:
    """Copies the skills to .agents/skills/ (Codex, Copilot) and links them from .claude/skills/ (Claude Code)."""
    installed: list[str] = []
    for source in sorted(SKILLS_DIR.iterdir()):
        if not (source / "SKILL.md").is_file():
            continue
        target = root / ".agents" / "skills" / source.name
        if not preserve_existing or not (target.exists() or target.is_symlink()):
            shutil.copytree(
                source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store")
            )
            installed.append(target.relative_to(root).as_posix())
        if "claude" in tools:
            link = root / ".claude" / "skills" / source.name
            link.parent.mkdir(parents=True, exist_ok=True)
            if not (link.exists() or link.is_symlink()):
                link.symlink_to(Path("..") / ".." / ".agents" / "skills" / source.name, target_is_directory=True)
                installed.append(link.relative_to(root).as_posix())
    return installed
