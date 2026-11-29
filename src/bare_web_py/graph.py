"""Dependency graph models, validation and module-level execution planning."""

import json
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from keyword import iskeyword
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic import ValidationError as ModelValidationError

from bare_web_py.errors import ValidationError


def _python_name(value: str) -> str:
    if iskeyword(value):
        raise ValueError("a Python keyword cannot be used as a name")
    return value


ModuleName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$"), AfterValidator(_python_name)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class _Module(_StrictModel):
    name: ModuleName
    dependencies: list[ModuleName]

    @property
    def id(self) -> str:
        namespace = "capabilities" if isinstance(self, Capability) else "features"
        return f"{namespace}/{self.name}"

    @property
    def package(self) -> str:
        return "app." + self.id.replace("/", ".")

    @property
    def code_dir(self) -> str:
        return f"app/{self.id}"

    @property
    def tests_dir(self) -> str:
        return f"tests/{self.id}"

    @property
    def dependency_ids(self) -> tuple[str, ...]:
        return tuple(f"capabilities/{name}" for name in self.dependencies)

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_defaults=True)


class Capability(_Module):
    @property
    def type(self) -> Literal["capability"]:
        return "capability"


class Feature(_Module):
    @property
    def type(self) -> Literal["feature"]:
        return "feature"


Module = Capability | Feature


class DependencyGraph(_StrictModel):
    capabilities: list[Capability]
    features: list[Feature]

    @property
    def modules(self) -> dict[str, Module]:
        return {module.id: module for module in [*self.capabilities, *self.features]}

    def _sorter(self) -> TopologicalSorter[str]:
        return TopologicalSorter({module.id: module.dependency_ids for module in [*self.capabilities, *self.features]})

    @model_validator(mode="after")
    def _validate_graph(self) -> Self:
        problems: list[str] = []
        problems += _duplicates("capability name", [node.name for node in self.capabilities])
        problems += _duplicates("feature name", [node.name for node in self.features])
        capabilities = {node.id for node in self.capabilities}
        for module in [*self.capabilities, *self.features]:
            problems += _duplicates(f"{module.id}: dependency", list(module.dependency_ids))
            for dependency in module.dependency_ids:
                if dependency == module.id:
                    problems.append(f"{module.id}: depends on itself")
                elif dependency not in capabilities:
                    problems.append(f"{module.id}: unknown capability dependency {dependency}")
        if not problems:
            try:
                self._sorter().prepare()
            except CycleError as error:
                problems.append("dependency cycle: " + " -> ".join(error.args[1]))
        if problems:
            raise ValueError("\n".join(problems))
        return self

    def levels(self) -> dict[str, int]:
        """Each module is one level above its highest dependency, or zero without dependencies."""
        modules = self.modules
        levels: dict[str, int] = {}
        for id in self._sorter().static_order():
            levels[id] = 1 + max((levels[dep] for dep in modules[id].dependency_ids), default=-1)
        return levels

    def capability_levels(self) -> list[list[str]]:
        levels: list[list[str]] = []
        by_id = self.levels()
        for id in sorted(node.id for node in self.capabilities):
            levels.extend([] for _ in range(by_id[id] + 1 - len(levels)))
            levels[by_id[id]].append(id)
        return levels

    def dependents(self, ids: set[str]) -> set[str]:
        """Every module that depends on one of ids, directly or transitively."""
        found = set(ids)
        modules = self.modules
        for id in self._sorter().static_order():
            if found.intersection(modules[id].dependency_ids):
                found.add(id)
        return found - ids

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_defaults=True)

    def dumps(self) -> str:
        return json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n"


def _duplicates(label: str, values: list[str]) -> list[str]:
    seen: set[str] = set()
    repeated: set[str] = set()
    for value in values:
        if value in seen:
            repeated.add(value)
        seen.add(value)
    return [f"duplicate {label} {value!r}" for value in sorted(repeated)]


def load(path: Path) -> DependencyGraph:
    if not path.is_file():
        raise ValidationError(f"{path}: missing module graph")
    try:
        return parse(path.read_text(encoding="utf-8"), source=str(path))
    except (OSError, UnicodeError) as error:
        raise ValidationError(f"{path}: cannot read module graph: {error}") from None


def parse(text: str, *, source: str = "dependencies.json") -> DependencyGraph:
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except ValueError as error:
        raise ValidationError(f"{source}: invalid JSON: {error}") from None
    try:
        return DependencyGraph.model_validate(data)
    except ModelValidationError as error:
        details = []
        for issue in error.errors():
            if issue["loc"]:
                location = ".".join(str(part) for part in issue["loc"])
                details.append(f"{location}: {issue['msg']}")
            elif issue["type"] == "value_error":
                details.extend(str(issue["ctx"]["error"]).splitlines())
            else:
                details.append(issue["msg"])
        raise ValidationError(f"{source}: invalid module graph", details=details) from None


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate key {key!r}")
        data[key] = value
    return data


@dataclass(frozen=True)
class Plan:
    """What a change implements: affected modules by execution level, the
    unchanged dependents to recheck and the modules to remove."""

    added: list[str]
    changed: list[str]
    removed: list[str]
    affected: list[str]
    levels: list[list[str]]
    features: list[str]
    recheck: list[str]

    def to_json(self) -> dict[str, Any]:
        return {
            "added": self.added,
            "changed": self.changed,
            "removed": self.removed,
            "affected": self.affected,
            "levels": [{"level": index, "modules": modules} for index, modules in enumerate(self.levels) if modules],
            "features": self.features,
            "recheck": self.recheck,
        }


def plan(current: DependencyGraph, target: DependencyGraph, spec_modules: set[str]) -> Plan:
    """spec_modules: the modules with delta specs in the change."""
    before, after = current.modules, target.modules
    added = sorted(after.keys() - before.keys())
    removed = sorted(before.keys() - after.keys())
    changed = sorted(id for id in after.keys() & before.keys() if after[id] != before[id])
    affected = (set(added) | set(changed) | spec_modules) & after.keys()
    levels = [[id for id in level if id in affected] for level in target.capability_levels()]
    return Plan(
        added=added,
        changed=changed,
        removed=removed,
        affected=sorted(affected),
        levels=levels,
        features=sorted(node.id for node in target.features if node.id in affected),
        recheck=sorted(target.dependents(affected)),
    )
