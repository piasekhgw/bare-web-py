"""The module graph (openspec/architecture.json): parsing, validation and the
execution plan of a change.

    {
      "version": 1,
      "modules": {
        "capabilities/ui": {"type": "capability", "responsibility": "...",
                            "dependencies": [], "exports": ["layout"]},
        "features/home": {"type": "feature", "responsibility": "...",
                          "dependencies": ["capabilities/ui"],
                          "entrypoints": [{"type": "route", "symbol": "router", "routes": ["GET /"]}]}
      },
      "packages": ["stripe>=12"]
    }

A feature's entrypoint symbol lives in the package of its type inside the feature:
`routes/` for routes, `scheduled_jobs/` for scheduled jobs.

`packages` (optional) lists third-party requirements a change needs;
`bare implement` adds new ones centrally before the module tasks run.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bare.errors import ValidationError

VERSION = 1
MODULE_ID = re.compile(r"\A(features|capabilities)/[a-z][a-z0-9_]*\Z")
IDENTIFIER = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")
ROUTE = re.compile(r"\A(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|WEBSOCKET) /\S*\Z")
TYPES = {"features": "feature", "capabilities": "capability"}
KEYS = {
    "capability": {"type", "responsibility", "dependencies", "exports"},
    "feature": {"type", "responsibility", "dependencies", "entrypoints"},
}
ENTRYPOINT_DIRECTORIES = {"route": "routes", "scheduled_job": "scheduled_jobs"}
ENTRYPOINT_KEYS = {
    "route": ({"type", "symbol", "routes"}, {"description"}),
    "scheduled_job": ({"type", "symbol", "schedule"}, {"description"}),
}


@dataclass(frozen=True)
class Entrypoint:
    type: str
    symbol: str
    routes: tuple[str, ...] = ()
    schedule: str | None = None
    description: str | None = None

    @property
    def directory(self) -> str:
        """The feature subpackage that defines the symbol: routes or scheduled_jobs."""
        return ENTRYPOINT_DIRECTORIES[self.type]

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {"type": self.type, "symbol": self.symbol}
        if self.type == "route":
            data["routes"] = list(self.routes)
        else:
            data["schedule"] = self.schedule
        if self.description is not None:
            data["description"] = self.description
        return data


@dataclass(frozen=True)
class Module:
    id: str
    type: str
    responsibility: str
    dependencies: tuple[str, ...] = ()
    exports: tuple[str, ...] = ()
    entrypoints: tuple[Entrypoint, ...] = ()

    @property
    def name(self) -> str:
        return self.id.split("/")[1]

    @property
    def package(self) -> str:
        """The import path, e.g. app.capabilities.ui."""
        return "app." + self.id.replace("/", ".")

    @property
    def code_dir(self) -> str:
        return f"app/{self.id}"

    @property
    def tests_dir(self) -> str:
        return f"tests/{self.id}"

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "type": self.type,
            "responsibility": self.responsibility,
            "dependencies": list(self.dependencies),
        }
        if self.type == "capability":
            data["exports"] = list(self.exports)
        else:
            data["entrypoints"] = [entrypoint.to_json() for entrypoint in self.entrypoints]
        return data


@dataclass(frozen=True)
class Graph:
    modules: dict[str, Module] = field(default_factory=dict[str, Module])
    packages: tuple[str, ...] = ()

    @property
    def capabilities(self) -> list[str]:
        return sorted(id for id, module in self.modules.items() if module.type == "capability")

    @property
    def features(self) -> list[str]:
        return sorted(id for id, module in self.modules.items() if module.type == "feature")

    def levels(self) -> dict[str, int]:
        """Per module: 0 without dependencies, otherwise one above the highest dependency level."""
        found: dict[str, int] = {}

        def level(id: str) -> int:
            if id not in found:
                dependencies = self.modules[id].dependencies
                found[id] = 1 + max(level(dependency) for dependency in dependencies) if dependencies else 0
            return found[id]

        for id in self.modules:
            level(id)
        return found

    def capability_levels(self) -> list[list[str]]:
        levels: list[list[str]] = []
        by_id = self.levels()
        for id in self.capabilities:
            levels.extend([] for _ in range(by_id[id] + 1 - len(levels)))
            levels[by_id[id]].append(id)
        return levels

    def dependents(self, ids: set[str]) -> set[str]:
        """Every module that depends on one of `ids`, directly or transitively."""
        found: set[str] = set()
        frontier = set(ids)
        while frontier:
            frontier = {
                id for id, module in self.modules.items() if frontier & set(module.dependencies) and id not in found
            }
            found |= frontier
        return found - ids

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "version": VERSION,
            "modules": {id: self.modules[id].to_json() for id in sorted(self.modules)},
        }
        if self.packages:
            data["packages"] = list(self.packages)
        return data

    def dumps(self) -> str:
        return json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n"


def load(path: Path) -> Graph:
    if not path.is_file():
        raise ValidationError(f"{path}: missing module graph")
    return parse(path.read_text(), source=str(path))


def parse(text: str, *, source: str = "architecture.json") -> Graph:
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except ValueError as error:
        raise ValidationError(f"{source}: invalid JSON: {error}") from None
    errors: list[str] = []
    graph = _graph(data, errors)
    if not errors:
        errors += _cycles(graph)
    if errors:
        raise ValidationError(f"{source}: invalid module graph", details=errors)
    return graph


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate key {key!r}")
        data[key] = value
    return data


def _graph(data: Any, errors: list[str]) -> Graph:
    if not isinstance(data, dict):
        errors.append("the graph must be a JSON object")
        return Graph()
    _keys("graph", data, required={"version", "modules"}, optional={"packages"}, errors=errors)
    if data.get("version") != VERSION:
        errors.append(f"version must be {VERSION}")
    raw_modules = data.get("modules")
    if not isinstance(raw_modules, dict):
        errors.append("modules must be an object of module IDs")
        raw_modules = {}
    packages = data.get("packages", [])
    if not _strings(packages) or len(set(packages)) != len(packages):
        errors.append("packages must be a list of unique requirement strings")
        packages = []
    modules = {id: module for id, raw in raw_modules.items() if (module := _module(id, raw, errors)) is not None}
    for module in modules.values():
        for dependency in module.dependencies:
            if dependency == module.id:
                errors.append(f"{module.id}: depends on itself")
            elif dependency not in raw_modules:
                errors.append(f"{module.id}: unknown dependency {dependency}")
            elif not dependency.startswith("capabilities/"):
                errors.append(f"{module.id}: may not depend on the feature {dependency} (only on capabilities)")
    return Graph(modules=modules, packages=tuple(packages))


def _module(id: Any, raw: Any, errors: list[str]) -> Module | None:
    if not MODULE_ID.match(id):
        errors.append(f"{id}: module IDs are features/<name> or capabilities/<name> (lowercase, digits, _)")
        return None
    if not isinstance(raw, dict):
        errors.append(f"{id}: must be an object")
        return None
    type = TYPES[id.split("/")[0]]
    if raw.get("type") != type:
        errors.append(f"{id}: type must be {type!r} (from its ID)")
    _keys(id, raw, required=KEYS[type], optional=set(), errors=errors)
    responsibility = raw.get("responsibility")
    if not isinstance(responsibility, str) or not responsibility.strip():
        errors.append(f"{id}: responsibility must be a non-empty string")
        responsibility = ""
    dependencies = raw.get("dependencies", [])
    if not _strings(dependencies) or len(set(dependencies)) != len(dependencies):
        errors.append(f"{id}: dependencies must be a list of unique module IDs")
        dependencies = []
    exports: list[str] = []
    entrypoints: list[Entrypoint] = []
    if type == "capability":
        exports = raw.get("exports", [])
        if not _strings(exports) or not exports or len(set(exports)) != len(exports):
            errors.append(f"{id}: exports must be a non-empty list of unique names")
            exports = []
        for name in exports:
            if not IDENTIFIER.match(name):
                errors.append(f"{id}: export {name!r} is not a Python identifier")
    else:
        raw_entrypoints = raw.get("entrypoints", [])
        if not isinstance(raw_entrypoints, list) or not raw_entrypoints:
            errors.append(f"{id}: a feature needs at least one entrypoint")
            raw_entrypoints = []
        entrypoints = [
            entrypoint
            for index, item in enumerate(raw_entrypoints)
            if (entrypoint := _entrypoint(f"{id}: entrypoints[{index}]", item, errors)) is not None
        ]
        symbols = [entrypoint.symbol for entrypoint in entrypoints]
        if len(set(symbols)) != len(symbols):
            errors.append(f"{id}: entrypoint symbols must be unique")
    return Module(
        id=id,
        type=type,
        responsibility=responsibility,
        dependencies=tuple(dependencies),
        exports=tuple(exports),
        entrypoints=tuple(entrypoints),
    )


def _entrypoint(where: str, raw: Any, errors: list[str]) -> Entrypoint | None:
    if not isinstance(raw, dict) or raw.get("type") not in ENTRYPOINT_KEYS:
        errors.append(f"{where}: must be an object with type 'route' or 'scheduled_job'")
        return None
    type = raw["type"]
    required, optional = ENTRYPOINT_KEYS[type]
    _keys(where, raw, required=required, optional=optional, errors=errors)
    symbol = raw.get("symbol")
    if not isinstance(symbol, str) or not IDENTIFIER.match(symbol):
        errors.append(f"{where}: symbol must be a Python identifier exported by the feature")
        return None
    description = raw.get("description")
    if description is not None and not isinstance(description, str):
        errors.append(f"{where}: description must be a string")
        description = None
    if type == "route":
        routes = raw.get("routes", [])
        if not _strings(routes) or not routes:
            errors.append(f"{where}: routes must be a non-empty list like ['GET /items/{{id}}']")
            routes = []
        for route in routes:
            if not ROUTE.match(route):
                errors.append(f"{where}: route {route!r} must be '<METHOD> /<path>'")
        return Entrypoint(type=type, symbol=symbol, routes=tuple(routes), description=description)
    schedule = raw.get("schedule")
    if not isinstance(schedule, str) or not schedule.strip():
        errors.append(f"{where}: schedule must be a non-empty string (e.g. a cron expression)")
        schedule = None
    return Entrypoint(type=type, symbol=symbol, schedule=schedule, description=description)


def _keys(where: str, raw: dict[str, Any], *, required: set[str], optional: set[str], errors: list[str]) -> None:
    for key in sorted(required - raw.keys()):
        errors.append(f"{where}: missing key {key!r}")
    for key in sorted(raw.keys() - required - optional):
        errors.append(f"{where}: unknown key {key!r}")


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)  # pyright: ignore[reportUnknownVariableType]


def _cycles(graph: Graph) -> list[str]:
    errors: list[str] = []
    state: dict[str, str] = {}

    def visit(id: str, path: list[str]) -> None:
        state[id] = "visiting"
        for dependency in graph.modules[id].dependencies:
            if state.get(dependency) == "visiting":
                cycle = path[path.index(dependency) :] + [dependency]
                errors.append("dependency cycle: " + " -> ".join(cycle))
            elif dependency not in state:
                visit(dependency, [*path, dependency])
        state[id] = "done"

    for id in sorted(graph.modules):
        if id not in state:
            visit(id, [id])
    return errors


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
    packages: list[str]

    def to_json(self) -> dict[str, Any]:
        return {
            "added": self.added,
            "changed": self.changed,
            "removed": self.removed,
            "affected": self.affected,
            "levels": [{"level": index, "modules": modules} for index, modules in enumerate(self.levels) if modules],
            "features": self.features,
            "recheck": self.recheck,
            "packages": self.packages,
        }


def plan(current: Graph, target: Graph, spec_modules: set[str]) -> Plan:
    """spec_modules: the modules with delta specs in the change."""
    added = sorted(target.modules.keys() - current.modules.keys())
    removed = sorted(current.modules.keys() - target.modules.keys())
    changed = sorted(
        id for id in target.modules.keys() & current.modules.keys() if target.modules[id] != current.modules[id]
    )
    affected = (set(added) | set(changed) | spec_modules) & target.modules.keys()
    levels = [[id for id in level if id in affected] for level in target.capability_levels()]
    return Plan(
        added=added,
        changed=changed,
        removed=removed,
        affected=sorted(affected),
        levels=levels,
        features=[id for id in target.features if id in affected],
        recheck=sorted(target.dependents(affected)),
        packages=[package for package in target.packages if package not in current.packages],
    )
