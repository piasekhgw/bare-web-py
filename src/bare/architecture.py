"""Deterministic architecture and traceability checks of `bare check`.

- Module directories (app/<id>/, tests/<id>/) and graph nodes agree.
- A capability's root __init__.py binds every declared export and lists exactly
  those in a literal __all__. A feature keeps only __init__.py and directories in
  its root; each entrypoint symbol is bound and listed in a literal __all__ of the
  package of its type (routes/ for routes, scheduled_jobs/ for scheduled jobs).
- Inside app/<id>/ a module imports its own package freely and another module
  only as `from app.<dep> import <export>` or as the package
  (`from app.capabilities import ui`, then `ui.<export>`). The symbols used
  across its source files must match its declarations. No bootstrap imports.
- Tests in tests/<id>/ import their own module freely and other modules'
  public exports only.
- Only capabilities/database declares ORM models (__tablename__) and migrations.
- app/entrypoints.py is the registration generated from the graph.
- Traceability: every scenario of a module's effective spec has a test marked
  `@pytest.mark.spec("<Requirement>", "<Scenario>")` in tests/<id>/, and every
  marker names a scenario of that spec.
"""

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from bare.graph import Architecture, Capability, Feature, Module
from bare.specs import Spec

DATABASE = "capabilities/database"
KINDS = ("features", "capabilities")
SKIPPED_DIRS = {"__pycache__", "migrations"}

ENTRYPOINTS_HEADER = '''"""Feature entrypoints, registered by `bare implement` from openspec/architecture.json.

Generated: do not edit by hand. app/main.py includes ROUTERS; a job worker
imports SCHEDULED_JOBS so that their schedules are registered.
"""

from fastapi import APIRouter
'''


def entrypoints_source(features: Iterable[Feature]) -> str:
    """The content of app/entrypoints.py for the graph's feature entrypoints."""
    imports: list[str] = []
    routers: list[str] = []
    jobs: list[str] = []
    for module in sorted(features, key=lambda feature: feature.name):
        registrations = {(entry.symbol, entry.directory) for entry in module.entrypoints}
        for symbol, directory in sorted(registrations):
            alias = f"{module.name}_{symbol}"
            imports.append(f"from {module.package}.{directory} import {symbol} as {alias}")
            (routers if directory == "routes" else jobs).append(alias)
    parts = [ENTRYPOINTS_HEADER]
    if imports:
        parts.append("\n" + "\n".join(imports) + "\n")
    parts.append("\n" + _list("ROUTERS: list[APIRouter]", routers) + _list("SCHEDULED_JOBS: list[object]", jobs))
    return "".join(parts)


def _list(declaration: str, names: list[str]) -> str:
    if not names:
        return f"{declaration} = []\n"
    return f"{declaration} = [\n" + "".join(f"    {name},\n" for name in names) + "]\n"


@dataclass
class Report:
    problems: list[str] = field(default_factory=list[str])

    def add(self, path: Path | str, line: int | None, message: str) -> None:
        location = f"{path}:{line}" if line else str(path)
        self.problems.append(f"{location}: {message}")


def check(
    root: Path,
    graph: Architecture,
    *,
    specs: dict[str, Spec] | None = None,
    modules: set[str] | None = None,
) -> list[str]:
    """Problems found; `modules` limits the check to those modules (None: the whole project)."""
    report = Report()
    nodes = graph.modules
    selected = sorted(modules if modules is not None else nodes)
    if modules is None:
        _check_directories(root, graph, report)
        _check_entrypoints_file(root, graph, report)
    for id in selected:
        module = nodes[id]
        if not (root / module.code_dir / "__init__.py").is_file():
            report.add(module.code_dir, None, "missing package (__init__.py)")
            continue
        _check_public_names(root, module, report)
        _check_layout(root, module, report)
        _check_code(root, graph, module, report)
        _check_tests(root, graph, module, report)
        if specs is not None:
            _check_traceability(root, module, specs.get(id), report)
    return report.problems


def _check_directories(root: Path, graph: Architecture, report: Report) -> None:
    for base in ("app", "tests"):
        for kind in KINDS:
            directory = root / base / kind
            if not directory.is_dir():
                continue
            for path in sorted(directory.iterdir()):
                if path.is_dir() and path.name not in SKIPPED_DIRS and not path.name.startswith("."):
                    id = f"{kind}/{path.name}"
                    if id not in graph.modules:
                        report.add(f"{base}/{id}", None, "no module of this ID in openspec/architecture.json")
    for path in sorted((root / "app").rglob("migrations")):
        if path.is_dir() and path.relative_to(root).as_posix() != f"app/{DATABASE}/migrations":
            report.add(path.relative_to(root).as_posix(), None, f"only {DATABASE} owns migrations")


def _check_entrypoints_file(root: Path, graph: Architecture, report: Report) -> None:
    path = root / "app" / "entrypoints.py"
    if not path.is_file() or path.read_text() != entrypoints_source(graph.features):
        report.add(
            "app/entrypoints.py", None, "does not match the graph's feature entrypoints (bare implement registers them)"
        )


def _public_names(path: Path) -> tuple[set[str], list[str] | None]:
    """Top-level names bound in a module, and its literal __all__ (None if absent)."""
    tree = ast.parse(path.read_text(), filename=str(path))
    names: set[str] = set()
    all_names: list[str] | None = None
    for node in tree.body:
        match node:
            case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
                names.add(name)
            case ast.TypeAlias(name=ast.Name(id=name)):
                names.add(name)
            case ast.Assign(targets=targets):
                for target in targets:
                    if isinstance(target, ast.Name):
                        names.add(target.id)
                        if target.id == "__all__":
                            all_names = _literal_exports(node.value)
            case ast.AnnAssign(target=ast.Name(id=name)):
                names.add(name)
                if name == "__all__" and node.value is not None:
                    all_names = _literal_exports(node.value)
            case ast.AugAssign(target=ast.Name(id="__all__")):
                all_names = None
            case ast.Import(names=aliases) | ast.ImportFrom(names=aliases):
                for alias in aliases:
                    names.add(alias.asname or alias.name.split(".")[0])
            case _:
                pass
    return names, all_names


def _literal_exports(value: ast.expr) -> list[str] | None:
    if not isinstance(value, ast.List | ast.Tuple):
        return None
    names: list[str] = []
    for element in value.elts:
        if not isinstance(element, ast.Constant) or not isinstance(element.value, str):
            return None
        names.append(element.value)
    return names


def _declared(module: Module) -> list[str]:
    if isinstance(module, Capability):
        return module.exports
    return sorted({entrypoint.symbol for entrypoint in module.entrypoints})


def _check_public_names(root: Path, module: Module, report: Report) -> None:
    if isinstance(module, Capability):
        _check_exports(root, f"{module.code_dir}/__init__.py", module.exports, "export", report)
        return
    for directory in sorted({entrypoint.directory for entrypoint in module.entrypoints}):
        symbols = module.entrypoint_symbols(directory)
        path = f"{module.code_dir}/{directory}/__init__.py"
        if not (root / path).is_file():
            report.add(f"{module.code_dir}/{directory}", None, f"missing package ({directory}/__init__.py)")
            continue
        _check_exports(root, path, symbols, "entrypoint symbol", report)


def _check_exports(root: Path, path: str, declared: list[str], kind: str, report: Report) -> None:
    try:
        names, all_names = _public_names(root / path)
    except SyntaxError as error:
        report.add(path, error.lineno, f"syntax error: {error.msg}")
        return
    for name in declared:
        if name not in names:
            report.add(path, None, f"declared {kind} {name!r} is not defined")
    if all_names is None:
        report.add(path, None, f"define a literal __all__ listing exactly the declared {kind}s: {sorted(declared)}")
    elif sorted(all_names) != sorted(declared):
        report.add(path, None, f"__all__ must list exactly the declared {kind}s: {sorted(declared)}")


def _check_layout(root: Path, module: Module, report: Report) -> None:
    """A feature's root holds __init__.py and directories only (no flat files)."""
    if module.type != "feature":
        return
    for path in sorted((root / module.code_dir).glob("*.py")):
        if path.name != "__init__.py":
            report.add(
                path.relative_to(root).as_posix(),
                None,
                "features use directories (routes/, services/, ...), not flat files",
            )


def _python_files(directory: Path) -> list[Path]:
    return sorted(path for path in directory.rglob("*.py") if "__pycache__" not in path.parts)


def _package(id: str) -> str:
    return "app." + id.replace("/", ".")


def _module_id(target: str) -> tuple[str | None, list[str]]:
    """('capabilities/ui', ['layout']) for app.capabilities.ui.layout."""
    parts = target.split(".")
    if len(parts) >= 3 and parts[0] == "app" and parts[1] in KINDS:
        return f"{parts[1]}/{parts[2]}", parts[3:]
    return None, []


def _resolve(node: ast.ImportFrom, dotted: str, is_package: bool) -> str:
    if not node.level:
        return node.module or ""
    package = dotted.split(".") if is_package else dotted.split(".")[:-1]
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, node.module] if node.module else base)


def _check_imports(
    root: Path,
    path: Path,
    modules: Mapping[str, Module],
    owner: Module,
    allowed: Mapping[str, set[str]],
    report: Report,
    *,
    what: str,
    used: set[tuple[str, str]] | None = None,
) -> None:
    relative = path.relative_to(root).as_posix()
    try:
        tree = ast.parse(path.read_text(), filename=relative)
    except SyntaxError as error:
        report.add(relative, error.lineno, f"syntax error: {error.msg}")
        return
    dotted = ".".join(path.relative_to(root).with_suffix("").parts)
    is_package = path.name == "__init__.py"
    if is_package:
        dotted = dotted.removesuffix(".__init__")
    aliases: dict[str, tuple[str, int]] = {}

    def forbidden(line: int, target: str, reason: str) -> None:
        report.add(relative, line, f"{what} may not import {target}: {reason}")

    def use(line: int, id: str, target: str, alias: str | None) -> None:
        if id == owner.id:
            return
        if id not in modules:
            forbidden(line, target, f"no module {id} in the graph")
        elif id not in allowed:
            forbidden(line, target, f"{id} is not a declared dependency of {owner.id}")
        elif alias is None:
            forbidden(
                line, target, f"import the package as a name (from app.{id.split('/')[0]} import ...) or its exports"
            )
        elif alias in aliases and aliases[alias][0] != id:
            forbidden(line, target, f"package alias {alias!r} is already used for {aliases[alias][0]}")
        else:
            aliases[alias] = (id, line)

    def use_symbol(line: int, id: str, target: str, symbol: str) -> None:
        if symbol not in allowed[id]:
            if symbol in _declared(modules[id]):
                forbidden(line, target, f"{symbol!r} is not a declared import from {id}")
            else:
                forbidden(line, target, f"not a public export of {id}")
        elif used is not None:
            used.add((id, symbol))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for name in node.names:
                if name.name != "app" and not name.name.startswith("app."):
                    continue
                id, rest = _module_id(name.name)
                if id is None:
                    forbidden(node.lineno, name.name, "modules never import bootstrap code")
                elif id != owner.id and rest:
                    forbidden(node.lineno, name.name, f"private submodule; import public exports from {_package(id)}")
                else:
                    use(node.lineno, id, name.name, name.asname)
        elif isinstance(node, ast.ImportFrom):
            target = _resolve(node, dotted, is_package)
            if target != "app" and not target.startswith("app."):
                continue
            if target in {f"app.{kind}" for kind in KINDS}:
                for name in node.names:
                    use(
                        node.lineno,
                        f"{target.removeprefix('app.')}/{name.name}",
                        f"{target}.{name.name}",
                        name.asname or name.name,
                    )
                continue
            id, rest = _module_id(target)
            if id is None:
                forbidden(node.lineno, target, "modules never import bootstrap code")
            elif id == owner.id:
                continue
            elif id not in modules:
                forbidden(node.lineno, target, f"no module {id} in the graph")
            elif id not in allowed:
                forbidden(node.lineno, target, f"{id} is not a declared dependency of {owner.id}")
            elif rest:
                forbidden(node.lineno, target, f"private submodule; import public exports from {_package(id)}")
            else:
                for name in node.names:
                    use_symbol(node.lineno, id, f"{target}.{name.name}", name.name)
    attribute_receivers: set[ast.Name] = set()
    referenced_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
            attribute_receivers.add(node.value)
            if isinstance(node.ctx, ast.Load):
                referenced_aliases.add(node.value.id)
                id, _ = aliases[node.value.id]
                use_symbol(node.lineno, id, f"{node.value.id}.{node.attr}", node.attr)
    if used is not None and aliases:
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Name)
                and isinstance(node.ctx, ast.Load)
                and node.id in aliases
                and node not in attribute_receivers
            ):
                forbidden(node.lineno, node.id, "access public symbols directly on the capability package")
        for alias in sorted(aliases.keys() - referenced_aliases):
            id, line = aliases[alias]
            forbidden(line, _package(id), f"package alias {alias!r} must access at least one public symbol")


def _check_code(root: Path, graph: Architecture, module: Module, report: Report) -> None:
    modules = graph.modules
    allowed = {dependency.module_id: set(dependency.imports) for dependency in module.dependencies}
    used: set[tuple[str, str]] = set()
    for path in _python_files(root / module.code_dir):
        _check_imports(root, path, modules, module, allowed, report, what=module.id, used=used)
        if module.id != DATABASE:
            _check_models(root, path, report)
    declared = {(id, symbol) for id, symbols in allowed.items() for symbol in symbols}
    for id, symbol in sorted(declared - used):
        report.add(module.code_dir, None, f"declared import {symbol!r} from {id} is missing from source")


def _check_models(root: Path, path: Path, report: Report) -> None:
    try:
        tree = ast.parse(path.read_text())
    except SyntaxError:
        return  # reported by the import check
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for statement in node.body:
                targets = statement.targets if isinstance(statement, ast.Assign) else []
                if isinstance(statement, ast.AnnAssign):
                    targets = [statement.target]
                if any(isinstance(target, ast.Name) and target.id == "__tablename__" for target in targets):
                    report.add(
                        path.relative_to(root).as_posix(),
                        node.lineno,
                        f"ORM model {node.name}: only {DATABASE} declares models",
                    )


def _check_tests(root: Path, graph: Architecture, module: Module, report: Report) -> None:
    directory = root / module.tests_dir
    if not directory.is_dir():
        return
    modules = graph.modules
    allowed = {id: set(_declared(node)) for id, node in modules.items() if id != module.id}
    for path in _python_files(directory):
        _check_imports(root, path, modules, module, allowed, report, what=f"tests of {module.id}")


def spec_markers(path: Path) -> list[tuple[int, str, tuple[str, str] | None]]:
    """(line, test name, (requirement, scenario)) of every spec marker in a test file;
    None marks a marker whose arguments are not two string literals."""
    tree = ast.parse(path.read_text(), filename=str(path))
    found: list[tuple[int, str, tuple[str, str] | None]] = []
    module_marks = [
        mark
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in node.targets)
        for mark in (node.value.elts if isinstance(node.value, ast.List | ast.Tuple) else [node.value])
    ]
    for mark in module_marks:
        if (marker := _spec_marker(mark)) is not False:
            found.append((mark.lineno, "pytestmark", marker))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            for decorator in node.decorator_list:
                if (marker := _spec_marker(decorator)) is not False:
                    found.append((decorator.lineno, node.name, marker))
    return found


def _spec_marker(node: ast.expr) -> tuple[str, str] | None | Literal[False]:
    """The (requirement, scenario) of a `pytest.mark.spec(...)` call, None if malformed, False if no spec marker."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "spec"):
        return False
    owner = node.func.value
    if not (isinstance(owner, ast.Attribute) and owner.attr == "mark"):
        return False
    values = [
        argument.value
        for argument in node.args
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
    ]
    if len(node.args) == 2 and len(values) == 2 and not node.keywords:
        return (values[0], values[1])
    return None


def _check_traceability(root: Path, module: Module, spec: Spec | None, report: Report) -> None:
    if spec is None:
        report.add(f"openspec/specs/{module.id}/spec.md", None, "module has no spec")
        return
    scenarios = spec.scenarios()
    traced: set[tuple[str, str]] = set()
    directory = root / module.tests_dir
    for path in _python_files(directory) if directory.is_dir() else []:
        relative = path.relative_to(root).as_posix()
        try:
            markers = spec_markers(path)
        except SyntaxError as error:
            report.add(relative, error.lineno, f"syntax error: {error.msg}")
            continue
        for line, test, marker in markers:
            if marker is None:
                report.add(
                    relative, line, f'{test}: use @pytest.mark.spec("<Requirement>", "<Scenario>") with string literals'
                )
            elif marker not in scenarios:
                report.add(
                    relative, line, f"{test}: no scenario {marker[1]!r} of requirement {marker[0]!r} in {module.id}"
                )
            else:
                traced.add(marker)
    for requirement, scenario in sorted(scenarios - traced):
        report.add(module.tests_dir, None, f"no test traces scenario {scenario!r} of requirement {requirement!r}")
