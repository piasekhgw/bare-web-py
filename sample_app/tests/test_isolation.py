"""Isolation rules of AGENTS.md (section 4) that can be checked statically."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]
# A module is a package of app/ with a router.py; everything else in app/ is
# the Host's shared code (config, database, dependencies, ui, ...).
MODULES = sorted(path.parent.name for path in (ROOT / "app").glob("*/router.py"))
# The code of a module that only the module itself (and its tests) may import.
PRIVATE = ("models", "router", "views")


def imported_modules(path: Path) -> set[str]:
    """Absolute names of the modules a file imports (relative imports resolved)."""
    package = path.relative_to(ROOT).with_suffix("").parts[:-1]
    names = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package[: len(package) - node.level + 1]
                base = ".".join([*parent, *([base] if base else [])])
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def python_files(directory: Path):
    """*.py files, skipping hidden directories (.venv, .git, ...)."""
    for path in sorted(directory.iterdir()):
        if path.name.startswith(".") or path.name == "__pycache__":
            continue
        if path.is_dir():
            yield from python_files(path)
        elif path.suffix == ".py":
            yield path


def imported_module_names(module: str) -> list[str]:
    """`app.<module>.<rest>` -> [<module>, <rest>...] for imports of a module's code."""
    parts = module.split(".")
    return parts[1:] if parts[0] == "app" and len(parts) > 1 and parts[1] in MODULES else []


def test_modules_never_import_each_other():
    for name in MODULES:
        for path in python_files(ROOT / "app" / name):
            for module in imported_modules(path):
                other = imported_module_names(module)[:1]
                assert other in ([], [name]), f"{path.relative_to(ROOT)} imports {module} (modules never import modules)"


def test_module_internals_stay_private():
    for path in python_files(ROOT):
        relative = path.relative_to(ROOT)
        for module in imported_modules(path):
            match imported_module_names(module):
                case [name, part, *_] if part in PRIVATE:
                    assert relative.parts[:2] in (("app", name), ("tests", name)), (
                        f"{relative} imports {module}: {part} is private to app/{name}/, use its service"
                    )
