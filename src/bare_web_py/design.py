"""`bare-web-py design <change-id>`: design context, validation of a change's OpenSpec
artifacts and target graph, and its execution plan."""

from dataclasses import dataclass
from typing import Any

from bare_web_py import graph as graphs
from bare_web_py import specs as spec_tools
from bare_web_py.errors import UsageError, ValidationError
from bare_web_py.graph import DependencyGraph, Plan
from bare_web_py.openspec import OpenSpec
from bare_web_py.project import Project
from bare_web_py.specs import Delta, Spec


@dataclass(frozen=True)
class Design:
    change_id: str
    current: DependencyGraph
    target: DependencyGraph
    deltas: list[Delta]
    specs: dict[str, Spec]
    plan: Plan


def context(project: Project) -> dict[str, Any]:
    """What a designer reads first: the rules, the committed graph and the specs."""
    data: dict[str, Any] = {
        "rules": "AGENTS.md",
        "graph": project.graph_path.relative_to(project.root).as_posix(),
        "draft_graph": project.draft_graph_path.relative_to(project.root).as_posix(),
        "specs_dir": "openspec/specs",
        "changes": project.change_ids(),
    }
    try:
        current = graphs.load(project.graph_path)
    except ValidationError as error:
        data["graph_errors"] = [str(error), *error.details]
    else:
        data["dependencies"] = current.to_json()
    return data


def graph_prompt(project: Project, change_id: str, brief: str) -> str:
    """Build the input for a separate graph-only model call."""
    if not brief.strip():
        raise UsageError("the graph design brief is empty")
    change = project.require_change(change_id)
    current = graphs.load(project.graph_path)
    files = [change / "proposal.md", change / "design.md", *sorted((change / "specs").rglob("spec.md"))]
    try:
        artifacts = "\n\n".join(
            f"--- {path.relative_to(change)} ---\n{path.read_text(encoding='utf-8')}"
            for path in files
            if path.is_file()
        )
    except (OSError, UnicodeError) as error:
        raise ValidationError(f"cannot read the OpenSpec design for {change_id!r}: {error}") from None
    return f"""+Generate the complete target dependency graph for change {change_id!r}.
Use the design brief and OpenSpec artifacts as input. Return the graph as your final structured response.
Retain unaffected modules and edges. Include added modules and omit removed modules.
Use capability names for direct dependencies. Keep the capability graph acyclic.
Keep feature logic local and prefer cohesive capabilities with few direct dependencies.

Current graph:
{current.dumps()}

Design brief:
{brief}

OpenSpec change artifacts:
{artifacts}
"""


def validate(project: Project, openspec: OpenSpec, change_id: str, *, target: DependencyGraph | None = None) -> Design:
    """The validated design; raises ValidationError listing every problem found."""
    project.require_change(change_id)
    current = graphs.load(project.graph_path)
    errors: list[str] = []
    if target is None:
        try:
            draft = project.draft_graph_path
            if draft.is_symlink():
                raise ValidationError(f"{draft}: draft graph must be a regular file")
            target = graphs.load(draft)
        except ValidationError as error:
            errors += [str(error), *error.details]
    errors += [f"openspec: {issue}" for issue in openspec.validate_change(change_id)]
    deltas = openspec.change_deltas(change_id)
    effective: dict[str, Spec] = {}
    try:
        effective = spec_tools.effective(openspec.specs(), deltas)
    except ValidationError as error:
        errors += error.details
    if target is None:
        raise ValidationError(f"change {change_id!r} is invalid", details=errors)

    removed = current.modules.keys() - target.modules.keys()
    delta_specs = {delta.spec for delta in deltas}
    for spec_id in sorted(delta_specs - target.modules.keys() - removed):
        errors.append(f"delta spec specs/{spec_id}/ is not the ID of a module of the target graph")
    for id in sorted(target.modules.keys() - current.modules.keys()):
        if id not in delta_specs:
            errors.append(f"{id}: an added module needs delta specs (specs/{id}/spec.md)")
    for id in sorted(target.modules):
        spec = effective.get(id)
        if spec is None or not spec.requirements:
            errors.append(f"{id}: the module has no requirements in its effective spec")
            continue
        for requirement in spec.requirements:
            if not requirement.scenarios:
                errors.append(f"{id}: requirement {requirement.name!r} has no scenario")
    for id in sorted(removed):
        if effective.get(id) and effective[id].requirements:
            errors.append(f"{id}: a removed module's delta specs must remove all its requirements")
    if errors:
        raise ValidationError(f"change {change_id!r} is invalid", details=errors)
    return Design(
        change_id=change_id,
        current=current,
        target=target,
        deltas=deltas,
        specs={id: spec for id, spec in effective.items() if id in target.modules},
        plan=graphs.plan(current, target, delta_specs),
    )
