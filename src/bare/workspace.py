"""Task write scopes and unique PostgreSQL database names."""

import hashlib
from pathlib import Path

# The longest PostgreSQL identifier; tests append suffixes such as "_empty".
MAX_DATABASE_NAME = 63 - len("_empty")


def slug(module_id: str) -> str:
    return module_id.replace("/", "-")


def write_scope(role: str, module_id: str) -> tuple[str, ...]:
    """The path prefixes a task may change: testers its tests, coders its code, auditors nothing."""
    if role == "tester":
        return (f"tests/{module_id}/",)
    if role == "coder":
        return (f"app/{module_id}/",)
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
