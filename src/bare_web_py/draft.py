"""Generate and validate the two artifacts of a new change in one designer run."""

import os
from collections.abc import Callable
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic import ValidationError as ModelValidationError

from bare_web_py import design, graph, runner
from bare_web_py.errors import UsageError, ValidationError
from bare_web_py.openspec import OpenSpec
from bare_web_py.project import DRAFT_GRAPH_PATH, GRAPH_PATH, Project, validate_change_id


class DeltaFile(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    kind: Literal["features", "capabilities"]
    name: graph.ModuleName
    markdown: str


class Draft(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    graph: graph.DependencyGraph
    proposal: str
    design: str
    tasks: str
    specs: list[DeltaFile]


def prepare(
    project: Project,
    change_id: str,
    brief: str,
    *,
    openspec_factory: Callable[[Path], OpenSpec],
    designer: str | None,
    model: str | None,
) -> design.Design:
    validate_change_id(change_id)
    _require_empty_target(project, change_id)
    if not brief.strip():
        raise UsageError("the design brief is empty")

    try:
        project.state_dir.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=project.state_dir, prefix="design-") as directory:
            staged = Project(Path(directory))
            staged.openspec_dir.mkdir()
            staged_graph = staged.root / GRAPH_PATH
            staged_graph.parent.mkdir()
            copyfile(project.graph_path, staged_graph)
            copytree(project.specs_dir, staged.specs_dir)
            config = project.openspec_dir / "config.yaml"
            if config.is_file():
                copyfile(config, staged.openspec_dir / config.name)
            prompt = _prompt(staged, project.root / "AGENTS.md", change_id, brief)
            output = runner.generate_design(
                project.root, prompt, Draft.model_json_schema(), designer=designer, model=model
            )
            bundle = _parse(output)
            openspec = openspec_factory(staged.root)
            openspec.new_change(change_id)
            _write(staged, change_id, bundle)
            result = design.validate(staged, openspec, change_id, target=bundle.graph)

            # The validated result applies to the same graph and base specs the model received.
            current = project.graph_path.read_bytes()
            if current != staged.graph_path.read_bytes() or _specs(project) != _specs(staged):
                raise ValidationError(
                    "the project graph or base specs changed during design; retry with current inputs"
                )
            _publish(project, staged, change_id, result.target)
            return result
    except (OSError, UnicodeError) as error:
        raise ValidationError(f"cannot prepare design {change_id!r}: {error}") from None


def _require_empty_target(project: Project, change_id: str) -> None:
    change = project.change_dir(change_id)
    if change.exists() or change.is_symlink():
        raise UsageError(f"change {change_id!r} already exists; edit it with the bare-web-py-design skill")
    draft = project.draft_graph_path
    if draft.exists() or draft.is_symlink():
        raise UsageError(f"{draft.relative_to(project.root)} already exists; keep one draft graph per branch")


def _specs(project: Project) -> dict[str, str]:
    return {
        path.relative_to(project.specs_dir).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(project.specs_dir.rglob("spec.md"))
    }


def _prompt(project: Project, rules_file: Path, change_id: str, brief: str) -> str:
    rules = rules_file.read_text(encoding="utf-8")
    current = graph.load(project.graph_path)
    specs = "\n\n".join(f"--- {path} ---\n{source}" for path, source in _specs(project).items())
    config = project.openspec_dir / "config.yaml"
    openspec_config = config.read_text(encoding="utf-8") if config.is_file() else ""
    return f"""Design the OpenSpec change {change_id!r} and return the complete design as structured JSON.

Design module boundaries, direct capability dependencies, public contracts and acceptance scenarios
together. Use the requirements and scenarios to decide where behavior belongs and which dependencies
are needed. Revisit module boundaries, dependencies or contracts wherever they conflict. Keep the graph
acyclic, retain unaffected modules and edges, omit removed modules and keep public APIs small.

Return the full target graph along with proposal.md, design.md, tasks.md and native OpenSpec delta specs.
Use module IDs features/<name> and capabilities/<name>. In the specs array, each entry gives the module
kind, name and Markdown delta. Use the existing requirement titles for modifications and removals.
Preserve existing scenarios that remain in force and include scenarios for new behavior. Specify public
exports and entrypoints in OpenSpec, and record dependency lists in the graph. Before submitting, check
that each contract and scenario fits its module and the graph supplies the capabilities it requires.
Produce only design artifacts.

User requirements:
{brief}

Application rules:
{rules}

OpenSpec configuration:
{openspec_config}

Current graph:
{current.dumps()}

Current OpenSpec specifications:
{specs}
"""


def _parse(output: str) -> Draft:
    try:
        bundle = Draft.model_validate_json(output)
    except ModelValidationError as error:
        raise ValidationError(
            "invalid designer output", details=[f"{entry['loc']}: {entry['msg']}" for entry in error.errors()]
        ) from None
    for name in ("proposal", "design", "tasks"):
        if not getattr(bundle, name).strip():
            raise ValidationError(f"designer output is missing {name}.md")
    return bundle


def _write(project: Project, change_id: str, bundle: Draft) -> None:
    change = project.require_change(change_id)
    for name in ("proposal", "design", "tasks"):
        (change / f"{name}.md").write_text(getattr(bundle, name), encoding="utf-8")
    if not bundle.specs:
        metadata = change / ".openspec.yaml"
        with metadata.open("a", encoding="utf-8") as file:
            file.write("\nskip_specs: true\n")
    for spec in bundle.specs:
        path = change / "specs" / spec.kind / spec.name / "spec.md"
        if path.exists():
            raise ValidationError(f"duplicate delta spec for {spec.kind}/{spec.name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(spec.markdown, encoding="utf-8")


def _publish(project: Project, staged: Project, change_id: str, target: graph.DependencyGraph) -> None:
    _require_empty_target(project, change_id)
    source = staged.root / DRAFT_GRAPH_PATH
    source.write_text(target.dumps(), encoding="utf-8")
    draft = project.root / DRAFT_GRAPH_PATH
    destination = project.change_dir(change_id)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Publish the graph exclusively so a competing design cannot overwrite it.
    os.link(source, draft)
    try:
        if destination.exists() or destination.is_symlink():
            raise UsageError(f"change {change_id!r} already exists")
        staged.change_dir(change_id).rename(destination)
    except BaseException:
        if draft.exists() and draft.samefile(source):
            draft.unlink()
        raise
