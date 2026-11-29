"""Task write scopes and unique PostgreSQL database names."""

import hashlib
from pathlib import Path

from bare_web_py.graph import DependencyGraph

# The longest PostgreSQL identifier; tests append suffixes such as "_empty".
MAX_DATABASE_NAME = 63 - len("_empty")


def slug(module_id: str) -> str:
    return module_id.replace("/", "-")


def visible_files(files: dict[str, str], graph: DependencyGraph, module_id: str) -> dict[str, str]:
    """Keep shared project files and module trees reachable in the approved target graph."""
    modules = graph.modules
    pending = [module_id]
    visible = set()
    while pending:
        current = pending.pop()
        if current not in visible:
            visible.add(current)
            pending.extend(modules[current].dependency_ids)

    selected = {}
    for name, digest in files.items():
        parts = name.split("/", 3)
        if len(parts) >= 3 and parts[0] in {"app", "tests"} and parts[1] in {"features", "capabilities"}:
            shared = len(parts) == 3 and parts[2] in {"__init__.py", "conftest.py"}
            if not shared and f"{parts[1]}/{parts[2]}" not in visible:
                continue
        selected[name] = digest
    return selected


def write_scope(role: str, module_id: str) -> tuple[str, ...]:
    """The path prefixes a task may change within the project."""
    if role == "coder":
        return (f"app/{module_id}/", f"tests/{module_id}/")
    return ()


def outside_scope(paths: list[str], scope: tuple[str, ...]) -> list[str]:
    return sorted(path for path in set(paths) if not path.startswith(scope) or ".." in Path(path).parts)


def task_database_url(base_url: str, name: str) -> str:
    """base_url with the database name suffixed, e.g. .../app_test -> .../app_test_features_notes."""
    url, separator, query = base_url.partition("?")
    prefix, _, database = url.rpartition("/")
    suffix = name.replace("-", "_").replace("/", "_")
    database = f"{database}_{suffix}"
    if len(database) > MAX_DATABASE_NAME:
        database = database[: MAX_DATABASE_NAME - 9] + "_" + hashlib.sha256(database.encode()).hexdigest()[:8]
    return f"{prefix}/{database}{separator}{query}"
