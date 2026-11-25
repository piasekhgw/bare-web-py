"""`bare design <change-id>`: design context, validation of a change's OpenSpec
artifacts and target graph, and its execution plan."""

from dataclasses import dataclass
from typing import Any

from bare import graph as graphs
from bare import specs as spec_tools
from bare.errors import ValidationError
from bare.graph import Graph, Plan
from bare.openspec import OpenSpec
from bare.project import Project
from bare.specs import Delta, Spec


@dataclass(frozen=True)
class Design:
    change_id: str
    current: Graph
    target: Graph
    deltas: list[Delta]
    specs: dict[str, Spec]
    plan: Plan


def context(project: Project) -> dict[str, Any]:
    """What a designer reads first: the rules, the committed graph and the specs."""
    data: dict[str, Any] = {
        "rules": "AGENTS.md",
        "graph": "openspec/architecture.json",
        "specs_dir": "openspec/specs",
        "changes": project.change_ids(),
    }
    try:
        current = graphs.load(project.graph_path)
    except ValidationError as error:
        data["graph_errors"] = [str(error), *error.details]
    else:
        data["modules"] = {
            id: {
                "type": module.type,
                "responsibility": module.responsibility,
                "dependencies": list(module.dependencies),
                "spec": f"openspec/specs/{id}/spec.md",
            }
            for id, module in sorted(current.modules.items())
        }
    return data


def validate(project: Project, openspec: OpenSpec, change_id: str) -> Design:
    """The validated design; raises ValidationError listing every problem found."""
    project.require_change(change_id)
    current = graphs.load(project.graph_path)
    errors: list[str] = []
    target: Graph | None = None
    try:
        target = graphs.load(project.change_graph_path(change_id))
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
